"""Websites, databases, files and people: the jobs that came in 0.7.0, for real. JPP_PEER=ADDRESS is a second server,
where root may log in from here with a key. Without it, some tests are left out."""

import json
import os
import re
import time

from areas_monitor import PEER, peer
from really import do, eq, has, person, read_text, sh, test, undo, until_works, works, write_text


def site(name="tempo.test", page="<h1>Soup of the day</h1>"):
    """A small site in nginx, as j++ makes it."""
    root = f"/var/www/{name}"
    sh(f"rm -rf {root} /etc/nginx/jpp/{name} /etc/nginx/sites-*/{name}; rm -f /etc/nginx/conf.d/jpp-limit-* /etc/nginx/conf.d/jpp-cache.conf; mkdir -p {root}; systemctl reload-or-restart nginx", ok=False)
    do("add a site", name, name, root)
    write_text(f"{root}/index.html", page)
    return root


def get(name, path="/", more=""):
    time.sleep(0.4)                 # nginx needs a moment until all its workers know the new settings
    return sh(f"curl -s -i -m 20 {more} -H 'Host: {name}' 'http://127.0.0.1{path}'", ok=False)


# ---------- websites ----------

@test("nginx")
def pages_kept():
    root = site()
    sh("rm -rf /srv/slow; mkdir -p /srv/slow; cat > /srv/slow/app.py <<'X'\nimport http.server, time\nclass H(http.server.BaseHTTPRequestHandler):\n    def do_GET(self):\n        self.send_response(200); self.end_headers(); self.wfile.write(str(time.time_ns()).encode())\n"
       "    def log_message(self, *a): pass\nhttp.server.HTTPServer(('127.0.0.1', 8731), H).serve_forever()\nX")
    sh("systemctl reset-failed slowapp; systemctl stop slowapp", ok=False)
    sh("systemd-run -q --unit=slowapp python3 /srv/slow/app.py; sleep 1")
    do("send a site to an app", "tempo.test", "8731")
    a, b = get("tempo.test").splitlines()[-1], get("tempo.test").splitlines()[-1]
    assert a != b, "it must be fresh each time before"
    do("turn on caching for a site", "tempo.test", "5")
    a, b = get("tempo.test").splitlines()[-1], get("tempo.test").splitlines()[-1]
    eq(a, b, "a copy")
    has(get("tempo.test"), "X-Cache: HIT")
    assert get("tempo.test", more="-H 'Cookie: session=1'").splitlines()[-1] != b, "somebody who is logged in gets a fresh page"
    do("clear the site cache")
    assert get("tempo.test").splitlines()[-1] != b
    do("turn off caching for a site", "tempo.test", "Stop keeping")
    a, b = get("tempo.test").splitlines()[-1], get("tempo.test").splitlines()[-1]
    assert a != b, "off again"
    undo()
    has(get("tempo.test") + get("tempo.test"), "X-Cache: HIT")
    sh("systemctl stop slowapp", ok=False)
    assert root


@test("nginx")
def visits_limited():
    site()
    do("limit visits per second", "tempo.test", "2")
    time.sleep(0.5)
    codes = sh("for i in $(seq 20); do curl -s -o /dev/null -w '%{http_code}\\n' -H 'Host: tempo.test' http://127.0.0.1/; done")
    has(codes, "200", "429")
    do("sitefast.limit", "tempo.test", "Take the limit away")
    time.sleep(0.5)
    codes = sh("for i in $(seq 20); do curl -s -o /dev/null -w '%{http_code}\\n' -H 'Host: tempo.test' http://127.0.0.1/; done")
    assert "429" not in codes
    undo()
    do("sitefast.limit", "tempo.test", "Take the limit away")


@test("nginx")
def own_error_page():
    site()
    do("make an own error page", "tempo.test", "wasn't found", "No soup here", "Try the start page.")
    page = get("tempo.test", "/nothing")
    has(page, "404", "No soup here", "Try the start page.")
    do("sites.errorpage", "tempo.test", "wasn't found", "Show the usual page")
    assert "No soup here" not in get("tempo.test", "/nothing")
    undo()
    has(get("tempo.test", "/nothing"), "No soup here")


@test("nginx")
def php_values():
    if not works("ls /etc/php/*/fpm"):
        do("install php")
    root = site()
    do("let a site use php", "tempo.test")
    write_text(f"{root}/info.php", "<?php echo ini_get('upload_max_filesize'), ' ', ini_get('post_max_size'), ' ', ini_get('memory_limit');")
    do("php upload limit", "77")
    has(get("tempo.test", "/info.php"), "77M 85M")
    do("php memory limit", "300")
    has(get("tempo.test", "/info.php"), "77M 85M 300M")
    sh("head -c 70000000 /dev/zero > /tmp/big.bin")
    code = sh("curl -s -o /dev/null -w '%{http_code}' -F f=@/tmp/big.bin -H 'Host: tempo.test' http://127.0.0.1/info.php")
    eq(code, "200", "a big upload")
    sh("rm /tmp/big.bin")
    undo()
    undo()
    assert "77M" not in get("tempo.test", "/info.php")


@test("nginx")
def site_from_git():
    if not works("command -v git"):
        sh("DEBIAN_FRONTEND=noninteractive apt-get install -yq git >/dev/null 2>&1")
    sh("systemctl disable --now jpp-git-git.test.timer; rm -rf /etc/jpp/git/git.test* /srv/git-sites/git.test /etc/nginx/sites-*/git.test /srv/repo /srv/repo.git", ok=False)
    commit = "git -C /srv/repo -c user.name=t -c user.email=t@t.test"
    sh(f"git init -q -b main /srv/repo; mkdir -p /srv/repo/public; echo one > /srv/repo/public/index.html; {commit} add -A; {commit} commit -qm first; git clone -q --bare /srv/repo /srv/repo.git; chmod -R a+rX /srv/repo.git; git config --system --replace-all safe.directory '*'")
    push = f"{commit} commit -qam again; git -C /srv/repo push -q /srv/repo.git main"
    do("put a website online from git", "file:///srv/repo.git", "main", "git.test", "public", "", "Every hour")
    has(get("git.test"), "200 OK", "one")
    has(get("git.test", "/../.git/config"), "40")
    has(do("show the sites from git").text, "git.test", "first", "every 60 minutes")
    sh(f"echo two > /srv/repo/public/index.html; {push}")
    do("get the newest version from git", "git.test")
    has(get("git.test"), "two")
    do("show an older version from git", "first")
    has(get("git.test"), "one")
    undo()
    has(get("git.test"), "two")
    sh(f"echo three > /srv/repo/public/index.html; {push}; systemctl start jpp-git-git.test.service")
    has(get("git.test"), "three")
    do("how often does the site follow git", "Every 5 minutes")
    has(read_text("/etc/systemd/system/jpp-git-git.test.timer"), "5min")
    has(do("show the deploy key", "git.test").text, "needs no key")
    # a command after each version, and a version that fails
    sh("systemctl stop jpp-git-git.test.timer")
    do("take a site from git offline", "git.test")
    assert "three" not in get("git.test")
    undo()
    has(get("git.test"), "three")
    do("take a site from git offline", "git.test")
    do("put a website online from git", "file:///srv/repo.git", "main", "git.test", ".", "test ! -e broken && tr a-z A-Z < public/index.html > out.html", "Only when")
    has(get("git.test", "/out.html"), "THREE")
    sh(f"touch /srv/repo/broken; git -C /srv/repo add -A; echo four > /srv/repo/public/index.html; {push}")
    has(do("get the newest version from git", "git.test", fails=True).text, "the version before stays")
    has(get("git.test", "/out.html"), "THREE")
    do("take a site from git offline", "git.test")
    ui = do("put a website online from git", "file:///srv/nowhere.git", "main", "none.test", ".", "", "Only when", fails=True)
    has(ui.text, "no repository at that address")
    assert not os.path.exists("/etc/nginx/sites-enabled/none.test")


# ---------- the database server ----------

def maria(line, db=""):
    return sh(f"mariadb -N -B {db}", data=line, ok=False)


def pg(line, db="postgres"):
    return sh(f"cd /; runuser -u postgres -- psql -XAt {db}", data=line, ok=False)


ENGINES = (("MariaDB", maria, "/etc/mysql/mariadb.conf.d", "cnf"), ("PostgreSQL", pg, "", "conf"))


def pgconf():
    return sh("ls -d /etc/postgresql/*/main | tail -1") + "/conf.d"


@test(("mariadb", "psql"))
def database_memory():
    for name, ask, _, _ in ENGINES:
        do("db.tune", "?" + name, "Another amount", "100")
        got = ask("SELECT @@innodb_buffer_pool_size DIV 1048576;" if name == "MariaDB" else "SHOW shared_buffers;")
        has(got, "100")
        undo()
        got = ask("SELECT @@innodb_buffer_pool_size DIV 1048576;" if name == "MariaDB" else "SHOW shared_buffers;")
        assert "100" not in got, got


@test(("mariadb", "psql"))
def database_encryption():
    for name, ask, folder, end in ENGINES:
        do("db.tls", "?" + name, "?j++ makes one", "Nobody must")
        has(ask("SHOW VARIABLES LIKE 'have_ssl';") if name == "MariaDB" else ask("SHOW ssl;"), "YES" if name == "MariaDB" else "on")
    maria("CREATE OR REPLACE USER tlsy@'127.0.0.1' IDENTIFIED BY 'Word-12345';")
    has(sh("mariadb -h 127.0.0.1 -u tlsy -pWord-12345 --ssl-ca=/etc/jpp/database-mysql/cert.pem --skip-ssl-verify-server-cert -NBe \"SHOW STATUS LIKE 'Ssl_cipher'\""), "TLS")
    pg("DROP ROLE IF EXISTS tlsy; CREATE ROLE tlsy LOGIN PASSWORD 'Word-12345';")
    has(sh("PGPASSWORD=Word-12345 psql 'host=127.0.0.1 user=tlsy dbname=postgres sslmode=require' -Atc 'select ssl from pg_stat_ssl where pid = pg_backend_pid()'"), "t")
    maria("DROP USER tlsy@'127.0.0.1';")
    pg("DROP ROLE tlsy;")
    for name, *_ in ENGINES:
        do("db.tls", "?" + name, "Turn it off again")


@test(("mariadb", "psql"))
def database_on_another_disk():
    sh("rm -rf /srv/disk2 /var/lib/mysql.old /var/lib/postgresql/*/main.old; mkdir -p /srv/disk2")
    maria("CREATE DATABASE IF NOT EXISTS movie; CREATE OR REPLACE TABLE movie.t (a INT); INSERT INTO movie.t VALUES (7);")
    pg("CREATE DATABASE movie;")
    pg("DROP TABLE IF EXISTS t; CREATE TABLE t (a INT); INSERT INTO t VALUES (7);", "movie")
    for name, where in (("MariaDB", "/srv/disk2/maria"), ("PostgreSQL", "/srv/disk2/pg")):
        do("db.move", "?" + name, where)
        if name == "MariaDB":
            eq(maria("SELECT @@datadir;"), where + "/")
            eq(maria("SELECT a FROM movie.t;"), "7")
        else:
            eq(pg("SHOW data_directory;"), where)
            eq(pg("SELECT a FROM t;", "movie"), "7")
        undo()
        eq(maria("SELECT a FROM movie.t;") if name == "MariaDB" else pg("SELECT a FROM t;", "movie"), "7")
        assert not os.path.exists(where)
    maria("DROP DATABASE movie;")
    pg("DROP DATABASE movie;")


@test(("mariadb", "psql"))
def database_newer():
    for name in ("MariaDB", "PostgreSQL"):
        has(do("db.upgrade", "?" + name, fails=True).text, f"You have {name}")


@test(("nginx", "apt:adminer"))
def database_page():
    sh("rm -f /etc/nginx/sites-*/databases*; systemctl reload nginx", ok=False)
    do("a web page to manage databases", "8090", "10.9.0.0/16")
    until_works("curl -sf http://127.0.0.1:8090/ | grep -qi adminer", 10)
    maria("CREATE OR REPLACE USER pagey@localhost IDENTIFIED BY 'Word-12345'; GRANT ALL ON *.* TO pagey@localhost;")
    page = sh("rm -f /tmp/cj; curl -sL -c /tmp/cj -b /tmp/cj http://127.0.0.1:8090/ --data 'auth[driver]=server&auth[server]=localhost&auth[username]=pagey&auth[password]=Word-12345&auth[db]='")
    has(page, "information_schema")
    code = sh("curl -s -o /dev/null -w '%{http_code}' http://$(hostname -I | awk '{print $1}'):8090/")
    eq(code, "403", "somebody from elsewhere")
    has(do("db.web", "Show its address").text, ":8090")
    do("db.web", "Take the page away")
    time.sleep(0.5)
    assert not works("curl -sf -m 3 http://127.0.0.1:8090/")
    maria("DROP USER pagey@localhost;")


@test("redis-cli")
def redis_settings():
    sh("sed -i '/jpp.conf/d; /^# settings of j++/d' /etc/redis/redis.conf; rm -f /etc/redis/jpp.conf; systemctl restart redis-server; sleep 1; redis-cli set soup good")
    do("limit the memory of redis", "50", "It forgets what")
    until_works("redis-cli ping | grep -q PONG")
    has(sh("redis-cli config get maxmemory; redis-cli config get maxmemory-policy"), "52428800", "allkeys-lru")
    do("set a redis password", "Soup-1234-x", "Soup-1234-x")
    until_works("redis-cli -a Soup-1234-x ping 2>/dev/null | grep -q PONG")
    has(sh("redis-cli get soup", ok=False), "NOAUTH")
    has(sh("redis-cli -a Soup-1234-x get soup 2>/dev/null"), "good")
    eq(sh("stat -c %a /etc/redis/jpp.conf"), "640")
    do("redis.password", "No password any more")
    until_works("redis-cli ping | grep -q PONG")
    has(sh("redis-cli get soup"), "good")
    do("redis.memory", "0")
    until_works("redis-cli ping | grep -q PONG")
    eq(sh("redis-cli config get maxmemory | tail -1"), "0")


@test(("mariadb", "psql"))
def live_copy():
    if not PEER:
        return
    peer()
    far = f"ssh -o BatchMode=yes root@{PEER} "
    for name, ask, _, _ in ENGINES:
        mine = name == "MariaDB"
        maria("DROP DATABASE IF EXISTS lively;") if mine else pg("DROP DATABASE IF EXISTS lively;")
        there = (lambda line: sh(far + "mariadb -NB", data=line, ok=False)) if mine else (lambda line: sh(far + "'cd /; runuser -u postgres -- psql -XAt lively'", data=line, ok=False))
        maria("CREATE DATABASE lively; CREATE TABLE lively.t (a INT); INSERT INTO lively.t VALUES (1);") if mine else (pg("CREATE DATABASE lively;"), pg("CREATE TABLE t (a INT); INSERT INTO t VALUES (1);", "lively"))
        do("dbcopy.setup", "?" + name, "?peer1")
        eq(there("SELECT a FROM lively.t;" if mine else "SELECT a FROM t;"), "1")
        has(do("dbcopy.status", "?" + name).text, "peer1", "the same as here")
        maria("INSERT INTO lively.t VALUES (2);") if mine else pg("INSERT INTO t VALUES (2);", "lively")
        time.sleep(2)
        eq(there("SELECT max(a) FROM lively.t;" if mine else "SELECT max(a) FROM t;"), "2")
        bad = there("INSERT INTO t VALUES (3);") if not mine else ""
        assert mine or "read-only" in bad, bad
        has(do("dbcopy.setup", "?" + name, fails=True).text, "has a live copy on peer1 already")
        do("dbcopy.remove", "?" + name)
        maria("INSERT INTO lively.t VALUES (4);") if mine else pg("INSERT INTO t VALUES (4);", "lively")
        time.sleep(1)
        eq(there("SELECT max(a) FROM lively.t;" if mine else "SELECT max(a) FROM t;"), "2", "on its own now")
        there("INSERT INTO lively.t VALUES (9);" if mine else "INSERT INTO t VALUES (9);")
        eq(there("SELECT max(a) FROM lively.t;" if mine else "SELECT max(a) FROM t;"), "9", "and it takes changes")
        sh(far + ("\"mariadb -e 'DROP DATABASE lively'\"" if mine else "\"cd /; runuser -u postgres -- dropdb lively\""))
        maria("DROP DATABASE lively;") if mine else pg("DROP DATABASE lively;")


@test("docker")
def other_databases():
    sh("docker rm -f mongodb couchdb; docker volume rm mongodb-data couchdb-data; rm -f /var/backups/jpp/databases/mongodb-* /var/backups/jpp/databases/couchdb-*", ok=False)
    image = sh("docker images --format '{{.Repository}}:{{.Tag}}' | grep -m1 ^mongo:", ok=False)
    if image:
        do("install mongodb", "mongodb", "27017", "Only programs", "Soup-1234-x", "Soup-1234-x")
        ask = "docker exec mongodb mongosh --quiet -u admin -p Soup-1234-x --eval "
        sh(ask + "'db.getSiblingDB(\"kitchen\").soups.insertOne({name: \"tomato\"})'")
        has(sh(ask + "'db.getSiblingDB(\"kitchen\").soups.findOne()'"), "tomato")
        has(do("is mongodb running").text, "MongoDB", "runs", "27017")
        do("back up mongodb", "mongodb")
        sh(ask + "'db.getSiblingDB(\"kitchen\").soups.drop()'")
        do("restore mongodb", "?mongodb")
        has(sh(ask + "'db.getSiblingDB(\"kitchen\").soups.findOne()'"), "tomato")
        do("remove mongodb", "?mongodb", "Keep it")
        assert works("docker volume inspect mongodb-data")
    if works("docker image inspect couchdb:3"):
        do("install couchdb", "couchdb", "5984", "Others too", "10.9.0.0/16", "Soup-1234-x", "Soup-1234-x")
        until_works("curl -sf http://admin:Soup-1234-x@127.0.0.1:5984/_all_dbs", 30)
        has(sh("iptables -S DOCKER-USER"), "-s 10.9.0.0/16 -p tcp", "5984 -j RETURN", "5984 -j DROP")
        sh("curl -sf -X PUT http://admin:Soup-1234-x@127.0.0.1:5984/soups")
        do("otherdb.backup", "?couchdb")
        until_works("curl -sf http://admin:Soup-1234-x@127.0.0.1:5984/_all_dbs", 30)
        sh("curl -sf -X DELETE http://admin:Soup-1234-x@127.0.0.1:5984/soups")
        do("otherdb.restore", "?couchdb")
        until_works("curl -sf http://admin:Soup-1234-x@127.0.0.1:5984/_all_dbs", 30)
        has(sh("curl -s http://admin:Soup-1234-x@127.0.0.1:5984/_all_dbs"), "soups")
        do("otherdb.remove", "?couchdb", "Delete it for good")
        assert not works("docker volume inspect couchdb-data") and "10.9.0.0" not in sh("iptables -S DOCKER-USER")


# ---------- files ----------

@test("gpg")
def locked_files():
    sh("rm -rf /srv/lock; mkdir -p /srv/lock/album; echo soup > /srv/lock/recipe.txt; echo one > '/srv/lock/album/a b.txt'")
    do("encrypt /srv/lock/recipe.txt", "Soup-1234-x", "Soup-1234-x", "Keep the open one")
    assert "soup" not in sh("strings /srv/lock/recipe.txt.gpg || cat -v /srv/lock/recipe.txt.gpg", ok=False)
    sh("mv /srv/lock/recipe.txt /srv/lock/old.txt")
    has(do("decrypt /srv/lock/recipe.txt.gpg", "Wrong-1234-x", fails=True).text, "password is wrong")
    assert not os.path.exists("/srv/lock/recipe.txt")
    do("decrypt /srv/lock/recipe.txt.gpg", "Soup-1234-x")
    eq(read_text("/srv/lock/recipe.txt"), "soup\n")
    undo()
    assert not os.path.exists("/srv/lock/recipe.txt")
    do("encrypt /srv/lock/album", "Soup-1234-x", "Soup-1234-x", "Move it to the Trash")
    assert not os.path.exists("/srv/lock/album")
    do("decrypt /srv/lock/album.tar.gz.gpg", "Soup-1234-x")
    eq(read_text("/srv/lock/album/a b.txt"), "one\n")


@test()
def checksums_and_doubles():
    sh("rm -rf /srv/twice; mkdir -p /srv/twice/x; head -c 200000 /dev/urandom > /srv/twice/a; touch -d '2 days ago' /srv/twice/a; cp /srv/twice/a /srv/twice/x/b; echo small > /srv/twice/c")
    good = sh("sha256sum /srv/twice/a").split()[0]
    has(do("checksum of /srv/twice/a", "").text, good, "SHA-256", "MD5")
    has(do("files.checksum", "/srv/twice/a", good).text, "It is the same")
    has(do("files.checksum", "/srv/twice/a", "0" * 64, fails=True).text, "NOT THE SAME")
    has(do("duplicate files in /srv/twice", "Show them").text, "/srv/twice/a", "/srv/twice/x/b", "2 times")
    do("duplicate files in /srv/twice", "Keep the oldest")
    assert os.path.exists("/srv/twice/a") and not os.path.exists("/srv/twice/x/b")
    has(do("duplicate files in /srv/twice").text, "No file in /srv/twice is there twice")


@test()
def file_from_the_internet():
    sh("rm -rf /srv/web /srv/got; mkdir -p /srv/web /srv/got; echo soup > '/srv/web/my soup.txt'; systemctl stop smallweb; systemctl reset-failed smallweb", ok=False)
    sh("systemd-run -q --unit=smallweb --working-directory=/srv/web python3 -m http.server 8732 --bind 127.0.0.1; sleep 1")
    good = sh("sha256sum '/srv/web/my soup.txt'").split()[0]
    do("files.fetch", "http://127.0.0.1:8732/my%20soup.txt", "/srv/got", good)
    eq(read_text("/srv/got/my soup.txt"), "soup\n")
    has(do("files.fetch", "http://127.0.0.1:8732/my%20soup.txt", "/srv/got", "1" * 64, fails=True).text, "checksum is NOT the same")
    eq(sh("ls /srv/got"), "my soup.txt", "the wrong one isn't kept")
    has(do("files.fetch", "http://127.0.0.1:8732/none.txt", "/srv/got", "", fails=True).text, "no file at that address")
    sh("systemctl stop smallweb")


@test()
def protected_files():
    sh("chattr -i /srv/safe.txt; rm -f /srv/safe.txt; echo stay > /srv/safe.txt", ok=False)
    if not works("chattr +i /srv/safe.txt && chattr -i /srv/safe.txt"):
        print("   (no file can be protected here)")
        return
    do("protect /srv/safe.txt against changes")
    assert not works("rm -f /srv/safe.txt") and not works("echo no >> /srv/safe.txt")
    do("files.protect", "/srv/safe.txt")
    assert works("echo yes >> /srv/safe.txt")
    has(do("files.protect", "/etc", fails=True).text, "must stay changeable")


# ---------- folders that stay the same, the cloud ----------

def tree(path):
    return sh(f"cd {path} && find . -path ./.jpp-old -prune -o -type f -print | sort | xargs -r cat")


@test("apt:unison")
def synced_folders():
    sh("systemctl disable --now jpp-sync-pics.timer jpp-sync-both.timer jpp-sync-far.timer; rm -rf /etc/jpp/sync /srv/pics /srv/copy /srv/both; mkdir -p /srv/pics/a /srv/copy; echo one > /srv/pics/a/1; echo two > /srv/pics/2; echo mine > /srv/copy/own", ok=False)
    do("keep /srv/pics and /srv/copy the same", "The second follows", "Every day", "", "pics", "Yes, now")
    eq(tree("/srv/copy"), "two\none")
    has(sh("find /srv/copy/.jpp-old -type f"), "/own")
    has(do("which folders are kept the same").text, "pics", "/srv/copy", "done")
    sh("sleep 1.1; rm /srv/pics/2; echo new > /srv/pics/a/1")           # rsync looks at size and second
    do("sync the folders now", "pics")
    eq(tree("/srv/copy"), "new")
    sh("mv /srv/pics /srv/pics.gone; mkdir /srv/pics")
    has(do("sync.now", "pics", fails=True).text, "is empty, so I did nothing")
    eq(tree("/srv/copy"), "new", "an empty first folder deletes nothing")
    has(do("which folders are kept the same").text, "FAILED")
    sh("rmdir /srv/pics; mv /srv/pics.gone /srv/pics")
    do("stop syncing a folder", "pics")
    has(do("which folders are kept the same").text, "None yet")
    undo()
    assert works("systemctl is-enabled jpp-sync-pics.timer")
    do("sync.remove", "pics")
    # both ways
    do("sync.new", "/srv/pics", "On this server", "/srv/both", "Both ways", "Every day", "", "both", "Yes, now")
    sh("echo from-b > /srv/both/b; echo from-a > /srv/pics/z")
    do("sync.now", "both")
    eq(tree("/srv/both"), tree("/srv/pics"))
    has(tree("/srv/pics"), "from-b", "from-a")
    sh("rm /srv/both/b")
    do("sync.now", "both")
    assert "from-b" not in tree("/srv/pics")
    do("sync.remove", "both")


@test("ssh")
def synced_to_a_server():
    if not PEER:
        return
    peer()
    far = f"ssh -o BatchMode=yes root@{PEER} "
    sh(f"systemctl disable --now jpp-sync-far.timer; rm -rf /etc/jpp/sync /srv/pics; mkdir -p /srv/pics; echo one > /srv/pics/1; {far} rm -rf /srv/farcopy", ok=False)
    do("sync.new", "/srv/pics", "On another server", "?peer1", "/srv/farcopy", "The second follows", "Every day", "", "far", "Yes, now")
    eq(sh(far + "cat /srv/farcopy/1"), "one")
    sh("echo two > /srv/pics/1")
    do("sync.now", "far")
    eq(sh(far + "cat /srv/farcopy/1"), "two")
    do("sync.remove", "far")
    do("sync.new", "/srv/pics", "On another server", "?peer1", "/srv/farcopy", "Both ways", "Every day", "", "far", "Yes, now")
    sh(far + "'echo back > /srv/farcopy/3'")
    do("sync.now", "far")
    eq(read_text("/srv/pics/3"), "back\n")
    do("sync.remove", "far")


def in_the_cloud(add, bucket):
    """Everything that can be done with one storage. add: the answers that connect it."""
    sh("systemctl disable --now jpp-sync-up.timer jpp-cloud-store; rm -rf /etc/jpp/sync /etc/jpp/rclone.conf /srv/pics /srv/from-cloud /etc/systemd/system/jpp-cloud-store.service; mkdir -p /srv/pics/sub; echo one > /srv/pics/1; echo two > /srv/pics/sub/2", ok=False)
    has(do("show my cloud storage").text, "connect cloud storage")
    ui = do("cloud.add", *add, fails=True)
    assert "is connected as store" in ui.text, ui.text
    eq(sh("stat -c %a /etc/jpp/rclone.conf"), "600")
    has(do("show my cloud storage").text, "store", "works")
    do("copy /srv/pics to the cloud", "?store", f"{bucket}copies")
    has(do("cloud.files", "?store", f"{bucket}copies/pics").text, "sub/", "1")
    do("bring something back from the cloud", "?store", f"{bucket}copies/pics", "/srv/from-cloud")
    eq(tree("/srv/from-cloud/pics"), "one\ntwo")
    undo()
    assert not os.path.exists("/srv/from-cloud/pics")
    has(do("cloud.get", "?store", f"{bucket}nothing-there", "/srv/from-cloud", fails=True).text, "BAD")
    do("sync.new", "/srv/pics", "In the cloud", "?store", f"{bucket}up", "The second follows", "Every day", "", "up", "Yes, now")
    sh("rm /srv/pics/1; echo three > /srv/pics/3")
    do("sync.now", "up")
    ls = do("cloud.files", "?store", f"{bucket}up").text
    assert re.search(r"(?m)^\s*3\s", ls) and not re.search(r"(?m)^\s*1\s", ls), ls
    has(do("disconnect the cloud storage", "?store", fails=True).text, "still used by up")
    do("sync.remove", "up")
    if works("test -c /dev/fuse"):
        do("cloud.mount", "?store", "/mnt/store", bucket.strip("/"))
        eq(read_text("/mnt/store/up/3"), "three\n")
        do("cloud.mount", "?store")
        assert not works("mountpoint -q /mnt/store")
    do("disconnect the cloud storage", "?store")
    has(do("show my cloud storage").text, "connect cloud storage")


@test("apt:rclone")
def cloud_webdav():
    if not works("command -v rclone"):
        sh("DEBIAN_FRONTEND=noninteractive apt-get install -yq --no-install-recommends rclone fuse3 >/dev/null 2>&1")
    sh("systemctl stop davserver; systemctl reset-failed davserver; rm -rf /srv/dav; mkdir -p /srv/dav", ok=False)
    sh("systemd-run -q --unit=davserver rclone serve webdav /srv/dav --addr 127.0.0.1:8733 --user anita --pass Soup-1234; sleep 1")
    in_the_cloud(["Nextcloud, or another", "store", "http://127.0.0.1:8733", "anita", "Soup-1234"], "")
    has(do("cloud.add", "Nextcloud, or another", "bad", "http://127.0.0.1:8733", "anita", "Wrong-1234", fails=True).text, "doesn't accept that login")
    assert "bad" not in (read_text("/etc/jpp/rclone.conf") or "")
    sh("systemctl stop davserver")


@test("docker")
def cloud_s3():
    if not works("docker image inspect zenko/cloudserver"):
        print("   (no S3 server here to try)")
        return
    sh("docker rm -f s3; docker run -d --name s3 -p 127.0.0.1:9777:8000 -e S3BACKEND=mem -e REMOTE_MANAGEMENT_DISABLE=1 -e SCALITY_ACCESS_KEY_ID=anitakey -e SCALITY_SECRET_ACCESS_KEY=Soup-1234-x zenko/cloudserver", ok=False)
    until_works("curl -sf -X PUT --aws-sigv4 aws:amz:us-east-1:s3 --user anitakey:Soup-1234-x http://127.0.0.1:9777/bucket", 60)
    in_the_cloud(["Another one that speaks S3", "store", "http://127.0.0.1:9777", "anitakey", "Soup-1234-x"], "bucket/")
    has(do("cloud.add", "Another one that speaks S3", "bad", "http://127.0.0.1:9777", "anitakey", "Wrong-1234", fails=True).text, "doesn't accept that login")
    sh("docker rm -f s3")


# ---------- people ----------

def totp(secret):
    """The code that the app on the phone shows."""
    import base64
    import hashlib
    import hmac
    import struct
    d = hmac.new(base64.b32decode(secret + "=" * (-len(secret) % 8)), struct.pack(">Q", int(time.time()) // 30), hashlib.sha1).digest()
    o = d[-1] & 15
    return f"{(struct.unpack('>I', d[o:o + 4])[0] & 0x7fffffff) % 1000000:06d}"


def login(name, word, code="", line="echo in", more=""):
    """A real login over SSH, that answers what it is asked."""
    write_text("/tmp/answer.sh", f"#!/bin/sh\ncase \"$1\" in *erification*) echo '{code}';; *) echo '{word}';; esac\n")
    os.chmod("/tmp/answer.sh", 0o755)
    return sh(f"SSH_ASKPASS=/tmp/answer.sh SSH_ASKPASS_REQUIRE=force setsid -w timeout 20 ssh {more} -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o PubkeyAuthentication=no "
              f"-o NumberOfPasswordPrompts=1 {name}@127.0.0.1 {line} </dev/null", ok=False)


@test("sshd")
def two_steps():
    from areas_test import gone
    gone("ravi", "mona")
    sh("sed -i '/pam_google_auth/d' /etc/pam.d/sshd; rm -f /etc/ssh/sshd_config.d/40-jpp*; systemctl reload ssh", ok=False)
    person("ravi")
    person("mona")
    eq(login("ravi", "Old-Word-7"), "in")
    ui = do("two-step login for ravi")
    secret = re.search(r"type this into the app: (\w+)", ui.text).group(1)
    spare = re.findall(r"\b\d{8}\b", ui.text)
    assert len(spare) >= 3, ui.text
    assert login("ravi", "Old-Word-7", "000000") != "in", "a wrong code"
    eq(login("ravi", "Old-Word-7", totp(secret)), "in", "the right code")
    time.sleep(31)              # only three tries in half a minute
    assert login("ravi", "Wrong", spare[0]) != "in"
    eq(login("ravi", "Old-Word-7", spare[1]), "in", "a spare code")
    time.sleep(31)
    assert login("ravi", "Old-Word-7", spare[1]) != "in", "a spare code works once"
    eq(login("mona", "Old-Word-7"), "in", "others log in as before")
    has(do("who has two-step login").text, "password and code", "only the password")
    do("turn off two-step login for ravi")
    eq(login("ravi", "Old-Word-7"), "in")
    assert "google" not in read_text("/etc/pam.d/sshd")
    gone("ravi", "mona")


@test("sshd")
def login_hours():
    from areas_test import gone
    gone("ravi")
    person("ravi")
    now = time.localtime()
    a, b = (now.tm_hour + 2) % 24, (now.tm_hour + 3) % 24
    do("limit the login hours of ravi", "Every day", f"{a}:00", f"{b}:00")
    assert login("ravi", "Old-Word-7") != "in", "outside the hours"
    has(do("show login hours").text, "ravi", f"{a:02d}:00 to {b:02d}:00")
    do("hours.set", "ravi", "Every day", f"{(now.tm_hour - 1) % 24}:00", f"{a}:00")
    eq(login("ravi", "Old-Word-7"), "in", "inside the hours")
    do("hours.set", "ravi", "Always again")
    has(do("show login hours").text, "Everybody can log in")
    gone("ravi")


@test("sshd")
def person_limits():
    from areas_test import gone
    gone("ravi")
    person("ravi")
    uid = sh("id -u ravi")
    do("limit the memory of ravi", "200M", "50", "30")
    has(sh(f"systemctl show user-{uid}.slice -p MemoryMax,CPUQuotaPerSecUSec,TasksMax"), "MemoryMax=209715200", "500ms", "TasksMax=30")
    out = login("ravi", "Old-Word-7", line="\"python3 -c 'x = bytearray(400000000); print(len(x))'\"")
    assert "400000000" not in out, out
    has(do("what does each person use").text, "ravi", "memory 200M", "processor 50%")
    do("limits.set", "ravi", "0", "0", "0")
    has(sh(f"systemctl show user-{uid}.slice -p MemoryMax"), "infinity")
    undo()
    has(sh(f"systemctl show user-{uid}.slice -p MemoryMax"), "209715200")
    do("limits.set", "ravi", "0", "0", "0")
    gone("ravi")


@test("sshd")
def recordings():
    from areas_test import gone
    gone("ravi")
    sh("rm -rf /var/log/sessions", ok=False)
    person("ravi")
    do("record the sessions of ravi")
    write_text("/tmp/typed", "echo so$((40+2))up\nexit\n")
    out = sh("SSH_ASKPASS=/tmp/answer.sh SSH_ASKPASS_REQUIRE=force setsid -w timeout 20 ssh -tt -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o PubkeyAuthentication=no ravi@127.0.0.1 < /tmp/typed", ok=False) \
        if login("ravi", "Old-Word-7") == "in" else ""
    has(out, "This session is recorded", "so42up")
    ui = do("show recorded sessions")
    has(ui.text, "Recorded: ravi", "ravi")
    has(do("play a recorded session", "login", "As text").text, "so42up")
    eq(sh("stat -c %a /var/log/sessions; stat -c %a /var/log/sessions/*.cast | sort -u"), "700\n600")
    assert not works("runuser -u ravi -- ls /var/log/sessions")
    has(sh("python3 -I /usr/lib/jpp/jpp/record.py --play $(ls /var/log/sessions/*.cast | tail -1) 50"), "so42up", "(the end)")
    write_text("/tmp/up.txt", "carried\n")
    sh("SSH_ASKPASS=/tmp/answer.sh SSH_ASKPASS_REQUIRE=force setsid -w scp -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o PubkeyAuthentication=no /tmp/up.txt ravi@127.0.0.1:x.txt </dev/null")
    eq(read_text("/home/ravi/x.txt"), "carried\n", "copying goes on working")
    until_works("grep -l sftp-server /var/log/sessions/*.cast")          # it is written a moment later
    do("stop recording ravi")
    n = sh("ls /var/log/sessions | wc -l")
    eq(login("ravi", "Old-Word-7"), "in")
    eq(sh("ls /var/log/sessions | wc -l"), n)
    gone("ravi")


@test()
def environment():
    old = read_text("/etc/environment") or ""
    do("set an environment variable", "Everybody", "SOUP", "of the day")
    has(sh("su - root -c env"), "SOUP=of the day")
    undo()
    eq(read_text("/etc/environment") or "", old)
    do("env.set", "One service", "cron", "MY_TOKEN", "abc%d")
    has(sh("systemctl show cron -p Environment"), "MY_TOKEN=abc%d")
    text = do("show environment variables").text
    has(text, "MY_TOKEN", "(hidden)")
    assert "abc%d" not in text
    do("env.set", "One service", "cron", "COLOUR", "red")
    has(sh("systemctl show cron -p Environment"), "MY_TOKEN=abc%d", "COLOUR=red")
    do("remove an environment variable", "?COLOUR")
    do("env.remove", "?MY_TOKEN")
    assert "MY_TOKEN" not in sh("systemctl show cron -p Environment")


@test("sshd")
def copy_only_people():
    from areas_test import gone
    sh("umount /srv/sftp/*/*; sed -i '/j++ sftp/d' /etc/fstab; rm -rf /srv/sftp /srv/www2 /etc/ssh/sshd_config.d/50-jpp-sftp.conf; systemctl reload ssh", ok=False)
    gone("carry", "ravi")
    sh("mkdir -p /srv/www2; echo page > /srv/www2/index.html")
    do("add an sftp account", "carry", "Soup-1234-x", "Soup-1234-x", "A folder that is there", "/srv/www2")
    write_text("/tmp/batch", "ls\ncd www2\nput /tmp/batch up.txt\nls\n")
    assert login("carry", "Soup-1234-x") != "in", "no commands"
    out = sh("SSH_ASKPASS=/tmp/answer.sh SSH_ASKPASS_REQUIRE=force setsid -w sftp -o BatchMode=no -b - -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o PubkeyAuthentication=no carry@127.0.0.1 < /tmp/batch")
    has(out, "files", "www2", "index.html", "up.txt")
    assert "etc" not in out
    assert os.path.exists("/srv/www2/up.txt")
    has(do("who may only copy files").text, "carry", "www2")
    person("ravi")
    sh("echo hello > /home/ravi/note.txt; chown ravi: /home/ravi/note.txt")
    do("let ravi only copy files")
    assert login("ravi", "Old-Word-7") != "in"
    write_text("/tmp/batch", "ls files\n")
    has(sh("SSH_ASKPASS=/tmp/answer.sh SSH_ASKPASS_REQUIRE=force setsid -w sftp -o BatchMode=no -b - -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o PubkeyAuthentication=no ravi@127.0.0.1 < /tmp/batch"), "note.txt")
    do("allow normal login again for ravi")
    eq(login("ravi", "Old-Word-7"), "in")
    undo()
    assert login("ravi", "Old-Word-7") != "in"
    do("sftp.free", "?ravi")
    do("sftp.free", "?carry")
    eq(login("carry", "Soup-1234-x"), "in")
    assert "j++ sftp" not in read_text("/etc/fstab")
    gone("carry", "ravi")


# ---------- a directory for many servers ----------

@test("apt:slapd")
def own_directory():
    from areas_test import gone
    sh("DEBIAN_FRONTEND=noninteractive apt-get purge -yq slapd >/dev/null 2>&1; rm -rf /etc/ldap/slapd.d /var/lib/ldap /etc/jpp/ldap-server /etc/ldap/jpp", ok=False)
    ui = do("set up a user directory", "kitchen.test")
    word = re.search(r"Password\s+(\S+)", ui.text).group(1)
    has(do("people in the directory").text, "Nobody is in it yet")
    do("add a person to the directory", "olga", "Olga Süß", "olga@kitchen.test", "Soup-1234-x", "Soup-1234-x")
    who = "ldapwhoami -x -H ldap://127.0.0.1 -D uid=olga,ou=people,dc=kitchen,dc=test -w "
    has(sh(who + "Soup-1234-x"), "uid=olga")
    assert not works(who + "Wrong-1234")
    do("groups of the directory", "?olga", "?A new group", "cooks")
    text = do("people in the directory").text
    has(text, "olga", "Olga Süß", "olga@kitchen.test", "cooks")
    # nobody reads passwords, and nobody reads anything without a login
    assert "olga" not in sh("ldapsearch -x -LLL -H ldap://127.0.0.1 -b dc=kitchen,dc=test", ok=False)
    seen = sh(f"ldapsearch -x -LLL -H ldap://127.0.0.1 -D cn=reader,dc=kitchen,dc=test -w {word} -b dc=kitchen,dc=test uid=olga")
    assert "uid: olga" in seen and "userPassword" not in seen, seen
    do("new password in the directory", "?olga", "Other-1234-x", "Other-1234-x")
    assert works(who + "Other-1234-x") and not works(who + "Soup-1234-x")
    # this server asks it too, as others would
    cert = "/etc/jpp/directory-ca.crt"
    sh(f"cp $(find /etc/ldap /etc/jpp -name directory.crt | head -1) {cert}; chmod 644 {cert}")
    if works("command -v sssd"):
        name = sh("hostname -f", ok=False) or "localhost"
        do("connect to ldap", f"ldap://{name}", "dc=kitchen,dc=test", "cn=reader,dc=kitchen,dc=test", word, cert)
        until_works("id olga", 30)
        has(sh("id olga"), "cooks")
        do("directory.leave")
    do("ldapserver.member", "?olga", "cooks")
    assert "in cooks" not in do("people in the directory").text
    undo()
    do("remove a person from the directory", "?olga")
    assert not works(who + "Other-1234-x")
    undo()
    assert works(who + "Other-1234-x"), "with the password"
    has(do("people in the directory").text, "olga", "cooks")
    do("remove the user directory")
    assert not works("systemctl is-active slapd")
    has(do("people in the directory", fails=True).text, "set up a user directory")
    gone("olga")


# ---------- Apache ----------

@test("apache2ctl")
def sites_on_apache():
    if works("command -v nginx"):
        return
    sh("a2dissite -q soup.test; rm -rf /etc/apache2/sites-*/soup.test* /etc/apache2/jpp /var/www/soup.test; systemctl restart apache2", ok=False)
    has(do("web.install").text, "works with it too")
    do("add a site", "soup.test", "soup.test", "/var/www/soup.test")
    write_text("/var/www/soup.test/index.html", "soup of the day")
    has(get("soup.test"), "200 OK", "soup of the day")
    has(do("show my sites").text, "soup.test", "/var/www/soup.test")
    do("turn a site on or off", "?soup.test")
    assert "soup of the day" not in get("soup.test")
    undo()
    has(get("soup.test"), "soup of the day")
    do("change the domain of an apache site", "?soup.test", "soup.test www.soup.test")
    has(get("www.soup.test"), "soup of the day")
    do("ask for a password on a site", "?soup.test", "anita", "Soup-1234-x", "Soup-1234-x")
    has(get("soup.test"), "401")
    has(get("soup.test", more="-u anita:Soup-1234-x"), "soup of the day")
    do("sites.protect", "?soup.test", "Let everybody in")
    has(get("soup.test"), "soup of the day")
    do("let a site use php", "?soup.test")
    write_text("/var/www/soup.test/info.php", "<?php echo 6 * 7, ' soups';")
    has(get("soup.test", "/info.php"), "42 soups")
    sh("systemctl stop smallweb; systemctl reset-failed smallweb; mkdir -p /srv/web; echo from-the-app > /srv/web/index.html", ok=False)
    sh("systemd-run -q --unit=smallweb --working-directory=/srv/web python3 -m http.server 8732 --bind 127.0.0.1; sleep 1")
    do("send a site to an app", "?soup.test", "8732")
    has(get("soup.test"), "from-the-app")
    do("sites.proxy", "?soup.test", "Show its folder again")
    has(get("soup.test"), "soup of the day")
    has(do("check apache").text, "fine", "soup.test", "works")
    has(do("logs of an apache site", "?soup.test", "Visits").text, "GET /")
    do("remove a site", "?soup.test", "Put them in the trash")
    assert "soup of the day" not in get("soup.test") and not os.path.exists("/var/www/soup.test")
    has(do("turn on caching for a site", fails=True).text, "works only with nginx")
    sh("systemctl stop smallweb")


# ---------- what needs a whole machine ----------

@test("apt:tgt")
def network_disks():
    """This machine gives a disk, and uses it itself."""
    if not works("modprobe iscsi_tcp"):
        print("   (this kernel has no iSCSI)")
        return
    sh("iscsiadm -m node --logoutall=all; iscsiadm -m node -o delete; tgt-admin --force --delete ALL; rm -rf /etc/tgt/conf.d/jpp-* /srv/iscsi", ok=False)
    ui = do("give a disk over the network", "vault", "?A part of", "1", "127.0.0.1", "")
    word = re.search(r"Password\s+(\S+)", ui.text).group(1)
    has(do("show network disks").text, "vault", "nobody uses it")
    before = sh("lsblk -dno NAME")
    ui = do("connect a network disk", "127.0.0.1", "It asks for a name", "vault", "wrong-wrong-1", fails=True)
    has(ui.text, "doesn't accept that login")
    ui = do("connect a network disk", "127.0.0.1", "It asks for a name", "vault", word)
    until_works(f"[ \"$(lsblk -dno NAME | wc -l)\" -gt {len(before.split())} ]")
    disk = re.search(r"It is (/dev/\w+)", ui.text).group(1)
    sh(f"mkfs.ext4 -q {disk}; mkdir -p /mnt/vault; mount {disk} /mnt/vault; echo soup > /mnt/vault/x")
    has(do("show network disks").text, disk, "/mnt/vault", "used by 127.0.0.1")
    has(do("iscsi.disconnect", "?vault", fails=True).text, "still in use")
    has(do("iscsi.take", "?vault", fails=True).text, "uses it right now")
    sh("umount /mnt/vault")
    do("disconnect a network disk", "?vault")
    assert disk[5:] not in sh("lsblk -dno NAME").split()
    undo()
    until_works(f"test -b {disk}")
    do("iscsi.disconnect", "?vault")
    do("stop giving a disk", "Delete it for good")
    assert not os.path.exists("/srv/iscsi/vault.img")
    has(do("show network disks").text, "OFF")
    do("iscsi.disconnect", "?vault")
    has(do("show network disks").text, "None yet")


@test("apt:quota")
def disk_room():
    from areas_test import gone
    if not works("modprobe quota_v2"):
        print("   (this kernel can't count disk room)")
        return
    gone("ravi", "mona")
    person("ravi")
    ui = do("limit the disk room of ravi", "20M", fails=True)
    if "Limits need ext4 or xfs" in ui.text:
        print("   (the homes are on another kind of disk here)")
        return
    assert "say BAD" not in ui.text and "fail " not in ui.text, ui.text
    out = sh("runuser -u ravi -- dd if=/dev/zero of=/home/ravi/big bs=1M count=40", ok=False)
    has(out, "quota exceeded")
    sh("sync")
    has(do("show quotas").text, "ravi", "of 22 MB", "FULL")
    do("quota.set", "ravi", "200M")
    assert works("runuser -u ravi -- dd if=/dev/zero of=/home/ravi/big bs=1M count=40")
    do("quota.set", "ravi", "0")
    has(do("show quotas").text, "no limit")
    do("quota.set", "Everybody", "300M")
    person("mona")
    has(sh("grep ^QUOTAUSER /etc/adduser.conf"), "QUOTAUSER=")
    do("quota.set", "Everybody", "0")
    gone("ravi", "mona")


# ---------- ready-made sites ----------

def shop_window():
    """The makers' files from a small web server on this machine (/opt/webapps), as their own sites can't always be reached."""
    from jpp import webapps
    sh("systemctl stop makers; systemctl reset-failed makers", ok=False)
    sh("systemd-run -q --unit=makers --working-directory=/opt/webapps python3 -m http.server 8734 --bind 127.0.0.1; sleep 1")
    for k, f, s in (("wordpress", "wordpress.tar.gz", "sha1"), ("nextcloud", "nextcloud.tar.bz2", "sha256")):
        a = webapps.APPS[k]
        webapps.APPS[k] = (a[0], a[1], f"http://127.0.0.1:8734/{f}", f"http://127.0.0.1:8734/{f}.{s}", a[4])


def no_app(name):
    key = re.sub(r"\W", "_", name)
    sh(f"systemctl disable --now jpp-{name}.timer; rm -rf /etc/nginx/sites-*/{name} /var/www/{name} /srv/nextcloud/{name} /etc/jpp/webapps/{name}.json /etc/systemd/system/jpp-{name}.*; systemctl daemon-reload; systemctl reload nginx", ok=False)
    maria(f"DROP DATABASE IF EXISTS {key}; DROP USER IF EXISTS '{key}'@'localhost';")


@test(("nginx", "mariadb"))
def wordpress():
    if not os.path.exists("/opt/webapps/wordpress.tar.gz"):
        print("   (needs /opt/webapps/wordpress.tar.gz)")
        return
    no_app("words.test")
    shop_window()
    do("install wordpress on words.test", "Soup of the day", "anita", "Soup-1234-x", "Soup-1234-x", "anita@words.test", "No, not yet")
    page = get("words.test")
    has(page, "200 OK", "Soup of the day", "noindex")
    enter = "curl -s -o /dev/null -w '%{redirect_url}' -H 'Host: words.test' -b 'wordpress_test_cookie=WP%20Cookie%20check' --data 'log=anita&pwd={}&testcookie=1' http://127.0.0.1/wp-login.php"
    has(sh(enter.replace("{}", "Soup-1234-x", 1).replace("%{redirect_url}", "%{redirect_url}")), "wp-admin")
    has(do("show my ready-made sites").text, "words.test", "WordPress", "http://words.test")
    do("new wordpress password", "anita", "Other-1234-x", "Other-1234-x")
    has(sh(enter.replace("{}", "Other-1234-x", 1)), "wp-admin")
    assert "wp-admin" not in sh(enter.replace("{}", "Soup-1234-x", 1))
    has(do("webapp.password", "nobody-here", "Other-1234-x", "Other-1234-x", fails=True).text, "There are: anita")
    has(get("words.test", "/wp-config.php"), "200 OK")
    assert "DB_PASSWORD" not in get("words.test", "/wp-config.php")
    sh("mkdir -p /var/www/words.test/wp-content/uploads; echo '<?php echo 6*7;' > /var/www/words.test/wp-content/uploads/x.php")
    has(get("words.test", "/wp-content/uploads/x.php"), "403")
    do("remove wordpress", "?words.test")
    assert not os.path.exists("/var/www/words.test") and not maria("SHOW DATABASES LIKE 'words%';")
    save = sh("ls -dt /var/backups/jpp/webapps/words.test-* | head -1")
    has(sh(f"zcat {save}/database.sql.gz | grep -c 'Soup of the day'"), "1")


@test(("nginx", "mariadb"))
def nextcloud():
    if not os.path.exists("/opt/webapps/nextcloud.tar.bz2"):
        print("   (needs /opt/webapps/nextcloud.tar.bz2)")
        return
    no_app("cloud.test")
    shop_window()
    do("install nextcloud on cloud.test", "anita", "Soup-1234-xy-Kitchen", "Soup-1234-xy-Kitchen")
    has(get("cloud.test", "/status.php"), '"installed":true')
    sh("echo soup > /tmp/up.txt; curl -sf -u anita:Soup-1234-xy-Kitchen -T /tmp/up.txt -H 'Host: cloud.test' http://127.0.0.1/remote.php/dav/files/anita/up.txt")
    eq(sh("curl -sf -u anita:Soup-1234-xy-Kitchen -H 'Host: cloud.test' http://127.0.0.1/remote.php/dav/files/anita/up.txt"), "soup")
    has(get("cloud.test", "/config/config.php"), "404")
    assert works("systemctl is-active jpp-cloud.test.timer") and works("systemctl start jpp-cloud.test.service")
    has(do("show my ready-made sites").text, "cloud.test", "Nextcloud")
    do("uninstall nextcloud", "?cloud.test")
    assert "installed" not in get("cloud.test", "/status.php")


@test(("nginx", "mariadb"))
def any_web_app():
    sh("rm -rf /srv/mine; mkdir -p /srv/mine/app-1.0 /opt/webapps; echo '<?php echo 6 * 7, \" soups\";' > /srv/mine/app-1.0/index.php; tar czf /opt/webapps/app.tar.gz -C /srv/mine app-1.0")
    no_app("own.test")
    shop_window()
    ui = do("install a ready-made website", "Another one", "http://127.0.0.1:8734/app.tar.gz", "own.test")
    has(ui.text, "Database    own_test")
    has(get("own.test"), "42 soups")
    word = re.search(r"(?m)^\s*Password\s+(\S+)", ui.text).group(1)
    assert works(f"mariadb -u own_test -p{word} own_test -e 'SELECT 1'")
    do("remove a ready-made website", "?own.test")


@test("nginx")
def wild_certificate():
    """With Pebble (the test version of Let's Encrypt) and a real DNS server that takes new entries with a key."""
    import subprocess
    if not os.path.exists("/opt/pebble/pebble"):
        print("   (needs /opt/pebble/pebble)")
        return
    from jpp import sitetools
    sitetools.WAIT = 2
    sh("DEBIAN_FRONTEND=noninteractive apt-get install -yq --no-install-recommends bind9 bind9-dnsutils certbot python3-certbot-dns-rfc2136 >/dev/null 2>&1; systemctl stop named; rm -rf /etc/letsencrypt/live/wild.test* /etc/letsencrypt/renewal/wild.test* /etc/letsencrypt/archive/wild.test* /etc/letsencrypt/accounts /etc/jpp/dns /etc/nginx/sites-*/wild /etc/nginx/jpp/wild", ok=False)
    sh("mkdir -p /srv/zone && cd /srv/zone && rm -f * && tsig-keygen -a hmac-sha512 letme > key && printf '$TTL 60\\n@ IN SOA ns.wild.test. a.wild.test. 1 60 60 60 60\\n@ IN NS ns\\nns IN A 127.0.0.1\\n@ IN A 127.0.0.1\\n* IN A 127.0.0.1\\n' > db"
       " && printf 'include \"/srv/zone/key\";\\noptions { directory \"/srv/zone\"; listen-on port 8054 { 127.0.0.1; }; listen-on-v6 { none; }; recursion no; pid-file none; session-keyfile none; };\\nzone \"wild.test\" { type master; file \"/srv/zone/db\"; allow-update { key letme; }; };\\n' > conf && chmod 777 . && chmod 644 *")
    word = re.search(r'secret "([^"]+)"', open("/srv/zone/key").read()).group(1)
    sh("""cd /opt/pebble; test -e tls.pem || openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=localhost -addext subjectAltName=DNS:localhost -keyout tls.key -out tls.pem 2>/dev/null
          echo '{"pebble":{"listenAddress":"127.0.0.1:14000","managementListenAddress":"127.0.0.1:15000","certificate":"/opt/pebble/tls.pem","privateKey":"/opt/pebble/tls.key","httpPort":80,"tlsPort":443,"ocspResponderURL":"","externalAccountBindingRequired":false}}' > c.json
          mkdir -p /etc/letsencrypt; printf 'server = https://localhost:14000/dir\\nno-verify-ssl = true\\n' > /etc/letsencrypt/cli.ini""")
    dns = subprocess.Popen(["/usr/sbin/named", "-f", "-c", "/srv/zone/conf"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    acme = subprocess.Popen(["/opt/pebble/pebble", "-config", "/opt/pebble/c.json", "-dnsserver", "127.0.0.1:8054"], stdout=open("/tmp/pebble.log", "w"), stderr=subprocess.STDOUT, env=dict(os.environ, PEBBLE_VA_NOSLEEP="1", PEBBLE_WFE_NONCEREJECT="0"))
    try:
        time.sleep(2)
        do("add a site", "wild", "shop.wild.test", "/var/www/wild")
        ui = do("get a wildcard certificate", "wild.test", "A DNS server of your own", "127.0.0.1:8054", "letme", "d3Jvbmc=", fails=True)
        has(ui.text, "doesn't accept that login")
        do("get a wildcard certificate", "wild.test", "A DNS server of your own", "127.0.0.1:8054", "letme", word)
        has(sh("openssl x509 -noout -ext subjectAltName -in /etc/letsencrypt/live/wild.test/fullchain.pem"), "DNS:*.wild.test", "DNS:wild.test")
        time.sleep(1)
        has(sh("curl -sk -o /dev/null -w '%{http_code}' --resolve shop.wild.test:443:127.0.0.1 https://shop.wild.test/"), "200")
        eq(sh("stat -c %a /etc/jpp/dns/*.ini"), "600")
        has(sh("certbot renew --cert-name wild.test --dry-run 2>&1 | tail -5"), "succeeded")
    finally:
        dns.terminate()
        acme.terminate()
        sh("rm -f /etc/letsencrypt/cli.ini; systemctl start named", ok=False)


@test(("mariadb", "psql"))
def copy_takes_over():
    """The second server becomes the main one."""
    if not PEER:
        return
    peer()
    far = f"ssh -o BatchMode=yes root@{PEER} "
    for name, _, _, _ in ENGINES:
        mine = name == "MariaDB"
        maria("DROP DATABASE IF EXISTS mainly; CREATE DATABASE mainly; CREATE TABLE mainly.t (a INT); INSERT INTO mainly.t VALUES (1);") if mine else (pg("DROP DATABASE IF EXISTS mainly;"), pg("CREATE DATABASE mainly;"), pg("CREATE TABLE t (a INT); INSERT INTO t VALUES (1);", "mainly"))
        there = (lambda line: sh(far + "mariadb -NB", data=line, ok=False)) if mine else (lambda line: sh(far + "'cd /; runuser -u postgres -- psql -XAt mainly'", data=line, ok=False))
        do("dbcopy.setup", "?" + name, "?peer1")
        out = sh(far + f"'cd /opt/jtests && LANG=C.UTF-8 JPP_BREAK_THIS_MACHINE=yes python3 robot.py do dbcopy.promote {name}'", ok=False)
        has(out, "This server is the main one now")
        there("INSERT INTO mainly.t VALUES (7);" if mine else "INSERT INTO t VALUES (7);")
        eq(there("SELECT max(a) FROM mainly.t;" if mine else "SELECT max(a) FROM t;"), "7")
        do("dbcopy.remove", "?" + name)
        sh(far + ("\"mariadb -e 'DROP DATABASE mainly'\"" if mine else "\"cd /; runuser -u postgres -- dropdb mainly\""), ok=False)
        maria("DROP DATABASE mainly;") if mine else pg("DROP DATABASE mainly;")
