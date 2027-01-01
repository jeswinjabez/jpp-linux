"""Network: addresses, name, DNS, ports and tests.

A change of the address could cut you off, so it goes back by itself: the server waits three
minutes for a "keep it" from somebody who really got in with the new address.
"""
import collections
import fcntl
import functools
import glob
import ipaddress
import json
import os
import re
import socket
import struct
import time
import urllib.request

from . import doctor, history, system
from .steps import Put, Run, action, carry_out, guided, is_host, is_port, lines_of, look, need, q, read, table
from .things import Thing

STATE = "/var/lib/jpp/network"
PENDING = f"{STATE}/pending.json"
DONE = f"{STATE}/done"
WAIT = 180


def from_linux(args):
    """What "ip -j" says about cards, addresses and the way out, read from Linux itself. For a small Debian that doesn't have that program."""
    if args[-1] == "default" and "-6" not in args:
        try:
            with open("/proc/net/route") as f:
                ways = [ln.split() for ln in f.readlines()[1:]]
        except OSError:
            return []
        return [{"dst": "default", "gateway": socket.inet_ntoa(struct.pack("<I", int(w[2], 16))), "dev": w[0]} for w in ways if int(w[1], 16) == 0 == int(w[7], 16)]
    if "addr" not in args:
        return []
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for index, name in socket.if_nameindex():
            on = int(in_sys(name, "flags") or "0", 16)
            card = {"ifindex": index, "ifname": name, "flags": ["UP"] * (on & 1) + ["NO-CARRIER"] * (in_sys(name, "carrier") == "0"), "operstate": in_sys(name, "operstate").upper(), "address": in_sys(name, "address"), "addr_info": []}
            try:
                v4, mask = (fcntl.ioctl(s.fileno(), what, struct.pack("256s", name.encode()[:15]))[20:24] for what in (0x8915, 0x891b))
                card["addr_info"].append({"family": "inet", "local": socket.inet_ntoa(v4), "prefixlen": bin(int.from_bytes(mask, "big")).count("1"), "scope": "host" if v4[0] == 127 else "global"})
            except OSError:
                pass                                        # it has none
            found.append(card)
    try:
        with open("/proc/net/if_inet6") as f:
            for raw, _, size, scope, _, name in (ln.split() for ln in f):
                for card in found:
                    if card["ifname"] == name:
                        card["addr_info"].append({"family": "inet6", "local": str(ipaddress.ip_address(bytes.fromhex(raw))), "prefixlen": int(size, 16), "scope": {"00": "global", "10": "host"}.get(scope, "link")})
    except (OSError, ValueError):
        pass
    return found


def ip_json(ui, *args):
    if not system.have("ip"):
        return from_linux(args)
    ok, out = look(ui, "ip", "-j", *args)
    try:
        return json.loads(out) if ok and out.strip() else []
    except ValueError:
        return []


def cards(ui, hidden=False):
    """The real network cards, without the ones that containers make."""
    rows = ip_json(ui, "-d", "addr", "show")
    skip = r"(lo|veth.*|br-.*|docker\d*|podman\d*|virbr.*|cni.*|flannel.*)$"
    return [r for r in rows if r.get("ifname") and (hidden or not re.match(skip, r["ifname"]))]


INNER = re.compile(r"(docker|br-|veth|virbr|podman|cni|flannel|cali|lxc|lxd|vnet)[\w.-]*$")      # not real cards


def card_state(card):
    """How a card is doing, in plain words."""
    flags = card.get("flags", [])
    if card["ifname"] == "lo":
        return "works", "only used inside this server"
    if "UP" not in flags:
        return "off", "turned off"
    if INNER.match(card["ifname"]):
        idle = "NO-CARRIER" in flags or card.get("operstate") == "DOWN"
        return ("off", "for containers, none is running on it") if idle else ("works", "for containers or virtual machines")
    if "NO-CARRIER" in flags or card.get("operstate") == "DOWN":
        return "problem", "on, but no cable or no signal"
    if not [a for a in card.get("addr_info", []) if a.get("scope") == "global"]:
        return "waiting", "on and connected, but it has no address"
    return "works", "on and connected"


def main_card(ui):
    """(card, gateway) that the internet goes through."""
    for r in ip_json(ui, "route", "show", "default"):
        if r.get("dev"):
            return r["dev"], r.get("gateway", "")
    found = [c["ifname"] for c in cards(ui) if card_state(c)[0] == "works" and not INNER.match(c["ifname"])]
    return (found[0] if found else ""), ""


def used_card(ui):
    """The card this very connection comes in on."""
    here = os.environ.get("SSH_CONNECTION", "").split()
    for c in cards(ui, True):
        if len(here) == 4 and any(a.get("local") == here[2] for a in c.get("addr_info", [])):
            return c["ifname"]
    return None


# ---------- address ----------

@action("net.ip")
def show_ip(ui, target=None):
    rows = []
    for c in cards(ui, True):
        for a in c.get("addr_info", []):
            if a.get("scope") == "global" and not a.get("temporary"):
                ip = ipaddress.ip_address(a["local"])
                rows.append((a["local"], f"/{a['prefixlen']}", c["ifname"], "automatic" if a.get("dynamic") else "fixed",
                             "only for this server's containers" if re.match(r"docker|br-|podman|cni", c["ifname"]) else
                             "in your own network" if ip.is_private else "on the internet"))
    ui.page("Addresses of this server", table(rows, ["Address", "Size", "Card", "", "Reachable"], of=lambda r: Thing("address", r[0], mine=True, card=r[2])) or "This server has no address. Type: check my network")


@action("net.links")
def links(ui, target=None):
    rows = []
    for c in cards(ui, True):
        state, text = card_state(c)
        rows.append((c["ifname"], state, text, " ".join(a["local"] for a in c.get("addr_info", []) if a.get("scope") == "global" and a["family"] == "inet"), c.get("address", "")))
    ui.page("Network cards", table(rows, ["Card", "", "What it is doing", "Address", "Hardware address"], of=lambda r: Thing("netcard", r[0], on=r[1] != "off")))


def the_card(ui, w, given=None):
    """Any card that can be chosen, also the ones for containers."""
    rows = [c for c in cards(ui, True) if c["ifname"] != "lo"]
    name = w.pick("Which card", list(zip([c["ifname"] for c in rows], lines_of([(c["ifname"], *card_state(c)) for c in rows]))), given=given, empty="I found no network card.")
    return next(c for c in rows if c["ifname"] == name)


@action("net.cardip")
@guided("Addresses of a card", "Which card")
def card_addresses(ui, w, target=None, **said):
    c = the_card(ui, w, said.get("card") or target)
    rows = [(a["local"], f"/{a['prefixlen']}", "automatic" if a.get("dynamic") else "fixed", "only on this cable" if a.get("scope") == "link" else "") for a in c.get("addr_info", [])]
    if rows:
        ui.page(f"Addresses of {c['ifname']}", table(rows, ["Address", "Size", "", ""], of=lambda r: Thing("address", r[0], mine=True, card=c["ifname"])) + f"\n\nHardware address: {c.get('address', '-')}")
    else:
        ui.say(f"{c['ifname']} has no address. It is {card_state(c)[1]}.")


def in_sys(card, name):
    try:
        with open(f"/sys/class/net/{card}/{name}") as f:
            return f.read().strip()
    except OSError:
        return ""


@action("net.cardspeed")
@guided("Speed and errors of a card", "Which card")
def card_speed(ui, w, target=None, **said):
    c = the_card(ui, w, said.get("card") or target)
    name, n = c["ifname"], {k: int(in_sys(c["ifname"], f"statistics/{k}") or 0) for k in ("rx_packets", "tx_packets", "rx_errors", "tx_errors", "rx_dropped", "tx_dropped", "collisions")}
    speed_, duplex = in_sys(name, "speed"), in_sys(name, "duplex")
    known_ = speed_.isdigit() and int(speed_) > 0
    wrong, all_ = n["rx_errors"] + n["tx_errors"] + n["collisions"], n["rx_packets"] + n["tx_packets"]
    bad = wrong > 100 and wrong * 1000 > all_
    rows = [("State", card_state(c)[1]), ("Speed", f"{speed_} Mbit per second" if known_ else "not known (normal for a virtual card)"),
            ("Both ways at once", {"full": "yes", "half": "no, which is slow. The cable or the switch is old or broken"}.get(duplex, "not known")),
            ("Packets in / out", f"{n['rx_packets']} / {n['tx_packets']}"), ("Errors in / out", f"{n['rx_errors']} / {n['tx_errors']}"), ("Dropped in / out", f"{n['rx_dropped']} / {n['tx_dropped']}")]
    ui.page(f"Speed and errors of {name}", table(rows) + ("\n\nMany packets arrive broken. Try another cable, or another port on the switch." if bad else "\n\nA few dropped packets are normal.") +
            f"\nCounted since the last start, {system.uptime()} ago.", things=Thing("netcard", name, on=card_state(c)[0] != "off"), status=[("Too many errors" if bad else "The card works well" if card_state(c)[0] == "works" else card_state(c)[1], "bad" if bad else "ok")])


@action("net.routes")
def gateway(ui, target=None):
    card, gate = main_card(ui)
    rows = [(r.get("dst", "").replace("default", "everything else"), r.get("gateway", "directly"), r.get("dev", "")) for r in ip_json(ui, "route", "show")]
    text = f"Gateway: {gate} (through {card})\n\n" if gate else "There's no gateway, so this server can't reach the internet.\n\n"
    ui.page("The way to other networks", text + table(rows, ["To", "Goes to", "Card"]))


@action("net.public")
def public(ui, target=None):
    from .websites import public_address
    ui.say("Asking the internet...")
    ip = public_address()
    ui.say(f"The internet sees this server as {ip}." if ip else "I couldn't find out. To see why, type: check my network", bad=not ip)


def pick_card(ui, w, name="Which card", given=None):
    rows = cards(ui)
    names = [c["ifname"] for c in rows]
    return w.pick(name, list(zip(names, lines_of([(c["ifname"], *card_state(c)) for c in rows]))), given=given or (names[0] if len(names) == 1 else None), empty="I found no network card.")


@action("net.card")
@guided("Turn a card on or off", "Which card")
def card(ui, w, target=None, **said):
    rows = [c for c in cards(ui, True) if c["ifname"] != "lo"]
    name = w.pick("Which card", list(zip([c["ifname"] for c in rows], lines_of([(c["ifname"], *card_state(c)) for c in rows]))), given=target)
    on = "UP" in next(c for c in rows if c["ifname"] == name).get("flags", [])
    if on and name == used_card(ui):
        ui.say(f"You're connected through {name}, so turning it off would lock you out.", bad=True)
        return
    now, back = ("down", "up") if on else ("up", "down")
    carry_out(ui, f"Turn {name} {'off' if on else 'on'}?", [Run(f"ip link set {q(name)} {now}", undo=f"ip link set {q(name)} {back}")], f"{name} is {'off' if on else 'on'}.",
              ["After a restart of the server it is on again." if on else ""])


def settled(ui):
    """The way back of an earlier change runs by itself, so that no lost connection can stop it. On a slow server it
    needs half a minute, and its last steps would take away a part of the next change. So that one waits for it."""
    if not os.path.isdir(STATE):
        return
    for n in range(90):
        if not look(ui, "systemctl", "list-units", "--no-legend", "--plain", "--state=active,activating,deactivating", "jpp-net-go.service", "jpp-net-back*.service", "jpp-net-undo-*.service")[1].strip():
            return
        if n == 0:
            ui.say("The last change of the network isn't finished yet. One moment...")
        system.rest(1)


def manager(ui):
    """What looks after the network here: NetworkManager, netplan, networkd or ifupdown."""
    settled(ui)
    if system.is_active("NetworkManager") == "active":
        return "NetworkManager"
    if system.have("netplan") and glob.glob("/etc/netplan/*.yaml"):
        return "netplan"
    if system.is_active("systemd-networkd") == "active" and glob.glob("/etc/systemd/network/*.network"):
        return "networkd"
    if system.have("ifup"):
        return "ifupdown"
    return "networkd" if system.is_active("systemd-networkd") == "active" else None


@action("net.restart")
def restart(ui, target=None):
    kind = manager(ui)
    unit = {"NetworkManager": "NetworkManager", "netplan": "systemd-networkd", "networkd": "systemd-networkd", "ifupdown": "networking"}.get(kind)
    if not unit:
        ui.say("I don't know what looks after the network here.", bad=True)
        return
    carry_out(ui, "Restart the network?", [Run(f"systemctl restart {unit}", timeout=90)], "The network is restarted.",
              ["Connections can stop for a few seconds. Yours comes back by itself; if not, connect again."])


def interfaces_text(old, card, method, address="", gate="", dns=()):
    """/etc/network/interfaces with another address for one card."""
    out, skip = [], False
    start = re.compile(r"\s*(auto|allow-\S+|iface|mapping|source|source-directory|no-auto-down|no-scripts)\b")
    for line in old.splitlines():
        if start.match(line):
            words = line.split()
            skip = words[0] == "iface" and words[1:3] == [card, "inet"]
            if words[0] == "auto" or words[0].startswith("allow-"):
                line = " ".join(x for x in words if x != card)
                if len(line.split()) < 2:
                    continue
        if not skip:
            out.append(line)
    new = [f"auto {card}", f"iface {card} inet {method}"]
    if method == "static":
        new += [f"    address {address}"] + ([f"    gateway {gate}"] if gate else []) + ([f"    dns-nameservers {' '.join(dns)}"] if dns else [])
    return "\n".join(out).rstrip("\n") + "\n\n" + "\n".join(new) + "\n"


def address_plan(ui, kind, card, fixed, address, gate, dns):
    """({file: new text}, command that uses it, command that goes before the change)"""
    if kind == "ifupdown":
        path = next((f for f in sorted(glob.glob("/etc/network/interfaces.d/*")) if "/jpp-" not in f and re.search(rf"(?m)^\s*iface\s+{re.escape(card)}\s+inet\s", read(ui, f) or "")), "/etc/network/interfaces")
        files = {path: interfaces_text(read(ui, path) or "", card, "static" if fixed else "dhcp", address, gate, dns)}
        if fixed and dns and not system.have("resolvconf") and system.is_active("systemd-resolved") != "active":
            files["/etc/resolv.conf"] = "".join(f"nameserver {d}\n" for d in dns)
        return files, f"ip addr flush dev {q(card)} scope global; ifup --force {q(card)}", f"ifdown --force {q(card)} || true"
    if kind == "netplan":
        path, body = f"/etc/netplan/99-jpp-{card}.yaml", [f"    {card}:", f"      dhcp4: {'false' if fixed else 'true'}"]
        if fixed:
            body += [f"      addresses: [{address}]"] + ([f"      routes: [{{to: default, via: {gate}}}]"] if gate else []) + ([f"      nameservers: {{addresses: [{', '.join(dns)}]}}"] if dns else [])
        text = "# Written by j++.\nnetwork:\n  version: 2\n  ethernets:\n" + "\n".join(body) + "\n"
        clear = "; ".join(f"netplan set --origin-hint {q(os.path.basename(f)[:-5])} ethernets.{card}.{k}=null" for f in glob.glob("/etc/netplan/*.yaml") if f != path and card in (read(ui, f) or "")
                          for k in ("addresses", "routes", "gateway4", "nameservers"))
        return {path: text}, (clear + "; " if clear else "") + "netplan apply", ""
    if kind == "networkd":
        path = f"/etc/systemd/network/05-jpp-{card}.network"
        body = (f"Address={address}\n" + (f"Gateway={gate}\n" if gate else "") + "".join(f"DNS={d}\n" for d in dns)) if fixed else "DHCP=yes\n"
        return {path: f"# Written by j++.\n[Match]\nName={card}\n\n[Network]\n{body}"}, f"networkctl reload; networkctl reconfigure {q(card)}", ""
    ok, out = look(ui, "nmcli", "-t", "-f", "NAME,DEVICE", "connection", "show", "--active")
    name = next((ln.rsplit(":", 1)[0].replace("\\:", ":") for ln in out.splitlines() if ln.endswith(f":{card}")), card)
    if fixed:
        change = f"nmcli connection modify {q(name)} ipv4.method manual ipv4.addresses {address} ipv4.gateway {q(gate)} ipv4.dns {q(' '.join(dns))}"
    else:
        change = f"nmcli connection modify {q(name)} ipv4.method auto ipv4.addresses '' ipv4.gateway '' ipv4.dns ''"
    return {}, f"{change} && nmcli connection up {q(name)}", ""


def dns_servers(ui):
    """The DNS servers in use."""
    if system.is_active("systemd-resolved") == "active" and system.have("resolvectl"):
        ok, out = look(ui, "resolvectl", "dns")
        found = [x for ln in out.splitlines() for x in ln.split(":", 1)[-1].split() if re.match(r"[\da-fA-F.:]+$", x)]
        if found:
            return list(dict.fromkeys(found))
    return list(dict.fromkeys(re.findall(r"(?m)^\s*nameserver\s+(\S+)", read(ui, "/etc/resolv.conf") or "")))


def one_address(text):
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return "That isn't an address. Like: 192.168.1.1"
    return None


@functools.lru_cache(maxsize=50)
def answers(address, minute):
    """Does a machine with this address answer? Asked only once in a minute."""
    return system.run(["ping", "-c", "1", "-W", "1", address])[0] == 0


@action("net.fixed")
@guided("Fixed or automatic address", "Which card", "Fixed or automatic", "Address", "Gateway", "DNS servers")
def fixed(ui, w, target=None, **said):
    kind = manager(ui)
    if not kind:
        ui.say("I don't know what looks after the network here, so I'd rather not touch it.", bad=True)
        return
    given = said.get("ip")
    name = pick_card(ui, w, given=said["card"] if said.get("card") in [c["ifname"] for c in cards(ui)] else main_card(ui)[0] if len(cards(ui)) == 1 or given else None)
    now = next(([a for a in c.get("addr_info", []) if a["family"] == "inet" and a.get("scope") == "global"] for c in cards(ui) if c["ifname"] == name), [])
    current = f"{now[0]['local']}/{now[0]['prefixlen']}" if now else ""
    words = getattr(ui, "typed", "").lower()
    want = w.pick("Fixed or automatic", [("fixed", "Fixed   (always the same address)"), ("auto", "Automatic   (the router gives an address, DHCP)")],
                  given="auto" if re.search(r"\b(automatic|dhcp)\b", words) else "fixed" if given or re.search(r"\b(fixed|static)\b", words) else None)
    address, gate, dns = "", "", []
    if want == "fixed":
        size = current.split("/")[1] if current else "24"
        gate_now = main_card(ui)[1]

        def check(t):
            try:
                net = ipaddress.ip_interface(t if "/" in t else f"{t}/{size}")
            except ValueError:
                return "That isn't an address. Like: 192.168.1.20/24"
            if net.version == 4 and net.ip in (net.network.network_address, net.network.broadcast_address) and net.network.prefixlen < 31:
                return "That address stands for the whole network. Choose another one."
            if str(net.ip) != current.split("/")[0] and answers(str(net.ip), int(time.time()) // 60):
                return f"Another machine uses {net.ip} already."
            return None
        address = w.ask("Address", "Which address? With its size, like 192.168.1.20/24:", current, given=given, check=check)
        address = address if "/" in address else f"{address}/{size}"
        net = ipaddress.ip_interface(address).network
        guess = gate_now if gate_now and ipaddress.ip_address(gate_now) in net else str(net.network_address + 1)
        gate = w.ask("Gateway", "Gateway, usually the address of the router:", guess,
                     check=lambda t: one_address(t) or (None if ipaddress.ip_address(t) in net else f"The gateway must be in the same network, {net}."))
        dns = w.ask("DNS servers", "DNS servers, with a space between them:", " ".join(d for d in dns_servers(ui) if not d.startswith("127."))[:80] or gate,
                    check=lambda t: next((one_address(x) for x in re.split(r"[\s,]+", t) if one_address(x)), None))
        dns = re.split(r"[\s,]+", dns)
    files, use, before = address_plan(ui, kind, name, want == "fixed", address, gate, dns)
    lines = [f"{name} gets {address}, gateway {gate}." if want == "fixed" else f"{name} asks the router for an address (DHCP)."]
    over = used_card(ui) == name
    if over:
        lines.append(f"Your connection stops. Connect again{' to ' + address.split('/')[0] if address else ''} and open j++: it asks if you want to keep this.")
    lines.append(f"If nobody says yes within {WAIT // 60} minutes, the old address comes back by itself.")
    change_address(ui, name, files, use, before, lines, f"{name} is {'fixed at ' + address if address else 'automatic'}", over)


def change_address(ui, card, files, use, before, lines, what, over, back=None):
    """Change the network with a way back that needs nobody. back: (what goes before, what goes after
    the old files are there again), when that isn't the same as on the way there."""
    from .steps import preview
    if not ui.confirm("Change the address?", lines + [""] + preview(ui, [Put(p, t) for p, t in files.items()] + [Run(use)]), 1):
        return
    ui.say("Preparing the change and the way back...")
    folder = f"{STATE}/{time.strftime('%Y%m%d-%H%M%S')}"
    way, back, there = back, [], []
    for n, (path, text) in enumerate(files.items()):
        new = read(ui, path) is None
        back.append(f"rm -f {q(path)}" if new else f"cat {folder}/old{n} > {q(path)}")
        there.append(("true" if new else f"cat {q(path)} > {folder}/old{n}", f"cat {folder}/new{n} > {q(path)}" + (f"; chmod 600 {q(path)}" if "/netplan/" in path else "")))
    if manager(ui) == "netplan":               # it may also change its other files, so all of them are kept
        back = [f"rm -f /etc/netplan/*.yaml; cp -a {folder}/netplan/. /etc/netplan/"]
        there.append((f"cp -a /etc/netplan {folder}/netplan", "true"))
    if manager(ui) == "NetworkManager":
        ok, out = look(ui, "nmcli", "-t", "-f", "NAME,DEVICE", "connection", "show", "--active")
        name = next((ln.rsplit(":", 1)[0].replace("\\:", ":") for ln in out.splitlines() if ln.endswith(f":{card}")), card)
        ok, out = look(ui, "nmcli", "-g", "ipv4.method,ipv4.addresses,ipv4.gateway,ipv4.dns", "connection", "show", name)
        method, addr, gate, dns = (out.replace("\\:", ":").split("\n") + [""] * 4)[:4]
        undo_use = f"nmcli connection modify {q(name)} ipv4.method {method or 'auto'} ipv4.addresses {q(addr)} ipv4.gateway {q(gate)} ipv4.dns {q(dns)} && nmcli connection up {q(name)}"
    else:
        undo_use = use if manager(ui) != "netplan" else "netplan apply"
    go = ["#!/bin/sh"] + ([before] if before else []) + [b for _, b in there] + [use, f"echo $? > {DONE}"]
    undo = ["#!/bin/sh"] + ([way[0]] if way else [before] if before else []) + back + [way[1] if way else undo_use, f"rm -f {PENDING}"]
    steps = [f"install -d -m 755 {STATE} && install -d -m 700 {folder} && rm -f {DONE}"] + [a for a, _ in there]
    for c in steps:
        code, out = ui.capture(["sh", "-c", c], root=True)
        if code != 0:
            ui.fail("Couldn't prepare the change, so nothing was changed", out)
            return
    note = {"what": what, "folder": folder, "until": time.time() + WAIT, "card": card, "command": use}
    texts = [(f"{folder}/new{n}", t) for n, t in enumerate(files.values())] + [(f"{folder}/go.sh", "\n".join(go) + "\n"), (f"{folder}/back.sh", "\n".join(undo) + "\n"), (PENDING, json.dumps(note))]
    for path, text in texts:
        code, out = ui.capture(["tee", path], root=True, input_text=text)
        if code != 0:
            ui.fail("Couldn't prepare the change, so nothing was changed", out)
            return
    ui.capture(["chmod", "644", PENDING], root=True)
    for unit in ("jpp-net-back.timer", "jpp-net-back.service", "jpp-net-go.timer", "jpp-net-go.service"):
        ui.capture(["systemctl", "stop", unit], root=True)
        ui.capture(["systemctl", "reset-failed", unit], root=True)
    code, out = ui.capture(["systemd-run", f"--on-active={WAIT}", "--timer-property=AccuracySec=1s", "--unit=jpp-net-back", "sh", f"{folder}/back.sh"], root=True)
    if code == 0:
        code, out = ui.capture(["systemd-run", "--on-active=2", "--timer-property=AccuracySec=1s", "--unit=jpp-net-go", "sh", f"{folder}/go.sh"], root=True)
    if code != 0:
        ui.capture(["sh", f"{folder}/back.sh"], root=True)
        ui.fail("Couldn't change the address, so the old one stays", out)
        return
    ui.say("The address changes now." + (" If this window stops, connect again and open j++." if over else " Please wait a moment..."))
    with system.to_the_end():
        for n in range(WAIT - 30):           # until it is really done; a slow server needs a while
            system.rest(1)
            ui.draw()
            if os.path.exists(DONE) and n > 3:
                break
    pending(ui)


def pending(ui):
    """Ask whether a new address stays. Called when j++ opens and after a change."""
    try:
        with open(PENDING) as f:
            note = json.load(f)
    except (OSError, ValueError):
        return
    left = int(note["until"] - time.time())
    if left < 5:
        return
    try:
        with open(DONE) as f:
            failed = f.read().strip() != "0"
    except OSError:
        return                              # it didn't change yet
    for _ in range(10):                     # a card needs a few seconds before it works again
        card, gate = main_card(ui)
        if failed or gate:
            break
        with system.to_the_end():
            system.rest(1)
    reach = system.run(["ping", "-c", "1", "-W", "2", gate])[0] == 0 if gate else False
    good = ui.confirm("Keep the new address?", [f"{note['what']}.", "Careful: Linux says that something went wrong." if failed else "The gateway answers." if reach else "Careful: the gateway doesn't answer.", "",
                                                f"Without a yes, the old address comes back in {left // 60 + 1} minutes."], 1, yes="Keep it", no="Go back")
    if good:
        ui.capture(["systemctl", "stop", "jpp-net-back.timer"], root=True)
        ui.capture(["rm", "-f", PENDING], root=True)
        history.add(f"Changed the address: {note['what']}", note["command"], undo=[f"systemd-run --unit=jpp-net-undo-{int(time.time())} sh {note['folder']}/back.sh"], undo_what="Go back to the old address", root=True)
        ui.say(f"Kept: {note['what']}. Type undo to go back.")
    else:
        ui.capture(["systemctl", "stop", "jpp-net-back.timer"], root=True)
        code, out = ui.capture(["systemd-run", "--unit=jpp-net-back-now", "--collect", "sh", f"{note['folder']}/back.sh"], root=True)
        ui.say("The old address comes back now." + (" If this window stops, connect to the old address." if code == 0 else ""))


# ---------- name of the server ----------

@action("net.hostname")
def hostname(ui, target=None):
    name = socket.gethostname()
    full = system.aside(socket.getfqdn)()
    ui.say(f"This server is called {name}" + (f", in full {full}." if full != name and "." in full and "localhost" not in full else "."))


@action("net.rename")
@guided("Change the server name", "New name")
def rename(ui, w, target=None, **said):
    old = socket.gethostname()
    new = w.ask("New name", f"New name (it is {old} now):", given=said.get("host") or target,
                check=lambda t: "Use letters, numbers and dashes, like web-1." if not re.fullmatch(r"[a-zA-Z0-9]([a-zA-Z0-9-]{0,62})(\.[a-zA-Z0-9-]+)*", t) or t.endswith("-") else "That is its name already." if t == old else None)
    short, hosts = new.split(".")[0], read(ui, "/etc/hosts") or ""
    line = f"127.0.1.1\t{new + ' ' if new != short else ''}{short}"
    hosts = re.sub(r"(?m)^127\.0\.1\.1\s.*$", line, hosts) if re.search(r"(?m)^127\.0\.1\.1\s", hosts) else hosts.rstrip("\n") + f"\n{line}\n"
    set_name = "hostnamectl set-hostname {}" if system.have("hostnamectl") else "echo {0} > /etc/hostname && hostname {0}"
    plan = [Put("/etc/hosts", hosts), Run(set_name.format(q(new)), undo=set_name.format(q(old)))]
    if os.path.isdir("/etc/cloud/cloud.cfg.d"):
        plan.append(Put("/etc/cloud/cloud.cfg.d/99-jpp-hostname.cfg", "preserve_hostname: true\n"))
    carry_out(ui, f"Call this server {new}?", plan, f"This server is called {new} now. New windows show it.", ["Its address and its websites stay the same."])


@action("hosts.list")
def hosts_list(ui, target=None):
    rows = [(ln.split("#")[0].split()[0], " ".join(ln.split("#")[0].split()[1:])) for ln in (read(ui, "/etc/hosts") or "").splitlines() if len(ln.split("#")[0].split()) > 1]
    ui.page("Names this server knows", table(rows, ["Address", "Names"]) + "\n\nFor all other names it asks the DNS servers.")


@action("hosts.add")
@guided("Add a name for an address", "Name", "Address")
def hosts_add(ui, w, target=None, **said):
    name = w.ask("Name", "Which name?", given=said.get("host") or target, check=is_host)
    ip = w.ask("Address", f"Which address does {name} have?", given=said.get("ip"), check=one_address)
    old = read(ui, "/etc/hosts") or ""
    if name in {x for ln in old.splitlines() for x in ln.split("#")[0].split()[1:]}:
        ui.say(f"{name} is in the list already. First: remove host {name}", bad=True)
        return
    carry_out(ui, f"Add {name}?", [Put("/etc/hosts", old.rstrip("\n") + f"\n{ip}\t{name}\n")], f"On this server, {name} is {ip} now.", ["Only this server knows it."])


@action("hosts.remove")
@guided("Remove a name", "Which name")
def hosts_remove(ui, w, target=None, **said):
    old = read(ui, "/etc/hosts") or ""
    names = [x for ln in old.splitlines() for x in ln.split("#")[0].split()[1:] if not re.match(r"localhost|ip6-", x) and x != socket.gethostname()]
    name = w.pick("Which name", list(dict.fromkeys(names)), given=said.get("host") or target, empty="There are no names of your own in the list.")
    out = []
    for ln in old.splitlines():
        words = ln.split("#")[0].split()
        if name in words[1:]:
            left = [x for x in words if x != name]
            if len(left) > 1:
                out.append(f"{left[0]}\t{' '.join(left[1:])}")
        else:
            out.append(ln)
    carry_out(ui, f"Remove {name}?", [Put("/etc/hosts", "\n".join(out) + "\n")], f"This server doesn't know {name} by itself any more.")


# ---------- DNS ----------

@action("net.dns")
def dns(ui, target=None):
    rows = [(d, "this server itself" if d.startswith("127.") else "") for d in dns_servers(ui)]
    dns_line = [Thing("dnsserver", d) for d, _ in rows]
    search = re.findall(r"(?m)^\s*(?:search|domain)\s+(.*)$", read(ui, "/etc/resolv.conf") or "")
    ui.page("DNS servers in use", (table(rows, of=dns_line) or "None! Names can't be looked up. Type: change dns servers") + (f"\n\nShort names are also tried in: {search[-1]}" if search else ""))


@action("net.lookup")
@guided("Look up a name", "Name")
def lookup(ui, w, target=None, **said):
    name = w.ask("Name", "Which name or address?", given=said.get("host") or target, check=is_host)
    ui.ready()
    try:
        ipaddress.ip_address(name)
        try:
            ui.say(f"{name} is {system.aside(socket.gethostbyaddr)(name)[0]}.")
        except OSError:
            ui.say(f"{name} has no name.")
        return
    except ValueError:
        pass
    try:
        found = sorted({a[4][0] for a in system.aside(socket.getaddrinfo)(name, None)}, key=lambda a: ":" in a)
        ui.say(f"{name} is {', '.join(found)}.")
    except OSError as e:
        if e.errno == socket.EAI_AGAIN:
            ui.say(f"The DNS servers don't answer, so I can't look up {name}. Type: test dns", bad=True)
            return
        ui.say(f"Nobody knows {name}. Is it spelled right? To see if DNS works, type: test dns", bad=True)


def query(server, name="debian.org", timeout=2.5):
    """Ask one DNS server directly. Returns milliseconds, or None."""
    ms, found = ask_one(server, name, timeout)
    return ms if found else None


def answer_addresses(packet):
    """The IPv4 addresses in an answer of a DNS server."""
    def skip(at):
        while packet[at]:
            if packet[at] & 192:
                return at + 2
            at += packet[at] + 1
        return at + 1
    try:
        questions, answers_ = struct.unpack(">HH", packet[4:8])
        at, found = 12, []
        for _ in range(questions):
            at = skip(at) + 4
        for _ in range(answers_):
            at = skip(at)
            kind, _, _, size = struct.unpack(">HHIH", packet[at:at + 10])
            at += 10
            if kind == 1 and size == 4:
                found.append(".".join(map(str, packet[at:at + 4])))
            at += size
        return found
    except (IndexError, struct.error):
        return []


@system.aside
def ask_one(server, name, timeout=2.5):
    """Ask one DNS server directly: (milliseconds or None when it is silent, [addresses])."""
    packet = struct.pack(">HHHHHH", 4242, 0x0100, 1, 0, 0, 0) + b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0" + struct.pack(">HH", 1, 1)
    start = time.monotonic()
    try:
        with socket.socket(socket.AF_INET6 if ":" in server else socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            s.sendto(packet, (server, 53))
            answer = s.recv(1500)
        ms = round(1000 * (time.monotonic() - start))
        return ms, answer_addresses(answer) if len(answer) > 7 and answer[3] & 15 == 0 else []
    except (OSError, UnicodeError):
        return None, []


@action("net.lookupat")
@guided("Look up a name with one DNS server", "Name", "DNS server")
def lookup_at(ui, w, target=None, **said):
    name = w.ask("Name", "Which name?", "debian.org", given=said.get("host"), check=is_host)
    server = w.ask("DNS server", "Ask which DNS server? Like 1.1.1.1:", given=said.get("ip") or target, check=one_address)
    ui.ready()
    ms, found = ask_one(server, name)
    if ms is None:
        ui.say(f"{server} gives no answer.", bad=True)
    elif found:
        ui.say(f"{server} says: {name} is {', '.join(found)}. It answered in {ms} ms.")
    else:
        ui.say(f"{server} answers, but it doesn't know {name}.", bad=True)


@action("net.testdns")
def test_dns(ui, target=None, **said):
    """target: one server, or all of them."""
    one = said.get("ip") or target
    if one:
        ms, found = ask_one(one, "debian.org")
        ui.say(f"{one} works. It answered in {ms} ms." if found else f"{one} answers, but it doesn't look up names for this server." if ms is not None else f"{one} gives no answer.", bad=not found)
        return
    ui.say("Asking the DNS servers...")
    rows = []
    for d in dns_servers(ui):
        ms = query(d)
        rows.append((d, "good" if ms is not None else "problem", f"answers in {ms} ms" if ms is not None else "gives no answer"))
    for d, who in (("1.1.1.1", "Cloudflare"), ("9.9.9.9", "Quad9")):
        if d not in [r[0] for r in rows]:
            ms = query(d)
            rows.append((d, "good" if ms is not None else "problem", (f"answers in {ms} ms" if ms is not None else "gives no answer") + f"   ({who}, only to compare)"))
    ui.page("Test of the DNS servers", table(rows, ["Server", "", ""], of=lambda r: Thing("dnsserver", r[0]) if "only to compare" not in r[2] else None))


@action("net.setdns")
@guided("Change the DNS servers", "DNS servers")
def set_dns(ui, w, target=None, **said):
    ok = r"[\s,]+"
    text = w.ask("DNS servers", "DNS servers, with a space between them:", given=said.get("ip") or target, check=lambda t: next((one_address(x) for x in re.split(ok, t) if one_address(x)), None))
    servers = re.split(ok, text)
    silent = [s for s in servers if query(s) is None]
    if len(silent) == len(servers):
        ui.say(f"{' and '.join(silent)} {'give' if len(silent) > 1 else 'gives'} no answer, so I didn't change anything.", bad=True)
        return
    use_dns(ui, servers, f"Use {' and '.join(servers)}?", f"This server asks {' and '.join(servers)} now.")


@action("net.dropdns")
@guided("Stop using a DNS server", "Which server")
def drop_dns(ui, w, target=None, **said):
    now = [d for d in dns_servers(ui) if not d.startswith("127.")]
    one = w.pick("Which server", now, given=said.get("ip") or target, empty="This server has no DNS server that can be removed.")
    left = [d for d in now if d != one]
    if not any(query(d) is not None for d in left):
        ui.say(f"{one} is the only one that answers, so names couldn't be looked up any more. First add another one: change dns servers", bad=True)
        return
    use_dns(ui, left, f"Don't use {one} any more?", f"This server asks only {' and '.join(left)} now.")


def use_dns(ui, servers, title, done, try_="debian.org"):
    """try_: a name that they must know. In a network without the internet debian.org isn't known to anybody."""
    kind = manager(ui)
    if system.is_active("systemd-resolved") == "active":
        plan = [Put("/etc/systemd/resolved.conf.d/jpp.conf", f"# Written by j++.\n[Resolve]\nDNS={' '.join(servers)}\nDomains=~.\n"),
                Run("systemctl restart systemd-resolved", undo="systemctl restart systemd-resolved")]
    elif kind == "NetworkManager":
        card_ = main_card(ui)[0]
        code, out = system.run(["nmcli", "-t", "-f", "NAME,DEVICE", "connection", "show", "--active"])
        name = next((ln.rsplit(":", 1)[0].replace("\\:", ":") for ln in out.splitlines() if ln.endswith(f":{card_}")), card_)
        old = look(ui, "nmcli", "-g", "ipv4.dns,ipv4.ignore-auto-dns", "connection", "show", name)[1].split("\n") + ["", ""]
        up = f"nmcli connection up {q(name)}"
        plan = [Run(f"nmcli connection modify {q(name)} ipv4.dns {q(' '.join(servers))} ipv4.ignore-auto-dns yes && {up}",
                    undo=f"nmcli connection modify {q(name)} ipv4.dns {q(old[0])} ipv4.ignore-auto-dns {old[1] or 'no'} && {up}")]
    else:
        rest = "".join(ln + "\n" for ln in (read(ui, "/etc/resolv.conf") or "").splitlines() if not re.match(r"\s*(nameserver\b|#)", ln))
        plan = [Put("/etc/resolv.conf", "# Written by j++.\n" + rest + "".join(f"nameserver {s}\n" for s in servers))]
        for path, line, old in (("/etc/dhcpcd.conf", f"static domain_name_servers={' '.join(servers)}", r"(?m)^static domain_name_servers=.*\n?"),
                                ("/etc/dhcp/dhclient.conf", f"supersede domain-name-servers {', '.join(servers)};", r"(?m)^supersede domain-name-servers.*\n?")):
            text = read(ui, path)
            if text is not None:                        # so an automatic address doesn't bring the old ones back
                plan.append(Put(path, re.sub(old, "", text).rstrip("\n") + "\n" + line + "\n"))
    if try_:
        plan.append(Run(f"for n in 1 2 3; do getent hosts {try_} >/dev/null && exit 0; sleep 1; done; echo 'Names could not be looked up with these servers.'; exit 1"))
    carry_out(ui, title, plan, done, ["If looking up a name fails with them, j++ puts the old ones back."] if try_ else [])


@action("net.flushdns")
def flush(ui, target=None):
    if system.is_active("systemd-resolved") == "active":
        carry_out(ui, "Forget old answers", ["resolvectl flush-caches"], "Old answers are forgotten.", ask=False)
    elif system.is_active("nscd") == "active":
        carry_out(ui, "Forget old answers", ["nscd -i hosts"], "Old answers are forgotten.", ask=False)
    else:
        ui.say("This server doesn't remember answers, so there's nothing to forget. Your laptop might: ipconfig /flushdns")


# ---------- ports ----------

KNOWN = {21: "file transfer (FTP)", 22: "remote login (SSH)", 25: "mail", 53: "DNS", 80: "websites (http)", 110: "mail", 143: "mail", 443: "websites (https)", 445: "shared folders", 465: "mail",
         587: "mail", 631: "printing", 993: "mail", 2049: "shared folders (NFS)", 3306: "MariaDB or MySQL", 5432: "PostgreSQL", 6379: "Redis", 8080: "websites", 9090: "Cockpit", 27017: "MongoDB"}


def listening(ui):
    """[(port, tcp or udp, program, pid, can others reach it)]"""
    ok, out = look(ui, "ss", "-Htulnp", root=True)
    rows = {}
    for ln in out.splitlines() if ok else []:
        p = ln.split()
        if len(p) < 5:
            continue
        address, _, port = p[4].rpartition(":")
        if not port.isdigit():
            continue
        m = re.search(r'\("([^"]+)",pid=(\d+)', ln)
        inside = re.match(r"(127\.|\[?::1|\[::ffff:127\.)", address) is not None
        key = (int(port), p[0])
        old = rows.get(key)
        rows[key] = (int(port), p[0], m.group(1) if m else (old[2] if old else "?"), int(m.group(2)) if m else (old[3] if old else 0), not inside or bool(old and old[4]))
    return sorted(rows.values())


@action("net.ports")
def ports(ui, target=None):
    rows = [(str(p), kind, prog, "others too" if out else "only this server", KNOWN.get(p, "")) for p, kind, prog, _, out in listening(ui)]
    from .live import firewall_on
    note = {True: "The firewall is on, so only what it lets in is really reachable. Type: show the firewall", False: "The firewall is off, so others can reach these ports."}.get(firewall_on(), "")
    ui.page("Open ports", table(rows, ["Port", "", "Program", "Who can reach it", "Usually"], of=lambda r: Thing("port", r[0], title=f"Port {r[0]} ({r[2]})", kind_=r[1], program=r[2])) + (f"\n\n{note}" if note else ""))


def unit_of(pid):
    try:
        with open(f"/proc/{pid}/cgroup") as f:
            m = re.search(r"/([^/\n]+)\.service", f.read())
        return m.group(1) if m else None
    except OSError:
        return None


@action("net.port")
@guided("Which app uses a port", "Port")
def port(ui, w, target=None, **said):
    n = int(w.ask("Port", "Which port?", given=said.get("port") or target, check=is_port))
    found = [r for r in listening(ui) if r[0] == n]
    if not found:
        ui.say(f"Nothing uses port {n}." + (f" It is usually for {KNOWN[n]}." if n in KNOWN else ""))
        return
    p, kind, prog, pid, out = found[0]
    code, args = system.run(["ps", "-o", "user=,lstart=,args=", "-p", str(pid)])
    unit = unit_of(pid)
    ui.page(f"Port {n}", table([("Program", prog), ("Service", unit or "-"), ("Started with", args.strip()[args.strip().find(" "):].strip()[25:] if code == 0 else "-"), ("Runs as", args.split()[0] if code == 0 and args.split() else "-"),
                                ("Who can reach it", "others too" if out else "only this server"), ("Number", str(pid))]) + f"\n\nTo stop it, type: free port {n}", things=Thing("port", str(n), title=f"Port {n} ({prog})", kind_=kind, program=prog))


@action("net.porthere")
@guided("Test a port of this server", "Port")
def port_here(ui, w, target=None, **said):
    n = int(w.ask("Port", "Which port?", given=said.get("port") or target, check=is_port))
    found = [r for r in listening(ui) if r[0] == n]
    ui.ready()
    if found and all(r[1] == "udp" for r in found):
        ui.say(f"{found[0][2]} listens on port {n}. It uses UDP, which can't be tested by connecting.")
        return
    ok, out = look(ui, "ss", "-Hltn", f"sport = :{n}")
    places = [ln.split()[3].rpartition(":")[0].strip("[]").split("%")[0] for ln in out.splitlines() if len(ln.split()) > 3] if ok else []
    host = next((p for p in places if p not in ("*", "0.0.0.0", "::", "")), "127.0.0.1") if places and not {"*", "0.0.0.0", "::"} & set(places) else "127.0.0.1"
    start = time.monotonic()
    try:
        system.aside(socket.create_connection)((host, n), timeout=5).close()
    except OSError:
        ui.say(f"Port {n} doesn't answer on this server." + ("" if found else " Nothing listens on it."), bad=True)
        return
    from .live import firewall_on
    ui.say(f"Port {n} answers here, in {round(1000 * (time.monotonic() - start))} ms." +
           (" Only this server can use it." if found and not any(r[4] for r in found) else " The firewall can still keep others out: show the firewall" if firewall_on() else " Others can reach it too."))


PRIVATE = "It is in a private network, so only whoever looks after that network knows whose it is."


@system.aside
def registry(ip):
    """What the registry of all addresses of the internet knows about one."""
    with urllib.request.urlopen(urllib.request.Request(f"https://rdap.org/ip/{ip}", headers={"Accept": "application/rdap+json", "User-Agent": "Mozilla/5.0"}), timeout=10) as r:
        return r.read(400000)


@action("net.owner")
@guided("Who owns an address", "Address")
def address_owner(ui, w, target=None, **said):
    ip = w.ask("Address", "Which address?", given=said.get("ip") or target, check=one_address)
    ui.ready()
    try:
        name = system.aside(socket.gethostbyaddr)(ip)[0]
    except OSError:
        name = ""
    a = ipaddress.ip_address(ip)
    if not a.is_global:
        near = next((r.get("lladdr", "") for r in ip_json(ui, "neigh", "show", ip)), "")
        ui.page(f"Who owns {ip}", table([("Name", name or "none"), ("Hardware address", near or "-")]) + "\n\n" + ("That is this server itself." if a.is_loopback else PRIVATE), things=Thing("address", ip))
        return
    ui.say("Asking the internet registry...")
    try:
        d = json.loads(registry(ip))
    except (OSError, ValueError) as e:
        ui.say(f"{ip} is {name}. " * bool(name) + f"The registry of all addresses gave no answer: {system.no_answer(e) if isinstance(e, OSError) else 'it said something I do not understand'}.", bad=True)
        return
    people = {}
    for one in d.get("entities") or []:
        card_ = {i[0]: i[3] for i in (one.get("vcardArray") or [0, []])[1] if len(i) > 3 and isinstance(i[3], str)}
        for role in one.get("roles") or []:
            people.setdefault(role, card_)
        for more in one.get("entities") or []:
            if "abuse" in (more.get("roles") or []):
                people.setdefault("abuse", {i[0]: i[3] for i in (more.get("vcardArray") or [0, []])[1] if len(i) > 3 and isinstance(i[3], str)})
    rows = [("Name", name or "none"), ("Network", d.get("name", "-")), ("Owner", (people.get("registrant") or {}).get("fn") or next((c["fn"] for c in people.values() if c.get("fn")), "-")),
            ("Country", d.get("country", "-")), ("Addresses", f"{d.get('startAddress', '?')} to {d.get('endAddress', '?')}"), ("Report misuse to", (people.get("abuse") or {}).get("email", "-"))]
    ui.page(f"Who owns {ip}", table(rows) + "\n\nThis is the company that the address belongs to, mostly an internet provider. The person behind it isn't known.", things=Thing("address", ip))


@action("net.testport")
@guided("Test a port elsewhere", "Server", "Port")
def test_port(ui, w, target=None, **said):
    host = w.ask("Server", "Name or address of the other server:", given=said.get("host") or target, check=is_host)
    n = w.ask("Port", "Which port?", given=said.get("port"), check=is_port)
    ui.say(f"Trying port {n} on {host}...")
    start = time.monotonic()
    try:
        system.aside(socket.create_connection)((host, int(n)), timeout=5).close()
        ui.say(f"Port {n} on {host} is open. It answered in {round(1000 * (time.monotonic() - start))} ms.")
    except socket.gaierror as e:
        ui.say(f"I can't look up {host}: {system.no_answer(e)}", bad=True)
    except ConnectionRefusedError:
        ui.say(f"{host} answers, but nothing listens on port {n} there.", bad=True)
    except (TimeoutError, socket.timeout):
        ui.say(f"Port {n} on {host} gives no answer. A firewall blocks it, or the server is off.", bad=True)
    except OSError as e:
        ui.say(f"I can't reach {host}: {e.strerror or e}", bad=True)


@action("net.freeport")
@guided("Free a port", "Port")
def free(ui, w, target=None, **said):
    from .actions import services_stop
    n = int(w.ask("Port", "Which port?", given=said.get("port") or target, check=is_port))
    found = [r for r in listening(ui) if r[0] == n]
    if not found:
        ui.say(f"Port {n} is free already.")
        return
    if n in system.ssh_ports():
        ui.say(f"Port {n} is for remote login. Stopping that would lock you out.", bad=True)
        return
    _, _, prog, pid, _ = found[0]
    unit = unit_of(pid)
    if prog == "docker-proxy":
        ui.say(f"A container uses port {n}. To see which one: show apps. To stop it: stop an app", bad=True)
    elif unit and not unit.startswith(("user@", "session")):
        services_stop(ui, unit)
    else:
        carry_out(ui, f"Close {prog}, which uses port {n}?", [f"kill {pid}"], f"{prog} is closed, and port {n} is free.", [f"{prog} (number {pid}) was started by hand, not as a service.", "Work in it that isn't saved is lost."])


@action("net.connected")
def connected(ui, target=None):
    ok, out = look(ui, "ss", "-Htnp", "state", "established", root=True)
    count = collections.Counter()
    for ln in out.splitlines() if ok else []:
        p = ln.split()
        if len(p) > 3:
            here, there = p[2], p[3].rsplit(":", 1)[0].strip("[]").replace("::ffff:", "")
            m = re.search(r'\("([^"]+)"', ln)
            if not there.startswith("127.") and there != "::1":
                count[(there, here.rsplit(":", 1)[1], m.group(1) if m else "?")] += 1
    rows = [(a, prog, port_ if int(port_) < 32768 else "(started here)", str(n)) for (a, port_, prog), n in count.most_common(200)]
    ui.page("Connected now", table(rows, ["Address", "With", "Port", "Times"], of=lambda r: Thing("address", r[0])) or "Nobody is connected.")


# ---------- tests ----------

@action("net.route")
@guided("The way to a server", "Server")
def trace(ui, w, target=None, **said):
    host = w.ask("Server", "The way to which server?", "debian.org", given=said.get("host") or target, check=is_host)
    tool = next((t for t in ("traceroute", "tracepath", "mtr") if system.have(t)), None)
    if not tool:
        if not need(ui, "traceroute", "This follows the way through the network, step by step.", "traceroute"):
            return
        tool = "traceroute"
    ui.interactive({"traceroute": f"traceroute -w 2 -q 1 -m 20 {q(host)}", "tracepath": f"tracepath -m 20 {q(host)}", "mtr": f"mtr --report --report-cycles 3 {q(host)}"}[tool],
                   note="Each line is one station on the way. Lines with * give no answer, which is normal for some. If it stops for good, the trouble is there.")


@system.aside
def some_seconds(url):
    """Load a file for 6 seconds: (bytes, seconds, seconds until the first answer)."""
    start, size = time.monotonic(), 0
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=6) as r:
        first = time.monotonic() - start
        start = time.monotonic()
        while time.monotonic() - start < 6:
            data = r.read(1 << 18)
            if not data:
                break
            size += len(data)
    return size, max(0.05, time.monotonic() - start), first


@action("net.speed")
def speed(ui, target=None):
    ui.say("Downloading for a few seconds...")
    for url in ("https://speed.cloudflare.com/__down?bytes=200000000", "http://deb.debian.org/debian/dists/stable/main/Contents-amd64.gz"):
        try:
            size, took, first = some_seconds(url)
            mbit = size * 8 / took / 1e6
            ui.say(f"Download: about {mbit:.0f} Mbit per second. A file of 1 GB takes about {doctor_time(8000 / max(mbit, 0.1))}. The first answer took {round(first * 1000)} ms.")
            return
        except OSError:
            continue
    ui.say("I couldn't download anything. Type: check my network", bad=True)


def doctor_time(seconds):
    return f"{seconds:.0f} seconds" if seconds < 90 else f"{seconds / 60:.0f} minutes" if seconds < 5400 else f"{seconds / 3600:.0f} hours"


def traffic():
    rows = {}
    with open("/proc/net/dev") as f:
        for ln in f.readlines()[2:]:
            name, data = ln.split(":", 1)
            d = data.split()
            rows[name.strip()] = (int(d[0]), int(d[8]))
    return rows


@action("net.use")
def use(ui, target=None, **said):
    """target: one card, or all of them."""
    ui.say("Measuring for 2 seconds...")
    a = traffic()
    target = target if target in a else None                # "how much traffic has the server": not a card called "has"
    system.rest(2)
    b = traffic()
    rows = [(n, system.gigabytes(b[n][0]), system.gigabytes(b[n][1]), f"{(b[n][0] - a.get(n, b[n])[0]) * 4 / 1e6:.1f} Mbit/s", f"{(b[n][1] - a.get(n, b[n])[1]) * 4 / 1e6:.1f} Mbit/s")
            for n in b if (n == target if target else n != "lo" and not n.startswith("veth"))]
    ui.page(f"Traffic of {target}" if target else "Network traffic", table(rows, ["Card", "Came in", "Went out", "In now", "Out now"], of=lambda r: Thing("netcard", r[0])) + f"\n\nCounted since the last start, {system.uptime()} ago.")


@action("net.all")
def check(ui, target=None):
    ui.say("Checking the network...")
    rows, hint = [], ""

    def step(name, good, text, fix=""):
        nonlocal hint
        rows.append((name, "good" if good else "problem", text))
        hint = hint or ("" if good else fix)
        return good
    good = [c for c in cards(ui) if card_state(c)[0] == "works"]
    step("Network card", bool(good), ", ".join(c["ifname"] for c in good) or "; ".join(f"{c['ifname']}: {card_state(c)[1]}" for c in cards(ui)) or "none found",
         "Check the cable, or in a virtual machine whether its network card is connected.")
    ips = [a["local"] for c in good for a in c.get("addr_info", []) if a.get("scope") == "global" and a["family"] == "inet"]
    step("Address", bool(ips), ", ".join(ips) or "none", "The router gave no address. Type: restart the network, or: fixed ip address")
    name, gate = main_card(ui)
    answers = bool(gate) and system.run(["ping", "-c", "2", "-W", "2", gate])[0] == 0
    far = any(doctor._reaches(h, 443, 3) for h in ("1.1.1.1", "9.9.9.9", "deb.debian.org"))
    step("Gateway", bool(gate) and (answers or far), f"{gate} answers" if answers else f"{gate} doesn't answer to a ping" + (", but it works" if far else "") if gate else "none",
         "Is the gateway right? Type: gateway")
    names = [d for d in dns_servers(ui)]
    works = any(query(d) is not None for d in names) or system.run(["getent", "hosts", "debian.org"])[0] == 0
    step("Internet", far, "reachable" if far else "can't be reached", "The gateway answers but the internet doesn't. Ask whoever looks after the router or firewall.")
    step("DNS (names)", works, "names are found" if works else f"{', '.join(names) or 'no DNS server'} {'give' if len(names) > 1 else 'gives'} no answer", "Type: use dns server 1.1.1.1")
    ui.page("Check of the network", table(rows) + f"\n\n{'What to do: ' + hint if hint else 'Everything works.'}", status=[("Something is wrong" if hint else "The network works", "bad" if hint else "ok")])


