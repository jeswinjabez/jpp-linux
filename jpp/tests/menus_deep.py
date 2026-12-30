"""Right-click menus of what came with 0.8.0. menus_test.py starts these."""
import glob
import os
import re

import areas_deep as deep
import areas_safety as safety
from areas_safety import disks
from menus_test import labels, lacks, pick, thing
from really import do, eq, has, read_text, sh, test, undo, until_works, works, write_text


@test("docker")
def registries_and_shop():
    sh("docker rm -f registry jpp-registry memos; docker volume rm registry-data; rm -rf /etc/jpp/registry /etc/docker/certs.d; rm -f /root/.docker/config.json", ok=False)
    ip = sh("hostname -I").split()[0]
    where = f"{ip}:5055"
    do("set up a registry", ip, "5055", "images", "Reg-Word-77", "Reg-Word-77")
    do("log in to a registry", where, "images", "Reg-Word-77")
    r = thing("registry.list", "registry", where)
    pick(r, "Send an image to it", "nginx:latest", "mshop/web:1")
    has(pick(r, "Images in it").text, "mshop/web")
    pick(r, "Who may use it", "Somebody new", "bob", "Bob-Word-77", "Bob-Word-77")
    s = thing("registry.images", "stored", "mshop/web", "?" + where)
    pick(s, "Start an app from it", "mweb", "8099", "Only this server", "", "")
    has(sh("docker ps --format '{{.Image}} {{.Names}}'"), f"{where}/mshop/web")
    sh(f"docker rm -f $(docker ps -aq --filter ancestor={where}/mshop/web:1)")
    pick(s, "Delete it from the registry", "?1")
    pick(r, "Log out")
    has(do("show my registries").text, "aren't logged in")
    sh("docker rm -f jpp-registry registry", ok=False)
    # the shop
    a = thing("shop.list", "shopapp", "memos")
    eq(labels(a), ["Start it"])
    if works("docker image inspect neosmemo/memos:stable") or works("docker pull -q neosmemo/memos:stable"):
        pick(a, "Start it", "", "", "Only this server")
        a = thing("shop.list", "shopapp", "memos")
        has(pick(a, "Details").text, "memos")
        pick(a, "Logs")
        pick(a, "Remove the app")
        assert "memos" not in sh("docker ps -a --format '{{.Names}}'")


@test("ip")
def more_networks():
    deep.play("ifupdown")
    try:
        do("add a second ip address", "play0", "192.168.81.1/24")
        t = thing("net.extras", "netextra", None)
        pick(t, "Remove it")
        assert "192.168.81.1" not in sh("ip addr show play0")
    finally:
        deep.ends()


@test("apt:tcpdump")
def captures_names_and_sleepers():
    deep.lane()
    sh("(ping -c 200 -i 0.2 192.168.82.2 >/dev/null 2>&1 &)")
    do("capture traffic", "lane0", "Everything", "Half a minute")
    c = thing("cap.list", "capture", None, "KB")
    pick(c, "Look at it")
    pick(c, "Delete it")
    do("wake a computer", "?A new one", "nas", "aa:bb:cc:dd:ee:01")
    s = thing("wake.list", "sleeper", "nas")
    pick(s, "Wake it")
    pick(s, "Forget it")
    has(do("wake.list").text, "None yet")
    write_text("/tmp/dyn.py", "import http.server\nclass H(http.server.BaseHTTPRequestHandler):\n    def do_GET(s):\n        s.send_response(200); s.end_headers(); s.wfile.write(b'good')\n    def log_message(s, *a): pass\nhttp.server.HTTPServer(('127.0.0.1', 8067), H).serve_forever()\n")
    sh("rm -rf /etc/jpp/dyndns; pkill -f [/]tmp/dyn.py", ok=False)
    sh("(setsid python3 /tmp/dyn.py >/dev/null 2>&1 &); sleep 1")
    do("set up dynamic dns", "Another one", "home.example.com", "http://127.0.0.1:8067/nic/update?hostname={domain}&myip={ip}", "anita", "Dyn-Word-9")
    d = thing("dyndns.list", "dynname", "home.example.com")
    pick(d, "Send the address now")
    pick(d, "Look it up", fails=True)
    pick(d, "Stop following")
    has(do("does my dynamic dns work").text, "None yet")
    sh("pkill -f [/]tmp/dyn.py", ok=False)


@test("ufw")
def rules_for_outside():
    sh("ufw --force reset >/dev/null; ufw allow 22/tcp; ufw --force enable; rm -f /etc/ufw/*.rules.2*")
    do("fwout.rule", "Block it", "9100", "10.9.0.0/16")
    r = thing("fwout.show", "outrule", None)
    pick(r, "Remove the rule")
    assert "9100" not in sh("ufw status")
    sh("ufw --force reset >/dev/null; rm -f /etc/ufw/*.rules.2*")


@test("apt:clamav")
def viruses_and_changes():
    sh("DEBIAN_FRONTEND=noninteractive apt-get install -y -q clamav >/dev/null 2>&1; systemctl disable --now clamav-freshclam; rm -rf /var/lib/clamav/* /srv/dirty /var/lib/jpp/quarantine; mkdir -p /srv/dirty", ok=False)
    write_text("/srv/dirty/bad.txt", "this plays the virus in the test\n")
    sh("sigtool --md5 /srv/dirty/bad.txt | sed 's/:[^:]*$/:Jpp.Test/' > /var/lib/clamav/jpp.hdb; chmod 644 /var/lib/clamav/jpp.hdb")
    v = thing("virus.scan", "virusfile", "/srv/dirty/bad.txt", "Another folder", "/srv/dirty", mode="do")
    pick(v, "Lock it away")
    assert not os.path.exists("/srv/dirty/bad.txt")
    sh("systemctl disable -q --now jpp-filewatch.timer; rm -rf /srv/watched /var/lib/jpp/filewatch.json /etc/jpp/filewatch.json; mkdir -p /srv/watched; echo a > /srv/watched/a", ok=False)
    do("alarm when important files change", "/srv/watched")
    sh("echo b > /srv/watched/a")
    c = thing("alarm.show", "changedfile", "/srv/watched/a")
    pick(c, "Who changed what in j++", "-")
    pick(c, "The changes are right")
    has(do("which important files changed").text, "No important file changed")
    do("alarm when important files change")
    sh("rm -rf /srv/dirty /srv/watched")


@test(["nginx", "openssl"])
def own_certs_and_the_safe():
    sh("rm -rf /etc/jpp/ca /usr/local/share/ca-certificates/jpp-* /etc/ssl/jpp /tmp/certs; update-ca-certificates --fresh >/dev/null; rm -f /etc/nginx/sites-*/inside /etc/nginx/sites-*/inside.conf; rm -rf /var/www/inside; mkdir -p /tmp/certs", ok=False)
    do("make a certificate authority", "Test authority")
    do("sign a certificate", "A website", "inside.home", "30")
    do("sites.add", "inside", "inside.home", "/var/www/inside")
    c = thing("ca.list", "owncert", "inside.home")
    pick(c, "Use it for a site", "?inside")
    before = sh("openssl x509 -noout -serial -in /etc/jpp/ca/issued/inside.home.crt")
    pick(c, "Make a new one with this name", *["?A website"], *[""] * 2)
    assert sh("openssl x509 -noout -serial -in /etc/jpp/ca/issued/inside.home.crt") != before
    pick(c, "Get it as a file", "/tmp/certs")
    pick(c, "Delete it")
    has(do("show my own certificates").text, "hasn't signed anything")
    do("sites.remove", "inside")
    from jpp import safe
    word = "soup window green tractor"
    sh(f"rm -f {safe.FILE}*")
    do("make a safe for passwords", word, word)
    do("put a password in the safe", word, "router", "admin", "Rout-Word-1", "")
    s = thing("safe.list", "secret", "router", word, mode="do")
    has(pick(s, "Show or copy it", word).text, "Rout-Word-1")
    pick(s, "Change it", word, "root", "Rout-Word-2", "")
    has(pick(s, "Show or copy it", word).text, "Rout-Word-2", "root")
    pick(s, "Throw it out", word)
    sh(f"rm -f {safe.FILE}*")


@test()
def upkeep_things():
    from areas_keep import some_files
    if works("sysctl -w vm.swappiness=60"):
        t = thing("kernel.settings", "tunable", "vm.swappiness", own=False)
        lacks(t, "Take it back")
        pick(t, "Change it", "12")
        t = thing("kernel.settings", "tunable", "vm.swappiness", own=True)
        pick(t, "Take it back")
        sh("rm -f /etc/sysctl.d/*jpp*; sysctl -w vm.swappiness=60")
    sh("rm -rf /etc/logrotate.d/jpp-* /srv/growing; mkdir -p /srv/growing; echo x > /srv/growing/app.log")
    do("rotate /srv/growing/app.log", "Every day", "3", "")
    r = thing("logrot.list", "logrule", None, mine=True)
    pick(r, "Cut it now")
    pick(r, "Change it", "Every week", "5", "")
    pick(r, "No longer cut it")
    assert not glob.glob("/etc/logrotate.d/jpp-*")
    lacks(thing("logrot.list", "logrule", None, mine=False), "No longer")
    sh("systemctl disable -q --now jpp-onfile-spot.path; rm -rf /etc/systemd/system/jpp-onfile-*; systemctl daemon-reload; echo > /srv/growing/spot", ok=False)
    do("run a job when a file changes", "/srv/growing/spot", "When it changes", "true", "spot", "root")
    pick(thing("onfile.list", "onfile", "spot"), "Remove it")
    has(do("show jobs that wait for a file").text, "None yet")
    # an encrypted backup
    sh("systemctl disable -q --now jpp-vault-mone.timer; rm -rf /etc/jpp/encrypted-backups /var/backups/encrypted /srv/papers", ok=False)
    some_files("/srv/papers")
    do("encrypted backup of /srv/papers", "A folder here", "/var/backups/encrypted", "mone", "Every day", "02:15", "14", "Backup-Word-9", "No, wait")
    v = thing("vault.list", "vault", "mone")
    pick(v, "Run it now")
    pick(v, "What is saved")
    pick(v, "Bring files back", "?MB", "/srv/papers/big", "Next to it")
    pick(v, "Check it", "Quick")
    has(pick(v, "Its password").text, "Backup-Word-9")
    pick(v, "Stop it", "Delete it for good")
    has(do("show encrypted backups").text, "No encrypted backup yet")


@test("aa-status")
def on_a_whole_machine():
    """Kernel, modules, disks, countries: only a whole machine has them."""
    sh("rm -f /tmp/mhush-header-*.img", ok=False)
    t = thing("kernel.list", "kernel", None, running=True)
    lacks(t, "Remove it")
    sh("modprobe dummy")
    m = thing("modules.list", "module", "dummy")
    pick(m, "Unload it")
    pick(m, "Never load it")
    assert not works("modprobe dummy")
    pick(m, "Never load it")
    a = thing("armor.list", "armor", None)
    pick(a, "What was refused")
    # an encrypted disk
    safety.crypt_away("mhush")
    sh("rm -rf /mhush")
    do("encrypt a disk", "A part of this disk", "0.1", "/mhush", "Disk-Word-77", "Disk-Word-77", "Only when I type")
    e = thing("crypt.list", "locked", "mhush", open=True)
    pick(e, "Save its start", "/tmp")
    pick(e, "Lock it")
    e = thing("crypt.list", "locked", "mhush", open=False)
    pick(e, "Open it at every start", "Disk-Word-77")
    pick(e, "Open it", "Disk-Word-77")
    e = thing("crypt.list", "locked", "mhush", open=True)
    pick(e, "Only open it by hand")
    pick(e, "Change its password", "Disk-Word-77", "Disk-Word-78", "Disk-Word-78")
    pick(e, "Erase it")
    # joined disks
    a, b, c = disks(3)
    do("make a raid 1", f"{a} {b}", "/msafe")
    r = thing("raid.list", "raid", None)
    until_works("! grep -q resync /proc/mdstat", 90)
    pick(r, "Check it")
    until_works("! grep -q check /proc/mdstat", 90)
    pick(r, "Replace or add a disk", a, f"?{c}")
    until_works("! grep -q recovery /proc/mdstat", 90)
    pick(r, "Take it apart")
    do("make a volume group", f"{a} {b}", "mstore")
    g = thing("lvm.list", "volgroup", "mstore")
    pick(g, "Make a volume in it", "mvol", "0.1", "/mvol")
    v = thing("lvm.list", "lvolume", "mstore/mvol")
    pick(v, "Make it bigger", "0.05")
    pick(v, "Remove it")
    pick(g, "Add a disk to it", c)
    pick(g, "Remove it")
    sh("modprobe -r scsi_debug", ok=False)


@test("modprobe")
def a_pool():
    a = disks(1)[0]
    do("make a btrfs disk", a, "/mtank")
    sh("echo one > /mtank/one")
    p = thing("pool.list", "pool", "mtank")
    pick(p, "Take a snapshot", "s1")
    sh("rm /mtank/one")
    pick(p, "Bring files back", "?s1", "one")
    eq(read_text("/mtank/one"), "one\n")
    pick(p, "Look for broken data")
    pick(p, "Snapshots by themselves", "?Every day", "", "")
    pick(p, "Snapshots by themselves")
    pick(p, "Remove it")
    sh("modprobe -r scsi_debug", ok=False)


_ = undo, re
