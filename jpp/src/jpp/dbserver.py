"""The database server itself: a live copy on a second server, memory, encryption, another disk, a new version, a web page
for it, Redis settings, and other databases (MongoDB and more, which run as apps in Docker)."""
import glob
import os
import re
import time

from . import containers, databases, network, router, system
from .databases import ask, engine, redis, units
from .steps import Put, Run, action, carry_out, guided, is_address, is_number, look, nearest, need, q, read, table
from .theme import S
from .things import Thing
from .websites import CHECK, RELOAD, used_certificates


def folder_of(db):
    """Where the settings files of this database server are."""
    if db.kind == "mysql":
        return "/etc/mysql/mariadb.conf.d" if os.path.isdir("/etc/mysql/mariadb.conf.d") else "/etc/mysql/conf.d"
    return (sorted(glob.glob("/etc/postgresql/*/main"), key=lambda p: float(p.split("/")[3])) or [""])[-1] + "/conf.d"


def restart(db):
    if db.kind == "postgres":                    # in a cluster, Patroni is the one who starts and stops PostgreSQL
        from . import dbcluster
        c = dbcluster.load().get("patroni")
        if c:
            line = f"patronictl -c /etc/patroni/{c['version']}-main.yml restart {c['version']}-main {q(dbcluster.my_name())} --force"
            return Run(line, undo=line, timeout=300)
    return Run(f"systemctl restart {units(db)}", undo=f"systemctl restart {units(db)}", timeout=300)


STOPS = "The database server restarts, so programs lose their connection for a moment."


# ---------- memory ----------

def total_memory():
    m = re.search(r"MemTotal:\s+(\d+)", open("/proc/meminfo").read())
    return int(m.group(1)) // 1024


@action("db.tune")
@guided("Memory for the database", "How much")
def tune(ui, w, target=None, **said):
    line = getattr(ui, "whole", "")
    db = engine(ui, w, ("postgres",) if "shared_buffers" in line and databases.Postgres in map(type, databases.engines()) else ("mysql",) if "innodb_buffer" in line and databases.MySql in map(type, databases.engines()) else ("mysql", "postgres"))
    total = total_memory()
    if db.kind == "mysql":
        now = int(ask(ui, db, "SELECT @@innodb_buffer_pool_size;")[0][0]) // 1048576
    else:
        now = int(ask(ui, db, "SELECT setting::bigint * 8 / 1024 FROM pg_settings WHERE name = 'shared_buffers';")[0][0])
    shares = [(max(64, int(total * p)), t) for p, t in (((0.5, "half of the memory: this server does little else"), (0.25, "a quarter: websites run here too"), (0.1, "a tenth: the database is small")) if db.kind == "mysql" else
                                                      ((0.25, "a quarter of the memory: this server does little else"), (0.12, "an eighth: websites run here too"), (0.05, "a small part: the database is small")))]
    from .dbsettings import from_words
    told = from_words(ui, "mb", said, "innodb_buffer_pool_size" if db.kind == "mysql" else "shared_buffers")
    mb = 0 if told else w.pick("How much", [(n, f"{n} MB   {t}") for n, t in shares] + [(0, "Another amount")], hint=f"{db.name} keeps rows it often needs in {now} MB of memory now. This server has {total} MB.")
    if not mb:
        mb = int(w.ask("MB", "How many MB?", str(now), given=told, check=lambda t: is_number(16, 10000000)(t) or (f"This server has only {total} MB." if int(t) > total * 0.8 else None)))
    if db.kind == "mysql":
        path = f"{folder_of(db)}/99-jpp-memory.cnf"
        text = f"# Written by j++: Databases, Database server, Memory\n[mysqld]\ninnodb_buffer_pool_size = {mb}M\ninnodb_log_file_size = {max(48, min(2048, mb // 4))}M\n"
    else:
        path = f"{folder_of(db)}/99-jpp-memory.conf"
        connections = int(ask(ui, db, "SHOW max_connections;")[0][0])
        work = max(4, min(256, int(total * 0.25 / connections)))
        text = f"# Written by j++: Databases, Database server, Memory\nshared_buffers = {mb}MB\neffective_cache_size = {max(mb * 2, int(total * 0.6))}MB\nwork_mem = {work}MB\nmaintenance_work_mem = {max(64, min(2048, total // 16))}MB\nmax_wal_size = 2GB\n"
    carry_out(ui, f"Give {db.name} {mb} MB of memory?", [Put(path, text, "644"), restart(db)], f"{db.name} uses up to {mb} MB for its rows now.", [f"It was {now} MB.", STOPS])


# ---------- encrypted connections ----------

@action("db.tls")
@guided("Encrypted connections to the database", "On or off", "Certificate", "Who must use it")
def tls(ui, w, target=None, **said):
    db = engine(ui, w)
    folder = folder_of(db)
    path = f"{folder}/99-jpp-tls.{'cnf' if db.kind == 'mysql' else 'conf'}"
    if read(ui, path) and w.pick("On or off", [("on", "Change it"), ("off", "Turn it off again")]) == "off":
        carry_out(ui, f"Turn encryption off for {db.name}?", [Run(f"mv {path} {path}.off", undo=f"mv {path}.off {path}"), restart(db)], f"{db.name} uses its usual settings again.", [STOPS])
        return
    fits = [(c, f"The one of a website   {c}") for c in used_certificates(ui)]
    cert = w.pick("Certificate", [("own", "j++ makes one, for 10 years. Good between your own servers")] + fits)
    force = w.pick("Who must use it", [("other", "Everybody who connects from another server"), ("", "Nobody must, but everybody can")])
    keep, user = f"/etc/jpp/database-{db.kind}", "mysql" if db.kind == "mysql" else "postgres"
    plan = [Run(f"install -d -m 750 -g {user} {keep}")]
    if cert == "own":
        name = system.run(["hostname", "-f"])[1].strip() or "database"
        plan.append(Run(f"cd {keep} && {{ [ -e key.pem ] || {{ openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -subj {q('/CN=' + name)} -addext {q('subjectAltName=DNS:' + name)} -keyout key.pem -out cert.pem 2>/dev/null; }}; }} && chown root:{user} key.pem cert.pem && chmod 640 key.pem && chmod 644 cert.pem", show="openssl req -x509 ...   (a certificate and its key)"))
        lines = [f"Programs on other servers can check it with the file {keep}/cert.pem."]
    else:
        from .mailserver import key_for
        key = key_for(ui, cert)
        if not key:
            ui.say("I can't find the key of that certificate.", bad=True)
            return
        copy = f"install -m 644 {q(cert)} {keep}/cert.pem && install -m 640 -g {user} {q(key)} {keep}/key.pem"
        plan += [Run(copy)]
        hook = f"/etc/letsencrypt/renewal-hooks/deploy/jpp-database-{db.kind}"
        if "/etc/letsencrypt/" in cert:                 # the database can't read there itself, so each new one is copied
            plan += [Run("mkdir -p /etc/letsencrypt/renewal-hooks/deploy"), Put(hook, f"#!/bin/sh\n# Written by j++: gives {db.name} the renewed certificate\n{copy} && systemctl reload {db.service}\n", "755")]
        lines = ["When it is renewed, the database gets the new one."] if "/etc/letsencrypt/" in cert else []
    if db.kind == "mysql":
        plan.append(Put(path, f"# Written by j++\n[mysqld]\nssl_cert = {keep}/cert.pem\nssl_key = {keep}/key.pem\nssl_ca =\n" + ("require_secure_transport = ON\n" if force else ""), "644"))
    else:
        plan.append(Put(path, f"# Written by j++\nssl = on\nssl_cert_file = '{keep}/cert.pem'\nssl_key_file = '{keep}/key.pem'\nssl_min_protocol_version = 'TLSv1.2'\n", "644"))
        hba = os.path.dirname(folder) + "/pg_hba.conf"
        old = read(ui, hba) or ""
        new = re.sub(r"(?m)^host(?:ssl)?([ \t]+\S+[ \t]+\S+[ \t]+(?!127\.|::1|localhost|samehost)\S+.*)$", rf"{'hostssl' if force else 'host'}\1", old)
        if new != old:
            plan.append(Put(hba, new))
    plan.append(restart(db))
    if carry_out(ui, f"Encrypt connections to {db.name}?", plan, f"Connections to {db.name} are encrypted now.", [*lines, STOPS, "Programs on this server use the direct way inside, which needs no encryption."]):
        ok, out = look(ui, "sh", "-c", f"{db.client} -N -B -e \"SHOW VARIABLES LIKE 'have_ssl'\"" if db.kind == "mysql" else "cd / && runuser -u postgres -- psql -Atc 'show ssl'", root=True)
        if not re.search(r"(?i)\b(yes|on)\b", out):
            ui.say(f"{db.name} runs, but it doesn't use the certificate. Its log says why: type database log", bad=True)


# ---------- another disk ----------

@action("db.move")
@guided("Move the data to another disk", "New folder")
def move(ui, w, target=None, **said):
    db = engine(ui, w)
    if db.kind == "mysql":
        old = ask(ui, db, "SELECT @@datadir;")[0][0].rstrip("/")
    else:
        old = ask(ui, db, "SHOW data_directory;")[0][0]
    ok, out = look(ui, "du", "-sm", old, root=True)
    size = int(out.split()[0]) if ok and out.split() else 0
    new = w.ask("New folder", f"The data ({size} MB) is in {old}. A new folder on the other disk, like /mnt/disk2/database", given=said.get("path"), check=lambda t: fits(ui, old, t, size) if t.startswith("/") else "Give the whole path, starting with /").rstrip("/")
    user = "mysql" if db.kind == "mysql" else "postgres"
    plan = [Run(f"systemctl stop {units(db)}", undo=f"systemctl start {units(db)}", timeout=200)]
    copy = f"install -d -o {user} -g {user} -m {'755' if db.kind == 'mysql' else '700'} {q(new)} && cp -a {q(old)}/. {q(new)}/"
    plan += [Run(f"mkdir -p {q(os.path.dirname(new))}"), Run(copy, undo=f"rm -rf {q(new)}", timeout=7200, show=f"cp -a {old}/. {new}/"),
             Run(f"runuser -u {user} -- test -x {q(os.path.dirname(new))} || {{ echo {q(user + ' may not go into ' + os.path.dirname(new))}; exit 1; }}", show=f"check that {user} may go there")]
    if db.kind == "mysql":
        plan.append(Put(f"{folder_of(db)}/99-jpp-folder.cnf", f"# Written by j++: Databases, Database server\n[mysqld]\ndatadir = {new}\n", "644"))
        if os.path.exists("/etc/apparmor.d/usr.sbin.mysqld"):
            plan += [Put("/etc/apparmor.d/local/usr.sbin.mysqld", f"# Written by j++\n{new}/ r,\n{new}/** rwk,\n", "644"), Run("apparmor_parser -r /etc/apparmor.d/usr.sbin.mysqld", fine=True)]
        if new.startswith("/home"):
            plan += [Put(f"/etc/systemd/system/{db.service}.service.d/jpp-home.conf", "[Service]\nProtectHome=false\n", "644"), Run("systemctl daemon-reload", undo="systemctl daemon-reload")]
    else:
        path = os.path.dirname(folder_of(db)) + "/postgresql.conf"
        text = read(ui, path) or ""
        plan.append(Put(path, re.sub(r"(?m)^data_directory\s*=.*$", f"data_directory = '{new}'", text) if re.search(r"(?m)^data_directory\s*=", text) else text + f"\ndata_directory = '{new}'\n"))
    plan += [Run(f"mv {q(old)} {q(old + '.old')}", undo=f"mv {q(old + '.old')} {q(old)}"), Run(f"systemctl start {units(db)}", undo=f"systemctl stop {units(db)}", timeout=300)]
    if carry_out(ui, f"Move the data of {db.name} to {new}?", plan, f"{db.name} works in {new} now. When everything is fine, delete {old}.old to get the room back.",
                 ["The database is off while the files are copied. Websites that need it don't work then.", f"The old files stay as {old}.old until you delete them."]):
        ui.live.refresh()


def fits(ui, old, new, size):
    if new.rstrip("/") == old or new.startswith(old + "/"):
        return "Another folder, please, not inside the old one."
    if os.path.isdir(new) and os.listdir(new):
        return f"{new} has files in it already."
    s = os.statvfs(nearest(new))
    free = s.f_bavail * s.f_frsize // 1048576
    return f"There are only {free} MB free. The data needs {size} MB." if free < size * 1.1 + 50 else None


# ---------- a new version ----------

@action("db.upgrade")
@guided("Move to a new version", "Which version")
def upgrade(ui, w, target=None, **said):
    db = engine(ui, w)
    if db.kind == "mysql":
        ok, out = look(ui, "apt-cache", "policy", "mariadb-server" if db.service == "mariadb" else "mysql-server")
        now, new = (re.search(rf"{k}: (?:\d+:)?([\d.]+)", out) for k in ("Installed", "Candidate"))
        if not new or now and now.group(1) == new.group(1):
            ui.page(f"A new version of {db.name}", f"You have {db.name} {now.group(1) if now else '?'}. Debian has no newer one for this version of Debian.\n\nA new version of Debian brings a new version of {db.name}. j++ then changes its files by itself.")
            return
        carry_out(ui, f"Move {db.name} to {new.group(1)}?", [Run(f"install -d -m 700 /var/backups/jpp/databases && {db.dump} --all-databases --single-transaction --routines --events | gzip > /var/backups/jpp/databases/everything-{time.strftime('%Y%m%d-%H%M%S')}.gz", timeout=3600),
                                                             Run(f"DEBIAN_FRONTEND=noninteractive apt-get install -y {'mariadb-server' if db.service == 'mariadb' else 'mysql-server'}", timeout=1800), Run("mariadb-upgrade || mysql_upgrade", fine=True, timeout=1800)], f"{db.name} has version {new.group(1)} now.", [STOPS, "Everything is backed up first."], undoable=False)
        return
    ok, out = look(ui, "pg_lsclusters", "-h")
    rows = [ln.split() for ln in out.splitlines() if len(ln.split()) >= 4]
    old = [r for r in rows if r[1] == "main" and r[3].startswith("online")]
    ok, out = look(ui, "apt-cache", "search", "--names-only", r"^postgresql-[0-9]+$")
    there = sorted({int(n) for n in re.findall(r"^postgresql-(\d+) ", out, re.M)} | {int(p.split("/")[-1]) for p in glob.glob("/usr/lib/postgresql/*") if p.split("/")[-1].isdigit()})
    if not old:
        ui.say("PostgreSQL isn't running. Type: restart postgresql", bad=True)
        return
    have = max(int(float(r[0])) for r in old)
    newer = [n for n in there if n > have]
    if not newer:
        ui.page("A new version of PostgreSQL", f"You have PostgreSQL {have}, the newest one that the software sources here offer.\n\nNewer ones come with a new version of Debian, or from the makers: www.postgresql.org/download/linux/debian")
        return
    new = w.pick("Which version", [(n, f"PostgreSQL {n}") for n in reversed(newer)])
    if any(int(float(r[0])) == new and r[1] == "main" for r in rows):
        ok, out = look(ui, "sh", "-c", f"cd / && runuser -u postgres -- psql -p {next(r[2] for r in rows if int(float(r[0])) == new)} -Atc \"SELECT count(*) FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres'\"", root=True)
        if out.strip() not in ("0", "") and ok:
            ui.say(f"PostgreSQL {new} is here already, with databases in it. I don't touch those.", bad=True)
            return
    fresh = not os.path.isdir(f"/usr/lib/postgresql/{new}/bin")
    plan = [Run(f"DEBIAN_FRONTEND=noninteractive apt-get install -y postgresql-{new}", timeout=1200)] if fresh else []
    plan += [Run(f"install -d -m 700 /var/backups/jpp/databases && cd / && set -o pipefail && runuser -u postgres -- pg_dumpall | gzip > /var/backups/jpp/databases/everything-{time.strftime('%Y%m%d-%H%M%S')}.gz", timeout=3600),
             Run(f"pg_dropcluster --stop {new} main", fine=True), Run(f"pg_upgradecluster {have} main", undo=f"pg_dropcluster --stop {new} main; pg_ctlcluster {have} main start", timeout=7200),
             Run(f"cd / && runuser -u postgres -- vacuumdb --all --analyze-in-stages -q -p $(pg_lsclusters -h {new} main | awk '{{print $3}}')", fine=True, timeout=3600)]
    carry_out(ui, f"Move PostgreSQL {have} to {new}?", plan, f"PostgreSQL {new} works with all your databases, at the same port. When everything is fine, take the old one away: remove postgresql-{have}",
              ["The database is off while it is moved. Everything is backed up first.", f"Version {have} stays, turned off, so you can go back."], undoable=False)


# ---------- a web page ----------

@action("db.web")
@guided("A web page to manage databases", "Address", "Who may open it")
def web(ui, w, target=None, **said):
    path, link = "/etc/nginx/sites-available/databases", "/etc/nginx/sites-enabled/databases"
    if os.path.exists(path):
        if w.pick("What now", [("show", "Show its address"), ("off", "Take the page away")]) == "off":
            carry_out(ui, "Take the web page for databases away?", [Run(f"rm -f {link}", undo=f"ln -sf {path} {link}"), Run(f"mv {path} {path}.off", undo=f"mv {path}.off {path}"), CHECK, RELOAD], "The page is gone. Your databases stay as they are.")
        else:
            ui.page("The web page for databases", f"http://{address(ui)}:{(system.site_values(path, 'listen') or ['8090'])[0]}\n\nLog in with the name and password of a database user. To make one, type: add a database user")
        return
    if system.web_server() == "apache2":
        ui.say("This server uses Apache. For this page, j++ needs nginx.", bad=True)
        return
    port = w.ask("Port", "At which port?", "8090", check=lambda t: is_number(1, 65535)(t) or (None if containers.port_free(ui, int(t)) else f"Port {t} is in use already."))
    who = w.ask("Who may open it", "Which address or network may open it, like 192.168.1.0/24? A page like this should never be open to everybody.", check=router_net)
    if not need(ui, "adminer nginx php-fpm php-mysql php-pgsql", "Adminer is a small page to look into databases and change them.", "adminer"):
        return
    sock = next(reversed(sorted(glob.glob("/run/php/php*-fpm.sock"))), None)
    ok, files = look(ui, "dpkg", "-L", "adminer")
    page = next((f for f in files.split() if re.search(r"/adminer(-[\d.]+)?\.php$", f) and "editor" not in f), None)
    if not sock or not page:
        ui.say("PHP isn't running. Type: what's wrong with php" if not sock else "I can't find the page of Adminer.", bad=True)
        return
    text = f"""# Written by j++: a web page to manage databases (Adminer)
server {{
    listen {port};
    server_name _;
    allow 127.0.0.1;
    allow {who};
    deny all;
    client_max_body_size 200M;
    location / {{
        include fastcgi_params;
        fastcgi_param SCRIPT_FILENAME {page};
        fastcgi_pass unix:{sock};
    }}
}}
"""
    carry_out(ui, f"Open a web page for databases to {who}?", [Put(path, text, "644"), Run(f"ln -s {path} {link}", undo=f"rm -f {link}"), CHECK, RELOAD, *router.allow(ui, f"allow from {who} to any port {port} proto tcp")],
              f"The page is ready: http://{address(ui)}:{port}", ["You log in there with the name and password of a database user."], undo_what="Take the web page for databases away")


def address(ui):
    return next((a["local"] for c in network.cards(ui) for a in c.get("addr_info", []) if a.get("family") == "inet" and a.get("scope") == "global"), "this-server")


def router_net(text):
    return is_address(text) or ("That is everybody. Please name a network." if text.endswith("/0") else None)


# ---------- Redis ----------

RCONF, ROWN = "/etc/redis/redis.conf", "/etc/redis/jpp.conf"


def redis_store(ui, lines, title, done, notes=(), secret=False):
    return carry_out(ui, title, redis_steps(ui, lines, secret), done, notes)


def redis_steps(ui, lines, secret=False):
    """Steps that change j++'s own part of the settings of Redis: {setting: value or None}."""
    old = dict(re.findall(r"(?m)^(\w\S*) (.*)$", read(ui, ROWN) or ""))
    new = {k: v for k, v in {**old, **lines}.items() if v is not None}
    main = read(ui, RCONF) or ""
    plan = [Put(ROWN, "# Written by j++: Databases, Database server\n" + "".join(f"{k} {v}\n" for k, v in new.items()), "640", secret=secret or "requirepass" in new), Run(f"chgrp redis {ROWN}")]
    if f"include {ROWN}" not in main:
        plan.append(Put(RCONF, main.rstrip("\n") + f"\n\n# settings of j++\ninclude {ROWN}\n"))
    plan.append(Run("systemctl restart redis-server", undo="systemctl restart redis-server"))
    return plan


@action("redis.password")
@guided("A password for Redis", "Password")
def redis_password(ui, w, target=None, **said):
    if not system.unit_exists("redis-server"):
        ui.say("Redis isn't here. Type: install redis")
        return
    has = "requirepass" in (read(ui, ROWN) or "")
    if has and w.pick("What now", [("new", "Another password"), ("off", "No password any more")]) == "off":
        redis_store(ui, {"requirepass": None}, "Redis without a password?", "Redis asks for no password any more.", ["Only programs on this server reach it, unless you changed that."])
        return
    word, made = w.password(who="Redis")
    if not re.fullmatch(r"[^\s\"'\\]{8,}", word):
        ui.say("For Redis: at least 8 characters, without spaces, quotes or \\", bad=True)
        return
    if redis_store(ui, {"requirepass": word}, "Ask for a password in Redis?", "Redis asks for the password now.", ["Every program that uses Redis needs it from now on. Until you enter it there, they don't work.", "Redis restarts for this."], secret=True) and made:
        ui.page("The new password", f"Redis:     {word}\n\nWrite it down now. It also stands in {ROWN}, which only root and Redis read.")


def redis_here(ui):
    if system.unit_exists("redis-server"):
        return True
    ui.say("Redis isn't installed on this server.")
    return False


@action("redis.big")
def redis_big(ui, target=None, **said):
    """The keys that use the most memory. Looking only."""
    from .dbopen import KINDS, left, redis_cmd, redis_keys
    if not redis_here(ui):
        return
    ui.say("Looking at the keys" + S["dots"])
    rows = sorted(redis_keys(ui, redis_cmd(ui), 200_000), key=lambda r: -r[2])[:60]
    ui.page("Biggest keys in Redis", table([(k, KINDS.get(t, t), system.gigabytes(m), left(s)) for k, t, m, s in rows], ["Key", "", "Memory", ""], of=lambda r: Thing("rediskey", r[0])) or "Redis is empty.")


@action("redis.slow")
def redis_slow(ui, target=None, **said):
    """Commands that took long, newest first. Redis remembers the last ones by itself."""
    from .dbopen import redis_cmd
    if not redis_here(ui):
        return
    script = "local out={}; for _,e in ipairs(redis.call('SLOWLOG','GET',60)) do out[#out+1]=tostring(e[2]); out[#out+1]=tostring(e[3]); out[#out+1]=string.gsub(table.concat(e[4],' '),'%s+',' '); out[#out+1]=e[5] or '' end; return out"
    ok, out = look(ui, *redis_cmd(ui), "--raw", "eval", script, "0")
    limit = look(ui, *redis_cmd(ui), "--raw", "config", "get", "slowlog-log-slower-than")[1].split()
    if not ok or out.startswith(("ERR", "NOAUTH")):
        ui.fail("Redis says", out)
        return
    cells = out.split("\n")
    rows = [(time.strftime("%d.%m. %H:%M:%S", time.localtime(int(cells[n]))), f"{int(cells[n + 1]) / 1000:.1f} ms", cells[n + 2][:160], cells[n + 3]) for n in range(0, len(cells) - 3, 4) if cells[n].isdigit()]
    least = f"{int(limit[1]) / 1000:g} ms" if len(limit) > 1 and limit[1].isdigit() else "a while"
    ui.page("Slow commands in Redis", (table(rows, ["When", "Took", "Command", "From"]) or f"No command took longer than {least}.") + f"\n\nRedis remembers what takes longer than {least}.")


@action("redis.live")
def redis_live(ui, target=None, **said):
    """Memory, clients and requests of Redis, second by second."""
    from .dbopen import redis_cmd
    if redis_here(ui):
        ui.interactive(" ".join(map(q, redis_cmd(ui))) + " --stat", note="One line each second. Press Ctrl+C to stop.")


@action("redis.memory")
@guided("Memory limit for Redis", "How much", "When it is full")
def redis_memory(ui, w, target=None, **said):
    if not system.unit_exists("redis-server"):
        ui.say("Redis isn't here. Type: install redis")
        return
    from .dbsettings import from_words
    now = int((re.findall(r"maxmemory:(\d+)", redis(ui, "info", "memory")) or [0])[0]) // 1048576
    mb = w.ask("How much", f"The most memory Redis may use, in MB. Now: {f'{now} MB' if now else 'no limit'}. 0 means no limit. This server has {total_memory()} MB.", given=from_words(ui, "mb", said, "maxmemory"), check=is_number(0, 10000000))
    way = w.pick("When it is full", [("allkeys-lru", "It forgets what wasn't used for the longest time. Good for copies that can be made again"), ("volatile-lru", "It forgets only what has an end date"), ("noeviction", "It takes nothing new and says so. Nothing is lost")]) if mb != "0" else None
    redis_store(ui, {"maxmemory": f"{mb}mb" if mb != "0" else None, "maxmemory-policy": way}, f"Allow Redis {f'{mb} MB' if mb != '0' else 'as much memory as it wants'}?", f"Redis uses {f'at most {mb} MB' if mb != '0' else 'as much memory as it wants'}.", ["Redis restarts for this. What it holds is kept."])

