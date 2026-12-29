"""Really does the jobs of every area on a real machine, checks with plain Linux that they
happened, undoes them, and checks again.

ONLY for a throwaway test machine with systemd: it adds people, firewall rules, databases...
Needs root.    sudo JPP_BREAK_THIS_MACHINE=yes python3 areas_test.py [part of a test's name ...]
"""
import base64
import glob
import json
import os
import pwd
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import traceback

if os.environ.get("JPP_BREAK_THIS_MACHINE") != "yes" or os.geteuid() != 0:
    sys.exit(__doc__)

os.umask(0o022)

from robot import Robot  # noqa: E402  (first: it finds j++)
from jpp import backup, history, match, system  # noqa: E402

TESTS = []
SERVICE = "nginx" if shutil.which("nginx") else "sleeper"           # a service that may be restarted: see main()


def test(needs=()):
    """A test. needs: programs that must be there, or "apt:zip" when apt must be able to install zip. Else it is skipped."""
    def keep(fn):
        TESTS.append((fn, [needs] if isinstance(needs, str) else list(needs)))
        return fn
    return keep


def sh(cmd, ok=True, data=None):
    p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, input=data)
    if ok and p.returncode:
        raise AssertionError(f"{cmd}: {p.returncode} {p.stdout}{p.stderr}")
    return (p.stdout + p.stderr).strip()


def works(cmd):
    return subprocess.run(["bash", "-c", cmd], capture_output=True).returncode == 0


def do(what, *answers, fails=False, no=False):
    """Type a sentence, or start a job by its id, and give these answers. "-" presses Esc."""
    ui = Robot("do", [None if a == "-" else a for a in answers])
    if no:
        ui.yes = False
    before = len(history.load())
    if re.fullmatch(r"[a-z]+\.[a-z]+", what):
        ui.run_action(what)
    else:
        found, _ = match.match(what)
        assert found and match.sure(found), f"{what!r}: j++ isn't sure: {[r[:2] for r in found[:3]]}"
        ui.typed = what
        target, said = match.names_in(what, found[0][1])
        ui.run_action(found[0][1], target, said)
    text = "\n".join(ui.log)
    assert not ui.crash, f"{what}: {ui.crash}\n{text}"
    ui.maybe()
    assert not ui.answers, f"{what}: not asked for {ui.answers}\n{text}"
    if not fails:
        assert not re.search(r"(?m)^(fail |say BAD )", text), f"{what}:\n{text}"
    ui.text, ui.made = text, len(history.load()) - before
    if os.environ.get("JPP_COVER"):                  # which jobs were really done, and which only opened
        with open(os.environ["JPP_COVER"], "a") as f:
            f.write(f"{what if re.fullmatch(r'[a-z]+[.][a-z]+', what) else found[0][1]} {'changed' if ui.made > 0 else 'looked'}\n")
    return ui


def undo():
    ui = do("history.undo")
    assert "Undone" in ui.text, ui.text
    return ui


def until_works(cmd, seconds=30):
    """A slow machine needs a moment."""
    end = time.time() + seconds
    while not works(cmd) and time.time() < end:
        time.sleep(0.3)


def eq(a, b, note=""):
    assert a == b, f"{note} {a!r} != {b!r}"


def has(text, *parts):
    for p in parts:
        assert p in text, f"{p!r} isn't in: {text[-3000:]}"


def read_text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def write_text(path, text):
    with open(path, "w") as f:
        f.write(text)


def person(name, admin=False):
    if not works(f"id {name}"):
        sh(f"useradd -m -s /bin/bash {name} && echo '{name}:Old-Word-7' | chpasswd")
    if admin:
        sh(f"usermod -aG sudo {name}")


def gone(*names):
    for n in names:
        sh(f"pkill -KILL -u {n}; smbpasswd -x {n}; userdel -rf {n}", ok=False)


def shadow(name):
    return sh(f"getent shadow {name}").split(":")


# ---------- users ----------

@test()
def add_a_person():
    ui = do("add user berta", "Berta Test", "No extra group", "", "choose their own")
    has(ui.text, "Login name: berta", "Full name: Berta Test", "Group: No extra group", "Password: j++ makes a strong one")
    eq(pwd.getpwnam("berta").pw_gecos, "Berta Test")
    eq(shadow("berta")[2], "0")
    word = re.search(r"\w{6}-\w{6}-\w{6}", ui.pages[-1][1] if ui.pages else ui.text)
    assert word, ui.text
    assert word.group() not in json.dumps(history.load()), "the password is in the history"
    undo()
    assert not works("id berta") and not os.path.exists("/home/berta")


@test()
def add_an_admin_with_own_password():
    ui = do("users.add", "carl", "", "sudo", "Long-Enough-1", "Long-Enough-1")
    assert "Long-Enough-1" not in json.dumps(history.load())
    has(sh("id carl"), "sudo")
    del ui
    do("take admin rights from carl")
    assert "sudo" not in sh("id carl")
    undo()
    has(sh("id carl"), "sudo")
    undo()                                     # and the person
    assert not works("id carl")


@test()
def lock_and_unlock_a_person():
    person("dora")
    do("lock dora")
    eq(shadow("dora")[7], "1")
    undo()
    eq(shadow("dora")[7], "")
    do("lock dora")
    do("unlock dora")
    eq(shadow("dora")[7], "")


@test()
def remove_a_person_and_keep_the_password():
    person("emil")
    old = shadow("emil")[1]
    do("remove user emil", "Pack them")
    assert not works("id emil") and not os.path.exists("/home/emil")
    undo()
    eq(shadow("emil")[1], old)
    assert os.path.exists("/home/emil/.bashrc")
    eq(sh("stat -c %U /home/emil/.bashrc"), "emil")
    gone("emil")


@test()
def rename_and_expire_a_person():
    person("fritz")
    do("rename user fritz to franz")
    eq(pwd.getpwnam("franz").pw_dir, "/home/franz") if os.path.isdir("/home/franz") else None
    assert not works("id fritz")
    undo()
    assert works("id fritz") and not works("id franz")
    do("users.expire", "fritz", "31 jan 2030")
    eq(shadow("fritz")[7], str(int(time.mktime((2030, 1, 31, 12, 0, 0, 0, 0, 0)) // 86400)))
    undo()
    eq(shadow("fritz")[7], "")
    gone("fritz")


@test()
def the_last_admin_stays():
    admins = system.admins()
    person("gina", admin=True)
    for a in admins:
        sh(f"gpasswd -d {a} sudo")
    try:
        for ui in (do("take admin rights from gina", fails=True), do("lock gina", fails=True), do("remove user gina", "Keep them", fails=True)):
            has(ui.text, "last admin")
        has(sh("id gina"), "sudo")
        eq(shadow("gina")[7], "")
    finally:
        for a in admins:
            sh(f"usermod -aG sudo {a}")
        gone("gina")


@test()
def many_people_and_groups():
    do("users.many", "hans ines jan", "team")
    for n in ("hans", "ines", "jan"):
        has(sh(f"id {n}"), "team")
        eq(shadow(n)[2], "0")
    undo()
    assert not any(works(f"id {n}") for n in ("hans", "ines", "jan"))
    person("kai")
    do("create group night-shift", "kai")
    has(sh("id kai"), "night-shift")
    do("remove kai from night-shift")
    assert "night-shift" not in sh("id kai")
    do("add kai to group night-shift")
    has(sh("id kai"), "night-shift")
    do("delete group night-shift")
    assert "night-shift" not in sh("id kai")
    undo()
    has(sh("id kai"), "night-shift")
    sh("groupdel night-shift")
    gone("kai")


@test()
def one_admin_command():
    person("lena")
    do(f"let lena restart {SERVICE}", "Never ask")
    has(sh("sudo -l -U lena"), f"systemctl restart {SERVICE}")
    assert works(f"su lena -c 'sudo -n systemctl restart {SERVICE}'"), "lena can't"
    assert not works("su lena -c 'sudo -n systemctl restart ssh'"), "lena can do more"
    undo()
    assert not works(f"su lena -c 'sudo -n systemctl restart {SERVICE}'")
    gone("lena")


@test()
def passwords():
    person("mia")
    old = shadow("mia")[1]
    do("reset password of mia", "New-Word-88", "New-Word-88", "They keep")
    assert shadow("mia")[1] != old
    undo()
    eq(shadow("mia")[1], old)
    do("make mia change password")
    eq(shadow("mia")[2], "0")
    undo()
    assert shadow("mia")[2] != "0"
    do("pass.age", "mia", "60")
    eq(shadow("mia")[4], "60")
    undo()
    eq(shadow("mia")[4], "99999")
    gone("mia")


@test()
def lock_after_wrong_passwords():
    person("nina")
    before = {p: open(p).read() for p in glob.glob("/etc/pam.d/common-*") + ["/etc/security/faillock.conf"]}
    do("pass.tries", "Lock after", "3", "10")
    has(open("/etc/pam.d/common-auth").read(), "pam_faillock")
    login = "su visitor0 -c \"su nina -c 'echo in' <<<'{}'\""
    person("visitor0")
    has(sh(login.format("Old-Word-7"), ok=False), "in")
    for _ in range(3):
        assert "in" not in sh(login.format("wrong"), ok=False).splitlines()
    assert "in" not in sh(login.format("Old-Word-7"), ok=False).splitlines(), "nina isn't locked"
    # admins still get in, and root is never locked
    person("ada", admin=True)
    has(sh("su ada -c \"sudo -S -k id -u <<<Old-Word-7\"", ok=False), "0")
    ui = do("unlock nina")
    has(ui.text, "nina")
    has(sh(login.format("Old-Word-7"), ok=False), "in")
    undo_names = [history.load()[-1]["what"]]
    del undo_names
    do("pass.tries", "Turn it off")
    assert "pam_faillock" not in open("/etc/pam.d/common-auth").read()
    has(sh(login.format("Old-Word-7"), ok=False), "in")
    for p, t in before.items():
        if p.startswith("/etc/pam.d"):
            eq(open(p).read(), t, p)
    gone("nina", "visitor0", "ada")


@test("ssh-keygen")
def login_keys():
    gone("olaf")
    person("olaf")
    sh("rm -f /tmp/k1 /tmp/k1.pub; ssh-keygen -q -t ed25519 -N '' -C olaf@laptop -f /tmp/k1")
    do("add a key for olaf", "/tmp/k1.pub")
    has(open("/home/olaf/.ssh/authorized_keys").read(), "olaf@laptop")
    eq(sh("stat -c '%U %a' /home/olaf/.ssh /home/olaf/.ssh/authorized_keys"), "olaf 700\nolaf 600")
    assert works("ssh -i /tmp/k1 -o BatchMode=yes -o StrictHostKeyChecking=no olaf@127.0.0.1 true"), "the key doesn't work"
    has(do("show keys of olaf").text, "olaf@laptop")
    do("remove key of olaf", "?olaf@laptop")
    assert not works("ssh -i /tmp/k1 -o BatchMode=yes olaf@127.0.0.1 true")
    undo()
    assert works("ssh -i /tmp/k1 -o BatchMode=yes olaf@127.0.0.1 true")
    gone("olaf")


@test()
def roles():
    gone("paul")
    person("paul")

    def may(command):
        """With their own password, as sudo asks."""
        return works(f"echo Old-Word-7 | su paul -c \"sudo -S -k -p '' {command}\"")
    do("give paul the role operator")
    assert may(f"systemctl restart {SERVICE}"), "an operator can't restart a service"
    for bad in ("useradd evil", "cat /etc/shadow", f"systemctl edit {SERVICE}", f"systemctl restart {SERVICE} --root=/tmp", f"journalctl -u {SERVICE} --file=/etc/shadow", "journalctl --no-pager --cursor-file=/etc/evil", "journalctl --vacuum-size=1", "systemctl start systemd-poweroff",
                "systemctl stop ufw", "journalctl --cursor-fil=/etc/evil", "journalctl -D /tmp", "bash"):
        assert not may(bad), f"an operator can: {bad}"
    assert may(f"journalctl -q --no-pager -n 5 -u {SERVICE} --since=-1hour"), "an operator can't read logs"
    # j++ itself follows the role
    code = f"import sys; sys.path[:0] = ['/usr/lib/jpp', '/opt/jtests']; from robot import Robot; ui = Robot('do'); print(ui.role(), ui.allowed('systemctl restart {SERVICE}'), ui.allowed('useradd evil'))"
    has(sh(f"su paul -c \"python3 -c \\\"{code}\\\"\""), "operator (True")
    do("give paul the role viewer")
    assert not may(f"systemctl restart {SERVICE}")
    has(sh(f"su paul -c \"python3 -c \\\"{code}\\\"\""), "viewer (False")
    undo()
    assert may(f"systemctl restart {SERVICE}")
    do("roles.take", "paul")
    assert not may(f"systemctl restart {SERVICE}")
    gone("paul")


# ---------- files ----------

def fresh(path="/srv/t"):
    sh(f"rm -rf {path}; mkdir -p {path}")
    return path


def last_said(ui):
    return [ln for ln in ui.log if ln.startswith("say ")][-1]


@test()
def make_copy_move_rename_trash():
    d = fresh()
    do(f"create folder {d}/new")
    assert os.path.isdir(f"{d}/new")
    undo()
    assert not os.path.exists(f"{d}/new")
    sh(f"mkdir -p {d}/a/b {d}/there; echo one > {d}/a/x.txt; echo two > {d}/a/b/y.txt; chown -R daemon {d}/a")
    do(f"copy {d}/a to {d}/there")
    eq(sh(f"cat {d}/there/a/b/y.txt; stat -c %U {d}/there/a/x.txt"), "two\ndaemon")
    undo()
    assert not os.path.exists(f"{d}/there/a")
    do(f"move {d}/a to {d}/there")
    assert os.path.exists(f"{d}/there/a/x.txt") and not os.path.exists(f"{d}/a")
    undo()
    assert os.path.exists(f"{d}/a/x.txt")
    do(f"rename {d}/a to c")
    assert os.path.exists(f"{d}/c/x.txt") and not os.path.exists(f"{d}/a")
    undo()
    do(f"move {d}/a to trash")
    assert not os.path.exists(f"{d}/a")
    has(str(do("trash.restore", f"{d}/a").text), "back")
    assert os.path.exists(f"{d}/a/b/y.txt")
    do(f"move {d}/a to trash")
    do("trash.empty")
    undo_text = do("trash.list").text
    has(undo_text, "empty")


@test()
def edit_a_file_and_compare():
    d = fresh()
    sh(f"echo one > {d}/a; echo two > {d}/b; mkdir {d}/sub; echo 'find me here' > {d}/sub/long-name.txt")
    has(do(f"compare {d}/a and {d}/b").text, "one", "two")
    ui = do("find file long-name", "-")
    has(ui.text, "long-name.txt")
    has(do("files.text", "find me", d, "-").text, "long-name.txt")
    do("files.link", f"{d}/a", f"{d}/short")
    eq(os.readlink(f"{d}/short"), f"{d}/a")
    undo()
    assert not os.path.lexists(f"{d}/short")
    has(do(f"details of {d}/a").text, "root")
    has(do(f"how big is {d}", "-").text, "sub")


@test("apt:zip")
def pack_and_unpack():
    d = fresh()
    sh(f"mkdir -p '{d}/a dir'; echo hello > '{d}/a dir/x.txt'")
    for job, ending in (("zip.make", "zip"), ("zip.tar", "tar.gz")):
        do(job, f"{d}/a dir")
        assert os.path.exists(f"{d}/a dir.{ending}"), sh(f"ls {d}")
        has(do("zip.look", f"{d}/a dir.{ending}").text, "x.txt")
        ui = do("zip.extract", f"{d}/a dir.{ending}")
        found = glob.glob(f"{d}/*/**/x.txt", recursive=True)
        assert len(found) == 2, f"{found} {ui.text}"
        undo()
        eq(len(glob.glob(f"{d}/*/**/x.txt", recursive=True)), 1)
        undo()
        assert not os.path.exists(f"{d}/a dir.{ending}")


@test("apt:acl")
def rights_of_files():
    if not shutil.which("setfacl"):
        sh("apt-get install -y acl")
    d = fresh()
    person("rita")
    person("sven")
    sh(f"mkdir {d}/deep; echo secret > {d}/deep/f; chmod -R o-rwx {d}; ln -s /etc/hostname {d}/deep/link")
    before = sh(f"getfacl -R {d} 2>/dev/null; stat -c '%a %U %G %n' {d} {d}/deep {d}/deep/f")

    def can(name, mode="r", path=f"{d}/deep/f"):
        return works(f"su {name} -c 'test -{mode} {path}'")
    assert not can("rita")
    do(f"let rita read {d}")
    assert can("rita") and not can("rita", "w") and not can("sven")
    undo()
    assert not can("rita")
    eq(sh(f"getfacl -R {d} 2>/dev/null; stat -c '%a %U %G %n' {d} {d}/deep {d}/deep/f"), before)
    do(f"let rita edit {d}")
    assert can("rita", "w") and works(f"su rita -c 'echo x > {d}/deep/new'")
    assert not can("sven")
    has(do(f"who can open {d}").text, "rita")
    do(f"take away access of rita to {d}")
    assert not can("rita")
    do("perm.owner", d, "sven")
    eq(sh(f"stat -c %U {d}/deep/f; stat -L -c %U /etc/hostname"), "sven\nroot")
    undo()
    eq(sh(f"stat -c %U {d}/deep/f"), "root")
    sh(f"chmod -R 777 {d}")
    do(f"make {d} private")
    assert not can("rita") and not can("sven")
    undo()
    assert can("rita", "w")
    do(f"make {d} read only")
    assert not can("rita", "w") and can("rita")
    undo()
    sh(f"echo 'echo hi' > {d}/run.sh; chmod 644 {d}/run.sh")
    do(f"make {d}/run.sh executable")
    assert can("rita", "x", f"{d}/run.sh")
    gone("rita", "sven")


@test(["smbd", "smbclient"])
def share_a_folder():
    d = fresh("/srv/team")
    gone("tina")
    person("tina")
    sh(f"echo hi > {d}/f")
    ui = do(f"share folder {d}", "team", "Only the people", "tina", "", "Read and change", "Share-Word-9", "Share-Word-9")
    ls = "smbclient //127.0.0.1/team -U 'tina%{}' -c '{}'"
    has(sh(ls.format("Share-Word-9", "ls"), ok=False), " f ")
    assert not works(ls.format("wrong", "ls"))
    sh("echo up > /tmp/up.txt; cd /tmp && " + ls.format("Share-Word-9", "put up.txt"))
    assert os.path.exists(f"{d}/up.txt")
    has(do("shares.list", "-").text if "choose" in ui.text and False else do("shares.list").text, "team")
    do("shares.password", "tina", "Other-Word-9", "Other-Word-9")
    assert works(ls.format("Other-Word-9", "ls")) and not works(ls.format("Share-Word-9", "ls"))
    do("stop sharing team")
    assert not works(ls.format("Other-Word-9", "ls"))
    undo()
    assert works(ls.format("Other-Word-9", "ls"))
    sh("testparm -s >/dev/null")
    do("remove user tina", "Keep them")
    assert not works(ls.format("Other-Word-9", "ls"))
    undo()
    assert works(ls.format("Other-Word-9", "ls")), "the share password is lost"
    do("stop sharing team")
    gone("tina")


# ---------- databases ----------

def sql(engine, text, db="", user="", word=""):
    if engine == "MariaDB":
        return sh(f"mysql {f'-h 127.0.0.1 -u {user} -p{word}' if user else ''} -N -B {db}", data=text, ok=False)
    who = f"env PGPASSWORD={word} psql -h 127.0.0.1 -U {user}" if user else "cd /; su postgres -c"
    return sh(f"{who} -tA {db or 'postgres'}", data=text, ok=False) if user else sh(f"cd /; su postgres -c 'psql -tA {db}'", data=text, ok=False)


def one_engine(name):
    pick = ["?" + name]
    for d in ("shop1", "shop2"):
        if name == "MariaDB":
            sql(name, f"DROP DATABASE IF EXISTS {d}; DROP USER IF EXISTS shop1@localhost; DROP USER IF EXISTS reader1@localhost; DROP USER IF EXISTS reader2@localhost;")
        else:
            for line in (f"DROP DATABASE IF EXISTS {d};", "DROP ROLE IF EXISTS reader1;", "DROP ROLE IF EXISTS shop1;"):
                sql(name, line)
    ui = do("create database shop1", *pick, "A new user", "Data-Word-9", "Data-Word-9")
    has(sql(name, "CREATE TABLE t (id int, w varchar(20)); INSERT INTO t VALUES (1,'eins'),(2,'zwei'); SELECT count(*) FROM t;", "shop1", "shop1", "Data-Word-9"), "2")
    has(do("show my databases").text, "shop1")
    has(do("show tables in shop1", *pick).text, "t ")
    # export, delete, undo, restore
    sh("rm -f /root/shop1-*.sql.gz")
    do("export database shop1", *pick)
    has(sh("zcat /root/shop1-*.sql.gz"), "zwei")
    do("delete database shop1", *pick)
    assert "2" not in sql(name, "SELECT count(*) FROM t;", "shop1").splitlines()
    undo()
    eq(sql(name, "SELECT count(*) FROM t;", "shop1"), "2")
    # a copy, and a backup that brings back a lost row
    do("copy database shop1 to shop2", *pick)
    eq(sql(name, "SELECT count(*) FROM t;", "shop2"), "2")
    do("back up database shop1", *pick)
    sql(name, "DELETE FROM t WHERE id=2;", "shop1")
    body = "BEGIN RETURN 7; END" if name == "MariaDB" else "AS 'SELECT 7' LANGUAGE sql"
    sql(name, "CREATE TABLE later (id int PRIMARY KEY, up_ int); CREATE TABLE child (p int, FOREIGN KEY (p) REFERENCES later(id)); CREATE VIEW look AS SELECT * FROM later;", "shop1")
    has(sql(name, f"CREATE FUNCTION seven() RETURNS int {body};" if name != "MariaDB" else "CREATE FUNCTION seven() RETURNS int DETERMINISTIC RETURN 7;", "shop1") + "x", "x")
    if name != "MariaDB":
        sql(name, "CREATE SCHEMA extra; CREATE TABLE extra.e (a int); CREATE TYPE mood AS ENUM ('ok');", "shop1")
    ui = do("restore database shop1", *pick, "shop1")
    eq(sql(name, "SELECT count(*) FROM t;", "shop1"), "2", ui.text)
    for gone_ in ("later", "child", "look"):
        assert not sql(name, f"SELECT 5 FROM {gone_} UNION SELECT 5;", "shop1").strip() == "5", f"{gone_} is still there after a restore"
    undo()
    eq(sql(name, "SELECT count(*) FROM t;", "shop1"), "1")
    for back in ("later", "child", "look"):
        eq(sql(name, f"SELECT 5 FROM {back} UNION SELECT 5;", "shop1"), "5")
    eq(sql(name, "SELECT seven();", "shop1"), "7")
    if name != "MariaDB":
        eq(sql(name, "SELECT 'ok'::mood, count(*) FROM extra.e;", "shop1").replace("\t", "|"), "ok|0")
    sql(name, "DROP TABLE child; DROP VIEW look; DROP TABLE later;", "shop1")
    # the user still works after the restore, and more users
    has(sql(name, "SELECT 4000+242;", "shop1", "shop1", "Data-Word-9"), "4242")
    do("add database user reader1", *pick, "Read-Word-9", "Read-Word-9", "shop1", "Only read")
    eq(sql(name, "SELECT count(*) FROM t;", "shop1", "reader1", "Read-Word-9"), "1")
    has(sql(name, "DELETE FROM t;", "shop1", "reader1", "Read-Word-9").lower(), "denied")
    do("give reader1 access to database shop1", *pick, "Everything")
    assert "denied" not in sql(name, "INSERT INTO t VALUES (3,'drei');", "shop1", "reader1", "Read-Word-9").lower()
    do("reset database password of reader1", *pick, "Fresh-Word-9", "Fresh-Word-9")
    has(sql(name, "SELECT 4000+242;", "shop1", "reader1", "Fresh-Word-9"), "4242")
    assert "4242" not in sql(name, "SELECT 4000+242;", "shop1", "reader1", "Read-Word-9").splitlines()
    undo()
    has(sql(name, "SELECT 4000+242;", "shop1", "reader1", "Read-Word-9"), "4242")
    do("take away access of reader1 to database shop1", *pick)
    assert "2" not in sql(name, "SELECT count(*) FROM t;", "shop1", "reader1", "Read-Word-9").splitlines()
    do("delete database user reader1", *pick)
    assert "4242" not in sql(name, "SELECT 4000+242;", "shop1", "reader1", "Read-Word-9").splitlines()
    # settings
    do("db.limit", *pick, "77")
    time.sleep(1)
    has(sql(name, "SELECT @@max_connections;" if name == "MariaDB" else "SHOW max_connections;"), "77")
    undo()
    time.sleep(1)
    assert "77" not in sql(name, "SELECT @@max_connections;" if name == "MariaDB" else "SHOW max_connections;")
    do("db.remote", *pick, "Allow other", "10.9.8.0/24")
    has(sh("ss -ltn"), "0.0.0.0:3306" if name == "MariaDB" else "0.0.0.0:5432")
    undo()
    time.sleep(1)
    has(sh("ss -ltn"), "127.0.0.1:3306" if name == "MariaDB" else "127.0.0.1:5432")
    for job in ("db.status", "db.busy", "db.connected", "db.running", "db.slow", "db.big"):
        ui = Robot("look")
        ui.run_action(job)
        assert not ui.crash, ui.crash
    do("db.check", *pick)
    do("db.optimize", *pick)
    if name == "MariaDB":
        do("add database user reader2", *pick, "Read-Word-8", "Read-Word-8", "shop1", "Only read")
        do("delete database user reader2", *pick)
        assert "4242" not in sql(name, "SELECT 4000+242;", "shop1", "reader2", "Read-Word-8")
        undo()
        has(sql(name, "SELECT 4000+242;", "shop1", "reader2", "Read-Word-8"), "4242")
        do("delete database user reader2", *pick)
    do("db.slowlog", *pick)
    do("db.slowlog", *pick)
    for d in ("shop1", "shop2"):
        do(f"delete database {d}", *pick)
    assert "Data-Word-9" not in json.dumps(history.load())


@test("mysql")
def mariadb():
    one_engine("MariaDB")


@test("psql")
def postgresql():
    sh("rm -f /tmp/pg.sql; cd / && su postgres -c 'pg_dump postgres' > /tmp/pg.sql")
    if works("systemctl is-active mariadb"):
        sql("MariaDB", "CREATE DATABASE IF NOT EXISTS other1;")
        has(do("db.import", "/tmp/pg.sql", "MariaDB", fails=True).text, "comes from PostgreSQL")
        sql("MariaDB", "DROP DATABASE other1;")
    one_engine("PostgreSQL")


# ---------- websites ----------

def get(host, path="/", extra="", port=80):
    """(status code, body) as a visitor of that host sees it."""
    time.sleep(0.4)                      # nginx needs a moment to take new settings
    scheme = "https" if port in (443, 8443) else "http"
    out = sh(f"rm -f /tmp/body; curl -sk {extra} -o /tmp/body -w '%{{http_code}} %{{redirect_url}}' --resolve {host}:{port}:127.0.0.1 {scheme}://{host}:{port}{path}; echo; cat /tmp/body", ok=False)
    code, _, body = out.partition("\n")
    return code.strip(), body


def no_site(*names):
    for n in names:
        sh(f"rm -rf /etc/nginx/sites-*/{n} /etc/nginx/jpp/{n} /var/www/{n} /etc/nginx/conf.d/jpp-{n}*.conf /etc/nginx/conf.d/{n}*")
    sh("nginx -t && systemctl reset-failed nginx; systemctl restart nginx")


@test(["nginx", "curl"])
def a_website():
    no_site("shop", "shop-new", "second", "api")
    do("add site shop", "shop.test", "/var/www/shop")
    code, body = get("shop.test")
    eq(code, "200")
    has(body, "shop works")
    do("domains.add", "extra.test", "shop")
    has(get("extra.test")[1], "shop works")
    do("domains.remove", "shop", "extra.test")
    assert "shop works" not in get("extra.test")[1]
    undo()
    has(get("extra.test")[1], "shop works")
    # a password, and a page for while you work
    do("sites.protect", "shop", "kim", "Site-Word-9", "Site-Word-9")
    eq(get("shop.test")[0], "401")
    eq(get("shop.test", extra="-u kim:Site-Word-9")[0], "200")
    undo()
    eq(get("shop.test")[0], "200")
    do("sites.pause", "shop", "Back at noon")
    code, body = get("shop.test")
    eq(code, "503")
    has(body, "Back at noon")
    do("sites.pause", "shop")
    eq(get("shop.test")[0], "200")
    # copy, off and on, remove
    do("sites.copy", "shop", "second", "second.test", "/var/www/second")
    has(get("second.test")[1], "shop works")
    do("turn off site second")
    assert "shop works" not in get("second.test")[1]
    do("turn on site second")
    has(get("second.test")[1], "shop works")
    ui = do("remove site second")
    has(ui.text, "removed")
    assert not os.path.exists("/etc/nginx/sites-available/second")
    undo()
    has(get("second.test")[1], "shop works")
    # to an app
    sh("systemctl reset-failed t-app; systemd-run --unit=t-app --working-directory=/var/www/second python3 -m http.server 9191; sleep 1", ok=False)
    do("sites.proxy", "api.test", "9191")
    has(get("api.test")[1], "shop works")
    undo()
    assert "shop works" not in get("api.test")[1]
    sh("systemctl stop t-app", ok=False)
    # redirect
    do("domains.redirect", "old.test", "https://www.example.com")
    has(get("old.test")[0], "301 https://www.example.com/")
    undo()
    # logs
    get("shop.test", "/nothing-here")
    has(do("sitelogs.codes").text, "404")
    for job in ("sitelogs.top", "sitelogs.visitors", "sitelogs.days", "sitelogs.access"):
        has(do(job, "?shop").text, "page ")
    has(do("sitelogs.search", "nothing-here", "?shop").text, "nothing-here")
    no_site("shop", "second", "api")


@test(["nginx", "curl", "openssl"])
def https_for_a_website():
    no_site("safe")
    do("add site safe", "safe.test", "/var/www/safe")
    do("https.selfsigned", "safe")
    code, body = get("safe.test", port=443)
    eq(code, "200")
    has(body, "safe works")
    do("https.force", "?safe")
    has(get("safe.test")[0], "301 https://safe.test/")
    undo()
    eq(get("safe.test")[0], "200")
    undo()
    assert "safe works" not in get("safe.test", port=443)[1]
    # a certificate from a company, with a wrong and the right key
    sh("cd /tmp && openssl req -x509 -newkey rsa:2048 -nodes -keyout own.key -out own.crt -days 90 -subj /CN=safe.test -addext subjectAltName=DNS:safe.test 2>/dev/null && openssl genrsa -out other.key 2048 2>/dev/null")
    ui = do("https.own", "safe", "/tmp/own.crt", "/tmp/other.key", fails=True)
    assert "safe works" not in get("safe.test", port=443)[1], ui.text
    do("https.own", "safe", "/tmp/own.crt", "/tmp/own.key")
    has(get("safe.test", port=443)[1], "safe works")
    has(do("https.list").text, "safe")
    do("https.request", "safe.test", "My Company", "IN")
    no_site("safe")


@test("nginx")
def web_server_settings():
    for job, line in ((("web.upload", "250"), "client_max_body_size"), (("web.headers",), "X-Frame-Options"), (("web.version",), "server_tokens off")):
        do(*job)
        has(sh("nginx -T 2>/dev/null"), line)
        undo()
    broken = "/etc/nginx/conf.d/zz-broken.conf"
    open(broken, "w").write("serverr {\n")
    try:
        ui = do("add site bad1", "bad1.test", "/var/www/bad1", fails=True)
        has(ui.text, "zz-broken.conf")
        assert not os.path.exists("/etc/nginx/sites-available/bad1"), "a failed job left its files"
        eq(sh("systemctl is-active nginx"), "active")
    finally:
        os.unlink(broken)


# ---------- containers ----------

NAMED = "for i in nginx:latest registry:2; do docker image inspect $i >/dev/null 2>&1 || docker tag $(docker images -q ${i%:*} | head -1) $i; done"


def container_images():
    """Images for these tests, from files that were put here (there is no internet for them)."""
    if not works("docker image inspect localhost:5000/web:1"):
        assert os.path.exists("/root/images.tar"), "put nginx and registry in /root/images.tar"
        sh(f"docker load -i /root/images.tar; {NAMED}; docker rm -f registry; docker run -d --name registry -p 5000:5000 registry:2; sleep 2")
    sh("docker tag nginx:latest localhost:5000/web:1; docker push localhost:5000/web:1")         # also after an earlier run changed it


@test("docker")
def containers():
    container_images()
    sh("docker rm -f web1 web1-before-update; docker volume rm web1-data", ok=False)
    do("apps.new", "localhost:5000/web:1", "web1", "8088", "Only this server", "web1-data:/usr/share/nginx/html", "TZ=Asia/Kolkata WORD=geheim77")
    time.sleep(1)
    has(sh("curl -s http://127.0.0.1:8088"), "nginx")
    has(sh("docker exec web1 env"), "TZ=Asia/Kolkata", "WORD=geheim77")
    assert "geheim77" not in json.dumps(history.load())
    has(do("show my apps", "-").text, "web1")
    has(do("details of app web1").text, "8088")
    do("stop app web1")
    assert not works("curl -s http://127.0.0.1:8088")
    undo()
    time.sleep(1)
    assert works("curl -s http://127.0.0.1:8088")
    # its data: back up, change, restore, undo
    sh("docker exec web1 sh -c 'echo first > /usr/share/nginx/html/index.html'")
    do("volumes.backup", "web1-data")
    sh("docker exec web1 sh -c 'echo second > /usr/share/nginx/html/index.html'")
    do("volumes.restore", "web1-data", "?.tar.gz")
    time.sleep(1)
    eq(sh("curl -s http://127.0.0.1:8088"), "first")
    undo()
    time.sleep(1)
    eq(sh("curl -s http://127.0.0.1:8088"), "second")
    # files in and out
    sh("echo hello > /tmp/in.txt; rm -f /root/in.txt")
    do("apps.files", "?web1", "Into the app", "?web1", "/tmp/in.txt", "/tmp")
    eq(sh("docker exec web1 cat /tmp/in.txt"), "hello")
    # a new version: everything stays the same but the image
    before = json.loads(sh("docker inspect web1"))[0]
    sh("printf 'FROM localhost:5000/web:1\nLABEL v=2\n' > /tmp/Dockerfile && docker build -q -t localhost:5000/web:1 -f /tmp/Dockerfile /tmp && docker push -q localhost:5000/web:1")
    sh("docker rmi -f localhost:5000/web:1; docker tag nginx:latest localhost:5000/web:1", ok=False)
    do("update app web1")
    time.sleep(1)
    after = json.loads(sh("docker inspect web1"))[0]
    assert after["Image"] != before["Image"], "the image is the same"
    for k in ("Env", "Labels", "Cmd", "Entrypoint"):
        eq(set(after["Config"][k] or []) - {"v"}, set(before["Config"][k] or []), k)
    eq(after["HostConfig"]["PortBindings"], before["HostConfig"]["PortBindings"])
    eq(after["HostConfig"]["RestartPolicy"], before["HostConfig"]["RestartPolicy"])
    eq(sh("curl -s http://127.0.0.1:8088"), "second")
    undo()
    time.sleep(1)
    eq(json.loads(sh("docker inspect web1"))[0]["Image"], before["Image"])
    eq(sh("curl -s http://127.0.0.1:8088"), "second")
    # remove and undo
    do("remove app web1")
    assert not works("docker inspect web1")
    undo()
    time.sleep(1)
    eq(sh("curl -s http://127.0.0.1:8088"), "second")
    has(sh("docker exec web1 env"), "WORD=geheim77")
    do("apps.boot", "web1")
    do("appnet.add", "back", "web1")
    has(sh("docker network inspect back"), "web1")
    undo()
    for job in ("apps.use", "apps.space", "apps.events", "images.list", "volumes.list", "appnet.list", "apps.errors"):
        do(job, "?web1") if job != "volumes.list" else Robot("look").run_action(job)
    has(do("logs of app web1").text, "page ")
    do("remove app web1")
    assert not works("docker inspect web1-before-update"), "the version from before the update is still there"
    do("volumes.remove", "web1-data")
    assert not works("docker volume inspect web1-data")


@test("docker")
def app_groups():
    container_images()
    if not works("docker compose version"):
        return
    d = fresh("/srv/group")
    open(f"{d}/compose.yaml", "w").write("services:\n  one:\n    image: nginx:latest\n    ports: ['127.0.0.1:8099:80']\n")
    do("compose.up", "Another compose file", f"{d}/compose.yaml")
    time.sleep(1)
    has(sh("curl -s http://127.0.0.1:8099"), "nginx")
    has(do("compose.list").text, "group")
    has(do("compose.logs", "group").text, "page ")
    do("compose.down", "group")
    assert not works("curl -s http://127.0.0.1:8099")
    undo()
    time.sleep(1)
    assert works("curl -s http://127.0.0.1:8099")
    do("compose.down", "group")


# ---------- networking ----------

@test()
def names_and_hosts():
    old = open("/etc/hosts").read()
    sh("cp /etc/hosts /tmp/hosts.old")
    do("hosts.add", "nas.test", "10.1.2.3")
    has(sh("getent hosts nas.test"), "10.1.2.3")
    do("hosts.remove", "nas.test")
    time.sleep(2.5)                                    # systemd-resolved looks at the file every 2 seconds
    assert not works("getent hosts nas.test")
    undo()
    time.sleep(2.5)
    has(sh("getent hosts nas.test"), "10.1.2.3")
    undo()
    time.sleep(2.5)
    assert not works("getent hosts nas.test")
    del old
    if works("mountpoint -q /etc/hostname"):         # in a container the name can't change
        return
    name = sh("hostname")
    do("rename this server to renamed-box")
    eq(sh("hostname; cat /etc/hostname"), "renamed-box\nrenamed-box")
    has(sh("getent hosts renamed-box"), "127.0.1.1") if "127.0.1.1" in open("/etc/hosts").read() else None
    undo()
    eq(sh("hostname"), name)


@test()
def ports_in_use():
    open("/etc/systemd/system/t-port.service", "w").write("[Service]\nExecStart=/usr/bin/python3 -m http.server 9292\n")
    sh("systemctl daemon-reload; systemctl start t-port; sleep 1")
    has(do("what is using port 9292").text, "t-port")
    has(do("net.testport", "127.0.0.1", "9292").text, "open")
    do("net.freeport", "9292", "?Stop")
    assert not works("ss -ltn | grep -q :9292"), "still there"
    undo()
    time.sleep(1)
    assert works("ss -ltn | grep -q :9292")
    sh("systemctl stop t-port; rm /etc/systemd/system/t-port.service; systemctl daemon-reload", ok=False)
    p = subprocess.Popen(["python3", "-m", "http.server", "9293"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.7)
    do("free up port 9293", "?Stop")
    time.sleep(0.5)
    assert p.poll() is not None


# ---------- security ----------

@test("ufw")
def firewall():
    sh("ufw --force reset; ufw disable")
    try:
        do("fw.toggle", "?Turn it on", "?Only remote login")
        text = sh("ufw status")
        has(text, "active", "22")
        do("open port 8443", "?Everybody")
        has(sh("ufw status"), "8443")
        do("close port 8443")
        assert "8443" not in sh("ufw status")
        undo()
        has(sh("ufw status"), "8443")
        do("fw.open", "5432", "Only one address", "10.0.0.7")
        has(sh("ufw status"), "10.0.0.7")
        do("block 203.0.113.9")
        first = [ln for ln in sh("ufw status numbered").splitlines() if ln.startswith("[ 1]")][0]
        has(first, "203.0.113.9", "DENY")
        do("fw.delete", "203.0.113.9")
        assert "203.0.113.9" not in sh("ufw status")
        undo()
        first = [ln for ln in sh("ufw status numbered").splitlines() if ln.startswith("[ 1]")][0]
        has(first, "203.0.113.9")
        has(do("show firewall rules").text, "5432", "203.0.113.9")
        ui = do("close port 22", fails=True, no=True)
        has(sh("ufw status"), "22")
        do("turn off firewall")
        has(sh("ufw status"), "inactive")
        undo()
        has(sh("ufw status").splitlines()[0], "Status: active")
        del ui
    finally:
        sh("ufw --force reset; ufw disable")


def sshd(name):
    return next((ln.split(" ", 1)[1] for ln in sh("mkdir -p /run/sshd; sshd -T").splitlines() if ln.startswith(name + " ")), "")


@test("sshd")
def remote_login_settings():
    sh("rm -rf /etc/ssh/sshd_config.d/00-jpp.conf /etc/systemd/system/ssh.socket.d; systemctl daemon-reload; systemctl restart ssh.socket ssh", ok=False)
    person("ulla", admin=True)
    sh("rm -f /tmp/k2*; ssh-keygen -q -t ed25519 -N '' -f /tmp/k2; install -d -m 700 -o ulla -g ulla /home/ulla/.ssh; install -m 600 -o ulla -g ulla /tmp/k2.pub /home/ulla/.ssh/authorized_keys")
    before = sh("sshd -T")
    do("ssh.password")
    eq(sshd("passwordauthentication"), "no")
    undo()
    eq(sshd("passwordauthentication"), before.split("passwordauthentication ")[1].split()[0])
    do("ssh.root", "No")
    eq(sshd("permitrootlogin"), "no")
    undo()
    do("ssh.who", "Only some people", "ulla")
    eq(sshd("allowusers"), "ulla")
    assert works("ssh -i /tmp/k2 -o BatchMode=yes -o StrictHostKeyChecking=no ulla@127.0.0.1 true")
    undo()
    eq(sshd("allowusers"), "")
    # a new port: the old one stays open until it is tested
    do("ssh.port", "2222", "It works")
    has(sh("ss -ltn"), ":2222 ")
    assert ":22 " not in sh("ss -ltn")
    assert works("ssh -p 2222 -i /tmp/k2 -o BatchMode=yes -o StrictHostKeyChecking=no ulla@127.0.0.1 true")
    do("ssh.port", "22", "It works")
    while "2222" in sh("sshd -T | grep ^port", ok=False):
        undo()
    time.sleep(0.5)
    has(sh("ss -ltn"), ":22 ")
    eq(sh("sshd -T | sort"), "\n".join(sorted(before.splitlines())))
    # many changes in a few seconds: systemd refuses to start such a service, and that must never lock people out
    for _ in range(8):
        do("ssh.restart")
    assert works("ssh -i /tmp/k2 -o BatchMode=yes -o StrictHostKeyChecking=no ulla@127.0.0.1 true")
    # nobody left who can come in: refused
    sh("mv /home/ulla/.ssh /home/ulla/.ssh-off")
    keys = [k for k in glob.glob("/home/*/.ssh/authorized_keys") + ["/root/.ssh/authorized_keys"] if os.path.exists(k)]
    if not keys:
        ui = do("ssh.password", fails=True)
        has(sshd("passwordauthentication"), "yes"), ui
    has(do("ssh.finger").text, "SHA256:")
    has(do("sec.ssh").text, "22")
    do("ssh.idle", "15 minutes")
    has(sh("bash -lc 'echo $TMOUT'"), "900")
    undo()
    gone("ulla")


@test("fail2ban-client")
def break_in_protection():
    sh("rm -f /etc/fail2ban/jail.d/jpp.local; systemctl restart fail2ban")
    until_works("fail2ban-client ping")
    do("ban.install", "4", "30", "?Never block")
    until_works("fail2ban-client ping")
    eq(sh("fail2ban-client get sshd maxretry; fail2ban-client get sshd bantime"), "4\n1800")
    sh("fail2ban-client set sshd banip 203.0.113.77")
    has(do("ban.list", "-").text, "203.0.113.77")
    do("unblock 203.0.113.77")
    assert "203.0.113.77" not in sh("fail2ban-client status sshd")
    do("ban.trust", "10.20.0.0/16")
    until_works("fail2ban-client ping")
    has(sh("fail2ban-client get sshd ignoreip"), "10.20.0.0/16")
    undo()
    do("ban.status")
    do("ban.rules", "6", "45")
    until_works("fail2ban-client ping")
    eq(sh("fail2ban-client get sshd maxretry"), "6")


@test()
def who_did_what():
    person("vera")
    do("lock vera")
    text = do("audit.show", "-").text
    has(text, "vera is locked")
    has(do("history.show", "-").text, "vera is locked")
    do("history.pick", "vera is locked")
    eq(shadow("vera")[7], "")
    for job in ("check.all", "check.root", "check.open", "sec.failed", "sec.last", "sec.attackers", "admin.log"):
        ui = Robot("look")
        ui.answers = [None]
        ui.run_action(job)
        assert not ui.crash, ui.crash
    old = open("/etc/jpp/unlock-minutes").read() if os.path.exists("/etc/jpp/unlock-minutes") else None
    do("look.minutes", "30 minutes")
    eq(open("/etc/jpp/unlock-minutes").read(), "30\n")
    undo()
    eq(os.path.exists("/etc/jpp/unlock-minutes"), old is not None)
    gone("vera")


@test("apt:unattended-upgrades")
def automatic_updates():
    if not works("dpkg -s unattended-upgrades"):
        sh("apt-get install -y unattended-upgrades")
    do("updates.auto", "?Turn it on", "?Change it", "Only security", "Restart at 04:00")
    text = sh("apt-config dump | grep -i 'unattended'")
    has(text, 'APT::Periodic::Unattended-Upgrade "1"', 'Automatic-Reboot "true"', "04:00")
    while "Automatic-Reboot \"true\"" in sh("apt-config dump"):
        undo()


# ---------- upkeep ----------

@test()
def services():
    sh("mkdir -p /srv/app; printf '#!/bin/sh\\necho started\\nexec sleep 1000\\n' > /srv/app/start.sh; chmod 755 /srv/app/start.sh")
    person("wim")
    sh("systemctl disable --now app-one; rm -f /etc/systemd/system/app-one.service*; systemctl daemon-reload", ok=False)
    do("services.make", "/srv/app/start.sh", "app-one", "wim", "/srv/app")
    eq(sh("systemctl is-active app-one; systemctl is-enabled app-one; ps -o user= -C sleep | sort -u"), "active\nenabled\nwim")
    has(do("services.logs", "app-one").text, "started")
    do("services.settings", "app-one", "memory", "64")
    eq(sh("systemctl show app-one -p MemoryMax --value"), str(64 * 1048576))
    undo()
    do("stop app-one")
    eq(sh("systemctl is-active app-one", ok=False), "inactive")
    undo()
    eq(sh("systemctl is-active app-one"), "active")
    do("services.unmake", "app-one")
    assert not os.path.exists("/etc/systemd/system/app-one.service")
    undo()
    eq(sh("systemctl is-active app-one"), "active")
    undo_all = 0
    do("services.unmake", "app-one")
    del undo_all
    gone("wim")


@test()
def close_and_slow_programs():
    p = subprocess.Popen(["sleep", "5000"])
    do("proc.nice", "sleep")
    eq(sh(f"ps -o ni= -p {p.pid}"), "15")
    undo()
    p.kill()
    for job in ("proc.cpu", "proc.mem", "proc.tree", "proc.person", "proc.files", "services.slowboot", "disks.list", "disks.health", "disks.swap", "disks.busy", "disks.inodes",
                "updates.installed", "updates.sources", "logs.errors", "sys.time", "sys.hardware", "sys.kernel", "net.all", "net.connected", "net.links"):
        ui = Robot("look", [None] if job != "proc.person" else [0, None])
        ui.run_action(job)
        assert not ui.crash, ui.crash


@test(["curl", "ssh"])
def updates_and_packages():
    do("updates.hold", "?Another", "curl") if works("dpkg -s curl") else None
    has(sh("apt-mark showhold"), "curl")
    undo()
    assert "curl" not in sh("apt-mark showhold")
    has(do("updates.about", "curl").text, "curl")
    has(do("which package has /usr/bin/ssh").text, "openssh-client")
    has(do("updates.owner", "/bin/ls").text, "coreutils")


@test()
def clock_language_message():
    if works("systemd-detect-virt -c"):       # the clock belongs to the machine around this container
        return
    zone = sh("timedatectl show -p Timezone --value")
    do("set timezone Asia/Kolkata")
    has(sh("date +%Z"), "IST")
    undo()
    eq(sh("timedatectl show -p Timezone --value"), zone)
    old = sh("cat /etc/motd", ok=False)
    do("sys.message", "After login", "Hello from the test")
    has(sh("cat /etc/motd"), "Hello from the test")
    undo()
    eq(sh("cat /etc/motd", ok=False), old)
    ui = do("sys.reboot", "Later", "03:30")
    assert os.path.exists("/run/systemd/shutdown/scheduled"), ui.text
    do("cancel restart")
    assert not os.path.exists("/run/systemd/shutdown/scheduled")


@test()
def logs():
    sh("logger -t jpp-t1 -p user.err 'something broke in t1'; sleep 0.5; journalctl --sync", ok=False)
    has(do("logs.errors", "-").text, "jpp-t1")
    has(do("logs.time", time.strftime("%H:%M"), "5 minutes").text, "Around")
    ui = do("logs.size", "?room", "300")
    del ui


# ---------- jobs, backups, alerts ----------

@test()
def scheduled_jobs():
    d = fresh("/srv/jobs")
    for n in ("stamp", "oops", "fails"):
        sh(f"systemctl disable --now jpp-job-{n}.timer; rm -f /etc/systemd/system/jpp-job-{n}.* /etc/jpp/jobs/{n}.sh; systemctl daemon-reload; systemctl reset-failed jpp-job-{n}", ok=False)
    person("xaver")
    sh(f"chown xaver {d}")
    do("jobs.add", f"date > {d}/stamp; id -un >> {d}/stamp", "stamp", "Every day", "3:30 am", "xaver")
    has(sh("systemctl list-timers --all --no-pager"), "jpp-job-stamp.timer")
    has(sh("systemctl cat jpp-job-stamp.timer"), "OnCalendar=*-*-* 03:30")
    has(do("run job stamp now").text, "it worked")
    has(open(f"{d}/stamp").read(), "xaver")
    do("jobs.edit", "?stamp", "Every week", "Friday", "22:15")
    has(sh("systemctl list-timers --all --no-pager"), "Fri", "22:15")
    undo()
    has(sh("systemctl cat jpp-job-stamp.timer"), "OnCalendar=*-*-* 03:30")
    do("pause job stamp")
    eq(sh("systemctl is-active jpp-job-stamp.timer", ok=False), "inactive")
    do("jobs.toggle", "?stamp")
    eq(sh("systemctl is-active jpp-job-stamp.timer"), "active")
    do("jobs.add", "echo oops; exit 3", "oops", "Every hour", "5", "root")
    ui = do("run job oops now", fails=True)
    has(ui.text, "problem", "oops")
    has(do("jobs.failed", "-").text, "oops")
    do("jobs.remove", "?stamp")
    assert not os.path.exists("/etc/systemd/system/jpp-job-stamp.timer") and "jpp-job-stamp" not in sh("systemctl list-timers --all --no-pager")
    undo()
    eq(sh("systemctl is-active jpp-job-stamp.timer"), "active")
    for n in ("stamp", "oops"):
        do("jobs.remove", n)
    assert "jpp-job-oops" not in sh("systemctl --failed --all --no-legend"), "a removed job still counts as failed"
    if not shutil.which("crontab"):                  # Debian 13 comes without cron
        gone("xaver")
        return
    # jobs from cron
    open("/etc/cron.d/t-cron", "w").write("SHELL=/bin/sh\n# a note\n15 2 * * 0 root /srv/jobs/weekly.sh --all\n")
    sh(f"echo '*/10 * * * * {d}/often.sh' | crontab -u xaver -")
    text = do("show scheduled jobs", "-").text
    has(text, "every Sunday at 02:15", "every 10 minutes")
    do("jobs.toggle", "t-cron")
    has(open("/etc/cron.d/t-cron").read(), "# j++ off: 15 2 * * 0 root")
    has(do("show scheduled jobs", "-").text, "every Sunday at 02:15")
    do("jobs.toggle", "t-cron")
    eq(open("/etc/cron.d/t-cron").read(), "SHELL=/bin/sh\n# a note\n15 2 * * 0 root /srv/jobs/weekly.sh --all\n")
    do("jobs.edit", "often.sh", "Every hour", "20")
    eq(sh("crontab -l -u xaver"), f"20 * * * * {d}/often.sh")
    eq(sh("stat -c %U:%a /var/spool/cron/crontabs/xaver"), "xaver:600")
    do("jobs.remove", "often.sh")
    eq(sh("crontab -l -u xaver", ok=False), "")
    undo()
    eq(sh("crontab -l -u xaver"), f"20 * * * * {d}/often.sh")
    os.unlink("/etc/cron.d/t-cron")
    gone("xaver")


def no_backup(*names):
    for n in names:
        sh(f"systemctl disable --now jpp-backup-{n}.timer; rm -rf /etc/systemd/system/jpp-backup-{n}.* /etc/jpp/backups/{n}.json /var/backups/jpp/{n} /var/lib/jpp/backups/{n}.json; systemctl daemon-reload", ok=False)


def ready(name):
    """Wait for a backup that goes on in the background."""
    for _ in range(60):
        time.sleep(0.5)
        if not works(f"systemctl is-active jpp-backup-{name} | grep -q activ[ai]"):
            return


@test("rsync")
def backups():
    no_backup("papers", "papers2")
    d = fresh("/srv/papers")
    sh(f"mkdir -p '{d}/a b'; echo v1 > '{d}/a b/one.txt'; echo keep > {d}/two.txt; ln {d}/two.txt {d}/hard; chown daemon {d}/two.txt; chmod 640 {d}/two.txt")
    ui = do("backup.new", "Folders", d, "Every day", "2am", "On this server", "3", "papers", "Yes, now")
    ready("papers")
    home = "/var/backups/jpp/papers"
    eq(len([x for x in os.listdir(home) if "partial" not in x]), 1)
    eq(sh(f"stat -c %a {home}"), "700")
    sh(f"echo v2 > '{d}/a b/one.txt'; echo new > {d}/three.txt; sleep 1.1")
    do("backup.now", "?papers ")
    ready("papers")
    stamps = sorted(os.listdir(home))
    eq(len(stamps), 2)
    a, b = (f"{home}/{s}/files{d}/two.txt" for s in stamps)
    eq(os.stat(a).st_ino, os.stat(b).st_ino, "unchanged files should share their room")
    has(do("show my backups", "-").text, "papers")
    has(do("backup.check", "?papers ").text, "every file")
    # one file from the first backup, and undo
    ui = do("backup.restore", "?papers ", 1, "One file", "one.txt", "Back in its old place")
    eq(open(f"{d}/a b/one.txt").read(), "v1\n", ui.text)
    undo()
    eq(open(f"{d}/a b/one.txt").read(), "v2\n")
    # everything, exactly as it was
    sh(f"rm {d}/two.txt")
    do("backup.restore", "?papers ", 1, "Everything", "Back in its old place", "Remove them")
    assert not os.path.exists(f"{d}/three.txt")
    eq(sh(f"stat -c '%U %a' {d}/two.txt; cat '{d}/a b/one.txt'"), "daemon 640\nv1")
    undo()
    assert os.path.exists(f"{d}/three.txt") and not os.path.exists(f"{d}/two.txt")
    # only the last 3 stay
    for _ in range(3):
        time.sleep(1.1)
        do("backup.now", "?papers ")
    eq(len(os.listdir(home)), 3)
    do("backup.restore", "?papers ", 0, "One file", "one.txt", "In another folder", "/tmp/looked")
    eq(open("/tmp/looked/one.txt").read(), "v2\n")
    # by systemd, as it runs at night
    sh("systemctl start jpp-backup-papers.service")
    has(sh("systemctl list-timers --all --no-pager"), "jpp-backup-papers")
    do(f"back up {d}")
    assert glob.glob("/var/backups/jpp/once/papers-*.tar.gz")
    # a backup that can't work says so
    conf = json.load(open("/etc/jpp/backups/papers.json"))
    json.dump(dict(conf, to="/proc/nothing"), open("/etc/jpp/backups/papers.json", "w"))
    ui = do("backup.now", "?papers ", fails=True)
    has(ui.text, "didn't work")
    json.dump(conf, open("/etc/jpp/backups/papers.json", "w"))
    do("backup.remove", "?papers")
    assert not os.path.exists("/etc/systemd/system/jpp-backup-papers.timer")
    undo()
    has(sh("systemctl list-timers --all --no-pager"), "jpp-backup-papers")
    no_backup("papers")


@test(["rsync", "mysql", "psql"])
def database_backups():
    """All databases of both kinds in one backup, and one of each put back."""
    no_backup("databases")
    for name in ("MariaDB", "PostgreSQL"):
        for line in ("DROP DATABASE IF EXISTS shop7;", "CREATE DATABASE shop7;"):
            sql(name, line)
        sql(name, "CREATE TABLE t (id int); INSERT INTO t VALUES (7);", "shop7")
    do("db.nightly", "4:00", "On this server", "5", "databases", "Yes, now")
    ready("databases")
    files = glob.glob("/var/backups/jpp/databases/20*/databases/*shop7.sql.gz")
    eq(len(files), 2, files)
    for name, kind in (("MariaDB", "mysql"), ("PostgreSQL", "postgres")):
        sql(name, "DELETE FROM t;", "shop7")
        i = [os.path.basename(f).split("-")[0] for f in sorted(files)].index(kind)
        at = [n for n, f in enumerate(sorted(glob.glob(os.path.dirname(files[0]) + "/*.sql.gz"))) if f.endswith("-shop7.sql.gz")][i]
        do("backup.restore", "?databases ", at, "?shop7")
        has(sql(name, "SELECT id FROM t;", "shop7"), "7")
    no_backup("databases")


@test("rsync")
def a_backup_on_another_server():
    no_backup("papers2")
    gone("yann")
    person("yann")
    d = fresh("/srv/papers2")
    sh(f"echo hi > {d}/f; chown daemon:games {d}/f; chmod 640 {d}/f; test -f /root/.ssh/id_ed25519 || ssh-keygen -q -t ed25519 -N '' -f /root/.ssh/id_ed25519; install -d -m 700 -o yann -g yann /home/yann/.ssh; install -m 600 -o yann -g yann /root/.ssh/id_ed25519.pub /home/yann/.ssh/authorized_keys")
    do("backup.new", "Folders", d, "Every week", "Sunday", "1am", "On this server", "2", "papers2", "No, wait")
    do("backup.away", "?papers2", "?Another server", "127.0.0.1", "yann", "22", "backups", "Yes, make")
    for _ in range(40):                       # it goes on in the background
        found = glob.glob("/home/yann/backups/*/papers2/20*/info.json")
        if found and "also on" in sh("cat /var/lib/jpp/backups/papers2.json", ok=False):
            break
        time.sleep(0.5)
    eq(len(found), 1, sh("find /home/yann/backups", ok=False))
    has(do("show my backups", "papers2", "What, when").text, "127.0.0.1")
    # the old server is gone: everything comes back from the other one
    no_backup("papers2")
    sh(f"rm -rf {d} /etc/jpp/servers.json")
    do("get backups from 127.0.0.1", "yann", "22", "backups", "?papers2", "Yes, show", "Everything", "Back in", "?Keep")
    eq(sh(f"cat {d}/f; stat -c '%U:%G %a' {d}/f"), "hi\ndaemon:games 640")
    no_backup("papers2")
    gone("yann")


class Catch:
    """A small web server that keeps what it is sent, as a chat would."""

    def __init__(self, port):
        import http.server
        import threading
        got = self.got = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                got.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a):
                pass
        self.server = http.server.HTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class MailServer:
    """A small mail server with encryption and a password, that keeps what it gets."""

    def __init__(self, port, cert, login):
        self.mails, self.login = [], login
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(cert)
        self.sock = socket.create_server(("127.0.0.1", port))
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            try:
                self.talk(c)
            except OSError:
                pass

    def talk(self, c):
        f = c.makefile("rwb")

        def say(text):
            f.write(text.encode() + b"\r\n")
            f.flush()
        say("220 test")
        safe = known = False
        while True:
            line = f.readline().decode().strip()
            word = line.upper()
            if not line or word == "QUIT":
                return
            if word.startswith("EHLO"):
                say("250-test\r\n250 " + ("AUTH PLAIN" if safe else "STARTTLS"))
            elif word == "STARTTLS":
                say("220 go")
                c = self.ctx.wrap_socket(c, server_side=True)
                f, safe = c.makefile("rwb"), True
            elif word.startswith("AUTH PLAIN"):
                known = base64.b64decode(line.split()[2]).decode().split("\0")[1:] == self.login
                say("235 ok" if known else "535 wrong password")
            elif word == "DATA" and known:
                say("354 go")
                text = b""
                while not text.endswith(b"\r\n.\r\n"):
                    text += f.readline()
                self.mails.append(text.decode())
                say("250 ok")
            else:
                say("250 ok" if known or word.startswith("RSET") else "530 log in first")


@test("msmtp")
def mail():
    sh("rm -f /etc/msmtprc; grep -q smtp.test.example /etc/hosts || echo '127.0.0.1 smtp.test.example' >> /etc/hosts")
    sh("cd /tmp && openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=smtp.test.example -addext subjectAltName=DNS:smtp.test.example -keyout m.key -out m.crt 2>/dev/null; "
       "cat m.key m.crt > m.pem; cp m.crt /usr/local/share/ca-certificates/jpp-test.crt; update-ca-certificates")
    server = MailServer(2587, "/tmp/m.pem", ["anita@example.com", "geheim99"])
    try:
        ui = do("set up mail", "smtp.test.example", "2587", "anita@example.com", "geheim99")
        assert "geheim99" not in ui.text.replace("-> 'geheim99'", ""), ui.text
        assert "geheim99" not in json.dumps(history.load())
        eq(sh("stat -c '%a %U %G' /etc/jpp/mail-password /etc/jpp/msmtprc /etc/msmtprc"), "640 root msmtp\n640 root msmtp\n644 root root")
        assert "geheim99" not in read_text("/etc/msmtprc") + read_text("/etc/jpp/msmtprc")
        has(do("send a test mail", "boss@example.com").text, "is on its way. Look")
        has(server.mails[-1], "From: anita@example.com", "To: boss@example.com", "Mail works")
        # websites and people can send too, and none of them can read the password
        for who in ("www-data", "nobody"):
            server.mails.clear()
            sh(f"printf 'To: boss@example.com\\nSubject: hello from {who}\\n\\nhi\\n' | runuser -u {who} -- /usr/sbin/sendmail -t")
            has(server.mails[-1], f"hello from {who}")
            assert not works(f"runuser -u {who} -- cat /etc/jpp/mail-password")
        # an alert by mail, sent by the watcher itself
        sh("systemctl disable --now jpp-watch.timer; rm -rf /etc/jpp/watch.json*", ok=False)
        server.mails.clear()
        do("alerts.setup", "By mail", "boss@example.com", "90", "Yes, send")
        has(server.mails[-1], "To: boss@example.com")
        do("alerts.setup", "Turn alerts off")
        do("mail.queue")
        while history.last_undoable()[1]["what"] != "Mail is set up":
            undo()
        server.login = ["anita@example.com", "changed"]
        has(do("send a test mail", "boss@example.com", fails=True).text, "didn't go out")
        undo()
        assert not os.path.exists("/etc/msmtprc") and not os.path.exists("/etc/jpp/mail-password") and not works("systemctl is-active jpp-mail")
    finally:
        server.sock.close()
        sh("rm -f /usr/local/share/ca-certificates/jpp-test.crt; update-ca-certificates --fresh")


@test()
def alerts():
    sh("systemctl disable --now jpp-watch.timer; rm -rf /etc/jpp/watch.json* /var/lib/jpp/watch /etc/systemd/system/jpp-watch.*; systemctl daemon-reload; systemctl reset-failed", ok=False)
    chat = Catch(9797)
    try:
        do("alerts.setup", "In a chat", "Slack", "http://127.0.0.1:9797/hook", "97", "Yes, send")
        has(chat.got[-1], "Test from")
        eq(sh("systemctl is-active jpp-watch.timer; stat -c %a /etc/jpp/watch.json"), "active\n600")
        sh("j++ --watch")
        n = len(chat.got)
        open("/etc/systemd/system/t-broken.service", "w").write("[Service]\nExecStart=/bin/false\n")
        sh("systemctl daemon-reload; systemctl start t-broken; sleep 0.5", ok=False)
        sh("j++ --watch")
        eq(len(chat.got), n + 1)
        has(chat.got[-1], "t-broken stopped with an error")
        sh("j++ --watch")
        eq(len(chat.got), n + 1, "it was told twice")
        sh("systemctl reset-failed t-broken")
        sh("j++ --watch")
        eq(len(chat.got), n + 2)
        has(chat.got[-1], "t-broken works again")
        do("https.alert", "21")
        eq(json.load(open("/etc/jpp/watch.json"))["rules"]["certificates"], 21)
        undo()
        # a website that doesn't answer
        do("watch http://127.0.0.1:9898/")
        sh("j++ --watch")
        has(chat.got[-1], "127.0.0.1:9898")
        text = do("alerts.past").text
        has(text, "t-broken", "9898")
        # quiet while somebody works
        do("pause alerts for 2 hours")
        sh("systemctl start t-broken; j++ --watch", ok=False)
        assert "t-broken stopped" not in chat.got[-1]
        do("turn alerts on again")
        sh("j++ --watch")
        has(chat.got[-1], "t-broken stopped")
        has(do("alerts.day").text, "Processor", "Memory")
        do("alerts.setup", "Turn alerts off")
        eq(sh("systemctl is-active jpp-watch.timer", ok=False), "inactive")
        undo()
        eq(sh("systemctl is-active jpp-watch.timer"), "active")
        do("alerts.setup", "Turn alerts off")
    finally:
        chat.server.shutdown()
        sh("systemctl reset-failed t-broken; rm -f /etc/systemd/system/t-broken.service; systemctl daemon-reload", ok=False)


@test("sshd")
def many_servers():
    gone("zoe")
    person("zoe", admin=True)
    sh("echo 'zoe ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/zoe-test; test -f /root/.ssh/id_ed25519 || ssh-keygen -q -t ed25519 -N '' -f /root/.ssh/id_ed25519; install -d -m 700 -o zoe -g zoe /home/zoe/.ssh; "
       "install -m 600 -o zoe -g zoe /root/.ssh/id_ed25519.pub /home/zoe/.ssh/authorized_keys; rm -f /etc/jpp/servers.json")
    for n, group in (("web1", "web"), ("web2", "web"), ("db1", "")):
        ui = do("servers.add", {"web1": "127.0.0.1", "web2": "127.0.0.2", "db1": "localhost"}[n], n, "zoe", "22", group, "?No")
    ui = do("run id -un on all servers", "No, with my own", "web1", "-")
    has(ui.text, "web1", "web2", "db1")
    has(ui.text, "'web1  good  zoe', 'web2  good  zoe', 'db1   good  zoe'")
    ui = do("run id -un on web", "Yes, with admin", "-")
    has(ui.text, "web1", "web2", "good  root")
    assert "db1   good" not in ui.text
    has(do("run hostname on db1", "No, with my own", "-").text, "db1  good")
    open("/tmp/news.txt", "w").write("news\n")
    do("copy /tmp/news.txt to web2", "/home/zoe", "-")
    eq(sh("cat /home/zoe/news.txt; stat -c %U /home/zoe/news.txt"), "news\nzoe")
    has(do("check all servers").text, "web1", "db1", "this server")
    has(do("servers.waiting", "db1").text, "db1")
    since = sh("systemctl show cron -p ActiveEnterTimestampMonotonic --value")
    do("restart cron on db1", "-")
    assert since != sh("systemctl show cron -p ActiveEnterTimestampMonotonic --value")
    ui = do("run systemctl stop ssh on all servers", "Yes, with admin", fails=True)
    assert works("systemctl is-active ssh ssh.socket"), ui.text
    has(ui.text, "say BAD")
    ui = do("servers.update", "db1", "Don't restart", "-")
    has(ui.text, "db1")
    has(do("servers.past", "?Install", "-").text, "db1")
    ui = do("servers.schedule", "db1", "Every Sunday", "03:15", "Don't restart", "-")
    has(sh("cat /etc/systemd/system/jpp-updates.timer /etc/systemd/system/*jpp*updates* 2>/dev/null; systemctl list-timers --all --no-pager", ok=False), "Sun")
    do("servers.schedule", "db1", "Turn it off", "-")
    do("servers.groups", "db1", "web data")
    has(sh("cat /etc/jpp/servers.json"), '"data"')
    do("remove server web2")
    assert "web2" not in sh("cat /etc/jpp/servers.json")
    undo()
    has(sh("cat /etc/jpp/servers.json"), "web2")
    sh("rm -f /etc/jpp/servers.json /etc/sudoers.d/zoe-test")
    gone("zoe")


@test(["smbd", "smbclient"])
def connect_a_share():
    if not works("modprobe cifs || grep -q cifs /proc/filesystems"):
        print("skipped: this Linux can't open Windows shares")
        return
    d = fresh("/srv/office")
    gone("tina")
    person("tina")
    sh(f"echo hi > {d}/f; umount /mnt/office; sed -i '/j++/d' /etc/fstab; rmdir /mnt/office", ok=False)
    do(f"share folder {d}", "office", "Only the people", "tina", "", "Read and change", "Share-Word-9", "Share-Word-9")
    before = sh("cat /etc/fstab")
    ui = do("shares.mount", "Windows", "127.0.0.1", "office", "tina", "wrong", fails=True)
    has(ui.text, "password is wrong")
    eq(sh("cat /etc/fstab"), before)
    assert not os.path.exists("/mnt/office")
    do("shares.mount", "Windows", "127.0.0.1", "office", "tina", "Share-Word-9")
    eq(sh("cat /mnt/office/f; echo new > /mnt/office/n; cat /srv/office/n"), "hi\nnew")
    assert "Share-Word-9" not in sh("cat /etc/fstab") + json.dumps(history.load())
    sh("umount /mnt/office && systemctl daemon-reload && mount -a")
    eq(sh("cat /mnt/office/f"), "hi")
    do("shares.unmount", "/mnt/office")
    assert not works("mountpoint -q /mnt/office")
    undo()
    eq(sh("cat /mnt/office/f"), "hi")
    do("shares.unmount", "/mnt/office")
    eq(sh("cat /etc/fstab"), before.strip())
    do("stop sharing office")
    gone("tina")


@test(["slapd", "sssd", "ldapadd"])
def company_login():
    """A real LDAP server with its own certificate; the people log in here with ssh."""
    sh("systemctl disable --now sssd; rm -f /etc/sssd/sssd.conf*; rm -rf /var/lib/sss/db/*; rm -rf /home/lena /home/kurt; rm -f /etc/sudoers.d/jpp-role*", ok=False)
    sh("""cd /etc/ldap && openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=ldap.firm.test -addext subjectAltName=DNS:ldap.firm.test -keyout firm.key -out firm.crt 2>/dev/null
        chown openldap firm.key; cp firm.crt /etc/ssl/firm-ca.crt; grep -q ldap.firm.test /etc/hosts || echo 127.0.0.1 ldap.firm.test >> /etc/hosts
        printf 'dn: cn=config\\nchangetype: modify\\nreplace: olcTLSCertificateKeyFile\\nolcTLSCertificateKeyFile: /etc/ldap/firm.key\\n-\\nreplace: olcTLSCertificateFile\\nolcTLSCertificateFile: /etc/ldap/firm.crt\\n' | ldapmodify -Q -Y EXTERNAL -H ldapi:///
        systemctl restart slapd""")
    word = sh("slappasswd -s Geheim-12345")
    ldif = "dn: ou=people,dc=nodomain\nobjectClass: organizationalUnit\nou: people\n\n"
    for n, (name, uid) in enumerate((("lena", 20001), ("kurt", 20002))):
        ldif += (f"dn: uid={name},ou=people,dc=nodomain\nobjectClass: inetOrgPerson\nobjectClass: posixAccount\nuid: {name}\nsn: {name}\ncn: {name.title()} Test\nuidNumber: {uid}\ngidNumber: 20100\n"
                 f"homeDirectory: /home/{name}\nloginShell: /bin/bash\nuserPassword: {word}\n\n")
    ldif += "dn: cn=staff-it,dc=nodomain\nobjectClass: posixGroup\ncn: staff-it\ngidNumber: 20100\n\ndn: cn=helpdesk,dc=nodomain\nobjectClass: posixGroup\ncn: helpdesk\ngidNumber: 20101\nmemberUid: lena\n"
    open("/tmp/firm.ldif", "w").write(ldif)
    admin = sh("slappasswd -s adminpw")
    sh(f"printf 'dn: olcDatabase={{1}}mdb,cn=config\\nchangetype: modify\\nreplace: olcRootPW\\nolcRootPW: {admin}\\n' | ldapmodify -Q -Y EXTERNAL -H ldapi:///")
    sh("ldapadd -c -x -D cn=admin,dc=nodomain -w adminpw -H ldapi:/// -f /tmp/firm.ldif", ok=False)

    def gets_in(name, word="Geheim-12345"):
        open("/tmp/ask", "w").write(f"#!/bin/sh\necho '{word}'\n")
        return works(f"chmod 755 /tmp/ask; SSH_ASKPASS=/tmp/ask SSH_ASKPASS_REQUIRE=force DISPLAY=x setsid -w ssh -o PubkeyAuthentication=no -o NumberOfPasswordPrompts=1 -o StrictHostKeyChecking=no {name}@127.0.0.1 true")
    sh("sed -i 's/^#*PasswordAuthentication .*/PasswordAuthentication yes/' /etc/ssh/sshd_config; rm -f /etc/ssh/sshd_config.d/*; systemctl restart ssh")
    do("connect to ldap", "ldap://ldap.firm.test", "dc=nodomain", "cn=admin,dc=nodomain", "adminpw", "/etc/ssl/firm-ca.crt")
    time.sleep(1)
    has(sh("getent passwd lena"), "20001")
    assert not gets_in("lena"), "nobody may log in yet"
    do("allow company group helpdesk")
    assert gets_in("lena")
    assert not gets_in("lena", "wrong-word")
    assert not gets_in("kurt")
    assert os.path.isdir("/home/lena")
    has(do("test company user lena").text, "yes", "helpdesk")
    has(do("company login status").text, "helpdesk", "LDAP", "running")
    has(do("test company user kurt").text, "May log in here  no")
    # a role in j++ for a group of the company
    do("give group helpdesk the role operator")
    has(sh("sudo -l -U lena"), "systemctl")
    has(do("test company user lena").text, "operator")
    while "role" in history.load()[-1]["what"] or "operator" in history.load()[-1]["what"]:
        undo()
        break
    do("ldap.allow", "Take away: group helpdesk")
    assert not gets_in("lena")
    undo()
    assert gets_in("lena")
    do("leave the domain")
    assert not works("getent passwd lena")
    undo()
    time.sleep(1)
    assert works("getent passwd lena")
    do("leave the domain")
    sh("rm -f /etc/sssd/sssd.conf*")


def typing(text, fn):
    """Do fn while text is typed at the questions of other programs."""
    keep, Robot.typing = Robot.typing, text
    try:
        return fn()
    finally:
        Robot.typing = keep


@test()
def active_directory():
    """Needs a domain controller for FIRM.TEST that is also the DNS server here: JPP_AD=Administrator:PASSWORD.
    In it: lena.firm (in the group serveradmins, password Lena-Word-88) and kurt.firm (Kurt-Word-99)."""
    admin, _, word = os.environ.get("JPP_AD", "").partition(":")
    if not word:
        return
    sh("sed -i 's/^#*PasswordAuthentication .*/PasswordAuthentication yes/' /etc/ssh/sshd_config; rm -f /etc/ssh/sshd_config.d/*; systemctl reset-failed ssh; systemctl restart ssh")

    def gets_in(name, word):
        typed_password(word)
        try:
            return works(f"setsid -w ssh -o PubkeyAuthentication=no -o NumberOfPasswordPrompts=1 -o StrictHostKeyChecking=no {name}@127.0.0.1 true")
        finally:
            for k in ("SSH_ASKPASS", "SSH_ASKPASS_REQUIRE", "DISPLAY"):
                os.environ.pop(k)
    has(typing("wrong\n", lambda: do("join domain firm.test", admin, fails=True)).text, "didn't work")
    ui = typing(word + "\n", lambda: do("join domain firm.test", admin))
    has(ui.text, "firm.test now")
    assert word not in ui.text + json.dumps(history.load())
    time.sleep(2)
    assert works("getent passwd lena.firm")
    assert not gets_in("lena.firm", "Lena-Word-88"), "nobody may log in yet"
    do("allow company group serveradmins")
    time.sleep(1)
    assert gets_in("lena.firm", "Lena-Word-88")
    assert not gets_in("lena.firm", "wrong")
    assert not gets_in("kurt.firm", "Kurt-Word-99")
    assert os.path.isdir("/home/lena.firm")
    has(do("company login status").text, "Active Directory", "serveradmins", "running")
    has(do("test company user lena.firm").text, "serveradmins", "yes")
    has(do("test company user kurt.firm").text, "no")
    do("ldap.allow", "Let one person", "kurt.firm")
    time.sleep(1)
    assert gets_in("kurt.firm", "Kurt-Word-99")
    undo()
    time.sleep(1)
    assert not gets_in("kurt.firm", "Kurt-Word-99")
    do("give group serveradmins the role admin")
    has(sh("sudo -l -U lena.firm"), "ALL")
    undo()
    person("ownadmin", admin=True)
    do("leave the domain")
    assert not works("getent passwd lena.firm")
    has(do("company login status").text, "isn't connected")


@test(["exportfs"])
def nfs_shares():
    d = fresh("/srv/nfs1")
    open(f"{d}/f", "w").write("over nfs\n")
    do("shares.nfs", d, "127.0.0.0/8", "Read and change")
    has(sh("exportfs"), d)
    if works("grep -qw nfsd /proc/filesystems"):
        do("shares.mount", "Linux", "127.0.0.1", d, "/mnt/nfs1")
        eq(sh("cat /mnt/nfs1/f"), "over nfs")
        do("shares.unmount", "/mnt/nfs1")
    do("shares.stop", "nfs1")
    assert d not in sh("exportfs")
    undo()
    has(sh("exportfs"), d)
    do("shares.stop", "nfs1")


VM = os.environ.get("JPP_MACHINE") or not works("systemd-detect-virt -c")          # a real or virtual machine, not a container


@test()
def a_new_disk():
    """Needs an empty disk: JPP_DISK=/dev/vdb"""
    disk = os.environ.get("JPP_DISK")
    if not VM or not disk:
        return
    sh(f"umount /data1 /mnt/data1; sed -i '/j++/d' /etc/fstab; systemctl daemon-reload; wipefs -a {disk}1 {disk}; partprobe {disk}; rm -rf /data1 /mnt/data1", ok=False)
    has(do("show disks").text, os.path.basename(disk), "EMPTY")
    sh(f"udevadm control --stop-exec-queue; mkfs.ext4 -q -F {disk}")            # Linux itself doesn't notice this one
    ui = Robot("look", ["?" + disk, "/data1"])
    try:
        ui.run_action("disks.add")
    finally:
        sh(f"udevadm control --start-exec-queue; wipefs -a {disk}; udevadm settle")
    has("\n".join(ui.log), f"There is something on it now: {disk}", "ext4")
    do("add a new disk", "?" + disk, "/data1")
    assert works("mountpoint /data1") and "/data1 ext4" in open("/etc/fstab").read()
    open("/data1/f", "w").write("x\n")
    sh("umount /data1; mount -a")
    eq(sh("cat /data1/f"), "x")
    do("disconnect a disk", "/data1")
    assert not works("mountpoint /data1") and "/data1" not in open("/etc/fstab").read()
    undo()
    assert works("mountpoint /data1") and "/data1 ext4" in open("/etc/fstab").read()
    do("disconnect a disk", "/data1")
    do("connect a disk", "?Connect", "/mnt/data1", "Connect it at every start")
    eq(sh("cat /mnt/data1/f"), "x")
    undo()
    assert not works("mountpoint /mnt/data1")
    has(do("free space", "-").text, "/")
    do("disks.health")


@test()
def a_bigger_disk():
    if not VM:
        return
    before = int(sh("df -B1 --output=size / | tail -1"))
    ui = do("use the whole disk", "?/ ")
    if "uses the whole disk" in ui.text or "it was" in ui.text:
        assert int(sh("df -B1 --output=size / | tail -1")) > before


@test()
def swap():
    if not VM:
        return
    old = open("/etc/fstab").read()
    do("disks.setswap", "1")
    has(sh("swapon --show --noheadings; free -m"), "1024M")
    has(open("/etc/fstab").read(), "swap")
    do("disks.setswap", "0")
    eq(sh("swapon --show --noheadings"), "")
    eq(open("/etc/fstab").read().strip(), old.strip())


def address():
    return sorted(re.findall(r"inet (\S+)", sh("ip -4 addr show scope global | grep -v docker", ok=False)))


def wait_for(what, seconds=60):
    for _ in range(seconds):
        if what():
            return True
        time.sleep(1)
    return False


@test()
def the_address():
    """The connection to this machine stops for a moment. JPP_ADDRESS=10.0.2.50/24,10.0.2.51/24,10.0.2.2: two free addresses and the gateway"""
    if not VM or not os.environ.get("JPP_ADDRESS"):
        return
    first, second, gate = os.environ["JPP_ADDRESS"].split(",")
    old, files = address(), sh("cat /etc/netplan/*.yaml /etc/network/interfaces /etc/network/interfaces.d/* /etc/systemd/network/*", ok=False)
    do("set a fixed ip address", first, gate, gate)
    eq(address(), [first])
    assert works(f"ping -c 1 -W 3 {gate}")
    assert not os.path.exists("/var/lib/jpp/network/pending.json")
    # and another one, with "no" at the end: back to the first
    do("net.fixed", "Fixed", second, gate, gate)
    eq(address(), [second])
    undo()
    assert wait_for(lambda: address() == [first]), address()
    undo()
    assert wait_for(lambda: address() == old), (address(), old)
    if not works("systemctl is-active NetworkManager"):              # that one writes its files in its own way
        eq(sh("cat /etc/netplan/*.yaml /etc/network/interfaces /etc/network/interfaces.d/* /etc/systemd/network/*", ok=False), files)
    assert wait_for(lambda: works(f"ping -c 1 -W 3 {gate}"))
    do("use automatic address")
    assert wait_for(lambda: address() == old), (address(), old)
    undo()
    time.sleep(8)
    # nobody answers: the old address comes back by itself
    from jpp import network
    network.WAIT = 60
    ui = Robot("do", ["Fixed", first, gate, gate])
    yes = ui.confirm
    ui.confirm = lambda title, *a, **k: not title.startswith("Keep") and yes(title, *a, **k)
    keep = network.pending
    network.pending = lambda ui: None
    ui.run_action("net.fixed")
    network.pending = keep
    eq(address(), [first])
    assert wait_for(lambda: address() == old, 120), (address(), old)
    has(do("what are my dns servers").text, ".")


def editor(change):
    """Use this as the text editor: a line of sed that changes the file."""
    with open("/tmp/ed.sh", "w") as f:
        f.write(f"#!/bin/sh\nfor f; do :; done\nsed -i {change} \"$f\"\n")
    os.chmod("/tmp/ed.sh", 0o755)
    os.environ["EDITOR"] = "/tmp/ed.sh"


@test(["nginx", "curl"])
def the_web_server_itself():
    no_site("shop", "blog", "redirect-shop.test")
    do("add site shop", "shop.test", "/var/www/shop")
    editor("'s/index index.html/# from the editor\\n    index index.html/'")
    do("sites.settings", "shop")
    has(sh("cat /etc/nginx/sites-available/shop"), "from the editor")
    undo()
    assert "from the editor" not in sh("cat /etc/nginx/sites-available/shop")
    editor("'s/index index.html/indexx index.html/'")
    has(do("sites.settings", "shop", fails=True).text, "had a mistake")
    assert "indexx" not in sh("cat /etc/nginx/sites-available/shop")
    eq(get("shop.test")[0], "200")
    editor("'1i # from j++'")
    do("web.edit", "?nginx.conf")
    has(sh("head -1 /etc/nginx/nginx.conf"), "# from j++")
    undo()
    do("stop the web server", "?Stop")
    eq(sh("systemctl is-active nginx", ok=False), "inactive")
    do("start the web server", "?Start")
    eq(sh("systemctl is-active nginx"), "active")
    do("web.reload")
    do("web.restart")
    on = sh("systemctl is-enabled nginx", ok=False)
    do("web.boot")
    assert sh("systemctl is-enabled nginx", ok=False) != on
    undo()
    eq(sh("systemctl is-enabled nginx", ok=False), on)
    # names
    do("domains.www", "shop", "without www goes to it")
    time.sleep(1)
    code = sh("curl -s -o /dev/null -w '%{http_code} %{redirect_url}' --resolve shop.test:80:127.0.0.1 http://shop.test/")
    eq(code, "301 http://www.shop.test/")
    has(get("www.shop.test")[1], "shop works")
    undo()
    has(get("shop.test")[1], "shop works")
    assert "shop works" not in get("www.shop.test")[1]
    do("domains.subdomain", "blog.shop.test", "A new site")
    has(get("blog.shop.test")[1], "blog")
    no_site("blog")
    # its logs
    sh("rm -f /root/*logs*.tar.gz /root/site-logs*", ok=False)
    do("sitelogs.save", "?shop")
    sh("cd /var/log/nginx && echo x | gzip > shop.access.log.5.gz && touch -d '-40 days' shop.access.log.5.gz")
    do("sitelogs.clean", "?30")
    assert not os.path.exists("/var/log/nginx/shop.access.log.5.gz")
    has(do("https.check", "no-such-name.invalid", fails=True).text, "the name isn't known")
    has(do("https.check", "localhost:81", fails=True).text, "nothing listens")
    # PHP
    if glob.glob("/usr/sbin/php-fpm*"):
        do("php.install")
        do("sites.php", "shop")
        sh("echo '<?php echo 40+2, PHP_VERSION;' > /var/www/shop/n.php")
        has(get("shop.test", "/n.php")[1], "42")
        undo()
        assert "42" not in get("shop.test", "/n.php")[1]
    # away and back
    do("web.remove")
    assert not works("test -x /usr/sbin/nginx")
    assert os.path.exists("/etc/nginx/sites-available/shop")
    do("web.install")
    eq(sh("systemctl is-active nginx"), "active")
    has(get("shop.test")[1], "shop works")
    no_site("shop", "blog", "redirect-shop.test")


@test("mariadb")
def the_database_server_itself():
    name, pick = "MariaDB", ["?MariaDB"]
    sql(name, "DROP DATABASE IF EXISTS imp1; CREATE DATABASE IF NOT EXISTS other1;")      # with two, j++ asks which one
    do("db.restart", "Stop MariaDB")
    eq(sh("systemctl is-active mariadb", ok=False), "inactive")
    do("db.restart", "Start MariaDB")
    eq(sh("systemctl is-active mariadb"), "active")
    do("db.restart", "Restart MariaDB")
    sh("printf 'CREATE TABLE z (a int);\\nINSERT INTO z VALUES (41),(42);\\n' > /tmp/imp.sql; gzip -kf /tmp/imp.sql")
    do("create database imp1", *pick, "?No")
    do("db.import", "/tmp/imp.sql.gz", *pick, "imp1")
    eq(sql(name, "SELECT max(a) FROM z;", "imp1"), "42")
    undo()
    has(sql(name, "SELECT max(a) FROM z;", "imp1"), "doesn't exist")
    sh("rm -rf /var/backups/jpp/databases/*", ok=False)
    do("back up all databases")
    has(sh("find /var/backups /root -name '*imp1*' -newer /tmp/imp.sql"), "imp1")
    editor("'1i # from j++'")
    do("db.settings", *pick, "?50-server")
    has(sh("head -1 /etc/mysql/mariadb.conf.d/50-server.cnf"), "# from j++")
    undo()
    eq(sh("systemctl is-active mariadb"), "active")
    do("delete database imp1", *pick)
    sql(name, "DROP DATABASE other1;")


@test("redis-server")
def add_and_remove_a_database_server():
    sh("redis-cli set jpp 42; redis-cli save")
    do("db.remove", "Redis")
    assert not works("systemctl is-active redis-server")
    do("db.install", "Redis")
    eq(sh("systemctl is-active redis-server"), "active")
    eq(sh("redis-cli get jpp"), "42", "the data must stay")
    do("db.restart", "Stop Redis")
    do("db.restart", "Start Redis")


@test()
def free_certificates():
    """With Pebble, the small test version of Let's Encrypt, in /opt/pebble. Everything is real, only the browsers don't trust it."""
    if not os.path.exists("/opt/pebble/pebble"):
        return
    ip = sh("hostname -I").split()[0]
    sh("""cd /opt/pebble; test -e tls.pem || openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=localhost -addext subjectAltName=DNS:localhost -keyout tls.key -out tls.pem 2>/dev/null
          echo '{"pebble":{"listenAddress":"127.0.0.1:14000","managementListenAddress":"127.0.0.1:15000","certificate":"/opt/pebble/tls.pem","privateKey":"/opt/pebble/tls.key","httpPort":80,"tlsPort":443,"ocspResponderURL":"","externalAccountBindingRequired":false}}' > c.json
          mkdir -p /etc/letsencrypt; printf 'server = https://localhost:14000/dir\\nno-verify-ssl = true\\n' > /etc/letsencrypt/cli.ini; cp -n /etc/hosts /tmp/hosts.before""")
    dns = subprocess.Popen(["/opt/pebble/pebble-challtestsrv", "-defaultIPv4", ip, "-defaultIPv6", "", "-http01", "", "-https01", "", "-tlsalpn01", "", "-doh", "", "-dnsserver", ":8053"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    acme = subprocess.Popen(["/opt/pebble/pebble", "-config", "/opt/pebble/c.json", "-dnsserver", "127.0.0.1:8053"], stdout=open("/tmp/pebble.log", "w"), stderr=subprocess.STDOUT, env=dict(os.environ, PEBBLE_VA_NOSLEEP="1", PEBBLE_WFE_NONCEREJECT="0"))
    try:
        time.sleep(1)
        sh("rm -rf /etc/letsencrypt/live /etc/letsencrypt/archive /etc/letsencrypt/renewal /etc/letsencrypt/accounts")
        for n in ("cert", "nodns"):
            sh(f"rm -rf /etc/nginx/sites-*/{n} /etc/nginx/jpp/{n}")
        sh(f"sed '/cert.example/d' /etc/hosts > /tmp/h; echo '{ip} www.cert.example' >> /tmp/h; cat /tmp/h > /etc/hosts")
        do("add a site", "nodns", "nodns.example", "/var/www/nodns")
        has(do("free certificate", "nodns", "Yes", fails=True).text, "no address yet")
        do("add a site", "cert", "www.cert.example", "/var/www/cert")
        before = sh("cat /etc/nginx/sites-available/cert")
        # the name points to a computer without a web server: nothing changes, and the reason is in plain words
        gate = sh("ip route show default").split()[2]
        sh(f"""curl -s -d '{{"host":"www.cert.example","addresses":["{gate}"]}}' http://127.0.0.1:8055/add-a""")
        ui = do("free certificate", "cert", "Yes", fails=True)
        has(ui.text, "Nothing answers on port 80")
        eq(sh("cat /etc/nginx/sites-available/cert"), before)
        assert not os.path.exists("/etc/nginx/jpp/cert/https.conf")
        sh("""curl -s -d '{"host":"www.cert.example"}' http://127.0.0.1:8055/clear-a""")
        # and now it works
        do("free certificate", "cert", "Yes")
        time.sleep(1)
        eq(sh("curl -sk -o /dev/null -w '%{http_code}' https://www.cert.example"), "200")
        has(sh("curl -sI http://www.cert.example"), "301", "https://www.cert.example/")
        serial = "openssl s_client -connect www.cert.example:443 -servername www.cert.example </dev/null 2>/dev/null | openssl x509 -noout -serial -issuer"
        first = sh(serial)
        has(first, "Pebble")
        has(do("show certificates").text, "www.cert.example", "days left")
        has(do("free certificate", "cert", "Yes").text, "https works on cert")            # asking again changes nothing that matters
        do("renew certificates")
        eq(sh(serial), first)                                                             # not almost over, so nothing new
        has(do("test renewal").text, "It works")
        sh("printf 'renew_before_expiry = 4000 days\\n' > /tmp/r; sed -i '1r /tmp/r' /etc/letsencrypt/renewal/cert.conf")
        do("renew certificates")
        time.sleep(1.5)
        assert sh(serial) != first, "the web server still shows the old certificate"
        first = sh(serial)
        do("https.renewone", "cert")                                                      # just this one, right now
        time.sleep(1.5)
        assert sh(serial) != first, "the web server still shows the old certificate"
        on = sh("systemctl is-enabled certbot.timer", ok=False)
        do("automatic certificate renewal")
        assert sh("systemctl is-enabled certbot.timer", ok=False) != on
        undo()
        eq(sh("systemctl is-enabled certbot.timer", ok=False), on)
        do("revoke a certificate", "cert")
        time.sleep(1)
        assert not os.path.exists("/etc/letsencrypt/live/cert")
        eq(sh("curl -s -o /dev/null -w '%{http_code}' http://www.cert.example"), "200")
        sh("nginx -t")
        do("free certificate", "cert", "No")
        time.sleep(1)
        eq(sh("curl -s -o /dev/null -w '%{http_code} ' http://www.cert.example; curl -sk -o /dev/null -w '%{http_code}' https://www.cert.example"), "200 200")
        undo()
        time.sleep(1)
        assert not works("curl -sk https://www.cert.example")
    finally:
        dns.terminate()
        acme.terminate()
        sh("rm -rf /etc/letsencrypt/cli.ini /etc/nginx/sites-*/cert /etc/nginx/sites-*/nodns /etc/nginx/jpp/cert; sed '/cert.example/d' /etc/hosts > /tmp/h; cat /tmp/h > /etc/hosts; systemctl reload nginx")


def typed_password(word):
    """Programs like ssh ask a person for a password. Here a small program answers for them."""
    with open("/tmp/askpass", "w") as f:
        f.write(f"#!/bin/sh\necho {word}\n")
    os.chmod("/tmp/askpass", 0o755)
    os.environ.update(SSH_ASKPASS="/tmp/askpass", SSH_ASKPASS_REQUIRE="force", DISPLAY=":9")


@test(["sshd", "rsync"])
def to_another_server():
    """This machine under another address plays the other server."""
    ip = sh("hostname -I").split()[0]
    gone("remo")
    person("remo")
    sh("echo remo:Remo-Word-12 | chpasswd; mkdir -p /root/.ssh; rm -f /root/.ssh/id_ed25519*; ssh-keygen -R " + ip, ok=False)
    keep = read_text("/etc/ssh/sshd_config.d/00-test.conf")
    sh("echo 'PasswordAuthentication yes' > /etc/ssh/sshd_config.d/00-test.conf; systemctl reset-failed ssh; systemctl restart ssh; sleep 0.5")
    d = fresh("/srv/t")
    sh(f"echo for you > {d}/gift.txt")
    typed_password("Remo-Word-12")
    try:
        os.environ["SSH_OPTIONS"] = ""
        sh(f"ssh-keyscan -H {ip} >> /root/.ssh/known_hosts 2>/dev/null")
        do(f"copy {d}/gift.txt to another server", *["Another server"] * bool(os.path.exists("/etc/jpp/servers.json") and "host" in open("/etc/jpp/servers.json").read()), ip, "remo", "/home/remo")
        eq(sh("cat /home/remo/gift.txt; stat -c %U /home/remo/gift.txt"), "for you\nremo")
        do("send my key to " + ip, "remo")
        for k in ("SSH_ASKPASS", "SSH_ASKPASS_REQUIRE", "DISPLAY"):
            os.environ.pop(k)
        eq(sh(f"ssh -o BatchMode=yes remo@{ip} id -un"), "remo")
    finally:
        for k in ("SSH_ASKPASS", "SSH_ASKPASS_REQUIRE", "DISPLAY"):
            os.environ.pop(k, None)
        sh("rm -f /etc/ssh/sshd_config.d/00-test.conf /root/.ssh/id_ed25519*; systemctl reset-failed ssh; systemctl restart ssh")
        if keep:
            write_text("/etc/ssh/sshd_config.d/00-test.conf", keep)
        gone("remo")


@test("apt:rsyslog")
def logs_to_a_log_server():
    got = []
    sh("rm -f /etc/rsyslog.d/90-jpp*")

    def listen(server):
        while True:
            try:
                c, _ = server.accept()
            except OSError:
                return
            threading.Thread(target=lambda: [got.append(x) for x in iter(lambda: c.recv(65536), b"")], daemon=True).start()
    server = socket.create_server(("0.0.0.0", 5514))
    threading.Thread(target=listen, args=(server,), daemon=True).start()
    do("send logs to another server", "Only logins", "127.0.0.1", "5514", "TCP")
    time.sleep(2)
    has(b"".join(got).decode(errors="replace"), "Test from j++")
    sh("logger -p authpriv.notice 'somebody logged in'; logger -p user.notice 'not for the log server'")
    time.sleep(1)
    text = b"".join(got).decode(errors="replace")
    has(text, "somebody logged in")
    assert "not for the log server" not in text, text
    do("send logs to another server", "Stop sending")
    n = len(b"".join(got))
    sh("logger -p authpriv.notice 'after the end'")
    time.sleep(1)
    assert b"after the end" not in b"".join(got)[n:]
    undo()
    undo()
    assert not os.path.exists("/etc/rsyslog.d/90-jpp-central.conf")
    server.close()


@test("apt:ufw")
def always_let_in_and_free():
    do("always allow 198.51.100.77")
    has(sh("ufw show added"), "ufw allow from 198.51.100.77")
    has(do("always allow 198.51.100.77").text, "allowed already")
    undo()
    assert "198.51.100.77" not in sh("ufw show added")
    if not works("fail2ban-client ping"):
        do("block break-ins")
    sh("fail2ban-client set sshd banip 198.51.100.78; sleep 1")
    has(do("who is blocked", "-").text, "198.51.100.78")
    do("unblock 198.51.100.78")
    assert "198.51.100.78" not in sh("fail2ban-client status sshd")


@test()
def old_backups():
    to = "/var/backups/jpp/once"
    sh(f"rm -rf {to}; mkdir -p {to}; for i in 1 50 60 70; do head -c 20000 /dev/urandom > {to}/b$i; touch -d \"$i days ago\" {to}/b$i; done")
    do("delete old backups", "made by hand", "30")
    eq(sh(f"ls {to}"), "b1")
    has(do("delete old backups", "made by hand", "0").text, "always stays")
    eq(sh(f"ls {to}"), "b1")


@test()
def all_updates():
    """A package goes back to an older version when the archive still has one, then all updates run."""
    if os.environ.get("JPP_RESTART"):
        do("install security updates")
        do("install all updates")
        assert not sh("apt list --upgradable 2>/dev/null | grep -c '\\[upgradable' || true").strip("0\n") or works("apt-get -s upgrade | grep -q 'kept back\\|deferred'")


@test("ssh-keygen")
def more_about_people():
    person("mona")
    do("change full name", "mona", "Mona Lisa")
    has(sh("getent passwd mona"), "Mona Lisa")
    undo()
    do("users.edit", "mona", "Shell", "/bin/sh")
    eq(sh("getent passwd mona").split(":")[-1], "/bin/sh")
    undo()
    do("make mona an admin")
    has(sh("id -nG mona"), "sudo")
    undo()
    assert "sudo" not in sh("id -nG mona").split()
    sh("su - mona -c 'nohup sleep 987 >/dev/null 2>&1 &'")
    do("log out mona")
    assert not works("pgrep -u mona")
    sh("rm -f /tmp/k3*; ssh-keygen -q -t ed25519 -N '' -f /tmp/k3; install -d -m 700 -o mona -g mona /home/mona/.ssh; install -m 600 -o mona -g mona /tmp/k3.pub /home/mona/.ssh/authorized_keys")
    there = subprocess.Popen(["ssh", "-tt", "-i", "/tmp/k3", "-o", "StrictHostKeyChecking=no", "-o", "BatchMode=yes", "mona@127.0.0.1", "sleep 500"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    until_works("pgrep -u mona -x sleep")
    if works("loginctl list-sessions --no-legend | grep -q mona"):
        do("log out mona")
        assert there.wait(10) != 0
        time.sleep(1)
        assert not works("pgrep -u mona sleep")
    there.kill()
    do("users.idle")
    if works("dpkg -s libpam-pwquality"):
        do("pass.rules", "14", "Two kinds")
        has(sh("grep -rh ^minlen /etc/security/pwquality.conf /etc/security/pwquality.conf.d"), "14")
        undo()
    gone("mona")


@test("rsync")
def more_about_files():
    d = fresh()
    sh(f"echo one > {d}/a.txt")
    editor("'s/one/two/'")
    do(f"edit {d}/a.txt", "?Edit", "?-")
    eq(sh(f"cat {d}/a.txt"), "two")
    undo()
    eq(sh(f"cat {d}/a.txt"), "one")
    sh(f"mkdir -p {d}/web/up; echo hi > {d}/web/index.html; chmod 600 {d}/web/index.html; chmod 700 {d}/web")
    do("perm.web", *["Another folder"] * bool(glob.glob("/etc/nginx/sites-available/*")), f"{d}/web", "No, only")
    assert works(f"su -s /bin/sh www-data -c 'cat {d}/web/index.html'")
    assert not works(f"su -s /bin/sh www-data -c 'echo x > {d}/web/index.html'")
    undo()
    eq(sh(f"stat -c %a {d}/web/index.html"), "600")
    has(do("files.download", f"{d}/a.txt").text, "scp")
    # what the server or a program needs stays where it is
    person("mona")
    for path, why in (("/etc/passwd", "The server needs"), ("/usr/bin/env", "The server needs"), ("/usr/bin/rsync", "belongs to the software rsync"), ("/home/mona", "home folder of mona"), ("/var/lib/dpkg", "The server needs"),
                      ("/etc", "The server needs"), ("/usr/lib", "The server needs")):
        for job in (("files.trash", path), ("files.rename", path, "other"), ("files.move", path, "/tmp")):
            ui = do(*job, fails=True)
            has(ui.text, why)
            assert os.path.exists(path) and "confirm" not in ui.text, ui.text
    has(do("perm.private", "/etc/passwd", fails=True).text, "belongs to the system")
    with open("/var/log/jt.log", "w"):
        has(do("files.trash", "/var/log/jt.log", fails=True).text, "still writing")
    do("files.trash", "/var/log/jt.log")
    assert not os.path.exists("/var/log/jt.log")
    undo()
    sh("rm /var/log/jt.log")
    do("perm.private", "/home/mona")
    gone("mona")
    sh(f"echo old > {d}/old.txt")
    do("files.trash", f"{d}/old.txt")
    from jpp import files
    rows = [r for r in files.in_trash() if r[1] == f"{d}/old.txt"]
    assert rows, files.in_trash()
    keep, files.in_trash = files.in_trash, lambda: [(p, w, t - 60 * 86400) for p, w, t in rows]
    do("trash.old")
    files.in_trash = keep
    assert not os.path.exists(rows[0][0])
    assert "old.txt" not in json.dumps(history.last_undoable()[1] or {}), "undo offers what can't be put back"


@test("docker")
def more_about_containers():
    container_images()
    sh("docker compose -f /srv/group2/compose.yaml down; docker rm -f web2; docker rmi -f localhost:5000/web:9 mine:1; rm -f /root/*web*.tar*", ok=False)
    sh("docker tag nginx:latest localhost:5000/web:9; docker push -q localhost:5000/web:9; docker rmi localhost:5000/web:9")
    do("images.pull", "localhost:5000/web:9")
    assert works("docker image inspect localhost:5000/web:9")
    do("images.save", "localhost:5000/web:9")
    file = next(iter(glob.glob("/root/*web*.tar*")), None)
    assert file, sh("ls /root")
    do("images.remove", "localhost:5000/web:9")
    assert not works("docker image inspect localhost:5000/web:9")
    do("images.load", file)
    assert works("docker image inspect localhost:5000/web:9")
    d = fresh("/srv/build")
    sh(f"printf 'FROM nginx:latest\\nRUN echo built > /usr/share/nginx/html/index.html\\n' > {d}/Dockerfile")
    do("images.build", d, "mine:1")
    do("apps.new", "mine:1", "web2", "8089", "Only this server", "?No")
    time.sleep(1)
    eq(sh("curl -s http://127.0.0.1:8089"), "built")
    do("stop app web2")
    do("start app web2")
    do("restart app web2")
    time.sleep(1)
    eq(sh("curl -s http://127.0.0.1:8089"), "built")
    sh("docker tag nginx:latest unused:1; docker build -q -t unused:2 - <<< $'FROM nginx:latest\\nRUN echo u > /u'")
    do("images.clean")
    assert not works("docker image inspect unused:2")
    assert works("docker image inspect mine:1")
    do("remove app web2")
    if works("docker compose version"):
        sh("docker tag nginx:latest localhost:5000/web:9 2>/dev/null || { docker load -qi /root/images.tar; " + NAMED + "; docker tag nginx:latest localhost:5000/web:9; }")
        g = fresh("/srv/group2")
        open(f"{g}/compose.yaml", "w").write("services:\n  one:\n    image: localhost:5000/web:9\n    ports: ['127.0.0.1:8098:80']\n")
        do("compose.up", "Another compose file", f"{g}/compose.yaml")
        editor("s/8098/8097/")
        do("compose.edit", "group2")
        time.sleep(1.5)
        assert works("curl -s http://127.0.0.1:8097"), sh("docker ps")
        do("compose.update", "group2")
        time.sleep(1.5)
        assert works("curl -s http://127.0.0.1:8097")
        do("compose.down", "group2")


@test()
def more_about_upkeep():
    sh(f"systemctl start {SERVICE}; systemctl enable {SERVICE}", ok=False)
    do(f"restart {SERVICE}")
    do(f"stop {SERVICE}")
    eq(sh(f"systemctl is-active {SERVICE}", ok=False), "inactive")
    do(f"start {SERVICE}")
    do("services.boot", SERVICE)
    eq(sh(f"systemctl is-enabled {SERVICE}", ok=False), "disabled")
    undo()
    eq(sh(f"systemctl is-enabled {SERVICE}"), "enabled")
    if works("systemctl is-active rsyslog"):
        do("reload rsyslog", fails=True)
    for job in ("proc.close", "proc.kill"):
        p = subprocess.Popen(["sleep", "654"], start_new_session=True)
        do(job, f"{p.pid}", "sleep 654")
        p.wait(5)
    if not works("apt-cache show hello"):           # no packages to be had here
        return
    sh("fallocate -l 60M /var/cache/apt/archives/fake_1_all.deb")
    do("make room on the disk", "Downloaded packages")
    assert not os.path.exists("/var/cache/apt/archives/fake_1_all.deb")
    do("updates.check")
    do("install software hello")
    assert works("hello")
    do("remove software hello")
    assert not works("hello")
    undo()
    assert works("hello")
    do("updates.remove", "hello")
    do("updates.clean")
    do("updates.repair")
    before = sh("ls /etc/apt/sources.list.d")
    if os.path.exists("/usr/share/keyrings/ubuntu-archive-keyring.gpg") and works("grep -q Ubuntu /etc/os-release"):
        do("updates.addsource", "deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://archive.ubuntu.com/ubuntu noble-proposed main", "newer")
        has(sh("apt-cache policy"), "noble-proposed")
        do("updates.dropsource", "noble-proposed")
        sh("apt-get update -q")
        assert "noble-proposed" not in sh("apt-cache policy")
        undo()
        undo()
    eq(sh("ls /etc/apt/sources.list.d"), before)


@test()
def more_about_security():
    sh("rm -f /etc/jpp/look-only")
    sh("rm -f /root/*audit*.csv /root/*log*.csv", ok=False)
    do("audit.save")
    assert glob.glob("/root/*.csv"), sh("ls /root")
    has(do("security check", "-").text, "irewall")
    do("check.changed")
    if works("systemctl is-active rsyslog"):
        do("audit.send", "All logs", "10.9.8.7", "514", "TCP")
        has(sh("cat /etc/rsyslog.d/*jpp*"), "10.9.8.7")
        undo()
    do("look.toggle")
    assert os.path.exists("/etc/jpp/look-only")
    os.unlink("/etc/jpp/look-only")                 # turning it off asks for a person's password, which a robot can't type


@test()
def names_from_another_dns_server():
    if not works("systemctl is-active systemd-resolved"):
        return
    before = sh("resolvectl dns")
    do("net.setdns", "203.0.113.9 203.0.113.10", fails=True)
    eq(sh("resolvectl dns"), before, "a DNS server that doesn't answer must not stay")
    do("net.flushdns")
    sh("ip link add jpptest type dummy; ip link set jpptest up", ok=False)
    do("net.card", "jpptest")
    assert ",UP" not in sh("ip link show jpptest")
    do("net.card", "jpptest")
    assert ",UP" in sh("ip link show jpptest")
    sh("ip link del jpptest")


@test("rsync")
def a_snapshot():
    """First half: needs a restart, and then a_snapshot_after."""
    if not VM or not os.environ.get("JPP_RESTART"):
        return
    sh("mkdir -p /srv/keep /etc/t-snap; echo before > /etc/t-snap/f; echo old > /srv/keep/f; rm -f /usr/local/bin/t-later")
    do("snap.make", "before the change")
    assert wait_for(lambda: glob.glob("/var/backups/jpp/snapshots/*/info.json") and not works("systemctl is-active jpp-backup-now-snapshots | grep -q activ[ai]"), 900)
    sh("echo after > /etc/t-snap/f; echo new > /srv/keep/f; echo x > /usr/local/bin/t-later; rm -f /etc/t-snap/g")
    real = backup.run_now

    def slow(ui, *a, **k):
        old = ui.getkey
        ui.getkey = lambda *a: time.sleep(0.5)
        try:
            return real(ui, *a, **k)
        finally:
            ui.getkey = old
    backup.run_now = slow
    do("go back to a snapshot", "before the change", "Later", "03:30")
    backup.run_now = real
    eq(sh("cat /etc/t-snap/f /srv/keep/f"), "before\nnew")
    assert not os.path.exists("/usr/local/bin/t-later")
    do("cancel restart")


@test("docker")
def restart_docker_itself():
    before = sh("systemctl show -P MainPID docker")
    do("restart docker")
    assert sh("systemctl show -P MainPID docker") != before and works("docker ps")


@test("apt:podman")
def programs_that_are_not_there_yet():
    """Only does something on a fresh machine."""
    if not shutil.which("podman"):
        do("install podman")
        assert works("podman --version")
    if not glob.glob("/usr/sbin/php-fpm*"):
        do("install php")
        assert works("php --version") and glob.glob("/usr/sbin/php-fpm*")
    has(do("install podman").text, "already")


@test("apt:cron")
def broken_software():
    sh("mkdir -p /tmp/brk/DEBIAN; printf 'Package: jpp-brk\\nVersion: 1\\nArchitecture: all\\nMaintainer: x <x@example.com>\\nDepends: bc\\nDescription: x\\n' > /tmp/brk/DEBIAN/control; dpkg-deb -b /tmp/brk /tmp/brk.deb; apt-get remove -y bc")
    sh("dpkg -i /tmp/brk.deb", ok=False)
    assert not works("apt-get check")
    do("repair packages")
    assert works("apt-get check") and works("dpkg -s bc"), sh("dpkg -l jpp-brk bc", ok=False)
    has(do("repair packages").text, "nothing to repair")
    sh("apt-get remove -y jpp-brk")


def main():
    wanted = sys.argv[1:]
    todo = [(fn, needs) for fn, needs in TESTS if not wanted or any(w in fn.__name__ for w in wanted)]
    if os.environ.get("PART"):                       # "2/4": the second of four parts, for more machines at once
        n, of = map(int, os.environ["PART"].split("/"))
        todo = todo[n - 1::of]
    if SERVICE == "sleeper":
        sh("printf '[Service]\\nExecStart=/usr/bin/tail -f /dev/null\\n[Install]\\nWantedBy=multi-user.target\\n' > /etc/systemd/system/sleeper.service; systemctl daemon-reload; systemctl enable sleeper; systemctl restart sleeper")
    bad = 0
    for fn, needs in todo:
        gone = [n for n in needs if not (works(f"apt-cache show {n[4:]}") if n.startswith("apt:") else shutil.which(n))]
        if gone:
            print(f"skipped  {fn.__name__}: no {', '.join(gone)} here", flush=True)
            continue
        start = time.time()
        try:
            fn()
            print(f"ok       {fn.__name__} ({time.time() - start:.1f}s)", flush=True)
        except Exception:
            bad += 1
            print(f"FAILED   {fn.__name__}\n{traceback.format_exc()[-int(os.environ.get('LONG', 2500)):]}", flush=True)
    print(f"{len(todo)} tests, {bad} failed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
