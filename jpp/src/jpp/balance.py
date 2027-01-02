"""Load balancing: the visits of one port are shared between several servers, with haproxy. A server that doesn't
answer gets none until it is back. j++ has a file of its own, /etc/haproxy/jpp.cfg, next to Debian's."""
import csv
import io
import re

from . import network, router, system
from .steps import Put, Run, action, carry_out, guided, is_name, is_port, lines_of, look, need, read, table
from .things import Thing
from .vpn import ago

CONF, EXTRA, SOCKET = "/etc/haproxy/jpp.cfg", "/etc/default/haproxy", "/run/haproxy/admin.sock"
WAYS = {"roundrobin": "In turn, each one the same number", "leastconn": "To the one with the fewest open visits", "source": "The same visitor always to the same server"}


class Group:
    def __init__(self, name, port, kind="tcp", way="roundrobin", check=""):
        """check: how haproxy asks a database, like "mysql-check user jpp_check", or "patroni /primary" for the one that takes changes."""
        self.name, self.port, self.kind, self.way, self.check, self.servers = name, port, kind, way, check, []         # servers: [[name, address, on]]

    def text(self):
        out = [f"listen {self.name}", f"    bind *:{self.port}", f"    mode {self.kind}", f"    balance {self.way}"]
        if self.kind == "http":
            out += ["    option forwardfor", "    option httpchk", "    http-check send meth GET uri /", "    http-check expect rstatus ^[1234]"] + (["    cookie JPPSRV insert indirect nocache httponly"] if self.way == "source" else [])
        elif self.check.startswith("patroni "):
            out += ["    option httpchk", f"    http-check send meth GET uri {self.check.split()[1]}", "    http-check expect status 200", "    default-server on-marked-down shutdown-sessions"]
        else:
            out += [f"    option {self.check or 'tcp-check'}"]
        # when no server is left, haproxy tells it to every open window in the middle of the screen: as an error it only goes into the log
        # redispatch: after a try that failed, the next server gets the visit. Without it a visit that is being tried while its server is marked
        # as down hangs for ever (haproxy 3.0)
        out += ["    option redispatch 1", "    timeout client 5m", "    timeout server 5m", "    no log", "    log /dev/log local0 info err"]
        # fastinter: right after a start haproxy thinks that every server is the main one, until it has asked. So it asks at once, not after 3 seconds
        asks = self.check.startswith("patroni ")
        for n, a, on in self.servers:
            out.append(f"    server {n} {a} check{' port 8008' * asks} inter 3s{' fastinter 500ms' * asks} fall 2 rise 2" + (f" cookie {n}" if self.kind == "http" and self.way == "source" else "") + ("" if on else " disabled"))
        return "\n".join(out) + "\n"


def groups(ui):
    found = []
    for part in re.split(r"(?m)^listen ", read(ui, CONF) or "")[1:]:
        g = Group(part.split()[0], *(re.findall(p, part)[0] for p in (r"bind \*:(\d+)", r"mode (\w+)", r"balance (\w+)")))
        c = re.search(r"option ((?:mysql|pgsql)-check user \w+)|uri (/primary|/replica)", part)
        g.check = "" if not c else c.group(1) or f"patroni {c.group(2)}"
        g.servers = [[n, a, not more.rstrip().endswith("disabled")] for n, a, more in re.findall(r"(?m)^    server (\S+) (\S+)(.*)$", part)]
        found.append(g)
    return found


def store(ui, rows, old=()):
    """Steps that use these groups."""
    text = "# Written by j++. To change it: j++, Local network, Load balancing.\n\n" + "\n".join(g.text() for g in rows)
    extra = read(ui, EXTRA) or ""
    steps = [Put(CONF, text, "644")]
    again = "systemctl reload-or-restart haproxy" if f"-f {CONF}" in extra else "systemctl restart haproxy"           # a reload keeps the old start options
    if "-f /etc/haproxy/jpp.cfg" not in extra:
        m = re.search(r'(?m)^EXTRAOPTS="?([^"\n]*)"?', extra)
        steps.append(Put(EXTRA, (extra[:m.start()] + f'EXTRAOPTS="{(m.group(1) + " ").lstrip()}-f {CONF}"' + extra[m.end():]) if m else extra.rstrip("\n") + f'\n# j++ has a settings file of its own\nEXTRAOPTS="-f {CONF}"\n', "644"))
    doors = [f"allow {g.port}/tcp" for g in rows]
    return steps + [Run(f"haproxy -c -q -f /etc/haproxy/haproxy.cfg -f {CONF}", explain=lambda out: next((re.sub(r"^\[\w+\]\s+\(\d+\) : ", "", ln) for ln in out.splitlines() if "ALERT" in ln), None)),
                    Run("systemctl enable -q haproxy"), Run(again, undo=again), *router.allow(ui, *doors), *router.close(ui, *[f"allow {g.port}/tcp" for g in old if f"allow {g.port}/tcp" not in doors])]


def without(ui, rows, gone):
    """Steps that take groups out. Without any left, haproxy is turned off: it doesn't start with nothing to do."""
    left = [g for g in rows if g not in gone]
    return store(ui, left, gone) if left else [Run("systemctl disable -q --now haproxy", undo="systemctl enable -q --now haproxy"), Run(f"mv {CONF} {CONF}.off && sed -i 's# *-f {CONF}##' {EXTRA}", undo=f"mv {CONF}.off {CONF} && {{ grep -q '^EXTRAOPTS=' {EXTRA} && sed -i 's#^EXTRAOPTS=\"\\(.*\\)\"#EXTRAOPTS=\"\\1 -f {CONF}\"#' {EXTRA} || echo 'EXTRAOPTS=\"-f {CONF}\"' >> {EXTRA}; }}"),
                                              *router.close(ui, *[f"allow {g.port}/tcp" for g in gone])]


def there(ui):
    rows = groups(ui)
    if not rows:
        ui.say("No visits are shared between servers yet. Type: share visits between servers")
    return rows


def pick(ui, w, rows, given=None, name="Which one"):
    n = rows[0].name if len(rows) == 1 and not given else w.pick(name, [(g.name, f"{g.name}   port {g.port}, {system.many(len(g.servers), 'server')}") for g in rows], given=given)
    return next(g for g in rows if g.name == n)


def servers_check(kind_port):
    def check(text):
        for t in re.split(r"[,\s]+", text.strip()):
            m = re.fullmatch(r"([\w.-]+)(?::(\d+))?", t)
            if not m or m.group(2) and is_port(m.group(2)):
                return f"{t}: like 10.0.0.5, or 10.0.0.5:8080 with another port"
        return None
    return check


def with_port(t, port):
    return t if ":" in t else f"{t}:{port}"


def name_for(g, address):
    base = re.sub(r"[^\w.-]", "-", address.split(":")[0])
    names = [s[0] for s in g.servers]
    n, name = 2, base
    while name in names:
        name, n = f"{base}-{n}", n + 1
    return name


@action("balance.add")
@guided("Share visits between servers", "Name", "Port", "What comes there", "Servers", "How")
def add(ui, w, target=None, **said):
    rows = groups(ui)
    name = w.ask("Name", "A name for it, like shop:", check=lambda t: is_name(t) or (f"{t} is here already." if t in [g.name for g in rows] else None))
    port = w.ask("Port", "Visitors come to which port of this server?", "80", check=is_port, given=said.get("port"))
    kind = w.pick("What comes there", [("http", "A website without https (http)"), ("tcp", "Something else, like https, a database or mail. It goes through as it is")], given=None if port in ("80", "8080") else "tcp" if port in ("443", "3306", "5432", "25", "993", "465", "587", "22") else None)
    text = w.ask("Servers", "The servers that do the work, with a space between them, like: 10.0.0.5 10.0.0.6", check=servers_check(port))
    way = w.pick("How", list(WAYS.items()))
    if kind == "http" and way == "source":
        pass                        # a cookie does it, which also works when many visitors share one address
    used = next((p for p in network.listening(ui) if str(p[0]) == port and p[2] != "haproxy"), None)
    if used:
        ui.say(f"Port {port} is used by {used[2]} on this server. Take another port, or stop {used[2]} first.", bad=True)
        return
    if not need(ui, "haproxy", "haproxy shares visits between servers.", "haproxy"):
        return
    g = Group(name, port, kind, way)
    for t in re.split(r"[,\s]+", text.strip()):
        a = with_port(t, port)
        g.servers.append([name_for(g, a), a, True])
    if carry_out(ui, f"Share the visits of port {port} between {system.many(len(g.servers), 'server')}?", store(ui, [*rows, g]), f"Visits of port {port} are shared between {' and '.join(s[1] for s in g.servers)}.",
                 ["A server that doesn't answer gets no visits until it is back."] + (["The certificates stay on the servers. This server doesn't look into https."] if port == "443" else [])):
        ui.live.refresh()


def state_of(ui):
    """{(group, server): (state, visits now, visits altogether, since)}. ASKED: it answered, but it isn't the one that gets these visits."""
    ok, out = look(ui, "python3", "-c", f"import socket; s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect({SOCKET!r}); s.sendall(b'show stat\\n'); print(b''.join(iter(lambda: s.recv(65536), b'')).decode())", root=True)
    found = {}
    if ok and "pxname" in out:
        for r in csv.DictReader(io.StringIO(out[out.index("pxname"):])):
            found[(r["pxname"], r["svname"])] = ("ASKED" if r["status"].startswith("DOWN") and r.get("check_status", "").lstrip("* ") == "L7STS" else r["status"], r["scur"], r["stot"], r["lastchg"])
    return found


@action("balance.status")
def status(ui, target=None):
    rows = there(ui)
    if not rows:
        return
    now = state_of(ui)
    words = {"UP": "works", "DOWN": "DOESN'T ANSWER", "ASKED": "DOESN'T ANSWER", "MAINT": "taken out", "DRAIN": "taken out", "no check": "?"}
    out, things = [], []
    if system.is_active("haproxy") != "active":
        out += ["haproxy is off. Type: start haproxy", ""]
    for g in rows:
        out += [f"## {g.name}: port {g.port}", ""]
        lines = []
        for n, a, on in g.servers:
            st, cur, tot, since = now.get((g.name, n), ("?", "", "", ""))
            word = next((v for k, v in words.items() if st.startswith(k)), "?")
            if st == "ASKED" and g.check.startswith("patroni "):        # these two addresses are for the main one, and for the copies
                word = "waits (it isn't the main one)" if g.check.endswith("/primary") else "waits (it isn't a copy)"
            lines.append((n, a, word, f"{cur} now, {tot} altogether" if tot else "", f"since {ago(int(since))}".replace(" ago", "") if since.isdigit() else ""))
        t = table(lines)
        things += [None] * (len(out) - len(things)) + [Thing("balanced", n, title=at, group=g.name, on=on) for n, at, on in g.servers]
        out += [*t.splitlines(), "", WAYS[g.way], ""]
    ui.page("Shared visits", "\n".join(out), things=things)


@action("balance.server")
@guided("Add a server that shares the work", "Which one", "Server")
def server(ui, w, target=None, **said):
    rows = there(ui)
    if not rows:
        return
    g = pick(ui, w, rows, target)
    usual = g.servers[0][1].split(":")[1] if g.servers else g.port
    t = w.ask("Server", f"Its address, like 10.0.0.7, or with another port than {usual}: 10.0.0.7:8080", given=said.get("ip"), check=lambda t: servers_check(usual)(t) or ("One server, please." if len(t.split()) > 1 else "It is in there already." if with_port(t, usual) in [s[1] for s in g.servers] else None))
    a = with_port(t, usual)
    g.servers.append([name_for(g, a), a, True])
    carry_out(ui, f"Give visits of {g.name} to {a} too?", store(ui, rows), f"{a} gets visits of {g.name} too.")


def pick_server(ui, w, rows, target, group):
    pairs = [((g.name, s[0]), g, s) for g in rows for s in g.servers if not group or g.name == group]
    key = w.pick("Which server", list(zip([k for k, _, _ in pairs], lines_of([(g.name, s[0], s[1], "" if s[2] else "taken out") for _, g, s in pairs]))), given=next((k for k, _, _ in pairs if k[1] == target), None))
    return next((g, s) for k, g, s in pairs if k == key)


@action("balance.pause")
@guided("Take a server out, or put it back", "Which server")
def pause(ui, w, target=None, **said):
    rows = there(ui)
    if not rows:
        return
    g, s = pick_server(ui, w, rows, target, said.get("group"))
    if s[2] and sum(1 for x in g.servers if x[2]) == 1:
        ui.say(f"{s[0]} is the only server that still does the work of {g.name}. Put another one back first.", bad=True)
        return
    s[2] = not s[2]
    carry_out(ui, f"{'Give visits to' if s[2] else 'Give no visits to'} {s[0]}{' again' if s[2] else ' for now'}?", store(ui, rows), f"{s[0]} {'gets visits again' if s[2] else 'gets no new visits. You can work on it now'}.", [] if s[2] else ["The others do its work."])


@action("balance.unserver")
@guided("Remove a server from the sharing", "Which server")
def unserver(ui, w, target=None, **said):
    rows = there(ui)
    if not rows:
        return
    g, s = pick_server(ui, w, rows, target, said.get("group"))
    if len(g.servers) == 1:
        ui.say(f"It is the only server of {g.name}. To take everything away, type: stop sharing visits", bad=True)
        return
    g.servers.remove(s)
    carry_out(ui, f"Take {s[1]} out of {g.name} for good?", store(ui, rows), f"{s[1]} gets no visits of {g.name} any more.")


@action("balance.remove")
@guided("Stop sharing visits", "Which one")
def remove(ui, w, target=None, **said):
    rows = there(ui)
    if not rows:
        return
    g = pick(ui, w, rows, target)
    plan = without(ui, rows, [g])
    carry_out(ui, f"Stop sharing the visits of {g.name}?", plan, f"Port {g.port} of this server doesn't answer any more.", ["The servers themselves keep running. Visitors must reach them another way now."])


