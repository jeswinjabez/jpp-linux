"""Live copies of the databases on other servers (replication), for MariaDB and PostgreSQL. Everything that changes
here changes there a moment later. A copy can only be read, until it is made the main one."""
import base64
import re
import time

from . import databases, router, servers, system
from .databases import ask, engine, lit, sql, units
from .dbserver import STOPS, folder_of
from .steps import Put, Run, action, carry_out, guided, is_number, look, q, read, strong_password, table
from .things import Thing

USER = "jpp_copy"
PORT = {"mysql": 3306, "postgres": 5432}
MY = "# Written by j++: a live copy on another server\n{peers}[mysqld]\nserver_id = {n}\nlog_bin = mysql-bin\nbinlog_format = ROW\nlog_slave_updates = 1\nexpire_logs_days = 7\nbind-address = 0.0.0.0\n"
PG = "# Written by j++: a live copy on another server\n{peers}listen_addresses = '*'\nwal_level = {level}\nmax_slot_wal_keep_size = '10GB'\n"
ASK_MY = "mariadb -e 'SHOW SLAVE STATUS\\G' | grep -E 'Slave_IO_Running:|Slave_SQL_Running:|Seconds_Behind_Master:|Last_(IO_|SQL_)?Error:|Master_Host:|SQL_Delay:'; echo \"Read_Only: $(mariadb -NBe 'SELECT @@read_only' 2>/dev/null)\""
ASK_PG = ("cd / && runuser -u postgres -- psql -XAt -c \"SELECT pg_is_in_recovery(), coalesce(extract(epoch FROM now() - pg_last_xact_replay_timestamp())::int, -1), (SELECT count(*) FROM pg_stat_wal_receiver WHERE status = 'streaming'), pg_last_wal_receive_lsn() = pg_last_wal_replay_lsn(), "
          "CASE WHEN pg_is_in_recovery() THEN pg_is_wal_replay_paused() ELSE false END, (SELECT setting::bigint / 1000 FROM pg_settings WHERE name = 'recovery_min_apply_delay')\"")


def conf(db):
    return f"{folder_of(db)}/99-jpp-copy.{'cnf' if db.kind == 'mysql' else 'conf'}"


class Peer:
    """One copy: the name of its server, its number, its address, and the database when it has only one."""

    def __init__(self, name, n=1, ip="", db=""):
        self.name, self.n, self.ip, self.db = name, int(n), ip, db
        self.role = USER if self.n == 1 else f"{USER}{self.n}"          # PostgreSQL: each copy has a user and a slot of its own

    def line(self):
        return f"#: peer {self.name} n={self.n}" + (f" ip={self.ip}" if self.ip else "") + (f" db={self.db}" if self.db else "") + "\n"

    @property
    def server(self):
        some = servers.load()            # after a swap the other one is known by its host name, but may have another name in the list
        return next((s for s in some if s["name"] == self.name), None) or next((s for s in some if self.ip and s["host"] == self.ip), None)

    def question(self, db):
        """The shell line that asks this copy how it is."""
        if db.kind == "mysql":
            return ASK_MY
        if not self.db:
            return ASK_PG
        return f"cd / && runuser -u postgres -- psql -XAt -d {q(self.db)} -c \"SELECT 't', coalesce(extract(epoch FROM now() - latest_end_time)::int, -1), (pid IS NOT NULL)::int, received_lsn IS NOT DISTINCT FROM latest_end_lsn, 'f', 0 FROM pg_stat_subscription WHERE subname LIKE 'jpp\\_%' AND relid IS NULL\""


def peers(ui, db):
    return [Peer(m.group(1), **dict(re.findall(r"(\w+)=(\S+)", m.group(2)))) for m in re.finditer(r"(?m)^#: peer (\S+)(.*)$", read(ui, conf(db)) or "")]


def peers_of(ui, db):
    return [p.name for p in peers(ui, db)]


def is_copy(ui, db):
    """Is this server itself the copy of another one? Its address, or None."""
    if db.kind == "mysql":
        ok, out = look(ui, "sh", "-c", ASK_MY, root=True)
        m = re.search(r"Master_Host: (\S+)", out)
        return m.group(1) if ok and m else None
    if ask(ui, db, "SELECT pg_is_in_recovery();")[0][0] != "t":
        return None
    rows = ask(ui, db, "SELECT coalesce(sender_host, '') FROM pg_stat_wal_receiver;")
    return rows[0][0] if rows and rows[0][0] else "another server"


def answers(ui, db):
    """systemd can call PostgreSQL active while the server itself isn't there. Asking it would stop everything."""
    return db.kind != "postgres" or look(ui, *db.cmd(None), root=True, data="SELECT 1;", timeout=10)[0]


def the_db(ui, w, new=False):
    """The database server. With two of them it is the one that has a live copy already, unless a new copy is made."""
    some = [e for e in databases.engines() if not new and system.is_active(e.service) == "active" and (peers(ui, e) or answers(ui, e) and is_copy(ui, e))]
    db = engine(ui, w, service=some[0].service if len(some) == 1 else None)
    if db.service == "mysql":
        ui.say("j++ makes live copies of MariaDB and PostgreSQL, not of MySQL.", bad=True)
        return None
    return db


def behind(seconds):
    from .dblook import span
    return f"{seconds} seconds behind" if int(seconds) < 120 else f"{seconds} seconds behind ({span(int(seconds))})"


def in_words(db, code, out):
    """(works, what the copy says about itself)"""
    if code:
        return False, "it doesn't answer"
    if db.kind == "mysql":
        s = dict(re.findall(r"(\w+): *(.*)", out))
        if "Master_Host" not in s:
            return False, "it is no copy any more"
        late = int(s.get("SQL_Delay") or 0)
        if s.get("Slave_IO_Running") == "No" and s.get("Slave_SQL_Running") == "No" and not any(s.get(k) for k in ("Last_SQL_Error", "Last_IO_Error", "Last_Error")):
            return True, "paused. To go on, type: continue the live copy"
        if s.get("Slave_IO_Running") != "Yes" or s.get("Slave_SQL_Running") != "Yes":
            return False, "it stopped: " + (s.get("Last_SQL_Error") or s.get("Last_IO_Error") or s.get("Last_Error") or "it can't connect")[:200]
        seconds = s.get("Seconds_Behind_Master", "0")
        if late:
            return True, f"late on purpose, by {late // 60} minutes"
        return True, "the same as here" if seconds == "0" else behind(seconds)
    p = (out.strip().splitlines() or [""])[-1].split("|")
    if len(p) < 4 or p[0] != "t":
        return False, "it is no copy any more"
    if len(p) > 4 and p[4] == "t":
        return True, "paused. To go on, type: continue the live copy"
    if p[2] == "0":
        return False, "it doesn't get the changes. Its log says why"
    if len(p) > 5 and p[5] not in ("", "0"):
        return True, f"late on purpose, by {int(p[5]) // 60} minutes"
    return True, "the same as here" if p[3] == "t" else behind(p[1])


def state(ui, db, p):
    s = p.server
    return in_words(db, *servers.on(s, p.question(db), True, 25)) if s else (False, "it isn't in the list of servers any more")


@action("dbcopy.status")
@guided("The live copy of the databases")
def status(ui, w, target=None, **said):
    db = the_db(ui, w)
    if not db:
        return
    main = is_copy(ui, db)
    if main:
        out = look(ui, "sh", "-c", ASK_MY if db.kind == "mysql" else ASK_PG, root=True)[1]
        good, text = in_words(db, 0, out)
        only = db.kind == "postgres" or "Read_Only: 1" in out
        ui.page("Live copy", f"This server is the copy of {main}. " + ("It can only be read." if only else "BUT IT CAN BE CHANGED: read_only is off. Then the two are no longer the same.") + f"\n\nState   {text.replace('as here', 'as there')}\n\nIf the main server is gone for good, type: use the copy as the main database")
        return
    some = peers(ui, db)
    if not some:
        ui.say(f"{db.name} has no live copy yet. Type: set up replication")
        return
    rows, bad = [(db.name, "this server", "the main one")], False
    for p in some:
        good, text = state(ui, db, p)
        bad = bad or not good
        rows.append((f"only {p.db}" if p.db else "", p.name, text if good else text[0].upper() + text[1:]))
    ui.page("Live copy", table(rows, ["", "Server", ""], of=[None, *[Thing("server", p.name, host=p.server["host"]) if p.server else None for p in some]]) + ("\n\nA copy can only be read. It says no to changes." if not any(p.db for p in some) else "") +
            ("" if not bad else ("\n\nTo leave out the one change that stopped it, type: skip the replication error" if db.kind == "mysql" else "") + "\n\nTo make a copy again, type: remove the live copy of the databases, and then set it up again."))


def far_put(path, text):
    return f"echo {base64.b64encode(text.encode()).decode()} | base64 -d > {path}"


def pick_peer(ui, w, db, given=None, whole=False):
    some = [p for p in peers(ui, db) if not (whole and p.db)]
    if not some:
        ui.say(f"{db.name} has no live copy yet. Type: set up replication" if not is_copy(ui, db) else "This server is the copy itself. Do this on the main server.")
        return None
    if len(some) == 1:
        p = some[0]
    else:
        name = w.pick("Which copy", [(x.name, f"{x.name}" + (f"   only {x.db}" if x.db else "")) for x in some], given=given)
        p = next(x for x in some if x.name == name)
    if not p.server:
        ui.say(f"{p.name}{f' ({p.ip})' if p.ip else ''} isn't in the list of servers here. Type: add a server", bad=True)
        return None
    return p


def addresses(ui, s, db, more="true"):
    """(this server as the other one sees it, the other one, what else it said), or None after saying why not."""
    code, out = servers.on(s, f"echo ip ${{SSH_CONNECTION%% *}} ${{SSH_CONNECTION#* * }}; {more}; command -v apt-get >/dev/null && echo debian", True, 40)
    m = re.search(r"ip (\S+) (\S+)", out)
    if code or not m or "debian" not in out:
        ui.say(f"{s['name']}: {servers.reason(s, code, out) or 'it is no Debian server, or I may not do admin work there.'}", bad=True)
        return None
    return m.group(1), m.group(2), out


def bases_there(db):
    """A shell line that writes "db NAME" for each database that somebody made there."""
    if db.kind == "mysql":
        return "mariadb -NBe \"SELECT CONCAT('db ', schema_name) FROM information_schema.schemata WHERE schema_name NOT IN ('mysql','information_schema','performance_schema','sys')\" 2>/dev/null"
    return "cd / && runuser -u postgres -- psql -XAtc \"SELECT 'db ' || datname FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres'\" 2>/dev/null"


def installing(package):
    """A shell line that installs what is missing. A half finished install from before is repaired first, and a failure is one."""
    return (f"export DEBIAN_FRONTEND=noninteractive; [ \"$(dpkg-query -W -f '${{db:Status-Abbrev}}\\n' {package} 2>/dev/null | grep -c '^ii')\" = {len(package.split())} ] || "
            # its own updates may be running right now: then apt waits for them
            f"{{ wait='-o DPkg::Lock::Timeout=900 -o Dpkg::Options::=--force-confold'; apt-get $wait install -y -f >/dev/null 2>&1; dpkg --force-confold --configure -a; apt-get update -q; apt-get $wait install -y -f; "
            f"apt-get $wait install -y {package} || exit 1; }}")


def package_of(ui, db):
    return "mariadb-server" if db.kind == "mysql" else "postgresql-" + ask(ui, db, "SELECT current_setting('server_version_num')::int / 10000;")[0][0]


@action("dbcopy.setup")
@guided("A live copy on a second server", "Second server", "What", "Its own databases")
def setup(ui, w, target=None, **said):
    make(ui, w, said.get("server") or target)


@action("dbcopy.one")
@guided("A live copy of only one database", "Which database", "Second server")
def one(ui, w, target=None, **said):
    make(ui, w, said.get("server"), only=said.get("database") or target or True)


@action("dbcopy.rejoin")
@guided("Make the old main server a copy of this one", "Which server")
def rejoin(ui, w, target=None, **said):
    make(ui, w, said.get("server") or target, force=True)


def make(ui, w, given=None, only=None, force=False):
    db = the_db(ui, w, new=True)
    if not db:
        return
    if is_copy(ui, db):
        ui.say("This server is a copy itself. Set it up on the main server.", bad=True)
        return
    some = peers(ui, db)
    if only:
        only = databases.database(ui, w, db, only if only is not True else None)
    s = servers.pick(ui, w, given, name="Which server" if force else "Second server", one=True)
    old = next((p for p in some if p.name == s["name"]), None)
    if old and not force:
        ui.say(f"{db.name} has a live copy on {s['name']} already. Type: state of the live copy")
        return
    package = package_of(ui, db)
    got = addresses(ui, s, db, bases_there(db))
    if not got:
        return
    me, peer, out = got
    theirs = re.findall(r"(?m)^db (\S+)", out)
    if only and only in theirs:
        ui.say(f"{s['name']} has a database {only} already. It would be lost, so I don't touch it.", bad=True)
        return
    if theirs and not only and not force:
        w.pick("Its own databases", [(True, f"{s['name']} was the main server before, and shall follow this one now. Its databases ({', '.join(theirs[:6])}) are put aside, in a folder there")], hint=f"{s['name']} has databases of its own. If you need them, press Esc and take an empty server.")
        force = True
    p = Peer(s["name"], old.n if old else max([x.n for x in some], default=0) + 1, peer, only or "")
    word, port, aside = strong_password(24), PORT[db.kind], time.strftime("%Y%m%d-%H%M%S")
    lines = "".join(x.line() for x in some if x.name != p.name) + p.line()
    where, now = conf(db), read(ui, conf(db)) or ""
    level = "logical" if only or "wal_level = logical" in now or db.kind == "postgres" and ask(ui, db, "SHOW wal_level;")[0][0] == "logical" else "replica"
    text = MY.format(peers=lines, n=(re.findall(r"(?m)^server_id = (\d+)", now) or [1])[0]) if db.kind == "mysql" else PG.format(peers=lines, level=level)
    bare = lambda t: re.sub(r"(?m)^#.*\n", "", t)  # noqa: E731
    again = [] if bare(now) == bare(text) else [Run(f"systemctl restart {units(db)}", undo=f"systemctl restart {units(db)}", timeout=300)]
    rules = router.allow(ui, f"allow from {peer} to any port {port} proto tcp")
    go = (one_plan if only else whole_plan)(ui, db, s, p, me, port, word, package, theirs and aside)
    plan = [Put(where, text, "644"), *go["here first"], *again, *go["here"], *rules, Run(servers.far(s, installing(package)), show=f"(on {s['name']}) apt-get install {package}", timeout=1200), *go["there"]]
    notes = [STOPS] if again else []
    notes += [f"{only} is made new there. Everything else on {s['name']} stays as it is.", "A new table or column doesn't go along by itself: make it there too." if db.kind == "postgres" else "Only this database goes along. Users don't."] if only else ["It is no backup: what is deleted here is deleted there too. Keep the nightly backups.", "The users and passwords of the database are copied too."]
    notes += [f"ALL databases that are on {s['name']} now ({', '.join(theirs[:8])}) are taken out of use there. Their files stay in {go['aside']}."] if theirs and not only else []
    if not carry_out(ui, f"Keep a live copy of {only or db.name} on {s['name']}?", plan, f"{s['name']} has a live copy of {'the database ' + only if only else 'all databases in ' + db.name}. Type: state of the live copy", notes, level=2 if theirs and not only else 1, undoable=False):
        return
    wait = "for i in 1 2 3 4 5 6 7 8; do sleep 1; r=$(" + p.question(db) + "); case \"$r\" in *'IO_Running: Yes'*|t*'|1|'*) break;; esac; done; echo \"$r\""
    good, words = in_words(db, *servers.on(s, wait, True, 40))
    if not good:
        ui.say(f"The copy is there, but {words}", bad=True)


def whole_plan(ui, db, s, p, me, port, word, package, aside):
    """Steps for a copy of everything. aside: put the databases there away first, with this time in the name."""
    peer, where = p.ip, conf(db)
    if db.kind == "mysql":
        far_conf = MY.format(peers="", n=p.n + 1).replace("bind-address = 0.0.0.0\n", "") + "read_only = 1\nrelay_log = relay-bin\n"
        folder = f"/var/lib/mysql.before-{aside}"
        fresh = [Run(servers.far(s, f"set -e; systemctl stop mariadb; mv /var/lib/mysql {folder}; install -d -m 755 -o mysql -g mysql /var/lib/mysql; mariadb-install-db --user=mysql --skip-test-db >/dev/null; systemctl start mariadb"), show=f"(on {s['name']}) put the old databases into {folder}", timeout=300)] if aside else []
        there = [*fresh, Run(servers.far(s, far_put(where, far_conf) + " && systemctl restart mariadb"), show=f"(on {s['name']}) the same settings, but only for reading", timeout=200),
                 Run(f"set -o pipefail; {db.dump} --all-databases --master-data=1 --gtid --single-transaction --routines --events --triggers --flush-privileges | gzip -1 | " + servers.far(s, "gunzip | mariadb"), show=f"copy all databases to {s['name']}", timeout=36000),
                 Run(servers.far(s, "mariadb"), data=f"FLUSH PRIVILEGES; {follow(me, port, word)}\n", show=f"(on {s['name']}) follow this server")]
        return {"here first": [], "here": [reader(db, peer, word)], "there": there, "aside": folder}
    ver = package.split("-")[1]
    hba, data = f"/etc/postgresql/{ver}/main/pg_hba.conf", f"/var/lib/postgresql/{ver}/main"
    folder = f"{data}.before-{aside or 'jpp'}"
    pg_there = (f"set -e; pg_ctlcluster {ver} main stop || true; " + ("" if aside else f"rm -rf {folder}; ") + f"mv {data} {folder}; rm -f {where}; read -r w; {pass_file(me, port, p.role)}; "
                f"cd /; runuser -u postgres -- env PGPASSFILE=/var/lib/postgresql/.pgpass-jpp pg_basebackup -h {me} -p {port} -U {p.role} -D {data} -R -X stream -S {p.role} -w; chmod 700 {data}; pg_ctlcluster {ver} main start")
    return {"here first": [let_in(ui, hba, f"host replication {p.role} {peer}/32 scram-sha-256   # j++ live copy")], "here": [slot_and_role(db, p.role, word, peer)],
            "there": [Run(servers.far(s, f"[ -d /etc/postgresql/{ver}/main ] || pg_createcluster {ver} main"), show=f"(on {s['name']}) pg_createcluster {ver} main"), Run(servers.far(s, pg_there), data=word + "\n", show=f"(on {s['name']}) pg_basebackup: copy everything, then follow this server", timeout=36000)], "aside": folder}


def one_plan(ui, db, s, p, me, port, word, package, aside):
    """Steps for a copy of a single database."""
    name = p.db
    if db.kind == "mysql":
        far_conf = f"# Written by j++: a live copy of only {name}\n[mysqld]\nserver_id = {p.n + 1}\nrelay_log = relay-bin\nreplicate_wild_do_table = {name.replace('_', chr(92) + '_')}.%\n"
        there = [Run(servers.far(s, far_put(conf(db), far_conf) + " && systemctl restart mariadb"), show=f"(on {s['name']}) take only the changes of {name}", timeout=200),
                 Run(f"set -o pipefail; {db.dump} --databases {q(name)} --master-data=1 --gtid --single-transaction --routines --triggers | gzip -1 | " + servers.far(s, "gunzip | mariadb"), show=f"copy {name} to {s['name']}", timeout=36000),
                 Run(servers.far(s, "mariadb"), data=follow(me, port, word) + "\n", show=f"(on {s['name']}) follow this server")]
        return {"here first": [], "here": [reader(db, p.ip, word)], "there": there, "aside": ""}
    ver = package.split("-")[1]
    hba, sub = f"/etc/postgresql/{ver}/main/pg_hba.conf", f"jpp_{re.sub('[^a-z0-9_]', '_', name.lower())}_{p.n}"
    here = [sql(db, f"DROP ROLE IF EXISTS {p.role}; CREATE ROLE {p.role} LOGIN REPLICATION PASSWORD {lit(word)}; GRANT pg_read_all_data TO {p.role};", undo=f"DROP ROLE IF EXISTS {p.role};", show=f"a database user {p.role} who may only read, from {p.ip}"),
            sql(db, "DO $$ BEGIN CREATE PUBLICATION jpp_all FOR ALL TABLES; EXCEPTION WHEN duplicate_object THEN NULL; END $$;", database=name, show=f"CREATE PUBLICATION jpp_all FOR ALL TABLES   (in {name})")]
    bare = [r[0] for r in ask(ui, db, "SELECT c.oid::regclass::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE relkind = 'r' AND nspname NOT IN ('pg_catalog', 'information_schema') AND relreplident = 'd' AND NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = c.oid AND i.indisprimary);", name)]
    if bare:                        # without a key, PostgreSQL refuses to change rows of a table that is published
        here.insert(1, sql(db, " ".join(f"ALTER TABLE {t} REPLICA IDENTITY FULL;" for t in bare), database=name, show=f"tables without a primary key ({', '.join(bare[:5])}) send the whole row"))
    psql = "cd / && runuser -u postgres -- psql -X -q -v ON_ERROR_STOP=1"
    text = f"CREATE SUBSCRIPTION {sub} CONNECTION {lit(f'host={me} port={port} dbname={name} user={p.role} password={word}')} PUBLICATION jpp_all;\n"
    there = [Run(servers.far(s, f"[ -d /etc/postgresql/{ver}/main ] || pg_createcluster --start {ver} main; {psql} -d postgres -c {q('CREATE DATABASE ' + db.ident(name))}"), show=f"(on {s['name']}) CREATE DATABASE {name}"),
             Run(f"set -o pipefail; cd / && runuser -u postgres -- pg_dump --schema-only --no-owner --no-acl --no-publications --no-subscriptions {q(name)} | " + servers.far(s, f"{psql} -d {q(name)} >/dev/null"), show=f"the empty tables of {name} go there", timeout=600),
             Run(servers.far(s, f"{psql} -d {q(name)}"), data=text, show=f"(on {s['name']}) CREATE SUBSCRIPTION {sub}: take the rows, then every change", timeout=300)]
    return {"here first": [let_in(ui, hba, f"host {name} {p.role} {p.ip}/32 scram-sha-256   # j++ live copy")], "here": here, "there": there, "aside": ""}


def follow(host, port, word, user=USER):
    return f"STOP SLAVE; CHANGE MASTER TO MASTER_HOST={lit(host)}, MASTER_PORT={port}, MASTER_USER='{user}', MASTER_PASSWORD={lit(word)}, MASTER_USE_GTID=slave_pos; START SLAVE;"


def reader(db, peer, word):
    return sql(db, f"CREATE OR REPLACE USER {USER}@{lit(peer)} IDENTIFIED BY {lit(word)}; GRANT REPLICATION SLAVE ON *.* TO {USER}@{lit(peer)};", undo=f"DROP USER IF EXISTS {USER}@{lit(peer)};", show=f"a database user {USER} who may only read the changes, from {peer}")


def pass_file(host, port, role):
    """PostgreSQL finds the password in here. It is read into $w before."""
    return f"install -m 600 -o postgres /dev/null /var/lib/postgresql/.pgpass-jpp; echo \"{host}:{port}:*:{role}:$w\" > /var/lib/postgresql/.pgpass-jpp"


def let_in(ui, hba, line):
    text = "\n".join(ln for ln in (read(ui, hba) or "").rstrip("\n").split("\n") if ln.split("#")[0].split()[:4] != line.split("#")[0].split()[:4])
    return Put(hba, f"{text}\n{line}\n")


def slot_and_role(db, role, word, peer):
    return sql(db, f"SELECT pg_drop_replication_slot('{role}') FROM pg_replication_slots WHERE slot_name = '{role}' AND NOT active; DO $$ BEGIN CREATE ROLE {role}; EXCEPTION WHEN duplicate_object THEN NULL; END $$; ALTER ROLE {role} LOGIN REPLICATION PASSWORD {lit(word)}; SELECT pg_create_physical_replication_slot('{role}');",
               undo=f"SELECT pg_drop_replication_slot('{role}') FROM pg_replication_slots WHERE slot_name = '{role}'; DROP ROLE IF EXISTS {role};", show=f"a database user {role} who may only read the changes, from {peer}")


@action("dbcopy.promote")
@guided("Use the copy as the main database")
def promote(ui, w, target=None, **said):
    db = the_db(ui, w)
    if not db:
        return
    main = is_copy(ui, db)
    if not main:
        some = peers_of(ui, db)
        ui.say(f"This server is the main one. If it still works, type: swap the main database and the copy. If it is broken, open j++ on {some[0]} and type the same there." if some else "This server has no copy of another one.")
        return
    if db.kind == "mysql":
        plan = [sql(db, "STOP SLAVE; RESET SLAVE ALL; SET GLOBAL read_only = 0;"), Run(f"sed -i '/^read_only/d; /^relay_log/d' {conf(db)}", fine=True)]
    else:
        plan = [sql(db, "SELECT pg_promote();"), Run("rm -f /var/lib/postgresql/.pgpass-jpp")]
    carry_out(ui, "Use this copy as the main database?", plan, f"This server is the main one now. {db.name} takes changes here.", [f"Do this when {main} is gone for good, or after you stopped it. From now on, the two go separate ways.", "Then let your programs use this server.", "When the old one works again, type here: make the old main server a copy again", "This can't be undone."], level=2, undoable=False)


@action("dbcopy.swap")
@guided("Swap the main server and the copy", "Which copy")
def swap(ui, w, target=None, **said):
    """A planned change: nothing is lost, because this server stops taking changes first."""
    db = the_db(ui, w)
    if not db:
        return
    p = pick_peer(ui, w, db, said.get("server") or target, whole=True)
    if not p:
        return
    if len(peers(ui, db)) > 1:
        ui.say("This works with one copy. Remove the other ones first, and set them up again on the new main server.", bad=True)
        return
    s = p.server
    good, words = state(ui, db, p)
    if not good or "paused" in words or "late on" in words:
        ui.say(f"{p.name} isn't ready to take over: {words}", bad=True)
        return
    got = addresses(ui, s, db)
    if not got:
        return
    me, peer, _ = got
    word, port, where, mine = strong_password(24), PORT[db.kind], conf(db), Peer(re.sub(r"[^\w.-]", "-", system.run(["hostname"])[1].strip()) or "old-main", 1, me)
    door = f"command -v ufw >/dev/null && ufw allow from {me} to any port {port} proto tcp >/dev/null; true"
    if db.kind == "mysql":
        there = f"set -e; {far_put(where, MY.format(peers=mine.line(), n=p.n + 1))}; mariadb -e 'STOP SLAVE; RESET SLAVE ALL; SET GLOBAL read_only = 0'; systemctl restart mariadb; read -r w; echo \"CREATE OR REPLACE USER {USER}@'{me}' IDENTIFIED BY '$w'; GRANT REPLICATION SLAVE ON *.* TO {USER}@'{me}';\" | mariadb; {door}"
        here_conf = MY.format(peers="", n=(re.findall(r"(?m)^server_id = (\d+)", read(ui, where) or "") or [1])[0]) + "read_only = 1\nrelay_log = relay-bin\n"
        plan = [sql(db, "SET GLOBAL read_only = 1;", undo="SET GLOBAL read_only = 0;", show="this server takes no changes any more"),
                Run("set -o pipefail; mariadb -NBe 'SELECT @@gtid_binlog_pos' | " + servers.far(s, "read -r p; [ \"$(mariadb -NBe \"SELECT MASTER_GTID_WAIT('$p', 120)\")\" = 0 ] || { echo 'The copy did not get everything in two minutes.'; exit 1; }"), show=f"wait until {p.name} has every change", timeout=150),
                Put(where, here_conf, "644"), Run(servers.far(s, there), data=word + "\n", show=f"(on {p.name}) become the main one", timeout=300), Run("systemctl restart mariadb", timeout=300),
                sql(db, f"SET GLOBAL gtid_slave_pos = @@GLOBAL.gtid_binlog_pos; {follow(peer, port, word)}", show=f"follow {p.name}"),
                Run(f"for i in $(seq 20); do sleep 1; out=$({ASK_MY}); [ \"$(echo \"$out\" | grep -cE 'Slave_(IO|SQL)_Running: Yes')\" = 2 ] && exit 0; done; echo \"$out\" | grep -E '_Error: .'; exit 1", show="does this server get the changes?", timeout=60)]
    else:
        ver = package_of(ui, db).split("-")[1]
        data, unit = f"/var/lib/postgresql/{ver}/main", f"postgresql@{ver}-main"
        hba = f"/etc/postgresql/{ver}/main/pg_hba.conf"
        psql = "cd / && runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1"
        there = (f"set -e; {far_put(where, PG.format(peers=mine.line(), level='replica'))}; sed -i '/^host replication {USER} /d' {hba}; echo 'host replication {USER} {me}/32 scram-sha-256   # j++ live copy' >> {hba}; {psql} -c 'SELECT pg_promote()' >/dev/null; systemctl restart {unit}; read -r w; "
                 f"echo \"ALTER ROLE {USER} LOGIN REPLICATION PASSWORD '$w'; SELECT pg_create_physical_replication_slot('{USER}');\" | ({psql}) >/dev/null; rm -f /var/lib/postgresql/.pgpass-jpp; {door}")
        there = there.replace(USER, p.role) if p.role != USER else there
        here_ = (f"set -e; read -r w; {pass_file(peer, port, p.role)}; touch {data}/standby.signal; chown postgres:postgres {data}/standby.signal; sed -i '/^primary_/d' {data}/postgresql.auto.conf; "
                 f"echo \"primary_conninfo = 'host={peer} port={port} user={p.role} passfile=/var/lib/postgresql/.pgpass-jpp'\" >> {data}/postgresql.auto.conf; echo \"primary_slot_name = '{p.role}'\" >> {data}/postgresql.auto.conf; rm -f {where}; systemctl start {unit}")
        plan = [Run(f"systemctl stop {unit}", undo=f"systemctl start {unit}", show="this server takes no changes any more", timeout=300),
                Run(f"set -o pipefail; /usr/lib/postgresql/{ver}/bin/pg_controldata {data} | sed -n 's/^Latest checkpoint location: *//p' | " + servers.far(s, f"read -r p; for i in $(seq 60); do [ \"$({psql} -c \"SELECT pg_last_wal_replay_lsn() >= '$p'\")\" = t ] && exit 0; sleep 1; done; echo 'The copy did not get everything in a minute.'; exit 1"), show=f"wait until {p.name} has every change", timeout=100),
                Run(servers.far(s, there), data=word + "\n", show=f"(on {p.name}) become the main one", timeout=300), Run(here_, data=word + "\n", show=f"follow {p.name}", timeout=300),
                Run(f"for i in $(seq 30); do [ \"$({psql} -c \"SELECT count(*) FROM pg_stat_wal_receiver WHERE status = 'streaming'\")\" = 1 ] && exit 0; sleep 1; done; tail -n 4 /var/log/postgresql/postgresql-{ver}-main.log; exit 1", show="does this server get the changes?", timeout=90),
                sql(db, f"SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots WHERE slot_name LIKE '{USER}%' AND NOT active;", show="forget the old slot")]
    if carry_out(ui, f"Make {p.name} the main server, and this one the copy?", plan, f"{p.name} is the main one now, and this server follows it.", ["Nothing is lost: this server stops taking changes first, and waits until the other one has all of them.", "Programs can't write for a moment. Afterwards they must use the other server.", f"To swap back, type the same on {p.name}."], level=2, name=p.name, undoable=False):
        ui.page("The two are swapped", f"The main server is {p.name}, at {peer}, port {port}.\nThis server ({me}) is the copy now and can only be read.\n\nLet your programs use the new address: type change the database address of the website.\n\nThe nightly backups of this server still work: a copy can be backed up too.")


@action("dbcopy.pause")
@guided("Pause or continue the live copy", "Which copy")
def pause(ui, w, target=None, **said):
    db = the_db(ui, w)
    if not db:
        return
    off, on_ = ("mariadb -e 'STOP SLAVE'", "mariadb -e 'START SLAVE'") if db.kind == "mysql" else [f"cd / && runuser -u postgres -- psql -XAtqc 'SELECT pg_wal_replay_{x}()' >/dev/null" for x in ("pause", "resume")]
    if is_copy(ui, db):
        out = look(ui, "sh", "-c", ASK_MY if db.kind == "mysql" else ASK_PG, root=True)[1]
        s, name, go = None, "This server", lambda line: line
        words = in_words(db, 0, out)[1]
    else:
        p = pick_peer(ui, w, db, said.get("server") or target)
        if not p:
            return
        s, name, go = p.server, p.name, lambda line: servers.far(p.server, line)
        if p.db and db.kind == "postgres":
            off, on_ = [f"cd / && s=$(runuser -u postgres -- psql -XAt -d {q(p.db)} -c \"SELECT subname FROM pg_subscription WHERE subname LIKE 'jpp\\_%' LIMIT 1\") && runuser -u postgres -- psql -XAtq -d {q(p.db)} -c \"ALTER SUBSCRIPTION $s {x}\"" for x in ("DISABLE", "ENABLE")]
        words = state(ui, db, p)[1]
    typed = getattr(ui, "typed", "").lower()
    paused = "paused" in words or bool(re.search(r"\b(continue|resume|go on|start)\b", typed)) or bool(p_off(words))
    if paused:
        carry_out(ui, f"Continue the live copy ({name})?", [Run(go(on_), undo=go(off), show=("" if s is None else f"(on {name}) ") + "go on taking the changes")], f"{name} takes the changes again, and catches up.")
    else:
        carry_out(ui, f"Pause the live copy ({name})?", [Run(go(off), undo=go(on_), show=("" if s is None else f"(on {name}) ") + "take no changes for now")], f"{name} takes no changes now. To go on, type: continue the live copy", ["It can still be read, but stays as it is at this moment.", "Don't leave it like that for days: the main server keeps the changes for it only for a week, or 10 GB."])


@action("dbcopy.skip")
@guided("Leave out the change that stopped the live copy", "Which copy")
def skip(ui, w, target=None, **said):
    db = the_db(ui, w)
    if not db:
        return
    if db.kind != "mysql":
        ui.say("A live copy of PostgreSQL has no single changes to leave out. To see what it needs, type: is the copy up to date")
        return
    if is_copy(ui, db):
        name, go, words = "This server", lambda line: line, in_words(db, 0, look(ui, "sh", "-c", ASK_MY, root=True)[1])[1]
    else:
        stopped = [p.name for p in peers(ui, db) if p.server and state(ui, db, p)[1].startswith("it stopped")]
        p = pick_peer(ui, w, db, said.get("server") or target or (stopped[0] if len(stopped) == 1 else None))
        if not p:
            return
        name, go, words = p.name, lambda line: servers.far(p.server, line), state(ui, db, p)[1]
    if not words.startswith("it stopped"):
        ui.say(f"{name} didn't stop over an error. Its state: {words}")
        return
    carry_out(ui, f"Leave out this change on {name[0].lower() + name[1:] if name.startswith('This') else name}?",
              [Run(go("mariadb -e 'STOP SLAVE; SET GLOBAL sql_slave_skip_counter = 1; START SLAVE'"), show=("" if name == "This server" else f"(on {name}) ") + "SET GLOBAL sql_slave_skip_counter = 1; START SLAVE"),
               Run(go(f"for i in 1 2 3 4 5; do sleep 1; out=$({ASK_MY}); echo \"$out\" | grep -q 'Slave_SQL_Running: Yes' && exit 0; done; echo \"$out\" | grep -E 'Last_SQL_Error: .' || echo \"It still stands still.\"; exit 1"), show="does it go on?")],
              f"{name} left out that change and goes on. To see if the two are still the same, type: compare the live copy with the main database",
              [f"What stopped it: {words[12:]}", "That one change will be missing in the copy, so the two may differ there. When you want to be sure: remove the live copy and set it up again."], level=2, undoable=False)


def p_off(words):
    """A copy of one database in PostgreSQL that was switched off looks like one that doesn't get the changes."""
    return words.startswith("it doesn't get the changes")


@action("dbcopy.late")
@guided("A live copy that is late on purpose", "Which copy", "How late")
def late(ui, w, target=None, **said):
    """When somebody deletes something by mistake, the late copy still has it for a while."""
    db = the_db(ui, w)
    if not db:
        return
    p = pick_peer(ui, w, db, said.get("server") or target, whole=True)
    if not p:
        return
    m = re.search(r"(\d+|an?|one|two|three) (minute|hour)", getattr(ui, "whole", "").lower())
    given = str({"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}.get(m.group(1)) or int(m.group(1))) if m else None
    given = str(int(given) * (60 if m.group(2) == "hour" else 1)) if m else "0" if re.search(r"no longer|not (?:be )?(?:late|behind)|any ?more|catch up|up to date", getattr(ui, "whole", "").lower()) else None
    n = w.ask("How late", "How many minutes shall it be behind? 0: not late any more", "60", check=is_number(0, 10080), given=given)
    words = state(ui, db, p)[1]
    old = int((re.findall(r"on purpose, by (\d+)", words) or [0])[0])
    line = lambda x: servers.far(p.server, f"mariadb -e 'STOP SLAVE; CHANGE MASTER TO MASTER_DELAY = {int(x) * 60}; START SLAVE'" if db.kind == "mysql" else f"cd / && printf %s\\\\n \"ALTER SYSTEM SET recovery_min_apply_delay = '{x}min';\" 'SELECT pg_reload_conf();' | runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 >/dev/null")  # noqa: E731
    carry_out(ui, f"Let {p.name} be {n} minutes behind?" if n != "0" else f"Let {p.name} be up to date again?", [Run(line(n), undo=line(old), show=f"(on {p.name}) take each change {n} minutes later")], f"{p.name} is {n} minutes behind from now on." if n != "0" else f"{p.name} catches up now.",
              ["When somebody deletes something here by mistake, it is still there for that long. Then type at once: pause the live copy", "It can't take over quickly while it is late."] if n != "0" else [])


@action("dbcopy.slots")
def slots(ui, target=None):
    db = engine(ui, None, ("postgres",))
    rows = ask(ui, db, "SELECT slot_name, slot_type, coalesce(database, ''), CASE WHEN active THEN 'in use' ELSE 'NOT IN USE' END, pg_size_pretty(pg_wal_lsn_diff(CASE WHEN pg_is_in_recovery() THEN pg_last_wal_receive_lsn() ELSE pg_current_wal_lsn() END, restart_lsn)), coalesce(wal_status, '') FROM pg_replication_slots ORDER BY 1;")
    idle = [r for r in rows if len(r) > 3 and r[3] == "NOT IN USE"]
    ui.page("Replication slots", (table(rows, ["Slot", "Kind", "Database", "", "Kept for it", "State"]) + ("\n\nA slot that nobody uses makes PostgreSQL keep all changes, until the disk is full. When its copy is gone for good, type: open a database, and there: SELECT pg_drop_replication_slot('" + idle[0][0] + "');" if idle else "")) if rows else "There are none. Each live copy has one.")


@action("dbcopy.compare")
@guided("Is the copy the same as the main database?", "Which copy", "Which database")
def same(ui, w, target=None, **said):
    from . import dblook
    db = the_db(ui, w)
    if not db:
        return
    p = pick_peer(ui, w, db, said.get("server"))
    if not p:
        return
    names = [p.db] if p.db else [n for n, _, _ in databases.databases(ui, db)]
    name = w.pick("Which database", names, given=said.get("database") or target)
    ui.say("Counting and comparing on both servers. Big tables take a while...")
    a = look(ui, "sh", "-c", dblook.fingerprint(db, name), root=True, timeout=3600)[1]
    code, b = servers.on(p.server, dblook.fingerprint(db, name), True, 3600)
    if code and "rows " not in b:
        ui.fail(f"{p.name} didn't answer", servers.reason(p.server, code, b) or b)
        return
    dblook.compare(ui, f"{name} here and on {p.name}", a, b, "this server", p.name)


@action("dbcopy.share")
@guided("Send reads to the copies", "Who answers", "Port")
def share(ui, w, target=None, **said):
    """One address for programs that only read. haproxy shares them between the copies."""
    from . import balance
    from .steps import is_port, need
    db = the_db(ui, w)
    if not db:
        return
    some = [p for p in peers(ui, db) if p.ip and not p.db]
    if not some:
        ui.say("This server is the copy itself. Do this on the main server." if is_copy(ui, db) else "This needs a live copy of all databases on another server. Type: set up replication")
        return
    words = {p.name: state(ui, db, p) for p in some}
    late = [n for n, (good, text) in words.items() if "late on purpose" in text]        # who reads there would get what was true an hour ago
    some = [p for p in some if words[p.name][0] and p.name not in late and not words[p.name][1].startswith("paused")]
    if not some:
        ui.say(f"{late[0]} is late on purpose, so it isn't good for reading. Type: keep the copy no longer behind" if late else "No live copy is up to date now, so none is good for reading. Type: is the copy up to date", bad=True)
        return
    port, name = PORT[db.kind], f"{db.service}-read"
    groups = balance.groups(ui)
    if any(g.name == name for g in groups):
        ui.run_action("balance.status")
        return
    also = w.pick("Who answers", [(False, "Only the copies, so that this server has less to do"), (True, "The copies and this server")])
    busy = look(ui, "sh", "-c", "ss -Hltn | awk '{print $4}' | sed 's/.*://'")[1].split()
    at = w.ask("Port", "At which port of this server?", next(str(x) for x in range(port + 1, port + 90) if str(x) not in busy), check=lambda t: is_port(t) or (f"Port {t} is in use." if t in busy else None), given=said.get("port"))
    if not need(ui, "haproxy", "haproxy shares the connections between the copies.", "haproxy"):
        return
    g = balance.Group(name, at, "tcp", "leastconn", f"{'mysql' if db.kind == 'mysql' else 'pgsql'}-check user jpp_check")
    g.servers = [[p.name, f"{p.ip}:{port}", True] for p in some] + ([["here", f"127.0.0.1:{port}", True]] if also else [])
    me = [addresses(ui, p.server, db) if p.server else None for p in some]
    if not all(me):
        return
    plan = []
    if db.kind == "mysql":
        hosts = sorted({m[0] for m in me})
        plan.append(sql(db, " ".join(f"CREATE USER IF NOT EXISTS jpp_check@{lit(h)};" for h in [*hosts, "127.0.0.1", "localhost"]), undo=" ".join(f"DROP USER IF EXISTS jpp_check@{lit(h)};" for h in [*hosts, "127.0.0.1", "localhost"]), show="a database user jpp_check without any rights, that haproxy knocks with"))
    for p, (mine, _, _) in zip(some, me):
        door = f"command -v ufw >/dev/null && ufw allow from {mine} to any port {port} proto tcp >/dev/null; true"
        if db.kind == "mysql":
            line = f"grep -q '^bind-address' {conf(db)} || {{ echo 'bind-address = 0.0.0.0' >> {conf(db)}; systemctl restart mariadb; }}; {door}"
        else:
            ver = folder_of(db).split("/")[3]
            hba = f"/etc/postgresql/{ver}/main/pg_hba.conf"
            line = f"grep -q 'j++ shared reads' {hba} || echo 'host all all {mine}/32 scram-sha-256   # j++ shared reads' >> {hba}; [ -s {conf(db)} ] || {{ {far_put(conf(db), '# Written by j++' + chr(10) + 'listen_addresses = ' + chr(39) + '*' + chr(39) + chr(10))}; systemctl restart postgresql@{ver}-main; }}; systemctl reload postgresql@{ver}-main; {door}"
        plan.append(Run(servers.far(p.server, line), show=f"(on {p.name}) let this server in", timeout=200))
    if carry_out(ui, f"Send reads to {', '.join(p.name for p in some)}?", plan + balance.store(ui, [*groups, g]), f"Reads go to the copies at port {at} of this server.", ["Programs that only read use the new port. Those that change something keep using the main one.", "A copy that doesn't answer is left out until it is back."]):
        ui.page("Two ports now", f"Changing and reading:   this server, port {port}\nOnly reading:           this server, port {at}\n\nThe copies see the visits as coming from this server ({me[0][0]}). " + ("So the database user must be allowed from there: type let a database user connect from another server." if db.kind == "mysql" else "Users and passwords stay the same."))


@action("dbcopy.remove")
@guided("Remove the live copy", "Which copy")
def remove(ui, w, target=None, **said):
    db = the_db(ui, w)
    if not db:
        return
    some = peers(ui, db)
    if not some:
        ui.say("This server has no live copy on another one." if not is_copy(ui, db) else "This server is the copy. Type the same on the main server.")
        return
    name = some[0].name if len(some) == 1 else w.pick("Which copy", [p.name for p in some], given=said.get("server") or target)
    p = next(x for x in some if x.name == name)
    s, port, last = p.server, PORT[db.kind], len(some) == 1
    rest = []
    if db.kind == "mysql":
        there = f"mariadb -e 'STOP SLAVE; RESET SLAVE ALL; SET GLOBAL read_only = 0'; rm -f {conf(db)}; systemctl restart mariadb"
        hosts = [p.ip] if p.ip else [r[0] for r in ask(ui, db, f"SELECT host FROM mysql.user WHERE user = '{USER}';")]
        mine = [sql(db, " ".join(f"DROP USER IF EXISTS {USER}@{lit(h)};" for h in hosts))] if hosts else []
    else:
        hba = folder_of(db).replace("/conf.d", "/pg_hba.conf")
        text = read(ui, hba) or ""
        hosts = [p.ip] if p.ip else re.findall(rf"(?m)^host replication {p.role} ([\d.]+)/32", text)
        rest = [Put(hba, re.sub(rf"(?m)^host \S+ {p.role} .*\n", "", text))]
        if p.db:
            psql = f"runuser -u postgres -- psql -XAt -d {q(p.db)}"
            there = f"cd / && for x in $({psql} -c \"SELECT subname FROM pg_subscription WHERE subname LIKE 'jpp\\_%'\"); do {psql} -c \"DROP SUBSCRIPTION $x\"; done"
            mine = [sql(db, f"SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots WHERE slot_name LIKE 'jpp\\_%\\_{p.n}' AND NOT active; DROP ROLE IF EXISTS {p.role};")]
            mine += [sql(db, "DROP PUBLICATION IF EXISTS jpp_all;", database=p.db)] if not any(x.db == p.db for x in some if x is not p) else []
        else:
            there = "cd / && runuser -u postgres -- psql -XAtc 'SELECT pg_promote()'; rm -f /var/lib/postgresql/.pgpass-jpp; rm -rf /var/lib/postgresql/*/main.before-jpp"
            mine = [Run(f"for i in 1 2 3 4 5 6 7 8 9 10; do [ \"$(cd / && runuser -u postgres -- psql -XAtc \"SELECT active FROM pg_replication_slots WHERE slot_name = '{p.role}'\")\" = t ] || exit 0; sleep 1; done; true", show="wait until the copy is gone"),
                    sql(db, f"SELECT pg_drop_replication_slot('{p.role}') FROM pg_replication_slots WHERE slot_name = '{p.role}' AND NOT active; DROP ROLE IF EXISTS {p.role};")]
    text = re.sub(rf"(?m)^#: peer {re.escape(name)}\b.*\n", "", read(ui, conf(db)) or "")
    end = [Run(f"rm -f {conf(db)}"), Run(f"systemctl restart {units(db)}", timeout=200)] if last else [Put(conf(db), text, "644")]
    plan = [*([Run(servers.far(s, there), show=f"(on {name}) stop following this server", fine=True, timeout=200)] if s else []), *mine, *rest, *end, *([] if last or db.kind == "mysql" else [sql(db, "SELECT pg_reload_conf();", show="load the settings again")]), *router.close(ui, *[f"allow from {ip} to any port {port} proto tcp" for ip in hosts])]
    from . import balance
    rows = balance.groups(ui)
    shared = next((g for g in rows if g.name == f"{db.service}-read"), None)
    if shared and p.ip:                 # nobody shall be sent to a copy that isn't one any more
        stay = [x for x in shared.servers if not x[1].startswith(p.ip + ":")]
        shared.servers, keep = stay or shared.servers, any(x[0] != "here" for x in stay)
        plan += balance.store(ui, rows) if keep else balance.without(ui, rows, [shared])
    carry_out(ui, f"Stop the live copy on {name}?", plan, f"{name} doesn't follow this server any more. It keeps the databases as they were.", [STOPS] if last else [], undoable=False)
