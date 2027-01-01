"""Network: capture traffic, who uses the network, the speed between two servers, slower on purpose,
a name for a changing address (dynamic DNS), waking computers, and the way out through a web proxy."""
import collections
import glob
import ipaddress
import json
import os
import re
import socket
import time

from . import folders, places, system
from .network import cards, main_card, pick_card
from .steps import Put, Run, action, carry_out, guided, is_domain, is_host, is_port, is_url, lines_of, look, need, q, read, table
from .things import Thing
from .units import AGAIN, UNITS, Quiet, timed, untimed

# ---------- capture ----------

CAPTURES = "/var/lib/jpp/captures"


@action("cap.start")
@guided("Capture traffic", "Which card", "What", "How long")
def capture(ui, w, target=None, **said):
    names = [c["ifname"] for c in cards(ui, True)]
    main = main_card(ui)[0]
    card = w.pick("Which card", [("any", "All of them")] + [(n, n + ("   (the internet comes through it)" if n == main else "")) for n in names], given=said.get("card") or target)
    ip, port = said.get("ip") or said.get("host"), said.get("port")
    what = w.pick("What", [("all", "Everything"), ("host", "Only with one address"), ("port", "Only one port"), ("dns", "Only questions for names (DNS)"), ("web", "Only websites (ports 80 and 443)")], given="host" if ip else "port" if port else None)
    rule = {"dns": "port 53", "web": "port 80 or port 443"}.get(what, "")
    if what == "host":
        rule = "host " + w.ask("Address", "Which address or name?", given=ip, check=is_host)
    elif what == "port":
        rule = "port " + w.ask("Port", "Which port?", given=port, check=is_port)
    here = os.environ.get("SSH_CONNECTION", "").split()
    if len(here) == 4 and what != "host":           # your own window would fill it
        rule = f"{f'({rule}) and ' if rule else ''}not (host {here[0]} and port {here[1]})"
    seconds = w.pick("How long", [("30", "Half a minute"), ("120", "2 minutes"), ("600", "10 minutes"), ("0", "Until I press Ctrl+C")])
    if not need(ui, "tcpdump", "tcpdump shows what goes through a network card.", lean=True):
        return
    file = f"{CAPTURES}/{time.strftime('%Y%m%d-%H%M%S')}.pcap"
    limit = f"timeout -s INT {seconds} " if seconds != "0" else ""
    ui.interactive(f"install -d -m 750 {CAPTURES}; echo 'Capturing. It goes on the screen and into a file. Ctrl+C stops it.'; "
                   f"{limit}tcpdump -i {q(card)} -nn -l -U -C 100 -W 1 --print -Z root -w {q(file)} {q(rule)} 2>&1 | cut -c1-200; true", root=True, note="Ctrl+C stops it.")
    ok, out = look(ui, "sh", "-c", f"f=$(ls {file}* 2>/dev/null | head -1); [ -n \"$f\" ] && {{ [ \"$f\" = {file} ] || mv \"$f\" {file}; }}; stat -c %s {file}", root=True)
    if ok and int(out.split()[0]) > 24:
        ui.say("It is kept. To read it: show the captures. For the program Wireshark, copy the file " + file)
    else:
        ui.say("Nothing came through in that time.")


def packets(ui, file, more=""):
    ok, out = look(ui, "sh", "-c", f"tcpdump -nn -tttt -r {q(file)} {more} 2>/dev/null | head -n 3000", root=True, timeout=60)
    return out


def recorded(ui):
    """[(file, size)] of the captures, newest first."""
    ok, out = look(ui, "sh", "-c", f"cd {CAPTURES} 2>/dev/null && ls -1t *.pcap | xargs -r stat -c '%n %s'", root=True)
    return [ln.split() for ln in out.splitlines() if len(ln.split()) == 2 and ln.split()[1].isdigit()]


@action("cap.list")
@guided("Captured traffic", "Which one")
def captures(ui, w, target=None, **said):
    rows = recorded(ui)
    texts = lines_of([(f"{n[6:8]}.{n[4:6]}. {n[9:11]}:{n[11:13]}", system.gigabytes(int(s))) for n, s in rows])
    if len(rows) > 1 and not target:
        folders.listed(ui, places.Saved("Captured traffic", lambda ui: [folders.Tile(n, "other", int(s), path=f"{CAPTURES}/{n}", thing=Thing("capture", n)) for n, s in recorded(ui)], "Nothing is captured any more.", ("Network",), where=CAPTURES))
        return
    name = w.pick("Which one", list(zip([r[0] for r in rows], texts)), given=target, empty="Nothing was captured yet. Type: capture traffic")
    text = packets(ui, f"{CAPTURES}/{name}")
    pairs = collections.Counter()
    for a, b in re.findall(r"IP6? (\S+) > (\S+):", text):
        pairs[" and ".join(sorted(re.sub(r"^(\d+(?:\.\d+){3}|[^.]*:[^.]*)\.(\d+)$", r"\1 port \2", x) for x in (a, b)))] += 1
    asked = collections.Counter(re.findall(r"\b(?:A|AAAA)\? (\S+?)\.? ", text))
    head = "## Who talked the most\n\n" + table([(str(n), k) for k, n in pairs.most_common(12)], ["Packets", ""])
    if asked:
        head += "\n\n## Names that were looked up\n\n" + "\n".join(f"{n:>5}  {k}" for k, n in asked.most_common(12))
    ui.page("Captured traffic", (head + "\n\n## Every packet\n\n" + re.sub(r"(?m)^\d{4}-\d\d-\d\d ", "", text)) if text.strip() else "It is empty.", things=Thing("capture", name))


@action("cap.remove")
@guided("Delete captures", "Which one")
def capture_gone(ui, w, target=None, **said):
    ok, out = look(ui, "sh", "-c", f"cd {CAPTURES} 2>/dev/null && ls -1t *.pcap", root=True)
    name = w.pick("Which one", out.split() + [("*", "All of them")] if ok and out.split() else [], given=target, empty="Nothing was captured.")
    carry_out(ui, f"Delete {'all captures' if name == '*' else name}?", [Run(f"rm -f {CAPTURES}/{'*.pcap' if name == '*' else q(name)}")], "Deleted.", ["This can't be undone."], undoable=False)


# ---------- who uses the network ----------

@action("net.programs")
def programs(ui, target=None):
    ui.ready()
    if not need(ui, "nethogs", "nethogs measures how much each program sends and gets.", lean=True):
        return
    ui.say("Measuring for 10 seconds...")
    ok, out = look(ui, "nethogs", "-t", "-c", "6", "-d", "2", root=True, timeout=40)
    seen = {}
    for part in out.split("Refreshing:")[1:]:
        for ln in part.splitlines():
            m = re.match(r"(.+)/(\d+)/(\d+)\t([\d.]+)\t([\d.]+)$", ln)
            if m and (float(m.group(4)) or float(m.group(5))):
                a = seen.setdefault((m.group(1), m.group(2)), [0, 0, 0])
                a[0] += float(m.group(4))
                a[1] += float(m.group(5))
                a[2] += 1
    rows = []
    for (name, pid), (up, down, n) in sorted(seen.items(), key=lambda x: -(x[1][0] + x[1][1])):
        rows.append((os.path.basename(name.split()[0]) if not name.startswith("unknown") else "a connection that just ended", pid if pid != "0" else "", f"{down / 5:.1f} KB/s", f"{up / 5:.1f} KB/s", name[:60]))
    ui.page("Who uses the network", table(rows, ["Program", "Number", "Gets", "Sends", ""], of=lambda r: Thing("process", r[1], title=r[0]) if r[1] else None) or "No program sent or got anything in these 10 seconds.")


# ---------- the speed between two servers ----------

@action("net.between")
@guided("Speed between two servers", "Which server", "Port")
def between(ui, w, target=None, **said):
    from .servers import load, on
    rows = {s["name"]: s for s in load()}
    known = list(rows)
    where = w.pick("Which server", [(n, n) for n in known] + [("", "Another one, where I start it myself")], given=said.get("server") if said.get("server") in known else None) if known else ""
    host = said.get("ip") or said.get("host") if not where else ""
    host = host or ("" if where else w.ask("Address", "Its address. Type there first: iperf3 -s", check=is_host))
    if not need(ui, "iperf3", "iperf3 measures the speed between two servers.", lean=True):
        return
    ui.ready()
    if where:
        ui.say(f"Starting the other end on {where}...")
        host = rows[where]["host"]
        code, out = on(rows[where], "command -v iperf3 >/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends iperf3 >/dev/null 2>&1; (timeout 60 iperf3 -s -1 -p 5299 >/dev/null 2>&1 &) ; (timeout 60 iperf3 -s -1 -p 5298 >/dev/null 2>&1 &) ; sleep 1; command -v iperf3", True, 240)
        if code != 0:
            ui.fail(f"The other end didn't start on {where}", out)
            return
    results = []
    for text, flag, port in (("From here to there", "", "5299"), ("From there to here", "-R", "5298")):
        ui.say(f"{text}, 6 seconds...")
        ok, out = look(ui, "sh", "-c", f"iperf3 -c {q(host)} -p {port if where else 5201} -t 6 -J {flag}", timeout=40)
        try:
            end = json.loads(out)
            if end.get("error"):
                raise ValueError(end["error"])
            speed = end["end"]["sum_received"]["bits_per_second"] / 1e6
            again = end["end"]["sum_sent"].get("retransmits")
            results.append((text, f"{speed / 1000:.2f} Gbit/s" if speed >= 1000 else f"{speed:.0f} Mbit/s", f"{speed / 8:.0f} MB each second", f"{again} packets sent twice" if again else ""))
        except (ValueError, KeyError) as e:
            ui.fail("That didn't work", f"{e}\n\nPort {port if where else 5201} must be open in the firewall of the other server.")
            return
    ping = re.search(r"= [\d.]+/([\d.]+)/", look(ui, "ping", "-c", "4", "-i", "0.3", host)[1])
    ui.page(f"Speed to {where or host}", table(results) + (f"\n\nAn answer takes {float(ping.group(1)):.1f} thousandths of a second." if ping else "") + "\n\nA cable for 1 Gbit/s gives about 940 Mbit/s at most.")


# ---------- slower on purpose ----------

LIMIT = "jpp-net-limit"


def limits():
    out = {}
    for f in glob.glob(f"{UNITS}/{LIMIT}-*.service"):
        m = re.search(r"# limit (\S+) (\S+) (\S+)", system_text(f))
        if m:
            out[m.group(1)] = (m.group(2), m.group(3))
    return out


def system_text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


@action("net.limit")
@guided("Limit the network speed", "Which card", "Sending", "Getting")
def limit(ui, w, target=None, **said):
    card = pick_card(ui, w, given=said.get("card") or target)
    now = limits().get(card, ("0", "0"))

    def check(t):
        return None if re.fullmatch(r"\d+(\.\d+)?", t) and (float(t) == 0 or 0.1 <= float(t) <= 100000) else "A number of Mbit/s, like 50. 0 means no limit."
    up = w.ask("Sending", "The most it may send, in Mbit/s. 0 means no limit:", now[0], check=check)
    down = w.ask("Getting", "The most it may get, in Mbit/s. 0 means no limit:", now[1], check=check)
    unit = f"{LIMIT}-{card}"
    if float(up) == float(down) == 0:
        if card not in limits():
            ui.say(f"{card} has no limit, and it stays like that.")
            return
        carry_out(ui, f"No limit for {card} any more?", [Run(f"systemctl disable -q --now {unit}", undo=f"systemctl enable -q --now {unit}"), Run(f"mv {UNITS}/{unit}.service /var/lib/jpp/{unit}.service", undo=f"mv /var/lib/jpp/{unit}.service {UNITS}/{unit}.service"),
                                                         Run(AGAIN, undo=AGAIN)], f"{card} is as fast as it can be again.")
        return

    def rate(t):
        return f"{int(float(t) * 1000)}kbit"

    def burst(t):
        return max(4000, int(float(t) * 1e6 / 8 / 100))
    c = q(card)
    start = [f"-/usr/sbin/tc qdisc del dev {c} root", f"-/usr/sbin/tc qdisc del dev {c} ingress"]
    if float(up):
        start.append(f"/usr/sbin/tc qdisc add dev {c} root tbf rate {rate(up)} burst {burst(up)} latency 60ms")
    if float(down):
        start += [f"/usr/sbin/tc qdisc add dev {c} handle ffff: ingress", f"/usr/sbin/tc filter add dev {c} parent ffff: protocol all prio 1 matchall action police rate {rate(down)} burst {burst(down) * 2} conform-exceed drop"]
    text = (f"# Made with j++.\n# limit {card} {up} {down}\n[Unit]\nDescription=Limits the speed of {card} (j++)\nAfter=network-online.target\nWants=network-online.target\n\n[Service]\nType=oneshot\nRemainAfterExit=yes\n" + "".join(f"ExecStart={x}\n" for x in start) +
            f"ExecStop=-/usr/sbin/tc qdisc del dev {c} root\nExecStop=-/usr/sbin/tc qdisc del dev {c} ingress\n\n[Install]\nWantedBy=multi-user.target\n")
    refresh = f"systemctl daemon-reload; systemctl restart {unit} 2>/dev/null || true"
    carry_out(ui, f"Limit {card}?", [Put(f"{UNITS}/{unit}.service", text, "644"), Run(refresh if card in limits() else AGAIN, undo=refresh if card in limits() else AGAIN), Run(f"systemctl enable -q {unit}; systemctl restart {unit}", undo=None if card in limits() else f"systemctl disable -q --now {unit}")],
              f"{card} sends {f'at most {up} Mbit/s' if float(up) else 'without a limit'} and gets {f'at most {down} Mbit/s' if float(down) else 'without a limit'}.", ["It counts for everything on this card, also for your own connection. It stays after a restart."])


# ---------- a name for a changing address ----------

DYN = "/etc/jpp/dyndns"
# name: (title, address that is called, what the "name" is, what the "password" is)
HELPERS = {
    "duckdns": ("DuckDNS   (free)", "https://www.duckdns.org/update?domains={short}&token={word}&ip={ip}", None, "The token, at the top of its website"),
    "noip": ("No-IP", "https://dynupdate.no-ip.com/nic/update?hostname={domain}&myip={ip}", "Your name or mail address there", "Your password there"),
    "dynu": ("Dynu", "https://api.dynu.com/nic/update?hostname={domain}&myip={ip}", "Your name there", "Your password there"),
    "desec": ("deSEC   (free)", "https://update.dedyn.io/?hostname={domain}&myipv4={ip}", "@domain", "The token from its website"),
    "strato": ("Strato", "https://dyndns.strato.com/nic/update?hostname={domain}&myip={ip}", "Your domain there", "The DynDNS password"),
    "ovh": ("OVH", "https://www.ovh.com/nic/update?system=dyndns&hostname={domain}&myip={ip}", "The DynHost name", "Its password"),
    "cloudflare": ("Cloudflare", "", None, "An API token that may edit the DNS of the domain"),
    "own": ("Another one, with an address to call", "", "Your name there, if it needs one", "The password, if it needs one"),
}


def dyn_list():
    out = {}
    for f in sorted(glob.glob(f"{DYN}/*.state")):
        try:
            with open(f) as h:
                out[os.path.basename(f)[:-6]] = json.load(h)
        except (OSError, ValueError):
            pass
    return out


@action("dyndns.setup")
@guided("A name for a changing address", "Where is the name from", "Name")
def dyn(ui, w, target=None, **said):
    kind = w.pick("Where is the name from", [(k, v[0]) for k, v in HELPERS.items()])
    title, url, who, what = HELPERS[kind]
    domain = w.ask("Name", {"duckdns": "Your name there, like anita.duckdns.org:", "cloudflare": "Which name? Like home.example.com. It must be there already, as an A record:"}.get(kind, "Which name, like anita.example.com?"), given=said.get("domain"), check=is_domain)
    if kind == "duckdns" and "." not in domain:
        domain += ".duckdns.org"
    if kind == "own":
        url = w.ask("Address to call", "The address to call. {ip} and {domain} are filled in:", check=lambda t: is_url(t) or (None if "{ip}" in t or "{domain}" in t else "It needs {ip} or {domain} in it."))
    user = "" if who is None else domain if who == "@domain" else w.ask("Login", f"{who}:", optional=kind == "own")
    word = w.ask("Password", f"{what}:", secret=True, optional=kind == "own")
    data = {"kind": kind, "domain": domain, "url": url, "user": user, "word": word}
    carry_out(ui, f"Keep {domain} at the address of this server?", [Run(f"install -d -m 755 {DYN}"), Put(f"{DYN}/{domain}.json", json.dumps(data) + "\n", "600", secret=True), *([] if system.is_active("jpp-dyndns.timer") == "active" else timed("jpp-dyndns", "Keeps the name of this server up to date", "--dyndns", every="5min")),
                                                                   Run(f"/usr/bin/j++ --dyndns {q(domain)}", timeout=90, explain=lambda out: "It doesn't accept that name or password." if re.search(r"badauth|KO|401|403|not accept", out) else "There is no such name there yet. Make it on its website first." if re.search(r"nohost|no such", out) else None)],
              f"{domain} points to this server now. Every 5 minutes j++ looks if the address is still the same.", ["At home, the router must also send ports on to this server, like port 443 for websites."])


@system.aside
def public_ip():
    import urllib.request
    for url in ("https://api.ipify.org", "https://ipv4.icanhazip.com", "https://checkip.amazonaws.com"):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "jpp"}), timeout=12) as r:
                ip = r.read(64).decode().strip()
            if re.fullmatch(r"[\d.]+", ip):
                return ip
        except OSError:
            continue
    return ""


def call(d, ip):
    """Tell the provider the address. Returns (did it work, what it said)."""
    ui = Quiet()
    if d["kind"] == "cloudflare":
        head = f'header = "Authorization: Bearer {d["word"]}"\nheader = "Content-Type: application/json"\n'
        base, parts = "https://api.cloudflare.com/client/v4/zones", d["domain"].split(".")
        for n in range(len(parts) - 1):
            ok, out = ui.sh(f"curl -sS -m 20 -K - {q(base + '?name=' + '.'.join(parts[n:]))}", data=head)
            try:
                zone = json.loads(out)["result"][0]["id"]
            except (ValueError, LookupError, TypeError):
                continue
            ok, out = ui.sh(f"curl -sS -m 20 -K - {q(f'{base}/{zone}/dns_records?type=A&name=' + d['domain'])}", data=head)
            try:
                record = json.loads(out)["result"][0]
            except (ValueError, LookupError, TypeError):
                return False, "no such name (A record) at Cloudflare"
            ok, out = ui.sh(f"curl -sS -m 20 -K - -X PATCH --data {q(json.dumps({'content': ip}))} {q(f'{base}/{zone}/dns_records/' + record['id'])}", data=head)
            return '"success":true' in out.replace(" ", ""), out[:200]
        return False, "Cloudflare doesn't accept the token, or doesn't have that domain"
    url = d["url"].replace("{domain}", d["domain"]).replace("{short}", d["domain"].removesuffix(".duckdns.org")).replace("{ip}", ip).replace("{word}", d["word"])
    login = f'user = "{d["user"]}:{d["word"]}"\n' if d["user"] else ""
    ok, out = ui.sh("curl -sS -f -m 25 -K -", data=f'url = "{url}"\n{login}user-agent = "jpp-dyndns"\n')
    return ok and not re.search(r"\b(badauth|nohost|notfqdn|abuse|911|dnserr|KO)\b", out), " ".join(out.split())[:200]


def background(names=()):
    """j++ --dyndns [name], from the timer: only when the address is a new one, or once a day."""
    ip, bad = public_ip(), 0
    if not ip:
        print("The address of this server on the internet couldn't be found out.")
        return 1
    for f in sorted(glob.glob(f"{DYN}/*.json")):
        with open(f) as h:
            d = json.load(h)
        if names and d["domain"] not in names:
            continue
        old = dyn_list().get(d["domain"], {})
        if not names and old.get("ip") == ip and old.get("ok") and time.time() - old.get("time", 0) < 86400:
            continue
        ok, said = call(d, ip)
        print(f"{d['domain']}: {ip} {'done' if ok else 'FAILED'} {said}")
        with open(f"{DYN}/{d['domain']}.state", "w") as h:
            json.dump({"ip": ip, "ok": ok, "time": int(time.time()), "said": said if not ok else "", "kind": d["kind"]}, h)
        os.chmod(f"{DYN}/{d['domain']}.state", 0o644)
        bad += not ok
    return 1 if bad else 0


@action("dyndns.list")
def dyn_show(ui, target=None):
    rows = [(n, s["ip"], ("works" if s["ok"] else f"FAILED: {s.get('said', '')[:60]}"), time.strftime("%d %b %H:%M", time.localtime(s["time"])), HELPERS.get(s["kind"], ("?",))[0].split("   ")[0]) for n, s in dyn_list().items()]
    ui.page("Names that follow this server", table(rows, ["Name", "Address", "", "Last told", "At"], of="dynname") or "None yet. At home, your address changes now and then. With a name that follows it, you always find the server. Type: set up dynamic dns")


@action("dyndns.now")
def dyn_now(ui, target=None):
    names = [target] if target else list(dyn_list())
    if not names:
        ui.say("There is none yet. Type: set up dynamic dns")
        return
    carry_out(ui, f"Tell the address for {', '.join(names)} now?", [Run(f"/usr/bin/j++ --dyndns {' '.join(map(q, names))}", timeout=120)], "Done. To see it: show dynamic dns", undoable=False)


@action("dyndns.remove")
@guided("Stop following with a name", "Which name")
def dyn_gone(ui, w, target=None, **said):
    names = list(dyn_list())
    name = w.pick("Which name", names, given=said.get("domain") or target, empty="There is none.")
    keep = "/var/lib/jpp/dyndns"
    plan = [Run(f"install -d -m 700 {keep} && mv {DYN}/{name}.json {DYN}/{name}.state {keep}/", undo=f"mv {keep}/{name}.json {keep}/{name}.state {DYN}/")] + (untimed("jpp-dyndns") if len(names) == 1 else [])
    carry_out(ui, f"No longer update {name}?", plan, f"{name} keeps the address it has now, and j++ doesn't change it any more.")


# ---------- waking computers ----------

WAKE = "/etc/jpp/wake.json"
is_mac = r"([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}"


def sleepers():
    try:
        with open(WAKE) as f:
            return json.loads(system.saw(WAKE, f.read()))
    except (OSError, ValueError):
        return {}


@action("wake.up")
@guided("Wake a computer", "Which one", "Its card")
def wake(ui, w, target=None, **said):
    known = sleepers()
    name = w.pick("Which one", [(k, f"{k}   {v}") for k, v in known.items()] + [("", "A new one")], given=said.get("name") or said.get("host") or target) if known else ""
    mac = known.get(name, "")
    new = not name
    if new:
        near = {}
        for r in _json(look(ui, "ip", "-j", "neigh")[1]):
            if r.get("lladdr") and ":" not in r.get("dst", ":"):
                near[r["dst"]] = r["lladdr"]
        name = w.ask("Name", "A name for it, like office-pc:", check=lambda t: None if re.fullmatch(r"[\w.-]{1,40}", t) else "Without spaces, please.")
        hint = f" It is on now? Then I know: {', '.join(list(near)[:4])}" if near else ""
        text = w.ask("Its card", f"The number of its network card (MAC), like 00:11:22:aa:bb:cc, or its address if it is on now.{hint}", check=lambda t: None if re.fullmatch(is_mac, t) or t in near else "Like 00:11:22:aa:bb:cc. In Windows: ipconfig /all, \"Physical Address\".")
        mac = near.get(text, text).replace("-", ":").lower()
    ui.ready()
    sent = 0
    for c in cards(ui):
        for a in c.get("addr_info", []):
            if a.get("family") == "inet" and a.get("prefixlen", 32) < 31:
                everybody = a.get("broadcast") or str(ipaddress.ip_interface(f"{a['local']}/{a['prefixlen']}").network.broadcast_address)
                try:
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                        s.bind((a["local"], 0))
                        for port in (9, 7):
                            s.sendto(b"\xff" * 6 + bytes.fromhex(mac.replace(":", "")) * 16, (everybody, port))
                    sent += 1
                except OSError:
                    pass
    if not sent:
        ui.say("No card of this server could send it.", bad=True)
        return
    done = f"The wake-up call for {name} is sent. It needs up to a minute to start. If it doesn't: turn on \"Wake on LAN\" in its BIOS."
    if new:
        carry_out(ui, "", [Run("install -d -m 755 /etc/jpp"), Put(WAKE, json.dumps({**known, name: mac}, indent=1) + "\n", "644")], done, ask=False)
    else:
        ui.say(done)


def _json(text):
    try:
        return json.loads(text)
    except ValueError:
        return []


@action("wake.list")
def wake_list(ui, target=None):
    ui.page("Computers to wake", table(list(sleepers().items()), ["Name", "Card"], of="sleeper") or "None yet. Type: wake a computer")


@action("wake.forget")
@guided("Forget a computer", "Which one")
def wake_forget(ui, w, target=None, **said):
    known = sleepers()
    name = w.pick("Which one", list(known), given=target, empty="There is none.")
    carry_out(ui, f"Forget {name}?", [Put(WAKE, json.dumps({k: v for k, v in known.items() if k != name}, indent=1) + "\n", "644")], f"{name} is forgotten.")


@action("wake.this")
@guided("Let others wake this server", "Which card")
def wake_this(ui, w, target=None, **said):
    card = pick_card(ui, w, given=said.get("card") or target)
    if not need(ui, "ethtool", "ethtool changes how a network card behaves.", lean=True):
        return
    ok, out = look(ui, "ethtool", card, root=True)
    can, now = re.search(r"Supports Wake-on: (\S+)", out), re.search(r"(?m)^\s*Wake-on: (\S+)", out)
    if not can or "g" not in can.group(1):
        ui.say(f"{card} can't do that. Virtual machines never can.", bad=True)
        return
    mac = system_text(f"/sys/class/net/{card}/address").strip()
    on, unit = bool(now) and "g" in now.group(1), f"jpp-wake-{card}"
    if on and os.path.exists(f"{UNITS}/{unit}.service"):
        carry_out(ui, "No longer let others wake it?", [Run(f"systemctl disable -q --now {unit}"), Run(f"rm -f {UNITS}/{unit}.service; systemctl daemon-reload; ethtool -s {q(card)} wol d")], "Others can't wake this server any more.", undoable=False)
        return
    text = f"# Made with j++.\n[Unit]\nDescription=Lets other computers wake this server (j++)\nAfter=network-online.target\n\n[Service]\nType=oneshot\nExecStart=/usr/sbin/ethtool -s {card} wol g\n\n[Install]\nWantedBy=multi-user.target\n"
    carry_out(ui, "Let others wake this server?", [Put(f"{UNITS}/{unit}.service", text, "644"), Run(AGAIN, undo=AGAIN), Run(f"systemctl enable -q --now {unit}", undo=f"systemctl disable -q --now {unit}")], f"Others can wake this server now. The number of its card is {mac}. In the BIOS, \"Wake on LAN\" must be on too.")


# ---------- the way out through a web proxy ----------

APT, SHELL, SYSTEMD, DOCKER = "/etc/apt/apt.conf.d/80jpp-proxy", "/etc/profile.d/jpp-proxy.sh", "/etc/systemd/system.conf.d/jpp-proxy.conf", "/etc/systemd/system/docker.service.d/jpp-proxy.conf"


@action("proxy.use")
@guided("Go out through a web proxy", "Address", "Without the proxy")
def use_proxy(ui, w, target=None, **said):
    old = (re.findall(r"http_proxy=(\S+)", read(ui, SHELL) or "") or [""])[0]
    url = w.ask("Address", "Address of the proxy, like http://10.0.0.1:3128 (with a login: http://NAME:PASSWORD@10.0.0.1:3128)", old, check=lambda t: is_url(t) or (None if re.search(r":\d+/?$", t) else "With its port, like http://10.0.0.1:3128")).rstrip("/")
    none = w.ask("Without the proxy", "Which addresses are reached without it?", "localhost,127.0.0.1,::1,.local,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16", check=lambda t: None if re.fullmatch(r"[\w.:/,*-]+", t) else "With commas between them, without spaces.")
    ok, out = look(ui, "sh", "-c", "read -r p; curl -sS -m 10 -o /dev/null -x \"$p\" http://deb.debian.org/", data=url + "\n")
    secret = "@" in url
    names = "\n".join(f"export {k}={q(v)}" for k, v in (("http_proxy", url), ("https_proxy", url), ("HTTP_PROXY", url), ("HTTPS_PROXY", url), ("no_proxy", none), ("NO_PROXY", none)))
    env = f'"HTTP_PROXY={url}" "HTTPS_PROXY={url}" "http_proxy={url}" "https_proxy={url}" "NO_PROXY={none}" "no_proxy={none}"'.replace("%", "%%")
    plan = [Put(APT, f'// Written by j++\nAcquire::http::Proxy "{url}";\nAcquire::https::Proxy "{url}";\n', "644", secret=secret), Put(SHELL, f"# Written by j++\n{names}\n", "644", secret=secret),
            Run(f"install -d {os.path.dirname(SYSTEMD)}"), Put(SYSTEMD, f"# Written by j++\n[Manager]\nDefaultEnvironment={env}\n", "644", secret=secret), Run("systemctl daemon-reexec", undo="systemctl daemon-reexec")]
    if system.have("docker"):
        plan += [Run(f"install -d {os.path.dirname(DOCKER)}"), Put(DOCKER, f"# Written by j++\n[Service]\nEnvironment={env}\n", "644", secret=secret), Run(AGAIN, undo=AGAIN)]
    carry_out(ui, "Go out through the proxy?", plan, "Updates and downloads go through the proxy now. In a window that is open already, only after the next login." + (" Docker needs a restart: restart docker" if system.have("docker") else ""),
              ["" if ok else f"Careful: that proxy didn't answer well just now: {' '.join(out.split())[-90:]}", "It counts for updates, for services from their next start on, and for everybody who logs in."] + (["Everybody on this server can read the password in it."] if secret else []))


@action("proxy.off")
def no_proxy(ui, target=None):
    have = [f for f in (APT, SHELL, SYSTEMD, DOCKER) if os.path.exists(f)]
    if not have:
        ui.say("This server uses no proxy that was set up with j++.")
        return
    keep = "/var/lib/jpp/proxy"
    carry_out(ui, "No longer use the proxy?", [Run(f"install -d -m 700 {keep}")] + [Run(f"mv {f} {keep}/{n}", undo=f"mv {keep}/{n} {f}") for n, f in enumerate(have)] + [Run("systemctl daemon-reexec", undo="systemctl daemon-reexec")],
              "This server goes to the internet directly again. In a window that is open already, only after the next login.")


