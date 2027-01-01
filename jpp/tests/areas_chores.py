"""The jobs that came out of the 800 daily tasks (chores.py, sitemore.py), really done and checked with plain Linux."""
import glob
import hashlib
import hmac
import http.server
import json
import os
import re
import subprocess
import threading
import time

from really import do, eq, gone, has, person, read_text, sh, test, undo, until_works, works, write_text
from jpp import servers

F = "/srv/chores"


def folder():
    sh(f"rm -rf {F}; mkdir -p {F}")


class Pages:
    """A small website on a port, that says one word."""

    def __init__(self, port, word):
        class Answer(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(word.encode())

            def log_message(self, *a):
                pass
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Answer)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


# ---------- the server ----------

@test()
def what_a_service_depends_on():
    sh("printf '[Service]\\nExecStart=/bin/sleep infinity\\n' > /etc/systemd/system/jpp-below.service; printf '[Unit]\\nRequires=jpp-below.service\\n[Service]\\nExecStart=/bin/sleep infinity\\n' > /etc/systemd/system/jpp-above.service; systemctl daemon-reload; systemctl start jpp-above")
    has(do("what does jpp-above depend on").text, "It can't run without", "jpp-below", "running")
    has(do("who needs jpp-below").text, "These can't run without it", "jpp-above")
    sh("systemctl stop jpp-above jpp-below; mv /etc/systemd/system/jpp-above.service /etc/systemd/system/jpp-below.service /tmp/; systemctl daemon-reload")


@test()
def deleted_files_that_use_room():
    folder()
    sh(f"printf '[Service]\\nExecStart=/bin/tail -f {F}/big.log\\n' > /etc/systemd/system/jpp-holds.service; head -c 30000000 /dev/urandom > {F}/big.log; systemctl daemon-reload; systemctl start jpp-holds; sleep 1; rm {F}/big.log")
    pid = sh("systemctl show -p MainPID --value jpp-holds")
    ui = do("deleted files still using disk space", "big.log", fails=True)
    has(ui.text, "big.log", "jpp-holds")
    now = sh("systemctl show -p MainPID --value jpp-holds")
    assert now != pid, "it wasn't restarted"
    assert "big.log (deleted)" not in sh("ls -l /proc/[0-9]*/fd 2>/dev/null", ok=False)
    sh("systemctl stop jpp-holds; mv /etc/systemd/system/jpp-holds.service /tmp/; systemctl daemon-reload; systemctl reset-failed", ok=False)


@test("strace")
def what_a_program_does():
    write_text("/tmp/jppbusy", "while :; do cat /etc/hostname /etc/nothing-here >/dev/null 2>&1; sleep 0.2; done\n")
    p = subprocess.Popen(["bash", "/tmp/jppbusy"])
    try:
        ui = do("strace a process", "jppbusy", "Which files it opens")
        has(ui.text, "/etc/hostname", "/etc/nothing-here", "no such file")
        has(do("proc.watch", "jppbusy", "What it waits for").text, "%")
    finally:
        p.kill()
    assert not glob.glob("/tmp/jpp-watch-*")


@test("apt:stress-ng")
def a_stress_test():
    has(do("stress test the cpu", "5").text, "Processor", "without a mistake", "per second")
    has(do("stress test the memory", "5").text, "Memory", "without a mistake")


@test()
def a_message_to_everybody():
    p = subprocess.Popen(["script", "-qfec", "su - root -c 'sleep 20'", "/tmp/jpp-said"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        time.sleep(3)
        if sh("who"):
            has(do("send a message to everybody who is logged in", "The server restarts at noon").text, "can read it now")
            time.sleep(1)
            has(read_text("/tmp/jpp-said"), "The server restarts at noon")
        else:
            has(do("send a message to everybody who is logged in", "The server restarts at noon", fails=True).text, "Nobody is logged in")
    finally:
        p.kill()


@test("apt:etckeeper")
def etc_with_a_memory():
    do("history of etc", "-")
    write_text("/etc/jpp-example.conf", f"# {time.time()}\ncolour=red\npassword=Very-Secret-1\n")
    do("write down the changes in etc", "first colour")
    write_text("/etc/jpp-example.conf", f"# {time.time()}\ncolour=blue\npassword=Very-Secret-2\n")
    ui = do("history of etc", "Not written down yet")
    has(ui.text, "colour=blue", "(hidden)")
    assert "Very-Secret" not in ui.text, ui.text
    do("write down the changes in etc", "other colour")
    has(sh("git -C /etc log --format=%s -2"), "other colour", "first colour")
    has(do("history of etc", "other colour").text, "+colour=blue", "-colour=red")
    do("bring back a file in etc", "other colour", "?jpp-example")
    has(read_text("/etc/jpp-example.conf"), "colour=red")
    undo()
    has(read_text("/etc/jpp-example.conf"), "colour=blue")
    has(do("write down the changes in etc", fails=True).text, "written down already")
    sh("mv /etc/jpp-example.conf /tmp/")


@test()
def start_options():
    if not os.path.exists("/etc/default/grub"):
        has(do("add a kernel boot parameter", fails=True).text, "doesn't start with GRUB")
        return
    do("boot.option", "Add one", "consoleblank=60")
    has(read_text("/boot/grub/grub.cfg"), "consoleblank=60")
    undo()
    assert "consoleblank=60" not in read_text("/boot/grub/grub.cfg")


@test()
def the_size_of_packets():
    card = sh("ip -o route show default | awk '{print $5; exit}'")
    was = read_text(f"/sys/class/net/{card}/mtu").strip()
    has(do("find the right mtu", f"?{card}", "", "", fails=True).text, "is right for")
    do("net.mtu", f"?{card}", "", "1400")
    eq(read_text(f"/sys/class/net/{card}/mtu").strip(), "1400")
    has(sh(f"systemctl cat jpp-mtu-{card}"), "mtu 1400")
    undo()
    eq(read_text(f"/sys/class/net/{card}/mtu").strip(), was)
    assert not works(f"systemctl cat jpp-mtu-{card}")


@test("e2fsck")
def the_name_of_a_disk():
    sh("truncate -s 64M /tmp/jpp-label.img; mkfs.ext4 -q -L old /tmp/jpp-label.img")
    dev = sh("losetup -f --show /tmp/jpp-label.img")
    os.environ["JPP_LOOP"] = "1"
    try:
        do("change the label of a disk", f"?{dev}", "photos")
        eq(sh(f"e2label {dev}"), "photos")
        undo()
        eq(sh(f"e2label {dev}"), "old")
    finally:
        sh(f"losetup -d {dev}")
        os.environ.pop("JPP_LOOP")


@test()
def an_iso_on_a_stick():
    folder()
    sh(f"head -c 5000000 /dev/urandom > {F}/debian.iso; truncate -s 64M /tmp/jpp-stick.img")
    dev = sh("losetup -f --show /tmp/jpp-stick.img")
    os.environ["JPP_LOOP"] = "1"
    try:
        do(f"write {F}/debian.iso to a usb stick", f"?{dev}")
        assert works(f"cmp -n 5000000 {F}/debian.iso {dev}")
    finally:
        sh(f"losetup -d {dev}")
        os.environ.pop("JPP_LOOP")


@test("apt:tree")
def an_older_version():
    """A package that is here in two versions, from a small shelf of packages of our own."""
    sh(f"rm -rf {F}/shelf; mkdir -p {F}/shelf")
    for v in ("1.0", "2.0"):
        d = f"{F}/shelf/build-{v}"
        sh(f"mkdir -p {d}/DEBIAN {d}/opt/jpp-thing; echo {v} > {d}/opt/jpp-thing/version; printf 'Package: jpp-thing\\nVersion: {v}\\nArchitecture: all\\nMaintainer: x <x@example.com>\\nDescription: a test\\n' > {d}/DEBIAN/control; dpkg-deb -b {d} {F}/shelf/jpp-thing_{v}_all.deb")
    sh(f"cd {F}/shelf && for f in *.deb; do dpkg-deb -f $f; echo \"Filename: ./$f\"; echo \"Size: $(stat -c %s $f)\"; echo \"SHA256: $(sha256sum $f | cut -d' ' -f1)\"; echo; done > Packages; chmod -R a+rX /srv {F}; echo 'deb [trusted=yes] file:{F}/shelf ./' > /etc/apt/sources.list.d/jpp-shelf.list; apt-get update -q; apt-get install -y -q jpp-thing")
    eq(read_text("/opt/jpp-thing/version").strip(), "2.0")
    has(do("downgrade jpp-thing", "1.0").text, "jpp-thing is 1.0 now")
    eq(read_text("/opt/jpp-thing/version").strip(), "1.0")
    has(sh("apt-mark showhold"), "jpp-thing")
    undo()
    eq(read_text("/opt/jpp-thing/version").strip(), "2.0")
    assert "jpp-thing" not in sh("apt-mark showhold")
    sh("apt-get purge -y -q jpp-thing; mv /etc/apt/sources.list.d/jpp-shelf.list /tmp/; apt-get update -q")


@test("apt:systemd-coredump")
def programs_that_crashed():
    do("show crash dumps", fails=True)
    sh("bash -c 'ulimit -c unlimited; sleep 30 & p=$!; sleep 0.3; kill -SEGV $p; wait' 2>/dev/null", ok=False)
    time.sleep(3)
    if works("coredumpctl list --no-pager"):                   # not on a machine whose kernel gives its crashes to somebody else
        has(do("show crash dumps", "sleep").text, "sleep", "Signal")


# ---------- files ----------

@test()
def rename_many_files():
    folder()
    names = lambda: sorted(os.listdir(F))              # noqa: E731
    for n in ("IMG 1.JPEG", "IMG 2.JPEG", "note it's.txt", "a.txt"):
        write_text(f"{F}/{n}", n)
    do(f"rename all files in {F}", "Replace a part", "IMG", "holiday")
    eq(names(), ["a.txt", "holiday 1.JPEG", "holiday 2.JPEG", "note it's.txt"])
    do("files.many", F, "Another ending", "JPEG", "jpg")
    eq(names(), ["a.txt", "holiday 1.jpg", "holiday 2.jpg", "note it's.txt"])
    do("files.many", F, "Give them numbers", "file")
    eq(names(), ["file-001.txt", "file-002.jpg", "file-003.jpg", "file-004.txt"])
    eq(read_text(f"{F}/file-004.txt"), "note it's.txt")
    undo()
    undo()
    undo()
    eq(names(), ["IMG 1.JPEG", "IMG 2.JPEG", "a.txt", "note it's.txt"])
    write_text(f"{F}/b.txt", "b")
    has(do("files.many", F, "Replace a part", "b", "a", fails=True).text, "Two files would be called a.txt")
    eq(read_text(f"{F}/a.txt"), "a.txt")


@test()
def split_and_join():
    folder()
    sh(f"head -c 5500000 /dev/urandom > '{F}/my film.mkv'")
    sum_ = sh(f"sha256sum < '{F}/my film.mkv'")
    do("split a big file into parts", f"{F}/my film.mkv", "2")
    eq(len(glob.glob(f"{F}/my film.mkv.part-*")), 3)
    os.rename(f"{F}/my film.mkv", f"{F}/safe")
    do("join the parts of a file", f"{F}/my film.mkv.part-000")
    eq(sh(f"sha256sum < '{F}/my film.mkv'"), sum_)
    undo()
    assert not os.path.exists(f"{F}/my film.mkv")
    undo()
    eq(os.listdir(F), ["safe"])


@test("git")
def my_name_in_git():
    was = sh("git config --global user.name", ok=False)
    do("set my git user name and email", "Anita Test", "anita@example.com")
    eq((sh("git config --global user.name"), sh("git config --global user.email")), ("Anita Test", "anita@example.com"))
    undo()
    eq(sh("git config --global user.name", ok=False), was)


@test("apt:python3-venv")
def a_python_environment():
    folder()
    has(do(f"make a python environment in {F}", "").text, "source .venv/bin/activate")
    assert works(f"{F}/.venv/bin/python -c 'import sys; sys.exit(sys.prefix == sys.base_prefix)'")
    undo()
    assert not os.path.exists(f"{F}/.venv")


# ---------- websites ----------

@test("nginx")
def how_many_visitors():
    has(do("load test my website", "http://localhost/", "5", "200").text, "Visits per second", "Every visit worked")
    has(do("sites.load", "https://www.debian.org/", "-", fails=True).text, "isn't on this server")


@test("nginx")
def two_versions():
    old, new = Pages(7101, "old"), Pages(7102, "new")
    conf = "server {\n    listen 80;\n    server_name twin.test;\n    location / {\n        proxy_pass http://127.0.0.1:7101;\n    }\n}\n"
    write_text("/etc/nginx/sites-available/twin", conf)
    sh("ln -sf /etc/nginx/sites-available/twin /etc/nginx/sites-enabled/twin; nginx -t && systemctl reload nginx")

    def seen():
        """What 200 visitors with different browsers get."""
        got = sh("for i in $(seq 200); do curl -s -A visitor$i -H 'Host: twin.test' http://127.0.0.1/; echo; done").split()
        return got.count("old"), got.count("new")
    try:
        until_works("curl -s -H 'Host: twin.test' http://127.0.0.1/ | grep -q old")
        do("send 10% of the visitors to the new version", "?twin", "7102")
        time.sleep(1)
        a, b = seen()
        assert a + b == 200 and 5 <= b <= 40, (a, b)
        do("two versions of a site", "?twin", "Another share", "50")
        time.sleep(1)
        a, b = seen()
        assert 65 <= b <= 135, (a, b)
        do("two versions of a site", "?twin", "Only the new one")
        time.sleep(1)
        eq(seen(), (0, 200))
        undo()
        undo()
        undo()
        time.sleep(1)
        eq(seen(), (200, 0))
        eq(read_text("/etc/nginx/sites-available/twin"), conf)
        do("sites.two", "?twin", "7102", "100")
        do("sites.two", "?twin", "Back to the old one")
        time.sleep(1)
        eq(seen(), (200, 0))
    finally:
        sh("mv /etc/nginx/sites-available/twin /tmp/twin; rm -f /etc/nginx/sites-enabled/twin /etc/nginx/conf.d/jpp-two-twin.conf; systemctl reload nginx")
        old.stop()
        new.stop()


@test("nginx")
def a_status_page():
    if os.path.exists("/etc/jpp/status-page.json"):                    # of an earlier run
        do("status page for my websites", "Take the page offline")
        os.remove("/etc/jpp/status-page.json") if os.path.exists("/etc/jpp/status-page.json") else None
    ui = do("make a status page", "Our <shops>", "http://localhost/ http://127.0.0.1:7999/", "8090")
    has(ui.text, ":8090/")
    until_works("curl -s http://127.0.0.1:8090/ | grep -q 'does not answer'", 60)
    page = sh("curl -s http://127.0.0.1:8090/")
    has(page, "Our &lt;shops&gt;", "localhost</b><span class=\"now\">works", "127.0.0.1:7999 does not answer right now")
    assert works("systemctl is-active jpp-status-page.timer")
    do("change the status page", "Take one out", "127.0.0.1:7999")
    until_works("curl -s http://127.0.0.1:8090/ | grep -q 'Everything works'", 60)
    do("status page for my websites", "Take the page offline")
    until_works("! curl -s -m 3 http://127.0.0.1:8090/")
    assert not works("systemctl is-active jpp-status-page.timer")
    undo()
    until_works("curl -s http://127.0.0.1:8090/ | grep -q 'Everything works'", 60)
    do("status.page", "Take the page offline")


@test("apt:webhook")
def a_script_when_a_webhook_comes():
    folder()
    person("hook")
    sh(f"chown hook: {F}")
    ui = do("run a script when a webhook comes", "deploy", f"id -un >> {F}/ran; echo \"$HOOK_DATA\" >> {F}/ran", "hook", "Any program")
    url = re.search(r"http://\S+/hooks/deploy\?key=\w+", ui.text).group(0).replace(re.search(r"http://([^:/]+)", ui.text).group(1), "127.0.0.1")
    assert url.split("key=")[1] not in json.dumps(json.load(open("/root/.local/state/jpp/history.json"))) if os.path.exists("/root/.local/state/jpp/history.json") else True
    until_works(f"curl -sf '{url}'")
    until_works(f"grep -q hook {F}/ran")
    assert works("curl -s 'http://127.0.0.1:9000/hooks/deploy?key=wrong' | grep -qv '^ok$'")
    time.sleep(1)
    eq(read_text(f"{F}/ran").count("hook"), 1, "a wrong key started it")
    ui = do("add a webhook", "github", f"echo \"$HOOK_DATA\" > {F}/pushed", "hook", "GitHub")
    secret = re.search(r"Secret +(\w{40})", ui.text).group(1)
    body = '{"ref":"refs/heads/main"}'
    sign = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    until_works(f"curl -s -H 'Content-Type: application/json' -H 'X-Hub-Signature-256: sha256={sign}' -d '{body}' http://127.0.0.1:9000/hooks/github | grep -qx ok")
    until_works(f"grep -q refs/heads/main {F}/pushed")
    has(do("show my webhooks").text, "deploy", "GitHub or Gitea")
    has(do("address of a webhook", "deploy").text, "key=")
    eq(sh("stat -c %a /etc/jpp/webhooks.json"), "600")
    do("remove a webhook", "github")
    assert not works(f"curl -s -H 'X-Hub-Signature-256: sha256={sign}' -d '{body}' http://127.0.0.1:9000/hooks/github | grep -qx ok")
    do("delete a webhook", "?deploy")
    assert not works("systemctl is-active jpp-webhooks")
    gone("hook")


# ---------- Docker ----------

@test("docker")
def settings_of_docker():
    was = read_text("/etc/docker/daemon.json")
    do("limit the size of docker logs", "20")
    eq(json.loads(read_text("/etc/docker/daemon.json"))["log-opts"]["max-size"], "20m")
    until_works("docker info")
    has(sh("docker info 2>/dev/null"), "Logging Driver: json-file")
    swarm = "Swarm: active" in sh("docker info 2>/dev/null")
    ui = do("change the docker daemon settings", "Apps go on", fails=swarm)
    has(ui.text if swarm else sh("docker info 2>/dev/null"), "in a Docker swarm" if swarm else "Live Restore Enabled: true")
    do("docker.settings", "DNS servers", "10.9.9.9")
    eq(json.loads(read_text("/etc/docker/daemon.json"))["dns"], ["10.9.9.9"])
    do("docker.settings", "Addresses", "10.77.0.0/16")
    sh("docker network create jpp-range")
    has(sh("docker network inspect jpp-range"), "10.77.")
    sh("docker network rm jpp-range")
    for _ in range(3 if swarm else 4):
        undo()
    eq(read_text("/etc/docker/daemon.json"), was)
    until_works("docker info")


# ---------- another server ----------

@test()
def a_server_like_this_one():
    """Needs a second server: JPP_PEER=ADDRESS, root may log in there with the key."""
    peer = os.environ.get("JPP_PEER")
    if not peer:
        return
    far = f"ssh -o BatchMode=yes -o StrictHostKeyChecking=no root@{peer} "
    listed = [s for s in servers.load() if s["host"] == peer]
    if not listed:
        do("servers.add", peer, "twin1", "root", "22", "", "?No", fails=True)
    twin = f"?{listed[0]['name'] if listed else 'twin1'}  "
    person("lena")
    sh("install -d -m 700 -o lena -g lena /home/lena/.ssh; echo 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEXAMPLEEXAMPLEEXAMPLEEXAMPLEEXAMPLEEXAMPLE lena' > /home/lena/.ssh/authorized_keys; apt-get install -y -q tree >/dev/null 2>&1; apt-mark manual tree")
    do("set up a new server like this one", twin, "Programs, people")
    assert works(far + "tree --version") and works(far + "id lena")
    has(sh(far + "cat /home/lena/.ssh/authorized_keys"), "lena")
    do("make a server like this one", twin, "Only the programs")
    eq(sh(far + "cat /home/lena/.ssh/authorized_keys").count("ssh-ed25519"), 1)
    gone("lena")


@test()
def an_error_budget():
    """Only with the graphs of monitoring here. Setting them up is in areas_monitor.py."""
    ui = do("show the error budget", "?99.9", fails=True)
    if "set up monitoring" not in ui.text:
        has(ui.text, "Was down", "May be down")
    else:
        print("   (no monitoring here, so this is left out)")
