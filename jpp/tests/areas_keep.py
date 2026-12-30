"""The newer jobs of Upkeep, for real: the kernel, joined disks, encrypted backups, the battery, logs, limits and jobs that wait for a file."""
import glob
import json
import os
import re

from areas_safety import disks
from really import do, eq, has, read_text, sh, test, undo, until_works, works, write_text


def tree(folder):
    return sh(f"cd {folder} && find . -type f | sort | xargs md5sum")


def some_files(folder):
    sh(f"mkdir -p {folder}/docs && cp /etc/passwd {folder}/docs/people && head -c 3000000 /dev/urandom > {folder}/big && cp -r /etc/apt {folder}/")
    return tree(folder)


# ---------- the kernel ----------

@test("sysctl")
def kernel_settings():
    sh("rm -f /etc/sysctl.d/*jpp*")
    if not works("sysctl -w vm.swappiness=60"):
        print("   (the kernel's settings can't be changed here)")
        return
    has(do("show kernel settings").text, "vm.swappiness", "60", "Often changed")
    do("change swappiness", "?vm.swappiness", "10")
    eq(sh("sysctl -n vm.swappiness"), "10")
    has(sh("cat /etc/sysctl.d/*jpp*"), "vm.swappiness = 10")
    has(do("show kernel settings").text, "Set in j++")
    has(do("change a kernel setting", "Another one", "no.such.thing", "net.ipv4.tcp_syncookies", "2", fails=True).text, "The kernel has no setting called")
    has(do("change a kernel setting", "vm.swappiness", "many", fails=True).text, "The kernel doesn't take many")
    eq(sh("sysctl -n vm.swappiness"), "10")
    do("take a kernel setting back", "vm.swappiness")
    assert "swappiness" not in sh("cat /etc/sysctl.d/*jpp*")
    undo()
    has(sh("cat /etc/sysctl.d/*jpp*"), "vm.swappiness = 10")
    sh("rm -f /etc/sysctl.d/*jpp*; sysctl -w vm.swappiness=60; sysctl -w net.ipv4.tcp_syncookies=1")


@test("modprobe")
def kernel_modules():
    if not works("modinfo dummy"):
        print("   (this kernel has no modules of its own here)")
        return
    sh("modprobe -r dummy; rm -f /etc/modules-load.d/jpp* /etc/modprobe.d/jpp-block.conf", ok=False)
    has(do("load a kernel module", "no_such_module", "dummy", "Now, and at every start", fails=True).text, "This kernel has no module")
    assert works("lsmod | grep -q ^dummy") and works("grep -qx dummy /etc/modules-load.d/*")
    has(do("show kernel modules").text, "dummy", "always loaded")
    do("unload a kernel module", "dummy")
    assert not works("lsmod | grep -q ^dummy") and not works("grep -qx dummy /etc/modules-load.d/*")
    do("never load a kernel module", "dummy")
    assert not works("modprobe dummy")
    has(do("show kernel modules").text, "Never loaded: dummy")
    do("never load a kernel module", "dummy")
    assert works("modprobe dummy")
    sh("modprobe -r dummy", ok=False)


@test("update-grub")
def kernels():
    ui = do("show kernels")
    now = os.uname().release
    has(ui.text, now, "running now")
    if len(sh("dpkg-query -W -f '${db:Status-Abbrev}${Package}\\n' 'linux-image-[0-9]*' | grep -c ^ii").split()) and sh("ls /boot/vmlinuz-* | wc -l") == "1":
        do("install another kernel", "For virtual machines")
    both = [os.path.basename(f)[8:] for f in glob.glob("/boot/vmlinuz-*")]
    eq(len(both), 2)
    other = next(v for v in both if v != now)
    do("choose the kernel", other)
    default = sh(". /etc/default/grub; for f in /etc/default/grub.d/*.cfg; do . $f; done; echo $GRUB_DEFAULT")
    has(default, other)
    has(read_text("/boot/grub/grub.cfg"), default.split(">")[1])
    has(do("show kernels").text, "starts next time")
    has(do("remove old kernels", fails=True).text, "There is no kernel to remove")
    do("choose the kernel", "Always the newest one")
    assert not glob.glob("/etc/default/grub.d/jpp-kernel.cfg")
    do("choose the kernel", now)
    do("remove old kernels", other)
    assert not os.path.exists(f"/boot/vmlinuz-{other}") and works(f"grep -q {now} /boot/grub/grub.cfg")
    do("choose the kernel", "?Always the newest one")


@test()
def keyboard():
    write_text("/etc/default/keyboard", 'XKBMODEL="pc105"\nXKBLAYOUT="us"\nXKBVARIANT=""\nXKBOPTIONS=""\nBACKSPACE="guess"\n')
    do("german keyboard")
    has(read_text("/etc/default/keyboard"), 'XKBLAYOUT="de"')
    undo()
    has(read_text("/etc/default/keyboard"), 'XKBLAYOUT="us"')
    has(do("show the graphics card").text, "raphics card")
    has(do("install a graphics driver").text, "no driver is needed")


# ---------- joined disks ----------

@test("apt:mdadm")
def raid():
    got = disks(4)
    if not got or not works("modprobe raid1 && modprobe raid456"):
        print("   (no disks to try it on)")
        return
    sh("umount /safe1; sed -i '/ .safe1 /d' /etc/fstab; rm -rf /safe1; systemctl daemon-reload", ok=False)
    a, b, c, d = got
    has(do("show the raid").text, "No RAID yet")
    has(do("make a raid 1", f"{a}", f"{a} {b}", "/safe1", fails=True).text, "At least 2")
    has(sh("findmnt -no SOURCE,FSTYPE /safe1"), "/dev/md", "ext4")
    was = some_files("/safe1")
    has(do("show the raid").text, "RAID 1", a, b, "/safe1")
    until_works("! grep -q resync /proc/mdstat", 60)
    has(do("raid status").text, "fine")
    do("check a raid", "?md")
    until_works("! grep -q check /proc/mdstat", 60)
    # one breaks
    md = re.search(r"(md\d+) :", read_text("/proc/mdstat")).group(1)
    sh(f"mdadm /dev/{md} --fail /dev/{a}")
    has(do("is the raid ok").text, "1 DISK MISSING", f"{a} (BROKEN)")
    from jpp import power
    has(str(power.troubles()), f"The RAID {md} has lost a disk")
    do("replace a broken disk", "?md", f"?{a}", f"?{c}")
    until_works("! grep -q recovery /proc/mdstat", 90)
    has(do("raid status").text, "fine", c)
    assert a not in do("raid status").text
    eq(tree("/safe1"), was)
    # a good one goes, for a new one
    do("replace a disk of a raid", "?md", b, f"?{d}")
    until_works("! grep -q recovery /proc/mdstat", 90)
    until_works(f"! grep -q {b} /proc/mdstat", 20)                 # the RAID has let go of the old one, and it is free again
    has(do("raid status").text, "fine", c, d)
    eq(tree("/safe1"), was)
    # like at a start
    sh(f"umount /safe1; mdadm --stop /dev/{md}; mdadm --assemble --scan; udevadm settle; mount /safe1")
    eq(tree("/safe1"), was)
    do("take a raid apart", "?md")
    assert not works("findmnt /safe1") and "/safe1" not in read_text("/etc/fstab") and "md" not in re.sub(r"Personalities.*|unused.*", "", read_text("/proc/mdstat"))
    do("make a raid 5", f"{a} {b} {c}", "/safe1")
    has(do("show the raid").text, "RAID 5")
    until_works("! grep -qE 'recovery|resync' /proc/mdstat", 120)
    do("take a raid apart", "?md")
    sh("modprobe -r scsi_debug", ok=False)


@test("apt:lvm2")
def volume_groups():
    got = disks(3)
    if not got or not works("modprobe dm-mod"):
        print("   (no disks to try it on)")
        return
    sh("umount /vol1; sed -i '/ .vol1 /d' /etc/fstab; rm -rf /vol1; systemctl daemon-reload", ok=False)
    a, b, c = got
    has(do("show volume groups").text, "o volume group")
    do("make a volume group", f"{a} {b}", "store")
    do("make a volume in store", "vol1", "0.2", "/vol1")
    has(sh("findmnt -no SOURCE,FSTYPE /vol1"), "store-vol1", "ext4")
    was = some_files("/vol1")
    has(do("show volume groups").text, "store", "2 disks", "vol1", "/vol1")
    before = int(sh("df -B1 --output=size /vol1 | tail -1"))
    do("make a volume bigger", "?vol1", "all")
    assert int(sh("df -B1 --output=size /vol1 | tail -1")) > before * 2
    eq(tree("/vol1"), was)
    has(do("make a volume bigger", "?vol1", fails=True).text, "has no free room")
    do("add a disk to a volume group", "?store", c)
    do("make a volume bigger", "?vol1", "0.1")
    has(do("show volume groups").text, "3 disks")
    eq(tree("/vol1"), was)
    do("remove a volume or a group", "?The volume vol1")
    assert "/vol1" not in read_text("/etc/fstab") and not works("findmnt /vol1")
    do("remove a volume group", "?store")
    has(do("show volume groups").text, "o volume group")
    eq(sh("wipefs " + " ".join(f"/dev/{x}" for x in got)), "")
    sh("modprobe -r scsi_debug", ok=False)


def on_a_pool(folder, name):
    was = some_files(folder)
    do("snapshot of a pool", f"?{name}", "first")
    sh(f"rm -rf {folder}/docs; echo x > {folder}/big; echo new > {folder}/new")
    do("bring files back from a pool snapshot", f"?{name}", "?first", "docs/people")
    assert os.path.exists(f"{folder}/docs/people")
    do("bring files back from a pool snapshot", f"?{name}", "?first", "nothing/there", "big", fails=True)
    eq(read_text(f"{folder}/before-first/big"), "x\n")
    undo()
    eq(read_text(f"{folder}/big"), "x\n")
    do("bring files back from a pool snapshot", f"?{name}", "?first", ".")
    eq(sh(f"cd {folder} && find . -type f -not -path './.snapshots/*' | sort | xargs md5sum"), was)
    do("check a pool", f"?{name}")
    do("take snapshots of a pool every day", f"?{name}", "?Every day", "", "2")
    for n in range(3):
        sh(f"systemctl start jpp-snap-{name}.service")
        sh("sleep 61" if n < 2 else "true")
    eq(len(re.findall(r"auto-", sh(f"ls {folder}/.snapshots 2>/dev/null || zfs list -t snapshot -H -o name"))), 2)
    do("take snapshots of a pool every day", f"?{name}")
    assert not works(f"systemctl is-active -q jpp-snap-{name}.timer")
    has(do("show btrfs disks").text, name, folder, "fine")


@test("apt:btrfs-progs")
def btrfs_disk():
    got = disks(2, 400)
    if not got or not works("modprobe btrfs"):
        print("   (no disks to try it on)")
        return
    sh("umount /tank1; sed -i '/ .tank1 /d' /etc/fstab; rm -rf /tank1; systemctl daemon-reload", ok=False)
    do("make a btrfs disk", " ".join(got), "Mirror", "/tank1")
    has(sh("btrfs filesystem df /tank1"), "Data, RAID1")
    on_a_pool("/tank1", "tank1")
    sh("umount /tank1; mount /tank1")
    do("remove a pool", "?tank1")
    assert "/tank1" not in read_text("/etc/fstab") and not works("findmnt /tank1")
    sh("modprobe -r scsi_debug", ok=False)


@test("zfs")
def zfs_pool():
    got = disks(3, 400)
    if not got:
        return
    sh("rm -rf /tank2", ok=False)
    do("make a zfs pool", " ".join(got), "RAID-Z ", "/tank2")
    has(sh("zpool status"), "raidz1")
    on_a_pool("/tank2", "tank2")
    sh("zpool export tank2; zpool import tank2")
    do("destroy a zfs pool", "?tank2")
    assert not works("zpool list tank2")
    sh("modprobe -r scsi_debug", ok=False)


# ---------- encrypted backups ----------

def a_vault(where, name, password):
    """Make it, change files, run it again, bring things back."""
    sh("rm -rf /srv/papers")
    was = some_files("/srv/papers")
    ui = do("encrypted backup of /srv/papers", *where, name, "Every day", "02:15", "14", password, "Yes, now")
    has(do("show encrypted backups").text, name, "fine")
    if not password:
        password = re.search(rf"password of the backup {name}:\s+(\S+)", ui.text).group(1)
    has(do("password of an encrypted backup", f"?{name}").text, password)
    sh("echo changed > /srv/papers/docs/people; rm /srv/papers/big")
    do("run an encrypted backup now", f"?{name}")
    eq(len(re.findall(r"(?m)^\s*20\d\d-\d\d-\d\d \d\d:\d\d", do("what does the encrypted backup have", f"?{name}").text)), 2)
    # the file from the first one
    has(do("bring back files from an encrypted backup", f"?{name}", " MB", "/srv/papers/nothing", "/srv/papers/big", "Back in its place", fails=True).text, "isn't in this backup")
    eq(sh("cd /srv/papers && md5sum ./big"), next(ln for ln in was.splitlines() if ln.endswith("./big")))
    undo()
    assert not os.path.exists("/srv/papers/big")
    do("bring back files from an encrypted backup", f"?{name}", " MB", "/srv/papers", "Back in its place")
    eq(tree("/srv/papers"), was)
    ui = do("bring back files from an encrypted backup", f"?{name}", " KB", "/srv/papers/docs/people", "Next to it")
    to = re.search(r"It is in (/var/restored/\S+?/srv/papers/docs/people)", ui.text).group(1)
    eq(read_text(to), "changed\n")
    has(do("check an encrypted backup", f"?{name}", "Read all of it").text, "is fine")
    return password


@test("apt:restic")
def encrypted_backup_here():
    sh("systemctl disable -q --now jpp-vault-one.timer jpp-vault-two.timer; rm -rf /etc/jpp/encrypted-backups /var/lib/jpp/encrypted-backups /var/backups/encrypted /srv/papers /var/restored", ok=False)
    has(do("show encrypted backups").text, "No encrypted backup yet")
    word = a_vault(["A folder here", "/var/backups/encrypted"], "one", "")
    repo = json.loads(read_text("/etc/jpp/encrypted-backups/one.json"))["repo"]
    assert not works(f"grep -rl root:x:0 {repo}") and not works("grep -r 'password' /var/lib/jpp/encrypted-backups")
    eq(sh("stat -c %a /etc/jpp/encrypted-backups/one.pass"), "600")
    # it goes wrong, and says so
    sh(f"mv {repo} {repo}.away")
    do("run an encrypted backup now", "?one", fails=True)
    has(do("show encrypted backups").text, "FAILED", "There is no backup at that place")
    sh(f"mv {repo}.away {repo}")
    # everything important, with the databases
    do("make an encrypted backup", "Everything important", "A folder here", "/var/backups/encrypted", "two", "Every week", "?Sunday", "", "7", "Backup-Word-9", "Yes, now")
    has(sh("restic -r /var/backups/encrypted/$(hostname)-two --password-command 'echo Backup-Word-9' ls latest | head -50"), "/etc")
    do("stop an encrypted backup", "two", "Delete it for good")
    assert not glob.glob("/var/backups/encrypted/*-two") and os.path.isdir(repo)
    do("stop an encrypted backup", "?one", "Keep it")
    # an old server: only the place and the password are left
    has(do("use the encrypted backup of an old server", repo, "wrong-word", "", fails=True).text, "The password doesn't fit")
    do("use the encrypted backup of an old server", repo, word, "")
    do("bring back files from an encrypted backup", "?old", " KB", "/srv/papers/docs/people", "Next to it")
    do("stop an encrypted backup", "?old")
    assert os.path.isdir(repo)
    sh("rm -rf /var/backups/encrypted /srv/papers /var/restored /etc/jpp/encrypted-backups")


@test("apt:restic")
def encrypted_backup_away():
    from areas_monitor import PEER as peer, peer as a_server
    sh("systemctl disable -q --now jpp-vault-far.timer jpp-vault-high.timer; rm -rf /etc/jpp/encrypted-backups /var/lib/jpp/encrypted-backups /srv/papers", ok=False)
    if peer:
        a_server()
        sh(f"ssh -o BatchMode=yes root@{peer} rm -rf /root/encrypted-backups")
        a_vault(["Another server", "?Another server", peer, "root", "22", "encrypted-backups"], "far", "Backup-Word-9")
        has(sh(f"ssh -o BatchMode=yes root@{peer} ls encrypted-backups"), "-far")
    else:
        print("   (no other server for it)")
    if not works("command -v rclone"):
        sh("DEBIAN_FRONTEND=noninteractive apt-get install -yq --no-install-recommends rclone >/dev/null 2>&1")
    sh("systemctl stop davserver; systemctl reset-failed davserver; rm -rf /srv/dav; mkdir -p /srv/dav", ok=False)
    sh("systemd-run -q --unit=davserver rclone serve webdav /srv/dav --addr 127.0.0.1:8733 --user anita --pass Soup-1234; sleep 1")
    if works("test -e /etc/jpp/rclone.conf"):
        sh("rm /etc/jpp/rclone.conf")
    do("cloud.add", "Nextcloud, or another", "store", "http://127.0.0.1:8733", "anita", "Soup-1234")
    a_vault(["The cloud: store", "backups"], "high", "")
    assert not works("grep -rl root:x:0 /srv/dav") and glob.glob("/srv/dav/**/config", recursive=True)
    for n in ("far", "high"):
        sh(f"systemctl disable -q --now jpp-vault-{n}.timer", ok=False)
    sh("systemctl stop davserver; rm -rf /etc/jpp/encrypted-backups /srv/papers /srv/dav", ok=False)


# ---------- temperature and the battery ----------

@test("apt:nut-server")
def the_battery():
    """A battery that only exists in a file, at a server that shares it: this same one, under another address."""
    sh("DEBIAN_FRONTEND=noninteractive apt-get install -yq --no-install-recommends nut-server >/dev/null 2>&1")
    has(do("show the temperature").text, "It can't feel the temperature" if works("systemd-detect-virt -q") and not glob.glob("/sys/class/hwmon/hwmon*/temp*_input") else "")
    sh("systemctl disable -q --now nut-monitor nut-server nut-driver.target; rm -rf /tmp/nut; mkdir -p /tmp/nut", ok=False)
    write_text("/tmp/nut/battery.dev", "ups.status: OL CHRG\nbattery.charge: 83\nbattery.runtime: 1500\nups.load: 21\nups.mfr: Test\nups.model: Battery 9\n")
    sh("cp -a /etc/nut /tmp/nut/was; printf 'MODE=netserver\\n' > /etc/nut/nut.conf; printf '[ups]\\n  driver = dummy-ups\\n  port = /tmp/nut/battery.dev\\n  mode = dummy-loop\\n' > /etc/nut/ups.conf; printf 'LISTEN 0.0.0.0 3493\\n' > /etc/nut/upsd.conf; "
       "printf '[monuser]\\n  password = secret\\n  upsmon secondary\\n' > /etc/nut/upsd.users; chown root:nut /etc/nut/*; chmod 644 /tmp/nut/battery.dev; chmod 755 /tmp/nut; systemctl daemon-reload; systemctl restart nut-driver-enumerator; sleep 2; systemctl restart nut-server; systemctl start nut-driver.target", ok=False)
    until_works("upsc ups@127.0.0.1 ups.status 2>/dev/null | grep -q OL", 40)
    try:
        has(do("show the ups").text, "No battery (UPS) is set up")
        has(do("use the ups of my nas", "At another server", "127.0.0.1", "wrong", "monuser", "secret", fails=True).text, "There is no battery wrong")
        do("use the ups of my nas", "At another server", "127.0.0.1", "ups", "monuser", "secret")
        has(do("show the ups").text, "power is there", "charging", "83%", "about 25 minutes", "Battery 9")
        until_works("systemctl is-active -q nut-monitor", 10)
        has(do("is the server ready for a power cut", "Is everything ready").text, "Ready for a power cut?", "yes")
        from jpp import power
        assert "power" not in power.troubles()
        write_text("/tmp/nut/battery.dev", read_text("/tmp/nut/battery.dev").replace("OL CHRG", "OB DISCHRG"))
        until_works("upsc ups@127.0.0.1 ups.status 2>/dev/null | grep -q OB", 40)
        has(do("ups status").text, "NO POWER")
        has(str(power.troubles()), "There is no power")
        do("stop using the ups")
        has(do("show the ups").text, "No battery (UPS) is set up")
    finally:
        sh("systemctl disable -q --now nut-monitor nut-server nut-driver.target; pkill -x dummy-ups; cp -a /tmp/nut/was/. /etc/nut/; rm -f /etc/nut/upsmon.conf.off", ok=False)


# ---------- logs, limits, and jobs that wait for a file ----------

@test("apt:logrotate")
def logs_are_cut():
    sh("rm -rf /etc/logrotate.d/jpp-* /srv/growing; mkdir -p /srv/growing; yes 'a line of the log' | head -100000 > /srv/growing/app.log")
    has(do("how are logs cut").text, "every")
    has(do("rotate /srv/growing/*.log", "Every day", "3", "5").text, "is cut every day")
    has(do("log rotation").text, "/srv/growing/*.log", "every day or at 5M", "keeps 3")
    for n in range(5):
        sh(f"echo round {n} >> /srv/growing/app.log")
        do("cut a log now", "?growing")
    names = sorted(os.listdir("/srv/growing"))
    eq(names, ["app.log", "app.log.1", "app.log.2.gz", "app.log.3.gz"])
    has(read_text("/srv/growing/app.log.1"), "round 4")
    do("change how a log is cut", "?growing", "Every week", "9", "")
    has(do("log rotation").text, "every week", "keeps 9")
    has(read_text(glob.glob("/etc/logrotate.d/jpp-*")[0]), "copytruncate", "compress")
    assert works("logrotate -d /etc/logrotate.conf")
    do("cut a log that grows", "/srv/growing/*.log", "/srv/growing/app.log.1", "Every month", "", "", fails=True)
    do("no longer cut a log", "?growing-app")
    undo()
    for f in glob.glob("/etc/logrotate.d/jpp-*"):
        os.remove(f)
    # one that came with a program
    name = next(n for n in ("apt", "dpkg", "nginx") if os.path.exists(f"/etc/logrotate.d/{n}"))
    was = read_text(f"/etc/logrotate.d/{name}")
    do("change how a log is cut", f"?{name}", "Every year", "2", "")
    has(read_text(f"/etc/logrotate.d/{name}"), "yearly", "rotate 2", "missingok")
    assert works("logrotate -d /etc/logrotate.conf")
    undo()
    eq(read_text(f"/etc/logrotate.d/{name}"), was)


@test()
def limit_a_service():
    write_text("/etc/systemd/system/eater.service", "[Service]\nExecStart=/bin/sh -c 'while :; do :; done'\n")
    sh("rm -rf /etc/systemd/system.control/eater.service.d; systemctl daemon-reload; systemctl restart eater")
    has(do("limit the memory of service eater", "5", "200", "30", fails=True).text, "at least 10")
    eq(sh("systemctl show -P MemoryMax eater"), "200000000" if sh("systemctl show -P MemoryMax eater") == "200000000" else str(200 * 1024 * 1024))
    clock = "awk '{print $14 + $15}' /proc/$(systemctl show -P MainPID eater)/stat"
    a = int(sh(clock))
    sh("sleep 5")
    used = (int(sh(clock)) - a) / 500
    assert used < 0.45, f"it uses {used:.0%} of a core"
    undo()
    eq(sh("systemctl show -P MemoryMax,CPUQuotaPerSecUSec eater").split(), ["infinity", "infinity"])
    do("limit the processor of service eater", "", "50")
    sh("systemctl daemon-reload; systemctl restart eater")
    eq(sh("systemctl show -P CPUQuotaPerSecUSec eater"), "500ms")
    has(do("limits for a service", "eater", "", "50").text, "Nothing to change")
    sh("systemctl stop eater; rm -rf /etc/systemd/system/eater.service /etc/systemd/system.control/eater.service.d; systemctl daemon-reload")


@test()
def when_a_file_changes():
    sh("systemctl disable -q --now jpp-onfile-menu.path jpp-onfile-inbox.path; rm -rf /etc/systemd/system/jpp-onfile-* /srv/spot /srv/inbox /tmp/seen; systemctl daemon-reload; mkdir -p /srv/spot /srv/inbox; echo a > /srv/spot/menu.txt; chmod 777 /srv/inbox", ok=False)
    has(do("show jobs that wait for a file").text, "None yet")
    do("run a job when a file changes", "/srv/spot/menu.txt", "When it changes", 'date >> /tmp/seen; echo "$1" >> /tmp/seen', "menu", "root")
    has(do("show jobs that wait for a file").text, "menu", "/srv/spot/menu.txt", "never ran")
    sh("echo b >> /srv/spot/menu.txt")
    until_works("grep -q /srv/spot/menu.txt /tmp/seen", 10)
    has(do("show jobs that wait for a file").text, "worked")
    do("run something when a file arrives", "/srv/inbox", "When something is in a folder", 'for f in "$1"/*; do mv "$f" /srv/spot/; done', "", "root")
    write_text("/srv/inbox/letter one.txt", "hello\n")
    until_works("test -e '/srv/spot/letter one.txt' && ! ls /srv/inbox | grep .", 10)
    sh("sleep 1; touch /srv/inbox/two")
    until_works("test -e /srv/spot/two", 10)
    has(do("run a job when a file changes", "/srv/spot/menu.txt", "When it changes", "true", "menu", "menu2", "root", fails=True).text, "There's already one called menu")
    do("remove a job that waits for a file", "menu2")
    do("remove a job that waits for a file", "?menu")
    sh("rm -f /tmp/seen; echo c >> /srv/spot/menu.txt; sleep 2")
    assert not os.path.exists("/tmp/seen")
    undo()
    sh("echo d >> /srv/spot/menu.txt")
    until_works("test -e /tmp/seen", 10)
    do("remove a job that waits for a file", "menu")
    do("remove a job that waits for a file", "?inbox")
    has(do("show jobs that wait for a file").text, "None yet")
    sh("rm -rf /srv/spot /srv/inbox")


# ---------- a copy of the whole server ----------

@test("update-grub")
def the_whole_server():
    sh("systemctl disable -q --now jpp-whole.timer; rm -rf /var/backups/whole /etc/rear/local.conf", ok=False)
    has(do("bring back the whole server").text, "rear recover")
    has(do("copy the whole server again now").text, "isn't set up yet")
    do("copy the whole server", "/var/backups/whole", "Everything", "1")
    has(do("show the copies of the whole server").text, ".iso", "/var/backups/whole")
    first = glob.glob("/var/backups/whole/*.iso")
    eq(len(first), 1)
    assert os.path.getsize(first[0]) > 3e8 and not os.path.exists("/etc/cron.d/rear")
    do("copy the whole server every week", "?Every week", "Monday", "")
    assert works("systemctl is-active -q jpp-whole.timer")
    do("copy the whole server by itself")
    assert not works("systemctl is-active -q jpp-whole.timer")
