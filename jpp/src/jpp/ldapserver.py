"""A directory of people of your own (LDAP, with slapd): one list of people and passwords for many servers."""
import os
import re

from . import router, system
from .dbserver import address
from .steps import Put, Run, action, carry_out, guided, is_domain, is_group, is_person, look, need, q, table
from .things import Thing

HOLD, TLS = "/etc/jpp/ldap-server", "/etc/ldap/jpp"
DO = "-Q -Y EXTERNAL -H ldapi:///"             # root of this server may do everything, without a password


def base():
    try:
        with open(HOLD) as f:
            return f.read().strip()
    except OSError:
        return ""


def found(ui, what="(objectClass=*)"):
    """[{dn, attribute: [values]}]"""
    ok, out = look(ui, "sh", "-c", f"ldapsearch {DO} -LLL -o ldif-wrap=no -b {q(base())} {q(what)}", root=True)
    rows = []
    for part in out.split("\n\n") if ok else []:
        d = {}
        for k, colons, v in re.findall(r"(?m)^([\w;-]+)(::?) (.*)$", part):
            if colons == "::":
                import base64
                v = base64.b64decode(v).decode("utf-8", "replace")
            d.setdefault(k, []).append(v)
        if d:
            rows.append(d)
    return rows


def people(ui):
    groups = found(ui, "(objectClass=posixGroup)")
    return [{"name": p["uid"][0], "full": p.get("cn", [""])[0], "mail": p.get("mail", [""])[0], "id": int(p["uidNumber"][0]), "in": [g["cn"][0] for g in groups if p["uid"][0] in g.get("memberUid", [])]} for p in found(ui, "(objectClass=posixAccount)")]


def here(ui):
    if base() and system.have("slapadd"):
        return True
    ui.say("This server has no directory of its own yet. Type: set up a user directory", bad=True)
    return False


def change(text, tool="ldapmodify", undo=None, show=None):
    return Run(f"{tool} {DO}", data=text, undo=undo, show=show or f"{tool} -Y EXTERNAL -H ldapi:///")


@action("ldapserver.setup")
@guided("Your own user directory", "Domain")
def setup(ui, w, target=None, **said):
    if base():
        ui.say(f"This server has a directory already, for {base()}. Type: people in the directory")
        return
    if system.have("slapd") or os.path.isdir("/etc/ldap/slapd.d"):
        ui.say("There is an LDAP server (slapd) here already that j++ didn't make. It stays as it is.", bad=True)
        return
    code, host = system.run(["hostname", "-f"])
    host = host.strip() if not code and host.strip() else "server"
    guess = host.split(".", 1)[1] if host.count(".") > 1 else "example.lan"
    domain = w.ask("Domain", "Your domain. Your people are listed under it:", guess, given=said.get("domain"), check=is_domain).lower()
    if not need(ui, "slapd ldap-utils openssl", "slapd keeps a list of people and passwords that many servers can ask (LDAP).", "slapd", lean=True):
        return
    from .form import strong_password
    admin, reader = strong_password(), strong_password()
    b = ",".join(f"dc={x}" for x in domain.split("."))
    ip = address(ui)
    settings = "".join(f"slapd slapd/{k} {t} {v}\n" for k, t, v in (("no_configuration", "boolean", "false"), ("domain", "string", domain), ("password1", "password", admin), ("password2", "password", admin), ("purge_database", "boolean", "true"), ("move_old_database", "boolean", "true")))
    settings += f"slapd shared/organization string {domain}\n"
    ok, scrambled = look(ui, "slappasswd", "-T", "/dev/stdin", data=reader)
    if not ok or not scrambled.strip().startswith("{"):
        ui.fail("Couldn't scramble a password", scrambled)
        return
    rules = ("dn: olcDatabase={1}mdb,cn=config\nchangetype: modify\nreplace: olcAccess\n"
             "olcAccess: {0}to * by dn.exact=gidNumber=0+uidNumber=0,cn=peercred,cn=external,cn=auth manage by * break\n"
             "olcAccess: {1}to attrs=userPassword by self write by anonymous auth by * none\n"
             "olcAccess: {2}to attrs=shadowLastChange by self write by users read by * none\n"
             "olcAccess: {3}to * by users read by * none\n")
    tls = (f"dn: cn=config\nchangetype: modify\nreplace: olcTLSCACertificateFile\nolcTLSCACertificateFile: {TLS}/directory.crt\n-\nreplace: olcTLSCertificateFile\nolcTLSCertificateFile: {TLS}/directory.crt\n-\n"
           f"replace: olcTLSCertificateKeyFile\nolcTLSCertificateKeyFile: {TLS}/directory.key\n")
    first = (f"dn: ou=people,{b}\nobjectClass: organizationalUnit\nou: people\n\ndn: ou=groups,{b}\nobjectClass: organizationalUnit\nou: groups\n\n"
             f"dn: cn=people,ou=groups,{b}\nobjectClass: posixGroup\ncn: people\ngidNumber: 10000\ndescription: everybody in this directory\n\n"
             f"dn: cn=reader,{b}\nobjectClass: organizationalRole\nobjectClass: simpleSecurityObject\ncn: reader\ndescription: other servers read with this name\nuserPassword: {scrambled.strip()}\n")
    names = f"DNS:{host}" + (f",IP:{ip}" if re.fullmatch(r"[\d.]+", ip) else "")
    plan = [Run("debconf-set-selections && dpkg-reconfigure -f noninteractive slapd", data=settings, show="dpkg-reconfigure slapd   (an empty directory for " + domain + ")", timeout=120),
            Run(f"install -d -m 750 -o root -g openldap {TLS} && openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -subj {q('/CN=' + host)} -addext {q('subjectAltName=' + names)} -keyout {TLS}/directory.key -out {TLS}/directory.crt 2>/dev/null && chown root:openldap {TLS}/* && chmod 640 {TLS}/directory.key && chmod 644 {TLS}/directory.crt && chmod 755 {TLS}",
                undo=f"rm -rf {TLS}", show="openssl req -x509 …   (a certificate, so that passwords travel encrypted)"),
            change(rules, show="ldapmodify   (who may read what)"), change(tls, show="ldapmodify   (its certificate)"),
            change(first, "ldapadd", show="ldapadd   (the first folders: people and groups)"),
            Run("sed -i 's|^SLAPD_SERVICES=.*|SLAPD_SERVICES=\"ldap:/// ldapi:/// ldaps:///\"|' /etc/default/slapd && systemctl restart slapd && systemctl enable -q slapd", undo="systemctl disable -q --now slapd"),
            *router.allow(ui, "allow 389/tcp", "allow 636/tcp"), Put(HOLD, b + "\n", "644")]
    if carry_out(ui, f"Make a user directory for {domain}?", plan, "The directory is ready. Next: add a person to the directory", ["Other servers ask it who people are, and check their passwords there."], undoable=False):
        ui.page("Your user directory", f"On every other server, type in j++: connect to an ldap server\n\nServer      ldap://{ip}\nBase        {b}\nReader      cn=reader,{b}\nPassword    {reader}\nCertificate copy {TLS}/directory.crt from here to the other server\n\nTo change things with another program:\nName        cn=admin,{b}\nPassword    {admin}\n\nWrite both passwords down. They aren't shown again.")


@action("ldapserver.list")
def show(ui, target=None):
    if not here(ui):
        return
    rows = people(ui)
    groups = [g for g in found(ui, "(objectClass=posixGroup)") if g["cn"] != ["people"]]
    text = table([(p["name"], p["full"], p["mail"], ", ".join(p["in"])) for p in rows], ["Login", "Name", "Mail", "In"], of=[Thing("ldapperson", p["name"]) for p in rows]) if rows else "Nobody is in it yet. Type: add a person to the directory"
    if groups:
        text += "\n\n" + table([(g["cn"][0], ", ".join(g.get("memberUid", [])) or "nobody") for g in groups], ["Group", "Who"], of=[Thing("ldapgroup", g["cn"][0]) for g in groups])
    ui.page("People in the directory", text)


def pick(ui, w, given):
    rows = people(ui)
    return w.pick("Who", [(p["name"], f"{p['name']}   {p['full']}") for p in rows], given=given, empty="Nobody is in the directory yet. Type: add a person to the directory")


def scramble(ui, word):
    ok, out = look(ui, "slappasswd", "-T", "/dev/stdin", data=word)
    return out.strip() if ok and out.strip().startswith("{") else None


@action("ldapserver.person")
@guided("Add a person to the directory", "Login name", "Full name", "Email", "Password")
def person(ui, w, target=None, **said):
    if not here(ui):
        return
    rows = people(ui)
    name = w.ask("Login name", "Login name:", given=said.get("person") or said.get("name") or target, check=lambda t: is_person(t) or (f"There is a {t} already." if any(p["name"] == t for p in rows) else None))
    full = w.ask("Full name", "Full name:", name.capitalize())
    mail = w.ask("Email", "Email address:", optional=True, check=lambda t: None if re.fullmatch(r"[^@\s]+@[^@\s]+", t) else "That isn't an email address.")
    word, made = w.password(who=name)
    hashed = scramble(ui, word)
    if not hashed:
        ui.say("Couldn't scramble the password.", bad=True)
        return
    n = max([10000] + [p["id"] for p in rows]) + 1
    text = f"dn: uid={name},ou=people,{base()}\nobjectClass: inetOrgPerson\nobjectClass: posixAccount\nobjectClass: shadowAccount\nuid: {name}\ncn: {full}\nsn: {full.split()[-1]}\nuidNumber: {n}\ngidNumber: 10000\nhomeDirectory: /home/{name}\nloginShell: /bin/bash\nuserPassword: {hashed}\n" + (f"mail: {mail}\n" if mail else "")
    text = plain(text)
    if carry_out(ui, f"Add {name} to the directory?", [change(text, "ldapadd", undo=f"ldapdelete {DO} uid={name},ou=people,{base()}", show=f"ldapadd   (uid={name},ou=people,{base()})")], f"{name} is in the directory.",
                 ["Every server that asks this directory knows this person, from now on."]) and made:
        ui.page("The new person", f"Login     {name}\nPassword  {word}\n\nWrite it down. It isn't shown again.")


def plain(text):
    """LDIF wants everything that isn't simple ASCII as base64."""
    import base64
    out = []
    for ln in text.splitlines():
        k, _, v = ln.partition(": ")
        out.append(ln if v.isascii() and not v.startswith((" ", ":", "<")) else f"{k}:: {base64.b64encode(v.encode()).decode()}")
    return "\n".join(out) + "\n"


@action("ldapserver.password")
@guided("New password in the directory", "Who", "Password")
def password(ui, w, target=None, **said):
    if not here(ui):
        return
    name = pick(ui, w, said.get("person") or target)
    word, made = w.password(who=name)
    hashed = scramble(ui, word)
    text = f"dn: uid={name},ou=people,{base()}\nchangetype: modify\nreplace: userPassword\nuserPassword: {hashed}\n"
    if hashed and carry_out(ui, f"Give {name} a new password?", [change(text, show=f"ldapmodify   (uid={name}, a new password)")], f"{name} has a new password, on every server that asks this directory.", undoable=False) and made:
        ui.page("The new password", f"Login     {name}\nPassword  {word}\n\nWrite it down. It isn't shown again.")


@action("ldapserver.member")
@guided("Groups of the directory", "Who", "Group")
def member(ui, w, target=None, **said):
    if not here(ui):
        return
    name = pick(ui, w, said.get("person") or target)
    groups = [g for g in found(ui, "(objectClass=posixGroup)") if g["cn"] != ["people"]]
    rows = [(g["cn"][0], f"{g['cn'][0]}   " + ("take out" if name in g.get("memberUid", []) else "put in")) for g in groups]
    group = w.pick("Group", rows + [("", "A new group")], given=said.get("group"))
    if not group:
        group = w.ask("New group", "Name of the new group:", check=lambda t: is_group(t) or (f"There is a group {t} already." if t in dict(rows) else None))
        n = max([10000] + [int(g["gidNumber"][0]) for g in groups]) + 1
        dn = f"cn={group},ou=groups,{base()}"
        carry_out(ui, f"Make the group {group} with {name} in it?", [change(f"dn: {dn}\nobjectClass: posixGroup\ncn: {group}\ngidNumber: {n}\nmemberUid: {name}\n", "ldapadd", undo=f"ldapdelete {DO} {dn}", show=f"ldapadd   ({dn})")], f"{name} is in {group}.")
        return
    inside = name in next(g for g in groups if g["cn"] == [group]).get("memberUid", [])
    text = "dn: cn={},ou=groups,{}\nchangetype: modify\n{}: memberUid\nmemberUid: {}\n"
    back = text.format(group, base(), "add" if inside else "delete", name)
    carry_out(ui, f"Take {name} out of {group}?" if inside else f"Put {name} in {group}?", [change(text.format(group, base(), "delete" if inside else "add", name), undo=f"printf %s {q(back)} | ldapmodify {DO}", show=f"ldapmodify   ({group}: {'without' if inside else 'with'} {name})")],
              f"{name} is {'not in' if inside else 'in'} {group}{' any more' if inside else ''}. Servers notice it within minutes.")


@action("ldapserver.remove")
@guided("Remove a person from the directory", "Who")
def remove(ui, w, target=None, **said):
    if not here(ui):
        return
    name = pick(ui, w, said.get("person") or target)
    p = next(p for p in people(ui) if p["name"] == name)
    ok, old = look(ui, "sh", "-c", f"ldapsearch {DO} -LLL -o ldif-wrap=no -b uid={name},ou=people,{base()}", root=True)
    text = "".join(f"dn: cn={g},ou=groups,{base()}\nchangetype: modify\ndelete: memberUid\nmemberUid: {name}\n\n" for g in p["in"]) + f"dn: uid={name},ou=people,{base()}\nchangetype: delete\n"
    keep = f"/var/lib/jpp/ldap-{name}.ldif"
    back = "".join(f"\ndn: cn={g},ou=groups,{base()}\nchangetype: modify\nadd: memberUid\nmemberUid: {name}\n" for g in p["in"])
    whole = re.sub(r"(?m)^(dn: .*)$", r"\1\nchangetype: add", old.strip(), count=1) + "\n" + back
    carry_out(ui, f"Remove {name} from the directory?", [Put(keep, whole, "600", secret=True), change(text, undo=f"ldapmodify {DO} -f {keep}", show=f"ldapmodify   (delete uid={name}, and take it out of {system.many(len(p['in']), 'group')})")], f"{name} can't log in any more on the servers that ask this directory.", ["Home folders on those servers stay."], level=2, name=name)


@action("ldapserver.off")
@guided("Remove the user directory")
def off(ui, w, target=None, **said):
    if not here(ui):
        return
    ui.ready()
    n = len(people(ui))
    keep = f"/var/backups/jpp-directory-{base().replace('dc=', '').replace(',', '.')}.ldif"
    plan = [Run(f"umask 077; slapcat -n 1 > {keep}", show=f"slapcat > {keep}   (keep a copy of everything)"), Run("systemctl disable -q --now slapd"), Run("DEBIAN_FRONTEND=noninteractive apt-get purge -y slapd", timeout=200), Run(f"rm -rf {TLS} {HOLD}"), *router.close(ui, "allow 389/tcp", "allow 636/tcp")]
    carry_out(ui, "Remove the user directory?", plan, f"The directory is gone. A copy of everything is in {keep}.", [f"{n} in it can't log in any more on the servers that ask it."], level=2, name=base(), undoable=False)
