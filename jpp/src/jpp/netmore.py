"""Network: several networks on one card (VLAN), cards that work together (bond, bridge), more addresses,
IPv6, and own routes. It is written the way the network manager of this server wants it."""
import glob
import ipaddress
import json
import os
import re

from .network import address_plan, cards, change_address, interfaces_text, ip_json, main_card, manager, one_address, pick_card, settled, used_card
from .steps import Put, Run, action, carry_out, guided, is_number, lines_of, look, q, read, table

HOLD = "/etc/jpp/net"
KINDS = {"address": "another address", "vlan": "a VLAN", "bond": "cards that work as one", "bridge": "a bridge", "route": "a route"}


def extras():
    """What j++ added: [{name, kind, card, ...}]"""
    out = []
    for f in sorted(glob.glob(f"{HOLD}/*.json")):
        try:
            with open(f) as h:
                out.append(dict(json.load(h), name=os.path.basename(f)[:-5]))
        except (OSError, ValueError):
            pass
    return out


def nm_name(ui, card):
    """The settings that NetworkManager uses for a card now: their number, because two can have the same name."""
    ok, out = look(ui, "nmcli", "-t", "-f", "UUID,DEVICE", "connection", "show", "--active")
    return next((ln.partition(":")[0] for ln in out.splitlines() if ln.partition(":")[2] == card), card)


def networkd_file(ui, card):
    """The .network file that networkd uses for a card, so that a small file can be put next to it."""
    ok, out = look(ui, "networkctl", "status", "--no-pager", "-n", "0", card)
    m = re.search(r"Network File:\s*(\S+)", out)
    return os.path.basename(m.group(1)) if m else f"05-jpp-{card}.network"


def method_lines(x):
    """How an address is given, for each kind of network manager."""
    if x.get("how") == "dhcp":
        return {"ifupdown": ("dhcp", []), "networkd": "DHCP=yes\n", "netplan": ["dhcp4: true"], "nm": "ipv4.method auto"}
    if x.get("how") == "none":
        return {"ifupdown": ("manual", []), "networkd": "LinkLocalAddressing=no\n", "netplan": ["dhcp4: false"], "nm": "ipv4.method disabled ipv6.method disabled"}
    gate, dns = x.get("gate"), x.get("dns") or []
    return {"ifupdown": ("static", [f"address {x['address']}"] + ([f"gateway {gate}"] if gate else []) + ([f"dns-nameservers {' '.join(dns)}"] if dns else [])),
            "networkd": f"Address={x['address']}\n" + (f"Gateway={gate}\n" if gate else "") + "".join(f"DNS={d}\n" for d in dns),
            "netplan": ["dhcp4: false", f"addresses: [{x['address']}]"] + ([f"routes: [{{to: default, via: {gate}}}]"] if gate else []) + ([f"nameservers: {{addresses: [{', '.join(dns)}]}}"] if dns else []),
            "nm": f"ipv4.method manual ipv4.addresses {x['address']}" + (f" ipv4.gateway {gate}" if gate else "") + (f" ipv4.dns {q(' '.join(dns))}" if dns else "")}


OLD = "/var/lib/jpp/net/netplan"


def cleared(ui, kind, x):
    """Netplan adds up its files, so the old address of a card that joins a bridge must leave the file it is in. This comes before the new file."""
    files = {f: read(ui, f) or "" for f in sorted(glob.glob("/etc/netplan/*.yaml"))} if kind == "netplan" else {}
    lines, kept = [], []
    for c in x.get("cards") or []:
        for f, text in files.items():
            if re.search(rf"(?m)^\s+{re.escape(c)}:", text):
                kept.append(q(f))
                lines += [f"netplan set --origin-hint {q(os.path.basename(f)[:-5])} ethernets.{c}.{k}=null" for k in ("addresses", "routes", "gateway4", "nameservers", "dhcp4", "dhcp6")]
    hold = f"{OLD}-{x['name']}"
    return f"rm -rf {hold}; install -d -m 700 {hold}; cp -a {' '.join(dict.fromkeys(kept))} {hold}/; " + "; ".join(lines) if lines else ""


def made(ui, kind, x):
    """({file: text}, command that turns it on, command that turns it off) for a VLAN, a bond, a bridge, an address or a route."""
    what, name, card, members = x["kind"], x["name"], x.get("card", ""), x.get("cards") or []
    if kind == "NetworkManager":
        if what in ("address", "route"):
            v = 6 if ":" in (x.get("address") or x["to"]) else 4
            con = q(nm_name(ui, card))
            one = f"ipv{v}.addresses {x['address']}" if what == "address" else f"ipv{v}.routes {q(x['to'] + ' ' + x['via'])}"
            use = f"nmcli device reapply {q(card)}"
            method = look(ui, "nmcli", "-g", f"ipv{v}.method", "connection", "show", nm_name(ui, card))[1].strip()
            on, off = ("", "") if method in ("auto", "manual", "dhcp") or what == "route" else (f"ipv{v}.method manual ", f"ipv{v}.method {method or 'disabled'} ")
            return {}, f"nmcli connection modify {con} {on}+{one} && {use}", f"nmcli connection modify {con} {off}-{one} && {use}"
        con = f"jpp-{name}"
        how = method_lines(x)["nm"]
        if what == "vlan":
            return {}, f"nmcli connection add type vlan con-name {con} ifname {name} dev {q(card)} id {x['id']} {how} && nmcli connection up {con}", f"nmcli connection delete {con}"
        extra = f"bond.options mode={x['mode']},miimon=100" if what == "bond" else "bridge.stp no"
        old = {c: nm_name(ui, c) for c in members}
        lines = [f"nmcli connection add type {what} con-name {con} ifname {name} {extra} {how}"]
        lines += [f"nmcli connection modify {q(n)} connection.autoconnect no" for c, n in old.items() if n != c]
        lines += [f"nmcli connection add type ethernet con-name {con}-{c} ifname {q(c)} master {name}" for c in members]
        lines += [f"nmcli connection up {con}-{c}" for c in members] + [f"nmcli connection up {con}"]
        away = [f"nmcli connection delete {con} {' '.join(f'{con}-{c}' for c in members)}"] + [f"nmcli connection modify {q(n)} connection.autoconnect yes; nmcli connection up {q(n)}" for c, n in old.items() if n != c]
        return {}, " && ".join(lines), "; ".join(away)

    if kind == "netplan":
        path = f"/etc/netplan/98-jpp-{name}.yaml"
        if what in ("address", "route"):
            body = [f"  ethernets:\n    {card}:\n      " + (f"addresses: [\"{x['address']}\"]" if what == "address" else f"routes: [{{to: \"{x['to']}\", via: \"{x['via']}\"}}]")]
        else:
            body = [f"  {'vlans' if what == 'vlan' else what + 's'}:\n    {name}:"]
            body += [f"      id: {x['id']}\n      link: {card}"] if what == "vlan" else [f"      interfaces: [{', '.join(members)}]"]
            body += [f"      parameters: {{mode: {x['mode']}, mii-monitor-interval: 100}}"] if what == "bond" else ["      parameters: {stp: false}"] if what == "bridge" else []
            body += [f"      {ln}" for ln in method_lines(x)["netplan"]]
            known = "".join(read(ui, f) or "" for f in glob.glob("/etc/netplan/*.yaml"))
            new = members or [c for c in [card] if not re.search(rf"(?m)^\s+{re.escape(c)}:", known)]       # netplan wants every card to be named somewhere
            if new:
                body = ["  ethernets:\n" + "\n".join(f"    {c}: {{dhcp4: false}}" for c in new)] + body
        text = "# Written by j++.\nnetwork:\n  version: 2\n" + "\n".join(body) + "\n"
        gone = f"rm -f {path}; netplan apply" + ("" if what in ("address", "route") else f"; ip link delete {name} 2>/dev/null; true")
        if cleared(ui, kind, x):
            gone = f"cp -a {OLD}-{name}/. /etc/netplan/; {gone}"
        return {path: text}, "netplan apply", gone

    if kind == "networkd":
        folder = "/etc/systemd/network"
        again = "networkctl reload; " + "; ".join(f"networkctl reconfigure {q(c)}" for c in ([card] if card else []) + members)
        if what in ("address", "route"):
            part = f"[Address]\nAddress={x['address']}\n" if what == "address" else f"[Route]\nDestination={x['to']}\nGateway={x['via']}\n"
            path = f"{folder}/{networkd_file(ui, card)}.d/jpp-{name}.conf"
            return {path: "# Written by j++.\n" + part}, again, f"rm -f {path}; {again}"
        extra = f"\n[VLAN]\nId={x['id']}\n" if what == "vlan" else f"\n[Bond]\nMode={x['mode']}\nMIIMonitorSec=100ms\n" if what == "bond" else "\n[Bridge]\nSTP=no\n"
        files = {f"{folder}/06-jpp-{name}.netdev": f"# Written by j++.\n[NetDev]\nName={name}\nKind={what}\n{extra}",
                 f"{folder}/06-jpp-{name}.network": f"# Written by j++.\n[Match]\nName={name}\n\n[Network]\n{method_lines(x)['networkd']}"}
        if what == "vlan":
            files[f"{folder}/{networkd_file(ui, card)}.d/jpp-{name}.conf"] = f"# Written by j++.\n[Network]\nVLAN={name}\n"
        for c in members:
            files[f"{folder}/04-jpp-{name}-{c}.network"] = f"# Written by j++.\n[Match]\nName={c}\n\n[Network]\n{what.capitalize()}={name}\n"
        downs = "; ".join(f"ip link set {q(c)} down" for c in members)
        return files, (downs + "; " if what == "bond" and members else "") + again, f"rm -f {' '.join(map(q, files))}; ip link delete {name}; {again}"

    # Debian's own: /etc/network/interfaces
    path = f"/etc/network/interfaces.d/jpp-{name}"
    if what == "address":
        family = "inet6" if ":" in x["address"] else "inet"
        text = f"# Written by j++: another address for {card}\niface {card} {family} static\n    address {x['address']}\n"
        return {path: text}, f"ip addr replace {x['address']} dev {q(card)}", f"rm -f {path}; ip addr del {x['address']} dev {q(card)}"
    if what == "route":
        path = f"/etc/network/if-up.d/jpp-{name}"
        line = f"ip route replace {x['to']} via {x['via']} dev {card}"
        return {path: f"#!/bin/sh\n# Written by j++: the way to {x['to']}\n[ \"$IFACE\" = {card} ] || exit 0\n{line} || true\n"}, f"chmod 755 {path}; {line}", f"rm -f {path}; ip route del {x['to']} via {x['via']} dev {card}"
    method, more = method_lines(x)["ifupdown"]
    if what == "vlan":
        ups = [f"ip link show {name} >/dev/null 2>&1 || ip link add link {card} name {name} type vlan id {x['id']}", f"ip link set {card} up"]
    elif what == "bond":
        ups = ["modprobe bonding max_bonds=0 2>/dev/null || true", f"ip link show {name} >/dev/null 2>&1 || ip link add {name} type bond mode {x['mode']} miimon 100"]
        ups += [f"ip link set {c} down; ip link set {c} master {name}; ip link set {c} up" for c in members]
    else:
        ups = [f"ip link show {name} >/dev/null 2>&1 || ip link add {name} type bridge stp_state 0 forward_delay 0"] + [f"ip link set {c} master {name}; ip link set {c} up" for c in members]
    text = f"# Written by j++: {KINDS[what]}\nauto {name}\niface {name} inet {method}\n" + "".join(f"    {ln}\n" for ln in more) + "".join(f"    pre-up {u}\n" for u in ups) + f"    post-down ip link del {name} || true\n"
    return {path: text}, f"ifup --force {name}", f"ifdown --force {name}; rm -f {path}; ip link del {name} 2>/dev/null; true"


def sourced(ui, kind):
    """Debian reads interfaces.d only when a line says so."""
    main = "/etc/network/interfaces"
    text = read(ui, main) or ""
    if kind != "ifupdown" or re.search(r"(?m)^\s*(source\s+/etc/network/interfaces\.d/\*|source-directory\s+(/etc/network/)?interfaces\.d)", text):
        return []
    return [Put(main, "source /etc/network/interfaces.d/*\n\n" + text, "644")]


def add(ui, x, title, done, lines=()):
    kind = manager(ui)
    files, use, gone = made(ui, kind, x)
    note = {k: v for k, v in x.items() if k != "name"}
    first = cleared(ui, kind, x)
    plan = ([Run(first, undo=f"cp -a {OLD}-{x['name']}/. /etc/netplan/; netplan apply", show="take the cards out of the old netplan files", timeout=90)] if first else []) + sourced(ui, kind) + ([Run(f"install -d {' '.join(sorted({os.path.dirname(p) for p in files}))}")] if files else [])
    plan += [Put(p, t, "755" if "/if-up.d/" in p else "600" if "netplan" in p else "644") for p, t in files.items()]
    plan += [Run(f"install -d -m 755 {HOLD}"), Put(f"{HOLD}/{x['name']}.json", json.dumps(dict(note, off=gone)) + "\n", "644"), Run(use, undo=gone, timeout=90)]
    return carry_out(ui, title, plan, done, lines)


def ready(ui):
    kind = manager(ui)
    if not kind:
        ui.say("I don't know what looks after the network here, so I'd rather not touch it.", bad=True)
    return kind


def with_size(t):
    if "/" not in t:
        return "With its size, like 192.168.5.2/24 or 2001:db8::5/64"
    try:
        x = ipaddress.ip_interface(t)
    except ValueError:
        return "That isn't an address. Like: 192.168.5.2/24 or 2001:db8::5/64"
    if x.version == 4 and x.network.prefixlen < 31 and x.ip in (x.network.network_address, x.network.broadcast_address):
        return "That address stands for the whole network. Choose another one."
    return None


def used(ui, address):
    ip = str(ipaddress.ip_interface(address).ip)
    return next((c["ifname"] for c in cards(ui, True) for a in c.get("addr_info", []) if a.get("local") == ip), None)


@action("net.extras")
def show(ui, target=None):
    settled(ui)
    rows, here = [], {c["ifname"]: c for c in cards(ui, True)}
    for x in extras():
        if x["kind"] == "address":
            state = "works" if used(ui, x["address"]) else "NOT there"
            what = f"{x['address']} on {x['card']}"
        elif x["kind"] == "route":
            net = str(ipaddress.ip_network(x["to"], strict=False))
            state = "works" if any(r.get("dst") == net.removesuffix("/32") for r in ip_json(ui, *(["-6"] if ":" in net else []), "route", "show")) else "NOT there"
            what = f"{x['to']} through {x['via']} on {x['card']}"
        else:
            c = here.get(x["name"])
            state = "works" if c and c.get("operstate") in ("UP", "UNKNOWN") else "no signal" if c else "NOT there"
            addr = ", ".join(f"{a['local']}/{a['prefixlen']}" for a in (c or {}).get("addr_info", []) if a.get("scope") == "global")
            what = (f"number {x['id']} on {x['card']}" if x["kind"] == "vlan" else f"{', '.join(x['cards'])}") + f"   {addr or 'no address'}"
        rows.append((x["name"], KINDS[x["kind"]], what, state))
    ui.page("More networks", table(rows, ["Name", "", "", ""], of="netextra") or "Nothing yet. Here come VLANs, bonds, bridges, more addresses and own routes that you make in j++.")


def free_name(kind, card):
    n, have = 1, [x["name"] for x in extras()]
    while f"{kind}-{card}-{n}" in have:
        n += 1
    return f"{kind}-{card}-{n}"


@action("net.address")
@guided("Another address for a card", "Which card", "Address")
def address(ui, w, target=None, **said):
    if not ready(ui):
        return
    card = pick_card(ui, w, given=said.get("card") or target)
    ip6 = re.search(r"\bip ?v6\b", getattr(ui, "typed", "").lower())
    addr = w.ask("Address", f"Which {'IPv6 ' if ip6 else ''}address? With its size, like {'2001:db8::5/64' if ip6 else '192.168.5.2/24 or 2001:db8::5/64'}:", given=said.get("ip") if "/" in (said.get("ip") or "") else None,
                 check=lambda t: with_size(t) or (f"{used(ui, t)} has that address already." if used(ui, t) else None))
    x = {"kind": "address", "name": free_name("address", card), "card": card, "address": str(ipaddress.ip_interface(addr))}
    add(ui, x, f"Give {card} the address {addr} too?", f"{card} also has the address {addr} now, also after a restart.", ["Its other addresses stay as they are."])


@action("net.addroute")
@guided("A route of your own", "To which network", "Through which address", "Which card")
def route(ui, w, target=None, **said):
    if not ready(ui):
        return

    def is_net(t):
        try:
            n = ipaddress.ip_network(t, strict=False)
        except ValueError:
            return "That isn't a network. Like: 10.20.0.0/16"
        return "That is the whole internet. For that, change the gateway: fixed or automatic address" if n.prefixlen == 0 else None
    to = w.ask("To which network", "Which network do you want to reach? Like 10.20.0.0/16", given=said.get("ip"), check=is_net)
    net = ipaddress.ip_network(to, strict=False)
    nets = [(c["ifname"], ipaddress.ip_interface(f"{a['local']}/{a['prefixlen']}").network) for c in cards(ui, True) for a in c.get("addr_info", []) if a.get("scope") == "global"]

    def card_for(t):
        return next((c for c, n in nets if ipaddress.ip_address(t).version == n.version and ipaddress.ip_address(t) in n), None)
    via = w.ask("Through which address", "The address of the router that knows the way there:",
                check=lambda t: one_address(t) or ("The router must have the same kind of address." if ipaddress.ip_address(t).version != net.version else None if card_for(t) else "No card of this server is in the same network as that router."))
    card = card_for(via)
    x = {"kind": "route", "name": "route-" + re.sub(r"\W+", "-", str(net)).strip("-"), "card": card, "to": str(net), "via": via}
    if any(e["name"] == x["name"] for e in extras()):
        ui.say(f"There is a route to {net} already. Remove it first: remove an extra network", bad=True)
        return
    add(ui, x, f"Reach {net} through {via}?", f"{net} is reached through {via} now, also after a restart.", [f"It goes out over {card}."])


def its_address(ui, w, name, now=None):
    """How something new gets its address. now: {address, gate, dns} of the card whose place it takes."""
    how = w.pick("Its address", [("static", "A fixed address"), ("dhcp", "Automatic   (the router gives one, DHCP)"), ("none", "None   (only for virtual machines, or for VLANs on it)")])
    x = {"how": how}
    if how == "static":
        x["address"] = str(ipaddress.ip_interface(w.ask("Address", f"Which address does {name} get? With its size, like 192.168.5.2/24:", (now or {}).get("address", ""),
                                                        check=lambda t: with_size(t) or (f"{used(ui, t)} has that address already." if used(ui, t) and str(ipaddress.ip_interface(t)) != (now or {}).get("address") else None))))
        net = ipaddress.ip_interface(x["address"]).network
        gate = w.ask("Gateway", "Gateway, only when the internet is behind it:", (now or {}).get("gate", ""), optional=True, check=lambda t: one_address(t) or (None if ipaddress.ip_address(t) in net else f"It must be in the same network, {net}."))
        x["gate"], x["dns"] = gate, (now or {}).get("dns") or [] if gate else []
    return x


@action("net.vlan")
@guided("Add a VLAN", "Which card", "Number", "Its address")
def vlan(ui, w, target=None, **said):
    if not ready(ui):
        return
    card = pick_card(ui, w, given=said.get("card") or target)
    number = w.ask("Number", "Its number (VLAN ID), as set at the switch:", check=lambda t: is_number(1, 4094)(t) or (f"{card}.{t} is there already." if any(c["ifname"] == f"{card}.{t}" for c in cards(ui, True)) else None))
    name = f"{card}.{int(number)}"
    x = {"kind": "vlan", "name": name, "card": card, "id": int(number), **its_address(ui, w, name)}
    if x["how"] == "dhcp":
        ui.say("Waiting for an address can take a minute.")
    add(ui, x, f"Add VLAN {number} on {card}?", f"{name} is there now, also after a restart.", [f"It is a card of its own, called {name}. The switch must send VLAN {number} to this server (a trunk, or tagged port)."])


MODES = [("active-backup", "One works, the others wait   (needs nothing at the switch)"), ("802.3ad", "All at once, LACP   (the switch must be set up for it)"), ("balance-alb", "All at once, without help of the switch")]


def together(ui, w, what, title, least, said):
    """A bond or a bridge out of cards. The card in use may be one of them; then its address moves."""
    kind = ready(ui)
    if not kind:
        return
    real = [c for c in cards(ui) if os.path.exists(f"/sys/class/net/{c['ifname']}/device") or c.get("linkinfo", {}).get("info_kind") in ("veth", "dummy")]
    real = [c for c in real if not c.get("master") and c["ifname"] != "lo"]
    if len(real) < least:
        ui.say(f"This needs {least} network cards that aren't in use for something like this already. I see {len(real)}.", bad=True)
        return
    names = [c["ifname"] for c in real]
    if what == "bond":
        text = w.ask("Which cards", f"Which cards work together? With spaces between them. There are: {', '.join(names)}", " ".join(names) if len(names) == 2 else "",
                     check=lambda t: "At least two, please." if len(set(t.split())) < 2 else next((f"There is no free card {c}." for c in t.split() if c not in names), None))
        chosen = list(dict.fromkeys(text.split()))
        mode = w.pick("How", MODES)
    else:
        rows = lines_of([(c["ifname"], ", ".join(a["local"] for a in c.get("addr_info", []) if a.get("scope") == "global") or "no address") for c in real])
        chosen, mode = [w.pick("Which card", list(zip(names, rows)), given=said.get("card"))], ""
    taken = [c["ifname"] for c in cards(ui, True)]
    guess = next(f"{'bond' if what == 'bond' else 'br'}{n}" for n in range(20) if f"{'bond' if what == 'bond' else 'br'}{n}" not in taken)
    name = w.ask("Name", "Its name:", guess, check=lambda t: (None if re.fullmatch(r"[a-z][a-z0-9]{0,11}", t) else "Up to 12 small letters and digits, please.") or (f"There is a card {t} already." if t in taken else None))
    main, gate = main_card(ui)
    old = next((c for c in real if c["ifname"] in chosen and (c["ifname"] == main or [a for a in c.get("addr_info", []) if a.get("scope") == "global" and a["family"] == "inet"])), None)
    now = None
    if old:
        from .network import dns_servers
        a = next((a for a in old.get("addr_info", []) if a.get("scope") == "global" and a["family"] == "inet"), None)
        now = {"address": f"{a['local']}/{a['prefixlen']}" if a else "", "gate": gate if old["ifname"] == main else "", "dns": [d for d in dns_servers(ui) if not d.startswith("127.")]}
    x = {"kind": what, "name": name, "cards": chosen, "mode": mode, **its_address(ui, w, name, now)}
    words = f"{name} takes over the network cable{'s' * (len(chosen) > 1)} of {', '.join(chosen)}."
    if not old:
        add(ui, x, title, f"{name} is there now, also after a restart.", [words])
        return
    # the address moves from the card to the new one, so it goes back by itself when nobody says yes
    files, use, gone = made(ui, kind, x)
    before = cleared(ui, kind, x)
    if kind == "ifupdown":
        for c in chosen:
            path = next((f for f in ["/etc/network/interfaces", *sorted(glob.glob("/etc/network/interfaces.d/*"))] if re.search(rf"(?m)^\s*iface\s+{re.escape(c)}\s+inet\s", files.get(f, read(ui, f) or ""))), None)
            if path:
                files[path] = interfaces_text(files.get(path, read(ui, path) or ""), c, "manual")
        before = "; ".join(f"ifdown --force {q(c)}; ip addr flush dev {q(c)} scope global" for c in chosen) + "; true"
        back = f"ifdown --force {name}; ip link del {name}; true", "; ".join(f"ip link set {q(c)} nomaster; ifup --force {q(c)}" for c in chosen)
    else:
        back = f"{gone}; true", {"netplan": "netplan apply", "networkd": "networkctl reload; " + "; ".join(f"networkctl reconfigure {q(c)}" for c in chosen)}.get(kind, "true")
    for p in files:
        os.path.isdir(os.path.dirname(p)) or ui.capture(["install", "-d", os.path.dirname(p)], root=True)
    files[f"{HOLD}/{name}.json"] = json.dumps(dict({k: v for k, v in x.items() if k != "name"}, off=gone, had=old["ifname"])) + "\n"
    ui.ready()
    ui.capture(["install", "-d", "-m", "755", HOLD], root=True)
    over = used_card(ui) in chosen
    lines = [words, f"It gets {x['address']}." if x["how"] == "static" else "It asks the router for an address." if x["how"] == "dhcp" else "Careful: it gets no address."]
    if over:
        lines.append("Your connection stops for a moment. If it doesn't come back, connect again and open j++: it asks if you want to keep this.")
    lines.append("If nobody says yes within 3 minutes, everything goes back by itself.")
    change_address(ui, name, files, use, before, lines, f"{name} is there, with {', '.join(chosen)}", over, back=back)


@action("net.bond")
@guided("Cards that work as one", "Which cards", "How", "Name", "Its address")
def bond(ui, w, target=None, **said):
    together(ui, w, "bond", "Join the cards?", 2, said)


@action("net.bridge")
@guided("Make a bridge", "Which card", "Name", "Its address")
def bridge(ui, w, target=None, **said):
    together(ui, w, "bridge", "Make a bridge?", 1, said)


@action("net.dropextra")
@guided("Remove one of these networks", "Which one")
def drop(ui, w, target=None, **said):
    settled(ui)
    rows = extras()
    name = w.pick("Which one", [(x["name"], f"{x['name']}   {KINDS[x['kind']]}{'   ' + (x.get('address') or x.get('to') or '') if x['kind'] in ('address', 'route') else ''}") for x in rows], given=said.get("name") or target,
                  empty="There are none that j++ made.")
    x = next(e for e in rows if e["name"] == name)
    card = used_card(ui)
    here = os.environ.get("SSH_CONNECTION", "").split()
    if card == name or x["kind"] == "address" and len(here) == 4 and x["address"].split("/")[0] == here[2]:
        ui.say("You're connected through it right now, so removing it would lock you out. Connect another way first.", bad=True)
        return
    if x.get("had"):
        kind, c = manager(ui), x["had"]
        plan, told = [Run(x["off"], fine=True, timeout=90)], "the address it had before"             # these two brought the old settings back with that
        if kind in ("ifupdown", "networkd"):
            files, use, before = address_plan(ui, kind, c, x["how"] == "static", x.get("address", ""), x.get("gate", ""), x.get("dns") or [])
            told = f"the address {x.get('address') or 'from the router'}"
            plan += [Put(p, t, "644") for p, t in files.items()] + [Run(f"ip link set {q(c)} nomaster 2>/dev/null; {use}", timeout=90)]
        carry_out(ui, f"Remove {name}?", plan + [Run(f"rm -f {HOLD}/{name}.json")], f"{name} is gone, and {c} has its address again.", [f"{c} gets back {told}."], undoable=False)
        return
    files, use, gone = made(ui, manager(ui), x)
    keep = f"/var/lib/jpp/net/{name}.json"
    put = "; ".join([f"printf %s {q(t)} > {q(p)}" + (f"; chmod 755 {q(p)}" if "/if-up.d/" in p else "") for p, t in files.items()] + [use])
    carry_out(ui, f"Remove {name}?", [Run(x["off"], undo=put, timeout=60), Run(f"install -d /var/lib/jpp/net && mv {HOLD}/{name}.json {keep}", undo=f"mv {keep} {HOLD}/{name}.json")], f"{name} is gone.",
              ["Whatever uses it loses its connection."])
