"""What this server does for the other computers in the network: it gives out addresses (DHCP), answers
names (DNS) and the time, and can be their way to websites (a web proxy).

Addresses and names are both done by dnsmasq, with one file of j++: /etc/dnsmasq.d/jpp.conf.
"""
import collections
import ipaddress
import os
import random
import re
import socket
import struct
import time

from . import network, router, system
from .steps import SELF, Put, Run, action, carry_out, guided, is_domain, is_host, is_name, lines_of, look, need, q, read, table
from .things import Thing

CONF, LEASES = "/etc/dnsmasq.d/jpp.conf", "/var/lib/misc/dnsmasq.leases"
MAC = r"[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}"


class Dns:
    """The settings of dnsmasq that j++ made, read from its file and written back."""

    def __init__(self, ui):
        self.text = read(ui, CONF) or ""
        self.cards = re.findall(r"(?m)^interface=(\S+)", self.text)
        self.names = "port=0" not in self.text.splitlines() and bool(self.text)         # does it answer names?
        m = re.search(r"(?m)^dhcp-range=(?:interface:(\S+?),)?([\d.]+),([\d.]+),([\d.]+),(\w+)", self.text)
        self.range = m.groups() if m else None                                  # (card, from, to, mask, how long)
        self.gate = (re.findall(r"(?m)^dhcp-option=option:router,(\S+)", self.text) or [""])[0]
        self.tell = (re.findall(r"(?m)^dhcp-option=option:dns-server,(\S+)", self.text) or [""])[0]
        self.fixed = re.findall(rf"(?m)^dhcp-host=({MAC}),([\d.]+),(\S+)", self.text)       # (hardware address, address, name)
        self.own = re.findall(r"(?m)^host-record=([^,\s]+),([^,\s]+)", self.text)
        self.blocked = re.findall(r"(?m)^address=/([^/\s]+)/$", self.text)
        self.ask = re.findall(r"(?m)^server=(\S+)", self.text)

    def write(self):
        out = ["# Written by j++. To change it: j++, Local network.", "bind-dynamic"] + [f"interface={c}" for c in self.cards]
        if self.range:
            card, low, high, mask, long = self.range
            out += ["", "# Addresses", "dhcp-authoritative", f"dhcp-range=interface:{card},{low},{high},{mask},{long}"]
            out += [f"dhcp-option=option:router,{self.gate}"] if self.gate else ["dhcp-option=option:router"]
            out += [f"dhcp-option=option:dns-server,{self.tell}"] if self.tell else []
            out += [f"dhcp-host={mac},{ip},{name}" for mac, ip, name in self.fixed]
        out += ["", "# Names"]
        if self.names:
            out += ["domain-needed", "bogus-priv"] + (["no-resolv"] if self.ask else []) + [f"server={s}" for s in self.ask]
            out += [f"host-record={n},{ip}" for n, ip in self.own] + [f"address=/{d}/" for d in self.blocked]
        else:
            out.append("port=0")
        return "\n".join(out) + "\n"


def dns_plan(ui, d, fresh=False):
    """Use these settings. dnsmasq checks them first."""
    if not d.names and not d.range:
        back = "systemctl enable -q dnsmasq; systemctl restart dnsmasq"
        return [Run("systemctl disable -q --now dnsmasq", undo=back), Run(f"mv {CONF} {CONF}.old", undo=f"mv {CONF}.old {CONF}")]
    again = "systemctl restart dnsmasq"
    return [Put(CONF, d.write(), mode="644"), Run("dnsmasq --test", explain=lambda out: None),
            Run("systemctl enable -q dnsmasq", undo="systemctl disable -q --now dnsmasq" if fresh else None),
            Run(again, undo=f"systemctl stop dnsmasq; [ ! -e {CONF} ] || systemctl start dnsmasq" if fresh else again, explain=lambda out: busy(ui))]


def busy(ui):
    ok, out = look(ui, "journalctl", "-u", "dnsmasq", "-n", "12", "-o", "cat", "--no-pager", root=True)
    if "Address already in use" in out:
        other = next((p[2] for p in network.listening(ui) if p[0] in (53, 67) and p[2] not in ("dnsmasq", "?") and p[4]), None)
        return f"{other or 'Another program'} does this job on this server already. Only one can."
    return next((ln for ln in reversed(out.splitlines()) if "FAILED" in ln or "bad " in ln or "unknown" in ln), None)


def dnsmasq(ui):
    here = system.installed("dnsmasq")
    if not need(ui, "dnsmasq", "dnsmasq gives out addresses and answers names. It is a small program from Debian.", "dnsmasq (service)"):
        return False                # virtual machines bring the program along (dnsmasq-base), but not its service
    if not here:                    # Debian starts it at once, for everybody. It waits until j++ has its settings.
        ui.capture(["systemctl", "disable", "-q", "--now", "dnsmasq"], root=True)
    return True


def foreign(ui):
    """Does something else already answer names or addresses for the network? Says so."""
    other = next((p for p in network.listening(ui) if p[0] in (53, 67) and p[4] and p[2] not in ("dnsmasq", "?")), None)
    if other:
        ui.say(f"{other[2]} on this server already {'answers names' if other[0] == 53 else 'gives out addresses'}. Only one program can do that, so I didn't touch it.", bad=True)
    return other


def pick_net(ui, w, given=None):
    """(card, network) of one of the networks this server is in."""
    main = network.main_card(ui)[0]
    rows = [r for r in router.own_networks(ui) if not re.match(r"vpn\d|wg\d|tun\d", r[0])]
    rows.sort(key=lambda r: r[0] == main and len(rows) > 1)
    card = w.pick("Which network", [(c, f"{n}   on {c}") for c, n in rows], given=given, empty="This server has no address in a network yet. Type: fixed ip address")
    return next(r for r in rows if r[0] == card)


def address_on(ui, card):
    """(address, is it given out by another DHCP server)"""
    for c in network.cards(ui, True):
        for a in c.get("addr_info", []) if c["ifname"] == card else []:
            if a.get("family") == "inet" and a.get("scope") == "global":
                return a["local"], bool(a.get("dynamic"))
    return "", False


# ---------- addresses (DHCP) ----------

def leases(ui):
    """[(until, hardware address, address, name)] that are given out now."""
    now, out = time.time(), []
    for ln in (read(ui, LEASES) or "").splitlines():
        p = ln.split()
        if len(p) >= 4 and re.fullmatch(MAC, p[1]) and (p[0] == "0" or int(p[0]) > now):
            out.append((int(p[0]), p[1].lower(), p[2], "" if p[3] == "*" else p[3]))
    return sorted(out, key=lambda r: ipaddress.ip_address(r[2]))


def dhcp_on(ui):
    return Dns(ui).range is not None


@action("dhcp.status")
def dhcp_status(ui, target=None):
    d = Dns(ui)
    if not d.range:
        ui.say("This server doesn't give out addresses. Type: give out addresses", bad=True)
        return
    fixed, now, rows = {m.lower(): (ip, n) for m, ip, n in d.fixed}, time.time(), []
    for until, mac, ip, name in leases(ui):
        rows.append((ip, name or "?", mac, "always this one" if mac in fixed else f"until {time.strftime('%H:%M' if until - now < 86400 else '%d.%m. %H:%M', time.localtime(until))}"))
    away = [(ip, n, m.lower(), "always this one, not here now") for m, ip, n in d.fixed if m.lower() not in [r[2] for r in rows]]
    rows = sorted(rows + away, key=lambda r: ipaddress.ip_address(r[0]))
    works = system.is_active("dnsmasq") == "active"
    card, low, high, _, long = d.range
    head = ("" if works else "It is turned off right now. To start it, type: start dnsmasq\n\n") + f"Gives out {low} to {high} on {card}, for {long.replace('h', ' hours').replace('m', ' minutes')}. Gateway: {d.gate or 'none'}, DNS: {d.tell or 'this server'}\n\n"
    ui.page("Who has which address", head + (table(rows, ["Address", "Name", "Hardware address", ""], of=lambda r: Thing("lease", r[2], ip=r[0], host=r[1], on=r[3].startswith("always"))) or "Nobody asked for an address yet."))


@action("dhcp.setup")
@guided("Give out addresses", "Which network", "From", "To", "Gateway", "DNS server")
def dhcp_setup(ui, w, target=None, **said):
    if foreign(ui):
        return
    d = Dns(ui)
    card, net = pick_net(ui, w)
    n, (mine, borrowed) = ipaddress.ip_network(net), address_on(ui, card)
    if borrowed:
        ui.say(f"This server gets its own address on {card} from another DHCP server ({network.main_card(ui)[1] or 'the router'}). Two in one network don't work. Turn that one off, and give this server a fixed address first. Type: fixed ip address", bad=True)
        return

    def inside(t):
        why = router.is_ip(t)
        return why or (None if ipaddress.ip_address(t) in n else f"That isn't in {net}.") or ("That is this server itself." if t == mine else None)
    size = n.num_addresses
    low0, high0 = (n[100], n[200]) if size >= 256 else (n[size // 2], n[size - 2])
    if ipaddress.ip_address(mine) in (low0, high0):
        low0, high0 = low0 + 1, high0 - 1
    low = w.ask("From", f"The first address to give out, in {net}. This server has {mine}.", default=d.range[1] if d.range and d.range[0] == card else str(low0), check=inside)
    high = w.ask("To", "The last address to give out.", default=d.range[2] if d.range and d.range[0] == card else str(high0),
                 check=lambda t: inside(t) or ("That is before the first one." if ipaddress.ip_address(t) < ipaddress.ip_address(low) else None))
    main, gate = network.main_card(ui)
    usual = gate if main == card and gate else mine
    way = w.pick("Gateway", list(dict([(usual, f"{usual}, " + ("the router of this server" if usual == gate else "this server itself")), (mine, f"{mine}, this server itself"), ("", "None: they don't need the internet")]).items()))
    choices = ([(mine, "This server: it also answers names")] if d.names else []) + [(s, f"{s}, like this server uses") for s in network.dns_servers(ui) if ":" not in s and not s.startswith("127.")][:2] + \
        ([(gate, f"{gate}, the router")] if gate and gate not in network.dns_servers(ui) else []) + [("9.9.9.9", "9.9.9.9, a free one on the internet (Quad9)")]
    tell = w.pick("DNS server", list(dict(choices).items()))
    if not dnsmasq(ui):
        return
    ui.acted()
    ui.say(f"Looking if there is another DHCP server on {card}...")
    others = [s for s in ask_dhcp(ui, card) if s != mine]
    notes = [f"There is another DHCP server in this network: {', '.join(others)}. With two of them, computers get addresses that don't work. Turn the other one off first."] if others else []
    if way == mine and not any(r[0] == "share" and r[1] == card for r in router.rules(ui)):
        notes.append("This server is their gateway then. So that they reach the internet, also type: share the internet")
    fresh = not (d.names or d.range)
    d.range, d.gate, d.tell = (card, low, high, str(n.netmask), "12h"), way, tell
    d.cards = list(dict.fromkeys([*d.cards, card]))
    plan = resolv_except(ui) + dns_plan(ui, d, fresh) + router.allow(ui, f"allow in on {card} to any port 67 proto udp")
    carry_out(ui, f"Give out addresses in {net}?", plan, f"This server gives out {low} to {high} now. To see who has one, type: who has which address", notes, undo_what="Stop giving out addresses", log=f"Gives out addresses in {net}")


def resolv_except(ui):
    """Without this, dnsmasq would also become the DNS server of this server itself."""
    path = "/etc/default/dnsmasq"
    old = read(ui, path) or ""
    if not system.have("resolvconf") or re.search(r"(?m)^DNSMASQ_EXCEPT=", old):
        return []
    return [Put(path, old.rstrip("\n") + '\n\n# By j++: this server itself keeps its own DNS servers.\nDNSMASQ_EXCEPT="lo"\n')]


def a_device(ui, w, given=None):
    """(hardware address, name) of a device: one that is there now, or typed."""
    d = Dns(ui)
    have = {m.lower() for m, _, _ in d.fixed}
    rows = [r for r in leases(ui) if r[1] not in have]
    choices = list(zip([r[1] for r in rows], lines_of([(r[2], r[3] or "?", r[1]) for r in rows]))) + [("", "Another one: I type its hardware address")]
    mac = w.pick("Which device", choices, given=given.lower() if given else None)
    name = next((r[3] for r in rows if r[1] == mac), "")
    if not mac:
        mac = w.ask("Hardware address", "The hardware address (MAC) of the device, like 3c:52:82:11:aa:01. It is often on a sticker.", check=lambda t: None if re.fullmatch(MAC, t.replace("-", ":")) and t.lower().replace("-", ":") not in have else "That device has a fixed address already." if t.lower().replace("-", ":") in have else "It looks like 3c:52:82:11:aa:01.")
        mac = mac.lower().replace("-", ":")
    return mac, name


@action("dhcp.fixed")
@guided("Always the same address", "Which device", "Address", "Name")
def fixed(ui, w, target=None, **said):
    d = Dns(ui)
    if not d.range:
        ui.say("This server doesn't give out addresses. Type: give out addresses", bad=True)
        return
    mac, name = a_device(ui, w, target if re.fullmatch(MAC, target or "") else None)
    n = ipaddress.ip_network(f"{d.range[1]}/{d.range[3]}", strict=False)
    taken, mine = {ip for _, ip, _ in d.fixed}, address_on(ui, d.range[0])[0]
    now = next((r[2] for r in leases(ui) if r[1] == mac), "")
    ip = w.ask("Address", f"Which address should it always get, in {n}?", default=now, given=said.get("ip"),
               check=lambda t: router.is_ip(t) or (None if ipaddress.ip_address(t) in n else f"That isn't in {n}.") or ("That is this server itself." if t == mine else "Another device has that one already." if t in taken else None))
    name = w.ask("Name", "A short name for it, like printer.", default=name if name and not is_name(name) else "", check=lambda t: is_name(t) if "." not in t else "Without dots, please.")
    d.fixed.append((mac, ip, name))
    carry_out(ui, f"Always give {name} the address {ip}?", dns_plan(ui, d), f"{name} always gets {ip}. It takes it the next time it starts or connects.")


@action("dhcp.unfix")
@guided("Stop a fixed address", "Which device")
def unfix(ui, w, target=None, **said):
    d = Dns(ui)
    mac = w.pick("Which device", list(zip([m.lower() for m, _, _ in d.fixed], lines_of([(n, ip, m) for m, ip, n in d.fixed]))), given=target, empty="No device has a fixed address.")
    name = next(n for m, _, n in d.fixed if m.lower() == mac)
    d.fixed = [f for f in d.fixed if f[0].lower() != mac]
    carry_out(ui, f"Stop the fixed address of {name}?", dns_plan(ui, d), f"{name} gets any free address from now on.")


@action("dhcp.off")
def dhcp_off(ui, target=None):
    d = Dns(ui)
    if not d.range:
        ui.say("This server doesn't give out addresses.")
        return
    card = d.range[0]
    d.range = None
    if not d.names:
        d.cards = []
    many = len(leases(ui))
    carry_out(ui, "Stop giving out addresses?", dns_plan(ui, d) + router.close(ui, f"allow in on {card} to any port 67 proto udp"), "This server doesn't give out addresses any more.",
              [f"{system.many(many, 'device')} has one now and keeps it for some hours. Then they need another DHCP server, like the router."] if many else [])


# ---------- looking for DHCP servers ----------

def ask_dhcp(ui, card):
    """The addresses of the DHCP servers that answer on this card."""
    ok, out = look(ui, *SELF.split(), "--dhcp-look", card, root=True, timeout=12)
    return [x for x in out.split() if re.fullmatch(r"\d+(\.\d+){3}", x)] if ok else []


def dhcp_look(argv):
    """What j++ runs as admin for that: ask for an address like a new computer would, and see who answers."""
    card, wait = argv[0], 4
    with open(f"/sys/class/net/{card}/address") as f:
        mac = bytes.fromhex(f.read().strip().replace(":", ""))[:6]
    number, found = random.getrandbits(32), []
    ask = struct.pack("!BBBBIHH4s4s4s4s16s192s4s", 1, 1, 6, 0, number, 0, 0x8000, b"", b"", b"", b"", mac.ljust(16, b"\0"), b"", b"\x63\x82\x53\x63") + b"\x35\x01\x01\x37\x03\x01\x03\x06\xff"
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.setsockopt(socket.SOL_SOCKET, 25, card.encode() + b"\0")             # only this card
    try:
        s.bind(("", 68))
    except OSError:
        print("busy")
        return 1
    end = time.monotonic() + wait
    s.sendto(ask, ("255.255.255.255", 67))
    again = time.monotonic() + 1.5
    while time.monotonic() < end:
        s.settimeout(max(0.05, min(end, again or end) - time.monotonic()))
        try:
            data, where = s.recvfrom(2000)
        except OSError:
            if again and time.monotonic() >= again:
                s.sendto(ask, ("255.255.255.255", 67))
                again = None
            continue
        if len(data) > 240 and data[0] == 2 and data[4:8] == struct.pack("!I", number):
            who, i = where[0], 240
            while i + 1 < len(data) and data[i] != 255:                   # its own name for itself (option 54)
                if data[i] == 54 and data[i + 1] == 4:
                    who = socket.inet_ntoa(data[i + 2:i + 6])
                i += 2 + data[i + 1] if data[i] else 1
            if who not in found:
                found.append(who)
    print("\n".join(found))
    return 0


@action("dhcp.look")
@guided("Look for DHCP servers", "Which network")
def look_for(ui, w, target=None, **said):
    rows = [c["ifname"] for c in network.cards(ui, True) if c["ifname"] != "lo" and not network.INNER.match(c["ifname"]) and network.card_state(c)[0] in ("works", "waiting")]
    card = w.pick("Which network", [(c, f"What {c} is connected to") for c in rows], given=target)
    ui.ready()
    ui.say(f"Asking on {card}, like a new computer would...")
    found, mine = ask_dhcp(ui, card), address_on(ui, card)[0]
    if not found:
        ui.say(f"No DHCP server answers on {card}.")
    elif found == [mine]:
        ui.say(f"Only this server gives out addresses on {card}. That is how it should be.")
    else:
        ui.page("DHCP servers", table([(ip, "this server" if ip == mine else "the router of this server" if ip == network.main_card(ui)[1] else "another one") for ip in found], ["Address", ""], of=lambda r: Thing("address", r[0])) +
                ("\n\nThere should only be one. With more, computers sometimes get addresses that don't work." if len(found) > 1 else ""))


# ---------- names (DNS) ----------

def names_on(ui):
    return Dns(ui).names


def no_names(ui):
    ui.say("This server doesn't answer names for others. Type: set up a dns server", bad=True)


@action("names.setup")
@guided("Answer names for the network", "Which network", "It asks")
def names_setup(ui, w, target=None, **said):
    d = Dns(ui)
    if d.names:
        ui.say("This server answers names already. Type: add a dns name, or: block a website")
        return
    if foreign(ui):
        return
    card, net = pick_net(ui, w)
    mine = address_on(ui, card)[0]
    up = ask_whom(ui, w)
    if not dnsmasq(ui):
        return
    fresh = not d.range
    d.names, d.ask, d.cards = True, up, list(dict.fromkeys([*d.cards, card]))
    notes = [f"The other computers have to use {mine} as their DNS server." + (" Those that get their address from this server are told by itself." if d.range else " Set that in your router, or let this server give out the addresses too: type give out addresses")]
    if d.range:
        d.tell = mine
    plan = resolv_except(ui) + dns_plan(ui, d, fresh) + router.allow(ui, f"allow in on {card} to any port 53")
    carry_out(ui, f"Answer names for {net}?", plan, "This server answers names now. Next: add a dns name, or: block a website", notes, undo_what="Stop answering names", log=f"Answers names for {net}")


def ask_whom(ui, w):
    """DNS servers to ask for everything that isn't known here."""
    now = [s for s in network.dns_servers(ui) if not s.startswith("127.")][:2]
    choice = w.pick("It asks", ([(" ".join(now), f"{', '.join(now)}, like this server uses")] if now else []) + [("9.9.9.9 149.112.112.112", "Quad9: free, blocks dangerous sites"), ("1.1.1.1 1.0.0.1", "Cloudflare: free and fast"),
                                ("8.8.8.8 8.8.4.4", "Google"), ("own", "Others: I type them")])
    if choice == "own":
        choice = w.ask("Their addresses", "The addresses of the DNS servers, with a space between them.", check=lambda t: next((why for why in map(network.one_address, t.replace(",", " ").split()) if why), None))
    return choice.replace(",", " ").split()


@action("names.ask")
@guided("Which DNS servers it asks", "It asks")
def names_ask(ui, w, target=None, **said):
    d = Dns(ui)
    if not d.names:
        no_names(ui)
        return
    d.ask = ask_whom(ui, w)
    carry_out(ui, "Ask other DNS servers?", dns_plan(ui, d), f"For everything it doesn't know, it asks {', '.join(d.ask)} now.")


@action("names.list")
def names_list(ui, target=None):
    d = Dns(ui)
    if not d.names:
        no_names(ui)
        return
    works = system.is_active("dnsmasq") == "active"
    text = ("" if works else "It is turned off right now. To start it, type: start dnsmasq\n\n") + f"Answers on {', '.join(d.cards)}. What it doesn't know, it asks {', '.join(d.ask) or 'the DNS servers of this server'}.\n\n"
    text += "## Own names\n" + (table([(n, ip) for n, ip in sorted(d.own)], ["Name", "Address"], of="dnsname") or "None yet. Type: add a dns name")
    text += "\n\n## Blocked websites\n" + (table([(b,) for b in sorted(d.blocked)], of="blockedsite") or "None. Type: block a website")
    ui.page("Names (DNS)", text)


@action("names.add")
@guided("Add a name", "Name", "Address")
def names_add(ui, w, target=None, **said):
    d = Dns(ui)
    if not d.names:
        no_names(ui)
        return
    name = w.ask("Name", "The name, like printer.home or intranet.example.com.", given=said.get("host") or target, check=lambda t: is_domain(t) or (f"{t} is there already." if t.lower() in [n for n, _ in d.own] else None)).lower()
    ip = w.ask("Address", f"Which address is {name}?", given=said.get("ip"), check=network.one_address)
    d.own.append((name, ip))
    carry_out(ui, f"Add the name {name}?", dns_plan(ui, d), f"{name} is {ip} now, for everybody who asks this server.")


@action("names.drop")
@guided("Remove a name", "Which name")
def names_drop(ui, w, target=None, **said):
    d = Dns(ui)
    name = w.pick("Which name", list(zip([n for n, _ in d.own], lines_of(d.own))), given=said.get("host") or target, empty="There are no own names.")
    d.own = [r for r in d.own if r[0] != name]
    carry_out(ui, f"Remove the name {name}?", dns_plan(ui, d), f"This server doesn't know {name} any more.")


@action("names.block")
@guided("Block a website", "Website")
def names_block(ui, w, target=None, **said):
    d = Dns(ui)
    if not d.names:
        no_names(ui)
        return
    site = w.ask("Website", "Which one? Like facebook.com. All names that end with it are blocked too.", given=said.get("domain") or target, check=lambda t: is_domain(clean_site(t)) or (f"{clean_site(t)} is blocked already." if clean_site(t) in d.blocked else "Give the whole name, like facebook.com." if "." not in t else None))
    site = clean_site(site)
    d.blocked.append(site)
    carry_out(ui, f"Block {site}?", dns_plan(ui, d), f"{site} is blocked.", ["This works for everybody who uses this server as DNS server. Somebody who sets another one can still open it."])


def clean_site(text):
    return re.sub(r"^(https?://)?(www\.)?", "", text.strip().lower()).split("/")[0]


@action("names.unblock")
@guided("Allow a blocked website", "Which website")
def names_unblock(ui, w, target=None, **said):
    d = Dns(ui)
    site = w.pick("Which website", sorted(d.blocked), given=said.get("domain") or target, empty="No website is blocked.")
    d.blocked.remove(site)
    carry_out(ui, f"Allow {site} again?", dns_plan(ui, d), f"{site} works again. It can take some minutes until all computers notice.")


@action("names.off")
def names_off(ui, target=None):
    d = Dns(ui)
    if not d.names:
        no_names(ui)
        return
    cards = d.cards
    d.names = False
    if d.range:
        d.cards = [d.range[0]]
        servers = [s for s in network.dns_servers(ui) if not s.startswith("127.")]
        d.tell = d.gate or (servers[0] if servers else "9.9.9.9")
    lines = ["Computers that use this server as DNS server can't open websites any more, until they use another one."]
    if d.own or d.blocked:
        lines.append(f"{system.many(len(d.own), 'own name')} and {system.many(len(d.blocked), 'blocked website')} go away too.")
    carry_out(ui, "Stop answering names?", dns_plan(ui, d) + router.close(ui, *(f"allow in on {c} to any port 53" for c in cards)), "This server doesn't answer names any more.", lines)


# ---------- web proxy (squid) ----------

SQUID, BLOCKED, LOG = "/etc/squid/conf.d/jpp.conf", "/etc/squid/jpp-blocked.txt", "/var/log/squid/access.log"
PROXY_PORT = "3128"


def proxy_nets(ui):
    return re.findall(r"(?m)^acl jpp_network src (\S+)", read(ui, SQUID) or "")


def proxy_blocked(ui):
    return [ln.lstrip(".") for ln in (read(ui, BLOCKED) or "").splitlines() if ln.startswith(".")]


def no_proxy(ui):
    ui.say("There's no web proxy on this server yet. Type: set up a web proxy", bad=True)


def squid_again():
    return "if systemctl is-active -q squid; then systemctl reload squid; fi"


@action("proxy.setup")
@guided("Set up a web proxy", "Which network")
def proxy_setup(ui, w, target=None, **said):
    old = proxy_nets(ui)
    if old and system.is_active("squid") == "active":
        ui.say("The web proxy is on already. Type: proxy status")
        return
    card, net = pick_net(ui, w)
    if not need(ui, "squid", "squid is the program that fetches websites for others. It comes from Debian."):
        return
    mine = address_on(ui, card)[0]
    conf = (f"# Written by j++. To change it: j++, Local network, Web proxy.\nacl jpp_network src {net}\nacl jpp_blocked dstdomain \"{BLOCKED}\"\nhttp_access deny jpp_blocked\nhttp_access allow jpp_network\nshutdown_lifetime 3 seconds\n")
    plan = [Put(BLOCKED, read(ui, BLOCKED) or "# Websites that nobody may open through the proxy. Written by j++.\n.blocked.invalid\n"), Put(SQUID, conf), Run("squid -k parse 2>&1 | grep -iE 'error|fatal' && exit 1 || exit 0"),
            Run("systemctl enable -q squid", undo="systemctl disable -q --now squid"), Run("systemctl restart squid", undo="systemctl restart squid", timeout=90)] + router.allow(ui, f"allow in on {card} to any port {PROXY_PORT} proto tcp")
    carry_out(ui, f"Set up a web proxy for {net}?", plan, f"The web proxy is on. The others set it to {mine}, port {PROXY_PORT}.",
              [f"The other computers have to be told: in their network settings, set the proxy to {mine}, port {PROXY_PORT}.", "Then you can see and block what they open."], undo_what="Turn the web proxy off")


@action("proxy.status")
def proxy_status(ui, target=None):
    nets = proxy_nets(ui)
    if not nets:
        no_proxy(ui)
        return
    on, blocked = system.is_active("squid") == "active", proxy_blocked(ui)
    mine = [address_on(ui, c)[0] for c, n in router.own_networks(ui) if n in nets] or [network.main_card(ui)[0]]
    rows = proxy_visits(ui)
    state = "On" if on else "Off. To start it, type: turn on the proxy"
    out = [f"{state} \u00b7 for {', '.join(nets)}", f"The others set their proxy to {mine[0]}, port {PROXY_PORT}.", "",
           f"Today: {system.many(len(rows), 'visit')} from {system.many(len({r[1] for r in rows}), 'computer')}", "", "## Blocked websites"]
    ui.page("Web proxy", "\n".join(out) + "\n" + (table([(b,) for b in blocked if b != "blocked.invalid"], of="proxysite") or "None. Type: block a site in the proxy"))


def proxy_visits(ui, since=None, most=20000):
    """[(when, from, site, allowed)] since a moment (today), the newest last."""
    since = since if since is not None else time.mktime(time.localtime()[:3] + (0,) * 5 + (-1,))
    ok, out = look(ui, "tail", "-n", str(most), LOG, root=True)
    rows = []
    for ln in out.splitlines() if ok else []:
        p = ln.split()
        if len(p) < 7 or not re.fullmatch(r"\d+\.\d+", p[0]) or float(p[0]) < since or p[6].startswith(("error:", "cache_object:")):
            continue
        site = re.sub(r"^\w+://", "", p[6]).split("/")[0].rsplit(":", 1)[0]
        rows.append((float(p[0]), p[2], site, "DENIED" not in p[3]))
    return rows


def names_of(ui):
    """{address: name} of the computers that got their address here."""
    return {ip: n for _, _, ip, n in leases(ui) if n}


@action("proxy.log")
def proxy_log(ui, target=None):
    if not proxy_nets(ui):
        no_proxy(ui)
        return
    rows, known = proxy_visits(ui, time.time() - 7 * 86400), names_of(ui)
    if not rows:
        ui.say("Nobody used the proxy in the last 7 days.")
        return
    ui.page("Visits through the proxy", table([(time.strftime("%d.%m. %H:%M:%S", time.localtime(t)), known.get(ip, ip), site, "" if ok else "blocked") for t, ip, site, ok in rows[::-1][:500]],
                                              ["When", "Who", "Site", ""], of=lambda r: Thing("proxysite", r[2], on=r[3] == "blocked")))


@action("proxy.top")
def proxy_top(ui, target=None):
    if not proxy_nets(ui):
        no_proxy(ui)
        return
    count = collections.Counter(site for _, _, site, _ in proxy_visits(ui, time.time() - 7 * 86400))
    if not count:
        ui.say("Nobody used the proxy in the last 7 days.")
        return
    ui.page("Most visited sites, the last 7 days", table([(site, str(n)) for site, n in count.most_common(100)], ["Site", "Visits"], of="proxysite"))


@action("proxy.block")
@guided("Block a site in the proxy", "Website")
def proxy_block(ui, w, target=None, **said):
    if not proxy_nets(ui):
        no_proxy(ui)
        return
    have = proxy_blocked(ui)
    site = clean_site(w.ask("Website", "Which one? Like facebook.com. All names that end with it are blocked too.", given=said.get("domain") or target,
                            check=lambda t: is_domain(clean_site(t)) or ("Give the whole name, like facebook.com." if "." not in t else f"{clean_site(t)} is blocked already." if any((clean_site(t) + "$").endswith("." + b + "$") or clean_site(t) == b for b in have) else None)))
    left = [b for b in have if not b.endswith("." + site)]                      # squid doesn't want a.b.com next to b.com
    text = "# Websites that nobody may open through the proxy. Written by j++.\n" + "".join(f".{b}\n" for b in sorted([*left, site]))
    carry_out(ui, f"Block {site} in the proxy?", [Put(BLOCKED, text), Run(squid_again(), undo=squid_again())], f"{site} is blocked in the proxy.")


@action("proxy.unblock")
@guided("Allow a blocked site", "Which website")
def proxy_unblock(ui, w, target=None, **said):
    have = proxy_blocked(ui)
    site = w.pick("Which website", [b for b in have if b != "blocked.invalid"], given=said.get("domain") or target, empty="No website is blocked in the proxy.")
    text = "# Websites that nobody may open through the proxy. Written by j++.\n" + "".join(f".{b}\n" for b in sorted(have) if b != site)
    carry_out(ui, f"Allow {site} in the proxy again?", [Put(BLOCKED, text), Run(squid_again(), undo=squid_again())], f"{site} is allowed in the proxy again.")


@action("proxy.toggle")
def proxy_toggle(ui, target=None):
    if not proxy_nets(ui):
        no_proxy(ui)
        return
    on, words = system.is_active("squid") == "active", getattr(ui, "typed", "").lower()
    want = True if re.search(r"turn(ed)? on|\bstart", words) else False if re.search(r"turn(ed)? off|\bstop", words) else not on
    if want == on:
        ui.say(f"The web proxy is {'on' if on else 'off'} already.")
        return
    a, b = ("enable", "disable") if want else ("disable", "enable")
    carry_out(ui, f"Turn {'on' if want else 'off'} the web proxy?", [Run(f"systemctl {a} -q --now squid", undo=f"systemctl {b} -q --now squid", timeout=90)], f"The web proxy is {'on' if want else 'off'}.",
              [] if want else ["Computers that use it can't open websites until it is on again, or until they are set to use no proxy."])


@action("proxy.remove")
def proxy_remove(ui, target=None):
    if not proxy_nets(ui) and not system.installed("squid"):
        no_proxy(ui)
        return
    rules = [r for r in fw_lines(ui) if f"port {PROXY_PORT}" in r]
    carry_out(ui, "Remove the web proxy?", [Run("systemctl disable -q --now squid", undo="systemctl enable -q --now squid", timeout=90), Run(f"mv {SQUID} {SQUID}.old", undo=f"mv {SQUID}.old {SQUID}", fine=True)] + router.close(ui, *rules),
              "The web proxy is off and its settings are gone.", ["Computers that use it can't open websites until they are set to use no proxy.", "squid itself stays installed. To remove it too, type: uninstall squid"], undo_what="Bring the web proxy back")


def fw_lines(ui):
    from .security import fw_rules
    return fw_rules(ui) if system.have("ufw") else []


# ---------- time ----------

CHRONY = "/etc/chrony/conf.d/jpp.conf"


def clock_nets(ui):
    return re.findall(r"(?m)^allow (\S+)", read(ui, CHRONY) or "")


@action("clock.setup")
@guided("Give others the time", "Which network")
def clock_setup(ui, w, target=None, **said):
    card, net = pick_net(ui, w)
    have = clock_nets(ui)
    if net in have:
        ui.say(f"This server gives the time to {net} already.")
        return
    if not need(ui, "chrony", "chrony keeps the clock right and can give the time to others. It takes the place of the small program that only does the first."):
        return
    fresh = not have
    text = "# Written by j++: who may ask this server for the time.\n" + "".join(f"allow {n}\n" for n in [*have, net]) + "# Without the internet, it goes on with its own clock.\nlocal stratum 10\n"
    plan = [Put(CHRONY, text, mode="644"), Run("systemctl enable -q chrony"), Run("systemctl restart chrony", undo="systemctl restart chrony")] + router.allow(ui, f"allow in on {card} to any port 123 proto udp")
    mine = address_on(ui, card)[0]
    carry_out(ui, f"Give the time to {net}?", plan, f"This server gives the time now. The others use {mine} as their time server (NTP).", ["On Windows: Date and time, Internet Time. On other Linux servers with j++, type: set the clock"] if fresh else [])


@action("clock.who")
def clock_who(ui, target=None):
    if not clock_nets(ui):
        ui.say("This server doesn't give the time to others. Type: set up a time server", bad=True)
        return
    ok, out = look(ui, "chronyc", "-n", "clients", root=True)
    rows = [ln.split() for ln in out.splitlines()[2:]]
    known = names_of(ui)
    rows = [(p[0], known.get(p[0], ""), p[1], {"-": ""}.get(p[5], p[5]) if len(p) > 5 else "") for p in rows if len(p) > 5 and p[0] != "127.0.0.1"]
    ui.page("Who asks for the time", f"For {', '.join(clock_nets(ui))}\n\n" + (table(rows, ["Address", "Name", "Times asked", "Last (seconds ago)"], of=lambda r: Thing("address", r[0])) or "Nobody asked yet."))


@action("clock.off")
def clock_off(ui, target=None):
    nets = clock_nets(ui)
    if not nets:
        ui.say("This server doesn't give the time to others.")
        return
    rules = [r for r in fw_lines(ui) if "port 123" in r]
    carry_out(ui, "Stop giving others the time?", [Run(f"mv {CHRONY} {CHRONY}.old", undo=f"mv {CHRONY}.old {CHRONY}"), Run("systemctl restart chrony", undo="systemctl restart chrony")] + router.close(ui, *rules),
              "Others can't ask this server for the time any more. Its own clock stays right.")


__all__ = ["dhcp_look", "is_host", "os"]
