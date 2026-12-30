"""The newer jobs of Security, for real: encrypted disks, viruses, changed files, own certificates, the safe, what goes out, countries and locks."""
import glob
import os
import re

from really import do, eq, has, read_text, sh, test, undo, until_works, works, write_text


def tar_pit(folder):
    """Files that can be compared afterwards."""
    sh(f"cp -a /etc/skel /etc/hostname /etc/passwd {folder}/")


# ---------- encrypted disks ----------

def crypt_away(*names):
    for n in names:
        sh(f"umount /dev/mapper/{n}; cryptsetup close {n}; sed -i '/^{n} /d' /etc/crypttab; sed -i '/mapper.{n} /d' /etc/fstab; rm -rf /etc/jpp/keys/{n}.key /srv/encrypted/{n}.img; systemctl daemon-reload", ok=False)


def disks(n, size=300):
    """Disks that only live in memory, but look like real ones."""
    if not works("modinfo scsi_debug"):
        return []
    sh("udevadm settle; for i in 1 2 3 4 5; do modprobe -r scsi_debug && break; sleep 1; done", ok=False)
    sh(f"modprobe scsi_debug add_host={n} per_host_store=1 dev_size_mb={size}; udevadm settle; sleep 1")
    return re.findall(r"(?m)^(sd\w+)", sh("lsblk -dno NAME,MODEL | grep scsi_debug"))[:n]


@test("apt:cryptsetup")
def encrypt_a_part_of_the_disk():
    if not works("modprobe dm-crypt && dmsetup targets | grep -q crypt"):
        print("   (this kernel can't encrypt)")
        return
    crypt_away("hush")
    sh("rm -rf /hush")
    do("encrypt a disk", "A part of this disk", "0.1", "/hush", "Disk-Word-77", "Disk-Word-77", "By itself")
    eq(sh("findmnt -no SOURCE,FSTYPE /hush"), "/dev/mapper/hush ext4")
    tar_pit("/hush")
    assert not works("grep -c root:x:0 /srv/encrypted/hush.img"), "it can be read on the disk"
    eq(sh("stat -c %a /etc/jpp/keys/hush.key"), "600")
    ui = do("show encrypted disks")
    has(ui.text, "hush", "open", "/hush", "opens by itself")
    # like at a start
    sh("umount /hush; systemctl daemon-reload; systemctl stop systemd-cryptsetup@hush 2>/dev/null; cryptsetup status hush >/dev/null 2>&1 && cryptsetup close hush; systemctl start systemd-cryptsetup@hush.service && mount /hush")
    eq(sh("cat /hush/hostname"), sh("cat /etc/hostname"))
    sh("cd /hush && (setsid sleep 60 >/dev/null 2>&1 &)")
    has(do("lock an encrypted disk", "?hush", fails=True).text, "sleep still uses /hush")
    sh("pkill -x sleep", ok=False)
    until_works("! pgrep -x sleep", 5)
    do("lock an encrypted disk", "?hush")
    assert not os.path.exists("/dev/mapper/hush") and not os.path.exists("/hush/hostname")
    has(do("show encrypted disks").text, "LOCKED")
    has(do("open an encrypted disk", "?hush", "wrong-word", fails=True).text, "That isn't the password")
    do("open an encrypted disk", "?hush", "Disk-Word-77")
    eq(sh("cat /hush/hostname"), sh("cat /etc/hostname"))
    has(do("change the password of an encrypted disk", "?hush", "wrong-word", "Other-Word-88", "Other-Word-88", fails=True).text, "That isn't the password")
    do("change the password of an encrypted disk", "?hush", "Disk-Word-77", "Other-Word-88", "Other-Word-88")
    dev = "/srv/encrypted/hush.img"
    assert works(f"printf Other-Word-88 | cryptsetup open --test-passphrase --key-file - {dev}") and not works(f"printf Disk-Word-77 | cryptsetup open --test-passphrase --key-file - {dev}")
    sh("mkdir -p /tmp/heads; rm -f /tmp/heads/*")
    do("save the start of an encrypted disk", "?hush", "/tmp/heads")
    assert works("cryptsetup isLuks /tmp/heads/*.img")
    # by hand from now on, and back
    do("open an encrypted disk at every start", "?hush")
    assert not os.path.exists("/etc/jpp/keys/hush.key") and "none luks,noauto" in read_text("/etc/crypttab")
    has(sh("cryptsetup luksDump " + dev), "0: luks2")
    assert not re.search(r"(?m)^\s+1: luks2", sh("cryptsetup luksDump " + dev)), "the key still opens it"
    do("open an encrypted disk at every start", "?hush", "Other-Word-88")
    sh("umount /hush; systemctl stop systemd-cryptsetup@hush; cryptsetup status hush >/dev/null 2>&1 && cryptsetup close hush; systemctl daemon-reload; systemctl start systemd-cryptsetup@hush.service && mount /hush")
    eq(sh("cat /hush/hostname"), sh("cat /etc/hostname"))
    do("erase an encrypted disk", "?hush")
    assert not os.path.exists(dev) and "hush" not in read_text("/etc/crypttab") + read_text("/etc/fstab")
    has(do("show encrypted disks").text, "No encrypted disk yet")


@test("apt:cryptsetup")
def encrypt_a_whole_disk():
    got = disks(1)
    if not got or not works("dmsetup targets | grep -q crypt || modprobe dm-crypt"):
        print("   (no disk to try it on)")
        return
    crypt_away("vault1")
    sh("rm -rf /vault1")
    do("encrypt a disk", got[0], "/vault1", "", "Only when I type")
    has(sh("findmnt -no SOURCE /vault1"), "/dev/mapper/vault1")
    has(read_text("/etc/crypttab"), "vault1 UUID=", "none luks,noauto")
    tar_pit("/vault1")
    do("lock an encrypted disk", "?vault1")
    eq(sh(f"lsblk -no FSTYPE /dev/{got[0]}"), "crypto_LUKS")
    do("erase an encrypted disk", "?vault1")
    eq(sh(f"lsblk -no FSTYPE /dev/{got[0]}"), "")
    sh("modprobe -r scsi_debug", ok=False)


# ---------- viruses ----------

@test("apt:clamav")
def look_for_viruses():
    sh("DEBIAN_FRONTEND=noninteractive apt-get install -y -q clamav >/dev/null 2>&1; systemctl disable --now clamav-freshclam", ok=False)
    sh("systemctl disable --now jpp-viruses.timer; rm -rf /var/lib/clamav/* /srv/dirty /var/lib/jpp/quarantine /var/lib/jpp/viruses.json; mkdir -p /srv/dirty/deep", ok=False)
    if not glob.glob("/var/lib/clamav/*"):
        has(do("scan /srv/dirty for viruses", fails=True).text, "list of known viruses")
    write_text("/srv/dirty/deep/bad one.txt", "this plays the virus in the test\n")
    write_text("/srv/dirty/good.txt", "all fine\n")
    sh("sigtool --md5 '/srv/dirty/deep/bad one.txt' | sed 's/:[^:]*$/:Jpp.Test/' > /var/lib/clamav/jpp.hdb; chmod 644 /var/lib/clamav/jpp.hdb; chmod 640 '/srv/dirty/deep/bad one.txt'")
    ui = do("scan /srv/dirty for viruses")
    has(ui.text, "/srv/dirty/deep/bad one.txt", "Jpp.Test", "2 files checked")
    do("lock a virus away", "?bad one")
    assert not os.path.exists("/srv/dirty/deep/bad one.txt")
    has(do("scan /srv/dirty for viruses").text, "No virus")
    undo()
    eq(sh("stat -c %a '/srv/dirty/deep/bad one.txt'"), "640")
    do("scan /srv/dirty for viruses")
    do("lock a virus away", "?bad one")
    do("files that are locked away", "?bad one", "Put it back")
    eq(read_text("/srv/dirty/deep/bad one.txt"), "this plays the virus in the test\n")
    do("scan /srv/dirty for viruses")
    do("lock a virus away", "?bad one")
    do("show the quarantine", "?bad one", "Delete it for good")
    has(do("show the quarantine", fails=True).text, "Nothing is locked away")
    write_text("/srv/dirty/again.txt", "this plays the virus in the test\n")
    do("look for viruses every night", "/srv/dirty", "02:30")
    sh("systemctl start jpp-viruses.service")
    has(sh("journalctl -u jpp-viruses -n 30 -o cat --no-pager"), "1 with a virus")
    do("lock a virus away", "?again.txt")
    do("look for viruses every night")
    assert not works("systemctl is-active -q jpp-viruses.timer")
    sh("rm -rf /srv/dirty")


@test("apt:chkrootkit")
def look_for_rootkits():
    ui = do("look for rootkits")
    has(ui.text, "Hidden programs")
    assert "INFECTED" not in ui.text, ui.text


@test()
def alarm_for_files():
    sh("systemctl disable -q --now jpp-filewatch.timer; rm -rf /srv/watched /var/lib/jpp/filewatch.json /etc/jpp/filewatch.json; mkdir -p /srv/watched; echo a > /srv/watched/a; echo b > /srv/watched/b; echo c > /srv/watched/c", ok=False)
    has(do("which important files changed").text, "doesn't watch the files yet")
    do("alarm when important files change", "/srv/watched /etc /usr/bin")
    eq(sh("stat -c %a /var/lib/jpp/filewatch.json"), "600")
    has(do("which important files changed").text, "No important file changed")
    sh("echo changed > /srv/watched/a; rm /srv/watched/b; chmod 777 /srv/watched/c; echo new > /srv/watched/d")
    ui = do("which important files changed")
    has(ui.text, "/srv/watched/a", "was changed", "is gone", "has other rights: 644 became 777", "is new")
    # an update of Debian isn't an alarm
    sh("apt-get install -y -q --reinstall bc >/dev/null 2>&1 || apt-get install -y -q bc >/dev/null 2>&1; touch /usr/bin/bc")
    has(do("which important files changed").text, "/srv/watched/d")
    assert "/usr/bin/bc" not in do("which important files changed").text
    do("the changed files are right")
    has(do("which important files changed").text, "No important file changed")
    undo()
    has(do("which important files changed").text, "/srv/watched/a")
    do("alarm when important files change")
    assert not works("systemctl is-active -q jpp-filewatch.timer")


# ---------- own certificates ----------

@test(["nginx", "openssl", "curl"])
def own_certificates():
    sh("rm -rf /etc/jpp/ca /usr/local/share/ca-certificates/jpp-* /etc/ssl/jpp /tmp/certs; update-ca-certificates --fresh >/dev/null; rm -f /etc/nginx/sites-*/inside /etc/nginx/sites-*/inside.conf; rm -rf /var/www/inside; mkdir -p /tmp/certs", ok=False)
    has(do("show my own certificates", fails=True).text, "authority")
    do("make a certificate authority", "Test authority")
    ip = sh("hostname -I").split()[0]
    do("sign a certificate", "A website", f"nas.home inside.home {ip}", "90")
    ui = do("show my own certificates")
    has(ui.text, "Test authority", "nas.home", "inside.home", ip, "days left")
    do("sites.add", "inside", "inside.home", "/var/www/inside")
    has(do("sign a certificate", "A website", "other.home", "90").text, "It is ready")
    has(do("use my certificate for a site", "other.home", "inside", fails=True).text, "isn't for inside.home")
    do("use my certificate for a site", "nas.home", "inside")
    out = sh("curl -sS -o /dev/null -w '%{http_code}' --resolve inside.home:443:127.0.0.1 https://inside.home/", ok=False)
    assert out in ("200", "403", "404"), out                       # curl trusts it, because this server trusts the authority
    do("get the file of my authority", "The authority itself", "/tmp/certs")
    has(sh("openssl x509 -noout -subject -in /tmp/certs/authority.crt"), "Test authority")
    do("make a client certificate", "A person", "olga", "", "Olga-Cert-77", "Olga-Cert-77")
    do("get a certificate as a file", "olga", "/tmp/certs")
    assert works("openssl pkcs12 -in /tmp/certs/olga.p12 -passin pass:Olga-Cert-77 -nokeys -clcerts | openssl verify -CAfile /tmp/certs/authority.crt")
    eq(sh("stat -c %a /tmp/certs/olga.p12"), "600")
    # trust, and no longer trust
    sh("openssl req -x509 -newkey rsa:2048 -nodes -keyout /tmp/certs/far.key -out /tmp/certs/far.crt -days 30 -subj '/CN=Far Company CA' -addext basicConstraints=critical,CA:TRUE 2>/dev/null")
    has(do("trust a certificate authority", "/etc/hostname", fails=True).text, "")
    do("trust a certificate authority", "/tmp/certs/far.crt")
    assert works("openssl verify /tmp/certs/far.crt")
    do("which authorities are trusted", "Far Company")
    assert not works("openssl verify /tmp/certs/far.crt")
    undo()
    assert works("openssl verify /tmp/certs/far.crt")
    do("which authorities are trusted", "Far Company")
    do("delete an own certificate", "other.home")
    assert "other.home" not in do("show my own certificates").text
    do("sites.remove", "inside")


# ---------- the safe ----------

@test("apt:gpg")
def a_safe_for_passwords():
    from jpp import safe
    sh(f"rm -f {safe.FILE}*")
    has(do("what is in the safe", fails=True).text, "You have no safe yet")
    word = "soup window green tractor"
    do("make a safe for passwords", "short", word, "other words entirely", word, fails=True)
    eq(sh(f"stat -c %a {safe.FILE}"), "600")
    has(do("put a password in the safe", "wrong words here", fails=True).text, "")
    do("put a password in the safe", word, "router", "admin", "Rout-Word-1", "http://10.0.0.1")
    ui = do("put a password in the safe", word, "bank", "", "", "")
    made = re.search(r"new password for bank:\s+(\S+)", ui.text).group(1)
    assert "Rout-Word-1" not in sh(f"strings {safe.FILE}; cat {os.path.expanduser('~')}/.local/share/jpp/history* /var/lib/jpp/* 2>/dev/null", ok=False)
    has(do("what is in the safe", word).text, "router", "admin", "bank")
    has(do("get a password out of the safe", word, "router").text, "Rout-Word-1", "http://10.0.0.1")
    has(do("get a password out of the safe", word, "bank").text, made)
    has(sh(f"gpg --batch --pinentry-mode loopback --passphrase '{word}' -d {safe.FILE} 2>/dev/null"), "Rout-Word-1")
    do("throw a password out of the safe", word, "bank")
    assert "bank" not in do("what is in the safe", word).text
    undo()
    has(do("what is in the safe", word).text, "bank")
    new = "four other words now"
    do("new password for the safe", word, new, new)
    has(do("what is in the safe", word, fails=True).text, "isn't the password")
    has(do("get a password out of the safe", new, "router").text, "Rout-Word-1")
    sh("rm -rf /tmp/safes; mkdir /tmp/safes")
    do("copy the safe to another place", "/tmp/safes")
    assert glob.glob("/tmp/safes/safe-*.gpg")
    sh(f"rm -f {safe.FILE}*")


# ---------- what goes out, and countries ----------

@test("ufw")
def what_goes_out():
    sh("ufw --force reset >/dev/null; ufw allow 22/tcp; ufw --force enable; rm -f /etc/ufw/*.rules.2*")
    try:
        ip = sh("getent ahostsv4 deb.debian.org | head -1").split()[0]
        web, odd = f"curl -s -m 5 -o /dev/null http://{ip}/", "timeout 4 bash -c '</dev/tcp/127.0.0.1/22'"
        assert works(web) and works(odd)
        has(do("what may go out").text, "Everything may go out")
        do("fwout.rule", "Block it", "website", ip)
        assert not works(web)
        has(do("show outgoing firewall rules").text, "is blocked", ip)
        assert ip not in do("show the firewall").text or "going out" in do("show the firewall").text
        undo()
        assert works(web)
        do("only let out what is needed", "?Only what is needed", "It doesn't")
        has(do("what may go out").text, "Only what is in this list may go out", "names (DNS)", "logging in to other servers")
        assert works(web), "websites must still work"
        rules = sh("ufw status verbose")
        has(rules, "deny (outgoing)")
        do("fwout.rule", "Allow it", "9100", "10.9.0.0/16")
        has(sh("ufw status"), "10.9.0.0/16 9100/tcp")
        do("remove an outgoing rule", "9100")
        assert "9100" not in sh("ufw status")
        do("let everything out again", "?Everything")
        has(sh("ufw status verbose"), "allow (outgoing)")
    finally:
        sh("ufw default allow outgoing; ufw --force reset >/dev/null; rm -f /etc/ufw/*.rules.2*")


@test(["openssl", "ip"])
def block_countries():
    """Germany is 192.0.2.0/24 here, and France 198.51.100.0/24: the lists come from a server of our own."""
    sh("systemctl disable -q --now jpp-countries jpp-countries-lists.timer; nft delete table inet jpp_countries; rm -rf /etc/jpp/countries /tmp/land; pkill -f [/]tmp/land.py; "
       "ip netns del far1; ip netns del far2; ip link del cc1; ip link del cc2", ok=False)
    sh("mkdir -p /tmp/land/ipblocks/data/aggregated /tmp/land/ipv6/ipaddresses/data/aggregated; cd /tmp/land; echo 192.0.2.0/24 > ipblocks/data/aggregated/de-aggregated.zone; echo 198.51.100.0/24 > ipblocks/data/aggregated/fr-aggregated.zone; "
       "echo 2001:db8:1::/48 > ipv6/ipaddresses/data/aggregated/de-aggregated.zone; echo 2001:db8:2::/48 > ipv6/ipaddresses/data/aggregated/fr-aggregated.zone; "
       "openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 3 -subj /CN=www.ipdeny.com -addext subjectAltName=DNS:www.ipdeny.com 2>/dev/null; cp cert.pem /usr/local/share/ca-certificates/jpp-land.crt; update-ca-certificates >/dev/null")
    write_text("/tmp/land.py", "import http.server, ssl, os\nos.chdir('/tmp/land')\ns = http.server.ThreadingHTTPServer(('127.0.0.1', 443), http.server.SimpleHTTPRequestHandler)\nc = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain('cert.pem', 'key.pem')\ns.socket = c.wrap_socket(s.socket, server_side=True)\ns.serve_forever()\n")
    nginx = works("systemctl is-active -q nginx")
    sh("systemctl stop nginx apache2; cp /etc/hosts /tmp/hosts.was; grep -q ipdeny /etc/hosts || echo '127.0.0.1 www.ipdeny.com' >> /etc/hosts; (setsid python3 /tmp/land.py >/dev/null 2>&1 &); sleep 1", ok=False)
    for n, net in (("1", "192.0.2"), ("2", "198.51.100")):
        sh(f"ip netns add far{n} && ip link add cc{n} type veth peer name c0 netns far{n} && ip addr add {net}.1/24 dev cc{n} && ip link set cc{n} up && ip netns exec far{n} ip addr add {net}.2/24 dev c0 && ip netns exec far{n} ip link set c0 up")
    de, fr = "ip netns exec far1 ping -c 1 -W 2 192.0.2.1", "ip netns exec far2 ping -c 1 -W 2 198.51.100.1"
    try:
        until_works(de, 10)
        assert works(de) and works(fr)
        has(do("which countries are blocked").text, "No country is blocked")
        do("block visitors from germany")
        assert not works(de) and works(fr)
        has(do("which countries are blocked").text, "Germany", "don't get in")
        assert not re.search(r"\b0 tries", do("which countries are blocked").text)
        do("block a country", "atlantis", "france", fails=True)
        assert not works(de) and not works(fr)
        sh("systemctl restart jpp-countries")
        assert not works(de)
        do("unblock a country", "France")
        assert not works(de) and works(fr)
        write_text("/tmp/land/ipblocks/data/aggregated/de-aggregated.zone", "203.0.113.0/24\n")
        do("update the lists of countries")
        assert works(de), "the new list says that it isn't Germany any more"
        write_text("/tmp/land/ipblocks/data/aggregated/de-aggregated.zone", "192.0.2.0/24\n")
        do("only allow visitors from germany")
        assert works(de) and not works(fr) and works("curl -s -m 5 -o /dev/null http://deb.debian.org/"), "this server must still get out"
        undo()
        do("let a country in again", "?Germany")
        assert works(de) and works(fr) and not works("nft list table inet jpp_countries")
    finally:
        sh("pkill -f [/]tmp/land.py; cat /tmp/hosts.was > /etc/hosts; rm -f /usr/local/share/ca-certificates/jpp-land.crt; update-ca-certificates --fresh >/dev/null; systemctl disable -q --now jpp-countries jpp-countries-lists.timer; nft delete table inet jpp_countries; ip netns del far1; ip netns del far2", ok=False)
        if nginx:
            sh("systemctl start nginx")


# ---------- locks ----------

@test("aa-status")
def locked_in_programs():
    if not works("aa-enabled"):
        print("   (AppArmor isn't on here)")
        return
    write_text("/etc/apparmor.d/opt.jpp-try", "abi <abi/4.0>,\ninclude <tunables/global>\nprofile jpp-try /opt/jpp-try {\n  include <abstractions/base>\n  include <abstractions/bash>\n  /opt/jpp-try r,\n  /bin/bash ix,\n  /usr/bin/bash ix,\n  /usr/bin/cat ix,\n}\n")
    sh("cp /usr/bin/cat /opt/jpp-try && sed -i 's/abi 4.0/&/' /etc/apparmor.d/opt.jpp-try; sed -i 's|/opt/jpp-try r,|/opt/jpp-try mr,|' /etc/apparmor.d/opt.jpp-try; apparmor_parser -r /etc/apparmor.d/opt.jpp-try")
    has(do("show apparmor").text, "jpp-try")
    assert not works("/opt/jpp-try /etc/shadow")
    has(do("what did apparmor refuse").text, "jpp-try", "/etc/shadow")
    do("lock a program in with apparmor", "jpp-try", "Only write down")
    assert works("/opt/jpp-try /etc/shadow")
    do("armor.mode", "jpp-try", "Locked in")
    assert not works("/opt/jpp-try /etc/shadow")
    do("turn off apparmor for a program", "jpp-try", "Not locked in at all")
    assert works("/opt/jpp-try /etc/shadow")
    undo()
    assert not works("/opt/jpp-try /etc/shadow")
    sh("apparmor_parser -R /etc/apparmor.d/opt.jpp-try; rm -f /etc/apparmor.d/opt.jpp-try /opt/jpp-try")


@test("modprobe")
def usb_devices():
    has(do("show usb devices").text, "USB")
    ui = do("which usb devices work", "No sticks")
    has(read_text("/etc/modprobe.d/jpp-usb.conf"), "usb-storage")
    assert not works("modprobe usb-storage"), ui.text
    undo()
    assert not os.path.exists("/etc/modprobe.d/jpp-usb.conf")
