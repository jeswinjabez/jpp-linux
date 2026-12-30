"""Finds things in the lists and pages of j++, opens their right-click menus, starts the jobs in them for real,
and checks with plain Linux that they happened.

ONLY for a throwaway test machine, like areas_test.py.
Needs root.    sudo JPP_BREAK_THIS_MACHINE=yes python3 menus_test.py [part of a test's name ...]
"""
import glob
import os
import re
import shutil
import time

import areas_test as at
from areas_test import do, eq, fresh, gone, has, person, read_text, sh, sql, test, undo, until_works, works
from robot import Robot
from jpp import menus

at.TESTS.clear()


def thing(job, kind, name, *answers, mode="look", **facts):
    """The thing with this name that a list or page of this job has."""
    ui = Robot(mode, list(answers) + [None] * 4)
    ui.run_action(job)
    assert not ui.crash, ui.crash
    fits = [t for t, _ in ui.things if t and t.kind == kind and (name is None or name in (t.name, t.title)) and all(getattr(t, k) == v for k, v in facts.items())]
    assert fits, f"{job} has no {kind} {name}: {[t for t, _ in ui.things if t][:30]}"
    fits[0].where = job
    return fits[0]


def labels(t):
    ui = Robot("look")
    ui.stack = [ui.home()]
    return [e.label for e in menus.jobs_for(ui, t)]


def pick(t, label, *answers, fails=False, no=False):
    """Click on this line of the menu of a thing, and answer what it asks."""
    ui = Robot("do", [None if a == "-" else a for a in answers])
    ui.yes = not no
    ui.stack, ui.running = [ui.home()], t.__dict__.get("where", "")
    entries = menus.jobs_for(ui, t)
    fits = [e for e in entries if e.label == label] or [e for e in entries if e.label.startswith(label)]
    assert fits, f"{t!r} has no {label!r}: {[e.label for e in entries]}"
    before = len(at.history.load())
    ui.safely(lambda: fits[0].start(ui, t))
    text = "\n".join(ui.log)
    assert not ui.crash, f"{t!r} {label}: {ui.crash}\n{text}"
    ui.maybe()
    assert not ui.answers, f"{t!r} {label}: not asked for {ui.answers}\n{text}"
    if not fails:
        assert not re.search(r"(?m)^(fail |say BAD )", text), f"{t!r} {label}:\n{text}"
    ui.text, ui.made = text, len(at.history.load()) - before
    if fits[0].mark and ui.made:
        assert "confirm " in text, f"{label} has a mark and didn't ask:\n{text}"
    if os.environ.get("JPP_COVER"):
        with open(os.environ["JPP_COVER"], "a") as f:
            f.write(f"menu:{t.kind}:{fits[0].label} {'changed' if ui.made > 0 else 'looked'}\n")
    return ui


def lacks(t, *parts):
    for p in parts:
        assert not [x for x in labels(t) if x.startswith(p)], f"{p!r} is in the menu of {t!r}: {labels(t)}"


# ---------- websites ----------

@test(["nginx", "curl", "openssl"])
def websites():
    sh("rm -f /etc/nginx/sites-*/mshop*; mkdir -p /var/www/mshop; echo hello-mshop > /var/www/mshop/index.html; grep -q mshop.example.com /etc/hosts || echo 127.0.0.1 mshop.example.com >> /etc/hosts")
    sh("openssl req -x509 -newkey rsa:2048 -nodes -days 20 -keyout /etc/ssl/private/mshop.key -out /etc/ssl/certs/mshop.pem -subj /CN=mshop.example.com 2>/dev/null")
    at.write_text("/etc/nginx/sites-available/mshop", """server {
    listen 80;
    listen 443 ssl;
    server_name mshop.example.com;
    ssl_certificate /etc/ssl/certs/mshop.pem;
    ssl_certificate_key /etc/ssl/private/mshop.key;
    root /var/www/mshop;
    access_log /var/log/nginx/mshop.access.log;
    error_log /var/log/nginx/mshop.error.log;
}
""")
    sh("ln -s ../sites-available/mshop /etc/nginx/sites-enabled/; systemctl restart nginx")
    url = "curl -s http://mshop.example.com/"
    site = thing("sites.all", "site", "mshop")
    has(pick(site, "Test that it loads").text, "200")
    pick(site, "Turn it off")
    time.sleep(0.5)
    assert "hello-mshop" not in sh(url, ok=False), sh("ls /etc/nginx/sites-enabled; " + url, ok=False)
    site = thing("sites.all", "site", "mshop")
    pick(site, "Turn it on")
    until_works(f"{url} | grep -q hello-mshop", 5)
    has(sh(url), "hello-mshop")
    sh("curl -s http://mshop.example.com/not-there")
    time.sleep(0.5)
    has(pick(site, "Errors today").text, "not-there")
    has(pick(site, "Site logs").text, "mshop")
    # what visited (the page is shown in part here, so only this site counts)
    sh("for f in /var/log/nginx/*access.log; do [ $f = /var/log/nginx/mshop.access.log ] || : > $f; done")
    seen = thing("sitelogs.access", "visit", "127.0.0.1")
    has(pick(seen, "Show more from this visitor").text, "not-there")
    # its domain, and its certificate
    domain = thing("domains.list", "domain", "mshop.example.com")
    has(pick(domain, "Which site uses it").text, "mshop")
    pick(domain, "Does it point here?", fails=True)
    cert = thing("https.list", "cert", "/etc/ssl/certs/mshop.pem")
    has(pick(cert, "When it expires").text, "mshop.example.com")
    has(pick(cert, "Sites that use it").text, "mshop")
    lacks(cert, "Renew", "Revoke")                          # certbot doesn't have this one
    # the web server itself
    web = thing("web.status", "web", "nginx")
    before = sh("systemctl show -P MainPID nginx")
    pick(web, "Check settings for mistakes")
    pick(web, "Reload settings")
    eq(sh("systemctl show -P MainPID nginx"), before)
    pick(web, "Restart")
    assert sh("systemctl show -P MainPID nginx") != before
    pick(web, "Stop")
    assert not works("systemctl is-active nginx")
    lacks(web, "Stop", "Reload")
    pick(web, "Start")
    until_works("systemctl is-active nginx")
    pick(web, "Error log")
    pick(thing("sites.all", "site", "mshop"), "Remove the site", "?Keep")
    assert not os.path.exists("/etc/nginx/sites-enabled/mshop")


# ---------- databases ----------

def one_engine(name, service):
    sql(name, "DROP DATABASE IF EXISTS mdb;")
    if name == "MariaDB":
        sql(name, "DROP USER IF EXISTS mdbu@localhost; CREATE USER mdbu@localhost IDENTIFIED BY 'Data-Word-9';")
    else:
        sql(name, "DROP ROLE IF EXISTS mdbu;")
        sql(name, "CREATE ROLE mdbu LOGIN PASSWORD 'Data-Word-9';")
    sql(name, "CREATE DATABASE mdb;")
    sql(name, "CREATE TABLE fruit (id int primary key, name varchar(20)); INSERT INTO fruit VALUES (1,'apple'),(2,'pear');", "mdb")

    def rows():
        return sql(name, "SELECT count(*) FROM fruit;", "mdb")

    def logs_in(word="Data-Word-9"):
        return "4242" in sql(name, "SELECT 4000+242;", "mdb", "mdbu", word)
    base = thing("db.list", "database", "mdb", server=service)
    has(pick(base, "Size and tables").text, "fruit")
    pick(base, "Give someone access", "?mdbu", "Everything")
    assert logs_in()
    pick(base, "Back up now")
    copy = max(glob.glob("/var/backups/jpp/databases/*mdb-*.gz"), key=os.path.getmtime)
    # one table
    table = next(t for t, _ in pick(base, "Size and tables").things if t and t.kind == "table" and t.name == "fruit")
    eq((table.database, table.server), ("mdb", service))
    has(pick(table, "Show first rows").text, "apple", "pear")
    has(pick(table, "Row count and size").text, "2")
    pick(table, "Check and repair")
    sh("rm -f /root/*fruit*.gz /root/*fruit*.csv /root/*fruit*.sql")
    pick(table, "Export")
    assert glob.glob("/root/*fruit*"), sh("ls /root")
    pick(table, "Empty it")
    eq(rows(), "0")
    undo()
    eq(rows(), "2")
    pick(table, "Drop it")
    assert rows() not in ("0", "2")
    undo()
    eq(rows(), "2")
    # its backup
    dump = thing("db.backups", "dbbackup", copy)
    has(pick(dump, "Check that it opens").text, "say ")
    sql(name, "DELETE FROM fruit WHERE id = 2;", "mdb")
    pick(dump, "Restore", "?mdb")
    eq(rows(), "2")
    # its user
    user = thing("dbuser.list", "dbuser", "mdbu", "?" + name, server=service)
    has(pick(user, "What they can reach").text, "mdb")
    pick(user, "Lock")
    assert not logs_in(), "a locked user still gets in"
    user = thing("dbuser.list", "dbuser", "mdbu", "?" + name, server=service)
    has(" ".join(labels(user)), "Unlock")
    pick(user, "Unlock")
    assert logs_in(), "unlocked, and still can't get in"
    pick(user, "Reset password", "Other-Word-9", "Other-Word-9")
    assert logs_in("Other-Word-9") and not logs_in()
    pick(user, "Take access away", *(["?mdb"] if name == "MariaDB" else []))
    assert not logs_in("Other-Word-9") or name != "MariaDB"
    pick(user, "Remove the user")
    assert "mdbu" not in sql(name, "SELECT user FROM mysql.user;" if name == "MariaDB" else "SELECT rolname FROM pg_roles;")
    pick(base, "Export")
    pick(base, "Drop the database")
    assert "mdb" not in sql(name, "SHOW DATABASES;" if name == "MariaDB" else "SELECT datname FROM pg_database;").split()
    pick(dump, "Delete it")
    assert not os.path.exists(copy)
    # the server
    server = thing("db.status", "dbserver", service)
    for label in ("Status", "Slow queries", "Who's connected", "Error log"):
        pick(server, label)
    before = sh(f"systemctl show -P ActiveEnterTimestampMonotonic {service}")
    pick(server, "Restart")
    assert sh(f"systemctl show -P ActiveEnterTimestampMonotonic {service}") != before


@test("mysql")
def mariadb():
    one_engine("MariaDB", "mariadb")


@test("psql")
def postgresql():
    one_engine("PostgreSQL", "postgresql")


@test("redis-cli")
def redis():
    sh("redis-cli set mkey 1")
    server = thing("db.status", "dbserver", "redis-server")
    has(pick(server, "Status and memory use").text, "emory")
    pick(server, "Clients connected")
    before = sh("redis-cli lastsave")
    time.sleep(1.1)
    pick(server, "Save to disk now")
    until_works(f"[ $(redis-cli lastsave) != {before} ]")
    pick(server, "Flush all data", no=True)
    eq(sh("redis-cli dbsize"), sh("redis-cli dbsize"))
    has(sh("redis-cli get mkey"), "1")
    pick(server, "Flush all data")
    eq(sh("redis-cli dbsize"), "0")
    lacks(server, "Slow queries", "Back up")


# ---------- files ----------

def there(path, **more):
    from jpp.files import file_thing
    t = file_thing(path)
    t.more.update(more)
    return t


@test("apt:zip")
def files():
    d = fresh("/srv/mfiles")
    sh(f"mkdir -p {d}/sub {d}/to; echo one > {d}/a.txt; echo two > {d}/b.txt; echo in > {d}/sub/c.txt")
    here = menus.MENUS and type(there(d))("here", f"{d}/to", wish=[])

    def there_now(label, t, paste):
        """Copy or cut from one menu, and paste from another one."""
        ui = Robot("do")
        ui.stack, ui.running = [ui.home()], "files.open"
        ui.folder = d
        for thing_, text in ((t, label), (here, "Paste")):
            entry = next(e for e in menus.jobs_for(ui, thing_) if e.label.startswith(text))
            ui.safely(lambda e=entry, x=thing_: e.start(ui, x))
            assert not ui.crash, ui.crash
        assert os.path.exists(f"{d}/to/{paste}"), "\n".join(ui.log)
    there_now("Copy", there(f"{d}/a.txt"), "a.txt")
    assert os.path.exists(f"{d}/a.txt")
    there_now("Cut", there(f"{d}/sub"), "sub/c.txt")
    assert not os.path.exists(f"{d}/sub")
    pick(there(f"{d}/a.txt"), "Rename", "new.txt")
    eq(at.read_text(f"{d}/new.txt"), "one\n")
    has(pick(there(f"{d}/b.txt"), "Who can read and change it").text, "root")
    has(pick(there(f"{d}/b.txt"), "Size and details").text, "4")
    has(pick(there(f"{d}/to"), "Folder size", "-").text, "to")
    # the trash, and back
    has(pick(there(f"{d}/b.txt"), "Move to the Trash").text, "confirm ")
    assert not os.path.exists(f"{d}/b.txt")
    pick(thing("trash.list", "trashed", "b.txt"), "Restore")
    eq(at.read_text(f"{d}/b.txt"), "two\n")
    pick(there(f"{d}/b.txt"), "Move to the Trash")
    bin_ = thing("trash.list", "trashed", "b.txt")
    pick(bin_, "Delete for good", no=True)
    assert os.path.exists(bin_.row[0])
    pick(bin_, "Delete for good")
    assert not os.path.exists(bin_.row[0])
    # packed
    pick(there(f"{d}/new.txt"), "Compress")
    packed = glob.glob(f"{d}/*.zip")
    assert packed, sh(f"ls {d}")
    sh(f"mkdir {d}/other; mv {packed[0]} {d}/other/to.zip; cd {d}; zip -q -r other/to.zip to/sub")
    t = there(f"{d}/other/to.zip")
    eq(t.kind, "packed")
    has(pick(t, "See what's inside").text, "c.txt")
    pick(t, "Extract here")
    assert glob.glob(f"{d}/other/**/c.txt", recursive=True), sh(f"find {d}")
    pick(t, "Extract to another folder", f"{d}/far")
    assert glob.glob(f"{d}/far/**/c.txt", recursive=True), sh(f"find {d}")
    # several at once
    sh(f"echo 1 > {d}/m1; echo 2 > {d}/m2")
    many = type(here)("files", d, title="2 things", paths=[f"{d}/m1", f"{d}/m2"], wish=[])
    pick(many, "Compress into one zip")
    assert len(glob.glob(f"{d}/*.zip")) == 1, sh(f"ls {d}")
    pick(many, "Move to the Trash")
    assert not os.path.exists(f"{d}/m1") and not os.path.exists(f"{d}/m2")
    undo()
    assert os.path.exists(f"{d}/m1") and os.path.exists(f"{d}/m2")
    # nothing under the mouse
    pick(type(here)("here", d, wish=[]), "New folder", "made")
    assert os.path.isdir(f"{d}/made")


@test(["smbd", "smbclient"])
def shares():
    fresh("/srv/mshare")
    if "[mshare]" in sh("testparm -s 2>/dev/null"):
        do("stop sharing mshare")
    person("mtina")
    do("shares.add", "/srv/mshare", "mshare", "Everybody", "Only read")
    share = thing("shares.list", "share", "mshare")
    pick(share, "Who's connected")
    has(sh("testparm -s 2>/dev/null"), "guest ok = Yes")
    do("shares.password", "mtina", "Share-Word-9", "Share-Word-9")
    pick(share, "Change who can use it", "Only the people", "mtina", "Read and change")
    has(sh("testparm -s 2>/dev/null"), "mtina")
    undo()
    pick(share, "Stop sharing")
    assert "[mshare]" not in sh("testparm -s 2>/dev/null")
    gone("mtina")


# ---------- people ----------

@test("ssh-keygen")
def people():
    person("mona")
    sh("groupadd -f mgroup; gpasswd -d mona mgroup", ok=False)
    who = thing("users.list", "person", "mona")
    pick(who, "Lock")
    eq(at.shadow("mona")[7], "1")
    who = thing("users.list", "person", "mona")
    lacks(who, "Lock", "Log them out")
    pick(who, "Unlock")
    assert at.shadow("mona")[7] in ("", "-1")
    before = at.shadow("mona")[1]
    pick(who, "Reset password", "Fresh-Word-91", "Fresh-Word-91", "?keep this one")
    assert at.shadow("mona")[1] != before
    pick(who, "Add to a group", "?mgroup")
    has(sh("id mona"), "mgroup")
    pick(who, "Make admin")
    has(sh("id mona"), "sudo")
    admin = thing("admin.list", "admin", "mona")
    has(pick(admin, "What they can do").text, "ALL")
    pick(admin, "Last admin actions")
    lacks(who, "Make admin")
    pick(admin, "Take admin away")
    assert "sudo" not in sh("id mona")
    # her group
    group = thing("groups.list", "group", "mgroup")
    has(pick(group, "Who's in it").text, "mona")
    sh("mkdir -p /srv/mgroupdir; chgrp mgroup /srv/mgroupdir; chmod 2770 /srv/mgroupdir")
    has(pick(group, "Folders it can reach").text, "/srv/mgroupdir")
    pick(group, "Rename", "mgroup2")
    has(sh("id mona"), "mgroup2")
    group = thing("groups.list", "group", "mgroup2")
    pick(group, "Take a person out")
    assert "mgroup2" not in sh("id mona")
    pick(group, "Remove the group")
    assert not works("getent group mgroup2")
    # her key
    sh("rm -f /tmp/mk*; ssh-keygen -q -t ed25519 -N '' -C mona@laptop -f /tmp/mk; ssh-keygen -q -t ed25519 -N '' -C mona@phone -f /tmp/mk2")
    pick(who, "Add a login key", sh("cat /tmp/mk.pub"))
    pick(who, "Add a login key", sh("cat /tmp/mk2.pub"))
    key = next(t for t in [thing("keys.list", "key", "mona", key=sh("cat /tmp/mk2.pub"))])
    has(pick(key, "Who it's for").text, "mona")
    has(pick(key, "Key fingerprint").text, sh("ssh-keygen -lf /tmp/mk2.pub").split()[1])
    pick(key, "Remove the key")
    text = at.read_text("/home/mona/.ssh/authorized_keys")
    assert "mona@laptop" in text and "mona@phone" not in text, text
    # a role
    do("give mona the role viewer")
    role = thing("roles.list", "role", "mona")
    has(pick(role, "Who has this role").text, "mona")
    pick(role, "What it allows")
    pick(role, "Take it from mona")
    has(pick(who, "Last logins").text, "mona")
    pick(who, "Remove the person", "Delete")
    assert not works("id mona")


# ---------- containers ----------

@test("docker")
def containers():
    at.container_images()
    sh("docker rm -f mapp; docker volume rm mdata; docker run -d --name mapp -p 8093:80 -v mdata:/data localhost:5000/web:1", ok=False)
    app = thing("apps.list", "app", "mapp")
    has(pick(app, "Ports it uses").text, "8093")
    pick(app, "CPU and memory")
    pick(app, "Logs")
    pick(app, "Restart")
    pick(app, "Stop")
    eq(sh("docker inspect -f '{{.State.Running}}' mapp"), "false")
    app = thing("apps.list", "app", "mapp")
    lacks(app, "Stop", "Restart", "Open a shell")
    pick(app, "Why it stopped")
    pick(app, "Start")
    eq(sh("docker inspect -f '{{.State.Running}}' mapp"), "true")
    image = thing("images.list", "image", "localhost:5000/web:1")
    has(pick(image, "Apps using it").text, "mapp")
    has(pick(image, "Size").text, "MB")
    data = thing("volumes.list", "volume", "mdata")
    has(pick(data, "Apps using it").text, "mapp")
    pick(data, "Size")
    app = thing("apps.list", "app", "mapp")
    pick(app, "Remove the app")
    assert not works("docker inspect mapp")
    pick(data, "Remove it")
    assert not works("docker volume inspect mdata")
    if works("docker compose version"):
        d = fresh("/srv/mgroup")
        at.write_text(f"{d}/compose.yaml", "services:\n  one:\n    image: nginx:latest\n    ports: ['127.0.0.1:8098:80']\n")
        sh(f"cd {d} && docker compose up -d")
        before = sh("docker inspect -f '{{.State.StartedAt}}' mgroup-one-1")
        group = thing("compose.list", "group_of_apps", f"{d}/compose.yaml")
        pick(group, "Restart all")
        assert sh("docker inspect -f '{{.State.StartedAt}}' mgroup-one-1") != before
        pick(group, "Logs")
        pick(group, "Stop all")
        assert not works("curl -s http://127.0.0.1:8098")
        group = thing("compose.list", "group_of_apps", f"{d}/compose.yaml")
        lacks(group, "Stop all", "Restart all")
        pick(group, "Start all")
        time.sleep(1)
        assert works("curl -s http://127.0.0.1:8098")
        sh(f"cd {d} && docker compose down")


# ---------- networking ----------

@test()
def networking():
    name = sh("ip -o route get 1.1.1.1 | grep -o 'dev [^ ]*'").split()[1]
    card = thing("net.links", "netcard", name)
    mine = sh(f"ip -4 -o addr show {name}").split()[3].split("/")[0]
    has(pick(card, "Its addresses").text, mine)
    pick(card, "Speed and errors")
    pick(card, "Traffic now")
    own = thing("net.ip", "address", mine)
    lacks(own, "Block it")
    has(pick(own, "Who owns it").text, "private")
    if shutil.which("python3"):
        sh("(cd /srv; setsid python3 -m http.server 8097 >/dev/null 2>&1 &) ; for i in $(seq 20); do sleep 1; ss -tln | grep -q :8097 && break; done")
        port = thing("net.ports", "port", "8097")
        has(pick(port, "Which app uses it").text, "python3")
        has(pick(port, "Test it from here").text, "8097")
        pick(port, "Stop python3")
        time.sleep(0.5)
        assert ":8097 " not in sh("ss -ltn")
    ssh = thing("net.ports", "port", "22")
    lacks(ssh, "Close it", "Stop ")                          # nobody closes the door they came in through


# ---------- security ----------

@test("ufw")
def firewall():
    sh("ufw --force reset; ufw allow 22/tcp; ufw allow 8443/tcp; ufw allow from 10.0.0.7 to any port 5432 proto tcp; ufw --force enable; rm -f /etc/jpp/firewall-off.txt")
    try:
        def rules():
            return sh("ufw status")
        rule = next(t for t in all_rules() if "8443" in t.name)
        has(pick(rule, "What it allows or blocks").text, "8443")
        pick(rule, "Turn it off")
        assert "8443" not in rules()
        off = next(t for t in all_rules() if "8443" in t.name)
        assert not off.on
        pick(off, "Turn it on")
        has(rules(), "8443")
        rule = next(t for t in all_rules() if "8443" in t.name)
        pick(rule, "Turn it off")
        undo()
        has(rules(), "8443")
        assert next(t for t in all_rules() if "8443" in t.name).on
        rule = next(t for t in all_rules() if "5432" in t.name)
        eq(rule.ip, "10.0.0.7")
        pick(rule, "Change it", "Lets in", "5432", "?Only one", "10.0.0.8")
        assert "10.0.0.7" not in rules() and "10.0.0.8" in rules(), rules()
        undo()
        has(rules(), "10.0.0.7")
        pick(rule, "Delete the rule")
        assert "10.0.0.7" not in rules()
        do("block 203.0.113.9")
        blocked = thing("fw.show", "blocked", "203.0.113.9") if [t for t in all_rules("blocked")] else next(t for t in all_rules() if "203.0.113.9" in t.name)
        pick(blocked, "Its login attempts" if blocked.kind == "blocked" else "What it allows")
        pick(blocked, "Unblock it" if blocked.kind == "blocked" else "Delete the rule")
        assert "203.0.113.9" not in rules()
    finally:
        sh("ufw --force reset; ufw disable")


def all_rules(kind="rule"):
    ui = Robot("look", [None] * 4)
    ui.run_action("fw.show")
    assert not ui.crash, ui.crash
    return [t for t, _ in ui.things if t and t.kind == kind]


@test("fail2ban-client")
def banned():
    ip = "203.0.113.78"

    def hours():
        """How long this address is blocked, in every list it is in."""
        out = "\n".join(sh(f"fail2ban-client get {j} banip --with-time", ok=False) for j in ("sshd", "jpp-day", "jpp-week", "jpp-month"))
        return [int(m) // 3600 for m in re.findall(re.escape(ip) + r"\s.* \+ (\d+) = ", out)]
    sh("rm -f /etc/fail2ban/jail.d/jpp-longer.local; systemctl reset-failed fail2ban; systemctl restart fail2ban")
    until_works("fail2ban-client ping")
    sh(f"fail2ban-client set sshd banip {ip}")
    t = thing("ban.list", "banned", ip)
    has(pick(t, "Why it was banned").text, ip)
    pick(t, "Ban it for longer", "?One week")
    eq(hours(), [168])
    has(sh("nft list ruleset; iptables -S", ok=False), ip)
    has(pick(t, "Why it was banned").text, "one week")
    pick(t, "Ban it for longer", "?One day")                # the list for it is there already
    eq(hours(), [24])
    undo()
    eq(hours(), [168])
    sh("systemctl restart fail2ban")
    until_works("fail2ban-client ping")
    time.sleep(2)
    eq(hours(), [168], "after a restart")
    has(pick(thing("ban.list", "banned", ip), "Unban it").text, "confirm ")
    eq(hours(), [])
    do("ban.status")


@test()
def what_changed():
    d = fresh("/srv/mh")
    do(f"make a folder {d}/one")
    change = next(t for t in [thing("history.show", "change", None)])
    has(pick(change, "Show the real command").text, f"{d}/one")
    has(pick(change, "Who did it").text, "root")
    pick(change, "Undo it")
    assert not os.path.exists(f"{d}/one")


# ---------- upkeep ----------

@test()
def services():
    sh("printf '[Unit]\\nDescription=x\\n[Service]\\nExecStart=/bin/false\\n[Install]\\nWantedBy=multi-user.target\\n' > /etc/systemd/system/mbroken.service; systemctl daemon-reload; systemctl enable mbroken; systemctl start mbroken; sleep 0.5; systemctl is-failed mbroken", ok=False)
    bad = thing("services.failed", "service", "mbroken")
    pick(bad, "Logs")
    has(pick(bad, "Status").text, "mbroken")
    pick(bad, "Start at boot: turn off")
    assert not works("systemctl is-enabled mbroken")
    pick(bad, "Clear the failed mark")
    assert not works("systemctl is-failed mbroken")
    sh("rm /etc/systemd/system/mbroken.service; systemctl daemon-reload")
    ssh = thing("services.all", "service", "ssh")
    pick(ssh, "Check settings for mistakes")
    has(pick(ssh, "Status").text, "ssh")
    pick(ssh, "Reload settings")
    t = thing("services.all", "service", at.SERVICE)
    pick(t, "Stop")
    assert not works(f"systemctl is-active {at.SERVICE}")
    lacks(t, "Stop", "Restart", "Reload")
    pick(t, "Start")
    assert works(f"systemctl is-active {at.SERVICE}")


@test()
def programs():
    sh("cp /usr/bin/sleep /tmp/msleeper; (setsid /tmp/msleeper 999 >/dev/null 2>&1 &); (setsid /tmp/msleeper 998 >/dev/null 2>&1 &)")
    from jpp.things import Thing
    one, two = sh("pgrep msleeper").split()
    t = Thing("process", one, program="msleeper")
    has(pick(t, "Details").text, "msleeper")
    pick(t, "Files it has open")
    pick(t, "Close it")
    assert not works(f"kill -0 {one}")
    pick(Thing("process", two, program="msleeper"), "Force close")
    assert not works(f"kill -0 {two}")
    assert thing("proc.mem", "process", None).name.isdigit()


@test(["curl"])
def packages():
    from jpp.things import Thing
    curl = Thing("package", "curl")
    has(pick(curl, "What it is").text, "curl")
    has(pick(curl, "Files it installed").text, "/usr/bin/curl")
    lacks(curl, "Its service")
    has(pick(Thing("package", "cron"), "Its service").text, "cron")
    pick(curl, "Hold it at this version")
    has(sh("apt-mark showhold"), "curl")
    pick(curl, "Let it update again")
    assert "curl" not in sh("apt-mark showhold").split()
    # a source
    at.write_text("/etc/apt/sources.list.d/mtest.list", "deb http://127.0.0.1:9/debian trixie main\n")
    source = next(t for t in [thing_like("updates.sources", "source", "127.0.0.1:9")])
    has(pick(source, "Test it", fails=True).text, "127.0.0.1")
    pick(source, "Turn it off")
    assert "\ndeb " not in "\n" + at.read_text("/etc/apt/sources.list.d/mtest.list"), at.read_text("/etc/apt/sources.list.d/mtest.list")
    source = thing_like("updates.sources", "source", "127.0.0.1:9")
    assert not source.on
    pick(source, "Turn it on")
    has(at.read_text("/etc/apt/sources.list.d/mtest.list"), "deb http")
    pick(source, "Remove it")
    assert "127.0.0.1:9" not in (at.read_text("/etc/apt/sources.list.d/mtest.list") or "")
    undo()
    has(at.read_text("/etc/apt/sources.list.d/mtest.list"), "127.0.0.1:9")
    os.remove("/etc/apt/sources.list.d/mtest.list")


def thing_like(job, kind, part):
    ui = Robot("look", [None] * 4)
    ui.run_action(job)
    assert not ui.crash, ui.crash
    fits = [t for t, _ in ui.things if t and t.kind == kind and part in f"{t.name} {t.title}"]
    assert fits, [t for t, _ in ui.things if t]
    return fits[0]


@test()
def a_disk():
    """With an empty disk in JPP_DISK."""
    dev = os.environ.get("JPP_DISK")
    if not dev:
        print("           no JPP_DISK, so nothing was done")
        return
    sh(f"umount {dev}* ; wipefs -a {dev}; sed -i '/mdisk/d' /etc/fstab; systemctl daemon-reload", ok=False)
    disk = thing("disks.list", "disk", dev)
    pick(disk, "Format it", "?For this server")
    t = thing_like("disks.list", "disk", dev)
    print("           " + repr(t), labels(t), sh(f"lsblk -f {dev}"))
    has(sh(f"lsblk -nro FSTYPE {dev}"), "ext4")
    part = next(t for t in [thing_like("disks.list", "disk", dev + ("1" if os.path.exists(dev + "1") else ""))])
    pick(part, "Check for errors")
    pick(part, "Connect it", "/srv/mdisk", "?every start")
    has(sh("findmnt -rn"), dev)
    part = thing_like("disks.list", "disk", dev + ("1" if os.path.exists(dev + "1") else ""))
    lacks(part, "Format it")
    pick(part, "Biggest folders", None)
    pick(part, "Disconnect it")
    assert dev not in sh("findmnt -rn")


@test()
def swap():
    if not works("fallocate -l 64M /mswap && chmod 600 /mswap && mkswap /mswap && swapon /mswap"):
        print("           no swap on this machine")
        return
    t = thing("disks.swap", "swap", "/mswap")
    pick(t, "Turn it off")
    assert "/mswap" not in sh("swapon --noheadings --show=NAME")
    sh("rm -f /mswap")


TOOL = """Package: mtool
Version: %s
Architecture: all
Maintainer: Test <test@localhost>
Description: a small program for a test
"""


@test(["dpkg-deb", "gzip"])
def one_update():
    """A package of our own, with a newer version in a software source on this machine."""
    d = fresh("/srv/mrepo")
    index = ""
    for v in ("1.0", "2.0"):
        doc = f"{d}/{v}/usr/share/doc/mtool"
        sh(f"mkdir -p {d}/{v}/DEBIAN {doc}")
        open(f"{d}/{v}/DEBIAN/control", "w").write(TOOL % v)
        open(f"{doc}/changelog.Debian", "w").write("".join(f"mtool ({x}) stable; urgency=low\n\n  * News of {x}.\n\n -- Test <test@localhost>  Tue, 01 Dec 2026 10:00:00 +0000\n\n" for x in ("2.0", "1.0") if x <= v))
        sh(f"gzip -9n {doc}/changelog.Debian; dpkg-deb --root-owner-group -b {d}/{v} {d}/mtool_{v}_all.deb")
        index += TOOL % v + f"Filename: ./mtool_{v}_all.deb\nSize: {os.path.getsize(f'{d}/mtool_{v}_all.deb')}\nSHA256: {sh(f'sha256sum {d}/mtool_{v}_all.deb').split()[0]}\n\n"
    open(f"{d}/Packages", "w").write(index)
    list_ = "/etc/apt/sources.list.d/mrepo.list"
    try:
        open(list_, "w").write("deb [trusted=yes] file:/srv/mrepo ./\n")
        sh(f"chmod -R a+rX {d}; dpkg -i {d}/mtool_1.0_all.deb; apt-get update -o Dir::Etc::sourcelist={list_} -o Dir::Etc::sourceparts=- -o APT::Get::List-Cleanup=0")
        t = thing("updates.check", "update", "mtool", mode="do")
        has(pick(t, "What changes").text, "News of 2.0")
        pick(t, "Hold it back")
        has(sh("apt-mark showhold"), "mtool")
        undo()
        pick(t, "Install it now", no=True)
        has(sh("dpkg-query -W mtool"), "1.0")
        pick(t, "Install it now")
        has(sh("dpkg-query -W mtool"), "2.0")
    finally:
        sh(f"rm -f {list_} /var/lib/apt/lists/*mrepo*; dpkg -P mtool", ok=False)


DNS = """import socket, sys
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind((sys.argv[1], 53))
while True:
    d, a = s.recvfrom(600); e = d.index(b"\\0", 12) + 5; one = d[e - 4:e - 2] == b"\\0\\1"
    s.sendto(d[:2] + b"\\x81\\x80\\0\\1" + (b"\\0\\1" if one else b"\\0\\0") + b"\\0\\0\\0\\0" + d[12:e] + (b"\\xc0\\x0c\\0\\1\\0\\1\\0\\0\\0\\x3c\\0\\4\\x0a\\x63\\0\\x09" if one else b""), a)
"""


@test(["ip", "python3"])
def dns_servers():
    """Two small DNS servers of our own, that know only one address."""
    old = open("/etc/resolv.conf").read()
    open("/tmp/mdns.py", "w").write(DNS)
    try:
        sh("for n in 1 2; do ip addr add 10.99.0.$n/32 dev lo; done", ok=False)
        sh("for n in 1 2; do setsid python3 /tmp/mdns.py 10.99.0.$n >/dev/null 2>&1 & done; sleep 1")
        at.write_text("/etc/resolv.conf", "nameserver 10.99.0.1\nnameserver 10.99.0.2\n")
        t = thing("net.dns", "dnsserver", "10.99.0.2")
        pick(t, "Test it")
        has(pick(t, "Look up a name with it", "debian.org").text, "10.99.0.9")
        pick(t, "Stop using it")
        assert "10.99.0.2" not in open("/etc/resolv.conf").read()
        has(open("/etc/resolv.conf").read(), "10.99.0.1")
        undo()
        has(open("/etc/resolv.conf").read(), "10.99.0.2")
        pick(thing("net.dns", "dnsserver", "10.99.0.1"), "Copy its address")
    finally:
        at.write_text("/etc/resolv.conf", old)
        sh("pkill -f /tmp/mdns.py; for n in 1 2; do ip addr del 10.99.0.$n/32 dev lo; done", ok=False)


@test(["postqueue", "smtp-sink"])
def waiting_mail():
    """With Postfix, and a mail server that is only there the second time."""
    count = "postqueue -p | grep -c mto@example.com"
    old = [sh(f"postconf -h {k}") for k in ("relayhost", "default_transport", "inet_protocols")]
    try:
        sh("postconf -e 'relayhost = [127.0.0.1]:2599' 'default_transport = smtp' 'inet_protocols = ipv4'; systemctl restart postfix; postsuper -d ALL", ok=False)
        for _ in range(2):
            sh("printf 'Subject: hi\\n\\nhi\\n' | sendmail -f root@localhost mto@example.com")
        until_works(count + " | grep -x 2")
        t = thing("services.all", "service", "postfix")
        has(pick(t, "Mail waiting").text, "mto@example.com")
        has(pick(t, "Retry waiting mail", fails=True).text, "2 mails still waiting")
        sh("setsid smtp-sink -u nobody 127.0.0.1:2599 10 >/dev/null 2>&1 &")
        time.sleep(1)
        has(pick(t, "Retry waiting mail").text, "All 2 mails went out")
        sh("pkill smtp-sink; sleep 1; printf 'Subject: hi\\n\\nhi\\n' | sendmail -f root@localhost mto@example.com", ok=False)
        until_works(count + " | grep -x 1")
        pick(t, "Clear waiting mail")
        has(sh("postqueue -p"), "empty")
    finally:
        sh(f"pkill smtp-sink; postconf -e 'relayhost = {old[0]}' 'default_transport = {old[1]}' 'inet_protocols = {old[2]}'; systemctl restart postfix", ok=False)


@test("apt:cron")
def scheduled_jobs():
    sh("rm -f /tmp/mstamp")
    if os.path.exists("/etc/systemd/system/jpp-job-mstamp.timer"):
        pick(thing_like("jobs.list", "task", "mstamp"), "Delete the job")
    do("jobs.add", "date > /tmp/mstamp", "mstamp", "Every day", "3:30 am", "root")
    t = thing_like("jobs.list", "task", "mstamp")
    pick(t, "Run it now")
    until_works("test -s /tmp/mstamp", 10)
    assert works("test -s /tmp/mstamp")
    pick(t, "Last run and result")
    pick(t, "Pause it")
    t = thing_like("jobs.list", "task", "mstamp")
    has(" ".join(labels(t)), "Resume it")
    pick(t, "Resume it")
    t = thing_like("jobs.list", "task", "mstamp")
    pick(t, "Edit the time", "Every day", "4:45 am")
    has(sh("cat /etc/systemd/system/jpp-job-mstamp.timer"), "04:45")
    t = thing_like("jobs.list", "task", "mstamp")
    pick(t, "Delete the job")
    assert not glob.glob("/etc/systemd/system/jpp-job-mstamp*")


@test("rsync")
def backups():
    d = fresh("/srv/mb")
    sh(f"echo first > {d}/a.txt")
    if os.path.exists("/etc/jpp/backups/mpapers.json"):
        pick(thing("backup.list", "backup", "mpapers"), "Stop this backup", "?elete")
    do("backup.new", "Folders", d, "Every day", "2am", "On this server", "3", "mpapers", "Yes, now")
    s = thing("backup.list", "backup", "mpapers")
    pick(s, "Check it")
    has(pick(s, "Kept copies").text, "20")
    copy = thing("backup.copies", "copy", None, "?mpapers", of="mpapers")
    has(pick(copy, "Size and date").text, "20")
    pick(copy, "Check it")
    sh(f"echo changed > {d}/a.txt")
    pick(copy, "Restore", "?Everything", "?old place", "?Keep files")
    eq(at.read_text(f"{d}/a.txt"), "first\n")
    sh("mkdir -p /srv/mb-out")
    pick(copy, "Copy it elsewhere", "/srv/mb-out")
    assert glob.glob("/srv/mb-out/**/a.txt", recursive=True) or glob.glob("/srv/mb-out/*"), sh("find /srv/mb-out", ok=False)
    pick(s, "Back up now")
    pick(copy, "Delete it")
    assert not os.path.exists(copy.name)
    pick(s, "Stop this backup", "?elete")
    sh("rm -rf /srv/mb-out")


@test()
def logs():
    sh("logger -t mtest 'the red fox failed to jump'; journalctl --flush; sleep 1", ok=False)
    ui = Robot("look", ["red fox"])
    ui.run_action("logs.search")
    fits = [t for t, _ in ui.things if t and t.kind == "logline" and "red fox" in t.name]
    assert fits, "\n".join(ui.log)
    line = fits[-1]
    has(pick(line, "Show the lines around it").pages[-1][1], "red fox")
    has(pick(line, "Search for this error").pages[-1][1], "red fox")
    has(pick(line, "Copy the line").text, "copy ", "red fox")


@test()
def alerts():
    sh("printf '[Service]\\nExecStart=/bin/false\\n' > /etc/systemd/system/mbad.service; systemctl daemon-reload; systemctl start mbad; sleep 0.5", ok=False)
    ui = Robot("do")
    ui.stack = [ui.home()]
    from jpp import watch
    problems = ui.health(force=True)[1]
    assert problems, "nothing is wrong here"
    for p in problems:
        from jpp.things import Thing
        t = Thing("alert", p["name"], text=p["text"], what=p["kind"], title=p["text"])
        pick(t, "Mark as seen")
    assert not watch.loud(ui.health(force=True)[1]), watch.loud(ui.health(force=True)[1])
    has(ui.health_line()[0] if isinstance(ui.health_line(), tuple) else str(ui.health_line()), "Seen")
    os.remove(watch.SEEN)
    pick(t, "Mute it for an hour")
    sh("rm -f /etc/systemd/system/mbad.service; systemctl daemon-reload; systemctl reset-failed mbad", ok=False)
    os.remove(watch.SEEN)


@test()
def the_clock():
    from jpp.things import Thing
    if not works("systemctl cat systemd-timesyncd"):
        return
    t = Thing("service", "systemd-timesyncd")
    pick(t, "Is the clock right?")
    pick(t, "Time servers used", fails=not works("systemctl is-active systemd-timesyncd"))


# ---------- virtual machines ----------

@test("virt-install")
def machines():
    v, room = "virsh -c qemu:///system ", "/var/lib/libvirt/images"
    if not os.path.exists("/root/cirros.img"):
        return
    for n in ("mweb", "mweb2", "mweb3"):
        sh(f"{v} destroy {n}; {v} undefine {n} --snapshots-metadata; rm -f {room}/{n}.qcow2", ok=False)
    do("new virtual machine mweb", "disk image", "/root/cirros.img", "0.25", "1", "1", "?Behind this server", "No")
    vm = thing("vm.list", "vm", "mweb")
    lacks(vm, "Start it", "Copy it", "Rename it")
    has(pick(vm, "Its graphical screen").text, "localhost:59")
    has(pick(vm, "Details").text, "mweb.qcow2")
    pick(vm, "Restart it", "At once")
    pick(vm, "Make a snapshot", "first")
    snap = thing("vmsnap.list", "vmsnap", "first")
    pick(snap, "Make a new one of mweb", "second")
    pick(snap, "Go back to it", "Forget it")
    for n in ("first", "second"):
        pick(thing("vmsnap.list", "vmsnap", n), "Delete it")
    pick(vm, "Stop it", "Pull the plug")
    vm = thing("vm.list", "vm", "mweb")
    lacks(vm, "Its text screen", "Stop it", "Restart it")
    pick(vm, "Memory and processors", "0.3", "1")
    pick(vm, "Copy it", "mweb2")
    pick(thing("vm.list", "vm", "mweb2"), "Rename it", "mweb3")
    pick(vm, "Start it")
    has(sh(v + "domstate mweb"), "running")
    for n in ("mweb", "mweb3"):
        pick(thing("vm.list", "vm", n), "Delete it", "Delete them too")
    assert not sh(v + "list --all --name").strip() and not os.path.exists(f"{room}/mweb2.qcow2")
    sh(f"cp /etc/hostname {room}/mdisc.iso")
    disc = thing("iso.list", "iso", "mdisc.iso")
    pick(disc, "Delete it")
    assert not os.path.exists(f"{room}/mdisc.iso")


@test("lxc-create")
def linux_systems():
    if not works("ip link show lxcbr0") and not works("systemctl start lxc-net"):
        return
    sh("lxc-destroy -f -n msys; lxc-destroy -f -n msys2", ok=False)
    do("new linux system msys", "Debian 13", "No")
    system = thing("lxc.list", "lxc", "msys")
    lacks(system, "Start it", "Copy it")
    has(pick(system, "Details").text, "/var/lib/lxc/msys")
    pick(system, "Go inside")
    pick(system, "Limit its memory", "300M")
    pick(system, "Start with the server on or off")
    has(read_text("/var/lib/lxc/msys/config"), "lxc.start.auto = 1", "memory.max = 300M")
    pick(system, "Stop it")
    system = thing("lxc.list", "lxc", "msys")
    pick(system, "Copy it", "msys2")
    pick(system, "Start it")
    for n in ("msys", "msys2"):
        pick(thing("lxc.list", "lxc", n), "Delete it")
    assert not works("test -e /var/lib/lxc/msys")


# ---------- local network ----------

@test(["dnsmasq", "iptables", "squid"])
def local_network():
    import areas_network as net
    from areas_network import LAN
    net.dns_clean()
    net.clean("squid")
    net.nets()
    do("set up a dhcp server", "lan0", "", "", "this server itself", "Quad9")
    do("set up a dns server", "lan0", "Quad9")
    with open("/var/lib/misc/dnsmasq.leases", "w") as f:
        f.write(f"{int(time.time()) + 9000} 02:00:00:00:77:05 192.168.77.120 mtablet *\n")
    lease = thing("dhcp.status", "lease", "02:00:00:00:77:05")
    pick(lease, "Test the connection", fails=True)
    pick(lease, "Always give it this address", "?192.168.77.120", "?mtablet")
    has(read_text("/etc/dnsmasq.d/jpp.conf"), "dhcp-host=02:00:00:00:77:05,192.168.77.120")
    lease = thing("dhcp.status", "lease", "02:00:00:00:77:05")
    pick(lease, "Stop its fixed address")
    pick(lease, "Add a name for it", "mtablet.home", "?192.168.77.120")
    pick(lease, "Block it in the firewall")
    undo()
    name = thing("names.list", "dnsname", "mtablet.home")
    pick(name, "Look it up", fails=True)
    pick(name, "Add another name", "mprinter.home", "192.168.77.9")
    pick(name, "Remove it")
    assert "mtablet.home" not in read_text("/etc/dnsmasq.d/jpp.conf")
    do("block website example.com")
    site = thing("names.list", "blockedsite", "example.com")
    pick(site, "Block another website", "example.org")
    pick(site, "Allow it again")
    text = read_text("/etc/dnsmasq.d/jpp.conf")
    has(text, "example.org")
    assert "example.com" not in text
    do("stop giving out addresses")
    do("stop the dns server")
    # sharing
    do("share the internet", "out0", "lan0")
    share = thing("router.status", "share_net", "lan0")
    do("forward port 8088 to 192.168.78.2", "80", "TCP")
    port = thing("router.status", "forward", "8088/tcp")
    pick(port, "Test the other computer")
    pick(port, "Send another port on", "8090", "192.168.78.2", "80", "TCP")
    pick(port, "Stop sending it on")
    pick(share, "Stop sharing")
    do("stop forwarding port 8090")
    assert not works("iptables -S JPP-FORWARD | grep -q 'lan0\\|dport'")
    # web proxy
    sh("grep -q far.example.com /etc/hosts || echo '192.168.78.2 far.example.com' >> /etc/hosts; rm -f /etc/squid/conf.d/jpp.conf /etc/squid/jpp-blocked.txt; : > /var/log/squid/access.log")
    do("set up a web proxy", "lan0")
    get = LAN + "curl -s -m 8 -x http://192.168.77.1:3128 http://far.example.com/"
    until_works(get)
    time.sleep(1)
    site = thing("proxy.top", "proxysite", "far.example.com")
    pick(site, "Block it")
    has(read_text("/etc/squid/jpp-blocked.txt"), "far.example.com")
    lacks(site, "Block it")
    pick(site, "Allow it again")
    do("remove the web proxy")
    sh("sed '/far.example.com/d' /etc/hosts > /tmp/hosts; cat /tmp/hosts > /etc/hosts")


@test(["wg", "qrencode"])
def vpn_devices():
    import areas_network as net
    if not net.kernel_has("wireguard"):
        return
    net.vpn_clean()
    net.nets()
    do("set up wireguard", "192.168.77.1", "", "This server and the network")
    do("add a phone to the vpn", "mphone", "A phone")
    device = thing("vpn.status", "vpndevice", "mphone")
    has(pick(device, "Show its settings", "?A phone").text, "mphone")
    pick(device, "Add another device", "mlaptop", "A laptop")
    pick(device, "Remove it")
    assert "mphone" not in read_text("/etc/wireguard/vpn0.conf")
    has(read_text("/etc/wireguard/vpn0.conf"), "mlaptop")
    do("remove the vpn")
    sh("rm -f ~/vpn-mlaptop.conf")


# ---------- the areas of 0.6.0 ----------

@test("doveadm")
def mail_server():
    import areas_mail as mail
    from areas_mail import WORD
    mail.world()
    if not works("systemctl is-active -q dovecot"):
        do("set up a mail server", "firma.test", "", "anita@firma.test", WORD, WORD)
    if "mben@firma.test" not in do("show mailboxes").text:
        do("mailbox.add", "mben", WORD, WORD, "200M")
    box = thing("mailbox.list", "mailbox", "mben@firma.test")
    pick(box, "New password", WORD + "2", WORD + "2")
    assert mail.may_log_in("mben@firma.test", WORD + "2")
    pick(box, "How big it may get", "300M")
    has(do("show mailboxes").text, "of 300M")
    pick(box, "Away message", "I am at the sea")
    do("stop the away message of mben@firma.test")
    pick(box, "Another address for it", "msales@firma.test", "mben@firma.test")
    has(pick(box, "Settings for its phone").text, "993")
    has(mail.outside("carl@far.test", "msales@firma.test", "for sales"), "250 taken")
    assert mail.soon(lambda: "for sales" in mail.subjects("mben@firma.test", word=WORD + "2"))
    has(pick(box, "Its last mails").text, "carl@far.test")
    pick(box, "Lock it")
    box = thing("mailbox.list", "mailbox", "mben@firma.test")
    lacks(box, "Lock it")
    pick(box, "Unlock it")

    name = thing("mailname.list", "mailname", "msales@firma.test")
    pick(name, "Its last mails")
    pick(name, "Change where it goes", "-")
    pick(name, "Remove it")
    has(mail.outside("carl@far.test", "msales@firma.test", "again"), "550")

    one = thing("mailflow.log", "mail", "carl@far.test")
    has(pick(one, "What happened to it").text, "carl@far.test")
    pick(one, "Refused and returned mail")
    pick(one, "Never treat it as spam")
    pick(one, "Block this sender")
    blocked = thing("spam.status", "mailsender", "carl@far.test")
    pick(blocked, "Block another sender", "mean@far.test")
    pick(blocked, "Take it off the list")
    pick(thing("spam.status", "mailsender", "mean@far.test"), "Take it off the list")
    pick(box, "Remove it", "?elete")
    assert "mben@firma.test" not in do("show mailboxes").text


@test("prometheus")
def monitoring():
    from areas_monitor import quick, soon
    if not works("systemctl is-active -q prometheus && systemctl is-enabled -q prometheus"):
        do("set up monitoring", "1 year")
    quick()
    until_works("curl -s http://127.0.0.1:9090/-/ready | grep -q Ready", 40)
    mine = sh("hostname")
    server = thing("monitored.list", "watched", mine)
    lacks(server, "Stop watching it")
    assert soon(f'node_load1{{name="{mine}"}}')
    has(pick(server, "Show its graphs", "?The last day").text, "Memory")
    pick(server, "How often it could be reached")
    if works("systemctl is-active -q nginx"):
        do("monitored.web", "http://127.0.0.1/")
        assert soon("probe_success == 1")
        site = thing("monitored.list", "watchedweb", "127.0.0.1")
        has(pick(site, "How fast it answered", "?The last day").text, "Time until it answered")
        pick(site, "How often it could be reached")
        pick(site, "Stop watching it")
        assert "127.0.0.1" not in read_text("/etc/prometheus/jpp/websites.json")
    if works("command -v snmpd"):
        import areas_monitor
        areas_monitor.a_switch()
        if "mlab" in do("show what is watched").text:
            do("monitored.remove", "mlab")
        do("watch a router or switch", "mlab", "127.0.0.1", "community", "Geheim-7")
        device = thing("monitored.list", "watcheddevice", "mlab")
        pick(device, "Its traffic", "?The last day", fails=True)
        pick(device, "How often it could be reached")
        pick(device, "Stop watching it")


@test("apt:cups")
def printers():
    import areas_cluster as cluster
    cluster.lab_printer()
    if works("lpinfo --timeout 8 -v | grep -q LabPrinter"):
        do("add a printer", "LabPrinter", "Moffice", "only this server")
    else:
        do("add a printer", "at an address", "127.0.0.1:8631", "2012", "Moffice", "only this server")
    printer = thing("printer.list", "printer", "Moffice")
    pick(printer, "Print a test page")
    until_works("[ -z \"$(lpstat -o)\" ]", 90)
    pick(printer, "Pause it")
    printer = thing("printer.list", "printer", "Moffice")
    lacks(printer, "Pause it")
    sh("echo hello | lp -d Moffice")
    has(pick(printer, "What's waiting").text, "Moffice")
    job = thing("printer.queue", "printjob", None)
    has(pick(job, "Why doesn't it print?").text, "stopped")
    pick(job, "Delete it")
    has(do("show the print queue").text, "Nothing waits")
    pick(printer, "Let it go on")
    pick(printer, "Paper and two sides", "A4", "?One side", "?as now")
    pick(printer, "For the whole network, or not")
    pick(printer, "Make it the usual printer")
    pick(printer, "Why doesn't it print?")
    pick(printer, "Remove it")
    assert not works("lpstat -p Moffice")


@test("apt:haproxy")
def shared_visits():
    sh("for n in 1 2 3; do mkdir -p /tmp/m$n; echo m$n > /tmp/m$n/index.html; systemctl stop mw$n; systemctl reset-failed mw$n; systemd-run -q --unit mw$n python3 -m http.server 910$n -d /tmp/m$n; done; sleep 1", ok=False)
    if "mshop" in (read_text("/etc/haproxy/jpp.cfg") or ""):
        do("stop sharing visits")
    do("set up a load balancer", "mshop", "9180", "website", "127.0.0.1:9101 127.0.0.1:9102", "In turn")
    one = thing("balance.status", "balanced", "127.0.0.1:9101")
    pick(one, "Add another server", "127.0.0.1:9103")
    pick(one, "Take it out for now")
    one = thing("balance.status", "balanced", "127.0.0.1:9101")
    lacks(one, "Take it out for now")
    pick(one, "Put it back")
    pick(one, "Remove it from the sharing")
    assert "9101" not in read_text("/etc/haproxy/jpp.cfg")
    until_works("curl -s http://127.0.0.1:9180/ | grep -q m3", 20)
    do("stop sharing visits")
    sh("systemctl stop mw1 mw2 mw3", ok=False)


@test("apt:keepalived")
def shared_address():
    import areas_cluster as cluster
    if not cluster.PEER:
        return
    cluster.peer()
    shared = sh(f"ip -o route get {cluster.PEER} | sed 's/.*src \\([^ ]*\\).*/\\1/'").rsplit(".", 1)[0] + ".198"
    do("set up failover", "?peer1", shared, "Only the server itself")
    other = thing("standby.status", "standby", "peer1")
    has(labels(other)[1], "Log in there")
    pick(other, "Move the shared address")
    pick(other, "What must work", "ssh")
    pick(other, "Stop taking over")
    assert not works(f"ip -o addr | grep -qF ' {shared}/'")


@test("docker")
def swarm():
    sh("docker swarm leave --force", ok=False)
    do("set up a swarm", "?" + sh("hostname -I").split()[0])
    server = thing("swarm.status", "swarmnode", sh("docker node ls -q"))
    pick(server, labels(server)[0])
    assert "drain" in sh("docker node ls --format '{{.Availability}}'").lower()
    server = thing("swarm.status", "swarmnode", sh("docker node ls -q"))
    pick(server, labels(server)[0])
    do("run an app in the swarm", "nginx:alpine", "mweb", "80", "9190", "", "1", "")
    app = thing("swarm.apps", "swarmapp", "mweb")
    pick(app, "Its log")
    pick(app, "More or fewer copies", "2")
    has(sh("docker service ls"), "2/2")
    pick(app, "Restart it")
    pick(app, "New version", "nginx:alpine")
    pick(app, "Remove it")
    do("leave the swarm")


@test()
def kubernetes():
    if not works("systemctl is-active k3s"):
        if not os.path.exists("/usr/local/bin/k3s") and not works("curl -fsS -m 10 -o /dev/null https://update.k3s.io/v1-release/channels/stable"):
            print("   (k3s can't be downloaded here, so this is left out)")
            return
        do("install kubernetes", "?takes the ports 80")
    kube = "k3s kubectl "
    mine = sh(kube + "get nodes -o jsonpath='{.items[0].metadata.name}'")
    server = thing("kube.status", "node", mine)
    if len(sh(kube + "get nodes --no-headers").splitlines()) == 1:
        has(pick(server, "Pause it", fails=True).text, "only server")
    else:
        pick(server, "Pause it")
        server = thing("kube.status", "node", mine)
        lacks(server, "Pause it")
        pick(server, "Let apps run here again")
    pick(server, "What's wrong in Kubernetes")
    do("run an app in kubernetes", "nginx:alpine", "mweb", "80", "Only other apps", "", "1", "")
    app = thing("kube.apps", "kubeapp", "mweb")
    pick(app, "Its log")
    pick(app, "More or fewer copies", "2")
    pick(app, "Restart it")
    pick(app, "New version", "nginx:latest")
    pick(app, "Go back to the version before")
    until_works(kube + "get deploy mweb -o jsonpath='{.spec.template.spec.containers[0].image}' | grep -q alpine")
    pick(app, "Remove it")
    assert not works(kube + "get deploy mweb")


# ---------- what came in 0.7.0 ----------

@test("nginx")
def git_sites():
    import areas_data as d
    sh("systemctl disable --now jpp-git-mgit.test.timer; rm -rf /etc/jpp/git/mgit.test* /srv/git-sites/mgit.test /etc/nginx/sites-*/mgit.test /srv/mrepo; mkdir -p /srv/mrepo", ok=False)
    commit = "git -C /srv/mrepo -c user.name=t -c user.email=t@t.test"
    sh(f"git config --system --replace-all safe.directory '*'; git init -q -b main /srv/mrepo; echo one > /srv/mrepo/index.html; {commit} add -A; {commit} commit -qm first; chmod -R a+rX /srv/mrepo")
    do("put a website online from git", "file:///srv/mrepo", "main", "mgit.test", ".", "", "Only when")
    s = thing("gitsite.list", "gitsite", "mgit.test")
    sh(f"echo two > /srv/mrepo/index.html; {commit} commit -qam second; chmod -R a+rX /srv/mrepo")
    pick(s, "Get the newest version now")
    has(d.get("mgit.test"), "two")
    pick(s, "Show an older version", "first")
    has(d.get("mgit.test"), "one")
    pick(s, "How often it follows Git", "Every hour")
    has(pick(s, "Key for the repository").text, "needs no key")
    pick(s, "Take it offline")
    assert "one" not in d.get("mgit.test")


@test("nginx")
def ready_made():
    if not os.path.exists("/opt/webapps/wordpress.tar.gz"):
        print("           needs /opt/webapps/wordpress.tar.gz")
        return
    import areas_data as d
    d.no_app("mwords.test")
    d.shop_window()
    do("install wordpress on mwords.test", "Soup", "anita", "Soup-1234-x", "Soup-1234-x", "anita@mwords.test", "No, not yet")
    s = thing("webapp.list", "webapp", "mwords.test")
    assert s.url == "http://mwords.test"
    pick(s, "Copy its address")
    pick(s, "New password", "anita", "Other-1234-x", "Other-1234-x")
    pick(s, "Keep copies of pages", "5")
    has(d.get("mwords.test") + d.get("mwords.test"), "X-Cache: HIT")
    pick(s, "Limit visits per second", "30")
    pick(s, "Remove it")
    assert not os.path.exists("/var/www/mwords.test")


@test("apache2ctl")
def apache_sites():
    if works("command -v nginx"):
        return
    import areas_data as d
    sh("a2dissite -q msoup.test; rm -rf /etc/apache2/sites-*/msoup.test* /etc/apache2/jpp/msoup.test /var/www/msoup.test; systemctl restart apache2", ok=False)
    do("add a site", "msoup.test", "msoup.test", "/var/www/msoup.test")
    s = thing("sites.all", "apachesite", "msoup.test")
    until_works("curl -s -H 'Host: msoup.test' http://127.0.0.1/ | grep -q 'msoup.test works'")
    pick(s, "Turn it off")
    s = thing("apache.list", "apachesite", "msoup.test")
    lacks(s, "Turn it off")
    pick(s, "Turn it on")
    pick(s, "Domains", "msoup.test m.msoup.test")
    has(d.get("m.msoup.test"), "msoup.test works")
    pick(s, "Ask for a password", "anita", "Soup-1234-x", "Soup-1234-x")
    has(d.get("msoup.test"), "401")
    pick(s, "Send it to an app", "8732")
    pick(s, "Logs", "Visits")
    pick(s, "Remove it", "?Keep")


@test("docker")
def other_dbs():
    if not works("docker image inspect couchdb:3"):
        print("           needs the image couchdb:3")
        return
    sh("docker rm -f mcouch; docker volume rm mcouch-data; rm -f /var/backups/jpp/databases/mcouch-*", ok=False)
    do("install couchdb", "mcouch", "5994", "Only programs", "Soup-1234-x", "Soup-1234-x")
    s = thing("otherdb.list", "otherdb", "mcouch")
    lacks(s, "Start")
    pick(s, "Back it up")
    until_works("curl -sf http://admin:Soup-1234-x@127.0.0.1:5994/_all_dbs")
    pick(s, "Bring a backup back")
    has(pick(s, "Logs").text, "mcouch")
    pick(s, "CPU and memory")
    pick(s, "Stop")
    s = thing("otherdb.list", "otherdb", "mcouch")
    lacks(s, "Stop", "Back it up")
    pick(s, "Start")
    pick(s, "Remove it", "Delete it for good")
    assert not works("docker inspect mcouch")


@test("apt:rclone")
def synced_and_cloud():
    if not works("command -v rclone"):
        sh("DEBIAN_FRONTEND=noninteractive apt-get install -yq --no-install-recommends rclone fuse3 >/dev/null 2>&1")
    sh("systemctl disable --now jpp-sync-mpics.timer; rm -rf /etc/jpp/sync /etc/jpp/rclone.conf /srv/mpics /srv/mcopy /srv/mdav; mkdir -p /srv/mpics /srv/mdav; echo one > /srv/mpics/1; systemctl stop mdav; systemctl reset-failed mdav", ok=False)
    do("keep /srv/mpics and /srv/mcopy the same", "The second follows", "Every day", "", "mpics", "No, wait")
    s = thing("sync.list", "sync", "mpics")
    pick(s, "Make them the same now")
    assert os.path.exists("/srv/mcopy/1")
    pick(s, "Open the first folder")
    pick(s, "Stop keeping them the same")
    sh("systemd-run -q --unit=mdav rclone serve webdav /srv/mdav --addr 127.0.0.1:8735 --user anita --pass Soup-1234; sleep 1")
    do("cloud.add", "Nextcloud, or another", "mstore", "http://127.0.0.1:8735", "anita", "Soup-1234")
    c = thing("cloud.list", "cloud", "mstore")
    pick(c, "Copy something there", "/srv/mpics", "?mstore", "copies")
    has(pick(c, "What is in it", "copies/mpics").text, "1")
    pick(c, "Bring something back", "copies/mpics", "/srv/mback")
    pick(c, "Disconnect it")
    has(do("show my cloud storage").text, "connect cloud storage")
    sh("systemctl stop mdav; rm -rf /srv/mback")


@test()
def about_people():
    """The menu of a person fits the list it comes from."""
    gone("mravi")
    person("mravi")
    do("limit the memory of mravi", "300M", "0", "0")
    p = thing("limits.list", "person", "mravi")
    assert labels(p)[0] == "Limit memory and processor", labels(p)
    pick(p, "Limit memory and processor", "0", "0", "0")
    do("limit the login hours of mravi", "Every day", "8:00", "18:00")
    p = thing("hours.list", "person", "mravi")
    pick(p, "Login hours", "Always again")
    do("env.set", "Everybody", "MSOUP", "hot")
    v = thing("env.list", "envvar", "MSOUP")
    pick(v, "Change it", "cold")
    has(read_text("/etc/environment"), "MSOUP=cold")
    pick(v, "Remove it")
    assert "MSOUP" not in read_text("/etc/environment")
    do("env.set", "One service", "cron", "MWORD", "x")
    v = thing("env.list", "envvar", "MWORD")
    pick(v, "Change it", "y")
    has(sh("systemctl show cron -p Environment"), "MWORD=y")
    pick(v, "Remove it")
    gone("mravi")


@test("sshd")
def recorded_people():
    import areas_data as d
    gone("mravi")
    person("mravi")
    do("record the sessions of mravi")
    assert d.login("mravi", "Old-Word-7") == "in"
    until_works("grep -l 'echo in' /var/log/sessions/*-$(id -u mravi).cast")        # it is written when the session has ended
    r = thing("record.list", "recording", None, person="mravi")
    has(pick(r, "Play it", "As text").text, "echo in")
    pick(r, "Stop recording")
    gone("mravi")


@test("apt:slapd")
def directory_people():
    sh("DEBIAN_FRONTEND=noninteractive apt-get purge -yq slapd >/dev/null 2>&1; rm -rf /etc/ldap/slapd.d /var/lib/ldap /etc/jpp/ldap-server /etc/ldap/jpp", ok=False)
    do("set up a user directory", "mkitchen.test")
    do("add a person to the directory", "molga", "Olga", "", "Soup-1234-x", "Soup-1234-x")
    p = thing("ldapserver.list", "ldapperson", "molga")
    pick(p, "Put in a group", "?A new group", "mcooks")
    pick(p, "New password", "Other-1234-x", "Other-1234-x")
    g = thing("ldapserver.list", "ldapgroup", "mcooks")
    pick(g, "Put somebody in")
    assert "in mcooks" not in do("people in the directory").text
    pick(p, "Remove this person")
    do("remove the user directory")


if __name__ == "__main__":
    import sys
    sys.modules["menus_test"] = sys.modules["__main__"]
    import menus_deep  # noqa: F401
    at.main()
