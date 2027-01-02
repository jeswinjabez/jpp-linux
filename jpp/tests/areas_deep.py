"""The newer jobs of Containers and Networking, for real."""
import json
import os
import re

from really import do, eq, has, read_text, sh, soon, test, undo, until_works, works, write_text


def told(ui, word):
    """What a page says behind this word."""
    m = re.search(rf"{word}\s+(\S+)", ui.text)
    assert m, ui.text
    return m.group(1)


# ---------- settings of an app ----------

def app_there():
    sh("docker rm -f shop shop-jpp-old >/dev/null 2>&1; docker volume rm -f shopdata; docker network rm shopnet; rm -rf /etc/jpp/app-updates.json; systemctl disable -q --now jpp-app-doctor.timer jpp-app-updates.timer", ok=False)
    sh("docker image inspect nginx:latest >/dev/null 2>&1 || docker load -i /root/images.tar; docker tag $(docker images -q nginx | head -1) nginx:latest")
    sh("docker run -d --name shop --restart unless-stopped -p 8091:80 -v shopdata:/usr/share/nginx/html -e COLOUR=red nginx:latest")
    until_works("curl -s -m 2 http://127.0.0.1:8091/ | grep -q nginx")


def inspect(what):
    return json.loads(sh(f"docker inspect {what}"))[0]


@test("docker")
def change_an_app():
    app_there()
    sh("docker exec shop sh -c 'echo mine > /usr/share/nginx/html/own.txt'")
    has(do("change the ports of an app", "?shop", "8091-80", "8092:80 127.0.0.1:8093:80", fails=True).text, "first the port here")
    eq(sh("curl -s http://127.0.0.1:8092/own.txt; curl -s http://127.0.0.1:8093/own.txt"), "mine\nmine")
    assert not works("curl -s -m 2 http://127.0.0.1:8091/")
    undo()
    until_works("curl -s -m 2 http://127.0.0.1:8091/own.txt")
    eq(sh("curl -s http://127.0.0.1:8091/own.txt"), "mine")
    ui = do("change the settings of shop", "COLOUR", "blue")
    assert ui.made == 1
    has(sh("docker exec shop env"), "COLOUR=blue")
    do("change the settings of shop", "A new one", "TZ=Asia/Kolkata")
    has(sh("docker exec shop env"), "COLOUR=blue", "TZ=Asia/Kolkata")
    do("change the settings of shop", "COLOUR", "")
    assert "COLOUR" not in sh("docker exec shop env")
    sh("mkdir -p /srv/shop-more; echo more > /srv/shop-more/a.txt")
    do("add a folder to shop", "shopdata:/usr/share/nginx/html /srv/shop-more:/usr/share/nginx/html/more:ro")
    eq(sh("curl -s http://127.0.0.1:8091/more/a.txt; curl -s http://127.0.0.1:8091/own.txt"), "more\nmine")
    sh("docker network create shopnet")
    do("apps.change", "?shop", "The app network", "shopnet")
    has(json.dumps(inspect("shop")["NetworkSettings"]["Networks"]), "shopnet")
    eq(sh("curl -s http://127.0.0.1:8091/own.txt"), "mine")
    eq(inspect("shop")["HostConfig"]["RestartPolicy"]["Name"], "unless-stopped")
    eq(sh("docker ps -a --format '{{.Names}}' | grep -c '^shop'"), "2", "only the last one is kept, for undo:")


@test("docker")
def limit_an_app():
    app_there()
    has(do("limit the memory of app shop", "3M", "200M", "0.5", fails=True).text, "The least is 6M")
    h = inspect("shop")["HostConfig"]
    eq((h["Memory"], h["NanoCpus"]), (200 << 20, 500_000_000))
    eq(inspect("shop")["State"]["Running"], True)
    undo()
    do("limit the memory of an app", "?shop", "100M", "0")
    eq(inspect("shop")["HostConfig"]["Memory"], 100 << 20)
    do("limit the memory of an app", "?shop", "0", "0")
    eq(inspect("shop")["HostConfig"]["Memory"], 0)
    until_works("curl -s -m 2 http://127.0.0.1:8091/ | grep -q nginx")
    has(sh("curl -s http://127.0.0.1:8091/"), "nginx")


@test("docker")
def health_checks():
    app_there()
    has(do("are my apps healthy").text, "shop", "no health check")
    has(do("health check for shop", "web page", "80", "/no-such-page", "Only show it", fails=True).text, "doesn't work in shop right now")
    do("health check for shop", "web page", "80", "/", "Restart it by itself")
    until_works("docker inspect shop --format '{{.State.Health.Status}}' | grep -q ^healthy", 90)
    has(do("are my apps healthy").text, "healthy")
    eq(sh("systemctl is-active jpp-app-doctor.timer"), "active")
    began = inspect("shop")["State"]["StartedAt"]
    # make it sick: without the page the check fails. A faster check, so the test needn't wait two minutes
    sh("docker exec shop sh -c 'mv /usr/share/nginx/html/index.html /usr/share/nginx/html/gone'")
    until_works("docker inspect shop --format '{{.State.Health.Status}}' | grep -q unhealthy", 180)
    has(do("are my apps healthy").text, "NOT HEALTHY")
    sh("systemctl start jpp-app-doctor.service")
    assert inspect("shop")["State"]["StartedAt"] != began, "it wasn't restarted"
    sh("docker exec shop sh -c 'mv /usr/share/nginx/html/gone /usr/share/nginx/html/index.html'")
    do("health check for shop", "port", "80", "Only show it")
    until_works("docker inspect shop --format '{{.State.Health.Status}}' | grep -q ^healthy", 90)
    eq(sh("docker inspect shop --format '{{.State.Health.Status}}'"), "healthy")
    do("health check for shop", "No check any more")
    has(do("are my apps healthy").text, "no health check")
    sh("systemctl disable -q --now jpp-app-doctor.timer", ok=False)


# ---------- a registry, and updates by themselves ----------

@test("docker")
def own_registry():
    app_there()
    sh("docker load -i /root/images.tar >/dev/null; docker tag $(docker images -q registry | head -1) registry:2; docker rm -f registry jpp-registry shopweb; docker volume rm registry-data; systemctl disable --now jpp-app-updates.timer; "
       "rm -rf /etc/jpp/registry /etc/docker/certs.d; jq -h >/dev/null 2>&1; rm -f /root/.docker/config.json", ok=False)
    has(do("images.pull", "nginx:latest", fails=True).text, "")
    has(do("show my registries").text, "aren't logged in")
    ip = sh("hostname -I").split()[0]
    ui = do("set up a registry", ip, "5055", "images", "Reg-Word-77", "Reg-Word-77")
    has(ui.text, "Fingerprint", f"{ip}:5055")
    where = f"{ip}:5055"
    eq(sh(f"curl -sk -o /dev/null -w '%{{http_code}}' https://{where}/v2/"), "401")
    has(do("log in to a registry", where, "images", "wrong", fails=True).text, "")
    do("log in to a registry", where, "images", "Reg-Word-77")
    has(do("show my registries").text, where, "images")
    has(do("images in the registry", "?" + where).text, "It is empty")
    do("send an image to the registry", "nginx:latest", "?" + where, "shop/web:1")
    do("send an image to the registry", "nginx:latest", "?" + where, "shop/web:2")
    has(do("images in the registry", "?" + where).text, "shop/web", "1, 2")
    # an app from it, that updates itself
    sh(f"docker rmi {where}/shop/web:1; docker run -d --name shopweb -p 8094:80 {where}/shop/web:1")
    do("update shopweb by itself", "?shopweb", "03:10")
    eq(sh("systemctl is-active jpp-app-updates.timer"), "active")
    has(read_text("/etc/systemd/system/jpp-app-updates.timer"), "03:10")
    first = inspect("shopweb")["Image"]
    sh("systemctl start jpp-app-updates.service")
    has(do("which apps were updated by themselves").text, "newest")
    eq(inspect("shopweb")["Image"], first)
    write_text("/tmp/Dockerfile", "FROM nginx:latest\nRUN echo version two > /usr/share/nginx/html/index.html\n")
    sh(f"docker build -q -t {where}/shop/web:1 -f /tmp/Dockerfile /tmp && docker push -q {where}/shop/web:1 && docker tag nginx:latest {where}/shop/web:1")
    sh("systemctl start jpp-app-updates.service")
    eq(sh("curl -s http://127.0.0.1:8094/"), "version two")
    has(do("which apps were updated by themselves").text, "updated", "shopweb uses the new")
    write_text("/tmp/Dockerfile", "FROM nginx:latest\nCMD [\"false\"]\n")
    sh(f"docker build -q -t {where}/shop/web:1 -f /tmp/Dockerfile /tmp && docker push -q {where}/shop/web:1 && docker tag nginx:latest {where}/shop/web:1")
    sh("systemctl start jpp-app-updates.service", ok=False)
    has(do("which apps were updated by themselves").text, "went back")
    until_works("curl -s -m 2 http://127.0.0.1:8094/ | grep -q two")
    eq(sh("curl -s http://127.0.0.1:8094/"), "version two", "the old one runs again:")
    do("update apps by themselves", "None, turn it off")
    assert not works("systemctl is-active -q jpp-app-updates.timer")
    # people, and deleting
    do("who may use the registry", "?Somebody new", "olga", "Olga-Word-88", "Olga-Word-88")
    until_works(f"curl -sk -u olga:Olga-Word-88 https://{where}/v2/_catalog | grep -q shop", 20)
    has(sh(f"curl -sk -u olga:Olga-Word-88 https://{where}/v2/_catalog"), "shop/web")
    do("delete an image from the registry", "?shop/web", "2")
    until_works(f"curl -sk -u olga:Olga-Word-88 https://{where}/v2/shop/web/tags/list | grep -q tags", 30)
    assert '"2"' not in sh(f"curl -sk -u olga:Olga-Word-88 https://{where}/v2/shop/web/tags/list")
    do("log out of a registry", "?" + where)
    has(do("show my registries").text, "aren't logged in")
    # another server asks whether the certificate is the right one
    has(do("show my registries").text, "Fingerprint")
    sh(f"rm -rf /etc/docker/certs.d/{where}")
    has(do("log in to a registry", where, "olga", "Olga-Word-88", "No, stop").text, "Nothing was changed")
    do("log in to a registry", where, "olga", "Olga-Word-88", "Yes, the fingerprint is right")
    has(do("show my registries").text, "olga")
    sh("docker rm -f shopweb")
    do("remove my registry", "Delete")
    assert not works(f"curl -sk -m 2 https://{where}/v2/") and not os.path.exists("/etc/jpp/registry")


@test("docker")
def ready_made_apps():
    sh("docker rm -f memos tools paper paper-helper; docker volume rm $(docker volume ls -q | grep -E '^(memos|tools|paper)'); docker network rm paper-net", ok=False)
    has(do("list of ready-made apps", "-").text, "")
    ui = do("install memos", "", "5231", "Everybody")
    has(ui.text, ":5231", "The first account is the admin")
    until_works("curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:5231/ | grep -q 200", 60)
    has(sh("curl -s http://127.0.0.1:5231/"), "<html")
    ui = do("show my ready-made apps")
    has(ui.text, "running")
    has(do("install memos", "memos", "notes", "5231", "5232", "Only this server", fails=True).text, "already an app called memos", "Port 5231 is in use")
    has(sh("docker port notes"), "127.0.0.1:5232")
    undo()
    assert not works("docker inspect notes")
    do("remove app memos")
    sh("docker rmi -f neosmemo/memos:stable", ok=False)


# ---------- more networks: cards of their own, so the test machine keeps its way in ----------

FAR = "ip netns exec far "
HOLD = "/etc/jpp/net"


def ping(who, card=""):
    return soon(f"ping -c 1 -W 1 {who}", 15)


def ends(kind=""):
    """Away with the play cards and all that was made on them."""
    sh("for n in far; do ip netns del $n 2>/dev/null; done; for c in play0 play1 brfar; do ip link del $c 2>/dev/null; done; for c in bond0 br0 play0.30; do ip link del $c 2>/dev/null; done; "
       f"rm -rf {HOLD} /etc/network/interfaces.d/play* /etc/network/interfaces.d/jpp-* /etc/network/if-up.d/jpp-* /etc/systemd/network/*play* /etc/systemd/network/*jpp-* /etc/netplan/90-play.yaml /etc/netplan/98-jpp-*; true", ok=False)


def play(kind):
    """Two cards, play0 (192.168.80.1) and play1, with a computer at the other end that also knows VLAN 30 and the network 10.20.0.0/16."""
    if kind not in ("networkd", "netplan"):
        sh("rm -f /run/systemd/network/*netplan*; systemctl stop systemd-networkd.socket systemd-networkd", ok=False)
    if kind != "NetworkManager":
        sh("systemctl stop NetworkManager", ok=False)
    else:
        sh("rm -f /etc/NetworkManager/system-connections/play* /etc/NetworkManager/system-connections/jpp-*; systemctl start NetworkManager; nmcli connection reload", ok=False)
    ends()
    sh("ip netns add far; ip link add play0 type veth peer name c0 netns far; ip link add play1 type veth peer name c1 netns far; " + FAR + "ip link add wall type bridge; "
       + "; ".join(FAR + x for x in ("ip link set c0 master wall", "ip link set c1 master wall", "ip link set c0 up", "ip link set c1 up", "ip link set wall up", "ip link set lo up", "ip addr add 192.168.80.2/24 dev wall", "ip -6 addr add fd80::2/64 dev wall nodad",
                                     "ip addr add 10.20.0.1/16 dev lo", "ip link add link wall name wall.30 type vlan id 30", "ip link set wall.30 up", "ip addr add 192.168.30.2/24 dev wall.30")))
    if kind == "ifupdown":
        write_text("/etc/network/interfaces.d/play0", "allow-hotplug play0\niface play0 inet static\n    address 192.168.80.1/24\n")
        sh("ifup --force play0; ip link set play1 up")
    elif kind == "networkd":
        write_text("/etc/systemd/network/10-play0.network", "[Match]\nName=play0\n\n[Network]\nAddress=192.168.80.1/24\n")
        sh("systemctl start systemd-networkd; networkctl reload; ip link set play1 up")
    elif kind == "netplan":
        write_text("/etc/netplan/90-play.yaml", "network:\n  version: 2\n  ethernets:\n    play0:\n      addresses: [192.168.80.1/24]\n")
        sh("chmod 600 /etc/netplan/90-play.yaml; netplan apply; ip link set play1 up")
    else:
        sh("nmcli device set play0 managed yes; nmcli device set play1 managed yes; nmcli connection add type ethernet con-name play0 ifname play0 ipv4.method manual ipv4.addresses 192.168.80.1/24; nmcli connection up play0")
    assert ping("192.168.80.2"), sh("ip -br a")


def again(kind):
    """Like after a restart of the network."""
    if kind == "ifupdown":
        sh("ifdown --force play0; for f in /etc/network/interfaces.d/jpp-*; do [ -e $f ] && ifdown --force $(basename $f | sed s/jpp-//); done; ip addr flush dev play0; "
           "ifup --force play0; for f in /etc/network/interfaces.d/jpp-*; do [ -e $f ] && ifup --force $(sed -n 's/^auto //p' $f); done; true", ok=False)
    elif kind in ("networkd", "netplan"):
        sh("ip addr flush dev play0; systemctl restart systemd-networkd")
    else:
        sh("nmcli connection down play0; nmcli connection up play0; systemctl restart NetworkManager; sleep 3", ok=False)


def networks(kind):
    from jpp import network
    from robot import Robot
    play(kind)
    eq(network.manager(Robot("do", [])), kind)
    # another address, and IPv6 next to it
    has(do("add a second ip address", "play0", "192.168.81.1", "192.168.80.1/24", "192.168.81.1/24", fails=True).text, "With its size", "has that address already")
    has(sh("ip addr show play0"), "192.168.81.1/24", "192.168.80.1/24")
    assert not works("ip route get 10.20.0.1 | grep -q play0")
    do("add an ipv6 address", "play0", "fd80::1/64")
    assert ping("fd80::2")
    # a route
    assert not works("ip route get 10.20.0.1 | grep -q play0")
    has(do("add a static route", "0.0.0.0/0", "10.20.0.0/16", "192.168.99.9", "192.168.80.2", fails=True).text, "whole internet", "No card of this server")
    assert ping("10.20.0.1")
    has(do("show my routes").text, "10.20.0.0/16", "192.168.81.1/24", "fd80::1/64", "works")
    again(kind)
    assert ping("10.20.0.1") and ping("fd80::2") and works("ip addr show play0 | grep -q 192.168.81.1/24"), sh("ip addr show play0; ip route; ip -6 route")
    assert "NOT there" not in do("show my routes").text
    do("remove a static route", "10.20.0.0/16")
    assert not works("ip route get 10.20.0.1 | grep -q play0")
    undo()
    assert ping("10.20.0.1")
    do("remove a second address", "192.168.81.1/24")
    assert not works("ip addr show play0 | grep -q 192.168.81.1/24") and ping("192.168.80.2")
    # a VLAN
    if works("ip link add link play0 name jt type vlan id 99 && ip link del jt"):
        do("add a vlan", "play0", "30", "A fixed address", "192.168.30.1/24", "")
        assert ping("192.168.30.2"), sh("ip -d addr show play0.30")
        has(do("show my vlans").text, "play0.30", "number 30 on play0", "works")
        again(kind)
        assert ping("192.168.30.2")
        do("remove a vlan", "play0.30")
        until_works("! ip link show play0.30", 20)
        undo()
        assert ping("192.168.30.2")
        do("remove a vlan", "play0.30")
    for x in ("10.20.0.0/16", "fd80::1/64"):
        do("net.dropextra", x)
    assert not json.loads("[" + sh(f"cat {HOLD}/*.json 2>/dev/null", ok=False) + "]") and ping("192.168.80.2")
    # a bridge takes over the address of the card
    do("make a network bridge", "play0", "", "A fixed address", "", "")
    assert ping("192.168.80.2"), sh("ip addr; bridge link")
    has(sh("ip addr show br0"), "192.168.80.1/24")
    has(sh("bridge link show dev play0"), "master br0")
    assert not works("ip addr show play0 | grep -q 'inet 192'")
    again_ok = kind == "ifupdown" or not again(kind) and ping("192.168.80.2")
    assert again_ok
    do("remove a network bridge", "br0")
    until_works("! ip link show br0", 20)
    assert ping("192.168.80.2"), sh("ip addr")
    # two cards as one: pull one cable out
    if works("modprobe bonding max_bonds=0; ip link add jt type bond && ip link del jt"):
        do("join two network cards", "play0 play1", "One works", "", "A fixed address", "", "")
        assert ping("192.168.80.2"), sh("ip addr; cat /proc/net/bonding/bond0")
        for c in ("c0", "c1"):
            sh(FAR + f"ip link set {c} down; sleep 1")
            assert ping("192.168.80.2"), f"{c} pulled out: " + sh("cat /proc/net/bonding/bond0; ip addr; ip neigh; ip route; ip netns exec far bridge fdb; ip netns exec far bridge link; ip netns exec far ip neigh")
            sh(FAR + f"ip link set {c} up; sleep 1")
        has(do("which vlans are there").text, "bond0", "play0, play1")
        undo()
        until_works("! ip link show bond0", 20)
        assert ping("192.168.80.2") and not works("ip link show bond0"), sh("ip addr")
        do("join two network cards", "play0 play1", "One works", "", "A fixed address", "", "")
        do("net.dropextra", "bond0")
        until_works("! ip link show bond0", 20)
        assert ping("192.168.80.2"), sh("ip addr")
    sh("nmcli connection delete play0", ok=False)
    ends()


@test(["ip", "ifup"])
def networks_by_debian():
    networks("ifupdown")


@test("ip")
def networks_by_networkd():
    try:
        networks("networkd")
    finally:
        sh("systemctl stop systemd-networkd.socket systemd-networkd", ok=False)


@test("netplan")
def networks_by_netplan():
    sh("systemctl start systemd-networkd")
    try:
        networks("netplan")
    finally:
        sh("systemctl stop systemd-networkd.socket systemd-networkd", ok=False)


@test("nmcli")
def networks_by_networkmanager():
    sh("systemctl start NetworkManager")
    try:
        networks("NetworkManager")
    finally:
        sh("systemctl stop NetworkManager", ok=False)


# ---------- traffic ----------

def lane():
    """A card, lane0 (192.168.82.1), with a computer at the other end (192.168.82.2)."""
    sh("ip netns del lane 2>/dev/null; ip link del lane0 2>/dev/null; ip netns add lane; ip link add lane0 type veth peer name c0 netns lane; ip addr add 192.168.82.1/24 dev lane0; ip link set lane0 up; "
       "ip netns exec lane ip addr add 192.168.82.2/24 dev c0; ip netns exec lane ip link set c0 up; ip netns exec lane ip link set lo up")
    assert ping("192.168.82.2")


LANE = "ip netns exec lane "


@test("apt:tcpdump")
def capture_traffic():
    lane()
    sh("rm -rf /var/lib/jpp/captures; (for i in $(seq 40); do ping -c 1 -W 1 192.168.82.2 >/dev/null; sleep 1; done) >/dev/null 2>&1 &")
    has(do("show captured traffic", fails=True).text, "Nothing was captured yet")
    ui = do("capture network traffic", "lane0", "Only with one address", "192.168.82.2", "Half a minute")
    has(ui.text, "It is kept")
    ui = do("show captured traffic", "?KB")
    has(ui.text, "Who talked the most", "192.168.82.1 and 192.168.82.2", "ICMP echo request")
    do("delete captures", "All of them")
    has(do("show captured traffic", fails=True).text, "Nothing was captured yet")


@test(["apt:nethogs", "apt:iperf3"])
def who_uses_the_network():
    lane()
    do("install iperf3")
    has(do("speed between two servers", "?Another one", "192.168.82.2", fails=True).text, "That didn't work")
    sh(f"{LANE} iperf3 -s -D")
    try:
        ui = do("speed between two servers", "?Another one", "192.168.82.2")
        has(ui.text, "From here to there", "From there to here", "bit/s", "thousandths")
        # slower on purpose, both ways
        do("limit the network speed", "lane0", "20", "8")

        def speed(back=""):
            return json.loads(sh(f"iperf3 -c 192.168.82.2 -t 4 -J {back}"))["end"]["sum_received"]["bits_per_second"] / 1e6
        up, down = speed(), speed("-R")
        assert 10 < up < 24 and 2 < down < 11, (up, down)
        sh("systemctl restart jpp-net-limit-lane0")
        assert speed() < 24
        undo()
        assert speed() > 100 and speed("-R") > 100
        do("limit the bandwidth", "lane0", "20", "0")
        assert speed("-R") > 100
        do("remove the speed limit of the network", "lane0", "0", "0")
        assert speed() > 100
        do("which program uses the network")                # this may install nethogs, and that takes its time
        sh("(iperf3 -c 192.168.82.2 -t 60 -b 5M >/dev/null 2>&1 &)")
        has(do("which program uses the network").text, "iperf3")
    finally:
        sh("pkill iperf3", ok=False)


@test("python3")
def dynamic_dns():
    write_text("/tmp/dyn.py", "import http.server, base64\nclass H(http.server.BaseHTTPRequestHandler):\n    def do_GET(s):\n        a = base64.b64decode((s.headers.get('Authorization') or 'Basic Og==').split()[1]).decode()\n        ok = a == 'anita:Dyn-Word-9'\n"
               "        open('/tmp/dyn.log', 'a').write(s.path + '\\n')\n        s.send_response(200); s.end_headers(); s.wfile.write(b'good' if ok else b'badauth')\n    def log_message(s, *a): pass\nhttp.server.HTTPServer(('127.0.0.1', 8067), H).serve_forever()\n")
    sh("rm -rf /tmp/dyn.log /etc/jpp/dyndns; systemctl disable -q --now jpp-dyndns.timer; pkill -f [/]tmp/dyn.py", ok=False)
    sh("(setsid python3 /tmp/dyn.py >/dev/null 2>&1 &); sleep 1")
    try:
        address = "http://127.0.0.1:8067/nic/update?hostname={domain}&myip={ip}"
        has(do("set up dynamic dns", "Another one", "home.example.com", address, "anita", "wrong", fails=True).text, "doesn't accept that name or password")
        do("set up dynamic dns", "Another one", "home.example.com", address, "anita", "Dyn-Word-9")
        log = read_text("/tmp/dyn.log")
        m = re.search(r"hostname=home.example.com&myip=(\d+\.\d+\.\d+\.\d+)$", log.strip())
        assert m, log
        has(do("does my dynamic dns work").text, "home.example.com", m.group(1), "works")
        eq(sh("systemctl is-active jpp-dyndns.timer"), "active")
        eq(sh("stat -c %a /etc/jpp/dyndns/home.example.com.json"), "600")
        from jpp import nettools                          # the test machine comes out at another address each time
        real, nettools.public_ip = nettools.public_ip, lambda: "203.0.113.9"
        nettools.background()
        n = len(read_text("/tmp/dyn.log").splitlines())
        eq(nettools.background(), 0)
        nettools.public_ip = real
        eq(len(read_text("/tmp/dyn.log").splitlines()), n, "the same address isn't sent again:")
        do("send my address to dynamic dns now")
        assert len(read_text("/tmp/dyn.log").splitlines()) > n
        do("stop dynamic dns", "?home.example.com")
        has(do("show dynamic dns").text, "None yet")
        assert not works("systemctl is-active -q jpp-dyndns.timer")
        undo()
        has(do("show dynamic dns").text, "home.example.com")
        do("stop dynamic dns", "?home.example.com")
    finally:
        sh("pkill -f [/]tmp/dyn.py", ok=False)


@test("python3")
def wake_a_computer():
    lane()
    sh("rm -f /etc/jpp/wake.json /tmp/woken")
    write_text("/tmp/wol.py", "import socket\ns = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(('', 9)); s.settimeout(40)\nopen('/tmp/woken', 'w').write(s.recv(200).hex())\n")
    sh(f"(setsid {LANE} python3 /tmp/wol.py >/dev/null 2>&1 &); sleep 1")
    ui = do("wake a computer", "office", "00-11-22-AA-BB-CC")
    has(ui.text, "The wake-up call for office is sent")
    until_works("test -s /tmp/woken", 10)
    eq(read_text("/tmp/woken"), "ff" * 6 + "001122aabbcc" * 16)
    has(do("which computers can i wake").text, "office", "00:11:22:aa:bb:cc")
    do("wake up office")
    do("forget a computer to wake", "?office")
    has(do("which computers can i wake").text, "None yet")
    has(do("let others wake this server", "?lane0", fails=True).text, "can't do that")


@test("apt:tinyproxy")
def through_a_proxy():
    sh("DEBIAN_FRONTEND=noninteractive apt-get install -y -q tinyproxy >/dev/null 2>&1; systemctl start tinyproxy; : > /var/log/tinyproxy/tinyproxy.log")
    has(do("use a web proxy", "10.0.0.1", "http://127.0.0.1:8888", "", fails=True).text, "http")
    sh("apt-get update -q")
    assert "deb.debian.org" in sh("cat /var/log/tinyproxy/tinyproxy.log; journalctl -u tinyproxy --no-pager | tail -50"), "apt doesn't use it"
    has(sh("bash -lc env"), "https_proxy=http://127.0.0.1:8888", "no_proxy=localhost")
    has(sh("systemd-run --wait --pipe -q env"), "HTTPS_PROXY=http://127.0.0.1:8888")
    if works("command -v docker"):
        has(sh("systemctl show docker -p Environment"), "HTTPS_PROXY=http://127.0.0.1:8888")
    do("stop using the web proxy")
    assert "proxy" not in sh("bash -lc env").lower() and "8888" not in sh("systemd-run --wait --pipe -q env; apt-config dump")
    undo()
    has(sh("apt-config dump"), "http://127.0.0.1:8888")
    do("no longer use a proxy")
    sh("apt-get purge -y -q tinyproxy >/dev/null 2>&1", ok=False)


# ---------- Wi-Fi ----------

AIR = "ip netns exec air "


def air():
    """Two pretend Wi-Fi cards: one here, the other at an access point that sends out four networks."""
    sh("systemctl stop wpa_supplicant; pkill hostapd; pkill -f [/]tmp/air/dhcp; ip netns del air; modprobe -r mac80211_hwsim; rm -rf /tmp/air /etc/wpa_supplicant/jpp-* /etc/network/interfaces.d/jpp-wifi /etc/NetworkManager/system-connections/jpp-wifi*; rfkill unblock wifi; mkdir -p /tmp/air", ok=False)
    sh("DEBIAN_FRONTEND=noninteractive apt-get install -yq --no-install-recommends hostapd dnsmasq-base iw wpasupplicant rfkill >/dev/null 2>&1; systemctl disable --now hostapd; true", ok=False)
    sh("modprobe mac80211_hwsim radios=2; sleep 2; rfkill unblock wifi; ip netns add air; ip netns exec air ip link set lo up")
    cards = sorted(re.findall(r"Interface (\S+)", sh("iw dev")))
    mine, theirs = cards[0], cards[-1]
    phy = "phy" + re.search(r"wiphy (\d+)", sh(f"iw dev {theirs} info")).group(1)
    sh(f"iw phy {phy} set netns name air; ip netns exec air ip link set {theirs} down; ip netns exec air ip link set {theirs} address 02:00:00:00:07:00")        # NetworkManager gave it another one
    write_text("/tmp/air/ap.conf", f"interface={theirs}\ndriver=nl80211\nssid2=\"Café Net\"\nutf8_ssid=1\nhw_mode=g\nchannel=1\nwpa=2\nwpa_key_mgmt=WPA-PSK\nrsn_pairwise=CCMP\nwpa_passphrase=Soup-1234 x\n"
               f"bss=wopen\nssid=Open Net\nbss=whide\nssid=Secret Net\nignore_broadcast_ssid=1\nwpa=2\nwpa_key_mgmt=WPA-PSK\nrsn_pairwise=CCMP\nwpa_passphrase=Hidden-12345\n")
    sh(AIR + "ip link add br0 type bridge")
    send_out(theirs)
    sh("; ".join(AIR + x for x in ("ip link set br0 up", "ip addr add 192.168.84.1/24 dev br0",
       "dnsmasq --conf-file=/dev/null --pid-file=/tmp/air/pid --interface=br0 --bind-interfaces --port=0 --dhcp-leasefile=/tmp/air/dhcp --dhcp-option=3 --dhcp-range=192.168.84.50,192.168.84.90,1h")))
    return mine, theirs


def send_out(theirs):
    sh("pkill hostapd; sleep 1", ok=False)
    sh(AIR + "hostapd -B -f /tmp/air/log /tmp/air/ap.conf; sleep 2; " + "; ".join(f"{AIR} ip link set {x} master br0" for x in (theirs, "wopen", "whide")))


def on_the_air(kind):
    if not works("modinfo mac80211_hwsim"):
        print("   (this kernel has no pretend Wi-Fi card)")
        return
    if kind == "NetworkManager":
        sh("systemctl start NetworkManager; nmcli radio wifi on", ok=False)
    else:
        sh("systemctl stop NetworkManager systemd-networkd.socket systemd-networkd", ok=False)
    card, theirs = air()
    if kind == "NetworkManager":
        sh(f"systemctl start wpa_supplicant; nmcli device set {card} managed yes")
        until_works(f"nmcli -t -f DEVICE,STATE device | grep -q '^{card}:disconnected'", 60)

    def there():                    # through this card: the network of a virtual machine may answer every ping itself
        return soon(f"ping -c 1 -W 1 -I {card} 192.168.84.1", 15)
    try:
        from jpp import network
        from robot import Robot
        eq(network.manager(Robot("do", [])), kind)
        ui = do("which wifi networks are here")
        has(ui.text, "Café Net", "Open Net", "needs a password", "isn't connected", "very good")
        wrong = do("connect to wifi", "?Café Net", "short", "Wrong-1234", fails=True)
        has(wrong.text, "8 to 63", "The password isn't right" if kind == "NetworkManager" else "didn't connect")
        do("connect to the wifi", "?Café Net", "Soup-1234 x")
        assert there()
        has(do("wifi.list").text, f"{card} is connected to Café Net", "connected")
        assert "Soup-1234" not in sh("cat /etc/wpa_supplicant/jpp-* /etc/network/interfaces.d/* 2>/dev/null", ok=False)
        if kind == "NetworkManager":
            sh(f"systemctl restart NetworkManager; sleep 1")
        else:
            sh(f"ifdown {card}; ifup {card}")
        until_works(f"ping -c 1 -W 1 -I {card} 192.168.84.1", 30)
        do("turn wifi off")
        until_works(f"! ping -c 1 -W 1 -I {card} 192.168.84.1", 10)
        undo()
        send_out(theirs)                             # "off" is for all cards of this machine, so the pretend access point went off too
        until_works(f"ping -c 1 -W 1 -I {card} 192.168.84.1", 60)
        do("connect to wifi", "?Open Net")
        assert there()
        has(do("wifi.list").text, f"{card} is connected to Open Net")
        do("connect to wifi", "One that hides its name", "Secret Net", "Hidden-12345")
        assert there()
        has(sh(f"iw dev {card} link"), "Secret Net")
        has(do("forget a wifi network", "?Secret Net").text, "Secret Net is forgotten")
        until_works(f"! ping -c 1 -W 1 -I {card} 192.168.84.1", 10)
    finally:
        sh(f"rfkill unblock wifi; ifdown --force {card}; nmcli connection delete $(nmcli -g NAME,UUID connection show | sed -n 's/^jpp-wifi.*://p'); pkill hostapd; pkill -f [/]tmp/air/dhcp; ip netns del air; rm -rf /etc/wpa_supplicant/jpp-* /etc/network/interfaces.d/jpp-wifi; systemctl stop NetworkManager; sleep 1; modprobe -r mac80211_hwsim", ok=False)


@test("ifup")
def wifi_by_debian():
    on_the_air("ifupdown")


@test("NetworkManager")
def wifi_by_networkmanager():
    on_the_air("NetworkManager")


# ---------- holes in images ----------

@test("docker")
def holes_in_an_image():
    image = sh("docker images --format '{{.Repository}}:{{.Tag}}' | grep -E '^(nginx|registry)' | head -1")
    ui = do("scan an image for security holes", f"?{image}")
    has(ui.text, f"Security holes in {image}", "Very bad")
    assert not os.path.exists("/var/lib/jpp/scan/image.tar")
