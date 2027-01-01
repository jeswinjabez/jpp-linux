"""The jobs that j++ 1.0 added, really done and checked with plain Linux.

What can't be reached from a test network has a stand-in: a small server that answers like Cloudflare or GitLab does."""
import glob
import http.server
import json
import os
import re
import shutil
import subprocess
import threading
import time

from really import do, eq, gone, has, person, read_text, sh, test, undo, until_works, works, write_text
from areas_cluster import kube
from jpp import cicd, history, own, servers

F = "/srv/one"
CHART = {"Chart.yaml": "apiVersion: v2\nname: pot\nversion: 0.1.0\n", "values.yaml": "word: soup\ncopies: 1\n",
         "templates/all.yaml": "apiVersion: apps/v1\nkind: Deployment\nmetadata: {name: {{ .Release.Name }}-web, labels: {app: {{ .Release.Name }}}}\nspec:\n  replicas: {{ .Values.copies }}\n  selector: {matchLabels: {app: {{ .Release.Name }}}}\n"
                               "  template:\n    metadata: {labels: {app: {{ .Release.Name }}}}\n    spec: {terminationGracePeriodSeconds: 1, containers: [{name: web, image: 'nginx:alpine', env: [{name: WORD, value: {{ .Values.word | quote }}}]}]}\n",
         "templates/NOTES.txt": "The word is {{ .Values.word }}.\n"}


def folder():
    sh(f"rm -rf {F}; mkdir -p {F}")


class Fake(http.server.BaseHTTPRequestHandler):
    """Answers with what the function in .answer says: (code, data)."""

    def both(self):
        size = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(size)
        code, data = self.server.answer(self.command, self.path, json.loads(body) if body else None, self.headers)
        out = json.dumps(data).encode() if data is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)
    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = both

    def log_message(self, *a):
        pass


def stand_in(port, answer):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", port), Fake)
    s.answer = answer
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


# ---------- Kubernetes ----------

def cluster():
    """Is Kubernetes here, or can it be?"""
    if works("systemctl is-active k3s"):
        return True
    if not os.path.exists("/usr/local/bin/k3s"):
        print("   (k3s isn't here, so this is left out)")
        return False
    do("install kubernetes", "?takes the ports 80")
    return True


def app(name, *answers):
    if not works(f"k3s kubectl get deploy {name}"):
        do("run an app in kubernetes", "nginx:alpine", "?default", name, "80", *(answers or ("Only other apps", "", "1", "")))
        until_works(f"[ \"$(k3s kubectl get deploy {name} -o jsonpath={{.status.readyReplicas}})\" = 1 ]", 90)


@test()
def kubernetes_settings_and_secrets():
    if not cluster():
        return
    app("pot")
    do("make a secret in kubernetes", "?default", "pot-secret", "PASSWORD='so up' USER=shop")
    has(do("show kubernetes secrets").text, "pot-secret", "secret", "PASSWORD, USER")
    has(do("show the value of a kubernetes secret", "?pot-secret").text, "so up", "shop")
    do("give a secret to an app in kubernetes", "?pot-secret", "?pot", "As variables")
    eq(kube("exec deploy/pot -- printenv PASSWORD"), "so up")
    has(do("show kubernetes secrets").text, "pot")
    do("kube.setting", "A secret", "pot-secret", "PASSWORD=stew")
    until_works("[ \"$(k3s kubectl exec deploy/pot -- printenv PASSWORD)\" = stew ]", 60)
    eq(kube("exec deploy/pot -- printenv USER"), "shop", "the other value stays")
    write_text("/tmp/menu.conf", "today: soup\n")
    do("create a configmap", "?default", "pot-menu", "/tmp/menu.conf")
    do("use a configmap in a deployment", "?pot-menu", "?pot", "As files", "/etc/menu")
    eq(kube("exec deploy/pot -- cat /etc/menu/menu.conf"), "today: soup")
    undo()
    assert not works("k3s kubectl get deploy pot -o yaml | grep -q /etc/menu")
    do("delete a configmap", "?pot-menu")
    assert not works("k3s kubectl get cm pot-menu")
    assert "PASSWORD='so up'" not in json.dumps(history.load()[-12:]), "a secret is in the history"


@test()
def kubernetes_namespaces():
    if not cluster():
        return
    sh("k3s kubectl delete ns team-two --ignore-not-found")
    do("create the namespace team-two")
    has(do("show the namespaces").text, "team-two", "0 apps")
    do("run an app in kubernetes", "nginx:alpine", "team-two", "pan", "80", "Only other apps", "", "1", "")
    eq(kube("get deploy -n team-two -o name"), "deployment.apps/pan")
    has(do("show the namespaces").text, "1 app")
    has(do("delete namespace team-two", no=True).text, "pan")
    do("delete namespace team-two")
    assert not works("k3s kubectl get ns team-two")


@test()
def kubernetes_jobs_at_fixed_times():
    if not cluster():
        return
    do("add a cron job in kubernetes", "busybox", "echo soup is ready", "?default", "cook", "Every day", "03:00")
    has(do("show kubernetes cron jobs").text, "cook", "busybox")
    eq(kube("get cronjob cook -o jsonpath={.spec.schedule}"), "0 3 * * *")
    has(do("run a kubernetes job now", "?cook").text, "soup is ready")
    has(do("log of a kubernetes job", "?cook").text, "soup is ready")
    do("pause a kubernetes cronjob", "?cook")
    eq(kube("get cronjob cook -o jsonpath={.spec.suspend}"), "true")
    do("pause a kubernetes cronjob", "?cook")
    eq(kube("get cronjob cook -o jsonpath={.spec.suspend}"), "false")
    do("add a cron job in kubernetes", "busybox", "echo burnt; exit 3", "?default", "burn", "Every day", "04:00")
    has(do("run a kubernetes job now", "burn", fails=True).text, "burnt", "fail")
    do("remove a kubernetes cronjob", "burn")
    do("remove a kubernetes cronjob", "?cook")
    assert not works("k3s kubectl get cronjob cook") and "cook" not in kube("get jobs")


@test()
def kubernetes_storage():
    if not cluster():
        return
    app("keep")
    do("add storage to an app in kubernetes", "?keep", "/data", "1")
    kube("exec deploy/keep -- sh -c 'echo stays > /data/x'")
    do("restart keep in kubernetes")
    eq(kube("exec deploy/keep -- cat /data/x"), "stays")
    has(do("show kubernetes volumes").text, "keep-data", "keep", "asked for")
    has(do("delete a persistent volume", "?keep-data", fails=True).text, "uses it")
    do("remove an app from kubernetes", "?keep")


@test()
def the_way_to_an_app_in_kubernetes():
    if not cluster():
        return
    app("door")
    do("change how an app in kubernetes is reached", "?door", "At a port", "9281", "80")
    until_works("curl -sf http://127.0.0.1:9281/ | grep -qi nginx", 60)
    if works("k3s kubectl get ingressclass traefik"):
        do("give an app in kubernetes a domain", "?door", "?By a name", "door.firma.test", "80")
        until_works("curl -sf -H 'Host: door.firma.test' http://127.0.0.1/ | grep -qi nginx", 60)
    do("open a port to a pod", "?door", "80", "9282", "Only this server", "One hour")
    until_works("curl -sf http://127.0.0.1:9282/ | grep -qi nginx", 20)
    assert ":9282" in sh("ss -Hltn src 127.0.0.1")
    do("close a port to a pod", "?door")
    assert not works("curl -sf -m 3 http://127.0.0.1:9282/")
    do("remove an app from kubernetes", "?door")


@test()
def copies_that_follow_the_work():
    if not cluster():
        return
    sh("k3s kubectl delete hpa busy --ignore-not-found")        # of an earlier run
    app("busy")
    do("scale an app in kubernetes automatically", "?busy", "1", "3", "50")
    eq(kube("get hpa busy -o jsonpath={.spec.minReplicas}:{.spec.maxReplicas}"), "1:3")
    until_works("k3s kubectl get deploy busy -o jsonpath={.spec.template.spec.containers[0].resources.requests.cpu} | grep -q 100m", 20)
    if works("k3s kubectl get deploy -n kube-system metrics-server"):
        until_works("k3s kubectl get hpa busy -o jsonpath={.status.currentMetrics} | grep -q averageUtilization", 180)
        kube("exec deploy/busy -- sh -c 'for i in 1 2 3; do (timeout 100 sh -c \"while :; do :; done\" &) ; done'")
        until_works("[ \"$(k3s kubectl get hpa busy -o jsonpath={.status.desiredReplicas})\" -gt 1 ]", 150)
    has(do("scale busy in kubernetes", no=True).text, "by itself")
    do("scale an app in kubernetes automatically", "?busy", "Stop it")
    assert not works("k3s kubectl get hpa busy")
    do("remove an app from kubernetes", "?busy")


@test("helm")
def charts_of_helm():
    if not cluster():
        return
    folder()
    for name, text in CHART.items():
        os.makedirs(os.path.dirname(f"{F}/pot/{name}"), exist_ok=True)
        write_text(f"{F}/pot/{name}", text)
    has(do("install a helm chart", f"{F}/pot", "?default", "lunch", "word=stew").text, "The word is stew")
    eq(kube("exec deploy/lunch-web -- printenv WORD"), "stew")
    has(do("show helm charts").text, "lunch", "pot-0.1.0")
    do("update a helm chart", "?lunch", "copies=2")
    eq(kube("get deploy lunch-web -o jsonpath={.spec.replicas}"), "2")
    eq(kube("exec deploy/lunch-web -- printenv WORD"), "stew", "the setting from before stays")
    do("roll back a helm release", "?lunch")
    eq(kube("get deploy lunch-web -o jsonpath={.spec.replicas}"), "1")
    sh(f"sed -i 's/^version.*/version: 0.2.0/' {F}/pot/Chart.yaml")
    do("update a helm chart", "?lunch", "")
    has(do("show helm charts").text, "pot-0.2.0")
    do("remove a helm chart", "?lunch")
    assert not works("k3s kubectl get deploy lunch-web")


@test()
def a_copy_of_the_whole_kubernetes():
    if not cluster():
        return
    app("first", "Only other apps", "/data", "")
    kube("exec deploy/first -- sh -c 'echo before > /data/x'")
    has(do("back up kubernetes", "Once").text, "Kubernetes is copied")
    copy = sorted(glob.glob("/var/backups/jpp/kubernetes/*.tar.gz"))[-1]
    eq(oct(os.stat(copy).st_mode)[-3:], "600")
    kube("exec deploy/first -- sh -c 'echo after > /data/x'")
    app("second")
    do("kube.load", "?" + os.path.basename(copy))
    until_works("k3s kubectl get deploy first", 60)
    assert not works("k3s kubectl get deploy second"), "it came after the copy"
    until_works("[ \"$(k3s kubectl exec deploy/first -- cat /data/x)\" = before ]", 180)
    do("back up kubernetes every night", "7", "?Every day", "02:10")
    has(do("show jobs", "-").text, "kubernetes-copy")
    sh("bash /etc/jpp/jobs/kubernetes-copy.sh")
    do("remove the job kubernetes-copy")
    do("remove an app from kubernetes", "?first")


# ---------- DevOps ----------

@test(("docker", "apt:docker-buildx"))
def an_image_for_two_processors():
    if not works("systemctl is-active docker"):
        return
    folder()
    write_text(f"{F}/Dockerfile", "FROM scratch\nCOPY word /word\n")
    write_text(f"{F}/word", "soup\n")
    if not works("docker image inspect moby/buildkit:buildx-stable-1") and not works("curl -fsS -m 15 -o /dev/null https://registry-1.docker.io/v2/ || [ $? = 22 ]"):
        print("   (the builder can't be downloaded here)")
        return
    do("build a multi-arch image", F, "Usual servers and ARM", "one:1.0")
    kinds = sh(f"cd {F}/.. && tar -xOf one-1.0.tar index.json; for b in $(tar -tf one-1.0.tar | grep blobs/sha256/.); do tar -xOf one-1.0.tar $b | head -c 3000 | tr -d '\\0' | grep -a architecture; done; true")
    has(kinds, "amd64", "arm64")


@test("apt:ansible")
def a_playbook_of_ansible():
    folder()
    write_text(f"{F}/soup.yml", "- hosts: kitchen\n  gather_facts: false\n  tasks:\n    - name: cook\n      copy: {content: \"soup\\n\", dest: /srv/one/pot}\n")
    has(do("try a playbook without changing anything", f"{F}/soup.yml", "?this server", "?Only try").text, "worked", "1 changed")
    assert not os.path.exists(f"{F}/pot")
    has(do(f"run the playbook {F}/soup.yml", "?this server", "Do it").text, "worked", "1 changed")
    eq(read_text(f"{F}/pot"), "soup\n")
    write_text(f"{F}/bad.yml", "- hosts: localhost\n  gather_facts: false\n  tasks:\n    - command: /bin/false\n")
    has(do(f"run the playbook {F}/bad.yml", "Do it", fails=True).text, "1 FAILED")
    write_text(f"{F}/no.yml", "just: words\n")
    has(do(f"run the playbook {F}/no.yml", fails=True).text, "isn't a playbook")


@test("curl")
def a_plan_of_terraform():
    if not shutil.which("terraform") and not works("curl -fsS -m 15 -o /dev/null https://releases.hashicorp.com/terraform/"):
        print("   (terraform can't be downloaded here)")
        return
    folder()
    write_text(f"{F}/main.tf", 'resource "terraform_data" "pot" {\n  input = "soup"\n}\n')
    has(do(f"run terraform in {F}").text, "terraform_data.pot", "new", "Terraform did it")
    has(do(f"run terraform in {F}").text, "nothing to do")
    sh(f"sed -i s/soup/stew/ {F}/main.tf")
    has(do(f"run terraform in {F}", no=True).text, "changed")
    has(read_text(f"{F}/terraform.tfstate"), "soup")
    do(f"run terraform in {F}")
    has(read_text(f"{F}/terraform.tfstate"), "stew")
    has(do("terraform destroy", F).text, "DELETED", "is gone")
    assert not glob.glob(f"{F}/.jpp.tfplan")


@test("gitlab-runner")
def a_runner_for_gitlab():
    asked = []

    def gitlab(method, path, body, headers):
        asked.append((method, path))
        if path.endswith("/runners/verify"):
            return (200, {"id": 7, "token": body["token"], "token_expires_at": None}) if body["token"].endswith("good") else (403, {"message": "403 Forbidden"})
        return (204, None) if path.endswith("/jobs/request") or method == "DELETE" else (200, {})
    s = stand_in(8929, gitlab)
    try:
        has(do("add a gitlab runner", "http://127.0.0.1:8929", "glrt-aaaaaaaaaaaaaaaaabad", "?Right on this server", fails=True).text, "doesn't accept the token")
        ui = do("add a gitlab runner", "http://127.0.0.1:8929", "glrt-aaaaaaaaaaaaaaaagood", "?Right on this server")
        assert "glrt-" not in json.dumps(history.load()[-2:]), "the token is in the history"
        name = re.findall(r'name = "(.*)"', read_text("/etc/gitlab-runner/config.toml"))[0]
        has(do("show the runners").text, name, "GitLab", "on")
        until_works("sleep 1", 5)
        end = time.time() + 20
        while not any("jobs/request" in p for _, p in asked) and time.time() < end:
            time.sleep(0.5)
        assert any("jobs/request" in p for _, p in asked), "it never asked for work"
        do("remove a gitlab runner", "?" + name)
        has(do("show the runners").text, "No runner")
        assert ui.made
    finally:
        s.shutdown()


@test()
def names_at_cloudflare():
    rows, count = {}, [0]

    def cloudflare(method, path, body, headers):
        if headers.get("Authorization") != "Bearer " + "k" * 40:
            return 403, {"success": False, "errors": [{"message": "Invalid API Token"}]}
        m = re.match(r"/zones(?:/(z1)/dns_records(?:/(\w+))?)?(?:\?(.*))?$", path)
        if not m:
            return 404, {"success": False, "errors": [{"message": "no"}]}
        if not m.group(1):
            return 200, {"success": True, "result": [{"id": "z1", "name": "firma.test"}]}
        if method == "GET":
            want = dict(x.split("=") for x in (m.group(3) or "").split("&") if x)
            found = [r for r in rows.values() if all(r[k] == want[k] for k in ("type", "name") if k in want)]
            return 200, {"success": True, "result": found, "result_info": {"total_pages": 1}}
        if method == "POST":
            count[0] += 1
            rows[f"r{count[0]}"] = {**body, "id": f"r{count[0]}"}
        elif method == "PATCH":
            rows[m.group(2)].update(body)
        else:
            del rows[m.group(2)]
        return 200, {"success": True, "result": {}}
    s = stand_in(8930, cloudflare)
    sh("install -d -m 755 /etc/jpp; rm -f /etc/jpp/cloudflare.json")
    try:
        write_text(cicd.CLOUD, json.dumps({"token": "k" * 40, "url": "http://127.0.0.1:8930"}))
        has(do("show my dns records at cloudflare", "?firma").text, "firma.test")
        do("add a dns record at cloudflare", "?firma", "www", "A   ", "203.0.113.5", "No:")
        eq([(r["name"], r["type"], r["content"], r["proxied"]) for r in rows.values()], [("www.firma.test", "A", "203.0.113.5", False)])
        do("add a dns record at cloudflare", "?firma", "www", "A   ", "203.0.113.6")
        eq([r["content"] for r in rows.values()], ["203.0.113.6"], "it is changed, not added")
        undo()
        eq([r["content"] for r in rows.values()], ["203.0.113.5"])
        do("add a dns record at cloudflare", "?firma", "@", "TXT", "v=spf1 -all; it's \"fine\" $(id)")
        eq(sorted(r["content"] for r in rows.values())[1], "v=spf1 -all; it's \"fine\" $(id)")
        undo()
        eq(len(rows), 1)
        do("remove a dns record at cloudflare", "?firma", "?www")
        eq(rows, {})
        undo()
        eq([r["content"] for r in rows.values()], ["203.0.113.5"])
        assert "kkkk" not in json.dumps(history.load()[-8:]), "the key is in the history"
        write_text(cicd.CLOUD, json.dumps({"token": "wrong", "url": "http://127.0.0.1:8930"}))
        has(do("show my dns records at cloudflare", fails=True).text, "Invalid API Token")
    finally:
        s.shutdown()
        os.unlink(cicd.CLOUD)


@test("apt:prometheus")
def own_rules_for_alerts():
    if not works("systemctl is-active prometheus"):
        do("monitor.setup", "?3 months")
    until_works("curl -sf http://127.0.0.1:9090/-/ready", 60)
    do("add an alert rule", "Free memory", "99.9", "0", "memory-low")
    has(do("show my alert rules").text, "memory-low")
    sh("promtool check config /etc/prometheus/prometheus.yml")
    until_works("curl -s http://127.0.0.1:9090/api/v1/alerts | grep -q '\"state\":\"firing\"'", 180)
    has(do("show my alert rules").text, "WARNS NOW")
    has(do("add an alert rule", "Something else", "rate(no", "up", "below", "1", "5", "odd", fails=True, no=True).text, "Prometheus says")
    do("add an alert rule", "Something else", "up", "below", "1", "5", "odd")
    eq(len(json.loads(read_text("/etc/prometheus/jpp/rules.yml").split("\n", 1)[1])["groups"][0]["rules"]), 2)
    undo()
    do("remove an alert rule", "?memory-low")
    has(do("show my alert rules").text, "No rule of your own")


# ---------- disks, hardware, Wi-Fi ----------

@test(("apt:lvm2", "losetup"))
def a_smaller_volume():
    sh("command -v lvcreate || DEBIAN_FRONTEND=noninteractive apt-get install -yq lvm2")
    if not works("dmsetup version | grep -q Driver"):
        print("   (no device mapper in this container)")
        return
    sh("truncate -s 3G /var/tmp/one.img; losetup /dev/loop77 /var/tmp/one.img 2>/dev/null || { mknod /dev/loop77 b 7 77; losetup /dev/loop77 /var/tmp/one.img; }")
    try:
        sh("vgcreate onevg /dev/loop77 && lvcreate -y -L 2G -n pots onevg && mkfs.ext4 -q /dev/onevg/pots && mkdir -p /srv/pots && echo '/dev/onevg/pots /srv/pots ext4 defaults,nofail 0 2' >> /etc/fstab && systemctl daemon-reload && mount /srv/pots")
        sh("head -c 300000000 /dev/urandom > /srv/pots/big; sha256sum /srv/pots/big > /root/pots.sum")
        do("make a volume smaller", "?onevg/pots", "1")
        size = int(sh("lvs --noheadings --units b --nosuffix -o lv_size onevg/pots"))
        assert 0.99e9 < size < 1.01e9, size
        sh("sha256sum -c /root/pots.sum; umount /srv/pots; e2fsck -fn /dev/onevg/pots; mount /srv/pots")
        has(do("make a volume smaller", "?onevg/pots", "0.2", "-", fails=True).text, "GB")
    finally:
        sh("umount /srv/pots; sed -i '/onevg/d' /etc/fstab; vgremove -ff -y onevg; losetup -d /dev/loop77; unlink /var/tmp/one.img", ok=False)


@test("apt:fwupd")
def firmware_of_the_hardware():
    has(do("show the firmware").text, "BIOS", "Microcode")
    text = do("update the microcode", fails=True, no=True).text
    assert re.search(r"virtual machine|is installed|microcode", text), text
    text = do("update the firmware", no=True, fails=True).text
    assert re.search(r"No device|Install the new firmware", text), text


@test("apt:hostapd")
def a_wifi_network_of_this_server():
    if not glob.glob("/sys/class/net/*/phy80211") and not works("modprobe mac80211_hwsim radios=2"):
        has(do("make a wifi hotspot", fails=True).text, "Wi-Fi card")
        print("   (no Wi-Fi card here, and none can be made)")
        return
    time.sleep(2)
    card, other = sorted(os.path.basename(os.path.dirname(p)) for p in glob.glob("/sys/class/net/*/phy80211"))[:2]
    do("make a wifi hotspot", "?" + card, "Guests; $(id) it's", "Soup-and-stew-7", "Soup-and-stew-7", "DE", "?Whoever is in it")
    has(sh(f"iw dev {card} info"), "type AP", "Guests; $(id) it's")
    sh(f"ip netns add guest; iw phy $(cat /sys/class/net/{other}/phy80211/name) set netns name guest")
    psk = sh("wpa_passphrase \"Guests; \\$(id) it's\" Soup-and-stew-7 | sed -n 's/^\\tpsk=//p'")
    write_text("/tmp/guest.conf", "network={\n  ssid=" + "Guests; $(id) it's".encode().hex() + f"\n  psk={psk}\n}}\n")
    sh(f"ip netns exec guest ip link set lo up; ip netns exec guest wpa_supplicant -B -i {other} -c /tmp/guest.conf -P /run/guest.pid")
    try:
        until_works(f"ip netns exec guest iw dev {other} link | grep -q Connected", 40)
        sh(f"ip netns exec guest timeout 30 dhcpcd -4 -1 -w {other} 2>&1 || ip netns exec guest timeout 30 udhcpc -n -q -i {other} -s /bin/true || ip netns exec guest timeout 30 dhclient -1 {other}", ok=False)
        has(do("who is in my wifi hotspot").text, "It is on")
        has(sh("cat /var/lib/misc/jpp-hotspot.leases"), "10.")
    finally:
        sh("kill $(cat /run/guest.pid); ip netns delete guest", ok=False)
    do("turn off the hotspot")
    assert not works("systemctl is-active jpp-hotspot") and not glob.glob("/etc/hostapd/wl*.conf")


# ---------- the remote desktop, the Windows domain ----------

@test(("apt:xrdp", "apt:xfce4", "apt:xvfb"))
def a_desktop_from_another_computer():
    person("anita")
    person("bert")
    do("set up a remote desktop", "Xfce", "anita", "Only through SSH")
    has(sh("ss -Hltn 'sport = :3389'"), "127.0.0.1:3389")
    has(do("show the remote desktop").text, "only through SSH", "anita", "No desktop is open")
    client = sh("DEBIAN_FRONTEND=noninteractive apt-get install -yq xvfb freerdp3-x11 >/dev/null 2>&1 && echo xfreerdp3 || { DEBIAN_FRONTEND=noninteractive apt-get install -yq xvfb freerdp2-x11 >/dev/null 2>&1; echo xfreerdp; }").splitlines()[-1]
    screen = subprocess.Popen(["Xvfb", ":77", "-screen", "0", "1100x800x24"], stderr=subprocess.DEVNULL)
    try:
        for name, good in (("bert", False), ("anita", True)):
            c = subprocess.Popen([client, "/v:127.0.0.1", f"/u:{name}", "/p:Old-Word-7", "/cert:ignore", "/size:1024x700"], env={**os.environ, "DISPLAY": ":77", "HOME": "/root"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if good:
                until_works(f"pgrep -u {name} xfce4-session", 60)
                has(do("who is on the remote desktop").text, "anita", "screen :")
                do("end the desktop of anita")
                until_works(f"! pgrep -u {name} xfce4-session", 30)
            else:
                time.sleep(12)
                assert not works(f"pgrep -u {name} Xorg"), "somebody got in who may not"
            c.kill()
            c.wait()
        do("who may use the remote desktop", "Let bert in")
        has(sh("getent group remote-desktop"), "bert")
        undo()
        assert "bert" not in sh("getent group remote-desktop")
    finally:
        screen.kill()
        screen.wait()
        sh("umount -l /tmp/com.freerdp* 2>/dev/null; true")        # the client leaves a dead folder behind
    do("remove the remote desktop", "Only the way in")
    assert not works("dpkg -s xrdp | grep -q 'ok installed'") and not works("getent group remote-desktop")
    gone("anita", "bert")


@test()
def joins_a_domain():
    """The other side of the test below, on a second server."""
    name, _, word = os.environ.get("JPP_JOINS", "").partition(":")
    if word:
        from areas_test import typing
        has(typing(word + "\n", lambda: do(f"join domain {name}", "Administrator")).text, f"{name} now")
        has(do("company login status").text, "Active Directory", name)


@test(("apt:samba-ad-dc", "apt:krb5-user"))
def a_domain_for_windows_computers():
    if works("testparm -s 2>/dev/null | grep -q '^\\[public'") or os.environ.get("JPP_DC") != "yes":
        print("   (only on a server of its own: JPP_DC=yes)")
        return
    sh("systemctl stop slapd", ok=False)                        # it has the same ports, and j++ refuses then
    has(do("show the windows domain", fails=True).text, "set up a domain controller")
    do("set up a domain controller", "office.firma.test", "OFFICE", "Chef-Soup-77", "Chef-Soup-77")
    has(do("show the windows domain").text, "office.firma.test", "are found", "Windows Server")
    has(sh("host -t SRV _ldap._tcp.office.firma.test 127.0.0.1 || dig +short -t SRV _ldap._tcp.office.firma.test @127.0.0.1 || getent hosts office.firma.test"), "office.firma.test")
    do("add a person to the windows domain", "olga", "Olga Ray", "Cook-Well-77", "Cook-Well-77", "This password stays", "No group")
    sh("echo Cook-Well-77 | kinit olga@OFFICE.FIRMA.TEST && klist | grep -q krbtgt; kdestroy")
    has(do("people in the windows domain").text, "olga", "Olga Ray")
    do("change a password in the windows domain", "olga", "Cook-New-88", "Cook-New-88", "This password stays")
    assert not works("echo Cook-Well-77 | kinit olga@OFFICE.FIRMA.TEST")
    sh("echo Cook-New-88 | kinit olga@OFFICE.FIRMA.TEST; kdestroy")
    do("turn off a person in the windows domain", "olga")
    assert not works("echo Cook-New-88 | kinit olga@OFFICE.FIRMA.TEST")
    undo()
    sh("echo Cook-New-88 | kinit olga@OFFICE.FIRMA.TEST; kdestroy")
    do("make a group in the windows domain", "?A new group", "Cooks")
    do("add somebody to a group in the windows domain", "Cooks", "Add olga")
    has(sh("samba-tool group listmembers Cooks"), "olga")
    has(do("groups in the windows domain").text, "Cooks", "yours", "olga")
    far = os.environ.get("JPP_JOIN", "")
    if far:                                                     # another server joins it with j++, like an office computer would
        ip = sh("hostname -I").split()[0]
        print(sh(f"ssh -o StrictHostKeyChecking=no root@{far} 'printf \"nameserver {ip}\\n\" > /etc/resolv.conf; cd /opt/jtests && LANG=C.UTF-8 JPP_BREAK_THIS_MACHINE=yes JPP_JOINS=office.firma.test:Chef-Soup-77 python3 areas_test.py joins_a_domain'"))
        until_works(f"ssh -o StrictHostKeyChecking=no root@{far} 'id olga@office.firma.test || id olga'", 60)
        has(do("computers in the windows domain").text, sh(f"ssh -o StrictHostKeyChecking=no root@{far} hostname -s").upper())
    do("delete a person from the windows domain", "olga")
    assert "olga" not in sh("samba-tool user list")
    has(do("dc.pause", "Administrator", fails=True).text, "way back in")
    do("remove the domain controller")
    assert not works("systemctl is-active samba-ad-dc") and glob.glob("/var/backups/jpp/domain-office.firma.test-*.tar.gz")
    sh("getent hosts deb.debian.org || true")


# ---------- j++ itself ----------

@test()
def j_looks_after_itself():
    has(do("which version of j++ is this").text, own.__version__, "Apache")
    has(do("what is new in j++").text, own.__version__)
    has(do("read the manual").text, "## Keys and mouse", "/etc/jpp")
    has(do("report a bug").text, "sends nothing", own.__version__)
    own.remember_error("typed: x password=Geheim\nTraceback")
    has(do("report a bug").text, "Traceback")
    assert "Geheim" not in do("report a bug").text
    has(sh("man -w j++"), "j++.1")


@test()
def a_newer_version_of_j():
    """The newest release comes from a stand-in for GitHub: this same package, with a higher number."""
    folder()
    sh(f"cd {F}; dpkg-query -W -f '${{Version}}' jpp; mkdir p; dpkg-deb -R /root/j.deb p 2>/dev/null || dpkg-deb -R $(ls /root/*.deb | head -1) p; sed -i 's/^Version: .*/Version: 9.9.9/' p/DEBIAN/control; sed -i 's/__version__ = .*/__version__ = \"9.9.9\"/' p/usr/lib/jpp/jpp/__init__.py; dpkg-deb --root-owner-group -b p jpp_9.9.9_all.deb")
    good = sh(f"sha256sum {F}/jpp_9.9.9_all.deb").split()[0]
    real = (own.newest, own.from_apt)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 8931), lambda *a: http.server.SimpleHTTPRequestHandler(*a, directory=F))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    own.from_apt = lambda: None
    old = sh("j++ --version")
    try:
        own.newest = lambda: {"version": "9.9.9", "url": "http://127.0.0.1:8931/jpp_9.9.9_all.deb", "sha": "0" * 64, "news": "- **New:** soup"}
        has(do("update j++", fails=True).text, "checksum is wrong")
        eq(sh("j++ --version"), old)
        own.newest = lambda: {"version": "9.9.9", "url": "http://127.0.0.1:8931/jpp_9.9.9_all.deb", "sha": good, "news": "- **New:** soup"}
        ui = do("update j++", no=True)
        has(ui.text, "New: soup", f"from {own.__version__} to 9.9.9")
        sh("touch /etc/jpp/one-stays")
        from robot import Robot
        Robot.begin_again = lambda self, text: self.say("AGAIN " + text)
        try:
            has(do("update j++").text, "AGAIN This is j++ 9.9.9 now")
        finally:
            del Robot.begin_again
        eq(sh("j++ --version"), "j++ 9.9.9")
        assert os.path.exists("/etc/jpp/one-stays")
        own.newest = lambda: {"version": own.__version__, "url": "", "sha": "", "news": ""}
        has(do("update j++").text, "This is the newest j++")
    finally:
        own.newest, own.from_apt = real
        server.shutdown()
        sh("dpkg -i --force-downgrade /root/j.deb || dpkg -i --force-downgrade $(ls /root/*.deb | head -1); rm -f /etc/jpp/one-stays")
    eq(sh("j++ --version"), old)


@test()
def settings_for_another_server():
    folder()
    before = read_text(servers.FILE)
    write_text(servers.FILE, json.dumps([{"name": "office", "host": "10.9.9.9", "user": "root", "port": 22, "groups": ["all"]}]))
    try:
        do("save the settings of j++", f"{F}/set.json")
        eq(oct(os.stat(f"{F}/set.json").st_mode)[-3:], "600")
        write_text(servers.FILE, json.dumps([{"name": "office", "host": "10.1.1.1", "user": "root", "port": 22, "groups": []}, {"name": "home", "host": "10.2.2.2", "user": "root", "port": 22, "groups": []}]))
        data = json.loads(read_text(f"{F}/set.json"))
        data["servers"].append({"name": "shop", "host": "10.3.3.3", "user": "root", "port": 22, "groups": []})
        write_text(f"{F}/set.json", json.dumps(data))
        do("use settings of j++ from a file", f"{F}/set.json")
        eq([(s["name"], s["host"]) for s in json.loads(read_text(servers.FILE))], [("office", "10.1.1.1"), ("home", "10.2.2.2"), ("shop", "10.3.3.3")])
        write_text(f"{F}/bad.json", '{"jpp": "1", "servers": [{"name": "x", "host": "-oProxyCommand=id"}]}')
        has(do("use settings of j++ from a file", f"{F}/bad.json", fails=True).text, "no settings of j++")
        has(sh(f"HOME={F} j++ --take-settings < {F}/set.json"), "Your settings are there")
        assert not works(f"HOME={F} j++ --take-settings < {F}/bad.json")
    finally:
        if before is None:
            os.unlink(servers.FILE)
        else:
            write_text(servers.FILE, before)


@test()
def without_j_the_server_goes_on():
    """Remove and purge the package: nobody is locked out, keys stay, and only what needs j++ rests."""
    if os.environ.get("JPP_REMOVE") != "yes":
        print("   (only on a server of its own, as the last test: JPP_REMOVE=yes)")
        return
    person("recorded")
    sh("install -d /etc/jpp/keys /etc/jpp/jobs; echo secret > /etc/jpp/keys/disk; printf '#!/bin/bash\\n# The job mine, made with j++.\\necho ran >> /root/mine.log\\n' > /etc/jpp/jobs/mine.sh; printf '#!/bin/bash\\n# The job report.\\nset -e\\n/usr/bin/j++ --daily-report\\n' > /etc/jpp/jobs/report.sh; chmod 700 /etc/jpp/jobs/*.sh")
    for name in ("mine", "report"):
        write_text(f"/etc/systemd/system/jpp-job-{name}.service", f"[Unit]\nDescription=Job {name}\n[Service]\nType=oneshot\nExecStart=/bin/bash /etc/jpp/jobs/{name}.sh\n")
        write_text(f"/etc/systemd/system/jpp-job-{name}.timer", "[Timer]\nOnCalendar=daily\n[Install]\nWantedBy=timers.target\n")
    write_text("/etc/systemd/system/jpp-watch.service", "[Unit]\nDescription=Looks\n[Service]\nType=oneshot\nExecStart=/usr/bin/j++ --watch\n")
    sh("systemctl daemon-reload; systemctl enable -q --now jpp-job-mine.timer jpp-job-report.timer; touch /etc/jpp/autostart")
    do("record.on", "recorded")
    sh("test -f /etc/ssh/sshd_config.d/60-jpp-record.conf")
    has(do("own.remove", "Only the program", no=True).text, "report", "Websites, databases")
    sh("apt-get -o DPkg::Lock::Timeout=300 remove -yq jpp")
    assert not os.path.exists("/usr/bin/j++") and not os.path.exists("/usr/lib/jpp") and not os.path.exists("/etc/ssh/sshd_config.d/60-jpp-record.conf")
    sh("sshd -t; systemctl is-active ssh; systemctl start jpp-watch jpp-job-report jpp-job-mine; grep -q ran /root/mine.log")
    eq(sh("systemctl --failed --no-legend --plain | grep jpp || true"), "")
    sh("runuser -l recorded -c true; bash -lc true 2>&1 | grep -c 'j++' | grep -qx 0")
    sh("flock -w 300 /var/lib/dpkg/lock-frontend true; dpkg -i $(ls /root/j.deb /root/*.deb 2>/dev/null | head -1)")
    sh("test -f /etc/ssh/sshd_config.d/60-jpp-record.conf; j++ --version")
    out = sh("apt-get -o DPkg::Lock::Timeout=300 purge -yq jpp")
    has(out, "keys", "jobs")
    eq(read_text("/etc/jpp/keys/disk"), "secret\n")
    assert os.path.exists("/etc/jpp/jobs/mine.sh") and not os.path.exists("/etc/jpp/jobs/report.sh") and not os.path.exists("/etc/jpp/autostart")
    assert not os.path.exists("/etc/systemd/system/jpp-watch.service") and os.path.exists("/etc/systemd/system/jpp-job-mine.timer")
    sh("sshd -t; systemctl is-active jpp-job-mine.timer; runuser -l recorded -c true")
    sh("flock -w 300 /var/lib/dpkg/lock-frontend true; dpkg -i $(ls /root/j.deb /root/*.deb 2>/dev/null | head -1); j++ --version")
