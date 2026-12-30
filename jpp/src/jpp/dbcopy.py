"""A live copy of the databases on a second server (replication), for MariaDB and PostgreSQL. Everything that changes
here changes there a moment later. The copy can only be read, until it is made the main one."""
import base64
import re

from . import router, servers
from .databases import ask, engine, lit, sql, units
from .dbserver import STOPS, folder_of
from .steps import Put, Run, action, carry_out, guided, look, read, strong_password, table
from .things import Thing

USER = "jpp_copy"
PORT = {"mysql": 3306, "postgres": 5432}
MY = "# Written by j++: a live copy on another server\n#: peer {peer}\n[mysqld]\nserver_id = {n}\nlog_bin = mysql-bin\nbinlog_format = ROW\nexpire_logs_days = 7\nbind-address = 0.0.0.0\n"
PG = "# Written by j++: a live copy on another server\n#: peer {peer}\nlisten_addresses = '*'\nwal_level = replica\nmax_slot_wal_keep_size = '10GB'\n"
ASK_MY = "mariadb -e 'SHOW SLAVE STATUS\\G' | grep -E 'Slave_IO_Running:|Slave_SQL_Running:|Seconds_Behind_Master:|Last_(IO_|SQL_)?Error:|Master_Host:'"
ASK_PG = "cd / && runuser -u postgres -- psql -XAt -c \"SELECT pg_is_in_recovery(), coalesce(extract(epoch FROM now() - pg_last_xact_replay_timestamp())::int, -1), (SELECT count(*) FROM pg_stat_wal_receiver WHERE status = 'streaming'), pg_last_wal_receive_lsn() = pg_last_wal_replay_lsn()\""


def conf(db):
    return f"{folder_of(db)}/99-jpp-copy.{'cnf' if db.kind == 'mysql' else 'conf'}"


def peer_of(ui, db):
    m = re.search(r"(?m)^#: peer (.+)$", read(ui, conf(db)) or "")
    return m.group(1) if m else None


def is_copy(ui, db):
    """Is this server itself the copy of another one? Its address, or None."""
    if db.kind == "mysql":
        ok, out = look(ui, "sh", "-c", ASK_MY, root=True)
        m = re.search(r"Master_Host: (\S+)", out)
        return m.group(1) if ok and m else None
    if ask(ui, db, "SELECT pg_is_in_recovery();")[0][0] != "t":
        return None
    rows = ask(ui, db, "SELECT sender_host FROM pg_stat_wal_receiver;")
    return rows[0][0] if rows else "another server"


def the_db(ui, w):
    db = engine(ui, w)
    if db.service == "mysql":
        ui.say("j++ makes live copies of MariaDB and PostgreSQL, not of MySQL.", bad=True)
        return None
    return db


def in_words(db, code, out):
    """(works, what the copy says about itself)"""
    if code:
        return False, "it doesn't answer"
    if db.kind == "mysql":
        s = dict(re.findall(r"(\w+): *(.*)", out))
        if not s:
            return False, "it is no copy any more"
        if s.get("Slave_IO_Running") != "Yes" or s.get("Slave_SQL_Running") != "Yes":
            return False, "it stopped: " + (s.get("Last_SQL_Error") or s.get("Last_IO_Error") or s.get("Last_Error") or "it can't connect")[:200]
        late = s.get("Seconds_Behind_Master", "0")
        return True, "the same as here" if late == "0" else f"{late} seconds behind"
    p = (out.strip().splitlines() or [""])[-1].split("|")
    if len(p) < 4 or p[0] != "t":
        return False, "it is no copy any more"
    if p[2] == "0":
        return False, "it doesn't get the changes. Its log says why"
    return True, "the same as here" if p[3] == "t" else f"{p[1]} seconds behind"


@action("dbcopy.status")
@guided("The live copy of the databases")
def status(ui, w, target=None, **said):
    db = the_db(ui, w)
    if not db:
        return
    main = is_copy(ui, db)
    if main:
        code, out = 0, look(ui, "sh", "-c", ASK_MY if db.kind == "mysql" else ASK_PG, root=True)[1]
        good, text = in_words(db, code, out)
        ui.page("Live copy", f"This server is the copy of {main}. It can only be read.\n\nState   {text.replace('as here', 'as there')}\n\nIf the main server is gone for good, type: use the copy as the main database")
        return
    name = peer_of(ui, db)
    if not name:
        ui.say(f"{db.name} has no live copy yet. Type: set up replication")
        return
    s = next((s for s in servers.load() if s["name"] == name), None)
    good, text = in_words(db, *servers.on(s, ASK_MY if db.kind == "mysql" else ASK_PG, True, 25)) if s else (False, "it isn't in the list of servers any more")
    ui.page("Live copy", table([(db.name, "this server", "the main one"), ("", name, text if good else text[0].upper() + text[1:])], ["", "Server", ""], of=[None, Thing("server", name, host=s["host"]) if s else None]) +
            ("" if good else "\n\nTo make the copy again, type: remove the live copy of the databases, and then set it up again."))


def far_put(path, text):
    return f"echo {base64.b64encode(text.encode()).decode()} | base64 -d > {path}"


@action("dbcopy.setup")
@guided("A live copy on a second server", "Second server")
def setup(ui, w, target=None, **said):
    db = the_db(ui, w)
    if not db:
        return
    if is_copy(ui, db):
        ui.say("This server is a copy itself. Set it up on the main server.", bad=True)
        return
    old = peer_of(ui, db)
    if old:
        ui.say(f"{db.name} has a live copy on {old} already. Type: state of the live copy")
        return
    s = servers.pick(ui, w, said.get("server") or target, name="Second server", one=True)
    package = "mariadb-server" if db.kind == "mysql" else "postgresql-" + ask(ui, db, "SELECT current_setting('server_version_num')::int / 10000;")[0][0]
    count = "mariadb -NBe \"SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name NOT IN ('mysql','information_schema','performance_schema','sys')\" 2>/dev/null || echo 0" if db.kind == "mysql" else \
        "cd / && runuser -u postgres -- psql -XAtc \"SELECT count(*) FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres'\" 2>/dev/null || echo 0"
    code, out = servers.on(s, f"echo ip ${{SSH_CONNECTION%% *}} ${{SSH_CONNECTION#* * }}; echo n $({count}); command -v apt-get >/dev/null && echo debian", True, 40)
    m = re.search(r"ip (\S+) (\S+)", out)
    if code or not m or "debian" not in out:
        ui.say(f"{s['name']}: {servers.reason(s, code, out) or 'it is no Debian server, or I may not do admin work there.'}", bad=True)
        return
    me, peer = m.group(1), m.group(2)
    if (re.findall(r"(?m)^n (\d+)", out) or ["0"])[0] != "0":
        ui.say(f"{s['name']} has databases of its own in {db.name}. They would be lost, so I don't touch it. Take an empty server.", bad=True)
        return
    word, port = strong_password(24), PORT[db.kind]
    where = conf(db)
    rules = router.allow(ui, f"allow from {peer} to any port {port} proto tcp")
    install = f"export DEBIAN_FRONTEND=noninteractive; dpkg -s {package} >/dev/null 2>&1 || {{ apt-get update -q; apt-get install -y {package}; }}"
    if db.kind == "mysql":
        plan = [Put(where, MY.format(peer=s["name"], n=1), "644"), Run("systemctl restart mariadb", undo="systemctl restart mariadb", timeout=200),
                sql(db, f"CREATE OR REPLACE USER {USER}@{lit(peer)} IDENTIFIED BY {lit(word)}; GRANT REPLICATION SLAVE ON *.* TO {USER}@{lit(peer)};", undo=f"DROP USER IF EXISTS {USER}@{lit(peer)};", show=f"a database user {USER} who may only read the changes, from {peer}"), *rules,
                Run(servers.far(s, install), show=f"(on {s['name']}) apt-get install {package}", timeout=1200),
                Run(servers.far(s, far_put(where, MY.format(peer="", n=2).replace("#: peer \n", "").replace("bind-address = 0.0.0.0\n", "") + "read_only = 1\nrelay_log = relay-bin\n") + " && systemctl restart mariadb"), show=f"(on {s['name']}) the same settings, but only for reading", timeout=200),
                Run(f"set -o pipefail; {db.dump} --all-databases --master-data=1 --gtid --single-transaction --routines --events --triggers --flush-privileges | gzip -1 | " + servers.far(s, "gunzip | mariadb"), show=f"copy all databases to {s['name']}", timeout=36000),
                Run(servers.far(s, "mariadb"), data=f"FLUSH PRIVILEGES; STOP SLAVE; CHANGE MASTER TO MASTER_HOST={lit(me)}, MASTER_PORT={port}, MASTER_USER='{USER}', MASTER_PASSWORD={lit(word)}, MASTER_USE_GTID=slave_pos; START SLAVE;\n", show=f"(on {s['name']}) follow this server")]
    else:
        ver = package.split("-")[1]
        hba = f"/etc/postgresql/{ver}/main/pg_hba.conf"
        data = f"/var/lib/postgresql/{ver}/main"
        pg_there = f"set -e; pg_ctlcluster {ver} main stop || true; rm -rf {data}.before-jpp; mv {data} {data}.before-jpp; read -r w; install -m 600 -o postgres /dev/null /var/lib/postgresql/.pgpass-jpp; echo \"{me}:{port}:*:{USER}:$w\" > /var/lib/postgresql/.pgpass-jpp; " \
                   f"cd /; runuser -u postgres -- env PGPASSFILE=/var/lib/postgresql/.pgpass-jpp pg_basebackup -h {me} -p {port} -U {USER} -D {data} -R -X stream -S {USER} -w; chmod 700 {data}; pg_ctlcluster {ver} main start"
        plan = [Put(where, PG.format(peer=s["name"]), "644"), Put(hba, (read(ui, hba) or "").rstrip("\n") + f"\nhost replication {USER} {peer}/32 scram-sha-256   # j++ live copy\n"), Run("systemctl restart postgresql", undo="systemctl restart postgresql", timeout=200),
                sql(db, f"DROP ROLE IF EXISTS {USER}; CREATE ROLE {USER} LOGIN REPLICATION PASSWORD {lit(word)}; SELECT pg_create_physical_replication_slot('{USER}');", undo=f"SELECT pg_drop_replication_slot('{USER}') FROM pg_replication_slots WHERE slot_name = '{USER}'; DROP ROLE IF EXISTS {USER};", show=f"a database user {USER} who may only read the changes, from {peer}"), *rules,
                Run(servers.far(s, install + f" && {{ [ -d /etc/postgresql/{ver}/main ] || pg_createcluster {ver} main; }}"), show=f"(on {s['name']}) apt-get install {package}", timeout=1200),
                Run(servers.far(s, pg_there), data=word + "\n", show=f"(on {s['name']}) pg_basebackup: copy everything, then follow this server", timeout=36000)]
    if not carry_out(ui, f"Keep a live copy of {db.name} on {s['name']}?", plan, f"{s['name']} has a live copy of all databases in {db.name}. Type: state of the live copy",
                     [STOPS, "It is no backup: what is deleted here is deleted there too. Keep the nightly backups.", "The users and passwords of the database are copied too."], undoable=False):
        return
    good, text = in_words(db, *servers.on(s, "for i in 1 2 3 4 5 6 7 8; do sleep 1; r=$(" + (ASK_MY if db.kind == "mysql" else ASK_PG) + "); case \"$r\" in *'IO_Running: Yes'*|t*'|1|'*) break;; esac; done; echo \"$r\"", True, 40))
    if not good:
        ui.say(f"The copy is there, but {text}", bad=True)


@action("dbcopy.promote")
@guided("Use the copy as the main database")
def promote(ui, w, target=None, **said):
    db = the_db(ui, w)
    if not db:
        return
    main = is_copy(ui, db)
    if not main:
        name = peer_of(ui, db)
        ui.say(f"This server is the main one. Open j++ on {name} and type the same there." if name else "This server has no copy of another one.")
        return
    if db.kind == "mysql":
        plan = [sql(db, "STOP SLAVE; RESET SLAVE ALL; SET GLOBAL read_only = 0;"), Run(f"sed -i '/^read_only/d; /^relay_log/d' {conf(db)}", fine=True)]
    else:
        plan = [sql(db, "SELECT pg_promote();"), Run("rm -f /var/lib/postgresql/.pgpass-jpp")]
    carry_out(ui, "Use this copy as the main database?", plan, f"This server is the main one now. {db.name} takes changes here.", [f"Do this when {main} is gone for good, or after you stopped it. From now on, the two go separate ways.", "Then let your programs use this server.", "This can't be undone."], level=2, undoable=False)


@action("dbcopy.remove")
@guided("Remove the live copy")
def remove(ui, w, target=None, **said):
    db = the_db(ui, w)
    if not db:
        return
    name = peer_of(ui, db)
    if not name:
        ui.say("This server has no live copy on another one." if not is_copy(ui, db) else "This server is the copy. Type the same on the main server.")
        return
    s, port = next((s for s in servers.load() if s["name"] == name), None), PORT[db.kind]
    if db.kind == "mysql":
        there = f"mariadb -e 'STOP SLAVE; RESET SLAVE ALL; SET GLOBAL read_only = 0'; rm -f {conf(db)}; systemctl restart mariadb"
        users = ask(ui, db, f"SELECT CONCAT(QUOTE(user), '@', QUOTE(host)), host FROM mysql.user WHERE user = '{USER}';")
        mine = [sql(db, " ".join(f"DROP USER IF EXISTS {u};" for u, _ in users))] if users else []
        ips, rest = [h for _, h in users], []
    else:
        there = "cd / && runuser -u postgres -- psql -XAtc 'SELECT pg_promote()'; rm -f /var/lib/postgresql/.pgpass-jpp; rm -rf /var/lib/postgresql/*/main.before-jpp"
        hba = folder_of(db).replace("/conf.d", "/pg_hba.conf")
        text = read(ui, hba) or ""
        ips = re.findall(rf"(?m)^host replication {USER} ([\d.]+)/32", text)
        rest = [Put(hba, re.sub(rf"(?m)^host replication {USER} .*\n", "", text))]
        mine = [Run(f"for i in 1 2 3 4 5 6 7 8 9 10; do [ \"$(cd / && runuser -u postgres -- psql -XAtc \"SELECT active FROM pg_replication_slots WHERE slot_name = '{USER}'\")\" = t ] || exit 0; sleep 1; done; true", show="wait until the copy is gone"),
                sql(db, f"SELECT pg_drop_replication_slot('{USER}') FROM pg_replication_slots WHERE slot_name = '{USER}' AND NOT active; DROP ROLE IF EXISTS {USER};")]
    plan = [*([Run(servers.far(s, there), show=f"(on {name}) stop following this server", fine=True, timeout=200)] if s else []), *mine, *rest, Run(f"rm -f {conf(db)}"), Run(f"systemctl restart {units(db)}", timeout=200), *router.close(ui, *[f"allow from {ip} to any port {port} proto tcp" for ip in ips])]
    carry_out(ui, f"Stop the live copy on {name}?", plan, f"{name} doesn't follow this server any more. It keeps the databases as they were.", [STOPS], undoable=False)
