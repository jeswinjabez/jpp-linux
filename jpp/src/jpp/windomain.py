"""This server as the domain controller for Windows computers (Samba as Active Directory): one login for all of them."""
import json
import re
import socket

from . import network, router, system
from .steps import Put, Run, Stop, action, carry_out, guided, is_domain, is_person, lines_of, look, matches, need, q, read, table
from .things import Thing

CONF, DB, UNIT = "/etc/samba/smb.conf", "/var/lib/samba/private/sam.ldb", "samba-ad-dc"
TCP, UDP = "53,88,135,139,389,445,464,636,3268,3269", "53,88,123,137,138,389,464"
OWN_PORTS = (88, 389, 464, 636, 3268, 3269)
# What Samba's own program can't do without showing the password in the list of processes. It reads what to do from its input.
TOOL = r'''
import json, sys
from samba.auth import system_session
from samba.credentials import Credentials
from samba.param import LoadParm
from samba.samdb import SamDB
said = json.load(sys.stdin)
if said["do"] == "provision":
    from samba.netcmd.main import samba_tool
    sys.exit(samba_tool("domain", "provision", "--realm=" + said["realm"], "--domain=" + said["short"], "--server-role=dc", "--dns-backend=SAMBA_INTERNAL", "--use-rfc2307",
                        "--host-ip=" + said["ip"], "--option=dns forwarder = " + said["ask"], "--adminpass=" + said["word"]) or 0)
lp = LoadParm(); lp.load_default()
creds = Credentials(); creds.guess(lp)
db = SamDB(url="/var/lib/samba/private/sam.ldb", session_info=system_session(), credentials=creds, lp=lp)
def text(m, k):
    return str(m[k][0]) if k in m else ""
if said["do"] == "list":
    out = {"people": [], "computers": [], "groups": []}
    for m in db.search(base=db.domain_dn(), scope=2, expression="(objectClass=user)", attrs=["sAMAccountName", "displayName", "mail", "userAccountControl", "objectClass", "operatingSystem", "lastLogonTimestamp", "isCriticalSystemObject"]):
        uac, when = int(text(m, "userAccountControl") or 0), int(text(m, "lastLogonTimestamp") or 0)
        row = {"name": text(m, "sAMAccountName"), "full": text(m, "displayName"), "mail": text(m, "mail"), "off": bool(uac & 2), "own": text(m, "isCriticalSystemObject") == "TRUE", "system": text(m, "operatingSystem"), "last": (when - 116444736000000000) // 10000000 if when else 0, "dc": bool(uac & 0x2000)}
        out["computers" if b"computer" in [bytes(c) for c in m["objectClass"]] else "people"].append(row)
    for m in db.search(base=db.domain_dn(), scope=2, expression="(objectClass=group)", attrs=["sAMAccountName", "member", "isCriticalSystemObject"]):
        out["groups"].append({"name": text(m, "sAMAccountName"), "own": text(m, "isCriticalSystemObject") == "TRUE" or bool(str(m.dn).lower().count("cn=builtin")), "people": [str(x).split(",")[0][3:] for x in m.get("member", [])]})
    print(json.dumps(out))
elif said["do"] == "add":
    first, _, last = said["full"].partition(" ")
    db.newuser(said["name"], said["word"], force_password_change_at_next_login_req=said["change"], givenname=first or None, surname=last or None)
elif said["do"] == "password":
    db.setpassword("(&(objectClass=user)(sAMAccountName=%s))" % said["name"], said["word"], force_change_at_next_login=said["change"], username=said["name"])
'''


def tool(what, show, **kw):
    return Run(["python3", "-c", TOOL], data=json.dumps(what), show=show, **{"timeout": 120, **kw})


def setting(ui, name):
    m = re.search(rf"(?mi)^\s*{name}\s*=\s*(.+?)\s*$", read(ui, CONF) or "")
    return m.group(1) if m else ""


def is_dc(ui):
    return "domain controller" in setting(ui, "server role").lower()


def ready(ui):
    if not is_dc(ui):
        ui.say("This server isn't a domain controller. Type: set up a domain controller")
        raise Stop


def everything(ui):
    ready(ui)
    code, out = ui.capture(["python3", "-c", TOOL], root=True, input_text='{"do": "list"}', timeout=60, look=True)
    try:
        return json.loads(out[out.index("{"):])
    except ValueError:
        ui.fail("The list of the domain can't be read", out[-1500:])
        raise Stop


def wrong_word(text):
    kinds = sum(bool(re.search(p, text)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    return None if len(text) >= 7 and kinds >= 3 else "Windows wants at least 7 letters, with three of these: small letters, big letters, numbers, other signs."


@action("dc.setup")
@guided("A domain controller for Windows computers", "Domain", "Short name", "Password")
def setup(ui, w, target=None, **said):
    from . import directory
    if is_dc(ui):
        ui.say(f"This server is the domain controller of {setting(ui, 'realm').lower()} already. Type: show the windows domain")
        return
    if directory.domain(ui):
        ui.say("This server belongs to another domain already. First type: leave the domain", bad=True)
        return
    if re.search(r"(?m)^\s*\[(?!global|homes|printers|print\$)[^\]]+\]", read(ui, CONF) or ""):
        ui.say("This server shares folders with Windows computers already. A domain controller needs a Samba of its own, so take another server for it, or first remove the shares.", bad=True)
        return
    short_host = socket.gethostname().split(".")[0]
    if len(short_host) > 15:
        ui.say(f"The name of this server ({short_host}) is too long: Windows allows 15 letters. First type: change the server name", bad=True)
        return
    card = network.main_card(ui)[0]
    ip = next((a["local"] for c in network.cards(ui) if c["ifname"] == card for a in c.get("addr_info", []) if a.get("family") == "inet"), "")
    if not ip:
        ui.say("This server has no address yet. First type: fixed ip address", bad=True)
        return
    busy = network.listening(ui)
    taken = [str(r[2] or "something") for r in busy if r[0] == 53 and r[4]]
    if taken:
        ui.say(f"{taken[0]} answers questions for names (port 53) here already. A domain controller must do that itself. First type: stop the dns server", bad=True)
        return
    other = next((r for r in busy if r[0] in OWN_PORTS and r[2] not in ("samba", "winbindd", "smbd")), None)
    if other:                               # Samba stops by itself a moment after its start when one of them isn't free
        ui.say(f"{other[2]} uses port {other[0]} on this server already, and a domain controller needs that one itself. Take another server for it" + (", or type: stop slapd" if other[2] == "slapd" else "."), bad=True)
        return
    name = w.ask("Domain", "Name of the domain, like office.example.com. Nobody may use it outside: not the name of your website itself.", given=said.get("domain") or target,
                 check=lambda t: is_domain(t) or ("It can't end in .local: many devices look for those names in another way." if t.endswith(".local") else None)).lower()
    brief = w.ask("Short name", "Its short name, as people see it when they log in:", re.sub(r"[^A-Z0-9]", "", name.split(".")[0].upper())[:15], check=lambda t: (None if re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{0,14}", t) else "At most 15 letters and numbers.") or ("It must differ from the name of this server." if t.lower() == short_host.lower() else None)).upper()
    word, made = w.password(who="Administrator")
    if wrong_word(word):
        ui.say(wrong_word(word), bad=True)
        return
    ok, out = look(ui, "apt-cache", "policy", "samba-ad-dc")
    packages = "samba-ad-dc samba-ad-provision winbind krb5-user" if re.search(r"Candidate: \d", out) else "samba samba-ad-provision samba-dsdb-modules samba-vfs-modules winbind krb5-user"
    if not need(ui, packages, "Samba can be the domain controller for Windows computers, like a Windows Server.", "samba"):
        return
    asks = next((d for d in network.dns_servers(ui) if not d.startswith("127.") and d != ip), "9.9.9.9")
    hosts = re.sub(rf"(?m)^(127\.0\.1\.1|{re.escape(ip)})\s.*\n?", "", read(ui, "/etc/hosts") or "")
    nets = [n for _, n in router.own_networks(ui)]
    plan = [Run("systemctl disable -q --now smbd nmbd winbind 2>/dev/null; true", show="systemctl disable --now smbd nmbd winbind"), Put("/etc/hosts", f"{ip}\t{short_host}.{name} {short_host}\n{hosts}", "644"),
            Run(f"[ ! -e {CONF} ] || mv {CONF} {CONF}.before-domain", undo=f"[ ! -e {CONF}.before-domain ] || mv {CONF}.before-domain {CONF}"),
            tool({"do": "provision", "realm": name.upper(), "short": brief, "ip": ip, "ask": asks, "word": word}, f"samba-tool domain provision --realm={name.upper()} --domain={brief} --server-role=dc --dns-backend=SAMBA_INTERNAL   (with the password)", timeout=600),
            Run("[ ! -e /etc/krb5.conf ] || cp -p /etc/krb5.conf /etc/krb5.conf.before-domain; cp /var/lib/samba/private/krb5.conf /etc/krb5.conf", undo="[ ! -e /etc/krb5.conf.before-domain ] || cp -p /etc/krb5.conf.before-domain /etc/krb5.conf", show="use the Kerberos settings of Samba"),
            Run(f"systemctl unmask {UNIT} && systemctl enable -q {UNIT} && systemctl restart {UNIT}", undo=f"systemctl disable -q --now {UNIT}", timeout=90),
            Run(f"for i in $(seq 40); do ss -Hltn 'sport = :389' | grep -q . && ss -Hlun 'sport = :53' | grep -q . && {{ sleep 4; systemctl is-active -q {UNIT} && exit 0; break; }}; sleep 1; done; journalctl -u {UNIT} -n 12 -o cat --no-pager; exit 1", show="wait until the domain answers", timeout=60),
            *router.allow(ui, *[f"allow from {n} to any port {ports} proto {kind}" for n in nets for ports, kind in ((TCP, "tcp"), ("49152:65535", "tcp"), (UDP, "udp"))])]
    if not carry_out(ui, f"Make this server the domain controller of {name}?", plan, f"The domain {name} is there", [f"Short name: {brief}. Its first admin is called Administrator.", "This server should have a fixed address, and do nothing else with Samba.", f"Names it doesn't know it asks at {asks}."], undoable=False):
        return
    network.use_dns(ui, [ip], "Should this server ask its own domain for names?", "This server asks its own domain for names", name)
    ui.page(f"The domain {name}", f"Domain          {name}\nShort name      {brief}\nAdmin           Administrator\nPassword        {word if made else '(the one you chose)'}\nAddress         {ip}\n\n## A Windows computer joins it\n\n1. Set its DNS server to {ip}\n"
            f"2. Settings, System, About, Domain or workgroup: {name}\n3. Log in as Administrator, and restart it\n\nWindows Home can't join a domain, Windows Pro can. The clocks may differ by 5 minutes at most.\n\n## Next\n\nadd a person to the windows domain")


def day(stamp):
    import time
    return time.strftime("%d %b %Y", time.localtime(stamp)) if stamp > 0 else "never"


@action("dc.status")
def status(ui, target=None):
    data = everything(ui)
    realm = setting(ui, "realm").lower()
    on = system.is_active(UNIT) == "active"
    ok, out = look(ui, "samba-tool", "domain", "level", "show", root=True)
    level = (re.findall(r"Domain function level: \(Windows\) (.*)", out) + ["?"])[0]
    asks = network.dns_servers(ui)
    try:
        system.aside(socket.getaddrinfo)(f"_x.{realm}", None)
    except OSError:
        pass
    found = look(ui, "sh", "-c", f"getent hosts {q(socket.gethostname().split('.')[0] + '.' + realm)}")[0]
    rows = [("Domain", realm), ("Short name", setting(ui, "workgroup")), ("Samba", "on" if on else f"OFF. Type: what's wrong with {UNIT}"), ("Works like", f"Windows Server {level}"), ("Names", "are found" if found else "can't be found. Type: test dns"), ("This server asks", " ".join(asks)),
            ("People", str(len([p for p in data["people"] if not p["own"]]))), ("Computers", str(len([c for c in data["computers"] if not c["dc"]])))]
    ui.page("The Windows domain", str(table(rows)) + "\n\n## Computers\n\n" + (str(table([(c["name"].rstrip("$"), c["system"] or "", "this is a domain controller" if c["dc"] else f"last seen {day(c['last'])}") for c in data["computers"]])) or "No computer has joined yet."))


@action("dc.people")
def show_people(ui, target=None):
    data = everything(ui)
    groups = {}
    for g in data["groups"]:
        for p in g["people"]:
            groups.setdefault(p.lower(), []).append(g["name"])
    rows = [(p["name"], p["full"], "turned off" if p["off"] else "", f"last seen {day(p['last'])}", ", ".join(groups.get(p["full"].lower(), []) or groups.get(p["name"].lower(), []))) for p in sorted(data["people"], key=lambda p: (p["own"], p["name"].lower()))]
    ui.page("People in the Windows domain", table(rows, ["Name", "", "", "", "Groups"], of=[Thing("dcperson", r[0], off=bool(r[2])) for r in rows]))


def pick_one(ui, w, given=None, question="Who"):
    rows = sorted((p for p in everything(ui)["people"] if p["name"] not in ("krbtgt",)), key=lambda p: (p["own"], p["name"].lower()))
    given = next((p["name"] for p in rows if given and p["name"].lower() == given.lower()), given)
    name = w.pick(question, list(zip([p["name"] for p in rows], lines_of([(p["name"], p["full"], "turned off" if p["off"] else "") for p in rows]))), given=given)
    return next(p for p in rows if p["name"] == name)


@action("dc.person")
@guided("A person for the Windows domain", "Login name", "Full name", "Password", "At the first login", "Group")
def person(ui, w, target=None, **said):
    data = everything(ui)
    taken = {p["name"].lower() for p in data["people"]} | {g["name"].lower() for g in data["groups"]}
    name = w.ask("Login name", "Login name, like anita:", given=said.get("person") or target, check=lambda t: is_person(t) or ("At most 20 letters for Windows." if len(t) > 20 else f"{t} is there already." if t.lower() in taken else None))
    full = w.ask("Full name", "Full name:", optional=True)
    word, made = w.password(who=name)
    if wrong_word(word):
        ui.say(wrong_word(word), bad=True)
        return
    change = w.pick("At the first login", [(True, "They choose a password of their own"), (False, "This password stays")])
    groups = [g["name"] for g in data["groups"] if not g["own"] or g["name"] in ("Domain Admins",)]
    group = w.pick("Group", [("", "No group besides the usual one")] + [(g, g + "   (admins of every computer)" * (g == "Domain Admins")) for g in groups])
    plan = [tool({"do": "add", "name": name, "full": full, "word": word, "change": change}, f"samba-tool user create {name}   (with the password)", undo=f"samba-tool user delete {q(name)}")]
    if group:
        plan.append(Run(f"samba-tool group addmembers {q(group)} {q(name)}"))
    if carry_out(ui, f"Add {name} to the Windows domain?", plan, f"{name} can log in at every computer of the domain"):
        ui.page(f"{name} is added", f"Name       {setting(ui, 'workgroup')}\\{name}\nPassword   {word if made else '(the one you chose)'}" + ("\n\nAt the first login Windows asks for a new one." if change else ""))


@action("dc.password")
@guided("New password in the Windows domain", "Who", "Password", "At the next login")
def password(ui, w, target=None, **said):
    p = pick_one(ui, w, said.get("person") or target)
    word, made = w.password(who=p["name"])
    if wrong_word(word):
        ui.say(wrong_word(word), bad=True)
        return
    change = p["name"] != "Administrator" and w.pick("At the next login", [(True, "They choose a password of their own"), (False, "This password stays")])
    if carry_out(ui, f"Give {p['name']} a new password?", [tool({"do": "password", "name": p["name"], "word": word, "change": bool(change)}, f"samba-tool user setpassword {p['name']}   (with the password)"), Run(f"samba-tool user unlock {q(p['name'])}", fine=True)], f"{p['name']} has a new password", ["The old one stops working."], undoable=False) and made:
        ui.page(f"New password for {p['name']}", word)


@action("dc.pause")
@guided("Turn a person of the Windows domain off or on", "Who")
def pause(ui, w, target=None, **said):
    p = pick_one(ui, w, said.get("person") or target)
    off, on = f"samba-tool user disable {q(p['name'])}", f"samba-tool user enable {q(p['name'])}"
    if p["name"] == "Administrator" and not p["off"]:
        ui.say("Administrator is the way back in when something goes wrong. It stays on.", bad=True)
        return
    carry_out(ui, f"Let {p['name']} log in again?" if p["off"] else f"Turn {p['name']} off?", [Run(on, undo=off) if p["off"] else Run(off, undo=on)], f"{p['name']} can log in again" if p["off"] else f"{p['name']} can't log in any more")


@action("dc.unperson")
@guided("Delete a person of the Windows domain", "Who")
def unperson(ui, w, target=None, **said):
    p = pick_one(ui, w, said.get("person") or target)
    if p["own"]:
        ui.say(f"{p['name']} belongs to the domain itself and can't be deleted.", bad=True)
        return
    carry_out(ui, f"Delete {p['name']} from the domain?", [Run(f"samba-tool user delete {q(p['name'])}")], f"{p['name']} is deleted", ["A new person with the same name isn't the same for Windows: the rights on files don't come back. To only stop the login, turn the person off."], level=2, name=p["name"], undoable=False)


is_group = matches(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,60}", "Letters, digits, spaces, - and _ please.")


def inside(names, most=5):
    """The first few who are in a group. Windows writes some of its own only as a number, like S-1-5-17."""
    names = [n for n in names if not n.startswith("S-1-")]
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "") or "nobody"


@action("dc.groups")
def show_groups(ui, target=None):
    rows = sorted((g for g in everything(ui)["groups"] if not g["own"] or g["people"]), key=lambda g: (g["own"], g["name"].lower()))
    ui.page("Groups in the Windows domain", table([(g["name"], "of Windows" if g["own"] else "yours", inside(g["people"])) for g in rows], ["Group", "", "Who is in it"], of=[Thing("dcgroup", g["name"], own=g["own"]) for g in rows]) or "No group yet. Type: make a group in the windows domain")


@action("dc.group")
@guided("A group of the Windows domain", "Which group", "Who")
def group(ui, w, target=None, **said):
    data = everything(ui)
    rows = [g for g in data["groups"] if not g["own"] or g["name"] in ("Domain Admins",)]
    name = w.pick("Which group", [(g["name"], f"{g['name']}   {system.many(len(g['people']), 'person', 'people')}") for g in rows] + [("", "A new group")], given=said.get("group") or target)
    if not name:
        name = w.ask("Name", "Name for the group:", check=lambda t: is_group(t) or (f"{t} is there already." if t.lower() in {x["name"].lower() for x in data["groups"] + data["people"]} else None))
        carry_out(ui, f"Make the group {name}?", [Run(f"samba-tool group add {q(name)}", undo=f"samba-tool group delete {q(name)}")], f"The group {name} is there. Next: add somebody to a group in the windows domain")
        return
    inside = {x.lower() for x in next(g for g in rows if g["name"] == name)["people"]}
    folk = [p for p in data["people"] if not p["own"] or p["name"] == "Administrator"]
    there = [p for p in folk if {p["name"].lower(), p["full"].lower()} & inside]
    who = w.pick("Who", [(p["name"], f"Add {p['name']}   {p['full']}") for p in folk if p not in there] + [("-" + p["name"], f"Take {p['name']} out") for p in there] + ([] if name == "Domain Admins" else [("!", "Delete the group")]), given=said.get("person"))
    if who == "!":
        carry_out(ui, f"Delete the group {name}?", [Run(f"samba-tool group delete {q(name)}")], f"The group {name} is gone", ["The people in it stay."], level=2, name=name, undoable=False)
        return
    add, out = f"samba-tool group addmembers {q(name)} {q(who.lstrip('-'))}", f"samba-tool group removemembers {q(name)} {q(who.lstrip('-'))}"
    carry_out(ui, f"Take {who[1:]} out of {name}?" if who[0] == "-" else f"Add {who} to {name}?", [Run(out, undo=add) if who[0] == "-" else Run(add, undo=out)], f"{who[1:]} isn't in {name} any more" if who[0] == "-" else f"{who} is in {name} now", ["It counts from the next login on."])


@action("dc.remove")
def remove(ui, target=None):
    ready(ui)
    realm = setting(ui, "realm").lower()
    left = [c["name"].rstrip("$") for c in everything(ui)["computers"] if not c["dc"]]
    asks = setting(ui, "dns forwarder").split()[:1] or ["9.9.9.9"]
    if carry_out(ui, f"Remove the domain {realm}?", [Run(f"systemctl disable -q --now {UNIT}"), Run(f"install -d -m 700 /var/backups/jpp && tar -czf /var/backups/jpp/domain-{realm}-$(date +%Y%m%d%H%M%S).tar.gz -C / etc/samba var/lib/samba", show=f"copy everything to /var/backups/jpp/domain-{realm}-...", timeout=600),
                                                  Run("rm -rf /var/lib/samba/private /var/lib/samba/sysvol /var/lib/samba/*.tdb; install -d -m 700 /var/lib/samba/private"), Run(f"rm -f {CONF}; [ ! -e {CONF}.before-domain ] || mv {CONF}.before-domain {CONF}; [ ! -e /etc/krb5.conf.before-domain ] || mv /etc/krb5.conf.before-domain /etc/krb5.conf", show="put the old settings back"),
                                                  *router.close(ui, *[f"allow from {n} to any port {ports} proto {kind}" for _, n in router.own_networks(ui) for ports, kind in ((TCP, "tcp"), ("49152:65535", "tcp"), (UDP, "udp"))])],
                 f"The domain {realm} is gone", ["Nobody can log in with it any more." + (f" These computers still belong to it: {', '.join(left[:10])}." if left else ""), "A copy of everything stays in /var/backups/jpp."], level=2, name=realm, undoable=False):
        network.use_dns(ui, asks, f"Should this server ask {asks[0]} for names again?", f"This server asks {asks[0]} for names", "")
