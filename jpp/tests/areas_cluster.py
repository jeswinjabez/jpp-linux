"""Printers, load balancing, a second server that takes over, Kubernetes and Docker Swarm, for real. JPP_PEER=ADDRESS is
a second server, where root may log in from here with a key. Without it, some tests are left out."""

import os
import re
import subprocess

from areas_monitor import PEER, peer
from really import do, eq, has, read_text, sh, test, undo, until_works, works, write_text


def far(line):
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", f"root@{PEER}", line], capture_output=True, text=True)
    return (p.stdout + p.stderr).strip()


# ---------- printers ----------

FAKE = "/tmp/printed"


def lab_printer():
    """ippeveprinter, a program of CUPS that plays a modern printer in the network."""
    sh("lpadmin -x Office; lpadmin -x Moffice", ok=False)
    if not works("command -v ippeveprinter"):
        sh("DEBIAN_FRONTEND=noninteractive apt-get install -yq cups cups-ipp-utils avahi-daemon >/dev/null 2>&1")
    write_text("/etc/systemd/system/fakeprinter.service", "[Service]\nExecStart=/usr/sbin/ippeveprinter -d /tmp/printed -k -p 8631 -f application/pdf,image/pwg-raster,image/jpeg -M Lab -m Laser-9 LabPrinter\n")
    sh("systemctl daemon-reload; systemctl restart avahi-daemon fakeprinter; sleep 2")
    until_works("ss -ltn | grep -q :8631")


@test("apt:cups")
def printers():
    sh("lpadmin -x Printer; lpadmin -x Office; pkill ippeveprinter; rm -rf /tmp/printed; mkdir -p /tmp/printed", ok=False)
    if not works("lpstat -v 2>/dev/null | grep -q ."):              # cups-browsed can make some by itself
        has(do("show printers", fails=True).text, "add a printer")
    lab_printer()
    if works("lpinfo --timeout 8 -v | grep -q LabPrinter"):
        do("add a printer", "LabPrinter", "Office", "other computers")
    else:
        do("add a printer", "at an address", "127.0.0.1:8631", "2012", "Office", "other computers")
    has(do("show printers").text, "Office", "ready", "the usual one")
    write_text("/tmp/hello.txt", "Hello paper\n")
    do("print a test page", "?Office")
    do("print /tmp/hello.txt", "?Office", "2")
    until_works("[ $(ls /tmp/printed | wc -l) -ge 2 ]", 60)
    do("pause the printer", "?Office")
    has(do("show printers").text, "stopped")
    sh("lp -d Office /tmp/hello.txt")
    text = do("show the print queue").text
    has(text, "Office")
    has(do("why doesn't it print", "?Office").text, "stopped", "resume printer Office")
    waiting = re.findall(r"(?m)^\D*(\d+) +Office", text)            # the one before can still be there, when it wasn't quite done
    do("cancel a print job", "All" if waiting[1:] else waiting[0])
    has(do("show the print queue").text, "Nothing waits")
    do("resume printer Office")
    has(do("show printers").text, "ready")
    do("printer.options", "?Office", "A4", "?One side", "?as now")
    has(sh("lpoptions -p Office -l"), "*A4")
    undo()
    assert "*A4" not in sh("lpoptions -p Office -l")
    do("stop sharing the printer", "?Office")
    has(sh("lpoptions -p Office"), "printer-is-shared=false")
    do("remove a printer", "?Office")
    assert not works("lpstat -p Office")
    undo()
    assert works("lpstat -p Office")
    do("remove a printer", "?Office")
    # an older one, with a driver
    do("printer.add", "at an address", "127.0.0.1", "older", "HP LaserJet 4", "?LaserJet 4", "Old", "only this server")
    has(sh("lpstat -v Old"), "socket://127.0.0.1:9100")
    has(do("printer.why", "?Old").text, "DOES NOT answer")
    do("remove a printer", "?Old")
    sh("systemctl stop fakeprinter; rm -f /etc/systemd/system/fakeprinter.service; systemctl daemon-reload")


# ---------- load balancing ----------

@test("apt:haproxy")
def share_visits():
    sh("systemctl disable -q --now haproxy; rm -f /etc/haproxy/jpp.cfg*; sed -i 's# *-f /etc/haproxy/jpp.cfg##' /etc/default/haproxy; mkdir -p /tmp/w1 /tmp/w2 /tmp/w3", ok=False)
    for n in (1, 2, 3):
        write_text(f"/tmp/w{n}/index.html", f"server {n}\n")
        sh(f"systemctl reset-failed w{n}; systemctl stop w{n}; systemd-run -q --unit w{n} python3 -m http.server 900{n} -d /tmp/w{n}", ok=False)
        until_works(f"curl -sf http://127.0.0.1:900{n}/")
    has(do("load balancer status", fails=True).text, "share visits between servers")
    do("set up a load balancer", "shop", "9080", "website", "127.0.0.1:9001 127.0.0.1:9002", "In turn")
    until_works("curl -sf http://127.0.0.1:9080/")
    eq(sorted({sh("curl -s http://127.0.0.1:9080/") for _ in range(6)}), ["server 1", "server 2"])
    has(do("load balancer status").text, "shop: port 9080", "127.0.0.1:9001", "works")
    do("add a server to the load balancer", "127.0.0.1:9003")
    until_works("curl -s http://127.0.0.1:9080/ | grep -q 3", 15)
    # one fails: nobody notices
    sh("systemctl stop w1; sleep 7")
    eq(sorted({sh("curl -s http://127.0.0.1:9080/") for _ in range(8)}), ["server 2", "server 3"])
    has(do("load balancer status").text, "DOESN'T ANSWER")
    do("take a server out of the load balancer", "9002")
    until_works("[ \"$(for i in 1 2 3 4 5 6; do curl -s http://127.0.0.1:9080/; done | sort -u)\" = 'server 3' ]", 15)
    has(do("load balancer status").text, "taken out")
    do("put a server back in the load balancer", "9002")
    until_works("curl -s http://127.0.0.1:9080/ | grep -q 2", 20)
    do("remove a server from the load balancer", "9001")
    assert "9001" not in read_text("/etc/haproxy/jpp.cfg")
    do("share visits between servers", "db", "9306", "Something else", "127.0.0.1:9002", "fewest")
    until_works("curl -sf http://127.0.0.1:9306/", 15)
    do("stop sharing visits", "db")
    assert not works("curl -sf -m 3 http://127.0.0.1:9306/")
    do("stop sharing visits")
    assert not works("systemctl is-active haproxy")
    undo()
    until_works("curl -sf http://127.0.0.1:9080/", 15)
    do("stop sharing visits")
    sh("systemctl stop w2 w3", ok=False)


# ---------- a second server that takes over ----------

@test("apt:keepalived")
def take_over():
    if not PEER:
        print("   (no JPP_PEER, so this is left out)")
        return
    peer()
    for run in (sh, far):
        run("systemctl disable -q --now keepalived; true")
    card, me = sh(f"ip -o route get {PEER} | sed 's/.* dev \\([^ ]*\\) .*src \\([^ ]*\\).*/\\1 \\2/'").split()
    shared = me.rsplit(".", 1)[0] + ".199"
    has(do("who has the shared address", fails=True).text, "let a second server take over")
    on = f"ip -o addr show | grep -qF ' {shared}/'"
    has(do("set up failover", "?peer1", shared, "Only the server itself").text, "within about 4 seconds")
    has(do("who has the shared address").text, "HERE NOW", "ready to take over", shared)
    both = lambda: (works(on), bool(far(on + " && echo yes")))
    eq(sorted(both()), [False, True])
    if not both()[0]:
        do("move the shared address")
    eq(both(), (True, False))
    # this server fails
    sh("systemctl kill -s KILL keepalived; systemctl stop keepalived; ip addr del " + shared + f"/16 dev {card}", ok=False)
    until_works(f"ssh -o BatchMode=yes root@{PEER} \"{on}\"", 10)
    sh("systemctl start keepalived; sleep 5")
    eq(both(), (False, True))                       # it stays there
    do("move the shared address")
    eq(both(), (True, False))
    # a service must work
    for run in (sh, far):
        run("systemd-run -q --unit webthing -p Type=simple sleep 100000")
        run("printf '[Service]\\nExecStart=/bin/sleep 100000\\n' > /etc/systemd/system/webthing.service; systemctl daemon-reload; systemctl restart webthing")
    do("standby.watch", "webthing")
    until_works(on, 15)
    sh("systemctl stop webthing")
    until_works(f"ssh -o BatchMode=yes root@{PEER} \"{on}\"", 15)
    has(do("who has the shared address").text, "webthing is off")
    has(do("move the shared address", fails=True).text, "can't take it")
    do("stop the takeover")
    eq(both(), (False, False))
    for run in (sh, far):
        run("systemctl stop webthing; rm -f /etc/systemd/system/webthing.service; systemctl daemon-reload")


# ---------- Docker Swarm ----------

@test("docker")
def swarm():
    sh("docker swarm leave --force", ok=False)
    has(do("show apps in the swarm", fails=True).text, "set up a swarm")
    do("set up a swarm", "?" + sh("hostname -I").split()[0])
    has(do("swarm status").text, "leads", "works")
    image = "nginx:latest" if works("docker image inspect nginx:latest") else "nginx:alpine"
    do("run an app in the swarm", image, "web", "80", "9180", "", "2", "GREETING='hello there'")
    until_works("curl -sf http://127.0.0.1:9180/ | grep -qi nginx", 60)
    has(do("show apps in the swarm").text, "web", "2 of 2", "9180")
    has(sh("docker exec $(docker ps -q -f name=web.1) printenv GREETING"), "hello there")
    has(do("log of an app in the swarm", "?web").text, "Log of web")
    do("scale web in the swarm", "3")
    has(sh("docker service ls"), "3/3")
    undo()
    until_works("docker service ls | grep -q 2/2", 30)
    do("restart web in the swarm")
    ui = do("update an app in the swarm", "?web", "nginx:no-such-version", fails=True)
    has(ui.text, "didn't work")
    has(sh("docker service inspect web --format '{{.Spec.TaskTemplate.ContainerSpec.Image}}'"), image.split(":")[1])
    os.makedirs("/srv/duo", exist_ok=True)
    write_text("/srv/duo/compose.yaml", f"services:\n  front:\n    image: {image}\n    ports: ['9181:80']\n")
    do("run a compose file in the swarm", "/srv/duo/compose.yaml", "")
    until_works("curl -sf http://127.0.0.1:9181/", 40)
    do("remove a compose file from the swarm", "?duo")
    if PEER:
        peer()
        far("docker swarm leave --force; hostname web2; systemctl restart docker")
        do("add a server to the swarm", "peer1", "It works for the swarm")
        has(do("swarm status").text, "works for it")
        name = far("hostname")
        do("swarm.scale", "?web", "4")
        do("pause a server of the swarm", name)
        until_works(f"! docker service ps web -f desired-state=running --format '{{{{.Node}}}}' | grep -qx {name}", 40)
        has(do("swarm status").text, "paused")
        do("pause a server of the swarm", name)
        far("docker swarm leave")
        do("take a server out of the swarm", "?" + name)
        eq(len(sh("docker node ls -q").split()), 1)
    do("remove an app from the swarm", "?web")
    do("leave the swarm")
    has(do("swarm status", fails=True).text, "isn't in a swarm")


# ---------- Kubernetes ----------

def kube(line):
    return sh("k3s kubectl " + line)


@test()
def kubernetes():
    if not works("systemctl is-active k3s") and not os.path.exists("/usr/local/bin/k3s") and not works("curl -fsS -m 10 -o /dev/null https://update.k3s.io/v1-release/channels/stable"):
        print("   (k3s can't be downloaded here, so this is left out)")
        return
    has(do("kubernetes status", fails=True).text, "install kubernetes")
    ui = do("install kubernetes", "?takes the ports 80")
    has(ui.text, "Kubernetes runs")
    has(do("kubernetes status").text, "leads", "works")
    names = works("k3s kubectl get svc -n kube-system traefik") or "disable" not in read_text("/etc/rancher/k3s/config.yaml")
    do("run an app in kubernetes", "nginx:alpine", "web", "80", "At a port", "9280", "", "2", "GREETING='hello there'")
    until_works("curl -sf http://127.0.0.1:9280/ | grep -qi nginx", 60)
    has(do("show apps in kubernetes").text, "web", "2 of 2", "port 9280")
    has(kube("exec deploy/web -- printenv GREETING"), "hello there")
    has(do("logs of web in kubernetes").text, "Log of web")
    do("scale web in kubernetes", "3")
    eq(kube("get deploy web -o jsonpath={.status.readyReplicas}"), "3")
    undo()
    until_works("[ $(k3s kubectl get deploy web -o jsonpath={.status.replicas}) = 2 ]", 30)
    do("restart web in kubernetes")
    ui = do("update web in kubernetes", "nginx:no-such-version", fails=True)
    has(ui.text, "its image can't be downloaded")
    has(kube("get deploy web -o jsonpath={.spec.template.spec.containers[0].image}"), "nginx:alpine")
    if names:
        do("run an app in kubernetes", "nginx:alpine", "byname", "80", "By its name", "shop.firma.test", "", "1", "")
        until_works("curl -sf -H 'Host: shop.firma.test' http://127.0.0.1/ | grep -qi nginx", 60)
        has(do("show apps in kubernetes").text, "shop.firma.test")
        do("delete byname from kubernetes")
    do("run an app in kubernetes", "nginx:alpine", "keeper", "80", "Only other apps", "/data", "")
    kube("exec deploy/keeper -- sh -c 'echo stays > /data/x'")
    do("restart keeper in kubernetes")
    eq(kube("exec deploy/keeper -- cat /data/x"), "stays")
    do("remove an app from kubernetes", "?keeper")
    assert not works("k3s kubectl get pvc keeper-data")
    write_text("/tmp/things.yaml", "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: note}\ndata: {word: soup}\n")
    do("apply /tmp/things.yaml in kubernetes")
    eq(kube("get cm note -o jsonpath={.data.word}"), "soup")
    undo()
    assert not works("k3s kubectl get cm note")
    write_text("/tmp/things.yaml", "kind: Nothing\n")
    has(do("kube.apply", "/tmp/things.yaml", fails=True).text, "doesn't accept this file")
    has(do("what is wrong in kubernetes").text, "Everything runs")
    if PEER and works(f"ssh -o BatchMode=yes root@{PEER} true"):
        peer()
        do("add a server to kubernetes", "peer1")
        name = far("hostname").lower()
        has(do("kubernetes status").text, name, "works for it")
        do("pause a server of kubernetes", name)
        has(do("kubernetes status").text, "paused")
        do("pause a server of kubernetes", name)
        do("take a server out of kubernetes", "?" + name)
        assert not far("ls /usr/local/bin/k3s 2>/dev/null")
    do("remove an app from kubernetes", "?web")


@test()
def away_with_kubernetes():
    if not works("systemctl is-active k3s"):
        return
    do("remove kubernetes")
    assert not os.path.exists("/var/lib/rancher") and not os.path.exists("/usr/local/bin/k3s") and not works("pgrep -f containerd-shim") and not works("ip link show cni0")


