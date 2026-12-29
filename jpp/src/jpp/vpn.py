"""A VPN: a safe way into this server and its network from anywhere, for laptops and phones.

WireGuard is the usual choice. OpenVPN is there for networks that only let websites through.
The VPN of j++ is the network card vpn0. Each device has its own key, so one can be thrown out.
"""
import base64
import glob
import ipaddress
import os
import re
import time

from . import network, router, system
from .steps import Put, Run, action, carry_out, guided, is_host, is_name, is_port, lines_of, look, need, q, read, table
from .things import Thing

CARD, WG = "vpn0", "/etc/wireguard"
CONF, DEVICES = f"{WG}/{CARD}.conf", f"{WG}/{CARD}-devices"
OVPN, PKI, OVPN_DEVICES = "/etc/openvpn/server/vpn0.conf", "/etc/openvpn/vpn0-keys", "/etc/openvpn/vpn0-devices"
STATUS = "/run/openvpn-server/status-vpn0.log"
RSA = f"EASYRSA_BATCH=1 EASYRSA_PKI={PKI} EASYRSA_ALGO=ec EASYRSA_CURVE=prime256v1 EASYRSA_CA_EXPIRE=7300 EASYRSA_CERT_EXPIRE=7300 EASYRSA_CRL_DAYS=7300 /usr/share/easy-rsa/easyrsa"


def kind(ui):
    """Which VPN j++ made here: "wireguard", "openvpn" or None."""
    if read(ui, CONF):
        return "wireguard"
    return "openvpn" if read(ui, OVPN) else None


def unit(which):
    return f"wg-quick@{CARD}" if which == "wireguard" else f"openvpn-server@{CARD}"


def facts(ui):
    """What was chosen when the VPN was made: {address, port, net, reach...}. It is in the first lines of its file."""
    text = read(ui, CONF) or read(ui, OVPN) or ""
    return dict(ln[3:].split(" ", 1) for ln in text.splitlines() if ln.startswith("#: ") and " " in ln[3:])


def none_yet(ui):
    ui.say("There's no VPN on this server yet. Type: set up a vpn", bad=True)


def private_key():
    """A new WireGuard key: 32 random bytes, a few bits set as the rules want."""
    raw = bytearray(os.urandom(32))
    raw[0] &= 248
    raw[31] = raw[31] & 127 | 64
    return base64.b64encode(bytes(raw)).decode()


def public_key(ui, private):
    ok, out = look(ui, "wg", "pubkey", data=private + "\n")
    return out.strip() if ok else ""


def devices(ui):
    """[{name, ip, key}] that may come in."""
    if kind(ui) == "wireguard":
        out = []
        for part in re.split(r"(?m)^\[Peer\]", read(ui, CONF) or "")[1:]:
            name, key, ip = re.search(r"(?m)^# (.+)", part), re.search(r"(?m)^PublicKey *= *(\S+)", part), re.search(r"(?m)^AllowedIPs *= *([\d.]+)", part)
            if name and key and ip:
                out.append({"name": name.group(1).strip(), "key": key.group(1), "ip": ip.group(1)})
        return sorted(out, key=lambda d: d["name"])
    ok, out = look(ui, "ls", OVPN_DEVICES, root=True)
    return [{"name": f[:-5], "key": f[:-5], "ip": ""} for f in sorted(out.split()) if ok and f.endswith(".ovpn")]


def seen(ui):
    """{key: (seconds since the last sign or None, address, bytes from it, bytes to it)}"""
    now, out = time.time(), {}
    if kind(ui) == "wireguard":
        ok, text = look(ui, "wg", "show", CARD, "dump", root=True)
        for ln in text.splitlines()[1:] if ok else []:
            p = ln.split("\t")
            if len(p) >= 7:
                out[p[0]] = (now - int(p[4]) if int(p[4]) else None, p[2].rsplit(":", 1)[0].strip("[]").replace("(none)", ""), int(p[5]), int(p[6]))
        return out
    for ln in (read(ui, STATUS) or "").splitlines():
        p = ln.split(",")
        if p[0] == "CLIENT_LIST" and len(p) > 8:
            out[p[1]] = (0, p[2].split(":")[-2 if ":" in p[2] else 0], int(p[5]), int(p[6]))
    return out


def ago(seconds):
    return "just now" if seconds < 60 else system.many(int(seconds // 60), "minute") + " ago" if seconds < 7200 else system.many(int(seconds // 3600), "hour") + " ago" if seconds < 172800 else system.many(int(seconds // 86400), "day") + " ago"


def connected(ui):
    """Names of the devices that are in right now. WireGuard says hello every two minutes."""
    signs = seen(ui)
    return [d["name"] for d in devices(ui) if signs.get(d["key"], (None,))[0] is not None and signs[d["key"]][0] < 190]


@action("vpn.status")
def status(ui, target=None):
    which = kind(ui)
    if not which:
        away = joined(ui)
        if away:
            ui.page("VPN", "This server has no VPN of its own.\n\n## Connected to\n" + table([(n, "on" if on else "off") for n, _, on in away], ["VPN", ""]))
        else:
            none_yet(ui)
        return
    f, on, signs, rows = facts(ui), system.is_active(unit(which)) == "active", seen(ui), []
    for d in devices(ui):
        since, where, got, sent = signs.get(d["key"], (None, "", 0, 0))
        rows.append((d["name"], "connected" if since is not None and since < 190 else "last seen " + ago(since) if since is not None else "not now" if which == "openvpn" else "never seen yet", d["ip"], where, system.gigabytes(got) if got else "", system.gigabytes(sent) if sent else ""))
    state = "On" if on else "Off. To start it, type: turn on the vpn"
    out = [f"{state} \u00b7 {'WireGuard' if which == 'wireguard' else 'OpenVPN'} \u00b7 devices come in at {f.get('address', '?')}, port {f.get('port', '?')} ({f.get('proto', 'udp').upper()})",
           f"They may reach {router.REACH.get(f.get('reach'), '?')}.", ""]
    if on and behind_router(ui, f.get("address", "")):
        out += [f"This server is behind another router. That one has to send port {f.get('port')} ({f.get('proto', 'udp').upper()}) to {behind_router(ui, f.get('address', ''))}.", ""]
    away = joined(ui)
    more = "\n\n## This server is connected to\n" + table([(n, "on" if on_ else "off") for n, _, on_ in away], ["VPN", ""]) if away else ""
    ui.page("VPN", "\n".join(out) + (table(rows, ["Device", "", "Address", "From", "Sent", "Got"], of="vpndevice") or "No device yet. Type: add a phone to the vpn") + more)


def behind_router(ui, address):
    """The address of this server at home, when others know it by another one. Else None."""
    mine = [a["local"] for c in network.cards(ui) for a in c.get("addr_info", []) if a.get("family") == "inet" and a.get("scope") == "global"]
    if not mine or address in mine or not all(ipaddress.ip_address(a).is_private for a in mine):
        return None
    try:
        return None if ipaddress.ip_address(address).is_private else mine[0]
    except ValueError:
        return mine[0]


# ---------- making it ----------

def free_net(ui):
    """A network for the devices that isn't in use here."""
    used = [ipaddress.ip_network(net) for _, net in router.own_networks(ui)]
    for r in network.ip_json(ui, "route", "show"):
        try:
            used.append(ipaddress.ip_network(r.get("dst", ""), strict=False))
        except ValueError:
            continue
    return next(str(n) for n in (ipaddress.ip_network(f"10.{b}.0.0/24") for b in [66, 77, 88, 99, *range(100, 250)]) if not any(n.overlaps(u) for u in used))


def dns_for(ui):
    """A DNS server that devices can use when all their internet goes through here."""
    good = [d for d in network.dns_servers(ui) if not d.startswith("127.") and ":" not in d]
    return good[0] if good else "9.9.9.9"


REACHES = [("network", "This server and the network it is in"), ("server", "Only this server"), ("everything", "Everything: all their internet goes through here too")]


@action("vpn.setup")
@guided("Set up a VPN", "Kind", "Address from outside", "Port", "Devices may reach")
def setup(ui, w, target=None, **said):
    old = kind(ui)
    if old:
        ui.say("There's a VPN already. Type: add a device to the vpn" + ("" if system.is_active(unit(old)) == "active" else ", or: turn on the vpn"))
        return
    typed = getattr(ui, "typed", "").lower()
    which = w.pick("Kind", [("wireguard", "WireGuard: new, fast and simple. Take this one when you aren't sure"), ("openvpn", "OpenVPN: older, also works where only websites are allowed")],
                   given="openvpn" if "openvpn" in typed else "wireguard" if "wireguard" in typed else None)
    if os.path.exists(f"/sys/class/net/{CARD}"):
        ui.say(f"There's a network card {CARD} here already, made by something else. j++ doesn't touch it.", bad=True)
        return
    mine = [a["local"] for c in network.cards(ui) for a in c.get("addr_info", []) if a.get("family") == "inet" and a.get("scope") == "global"]
    outside = next((a for a in mine if not ipaddress.ip_address(a).is_private), None)
    if not outside and mine:
        outside = seen_from_outside() or mine[0]
    address = w.ask("Address from outside", "The address or name of this server on the internet. Devices look for it there." + (f" Here it is {mine[0]}." if mine else ""), default=outside or "", check=is_host)
    proto = "udp" if which == "wireguard" else w.pick("How", [("udp", "The usual way (UDP): faster"), ("tcp", "Like a website (TCP): gets through nearly everywhere")])
    busy = {str(p[0]) for p in network.listening(ui) if p[1] == proto}
    port = w.ask("Port", "Which port?" + (" 443 looks like a website from outside." if proto == "tcp" else ""), default="51820" if which == "wireguard" else "443" if proto == "tcp" and "443" not in busy else "1194",
                 check=lambda t: is_port(t) or ("Something else uses that port already." if t in busy else None))
    reach = w.pick("Devices may reach", REACHES)
    if not need(ui, "wireguard-tools qrencode iptables", "WireGuard and a program that draws codes for phones, both from Debian.", "wg") if which == "wireguard" else \
            not need(ui, "openvpn easy-rsa iptables", "OpenVPN and the program that makes its keys, both from Debian.", "openvpn"):
        return
    net = free_net(ui)
    server = str(ipaddress.ip_network(net)[1])
    known = f"#: address {address}\n#: port {port}\n#: proto {proto}\n#: net {net}\n#: reach {reach}\n"
    if which == "wireguard":
        plan = [Run(f"install -d -m 700 {DEVICES}"), Put(CONF, f"# Written by j++. To change it: j++, Local network, VPN.\n{known}[Interface]\nAddress = {server}/24\nListenPort = {port}\nPrivateKey = {private_key()}\n", mode="600", secret=True)]
    else:
        plan = openvpn_plan(ui, known, net, port, proto, reach)
    rows = [r for r in router.rules(ui) if r[0] != "vpn"] + [("vpn", CARD, net, reach)]
    plan += router.allow(ui, f"allow {port}/{proto}", f"allow in on {CARD}") + router.plan_for(ui, rows)
    plan.append(Run(f"systemctl enable -q --now {unit(which)}", undo=f"systemctl disable -q --now {unit(which)}", explain=lambda out: reason(ui, which)))
    notes = [f"Devices that are in it get an address like {ipaddress.ip_network(net)[2]} and may use everything on this server itself."]
    if behind_router(ui, address):
        notes.append(f"This server is behind another router. Tell that router to send port {port} ({proto.upper()}) to {behind_router(ui, address)}, else nobody gets in from outside.")
    carry_out(ui, "Set up the VPN?", plan, "The VPN is on. Now let a device in. Type: add a phone to the vpn, or: add a laptop to the vpn", notes, undo_what="Take the VPN away", log="Set up a VPN")


def seen_from_outside():
    from .websites import public_address
    return public_address()


def reason(ui, which):
    ok, out = look(ui, "journalctl", "-u", unit(which), "-n", "15", "-o", "cat", "--no-pager", root=True)
    if re.search(r"Unknown device type|Protocol not supported|Cannot open TUN", out):
        return "The kernel of this server can't do this. That happens inside a container, or on a rented server without its own kernel."
    return next((ln for ln in reversed(out.splitlines()) if re.search(r"error|cannot|failed|unable", ln, re.I) and "Failed with result" not in ln), None)


def pushes(ui, reach):
    if reach == "everything":
        return f'push "redirect-gateway def1 bypass-dhcp"\npush "dhcp-option DNS {dns_for(ui)}"\n'
    if reach == "network":
        return "".join(f'push "route {ipaddress.ip_network(n).network_address} {ipaddress.ip_network(n).netmask} vpn_gateway 500"\n' for _, n in router.own_networks(ui, [CARD]))
    return ""


def openvpn_plan(ui, known, net, port, proto, reach):
    n = ipaddress.ip_network(net)
    conf = (f"# Written by j++. To change it: j++, Local network, VPN.\n{known}port {port}\nproto {proto}\ndev {CARD}\ndev-type tun\ntopology subnet\nserver {n.network_address} {n.netmask}\n"
            f"ca {PKI}/ca.crt\ncert {PKI}/issued/server.crt\nkey {PKI}/private/server.key\ndh none\ntls-crypt {PKI}/ta.key\ncrl-verify {PKI}/crl.pem\n"
            f"keepalive 10 60\npersist-tun\nverb 3\n" + ("explicit-exit-notify 1\n" if proto == "udp" else "") + pushes(ui, reach))
    return [Run(f"{RSA} init-pki && {RSA} build-ca nopass && {RSA} build-server-full server nopass && {RSA} gen-crl && openvpn --genkey tls-crypt {PKI}/ta.key", undo=f"rm -rf {PKI}", show=f"make the keys of the server in {PKI} (easy-rsa)"),
            Run(f"install -d -m 700 {OVPN_DEVICES}"), Put(OVPN, conf, mode="600")]


# ---------- devices ----------

def client_text(ui, private, ip, f, server_key):
    """What a phone or laptop needs, for WireGuard."""
    reach = f.get("reach")
    allowed = "0.0.0.0/0, ::/0" if reach == "everything" else ", ".join([f["net"]] + ([n for _, n in router.own_networks(ui, [CARD])] if reach == "network" else []))
    where = f"[{f['address']}]" if ":" in f["address"] else f["address"]
    return (f"[Interface]\nPrivateKey = {private}\nAddress = {ip}/32\n" + (f"DNS = {dns_for(ui)}\n" if reach == "everything" else "") +
            f"\n[Peer]\nPublicKey = {server_key}\nEndpoint = {where}:{f['port']}\nAllowedIPs = {allowed}\nPersistentKeepalive = 25\n")


def ovpn_line(f, name):
    """Shell line that makes the one file an OpenVPN device needs."""
    head = f"client\ndev tun\nproto {f['proto']}\nremote {f['address']} {f['port']}\nresolv-retry infinite\nnobind\npersist-tun\nremote-cert-tls server\nverb 3\n"
    part = "; ".join(f"echo '<{tag}>'; {cmd}; echo '</{tag}>'" for tag, cmd in (("ca", f"cat {PKI}/ca.crt"), ("cert", f"openssl x509 -in {PKI}/issued/{name}.crt"), ("key", f"cat {PKI}/private/{name}.key"), ("tls-crypt", f"grep -v '^#' {PKI}/ta.key")))
    return f"umask 077; {{ printf %s {q(head)}; {part}; }} > {OVPN_DEVICES}/{name}.ovpn"


def wg_again():
    """Use the changed file, without throwing anybody out."""
    return f"[ \"$(systemctl is-active wg-quick@{CARD})\" != active ] || {{ wg-quick strip {CARD} > /run/vpn0.strip && wg syncconf {CARD} /run/vpn0.strip; r=$?; rm -f /run/vpn0.strip; exit $r; }}"


@action("vpn.add")
@guided("Add a device to the VPN", "Name", "What it is")
def add(ui, w, target=None, **said):
    which = kind(ui)
    if not which:
        none_yet(ui)
        return
    given = said.get("device") or target
    phone = "phone" in getattr(ui, "typed", "").lower()
    have = devices(ui)
    name = w.ask("Name", "A name for the device, like anita-phone.", given=given, check=lambda t: is_name(t) or ("The server itself is called that." if t in ("server", "ca") else f"{t} is in the VPN already." if t in [d["name"] for d in have] else None))
    what = w.pick("What it is", [("phone", "A phone or tablet"), ("computer", "A laptop or other computer")][:: 1 if phone else -1])
    f = facts(ui)
    if which == "openvpn":
        if carry_out(ui, f"Let {name} into the VPN?", [Run(f"{RSA} build-client-full {q(name)} nopass", undo=drop_line(name), show=f"make a key for {name} (easy-rsa)"), Run(ovpn_line(f, name), show=f"write {OVPN_DEVICES}/{name}.ovpn", undo=f"rm -f {OVPN_DEVICES}/{name}.ovpn")],
                     f"{name} may come in. To see its settings again, type: vpn settings of {name}", undo_what=f"Take {name} out of the VPN", log=f"Let {name} into the VPN"):
            hand_over(ui, name, what)
        return
    text = read(ui, CONF)
    server_key = public_key(ui, re.search(r"(?m)^PrivateKey *= *(\S+)", text).group(1))
    used = {d["ip"] for d in have}
    ip = next((str(a) for a in list(ipaddress.ip_network(f["net"]).hosts())[1:] if str(a) not in used), None)
    if not ip:
        ui.say("The VPN is full: 253 devices are in it.", bad=True)
        return
    private = private_key()
    public = public_key(ui, private)
    if not public or not server_key:
        ui.say("I couldn't make a key. Is wireguard-tools still installed?", bad=True)
        return
    mine = client_text(ui, private, ip, f, server_key)
    plan = [Put(f"{DEVICES}/{name}.conf", mine, mode="600", secret=True), Put(CONF, text.rstrip("\n") + f"\n\n[Peer]\n# {name}\nPublicKey = {public}\nAllowedIPs = {ip}/32\n", mode="600", secret=True), Run(wg_again(), undo=wg_again(), show=f"wg syncconf {CARD}")]
    if carry_out(ui, f"Let {name} into the VPN?", plan, f"{name} may come in. To see its settings again, type: vpn settings of {name}", [f"It gets the address {ip}."], undo_what=f"Take {name} out of the VPN", log=f"Let {name} into the VPN"):
        hand_over(ui, name, what)


def settings_of(ui, name):
    path = f"{DEVICES}/{name}.conf" if kind(ui) == "wireguard" else f"{OVPN_DEVICES}/{name}.ovpn"
    return path, read(ui, path)


def hand_over(ui, name, what):
    """Show how the settings get onto the device."""
    path, text = settings_of(ui, name)
    if not text:
        ui.say(f"I don't have the settings of {name} here. Remove it and add it again.", bad=True)
        return
    wire, home = path.endswith(".conf"), os.path.expanduser("~")
    if what == "phone" and wire:
        ok, code = look(ui, "qrencode", "-t", "UTF8", "-m", "2", "-l", "L", data=text)
        from .theme import S
        if ok and S["on"] != "*":
            ui.page(f"VPN for {name}", "1. Get the app WireGuard on the phone.  2. Tap +, then Scan from QR code.\n"
                    "Don't see the whole square? Make this window bigger. Whoever has this code can come in.\n\n" + code)
            return
    copy = f"{home}/vpn-{name}{'.conf' if wire else '.ovpn'}"
    done = copy_to(ui, path, copy)
    app = "WireGuard, from wireguard.com" if wire else "OpenVPN Connect, from openvpn.net"
    get = f"  scp {system.me()}@{(os.environ.get('SSH_CONNECTION', '').split() + [''] * 4)[2] or 'SERVER'}:{copy} ."
    ui.page(f"VPN for {name}", "\n".join([f"1. Install {app}, on {name}.", f"2. Copy this file to it: {copy if done else path}", "   With WinSCP, or type this on a Mac or Linux computer:", get if done else "   (an admin has to fetch it)",
                                          f"3. {'Click Add Tunnel, choose the file, and click Activate' if wire else 'Open the file with it, and connect'}.", "", "In the same network as this server, turn the VPN off: there it isn't needed, and can get in the way.", "Whoever has this file can come in. Delete it here when it is copied.", "", "## What is in it", hidden(text)]))


def hidden(text):
    """The settings without the secret part."""
    text = re.sub(r"(?m)^(PrivateKey *= *)\S+", r"\1(secret)", text)
    return re.sub(r"(?s)<(key|tls-crypt)>.*?</\1>", r"<\1>(secret)</\1>", re.sub(r"(?s)<(ca|cert)>.*?</\1>", r"<\1>...</\1>", text))


def copy_to(ui, path, copy):
    """A copy in the home folder that only this person can read."""
    code, _ = ui.capture(["install", "-m", "600", "-o", str(os.getuid()), "-g", str(os.getgid()), path, copy], root=True)
    return code == 0


def the_device(ui, w, given=None):
    rows = devices(ui)
    return w.pick("Which device", list(zip([d["name"] for d in rows], lines_of([(d["name"], d["ip"]) for d in rows]))), given=given, empty="No device is in the VPN yet. Type: add a device to the vpn")


@action("vpn.show")
@guided("Settings of a VPN device", "Which device", "What it is")
def show(ui, w, target=None, **said):
    if not kind(ui):
        none_yet(ui)
        return
    name = the_device(ui, w, said.get("device") or target)
    what = w.pick("What it is", [("phone", "A phone or tablet: a code to scan"), ("computer", "A laptop or other computer: a file")]) if kind(ui) == "wireguard" else "computer"
    ui.ready()
    hand_over(ui, name, what)


def drop_line(name):
    return f"{RSA} revoke {q(name)} && {RSA} gen-crl"


@action("vpn.drop")
@guided("Remove a device from the VPN", "Which device")
def drop(ui, w, target=None, **said):
    which = kind(ui)
    if not which:
        none_yet(ui)
        return
    name = the_device(ui, w, said.get("device") or target)
    if which == "openvpn":
        carry_out(ui, f"Take {name} out of the VPN?", [Run(drop_line(name), show=f"stop the key of {name} (easy-rsa)"), Run(f"rm -f {OVPN_DEVICES}/{name}.ovpn"), Run(f"systemctl try-restart {unit(which)}")], f"{name} can't come in any more.",
                  ["Everybody is out for a few seconds. This can't be undone, but you can add the device again."])
        return
    text = read(ui, CONF)
    parts = re.split(r"(?m)^(?=\[Peer\])", text)
    new = "".join(p for p in parts if not re.search(rf"(?m)^# {re.escape(name)}\s*$", p) or not p.startswith("[Peer]"))
    path = f"{DEVICES}/{name}.conf"
    carry_out(ui, f"Take {name} out of the VPN?", [Put(CONF, new, mode="600", secret=True), Run(f"mv {q(path)} {q(path)}.old 2>/dev/null || true", undo=f"mv {q(path)}.old {q(path)}"), Run(wg_again(), undo=wg_again(), show=f"wg syncconf {CARD}")], f"{name} can't come in any more.",
              undo_what=f"Let {name} in again")


# ---------- on, off, what they reach ----------

@action("vpn.toggle")
def toggle(ui, target=None):
    which = kind(ui)
    if not which:
        none_yet(ui)
        return
    on, words, name = system.is_active(unit(which)) == "active", getattr(ui, "typed", "").lower(), unit(which)
    if re.search(r"\brestart\b", words):
        carry_out(ui, "Restart the VPN?", [Run(f"systemctl restart {name}")], "The VPN is restarted.")
        return
    want = True if re.search(r"turn(ed)? on|\bstart|enable", words) else False if re.search(r"turn(ed)? off|\bstop|disable", words) else not on
    if want == on:
        ui.say(f"The VPN is {'on' if on else 'off'} already.")
        return
    back = f"systemctl {'disable' if want else 'enable'} -q --now {name}"
    lines = []
    client = system.client_ip()
    if not want and client and facts(ui).get("net") and ":" not in client and ipaddress.ip_address(client) in ipaddress.ip_network(facts(ui)["net"]):
        ui.say("You're connected through the VPN, so turning it off would lock you out.", bad=True)
        return
    carry_out(ui, f"Turn {'on' if want else 'off'} the VPN?", [Run(f"systemctl {'enable' if want else 'disable'} -q --now {name}", undo=back, explain=lambda out: reason(ui, which))], f"The VPN is {'on' if want else 'off, also after a restart of the server'}.", lines)


@action("vpn.reach")
@guided("What VPN devices may reach", "Devices may reach")
def reach_(ui, w, target=None, **said):
    which = kind(ui)
    if not which:
        none_yet(ui)
        return
    f = facts(ui)
    reach = w.pick("Devices may reach", [(v, t + ("  (now)" if v == f.get("reach") else "")) for v, t in REACHES])
    if reach == f.get("reach"):
        ui.say("It is like that already.")
        return
    path = CONF if which == "wireguard" else OVPN
    text = re.sub(r"(?m)^#: reach .*$", f"#: reach {reach}", read(ui, path))
    plan = []
    if which == "openvpn":
        text = re.sub(r'(?m)^push ".*"\n', "", text).rstrip("\n") + "\n" + pushes(ui, reach)
    else:
        for d in devices(ui):
            own = read(ui, f"{DEVICES}/{d['name']}.conf")
            if own:
                new = client_text(ui, re.search(r"PrivateKey = (\S+)", own).group(1), d["ip"], dict(f, reach=reach), re.search(r"PublicKey = (\S+)", own).group(1))
                plan.append(Put(f"{DEVICES}/{d['name']}.conf", new, mode="600", secret=True))
    plan += [Put(path, text, mode="600", secret=which == "wireguard")] + router.plan_for(ui, [r for r in router.rules(ui) if r[0] != "vpn"] + [("vpn", CARD, f["net"], reach)])
    if which == "openvpn":
        plan.append(Run(f"systemctl try-restart {unit(which)}", undo=f"systemctl try-restart {unit(which)}"))
    more = [] if which == "openvpn" or not devices(ui) else ["The devices need their settings again: remove the VPN on the device, and add it with: show the vpn code. Until then they still ask for what they asked before."]
    carry_out(ui, "Change what VPN devices may reach?", plan, f"VPN devices may reach {router.REACH[reach]}.", more)


@action("vpn.remove")
def remove(ui, target=None):
    which = kind(ui)
    if not which:
        none_yet(ui)
        return
    f, name = facts(ui), unit(which)
    client = system.client_ip()
    if client and ":" not in client and f.get("net") and ipaddress.ip_address(client) in ipaddress.ip_network(f["net"]):
        ui.say("You're connected through the VPN, so removing it would lock you out.", bad=True)
        return
    keep = f"/root/vpn0-old-{time.strftime('%Y%m%d-%H%M%S')}"
    files = [CONF, DEVICES] if which == "wireguard" else [OVPN, PKI, OVPN_DEVICES]
    plan = [Run(f"systemctl disable -q --now {name}", undo=f"systemctl enable -q --now {name}"),
            Run(f"install -d -m 700 {keep} && mv {' '.join(files)} {keep}/", undo="; ".join(f"mv {keep}/{os.path.basename(x)} {x}" for x in files))]
    plan += router.plan_for(ui, [r for r in router.rules(ui) if r[0] != "vpn"]) + router.close(ui, f"allow {f.get('port')}/{f.get('proto')}", f"allow in on {CARD}")
    carry_out(ui, "Remove the VPN?", plan, "The VPN is gone.", [f"{system.many(len(devices(ui)), 'device')} can't come in any more.", f"The keys are kept in {keep}, for undo."], undo_what="Bring the VPN back")


# ---------- this server in the VPN of somebody else ----------

def joined(ui):
    """[(name, "wireguard" or "openvpn", is it on)] of VPNs that this server goes into."""
    out = []
    for folder, which, service in ((WG, "wireguard", "wg-quick@{}"), ("/etc/openvpn/client", "openvpn", "openvpn-client@{}")):
        ok, names = look(ui, "ls", folder, root=True) if os.path.isdir(folder) else (False, "")
        for f in sorted(names.split()) if ok else []:
            if f.endswith(".conf") and f != f"{CARD}.conf":
                out.append((f[:-5], which, system.is_active(service.format(f[:-5])) == "active"))
    return out


def stay_reachable(ui):
    """Rules that keep this very login working when all traffic goes into a VPN: (when it starts, when it stops)."""
    card, gate = network.main_card(ui)
    ip = next((a["local"] for c in network.cards(ui) if c["ifname"] == card for a in c.get("addr_info", []) if a.get("family") == "inet" and a.get("scope") == "global"), None)
    if not (card and gate and ip):
        return None
    lan = next((net for c, net in router.own_networks(ui) if c == card), None)
    up = f"ip route replace default via {gate} dev {card} table 7070; " + (f"ip route replace {lan} dev {card} table 7070; " if lan else "") + f"ip rule add from {ip} table 7070 priority 90"
    return up, f"ip rule del from {ip} table 7070 priority 90; ip route flush table 7070"


@action("vpn.join")
@guided("Connect this server to a VPN", "Settings file", "Name")
def join(ui, w, target=None, **said):
    path = w.path("Settings file", "The file you got for this VPN, ending with .conf or .ovpn.", "file", given=said.get("path") or target)
    text = read(ui, path) or ""
    which = "wireguard" if re.search(r"(?m)^\s*\[Interface\]", text) else "openvpn" if re.search(r"(?m)^\s*(client|remote)\b", text) else None
    if not which:
        ui.say("That isn't a file with VPN settings. It should come from the person who runs the VPN.", bad=True)
        return
    have = {n for n, _, _ in joined(ui)} | {CARD}
    base = re.sub(r"[^A-Za-z0-9_-]", "", os.path.splitext(os.path.basename(path))[0])[:15] or "vpn"
    name = w.ask("Name", "A short name for this connection.", default=base if base not in have else base[:12] + "-2", check=lambda t: (None if re.fullmatch(r"[A-Za-z0-9_-]{1,15}", t) else "Use at most 15 letters, numbers and dashes.") or (f"{t} is there already." if t in have else None))
    if not (need(ui, "wireguard-tools", "WireGuard, from Debian.", "wg") if which == "wireguard" else need(ui, "openvpn", "OpenVPN, from Debian.")):
        return
    ui.acted()
    notes, all_of_it = [], bool(re.search(r"(?m)^\s*AllowedIPs\s*=.*0\.0\.0\.0/0|^\s*redirect-gateway", text))
    keep = stay_reachable(ui)
    if which == "wireguard":
        if re.search(r"(?m)^\s*DNS\s*=", text) and not system.have("resolvconf"):
            text = re.sub(r"(?m)^(\s*DNS\s*=)", r"# \1", text)
            notes.append("The DNS servers of this VPN aren't used: names are looked up as before.")
        if keep and all_of_it:
            text = re.sub(r"(?m)^(\s*\[Interface\].*)$", lambda m: f"{m.group(1)}\n# By j++: people who log in on this server stay connected.\nPreUp = {keep[0]}\nPostDown = {keep[1]}", text, count=1)
        plan, service = [Put(f"{WG}/{name}.conf", text if text.endswith("\n") else text + "\n", mode="600", secret=True)], f"wg-quick@{name}"
    else:
        service, folder = f"openvpn-client@{name}", os.path.dirname(path)
        if re.search(r"(?m)^\s*auth-user-pass\s*$", text):
            person = w.ask("User name", "This VPN wants a user name.")
            word = w.ask("Password for it", "And its password.", secret=True)
            text = re.sub(r"(?m)^\s*auth-user-pass\s*$", f"auth-user-pass /etc/openvpn/client/{name}.pass", text)
        else:
            person = None
        for key in ("ca", "cert", "key", "tls-auth", "tls-crypt", "pkcs12"):          # files next to it
            text = re.sub(rf"(?m)^(\s*{key}\s+)(?!/)(\S+)", lambda m: m.group(1) + os.path.join(folder, m.group(2)), text)
        plan = [Put(f"/etc/openvpn/client/{name}.conf", text if text.endswith("\n") else text + "\n", mode="600", secret=True)]
        if person is not None:
            plan.append(Put(f"/etc/openvpn/client/{name}.pass", f"{person}\n{word}\n", mode="600", secret=True))
        if keep:
            plan += [Put(f"/etc/systemd/system/{service}.service.d/jpp.conf", f"# Written by j++: people who log in on this server stay connected.\n[Service]\nExecStartPre=+-/bin/sh -c '{keep[0]}'\nExecStopPost=+-/bin/sh -c '{keep[1]}'\n"), Run("systemctl daemon-reload", undo="systemctl daemon-reload")]
    if all_of_it:
        notes.append("All internet traffic of this server goes through that VPN then. Your own login keeps working.")
    plan.append(Run(f"systemctl enable -q --now {service}", undo=f"systemctl disable -q --now {service}", explain=lambda out: join_reason(ui, service)))
    if not carry_out(ui, f"Connect this server to the VPN {name}?", plan, f"This server is in the VPN {name}, also after a restart.", notes, undo_what=f"Leave the VPN {name}"):
        return


def join_reason(ui, service):
    ok, out = look(ui, "journalctl", "-u", service, "-n", "15", "-o", "cat", "--no-pager", root=True)
    if "Unknown device type" in out or "Cannot open TUN" in out:
        return "The kernel of this server can't do this. That happens inside a container."
    return next((ln for ln in reversed(out.splitlines()) if re.search(r"error|cannot|failed|unable|unrecognized", ln, re.I) and "Failed with result" not in ln), None)


@action("vpn.leave")
@guided("Disconnect from a VPN", "Which VPN", "And then")
def leave(ui, w, target=None, **said):
    rows = joined(ui)
    name = w.pick("Which VPN", [(n, f"{n}   {'on' if on else 'off'}") for n, _, on in rows], given=target, empty="This server isn't in the VPN of somebody else.")
    _, which, on = next(r for r in rows if r[0] == name)
    service = f"wg-quick@{name}" if which == "wireguard" else f"openvpn-client@{name}"
    path = f"{WG}/{name}.conf" if which == "wireguard" else f"/etc/openvpn/client/{name}.conf"
    then = w.pick("And then", ([("off", "Turn it off, but keep the settings")] if on else [("on", "Turn it on again")]) + [("away", "Turn it off and delete the settings")])
    if then == "on":
        carry_out(ui, f"Connect to {name} again?", [Run(f"systemctl enable -q --now {service}", undo=f"systemctl disable -q --now {service}", explain=lambda out: join_reason(ui, service))], f"This server is in the VPN {name}.")
        return
    plan = [Run(f"systemctl disable -q --now {service}", undo=f"systemctl enable -q --now {service}" if on else f"true {service}")]
    if then == "away":
        plan += [Run(f"mv {q(path)} {q(path)}.old", undo=f"mv {q(path)}.old {q(path)}")]
        plan += [Run(f"rm -f {x}") for x in glob.glob(f"/etc/systemd/system/{service}.service.d/jpp.conf")]
    carry_out(ui, f"Leave the VPN {name}?", plan, f"This server isn't in the VPN {name} any more.")
