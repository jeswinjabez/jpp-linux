"""The jobs of the area Local network, for real. Two small networks are made on this machine: "lan" with a computer
that wants something (192.168.77.x behind the card lan0) and "out", which plays the internet (192.168.78.2)."""
import os
import re
import time

from really import do, eq, has, read_text, sh, test, undo, until_works, works

LAN, OUT = "ip netns exec lan ", "ip netns exec out "
MINE, FAR = "192.168.77.1", "192.168.78.2"


def nets():
    """The two networks, fresh. "out" knows no way back to "lan", so an answer proves that addresses are translated."""
    sh("for n in lan out; do ip netns pids $n 2>/dev/null | xargs -r kill; ip netns del $n 2>/dev/null; done; ip link del lan0 2>/dev/null; ip link del out0 2>/dev/null; sleep 0.3; true")
    for n, net in (("lan", "192.168.77"), ("out", "192.168.78")):
        sh(f"ip netns add {n} && ip link add {n}0 type veth peer name c0 netns {n} && ip addr add {net}.1/24 dev {n}0 && ip link set {n}0 up && "
           f"ip netns exec {n} ip link set lo up && ip netns exec {n} ip addr add {net}.2/24 dev c0 && ip netns exec {n} ip link set c0 up")
    sh("mkdir -p /tmp/far; echo hello from far > /tmp/far/index.html")
    sh(f"setsid {OUT} python3 -m http.server -d /tmp/far 80 >/dev/null 2>&1 & sleep 0.1")
    until_works(OUT + "ss -ltn | grep -q :80")


def ping(where, who):
    return works(f"{where} ping -c 1 -W 2 {who}")


def kernel_has(kind):
    ok = works(f"ip link add jppt type {kind}")
    sh("ip link del jppt", ok=False)
    return ok


def clean(*units):
    """Take away what an earlier test left."""
    sh("systemctl disable -q --now jpp-router; rm -f /etc/jpp/router.sh; iptables -P FORWARD ACCEPT; " + "".join(f"systemctl disable -q --now {u}; " for u in units), ok=False)


# ---------- internet sharing ----------

@test("iptables")
def share_the_internet():
    clean()
    nets()
    sh(LAN + f"ip route add default via {MINE}")
    sh("iptables -P FORWARD DROP")                         # like ufw and Docker do
    assert not ping(LAN, FAR)
    ui = do("share the internet", "out0", "lan0")
    has(ui.text, "gateway: 192.168.77.1")
    assert ping(LAN, FAR), sh("iptables -vL FORWARD; iptables -vL JPP-FORWARD")
    has(do("is the internet shared").text, "Computers behind lan0", "use the internet through out0")
    has(do("share the internet", "out0", "lan0").text, "already")
    sh("systemctl restart jpp-router")
    eq(sh("iptables -S FORWARD | grep -c JPP-FORWARD"), "1")
    if works("command -v ufw"):
        sh("ufw --force enable; ufw reload")
        assert ping(LAN, FAR), "ufw stops it"
        sh("ufw disable")
    undo()
    assert not ping(LAN, FAR)
    do("share the internet", "out0", "lan0")
    do("stop sharing the internet", "lan0")
    assert not ping(LAN, FAR) and not os.path.exists("/etc/sysctl.d/60-jpp-router.conf")
    undo()
    assert ping(LAN, FAR) and os.path.exists("/etc/sysctl.d/60-jpp-router.conf")
    do("stop sharing the internet", "lan0")
    sh("iptables -P FORWARD ACCEPT")


@test("iptables")
def send_a_port_on():
    clean()
    nets()
    get = LAN + f"python3 -c \"import urllib.request as u; print(u.urlopen('http://{MINE}:8088/', timeout=3).read().decode().strip())\""
    assert not works(get)
    do("forward port 8088 to 192.168.78.2", "80", "TCP")
    eq(sh(get), "hello from far")
    has(do("show forwarded ports").text, "Port 8088 (tcp)", "goes to 192.168.78.2, port 80")
    has(do("forward port 22 to 192.168.78.2", "8089", "", "UDP", fails=True).text, "your own way in")
    do("stop forwarding port 8089")
    eq(sh(get), "hello from far")
    do("stop forwarding port 8088")
    assert not works(get)
    undo()
    eq(sh(get), "hello from far")
    do("stop forwarding a port", "8088")
    has(do("stop forwarding a port").text, "No port is sent on")


# ---------- addresses and names ----------

def dns_clean():
    clean("dnsmasq")
    sh("rm -f /etc/dnsmasq.d/jpp.conf* /var/lib/misc/dnsmasq.leases; systemctl stop named unbound", ok=False)


def ask_name(name):
    return sh(LAN + f"dig +short +time=2 +tries=2 @{MINE} {name}", ok=False)


@test(["dnsmasq", "busybox"])
def give_out_addresses():
    dns_clean()
    nets()
    has(do("who has which address", fails=True).text, "doesn't give out addresses")
    has(do("look for dhcp servers", "lan0").text, "No DHCP server answers on lan0")
    ui = do("set up a dhcp server", "lan0", "", "", "this server itself", "Quad9")
    has(ui.text, "192.168.77.100 to 192.168.77.200")
    has(do("is there another dhcp server", "lan0").text, "Only this server gives out addresses on lan0")
    sh("printf '#!/bin/sh\\n[ \"$1\" = bound ] && echo $ip $router $dns $lease > /tmp/got\\nexit 0\\n' > /tmp/got.sh; chmod +x /tmp/got.sh")
    sh("ip netns exec lan ip link set c0 address 02:00:00:00:77:02; ip netns exec lan ip link set c0 up; sleep 0.5")
    ask = LAN + "busybox udhcpc -i c0 -n -q -t 5 -T 1 -x hostname:tablet -s /tmp/got.sh"
    sh(ask)
    ip, gate, dns, lease = read_text("/tmp/got").split()
    assert re.fullmatch(r"192\.168\.77\.1\d\d|192\.168\.77\.200", ip), ip
    eq((gate, dns, lease), (MINE, "9.9.9.9", "43200"))
    has(do("which computers are in my network").text, ip, "tablet", "02:00:00:00:77:02", "until")
    do("always give a device the same address", "tablet", "192.168.77.50", "tablet")
    sh(ask)
    eq(read_text("/tmp/got").split()[0], "192.168.77.50")
    has(do("dhcp status").text, "192.168.77.50", "always this one")
    do("reserve address 192.168.77.60", "?Another one", "02-00-00-00-77-99", "printer")
    has(do("dhcp status").text, "printer", "always this one, not here now")
    undo()
    do("remove a reserved address", "tablet")
    assert "dhcp-host" not in read_text("/etc/dnsmasq.d/jpp.conf")
    undo()
    has(read_text("/etc/dnsmasq.d/jpp.conf"), "dhcp-host=02:00:00:00:77:02,192.168.77.50,tablet")
    assert not works("ss -ulpn | grep dnsmasq | grep -q ':53 '"), "it answers names, but nobody asked for that"
    do("stop giving out addresses")
    assert not works("systemctl is-active dnsmasq") and not os.path.exists("/etc/dnsmasq.d/jpp.conf")
    undo()
    assert works("systemctl is-active dnsmasq")
    do("stop the dhcp server")


@test(["dnsmasq", "dig"])
def answer_names():
    dns_clean()
    nets()
    sh(f"setsid {OUT} dnsmasq -k --no-resolv --no-hosts --conf-file=/dev/null --listen-address={FAR} --bind-interfaces --address=/example.com/5.6.7.8 --pid-file= >/dev/null 2>&1 & sleep 0.5")
    has(do("block a website", fails=True).text, "doesn't answer names")
    do("set up a dns server", "lan0", "Others", FAR)
    eq(ask_name("www.example.com"), "5.6.7.8")
    do("add name printer.home for 192.168.77.9")
    eq(ask_name("printer.home"), "192.168.77.9")
    eq(sh(LAN + f"dig +short @{MINE} -x 192.168.77.9"), "printer.home.")
    do("block website example.com")
    eq(ask_name("www.example.com"), "")
    has(sh(LAN + f"dig @{MINE} example.com"), "ANSWER: 0")          # NXDOMAIN or an empty answer: dnsmasq does both
    has(do("show blocked websites").text, "printer.home", "192.168.77.9", "example.com", FAR)
    do("unblock website example.com")
    eq(ask_name("www.example.com"), "5.6.7.8")
    undo()
    eq(ask_name("www.example.com"), "")
    do("remove dns name printer.home")
    eq(ask_name("printer.home"), "")
    do("set up a dhcp server", "lan0", "", "", "this server itself", "This server")
    has(read_text("/etc/dnsmasq.d/jpp.conf"), "dhcp-option=option:dns-server,192.168.77.1")
    do("stop the dns server")
    text = read_text("/etc/dnsmasq.d/jpp.conf")
    has(text, "port=0", "dhcp-range=")
    assert works("systemctl is-active dnsmasq") and not works("ss -ulpn | grep dnsmasq | grep -q ':53 '")
    undo()
    assert works("ss -ulpn | grep dnsmasq | grep -q ':53 '")
    do("change upstream dns servers", "Quad9")
    has(read_text("/etc/dnsmasq.d/jpp.conf"), "server=9.9.9.9")
    do("stop giving out addresses")
    do("stop the dns server")
    assert not works("systemctl is-active dnsmasq")
    has(sh("getent hosts localhost"), "localhost")


# ---------- web proxy ----------

@test(["squid", "curl"])
def a_web_proxy():
    clean("squid")
    sh("rm -f /etc/squid/conf.d/jpp.conf /etc/squid/jpp-blocked.txt; echo '192.168.78.2 far.example.com www.far.example.com' >> /etc/hosts; : > /var/log/squid/access.log")
    nets()
    get = LAN + f"curl -s -m 8 -x http://{MINE}:3128 http://www.far.example.com/"
    has(do("proxy status", fails=True).text, "no web proxy")
    has(do("set up a web proxy", "lan0").text, "192.168.77.1, port 3128")
    until_works(get)
    eq(sh(get), "hello from far")
    do("block far.example.com in the proxy")
    until_works(f"{get} | grep -qi denied")
    has(do("proxy status").text, "On", "192.168.77.0/24", "far.example.com", "from 1 computer")
    has(do("who visits what through the proxy").text, "www.far.example.com", "blocked", "192.168.77.2")
    has(do("most visited sites in the proxy").text, "www.far.example.com")
    do("allow far.example.com in the proxy")
    until_works(f"{get} | grep -q '^hello'")
    eq(sh(get), "hello from far")
    do("turn off the proxy")
    assert not works(get)
    do("turn on the proxy")
    until_works(get)
    do("remove the proxy")
    assert not works(get)
    undo()
    until_works(get)
    eq(sh(get), "hello from far")
    do("remove the web proxy")
    sh("sed '/far.example.com/d' /etc/hosts > /tmp/hosts; cat /tmp/hosts > /etc/hosts")


# ---------- time ----------

SNTP = "import socket,struct; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.settimeout(3); s.sendto(b'\\x23'+b'\\0'*47,('192.168.77.1',123)); d=s.recv(100); print(d[1], struct.unpack('!I',d[40:44])[0]-2208988800)"


@test("chronyc")
def give_the_time():
    sh("rm -f /etc/chrony/conf.d/jpp.conf; systemctl restart chrony; ufw disable", ok=False)
    nets()
    ask = LAN + f'python3 -c "{SNTP}"'
    assert not works(ask)
    do("set up a time server", "lan0")
    until_works(ask)
    level, now = map(int, sh(ask).split())
    assert abs(now - time.time()) < 5 and 0 < level < 16, (level, now)
    has(do("who uses the time server").text, "192.168.77.2")
    do("stop the time server")
    assert not works(ask)
    undo()
    until_works(ask)
    do("stop the time server")


# ---------- VPN ----------

def vpn_clean():
    clean("wg-quick@vpn0", "openvpn-server@vpn0", "wg-quick@office", "openvpn-client@office")
    sh("ip link del vpn0; rm -rf /etc/wireguard/vpn0* /etc/wireguard/office* /etc/openvpn/server/vpn0.conf /etc/openvpn/vpn0-* /etc/openvpn/client/office*; ufw delete allow in on vpn0; ip link del office", ok=False)


def phone_up(name, how="up"):
    """The computer in "lan" uses the settings of a device."""
    sh(LAN + "ip link del wgc", ok=False)
    text = read_text(f"/etc/wireguard/vpn0-devices/{name}.conf")
    ip, allowed = re.search(r"Address = (\S+)", text).group(1), re.search(r"AllowedIPs = (.*)", text).group(1)
    sh(LAN + "ip link add wgc type wireguard")
    sh(LAN + "wg setconf wgc /dev/stdin", data=re.sub(r"(?m)^(Address|DNS) = .*\n", "", text))
    sh(LAN + f"ip addr add {ip} dev wgc; " + LAN + "ip link set wgc up")
    for net in allowed.split(", "):
        if ":" not in net and net != "0.0.0.0/0" and not net.startswith("192.168.77."):
            sh(LAN + f"ip route add {net} dev wgc")
    if "0.0.0.0/0" in allowed:
        sh(LAN + "ip route add 192.168.78.0/24 dev wgc; " + LAN + "ip route add 10.66.0.0/24 dev wgc", ok=False)


@test(["wg", "qrencode"])
def vpn_with_wireguard():
    if not kernel_has("wireguard"):
        print("   (this kernel has no WireGuard, so only the files are checked)")
        return
    vpn_clean()
    nets()
    has(do("vpn status", fails=True).text, "no VPN on this server")
    ui = do("set up wireguard", MINE, "", "This server and the network")
    has(ui.text, "The VPN is on")
    eq(sh("systemctl is-active wg-quick@vpn0"), "active")
    eq(sh("stat -c %a /etc/wireguard/vpn0.conf"), "600")
    ui = do("add a phone to the vpn", "anita-phone", "A phone")
    page = ui.pages[-1][1]
    has(page, "Scan from QR code", "\u2588")
    sh("apt-get install -y zbar-tools >/dev/null 2>&1", ok=False)
    if works("command -v zbarimg"):
        eq(scan(page), read_text("/etc/wireguard/vpn0-devices/anita-phone.conf").strip())
    phone_up("anita-phone")
    until_works(LAN + "ping -c 1 -W 2 10.66.0.1", 15)
    assert ping(LAN, "10.66.0.1") and ping(LAN, FAR), sh("wg; iptables -vL JPP-FORWARD; " + LAN + "wg; " + LAN + "ip route")
    has(do("who is connected to the vpn").text, "anita-phone", "connected", "10.66.0.2", "192.168.77.2", "this server and its network")
    ui = do("add a laptop to the vpn", "bert-laptop", "A laptop")
    has(ui.pages[-1][1], "vpn-bert-laptop.conf", "Add Tunnel", "PrivateKey = (secret)")
    home = os.path.expanduser("~/vpn-bert-laptop.conf")
    eq(sh(f"stat -c %a {home}"), "600")
    has(read_text(home), "10.66.0.3/32")
    assert ping(LAN, "10.66.0.1"), "adding a device threw out the other one"
    do("what may vpn devices reach", "Only this server")
    phone_up("anita-phone")
    assert ping(LAN, "10.66.0.1") and not ping(LAN, FAR)
    do("what may vpn devices reach", "Everything")
    has(read_text("/etc/wireguard/vpn0-devices/anita-phone.conf"), "0.0.0.0/0", "DNS = ")
    phone_up("anita-phone")
    until_works(LAN + f"ping -c 1 -W 2 {FAR}", 10)
    assert ping(LAN, FAR)
    do("remove anita-phone from the vpn")
    assert not ping(LAN, "10.66.0.1")
    undo()
    until_works(LAN + "ping -c 1 -W 2 10.66.0.1", 40)          # a device notices after 15 seconds that it must log in again
    assert ping(LAN, "10.66.0.1")
    do("turn off the vpn")
    assert not ping(LAN, "10.66.0.1")
    do("turn on the vpn")
    until_works(LAN + "ping -c 1 -W 2 10.66.0.1", 40)
    assert ping(LAN, "10.66.0.1")
    has(do("vpn settings of bert-laptop", "A laptop").text, "vpn-bert-laptop.conf")
    do("remove the vpn")
    assert not ping(LAN, "10.66.0.1") and not works("ip link show vpn0")
    undo()
    until_works(LAN + "ping -c 1 -W 2 10.66.0.1", 40)
    assert ping(LAN, "10.66.0.1")
    do("remove the vpn")
    sh(f"rm -f {home}")


def scan(page):
    """Read the code on the page like a phone does: as a picture."""
    rows = [ln for ln in page.splitlines() if re.search("[\u2580\u2584\u2588]", ln)]
    wide = max(map(len, rows))
    bits = []
    for ln in rows:
        ln = ln.ljust(wide)
        bits.append([c in "\u2588\u2580" for c in ln])
        bits.append([c in "\u2588\u2584" for c in ln])
    size, side = 6, 24
    w, h = wide * size + 2 * side, len(bits) * size + 2 * side
    with open("/tmp/code.pgm", "wb") as f:
        f.write(f"P5 {w} {h} 255\n".encode())
        for y in range(h):
            f.write(bytes(255 if not (0 <= (y - side) // size < len(bits) and 0 <= (x - side) // size < wide) or bits[(y - side) // size][(x - side) // size] else 0 for x in range(w)))
    return sh("zbarimg -q --raw /tmp/code.pgm").strip()


@test(["openvpn", "openssl"])
def vpn_with_openvpn():
    vpn_clean()
    nets()
    ui = do("set up openvpn", MINE, "Like a website", "1443", "This server and the network")
    has(ui.text, "The VPN is on")
    eq(sh("systemctl is-active openvpn-server@vpn0"), "active")
    ui = do("add a laptop to the vpn", "bert-laptop", "A laptop")
    has(ui.pages[-1][1], "vpn-bert-laptop.ovpn", "OpenVPN Connect", "<key>(secret)</key>")
    has(read_text("/etc/openvpn/vpn0-devices/bert-laptop.ovpn"), "<ca>", "BEGIN PRIVATE KEY", "remote 192.168.77.1 1443")

    def connect():
        sh("pkill -f '[o]penvpn --config /tmp/dev.ovpn'; sleep 0.5; cp /etc/openvpn/vpn0-devices/bert-laptop.ovpn /tmp/dev.ovpn", ok=False)
        sh(f"setsid {LAN} openvpn --config /tmp/dev.ovpn --connect-retry 1 2 > /tmp/dev.log 2>&1 & sleep 0.1")
        until_works("grep -q 'Initialization Sequence Completed' /tmp/dev.log", 25)
    connect()
    assert ping(LAN, "10.66.0.1") and ping(LAN, FAR), read_text("/tmp/dev.log")[-1500:]
    until_works("grep -q bert-laptop /run/openvpn-server/status-vpn0.log", 70)
    has(do("vpn status").text, "bert-laptop", "connected", "OpenVPN", "port 1443 (TCP)")
    do("remove bert-laptop from the vpn")
    sh(": > /tmp/dev.log; sleep 6")
    assert not ping(LAN, "10.66.0.1")
    do("remove the vpn")
    assert not works("ip link show vpn0") and not os.path.exists("/etc/openvpn/server/vpn0.conf")
    sh("pkill -f '[o]penvpn --config /tmp/dev.ovpn'; rm -f ~/vpn-bert-laptop.ovpn /tmp/dev.*", ok=False)


@test("wg")
def this_server_in_another_vpn():
    if not kernel_has("wireguard"):
        return
    vpn_clean()
    nets()
    sh("cd /tmp; umask 077; wg genkey > s.key; wg genkey > c.key")
    sh(OUT + "ip link add wgs type wireguard; " + OUT + "wg set wgs listen-port 51999 private-key /tmp/s.key peer $(wg pubkey < /tmp/c.key) allowed-ips 10.9.0.2/32; " + OUT + "ip addr add 10.9.0.1/24 dev wgs; " + OUT + "ip link set wgs up")
    with open("/tmp/office.conf", "w") as f:
        f.write(f"[Interface]\nPrivateKey = {sh('cat /tmp/c.key')}\nAddress = 10.9.0.2/24\nDNS = 10.9.0.1\n\n[Peer]\nPublicKey = {sh('wg pubkey < /tmp/s.key')}\nEndpoint = {FAR}:51999\nAllowedIPs = 10.9.0.0/24\n")
    do("use vpn file /tmp/office.conf", "")
    assert ping("", "10.9.0.1")
    has(do("vpn status").text, "office", "on")
    has(do("disconnect from a vpn", "?office", "keep the settings").text, "isn't in the VPN office any more")
    assert not works("ip link show office")
    do("leave the vpn", "?office", "Turn it on again")
    assert ping("", "10.9.0.1")
    do("leave the vpn", "?office", "delete the settings")
    assert not works("ip link show office") and not os.path.exists("/etc/wireguard/office.conf")
    undo()
    until_works("ping -c 1 -W 2 10.9.0.1", 10)
    do("leave the vpn", "?office", "delete the settings")
    with open("/tmp/notes.txt", "w") as f:
        f.write("hello\n")
    has(do("connect this server to a vpn", "/tmp/notes.txt", fails=True).text, "isn't a file with VPN settings")
    sh("rm -f /tmp/s.key /tmp/c.key /tmp/office.conf")
