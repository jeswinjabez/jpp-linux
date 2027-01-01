"""Two servers with one shared address, with keepalived. One of them has the address. When it fails, the other one
takes it within a few seconds, so visitors go on. Afterwards the address stays where it is, until somebody moves it."""
import base64
import ipaddress
import json
import re
import socket

from . import network, router, servers, system
from .steps import Put, Run, action, carry_out, guided, look, need, read, table
from .things import Thing

CONF = "/etc/keepalived/keepalived.conf"
OLD = CONF + ".before-jpp"
WATCHABLE = ("haproxy", "nginx", "apache2", "mariadb", "mysql", "postgresql", "redis-server", "docker", "k3s", "postfix", "dovecot", "smbd", "nfs-server", "squid", "dnsmasq")
STATES = {"MASTER": "has the address", "BACKUP": "ready to take over", "FAULT": "CAN'T TAKE IT: what must work doesn't", "off": "OFF"}


class Pair:
    """What the settings say. here/there: {card, ip}."""

    def __init__(self, text):
        first = dict(re.findall(r"(?m)^#: (\w+) (.+)$", text))
        self.peer, self.here, self.there = first["peer"], json.loads(first["here"]), json.loads(first["there"])
        self.address = re.findall(r"virtual_ipaddress \{\s+(\S+)", text)[0]
        self.number = int(re.findall(r"virtual_router_id (\d+)", text)[0])
        self.watch = re.findall(r"is-active --quiet (\S+?)\"", text)


def settings(peer, here, there, address, number, watch, level):
    """The text for one of the two. Both ask to have the address the same way; level only counts when both start at once."""
    out = ["# Written by j++. To change it: j++, Local network, Load balancing.", f"#: peer {peer}", f"#: here {json.dumps(here)}", f"#: there {json.dumps(there)}", "",
           "global_defs {", "    enable_script_security", "    script_user root", "}", ""]
    for name in watch:
        out += [f"vrrp_script {re.sub(r'[^a-z0-9]', '_', name)} {{", f'    script "/usr/bin/systemctl is-active --quiet {name}"', "    interval 2", "    fall 2", "    rise 2", "}", ""]
    out += ["vrrp_instance shared {", "    state BACKUP", "    nopreempt", f"    interface {here['card']}", f"    virtual_router_id {number}", f"    priority {level}", "    advert_int 1",
            f"    unicast_src_ip {here['ip']}", "    unicast_peer {", f"        {there['ip']}", "    }", "    virtual_ipaddress {", f"        {address} dev {here['card']}", "    }"]
    if watch:
        out += ["    track_script {", *[f"        {re.sub(r'[^a-z0-9]', '_', n)}" for n in watch], "    }"]
    return "\n".join([*out, "}"]) + "\n"


def pair(ui):
    text = read(ui, CONF) or ""
    try:
        return Pair(text) if "#: peer " in text else None
    except (KeyError, IndexError, ValueError):
        return None


def there(ui):
    p = pair(ui)
    if not p:
        ui.say("No other server takes over yet. Type: let a second server take over")
    return p


def the_peer(ui, p):
    s = next((s for s in servers.load() if s["name"] == p.peer), None)
    if not s:
        ui.say(f"{p.peer} isn't in the list of servers any more. Type: add a server", bad=True)
    return s


# what a server says about itself: its state, the watched services that are off, does it have the address
ASK = "systemctl is-active --quiet keepalived || { echo state off; exit 0; }; echo state $(journalctl -u keepalived -o cat --no-pager -n 400 | grep -o 'Entering [A-Z]* STATE' | tail -1 | cut -d' ' -f2); " \
      "ip -o addr show | grep -qF ' %s ' && echo address; for s in %s; do systemctl is-active --quiet $s || echo off $s; done"


def state(ui, p, server=None):
    """(state word, has the address, [services that are off]) of this server, or of the other one."""
    script = ASK % (p.address, " ".join(p.watch) or "''") if p.watch else ASK.split("; for s in")[0] % p.address
    if server:
        code, out = servers.on(server, script, True, 20)
    else:
        ok, out = look(ui, "sh", "-c", script, root=True)
        code = 0
    if code != 0 and "state" not in out:
        return "DOESN'T ANSWER", False, []
    word = (re.findall(r"(?m)^state (\S+)", out) or ["?"])[0]
    return STATES.get(word, "starting"), bool(re.search(r"(?m)^address$", out)), re.findall(r"(?m)^off (\S+)", out)


@action("standby.status")
def status(ui, target=None):
    p = there(ui)
    if not p:
        return
    s = next((s for s in servers.load() if s["name"] == p.peer), None)
    rows = [("this server", p.here["ip"], *state(ui, p)), (p.peer, p.there["ip"], *(state(ui, p, s) if s else ("not in the list of servers", False, [])))]
    text = table([(n, ip, word, "HERE NOW" if has else "", ", ".join(f"{o} is off" for o in off)) for n, ip, word, has, off in rows], of=[Thing("standby", n) for n, *_ in rows])
    both = [r[0] for r in rows if r[3]]
    more = [f"Shared address: {p.address.split('/')[0]}", "It moves when the server that has it fails" + (f", or when {' or '.join(p.watch)} stops there." if p.watch else ".")]
    if len(both) == 2:
        more += ["", "BOTH have the address. They can't hear each other: is a firewall between them?"]
    elif not both:
        more += ["", "NOBODY has the address right now, so visitors can't reach it."]
    ui.page("Who has the shared address", text + "\n\n" + "\n".join(more))


def free_address(ui, card, net):
    def check(text):
        try:
            a = ipaddress.ip_address(text)
        except ValueError:
            return "An address, like 192.168.1.50"
        if a not in net or a in (net.network_address, net.broadcast_address):
            return f"It must be one of {net}, the network both servers are in."
        ok, out = look(ui, "ping", "-c", "1", "-W", "1", text)
        if ok:
            return f"{text} is used already. Take a free one."
        return None
    return check


@action("standby.setup")
@guided("A second server takes over", "Second server", "Shared address", "What must work")
def setup(ui, w, target=None, **said):
    if pair(ui):
        ui.say("That is set up already. Type: who has the shared address")
        return
    s = servers.pick(ui, w, said.get("server") or target, name="Second server", one=True)
    ok, out = look(ui, "ip", "-j", "route", "get", s["host"]) if re.fullmatch(r"[\d.]+", s["host"]) else (False, "")
    if not ok:
        got, names = look(ui, "getent", "ahostsv4", s["host"])
        ok, out = look(ui, "ip", "-j", "route", "get", names.split()[0]) if got and names.split() else (False, "")
    way = json.loads(out)[0] if ok and out.startswith("[") else {}
    if not way.get("prefsrc") or way.get("gateway") or way.get("dev") == "lo":
        ui.say(f"{s['name']} isn't in the same network as this server. A shared address only works between two servers in one network.", bad=True)
        return
    here, other = {"card": way["dev"], "ip": way["prefsrc"]}, way["dst"]
    net = next((ipaddress.ip_network(f"{a['local']}/{a['prefixlen']}", strict=False) for c in network.cards(ui) if c["ifname"] == way["dev"] for a in c.get("addr_info", []) if a["local"] == way["prefsrc"]), None)
    code, out = servers.on(s, f"ip -o -4 addr show | awk '$4 ~ /^{re.escape(other)}\\// {{print $2}}'; command -v apt-get >/dev/null || echo NODEB; cat {CONF} 2>/dev/null | head -1", True, 25)
    if code or not out.split() or "NODEB" in out:
        ui.say(f"{s['name']}: {servers.reason(s, code, out) or 'it is no Debian server, or I may not do admin work there.'}", bad=True)
        return
    there_ = {"card": out.split()[0].split("@")[0], "ip": other}
    address = w.ask("Shared address", f"A free address in {net}, which both servers use. Your visitors go to this one from now on.", check=free_address(ui, way["dev"], net)) + f"/{net.prefixlen}"
    on = [n for n in WATCHABLE if system.is_active(n) == "active"]
    value = w.pick("What must work", [((), "Only the server itself: the other one takes over when it is off or broken")] + ([(tuple(on), " and ".join(on) + ", all of them")] if 1 < len(on) < 4 else []) + [((n,), f"{n} too: the other one also takes over when {n} stops here") for n in on])
    if not need(ui, "keepalived", "keepalived moves the shared address to the other server when one fails.", "keepalived"):
        return
    number = int(ipaddress.ip_address(address.split("/")[0])) % 254 + 1
    mine = settings(s["name"], here, there_, address, number, list(value), 110)
    theirs = settings(socket.gethostname(), there_, here, address, number, list(value), 100)
    code64 = base64.b64encode(theirs.encode()).decode()
    door = "ufw allow proto vrrp from {}"
    put = (f"export DEBIAN_FRONTEND=noninteractive; dpkg -s keepalived >/dev/null 2>&1 || {{ apt-get update -q; apt-get -o DPkg::Lock::Timeout=600 install -y keepalived; }} || exit 1; [ -e {CONF} ] && [ ! -e {OLD} ] && cp -p {CONF} {OLD}; "
           f"echo {code64} | base64 -d > {CONF} && keepalived -t -f {CONF} && systemctl enable -q keepalived && systemctl restart keepalived || exit 1; command -v ufw >/dev/null && {door.format(here['ip'])}; true")
    off = f"systemctl disable -q --now keepalived; rm -f {CONF}; [ ! -e {OLD} ] || mv {OLD} {CONF}; command -v ufw >/dev/null && ufw delete allow proto vrrp from {here['ip']}; true"
    plan = [Put(CONF, mine, "644"), Run(f"keepalived -t -f {CONF}"), Run("systemctl enable -q keepalived"), Run("systemctl restart keepalived", undo="systemctl disable -q --now keepalived"),
            *router.allow(ui, f"allow proto vrrp from {there_['ip']}"),
            Run(servers.far(s, put), undo=servers.far(s, off), show=f"(on {s['name']}) apt-get install keepalived, the same settings, systemctl restart keepalived", timeout=600)]
    plan.append(Run(f"for i in $(seq 12); do ip -o addr show | grep -qF ' {address} ' && exit 0; sleep 1; done; echo 'Nobody took the address.'; exit 1", show=f"ip addr show   (until {address.split('/')[0]} is there)"))
    carry_out(ui, f"Let {s['name']} take over when this server fails?", plan, f"Visitors use {address.split('/')[0]} from now on. If this server fails, {s['name']} has the address within about 4 seconds.",
              ["Both servers need the same websites, settings and data. j++ doesn't copy them: type copy a file to all servers, or set up a live copy of the database.", "Let your domain point to the shared address."])


@action("standby.move")
@guided("Move the shared address to the other server")
def move(ui, w, target=None, **said):
    p = there(ui)
    s = p and the_peer(ui, p)
    if not s:
        return
    word, has, _ = state(ui, p)
    word2, has2, off = state(ui, p, s)
    to, word = (s["name"], word2) if has else ("this server", word)
    if word != STATES["BACKUP"]:
        ui.say(f"{to} can't take it: {word[0].lower() + word[1:]}{' (' + ', '.join(off) + ' is off)' if off and has else ''}.", bad=True)
        return
    line, a = "systemctl restart keepalived", p.address
    wait = f"for i in $(seq 12); do ip -o addr show | grep -qF ' {a} ' {'|| exit 0' if has else '&& exit 0'}; sleep 1; done; exit 1"
    first = line if has else servers.far(s, line)
    back = servers.far(s, line) if has else line
    carry_out(ui, f"Move {a.split('/')[0]} to {to}?", [Run(first, undo=back, show=line if has else f"(on {s['name']}) {line}"), Run(wait, show="ip addr show")], f"{to} has {a.split('/')[0]} now.", ["Good before you work on a server. Open connections end, new ones go there."])


@action("standby.watch")
@guided("What must work, so that a server keeps the address", "What must work")
def watch(ui, w, target=None, **said):
    p = there(ui)
    s = p and the_peer(ui, p)
    if not s:
        return
    on = [n for n in WATCHABLE if system.is_active(n) == "active" or n in p.watch]
    text = w.ask("What must work", f"Names of services, with a space between them, or - for none. Running here: {' '.join(on) or 'none of the usual ones'}", default=" ".join(p.watch) or "-",
                 check=lambda t: None if t == "-" else next((f"There is no service {n} here." for n in t.split() if not re.fullmatch(r"[\w@.-]+", n) or not system.unit_exists(n)), None))
    new = [] if text == "-" else text.split()
    if new == p.watch:
        ui.say("Nothing was changed.")
        return
    mine, theirs = settings(p.peer, p.here, p.there, p.address, p.number, new, 110), settings(socket.gethostname(), p.there, p.here, p.address, p.number, new, 100)
    old = settings("the other one", p.there, p.here, p.address, p.number, p.watch, 100)
    again = "systemctl reload keepalived"

    def there_(t):
        return servers.far(s, f"echo {base64.b64encode(t.encode()).decode()} | base64 -d > {CONF} && keepalived -t -f {CONF} && {again}")
    carry_out(ui, "Change what must work?", [Put(CONF, mine, "644"), Run(f"keepalived -t -f {CONF}"), Run(there_(theirs), undo=there_(old), show=f"(on {s['name']}) the same settings, {again}"), Run(again, undo=again)],
              f"The other server also takes over when {' or '.join(new)} stops." if new else "The other server takes over only when the whole server fails.", ["It must run on both servers. A server where it is off can't have the address."] if new else [])


@action("standby.remove")
@guided("Stop taking over")
def remove(ui, w, target=None, **said):
    p = there(ui)
    if not p:
        return
    s = next((s for s in servers.load() if s["name"] == p.peer), None)
    stop = f"systemctl disable -q --now keepalived; mv {CONF} {CONF}.off; [ ! -e {OLD} ] || mv {OLD} {CONF}; command -v ufw >/dev/null && ufw delete allow proto vrrp from %s >/dev/null; true"
    start = f"mv {CONF}.off {CONF}; systemctl enable -q --now keepalived; command -v ufw >/dev/null && ufw allow proto vrrp from %s >/dev/null; true"
    plan = [Run(stop % p.there["ip"], undo=start % p.there["ip"], show="systemctl disable --now keepalived")]
    if s:
        plan.append(Run(servers.far(s, stop % p.here["ip"]), undo=servers.far(s, start % p.here["ip"]), show=f"(on {s['name']}) systemctl disable --now keepalived", fine=True))
    carry_out(ui, f"Stop taking over? Nobody has {p.address.split('/')[0]} any more", plan, f"{p.address.split('/')[0]} is gone. Each server only has its own address.", [f"Visitors who use {p.address.split('/')[0]} can't reach anything there any more.", *([] if s else [f"{p.peer} isn't in the list of servers, so do the same there yourself."])], level=2)


