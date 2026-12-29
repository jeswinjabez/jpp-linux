"""This server as a router: it shares its internet with other computers and sends ports on to them.

All rules are in one script, /etc/jpp/router.sh, that runs at every start. Its first lines say in
plain words what it does, and j++ reads those again. It makes its own chains, so the rules of ufw and Docker stay as they are.
The VPN (vpn.py) uses the same script.
"""
import ipaddress
import re

from . import network, system
from .steps import Put, Run, action, carry_out, guided, is_port, lines_of, look, need, q, read, table
from .things import Thing

SCRIPT, UNIT, SYSCTL = "/etc/jpp/router.sh", "/etc/systemd/system/jpp-router.service", "/etc/sysctl.d/60-jpp-router.conf"
REACH = {"server": "only this server", "network": "this server and its network", "everything": "everything, also the internet through this server"}


def rules(ui):
    """What the script does: [("share", inside, outside), ("forward", tcp, port, address, port there), ("vpn", card, network, reach),
    ("inner", bridge) for the network of virtual machines]"""
    return [tuple(ln[3:].split()) for ln in (read(ui, SCRIPT) or "").splitlines() if ln.startswith("#: ")]


def own_networks(ui, but=()):
    """[(card, network)] this server is in, like ("eth0", "192.168.1.0/24"). Without the ones of containers."""
    out = []
    for c in network.cards(ui, True):
        if c["ifname"] in ("lo", *but) or network.INNER.match(c["ifname"]):
            continue
        out += [(c["ifname"], str(ipaddress.ip_network(f"{a['local']}/{a['prefixlen']}", strict=False))) for a in c.get("addr_info", []) if a.get("family") == "inet" and a.get("scope") == "global" and a["prefixlen"] < 32]
    return out


def script(rows, lans=()):
    """The text of the script. lans: the networks this server is in, for a VPN that may reach them."""
    out = ["#!/bin/sh", "# Written by j++. It runs at every start of the server and after every change.", "# To change it: j++, Local network, Internet sharing."]
    out += ["#: " + " ".join(map(str, r)) for r in rows]
    out += ["", "ipt() { iptables -w 10 \"$@\"; }", "for t in filter:FORWARD:JPP-FORWARD nat:PREROUTING:JPP-IN nat:POSTROUTING:JPP-OUT; do",
            "    table=${t%%:*}; rest=${t#*:}; chain=${rest%%:*}; own=${rest#*:}", "    ipt -t $table -N $own 2>/dev/null || ipt -t $table -F $own",
            "    while ipt -t $table -D $chain -j $own 2>/dev/null; do :; done", "done", "[ \"$1\" = stop ] && exit 0"]
    if rows:
        out += ["ipt -I FORWARD -j JPP-FORWARD", "ipt -t nat -I PREROUTING -j JPP-IN", "ipt -t nat -A POSTROUTING -j JPP-OUT",
                "ipt -A JPP-FORWARD -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT"]
    for r in rows:
        if r[0] == "share":
            out += [f"ipt -A JPP-FORWARD -i {r[1]} -o {r[2]} -j ACCEPT", f"ipt -t nat -A JPP-OUT -o {r[2]} -m addrtype ! --src-type LOCAL -j MASQUERADE"]
        elif r[0] == "inner":                       # ufw and Docker would stop them
            out += [f"ipt -A JPP-FORWARD -i {r[1]} -j ACCEPT"]
        elif r[0] == "forward":
            _, kind, port, ip, there = r
            out += [f"ipt -t nat -A JPP-IN -p {kind} --dport {port} -m addrtype --dst-type LOCAL -j DNAT --to-destination {ip}:{there}",
                    f"ipt -A JPP-FORWARD -p {kind} -d {ip} --dport {there} -m conntrack --ctstate DNAT -j ACCEPT",
                    f"ipt -t nat -A JPP-OUT -p {kind} -d {ip} --dport {there} -m conntrack --ctstate DNAT -j MASQUERADE"]
        elif r[0] == "vpn":
            _, card, net, reach = r
            if reach == "everything":
                out += [f"ipt -A JPP-FORWARD -i {card} -j ACCEPT", f"ipt -t nat -A JPP-OUT -s {net} ! -o {card} -j MASQUERADE"]
            else:
                for lan in lans if reach == "network" else ():
                    out += [f"ipt -A JPP-FORWARD -i {card} -d {lan} -j ACCEPT", f"ipt -t nat -A JPP-OUT -s {net} -d {lan} -j MASQUERADE"]
                out += [f"ipt -A JPP-FORWARD -i {card} -j DROP"]
    return "\n".join(out + ["exit 0"]) + "\n"


SERVICE = """# Written by j++.
[Unit]
Description=j++: sharing the internet and sending ports on
After=network-pre.target ufw.service docker.service
Wants=network-pre.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/sh /etc/jpp/router.sh
ExecStop=/bin/sh /etc/jpp/router.sh stop

[Install]
WantedBy=multi-user.target
"""


def plan_for(ui, rows):
    """The steps that make these the rules. With no rules left, everything of it goes away."""
    again = f"[ ! -e {SCRIPT} ] || systemctl restart jpp-router"
    if rows:
        lans = [net for _, net in own_networks(ui, [r[1] for r in rows if r[0] == "vpn"])]
        fresh, first = read(ui, UNIT) is None, not rules(ui)
        return [Put(SYSCTL, "# Written by j++: this server passes on what is meant for others.\nnet.ipv4.ip_forward = 1\n"), Run("sysctl -q -w net.ipv4.ip_forward=1"),
                Put(SCRIPT, script(rows, lans), mode="755")] + ([Put(UNIT, SERVICE), Run("systemctl daemon-reload", undo="systemctl daemon-reload")] if fresh else []) + \
               [Run("systemctl enable -q jpp-router", undo="systemctl disable -q jpp-router" if first else None), Run(again, undo="systemctl stop jpp-router" if first else again)]
    back = "systemctl enable -q --now jpp-router"
    return [Run("systemctl disable -q --now jpp-router", undo=back), Put(SCRIPT, script([]), mode="755"), Run(f"rm -f {SYSCTL}", undo=f"echo net.ipv4.ip_forward = 1 > {SYSCTL}")]


def iptables(ui):
    return need(ui, "iptables", "iptables sets the rules for passing things on. It is a small program from Debian.")


@action("router.status")
def status(ui, target=None):
    rows = rules(ui)
    if not rows:
        ui.say("Nothing is shared or sent on. Type: share the internet, or: forward a port")
        return
    out, things = [], []
    for r in rows:
        if r[0] == "share":
            out.append((f"Computers behind {r[1]}", f"use the internet through {r[2]}"))
            things.append(Thing("share_net", r[1]))
    for r in rows:
        if r[0] == "forward":
            out.append((f"Port {r[2]} ({r[1]})", f"goes to {r[3]}, port {r[4]}"))
            things.append(Thing("forward", f"{r[2]}/{r[1]}", title=f"Port {r[2]} goes to {r[3]}", ip=r[3], port=r[4]))
    for r in rows:
        if r[0] == "vpn":
            out.append((f"VPN devices ({r[2]})", f"may reach {REACH.get(r[3], r[3])}"))
            things.append(None)
    for r in rows:
        if r[0] == "inner":
            out.append(("Virtual machines" if r[1] == "virbr0" else "Small Linux systems", "reach the internet and your network through this server"))
            things.append(None)
    works = system.is_active("jpp-router") == "active"
    ui.page("Internet sharing", ("" if works else "It is turned off right now. To start it, type: start jpp-router\n\n") + table(out, of=things))


@action("router.share")
@guided("Share the internet", "To the internet", "The other computers")
def share(ui, w, target=None, **said):
    main = network.main_card(ui)[0]
    rows = [c for c in network.cards(ui, True) if c["ifname"] != "lo" and not network.INNER.match(c["ifname"]) and not re.match(r"vpn\d|wg\d|tun\d", c["ifname"])]
    if len(rows) < 2:
        ui.say("For this the server needs two network cards: one to the internet, one to the other computers. I only found one.", bad=True)
        return

    def lines(cards):
        return list(zip([c["ifname"] for c in cards], lines_of([(c["ifname"], " ".join(a["local"] for a in c.get("addr_info", []) if a["family"] == "inet"), network.card_state(c)[1]) for c in cards])))
    outside = w.pick("To the internet", sorted(lines(rows), key=lambda p: p[0] != main))
    inside = w.pick("The other computers", lines([c for c in rows if c["ifname"] != outside]))
    have = rules(ui)
    if ("share", inside, outside) in have:
        ui.say(f"The computers behind {inside} use the internet through {outside} already.")
        return
    if not iptables(ui):
        return
    ip = next((a["local"] for c in rows if c["ifname"] == inside for a in c.get("addr_info", []) if a["family"] == "inet"), None)
    notes = [f"The other computers need this server as their gateway{f': {ip}' if ip else ''}. To tell them by itself, type: give out addresses"]
    if not ip:
        notes.insert(0, f"{inside} has no address yet. Give it one first, type: fixed ip address")
    new = [r for r in have if r[:2] != ("share", inside)] + [("share", inside, outside)]
    carry_out(ui, f"Share the internet of {outside} with {inside}?", plan_for(ui, new), f"The computers behind {inside} can use the internet through this server.", notes)


@action("router.stop")
@guided("Stop sharing the internet", "With whom")
def unshare(ui, w, target=None, **said):
    have = rules(ui)
    inside = w.pick("With whom", [(r[1], f"The computers behind {r[1]}") for r in have if r[0] == "share"], given=target, empty="The internet isn't shared now.")
    carry_out(ui, f"Stop sharing the internet with {inside}?", plan_for(ui, [r for r in have if r[:2] != ("share", inside)]), f"The computers behind {inside} can't use the internet through this server any more.")


# ---------- sending a port on ----------

def is_ip(text):
    try:
        ipaddress.IPv4Address(text)
    except ValueError:
        return "Give the address of the other computer, like 192.168.1.20."
    return None


@action("forward.add")
@guided("Send a port to another computer", "Port here", "Other computer", "Port there", "Kind")
def forward(ui, w, target=None, **said):
    have = rules(ui)
    mine = system.ssh_ports()
    port = w.ask("Port here", "Which port on this server?", given=(said.get("port") or "").split("/")[0] or None,
                 check=lambda t: is_port(t) or ("That port is your own way in (SSH). Choose another one." if int(t) in mine else f"Port {t} goes to {next(r[3] for r in have if r[0] == 'forward' and r[2] == t)} already." if any(r[0] == "forward" and r[2] == t for r in have) else None))
    ip = w.ask("Other computer", "The address of the other computer, like 192.168.1.20.", check=is_ip, given=said.get("ip"))
    there = w.ask("Port there", "Which port on the other computer?", default=port, check=is_port)
    kind = w.pick("Kind", [("tcp", "TCP: websites, remote login and nearly everything else"), ("udp", "UDP: games, phone calls, VPN"), ("both", "Both")])
    kinds = ["tcp", "udp"] if kind == "both" else [kind]
    if not iptables(ui):
        return
    user = next((p for p in network.listening(ui) if str(p[0]) == port), None)
    notes = [f"Everybody who can reach port {port} of this server reaches {ip} then."]
    if user:
        notes.append(f"Something on this server uses port {port} itself. From outside it can't be reached any more, everything goes to {ip}.")
    if not any(ipaddress.ip_address(ip) in ipaddress.ip_network(net) for _, net in own_networks(ui)):
        notes.append(f"{ip} isn't in a network of this server, so it goes through the internet.")
    new = have + [("forward", k, port, ip, there) for k in kinds]
    carry_out(ui, f"Send port {port} to {ip}?", plan_for(ui, new), f"Port {port} goes to {ip}, port {there}. To test it, use another computer: from this server itself it doesn't work.", notes,
              log=f"Port {port} goes to {ip}, port {there}")


@action("forward.remove")
@guided("Stop sending a port on", "Which port")
def unforward(ui, w, target=None, **said):
    have = rules(ui)
    ports = [r for r in have if r[0] == "forward"]
    given = said.get("port") or target
    if given and "/" not in given:
        given = next((f"{r[2]}/{r[1]}" for r in ports if r[2] == given), given)
    which = w.pick("Which port", list(zip([f"{r[2]}/{r[1]}" for r in ports], lines_of([(f"Port {r[2]}", r[1], f"to {r[3]}, port {r[4]}") for r in ports]))), given=given, empty="No port is sent on.")
    port, kind = which.split("/")
    carry_out(ui, f"Stop sending port {port} on?", plan_for(ui, [r for r in have if (r[0], r[1], r[2]) != ("forward", kind, port)]), f"Port {port} stays on this server again.")


def let_inside(ui, bridge):
    """Steps so that machines inside this server get an address and reach the internet, whatever ufw and Docker say."""
    have = rules(ui)
    plan = allow(ui, f"allow in on {bridge}")
    return plan if ("inner", bridge) in have or not system.have("iptables") else plan + plan_for(ui, [*have, ("inner", bridge)])


def allow(ui, *lines):
    """Steps that open the firewall, also for when it is turned on later. lines: what comes after "ufw"."""
    from .security import fw_rules
    if not system.have("ufw"):
        return []
    have = fw_rules(ui)
    return [Run(f"ufw {ln}", undo=f"ufw delete {ln}") for ln in lines if ln not in have]


def beside(ui):
    """Steps that let the networks of virtual machines and small systems have their own name server. A dnsmasq with
    Debian's settings takes port 53 of all networks, and then they can't start."""
    if system.is_active("dnsmasq") != "active" or not re.search(r"(?m)^\S+\s+\S+\s+\S+\s+(?:0\.0\.0\.0|\*|\[::\]):53\s", look(ui, "ss", "-lnuH")[1]):
        return []
    again = "systemctl restart dnsmasq"
    return [Put("/etc/dnsmasq.d/jpp-beside.conf", "# Written by j++: leaves room for the name servers of virtual machines and small systems.\nbind-dynamic\nexcept-interface=virbr0\nexcept-interface=lxcbr0\n", mode="644"),
            Run(again, undo=again)]


def close(ui, *lines):
    """Steps that take those away again."""
    from .security import fw_rules
    have = fw_rules(ui) if system.have("ufw") else []
    return [Run(f"ufw delete {ln}", undo=f"ufw {ln}", fine=True) for ln in lines if ln in have]


__all__ = ["allow", "close", "is_ip", "let_inside", "own_networks", "plan_for", "q", "rules"]
