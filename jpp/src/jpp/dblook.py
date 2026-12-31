"""Looking at the databases: what they do, who may do what, what makes them slow, how they grow. Nothing here changes
anything in a database. For what happened earlier, "j++ --db-measure" writes a few numbers down every five minutes."""
import glob
import json
import os
import re
import subprocess
import time

from . import databases, dbserver, history, system
from .databases import ask, engine, lit, sql
from .steps import SELF, Put, Run, Stop, action, carry_out, guided, is_number, lines_of, look, q, table
from .theme import S
from .things import Thing

NUMBERS, LIMITS = "/var/lib/jpp/watch/databases.jsonl", "/etc/jpp/database-limits.json"
KEPT = 90 * 86400
HIDE = "'mysql','sys','information_schema','performance_schema'"


# ---------- one question, one page ----------

# key: (title, headings, question for MariaDB, for PostgreSQL ("each": in every database), what an empty answer means, note)
LOOKS = {
    "hit": ("How much is found in memory", ("What", ""),
            "SELECT 'Found in memory', CONCAT(ROUND(100 - 100 * (SELECT variable_value FROM information_schema.global_status WHERE variable_name = 'INNODB_BUFFER_POOL_READS') / GREATEST((SELECT variable_value FROM information_schema.global_status WHERE variable_name = 'INNODB_BUFFER_POOL_READ_REQUESTS'), 1), 2), '%') "
            "UNION ALL SELECT 'Read from the disk so far', (SELECT variable_value FROM information_schema.global_status WHERE variable_name = 'INNODB_BUFFER_POOL_READS') UNION ALL SELECT 'Memory for the rows', CONCAT(@@innodb_buffer_pool_size DIV 1048576, ' MB') "
            "UNION ALL SELECT 'Used of it', CONCAT(ROUND((SELECT variable_value FROM information_schema.global_status WHERE variable_name = 'INNODB_BUFFER_POOL_BYTES_DATA') / 1048576), ' MB');",
            "SELECT 'Found in memory, all databases', round(100.0 * sum(blks_hit) / greatest(sum(blks_hit + blks_read), 1), 2) || '%' FROM pg_stat_database UNION ALL SELECT datname, round(100.0 * blks_hit / greatest(blks_hit + blks_read, 1), 2) || '%' FROM pg_stat_database WHERE datname IS NOT NULL AND datname NOT LIKE 'template%' UNION ALL SELECT 'Memory for the rows', current_setting('shared_buffers');",
            "", "Good is 99% and more. With less, give the database more memory: type memory for the database"),
    "encrypted": ("Are the connections encrypted?", ("Who", "From", "Encrypted"),
                  "SELECT 'Encrypted connections so far', '', variable_value FROM information_schema.global_status WHERE variable_name = 'SSL_FINISHED_ACCEPTS' UNION ALL SELECT 'All connections so far', '', variable_value FROM information_schema.global_status WHERE variable_name = 'CONNECTIONS' "
                  "UNION ALL SELECT 'Encryption possible', '', @@have_ssl UNION ALL SELECT 'Encryption is a must', '', IF(@@require_secure_transport, 'YES', 'NO') UNION ALL SELECT user, SUBSTRING_INDEX(host, ':', 1), IF(host LIKE 'localhost%' OR host = '', 'not needed: on this server', 'see above') FROM information_schema.processlist WHERE user NOT IN ('system user', 'event_scheduler') GROUP BY 1, 2, 3;",
                  "SELECT usename, coalesce(host(client_addr), 'this server'), CASE WHEN ssl THEN 'yes, ' || version WHEN client_addr IS NULL THEN 'not needed: on this server' ELSE 'NO' END FROM pg_stat_ssl JOIN pg_stat_activity USING (pid) WHERE backend_type = 'client backend' AND pid <> pg_backend_pid();",
                  "Nobody is connected right now.", "To turn it on or make it a must, type: encrypt the connections to the database"),
    "rights": ("All rights of all database users", ("User", "Where", "May"),
               "SELECT REPLACE(grantee, '\\'', ''), CONCAT('everything', IF(MAX(is_grantable) = 'YES', ', and may give it on', '')), GROUP_CONCAT(privilege_type SEPARATOR ', ') FROM information_schema.user_privileges WHERE privilege_type <> 'USAGE' GROUP BY 1 "
               "UNION ALL SELECT REPLACE(grantee, '\\'', ''), CONCAT('database ', table_schema), GROUP_CONCAT(privilege_type SEPARATOR ', ') FROM information_schema.schema_privileges GROUP BY grantee, table_schema "
               "UNION ALL SELECT REPLACE(grantee, '\\'', ''), CONCAT('table ', table_schema, '.', table_name), GROUP_CONCAT(privilege_type SEPARATOR ', ') FROM information_schema.table_privileges GROUP BY grantee, table_schema, table_name ORDER BY 1, 2;",
               "each:SELECT * FROM (SELECT rolname::text a, 'the whole server' b, concat_ws(', ', CASE WHEN rolsuper THEN 'everything' END, CASE WHEN rolcreatedb THEN 'make databases' END, CASE WHEN rolcreaterole THEN 'make users' END, CASE WHEN rolreplication THEN 'copy' END) c FROM pg_roles WHERE current_database() = 'postgres' AND rolname !~ '^pg_' "
               "UNION ALL SELECT coalesce(r.rolname, 'everybody'), 'database ' || current_database(), string_agg(privilege_type, ', ') FROM pg_database d, aclexplode(coalesce(datacl, acldefault('d', datdba))) x LEFT JOIN pg_roles r ON r.oid = grantee WHERE datname = current_database() GROUP BY 1, 2 "
               "UNION ALL SELECT grantee::text, 'table ' || current_database() || ': ' || table_schema || '.' || table_name, string_agg(privilege_type, ', ') FROM information_schema.role_table_grants WHERE table_schema NOT IN ('pg_catalog', 'information_schema') GROUP BY 1, 2) every WHERE c <> '' ORDER BY 1, 2;",
               "There are no rights to show.", ""),
    "often": ("Questions that run most often", ("Times", "Each takes", "Question"),
              "SELECT count_star, CONCAT(ROUND(avg_timer_wait / 1e9, 1), ' ms'), LEFT(REPLACE(digest_text, '\\n', ' '), 220) FROM performance_schema.events_statements_summary_by_digest WHERE digest_text IS NOT NULL ORDER BY 1 DESC LIMIT 60;",
              "SELECT calls, round(mean_exec_time::numeric, 1) || ' ms', left(regexp_replace(query, '\\s+', ' ', 'g'), 220) FROM pg_stat_statements ORDER BY 1 DESC LIMIT 60;", "Nothing is counted yet. MariaDB: turn on the performance schema.", ""),
    "wraparound": ("How far until PostgreSQL must tidy up", ("Database", "Age", "Of the limit"), None,
                   "SELECT datname, age(datfrozenxid), round(100.0 * age(datfrozenxid) / 2000000000, 1) || '%' FROM pg_database ORDER BY 2 DESC;", "", "Over 50% is a warning: type tidy up tables. At 100% PostgreSQL stops taking changes."),
    "deadlocks": ("Deadlocks", ("Where", "How many"), "SELECT 'All databases, since the start', variable_value FROM information_schema.global_status WHERE variable_name = 'INNODB_DEADLOCKS';",
                  "SELECT datname, deadlocks FROM pg_stat_database WHERE datname IS NOT NULL ORDER BY 2 DESC;", "", "The database ends one of the two by itself. To see which ones, turn on: Write down deadlocks and long waits (database settings)"),
    "transactions": ("Transactions that are open now", ("Number", "User", "Open for", "Does"),
                     "SELECT trx_mysql_thread_id, p.user, CONCAT(TIMESTAMPDIFF(SECOND, trx_started, NOW()), ' s'), COALESCE(LEFT(REPLACE(trx_query, '\\n', ' '), 200), CONCAT('nothing now, ', trx_rows_modified, ' rows changed')) FROM information_schema.innodb_trx JOIN information_schema.processlist p ON p.id = trx_mysql_thread_id ORDER BY trx_started;",
                     "SELECT pid, usename, extract(epoch FROM now() - xact_start)::int || ' s', state || ': ' || left(regexp_replace(query, '\\s+', ' ', 'g'), 200) FROM pg_stat_activity WHERE xact_start IS NOT NULL AND pid <> pg_backend_pid() AND backend_type = 'client backend' ORDER BY xact_start;", "No transaction is open right now.", ""),
    "used": ("Tables that are read and written most", ("Database", "Table", "Rows read", "Rows changed"),
             f"SELECT t.table_schema, t.table_name, COALESCE(s.rows_read, 0), COALESCE(s.rows_changed, 0) FROM information_schema.tables t LEFT JOIN information_schema.table_statistics s USING (table_schema, table_name) WHERE t.table_type = 'BASE TABLE' AND t.table_schema NOT IN ({HIDE}) ORDER BY 3 DESC, 4 DESC;",
             "each:SELECT current_database(), relname, seq_tup_read + coalesce(idx_tup_fetch, 0), n_tup_ins + n_tup_upd + n_tup_del FROM pg_stat_user_tables ORDER BY 3 DESC;", "There are no tables yet.",
             "Counted since the counting was turned on, or since the last crash. A table with two times 0 wasn't used in that time."),
    "engines": ("Which table uses which engine", ("Database", "Table", "Engine"), f"SELECT table_schema, table_name, engine FROM information_schema.tables WHERE table_type = 'BASE TABLE' AND table_schema NOT IN ({HIDE}) ORDER BY engine = 'InnoDB', 1, 2;", None, "There are no tables yet.", "MyISAM and Aria tables are not safe in a crash. Inside the database: ALTER TABLE name ENGINE = InnoDB;"),
}


def answers(ui, db, question):
    """Rows of a question; for PostgreSQL "each:" asks in every database."""
    if not question.startswith("each:"):
        return ask(ui, db, question)
    return [r for d in ["postgres"] + [n for n, _, _ in databases.databases(ui, db)] for r in ask(ui, db, question[5:], d)]


def a_look(key):
    title, heads, my, pg, empty, note = LOOKS[key]

    @action(f"dblook.{key}")
    def page(ui, target=None, **said):
        db = engine(ui, kinds=tuple(k for k, has in (("mysql", my), ("postgres", pg)) if has), service=target or said.get("server"))
        if key == "often" and db.kind == "postgres" and not ask(ui, db, "SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements';"):
            ui.say("PostgreSQL doesn't count its questions yet. Type: remember how often each question runs")
            return
        question = my if db.kind == "mysql" else pg
        if key == "used" and db.service == "mysql":
            question = f"SELECT object_schema, object_name, count_read, count_write FROM performance_schema.table_io_waits_summary_by_table WHERE object_schema NOT IN ({HIDE}) ORDER BY 3 DESC, 4 DESC;"
        elif key == "used" and db.kind == "mysql" and ask(ui, db, "SELECT @@userstat;")[0][0] == "0":
            ui.say("MariaDB doesn't count this yet. Type: count how often tables are read. Then look again after a few days.")
            return
        rows = answers(ui, db, question)
        ui.page(f"{title} ({db.name})", (table(rows, heads) + (f"\n\n{note}" if note else "")) if rows else empty)


for _key in LOOKS:
    a_look(_key)


# ---------- how fast, how much ----------

def counters(ui, db):
    """Numbers that only grow, and some that say how it is now."""
    if db.kind == "mysql":
        s = {r[0].lower(): r[1] for r in ask(ui, db, "SHOW GLOBAL STATUS WHERE Variable_name IN ('Questions','Slow_queries','Threads_connected','Threads_running','Innodb_buffer_pool_reads','Innodb_buffer_pool_read_requests','Com_select','Com_insert','Com_update','Com_delete','Max_used_connections','Bytes_received','Bytes_sent');") if len(r) > 1}
        f = {k: float(v or 0) for k, v in s.items()}
        return {"questions": f["questions"], "slow": f["slow_queries"], "connected": f["threads_connected"], "working": f["threads_running"], "disk": f["innodb_buffer_pool_reads"], "asked": f["innodb_buffer_pool_read_requests"],
                "reads": f["com_select"], "writes": f["com_insert"] + f["com_update"] + f["com_delete"], "most": f["max_used_connections"], "came": f["bytes_received"], "went": f["bytes_sent"]}
    r = ask(ui, db, "SELECT sum(xact_commit + xact_rollback), sum(blks_read), sum(blks_hit + blks_read), sum(tup_returned), sum(tup_inserted + tup_updated + tup_deleted), (SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'client backend'), (SELECT count(*) FROM pg_stat_activity WHERE state = 'active' AND backend_type = 'client backend') FROM pg_stat_database;")[0]
    f = [float(x or 0) for x in r]
    return {"questions": f[0], "slow": 0, "connected": f[5], "working": f[6], "disk": f[1], "asked": f[2], "reads": f[3], "writes": f[4], "most": 0}


@action("db.persecond")
def per_second(ui, target=None):
    db = engine(ui, service=target)
    a, t = counters(ui, db), time.time()
    ui.say("Counting for five seconds...")
    time.sleep(5)
    b, took = counters(ui, db), time.time() - t
    each = {k: max(0, (b[k] - a[k]) / took) for k in a}
    old = [r for r in measured(db.service) if r.get("time", 0) > time.time() - 86400]
    rates = [x for x in (rate(p, c) for p, c in zip(old, old[1:])) if x is not None]
    what = "Questions" if db.kind == "mysql" else "Transactions"
    rows = [(f"{what} per second, now", f"{each['questions']:.1f}"), ("Rows read per second" if db.kind == "postgres" else "Of those, reading", f"{each['reads']:.1f}"), ("Rows changed per second" if db.kind == "postgres" else "Of those, changing", f"{each['writes']:.1f}"), ("Connected now", f"{b['connected']:.0f}"), ("Working now", f"{b['working']:.0f}")]
    if db.kind == "mysql":
        rows += [("Traffic now", f"{system.gigabytes(int(each['came']))} in and {system.gigabytes(int(each['went']))} out per second"),
                 ("Traffic since the start", f"{system.gigabytes(int(b['came']))} in, {system.gigabytes(int(b['went']))} out")]
    if rates:
        rows += [("Usually, in the last day", f"{sum(rates) / len(rates):.1f}"), ("The most in the last day", f"{max(rates):.1f}")]
    ui.page(f"How much {db.name} does", table(rows) + ("" if db.kind == "mysql" else "\n\nPostgreSQL doesn't count its traffic. To see it per program, type: which program uses the network"))


def units_of(service):
    """The units of a database server that really run."""
    code, out = system.run(["systemctl", "list-units", "--type=service", "--state=active", "--plain", "--no-legend", f"{service}.service", f"{service}@*"])
    return [ln.split()[0] for ln in out.splitlines() if ln.split() and ln.split()[0] != "postgresql.service"]


@action("db.endconn")
@guided("End connections to the database", "Which connections")
def end_connections(ui, w, target=None, **said):
    """One connection, all of one user, or all to one database. Programs that need the database connect again by themselves."""
    db = engine(ui, w, database=said.get("database"), user=said.get("dbuser"), service=said.get("server"))
    if db.kind == "mysql":
        rows = ask(ui, db, "SELECT id, user, COALESCE(db, '-'), SUBSTRING_INDEX(host, ':', 1), command, time FROM information_schema.processlist WHERE id <> CONNECTION_ID() AND user NOT IN ('system user', 'event_scheduler') ORDER BY 6 DESC;")
    else:
        rows = ask(ui, db, "SELECT pid, coalesce(usename, '-'), coalesce(datname, '-'), coalesce(client_addr::text, 'this server'), coalesce(state, '-'), coalesce(extract(epoch FROM now() - state_change)::int, 0) FROM pg_stat_activity WHERE backend_type = 'client backend' AND pid <> pg_backend_pid() ORDER BY 6 DESC;")
    if not rows:
        ui.say(f"Nobody is connected to {db.name} right now.")
        return
    some = [(f"user:{u}", f"All of {u}   {system.many(sum(r[1] == u for r in rows), 'connection')}") for u in sorted({r[1] for r in rows})]
    some += [(f"db:{d}", f"All to the database {d}   {system.many(sum(r[2] == d for r in rows), 'connection')}") for d in sorted({r[2] for r in rows} - {"-"})]
    some += list(zip([f"id:{r[0]}" for r in rows], lines_of([(r[1], r[2], f"from {r[3]}", r[4], f"for {r[5]} s") for r in rows])))
    given = f"user:{said['dbuser']}" if said.get("dbuser") else f"db:{said['database']}" if said.get("database") else None
    if given and given not in [k for k, _ in some]:
        ui.say(f"{said.get('dbuser') or said.get('database')} has no connection right now.")
        return
    kind, _, name = w.pick("Which connections", some, given=given).partition(":")
    mine = [r for r in rows if name == {"user": r[1], "db": r[2], "id": r[0]}[kind]]
    text = "; ".join(f"KILL {r[0]}" for r in mine) + ";" if db.kind == "mysql" else f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE pid IN ({', '.join(r[0] for r in mine)});"
    carry_out(ui, f"End {system.many(len(mine), 'connection')}?", [sql(db, text)], f"{system.many(len(mine), 'connection')} ended.", [f"{r[1]} from {r[3]}, {r[4]} for {r[5]} s" for r in mine[:10]] + ["What they were just doing is taken back. Programs usually connect again by themselves."], undoable=False)


@action("db.memory")
def memory(ui, target=None):
    """Memory and processor time of each database server."""
    rows = []
    for s in databases.here():
        procs = {}
        for u in units_of(s):
            for path in glob.glob("/proc/[0-9]*/cgroup"):               # every process that belongs to that service
                try:
                    if any(ln.rstrip().endswith("/" + u) or f"/{u}/" in ln for ln in open(path)):
                        procs[path.split("/")[2]] = 1
                except OSError:
                    pass
        if not procs:
            rows.append((databases.SERVICES[s], "stopped", "", ""))
            continue

        def ticks():
            total = 0
            for p in procs:
                try:
                    f = open(f"/proc/{p}/stat").read().rsplit(")", 1)[1].split()
                    total += int(f[11]) + int(f[12])
                except (OSError, IndexError):
                    pass
            return total
        a = ticks()
        time.sleep(1)
        cpu = (ticks() - a) / os.sysconf("SC_CLK_TCK") * 100
        ok, out = look(ui, "sh", "-c", "cat " + " ".join(f"/proc/{p}/smaps_rollup" for p in procs) + " 2>/dev/null | awk '/^Pss:/{s+=$2} END{print s+0}'", root=True)
        kb = int(out.split()[0]) if ok and out.split() else 0
        rows.append((databases.SERVICES[s], system.gigabytes(kb * 1024), f"{cpu:.0f}% of one processor", system.many(len(procs), "process")))
    total = dbserver.total_memory()
    ui.page("Memory and processor of the databases", (table(rows, ["Server", "Memory", "Processor now", ""]) + f"\n\nThis server has {total} MB of memory. To change how much a database uses, type: memory for the database") if rows else "There's no database server here yet. Type: install a database")


@action("db.most")
def most_connections(ui, target=None):
    db = engine(ui, service=target)
    limit = ask(ui, db, "SELECT @@max_connections;" if db.kind == "mysql" else "SHOW max_connections;")[0][0]
    now = counters(ui, db)
    seen = [r for r in measured(db.service) if r.get("connected") is not None]
    top = max(seen, key=lambda r: r["connected"], default=None)
    rows = [("Allowed", limit), ("Connected now", f"{now['connected']:.0f}")]
    if db.kind == "mysql":
        rows.append(("The most since the start", f"{now['most']:.0f}"))
    if top:
        rows.append((f"The most in the last {max(1, round((time.time() - seen[0]['time']) / 86400))} days", f"{top['connected']:.0f}, on {time.strftime('%d %b at %H:%M', time.localtime(top['time']))}"))
    ui.page(f"Connections to {db.name}", table(rows) + ("" if top or db.kind == "mysql" else "\n\nPostgreSQL doesn't remember the most. j++ can: type charts of the database") + "\n\nTo allow more, type: change max connections")


# ---------- who, and since when ----------

@action("dblook.unused")
def unused(ui, target=None):
    """Users who didn't log in. The databases themselves don't remember it, so the logs are read."""
    db = engine(ui, service=target)
    names, seen = sorted({u for u, _, _ in databases.users(ui, db)}), {}
    now = {r[0] for r in ask(ui, db, "SELECT DISTINCT user FROM information_schema.processlist;" if db.kind == "mysql" else "SELECT DISTINCT usename FROM pg_stat_activity WHERE usename IS NOT NULL;")}
    if db.kind == "mysql":
        written = ask(ui, db, "SELECT COUNT(*) FROM information_schema.global_variables WHERE variable_name = 'SERVER_AUDIT_LOGGING' AND variable_value = 'ON';")[0][0] != "0"
        out = look(ui, "sh", "-c", "cat /var/log/mysql/audit.log.? /var/log/mysql/audit.log 2>/dev/null | grep ',CONNECT,'", root=True)[1]
        for ln in out.splitlines():
            p = ln.split(",")
            if len(p) > 3 and re.match(r"\d{8} [\d:]+$", p[0]):
                seen[p[2]] = f"{p[0][:4]}-{p[0][4:6]}-{p[0][6:8]} {p[0][9:14]}"
        since = (re.findall(r"^(\d{8})", out) or [""])[0]
        since = f"{since[:4]}-{since[4:6]}-{since[6:]}" if since else ""
    else:
        written = ask(ui, db, "SHOW log_connections;")[0][0] not in ("off", "")
        out = look(ui, "sh", "-c", "for f in $(ls -tr /var/log/postgresql/*.log* 2>/dev/null); do case $f in *.gz) zcat $f;; *) cat $f;; esac; done | grep 'connection authorized'", root=True)[1]
        for ln in out.splitlines():
            m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d).*user=(\S+)", ln)
            if m:
                seen[m.group(2)] = m.group(1)
        since = (re.findall(r"^(\d{4}-\d\d-\d\d)", out) or [""])[0]
    rows = [(n, "connected now" if n in now else seen.get(n, "not seen")) for n in names]
    rows.sort(key=lambda r: (r[1] != "not seen", r[1]))
    note = f"The record of logins goes back to {since}." if since else "" if written else "Logins aren't written down yet, so only who is connected right now can be seen. Type: record all logins of the database. Look here again in a few weeks."
    ui.page(f"When database users logged in last ({db.name})", (table(rows, ["User", "Last login"], of=lambda r: Thing("dbuser", r[0], server=db.service)) or "There are no database users yet.") + (f"\n\n{note}" if note else ""))


@action("db.whomay")
def who_may(ui, target=None):
    """Who may connect, from where, and how: pg_hba.conf or the users, in plain words, with the firewall."""
    db = engine(ui, service=target)
    if db.kind == "postgres":
        port, listens = ask(ui, db, "SELECT current_setting('port'), current_setting('listen_addresses');")[0]
        hows = {"peer": "the same name as on the server", "trust": "NO PASSWORD at all", "scram-sha-256": "password", "md5": "password", "password": "password, sent readable", "reject": "never", "cert": "certificate", "ldap": "company login", "ident": "the same name as on the server"}
        rows = []
        for r in ask(ui, db, "SELECT line_number, type, array_to_string(database, ' '), array_to_string(user_name, ' '), coalesce(address, ''), coalesce(netmask, ''), auth_method FROM pg_hba_file_rules WHERE error IS NULL ORDER BY 1;"):
            line, kind, dbs, who, where, mask, how = r
            if mask and re.fullmatch(r"[\d.]+", mask) and mask != "255.255.255.255":
                where += "/" + str(sum(bin(int(x)).count("1") for x in mask.split(".")))
            rows.append(("everybody" if who == "all" else who, "all databases" if dbs == "all" else "the live copy" if dbs == "replication" else dbs, "programs on this server" if kind == "local" else {"127.0.0.1": "this server, by its port", "::1": "this server, by its port", "0.0.0.0/0": "EVERYWHERE", "all": "EVERYWHERE"}.get(where, where) + (", only encrypted" if kind == "hostssl" else ""), hows.get(how, how)))
        heads = ["Who", "Which databases", "From where", "How"]
    else:
        port, listens = ask(ui, db, "SELECT @@port, @@bind_address;")[0]
        rows = [(u, what or "nothing yet", {"%": "EVERYWHERE", "localhost": "this server"}.get(h, h.replace("%", "*"))) for u, h, what in databases.users(ui, db)]
        heads = ["Who", "Which databases", "From where"]
    only_here = listens in ("localhost", "127.0.0.1", "::1", "")
    rules = []
    if system.have("ufw"):
        from .security import fw_rules
        rules = [ln for ln in fw_rules(ui) if re.search(rf"\b{port}\b", ln)]
    ui.page(f"Who may connect to {db.name}", table(rows, heads) + f"\n\nIt listens {'only on this server, so nobody from outside gets in' if only_here else 'at ' + ('every address' if listens in ('*', '0.0.0.0', '::') else listens)}, port {port}."
            + ("" if only_here or not system.have("ufw") else "\nFirewall: " + ("; ".join(rules) if rules else "no rule for this port") + "."))


@action("db.outside")
def outside(ui, target=None):
    """Can other servers reach the database? Asked from another server of the list, when there is one."""
    from . import servers
    db = engine(ui, service=target)
    port, listens = ask(ui, db, "SELECT @@port, @@bind_address;" if db.kind == "mysql" else "SELECT current_setting('port'), current_setting('listen_addresses');")[0]
    me, rows = dbserver.address(ui), []
    if listens in ("localhost", "127.0.0.1", "::1", ""):
        rows.append(("Listens", "only on this server. Nobody can reach it from outside"))
    else:
        rows.append(("Listens", f"at {'every address' if listens in ('*', '0.0.0.0', '::') else listens}, port {port}"))
        for s in servers.load():
            code, out = servers.on(s, f"ip=${{SSH_CONNECTION#* * }}; ip=${{ip%% *}}; timeout 5 bash -c \"exec 3<>/dev/tcp/$ip/{port}\" 2>/dev/null && echo yes $ip || echo no $ip", False, 20)
            rows.append((f"From {s['name']}", "it is reached" if "yes" in out else "it is NOT reached" if "no " in out else servers.reason(s, code, out) or "no answer"))
        if not servers.load():
            rows.append(("From outside", f"not tried: there is no other server in the list. On another one, type: is port {port} open on {me}"))
        if re.match(r"(?!10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)", me):
            rows.append(("Careful", f"{me} is an address on the internet. A database doesn't belong there without a firewall"))
    ui.page(f"Can {db.name} be reached from outside?", table(rows) + "\n\nTo change it, type: remote database access")


# ---------- who blocks whom ----------

def blockers(ui, db):
    """[(number that blocks, its user, for how long, what it does, number that waits, its question)]"""
    if db.kind == "mysql":
        return ask(ui, db, "SELECT b.trx_mysql_thread_id, bp.user, TIMESTAMPDIFF(SECOND, b.trx_started, NOW()), COALESCE(LEFT(REPLACE(b.trx_query, '\\n', ' '), 120), 'nothing now, but its change is not finished'), r.trx_mysql_thread_id, COALESCE(LEFT(REPLACE(r.trx_query, '\\n', ' '), 120), '') FROM information_schema.innodb_lock_waits w "
                           "JOIN information_schema.innodb_trx b ON b.trx_id = w.blocking_trx_id JOIN information_schema.innodb_trx r ON r.trx_id = w.requesting_trx_id JOIN information_schema.processlist bp ON bp.id = b.trx_mysql_thread_id ORDER BY 3 DESC;")
    return ask(ui, db, "SELECT b.pid, b.usename, extract(epoch FROM now() - b.xact_start)::int, b.state || ': ' || left(regexp_replace(b.query, '\\s+', ' ', 'g'), 120), w.pid, left(regexp_replace(w.query, '\\s+', ' ', 'g'), 120) FROM pg_stat_activity w, unnest(pg_blocking_pids(w.pid)) x JOIN pg_stat_activity b ON b.pid = x ORDER BY 3 DESC;")


@action("db.blockers")
def show_blockers(ui, target=None):
    db = engine(ui, service=target)
    rows = blockers(ui, db)
    if not rows:
        ui.say("Nobody blocks anybody right now.")
        return
    waits = {r[4] for r in rows}
    rows.sort(key=lambda r: r[0] in waits)                  # who starts the row comes first
    i = ui.choose("Who blocks whom (pick one to end the one that blocks)", lines_of([(f"{r[1]} ({r[0]})", f"for {r[2]} s", r[3], "blocks", f"{r[4]}: {r[5]}") for r in rows]))
    if i is None:
        return
    r = rows[i]
    carry_out(ui, f"End the transaction of {r[1]}?", [sql(db, f"KILL {r[0]};" if db.kind == "mysql" else f"SELECT pg_terminate_backend({r[0]});")], f"It is ended. {r[4]} can go on.",
              [f"    {r[3]}", "What it changed and didn't finish is taken back by the database. The program behind it loses its connection."], undoable=False)


# ---------- advice ----------

@action("dblook.noindex")
def missing_indexes(ui, target=None, **said):
    """Tables that are read from start to end again and again, and columns like customer_id without an index."""
    db, rows = engine(ui, service=target or said.get("server")), []
    if db.kind == "mysql":
        rows = [(d, t, f"{int(n)} rows", f"{c} points to another table", f"CREATE INDEX {c} ON {t} ({c});") for d, t, c, n in ask(ui, db, "SELECT c.table_schema, c.table_name, c.column_name, COALESCE(t.table_rows, 0) FROM information_schema.columns c JOIN information_schema.tables t USING (table_schema, table_name) LEFT JOIN information_schema.statistics s "
                f"ON s.table_schema = c.table_schema AND s.table_name = c.table_name AND s.column_name = c.column_name AND s.seq_in_index = 1 WHERE t.table_type = 'BASE TABLE' AND c.table_schema NOT IN ({HIDE}) AND c.column_name REGEXP '(_id|Id|ID)$' AND s.column_name IS NULL AND t.table_rows > 200 ORDER BY 4 DESC LIMIT 60;")]
        if ask(ui, db, "SELECT @@performance_schema;")[0][0] == "1":
            rows += [(d, t, f"{int(n)} rows", f"read from start to end {x} times", "look at its slow questions") for d, t, x, n in ask(ui, db, "SELECT object_schema, object_name, count_read DIV GREATEST(table_rows, 1), table_rows FROM performance_schema.table_io_waits_summary_by_index_usage JOIN information_schema.tables ON table_schema = object_schema AND table_name = object_name "
                     f"WHERE index_name IS NULL AND count_read > 10000 AND table_rows > 500 AND object_schema NOT IN ({HIDE}) ORDER BY count_read DESC LIMIT 30;")]
        else:
            joins = ask(ui, db, "SHOW GLOBAL STATUS LIKE 'Select_full_join';")
            if joins and int(joins[0][1]):
                rows.append(("all", "", "", f"{joins[0][1]} questions joined tables without an index", "turn on the performance schema to see which"))
    else:
        for d, _, _ in databases.databases(ui, db):
            rows += [(d, *r) for r in ask(ui, db, "SELECT relname, n_live_tup || ' rows', 'read from start to end ' || seq_scan || ' times, by an index ' || coalesce(idx_scan, 0), 'look at its slow questions' FROM pg_stat_user_tables WHERE n_live_tup > 1000 AND seq_scan > 50 AND seq_scan > coalesce(idx_scan, 0) ORDER BY seq_tup_read DESC LIMIT 20;", d)]
            rows += [(d, *r) for r in ask(ui, db, "SELECT c.relname, greatest(c.reltuples, 0)::bigint || ' rows', attname || ' points to another table', format('CREATE INDEX ON %I (%I);', c.relname, attname) FROM pg_attribute a JOIN pg_class c ON c.oid = attrelid JOIN pg_namespace n ON n.oid = relnamespace WHERE relkind = 'r' AND nspname NOT IN ('pg_catalog', 'information_schema') AND nspname NOT LIKE 'pg_toast%' "
                          "AND attnum > 0 AND NOT attisdropped AND (attname ~ '_id$' OR EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = c.oid AND contype = 'f' AND conkey[1] = attnum)) AND NOT EXISTS (SELECT 1 FROM pg_index WHERE indrelid = c.oid AND indkey[0] = attnum) ORDER BY reltuples DESC LIMIT 40;", d)]
    ui.page(f"Which indexes are missing ({db.name})", (table(rows, ["Database", "Table", "", "Why", "Inside the database, type"], of=lambda r: Thing("table", r[1], database=r[0], server=db.service) if r[1] else None) +
            "\n\nAn index makes finding quicker and changing a little slower. Build one at a time, on a big table best at night.") if rows else "No index seems to be missing.")


def state(ui, db):
    """What could make the database slow right now: [(how bad, what, what to do)]."""
    from . import dbsettings
    from .watch import cpu_percent
    out = []
    cpu, mem = cpu_percent(), system.memory_percent() or 0
    if (cpu or 0) >= 85:
        out.append((3, f"The processor is {cpu}% busy.", "running queries"))
    if mem >= 92:
        out.append((3, f"The memory of the server is {mem}% full.", "memory for the database"))
    folder = ask(ui, db, "SELECT @@datadir;" if db.kind == "mysql" else "SHOW data_directory;")[0][0]
    ok, text = look(ui, "df", "--output=pcent", folder, root=True)
    full = int((re.findall(r"(\d+)%", text) or ["0"])[0])
    if full >= 90:
        out.append((4, f"The disk with the data is {full}% full.", "what is filling the disk"))
    wait = waits_for_disk()
    if wait >= 20:
        out.append((3, f"The processor waits for the disk {wait}% of the time.", "how fast is the disk"))
    for r in blockers(ui, db)[:3]:
        out.append((4, f"{r[1]} blocks others for {r[2]} seconds: {r[3][:80]}", "who blocks whom"))
    long_ = [r for r in databases.running(ui, db) if int(float(r[2] or 0)) > 10]
    for r in long_[:3]:
        out.append((3, f"A question of {r[1]} runs for {r[2]} seconds: {r[3][:80]}", "running queries"))
    limit = float(ask(ui, db, "SELECT @@max_connections;" if db.kind == "mysql" else "SHOW max_connections;")[0][0])
    n = counters(ui, db)
    if n["connected"] > limit * 0.85:
        out.append((4, f"{n['connected']:.0f} of {limit:.0f} connections are used.", "change max connections"))
    if n["asked"] > 100000 and n["disk"] / n["asked"] > 0.03:
        out.append((3, f"Only {100 - 100 * n['disk'] / n['asked']:.0f}% of the rows are found in memory.", "memory for the database"))
    for what, now, better, why, _ in dbsettings.advice_of(ui, db):
        out.append((1, f"{what}: {now} now, better {better}. {why}.", "advice for better settings"))
    return sorted(out, key=lambda r: -r[0])


def waits_for_disk():
    def times():
        return [int(x) for x in open("/proc/stat").readline().split()[1:9]]
    a = times()
    time.sleep(1)
    d = [y - x for x, y in zip(a, times())]
    return round(100 * d[4] / max(1, sum(d)))


@action("db.why")
def why_slow(ui, target=None):
    """Looks at everything that can make a database slow and says what it is."""
    db = engine(ui, service=target)
    ui.say("Looking for a few seconds...")
    found = state(ui, db)
    bad = [r for r in found if r[0] > 1]
    rows = [(("!  " if r[0] > 1 else "-  ") + r[1], r[2]) for r in found]
    first = f"Most likely: {bad[0][1]}" if bad else f"{db.name} isn't slow because of the server right now. When it is slow again, look here at that moment." if not found else "Nothing is wrong right now. These could make it quicker:"
    i = ui.choose(f"Why is {db.name} slow?", lines_of([(a, f"type: {b}") for a, b in rows]) + ["See the slow queries"], status=[(first, "warn" if bad else "plain")])
    if i is not None:
        ui.run_action("db.slow") if i == len(rows) else ui.handle_text(rows[i][1])


# (what is found in the question, what to say, the better way)
FASTER = [
    (r"(?i)\bselect\s+(?:\w+\.)?\*", "It reads every column.", "Name only the columns you need: SELECT id, name FROM ..."),
    (r"(?i)\blike\s+'%", "LIKE '%...' can't use an index: every row is read.", "Without the first %, or a FULLTEXT index and MATCH (...) AGAINST (...)"),
    (r"(?i)\bwhere\b.*?\b(?:year|month|date|day|lower|upper|substr\w*|cast|to_char|date_trunc|extract)\s*\(", "A function around the column stops the index.", "Compare the column itself: created >= '2026-01-01' AND created < '2027-01-01'"),
    (r"(?i)\bnot\s+in\s*\(\s*select", "NOT IN (SELECT ...) is slow, and finds nothing when a NULL is in it.", "NOT EXISTS (SELECT 1 FROM ... WHERE ...)"),
    (r"(?i)\border\s+by\s+(?:rand|random)\s*\(", "ORDER BY RAND() sorts the whole table for a few rows.", "Pick by a number: WHERE id >= (a random number) LIMIT 1"),
    (r"(?i)\boffset\s+\d{4,}|\blimit\s+\d{4,}\s*,", "A big OFFSET reads all rows before it and throws them away.", "Go on from the last one: WHERE id > (last id) ORDER BY id LIMIT 50"),
    (r"(?i)\bwhere\b.*\bor\b", "OR between different columns often stops the index.", "Two questions with UNION ALL, each with its own index"),
    (r"(?i)\bselect\s+distinct\b.*\bjoin\b", "DISTINCT after a JOIN removes rows that the JOIN made double.", "WHERE EXISTS (SELECT 1 FROM ...) instead of the JOIN"),
    (r"(?i)^\s*select\b(?!.*\b(?:limit|count|sum|avg|min|max)\b)", "It gives back all rows.", "Add LIMIT 100 when a program shows only some"),
]


@action("db.faster")
@guided("Make a slow question faster", "Which question", "Which database")
def faster(ui, w, target=None, **said):
    """Says why a question is slow and how it could be written. The question itself is only planned, never run."""
    db = engine(ui, w)
    slow = []
    if db.kind == "mysql":
        path = ask(ui, db, "SELECT CONCAT(IF(LEFT(@@slow_query_log_file, 1) = '/', '', @@datadir), @@slow_query_log_file);")[0][0]
        slow = databases.slow_ones(look(ui, "tail", "-n", "600", path, root=True)[1])
    else:
        out = look(ui, "sh", "-c", "grep -h 'duration:' $(ls -t /var/log/postgresql/*.log | head -3)", root=True)[1]
        slow = sorted(((float(a) / 1000, b) for a, b in re.findall(r"duration: ([\d.]+) ms\s+(?:statement|execute[^:]*): (.*)", out)), reverse=True)
    once = list(dict.fromkeys(s for _, s in slow if re.match(r"(?i)\s*(select|with|update|delete|insert)", s)))[:15]
    text = w.pick("Which question", [(s, f"{next(t for t, x in slow if x == s):.1f} s   {s[:150]}") for s in once] + [("", "Another one, that I type")]) if once else ""
    text = (text or w.ask("Question", "The whole question in SQL, like SELECT * FROM orders WHERE ...")).strip().rstrip(";")
    name = databases.database(ui, w, db, said.get("database"))
    out = [f"The question:\n    {text}", ""]
    plan = look(ui, *db.cmd(name), root=True, data=f"EXPLAIN {text};")[1] if re.match(r"(?i)\s*(select|with|update|delete|insert)\b", text) else ""
    tips = [(a, b) for p, a, b in FASTER if re.search(p, " ".join(text.split()))]
    if db.kind == "mysql":
        for r in (ln.split("\t") for ln in plan.splitlines()):
            if len(r) > 8 and r[3] == "ALL" and r[8].isdigit() and int(r[8]) > 500:
                col = re.search(rf"(?i)\bwhere\b.*?(?:{re.escape(r[2])}\.)?[`\"]?(\w+)[`\"]?\s*(?:=|>|<|\bin\b|\bbetween\b|\blike\b)", " ".join(text.split()))
                tips.insert(0, (f"The table {r[2]} is read from start to end: about {r[8]} rows.", f"CREATE INDEX name ON {r[2]} ({col.group(1)});" if col else f"An index on the columns of {r[2]} that stand behind WHERE and ON"))
            if len(r) > 9 and "filesort" in r[9]:
                tips.append(("The rows are sorted afterwards.", "An index with the columns of ORDER BY behind those of WHERE"))
    else:
        for t, n in re.findall(r"Seq Scan on (\S+).*?rows=(\d+)", plan):
            col = re.search(r"(?i)\bwhere\b.*?(\w+)\s*(?:=|>|<|\bin\b|\bbetween\b)", " ".join(text.split()))
            size = ask(ui, db, f"SELECT greatest(reltuples, 0)::bigint FROM pg_class WHERE relname = {lit(t.strip(chr(34)))} LIMIT 1;", name)
            if size and int(size[0][0]) > 500:
                tips.insert(0, (f"The table {t} is read from start to end: about {size[0][0]} rows.", f"CREATE INDEX ON {t} ({col.group(1)});" if col else f"An index on the columns of {t} that stand behind WHERE and ON"))
    ok = not re.search(r"(?i)^ERROR", plan, re.M)
    out += ["What makes it slow, and the better way:", ""] + [f"{n}. {a}\n   {b}\n" for n, (a, b) in enumerate(tips, 1)] if tips else [plan if not ok else "It is written well, and every table is read by an index. More memory or fewer rows are what is left."]
    if plan and ok:
        out += ["", "How the database goes about it:", "", plan]
    ui.page("Make a question faster", "\n".join(out) + f"\n\nIndexes and other changes are made inside: type open database {name}")


@action("db.slowempty")
def slow_empty(ui, target=None):
    db = engine(ui, service=target)
    if db.kind == "mysql":
        path = ask(ui, db, "SELECT CONCAT(IF(LEFT(@@slow_query_log_file, 1) = '/', '', @@datadir), @@slow_query_log_file);")[0][0]
        size = look(ui, "stat", "-c", "%s", path, root=True)[1].strip()
        if not size.isdigit() or size == "0":
            ui.say("The slow query log is empty.")
            return
        old = f"{path}.{time.strftime('%Y%m%d-%H%M%S')}"
        carry_out(ui, "Empty the slow query log?", [Run(f"mv {q(path)} {q(old)}", undo=f"mv {q(old)} {q(path)}"), sql(db, "FLUSH SLOW LOGS;", undo="FLUSH SLOW LOGS;")], "The slow query log is empty and starts again.",
                  [f"It has {system.gigabytes(int(size))}. It is kept as {old}."])
        return
    carry_out(ui, "Start a new log of PostgreSQL?", [Run("logrotate -f /etc/logrotate.d/postgresql-common")], "PostgreSQL writes into a new log. The old ones stay, packed.", ["The slow questions of PostgreSQL stand in its usual log, so all of it starts anew."], undoable=False)


# ---------- files that were left over, and import that runs ----------

@action("db.temporary")
def temporary(ui, target=None):
    db = engine(ui, service=target)
    if db.kind == "mysql":
        tmp, data = ask(ui, db, "SELECT @@tmpdir, @@datadir;")[0]
        find = f"find {q(tmp.split(':')[0])} -maxdepth 1 -user mysql \\( -name '#sql*' -o -name 'ib*' -o -name 'MY*' \\) -mmin +60; find {q(data)} -name '#sql*' -mmin +1440"
    else:
        data = ask(ui, db, "SHOW data_directory;")[0][0]
        find = f"find {q(data)}/base/pgsql_tmp {q(data)}/pg_tblspc/*/*/pgsql_tmp -type f -mmin +60 2>/dev/null"
    ok, out = look(ui, "sh", "-c", f"({find}) | while read -r f; do n=$(readlink -f \"$f\"); if ! ls -l /proc/[0-9]*/fd 2>/dev/null | grep -qF \" $n\"; then stat -c '%s %n' \"$f\"; fi; done", root=True, timeout=120)
    rows = [ln.split(" ", 1) for ln in out.splitlines() if re.match(r"\d+ /", ln)]
    if not rows:
        ui.say(f"{db.name} left no temporary files behind.")
        return
    size = sum(int(s) for s, _ in rows)
    keep = f"/var/backups/jpp/databases/temporary-{time.strftime('%Y%m%d-%H%M%S')}"
    carry_out(ui, f"Clean up {system.many(len(rows), 'temporary file')} of {db.name}?", [Run(f"install -d -m 700 {keep}")] + [Run(f"mv {q(p)} {keep}/", undo=f"mv {q(keep + '/' + os.path.basename(p))} {q(p)}") for _, p in rows[:200]],
              f"{system.gigabytes(size)} of old temporary files are out of the way, in {keep}. Delete that folder when everything works.", ["They are older than an hour and no program has them open.", *[f"    {p}  {system.gigabytes(int(s))}" for s, p in rows[:12]]])


@action("db.progress")
def progress(ui, target=None):
    """How far the imports, exports and restores are that run right now."""
    script = r"""for p in /proc/[0-9]*; do c=$(tr '\0' ' ' < $p/cmdline 2>/dev/null); case "$c" in *zcat*|gzip*|cat\ *|*pg_dump*|*mariadb-dump*|*mysqldump*|*pg_restore*|mariadb\ *|mysql\ *|*psql*) for f in $p/fd/*; do t=$(readlink $f); case "$t" in *.sql|*.gz|*.dump|*.csv|*.partial) n=${f##*/}; pos=$(awk '/^pos/{print $2}' $p/fdinfo/$n); fl=$(awk '/^flags/{print $2}' $p/fdinfo/$n); echo "$pos $(stat -c %s "$t") $(ps -o etimes= -p ${p#/proc/}) $fl $t";; esac; done;; esac; done"""
    ok, out = look(ui, "sh", "-c", script, root=True)
    rows = []
    for ln in dict.fromkeys(out.splitlines()):
        m = re.match(r"(\d+) (\d+)\s+(\d+) (\d+) (.*)", ln)
        if not m:
            continue
        pos, size, took, flags, path = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4), 8), m.group(5)
        if flags & 1:                                           # it is written: how much there is already
            rows.append((os.path.basename(path), "is written", system.gigabytes(pos), f"for {span(took)}"))
        elif size:
            part = pos / size
            rows.append((os.path.basename(path), f"{100 * part:.0f}% read", f"{system.gigabytes(pos)} of {system.gigabytes(size)}", f"for {span(took)}" + (f", about {span(took / part - took)} more" if part > 0.02 else "")))
    for db in databases.engines():
        if db.kind == "postgres" and system.is_active(db.service) == "active":
            for d, n, a, b in ask(ui, db, "SELECT datname, relid::regclass, bytes_processed, bytes_total FROM pg_stat_progress_copy;"):
                rows.append((f"{d}: {n}", f"{100 * int(a) // int(b)}% read" if int(b) else "is copied", system.gigabytes(int(a)), ""))
    ui.page("Imports and backups that run now", table(rows, ["File", "", "", ""]) if rows else "No import, export or restore runs right now.")


def span(seconds):
    n = max(0, int(seconds))
    return f"{n} seconds" if n < 90 else f"{n // 60} minutes" if n < 5400 else f"{n / 3600:.1f} hours"


@action("db.took")
def durations(ui, target=None):
    """How long backups and restores took."""
    from . import backup
    rows = [(r["time"][:16], r["what"], span(r["took"])) for r in history.load() if r.get("took") and re.search(r"(?i)back(ed)? up|restored|imported|backup|exported", r["what"])]
    rows += [(time.strftime("%Y-%m-%d %H:%M", time.localtime(st["time"])), f"The backup {s['name']}: {st['message'][:80]}", span(st["took"])) for s in backup.sets() for st in [backup.status(s["name"])] if st.get("took") is not None and st.get("time")]
    rows.sort(reverse=True)
    guess = ""
    if rows and databases.engines():
        guess = "\n\nA restore usually takes two to four times as long as the backup, because all indexes are built again."
    ui.page("How long backups and restores took", (table(rows[:200], ["When", "What", "Took"]) + guess) if rows else "Nothing was measured yet. Back up a database, then look here again.")


# ---------- numbers over time ----------

MEASURE_SERVICE = f"# Made with j++.\n[Unit]\nDescription=Writes down how busy the databases are (made with j++)\n\n[Service]\nType=oneshot\nNice=5\nExecStart={SELF} --db-measure\n"
MEASURE_TIMER = "# Made with j++.\n[Unit]\nDescription=Writes down how busy the databases are, every 5 minutes\n\n[Timer]\nOnBootSec=2min\nOnUnitActiveSec=5min\nAccuracySec=10s\n\n[Install]\nWantedBy=timers.target\n"


def measured(service=None):
    out = []
    try:
        with open(NUMBERS) as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if service in (None, r.get("server")):
                    out.append(r)
    except OSError:
        pass
    return out


def rate(a, b):
    """Questions per second between two measurements, or None when the server restarted between them."""
    took = b["time"] - a["time"]
    return (b["questions"] - a["questions"]) / took if 0 < took < 3600 and b.get("questions") is not None and a.get("questions") is not None and b["questions"] >= a["questions"] else None


class Quiet:
    """Stands for the screen in the part that runs by itself."""
    last_output = ""

    def capture(self, cmd, root=True, timeout=60, look=True, input_text=None):
        p = subprocess.run(cmd, input=input_text, capture_output=True, text=True, errors="replace", timeout=timeout)
        return p.returncode, p.stdout if p.returncode == 0 else p.stdout + p.stderr

    def fail(self, title, text, cmd=""):
        self.last_output = f"{title}: {text}"

    def say(self, text, bad=False):
        self.last_output = text


def background(argv):
    """j++ --db-measure. Returns the exit code."""
    from . import watch
    ui, now = Quiet(), time.time()
    os.makedirs(os.path.dirname(NUMBERS), mode=0o755, exist_ok=True)
    hourly = not any(r.get("sizes") and r["time"] > now - 3500 for r in measured()[-60:])
    for db in databases.engines():
        row = {"time": round(now), "server": db.service, "up": system.is_active(db.service) == "active"}
        if row["up"]:
            try:
                t = time.time()
                row.update(counters(ui, db))
                row["answer"] = round((time.time() - t) * 1000)
                if hourly:
                    row["sizes"] = {n: s for n, s, _ in databases.databases(ui, db)}
            except (Stop, subprocess.TimeoutExpired, IndexError, ValueError):
                row["up"] = False
        watch.remember(NUMBERS, row, KEPT)
    s = os.statvfs("/")
    watch.remember(NUMBERS, {"time": round(now), "server": "disk", "used": (s.f_blocks - s.f_bfree) * s.f_frsize, "size": s.f_blocks * s.f_frsize}, KEPT)
    enforce(ui)
    return 0


def measuring(ui):
    """Are numbers written down? If not, offer it. True when there is something to show."""
    if os.path.exists("/etc/systemd/system/jpp-dbmeasure.timer"):
        if len(measured()) > 1:
            return True
        ui.say("The first numbers are on their way. Look again in ten minutes.")
        return False
    if ui.choose("Write the numbers down?", ["Yes, from now on", "Not now"], status=[("Nothing was written down yet. Shall j++ do that every 5 minutes? It keeps 90 days.", "plain")]) == 0:
        measure_on(ui)
    return False


def measure_steps():
    return [Put("/etc/systemd/system/jpp-dbmeasure.service", MEASURE_SERVICE, "644"), Put("/etc/systemd/system/jpp-dbmeasure.timer", MEASURE_TIMER, "644"), Run("systemctl daemon-reload", undo="systemctl daemon-reload"),
            Run("systemctl enable -q --now jpp-dbmeasure.timer", undo="systemctl disable -q --now jpp-dbmeasure.timer"), Run("systemctl start jpp-dbmeasure.service", fine=True)]


@action("db.measure")
def measure_on(ui, target=None):
    if os.path.exists("/etc/systemd/system/jpp-dbmeasure.timer"):
        carry_out(ui, "Stop writing the numbers of the databases down?", [Run("systemctl disable -q --now jpp-dbmeasure.timer", undo="systemctl enable -q --now jpp-dbmeasure.timer")] + [Run(f"mv /etc/systemd/system/jpp-dbmeasure.{x} /etc/jpp/", undo=f"mv /etc/jpp/jpp-dbmeasure.{x} /etc/systemd/system/") for x in ("timer", "service")] + [Run("systemctl daemon-reload", undo="systemctl daemon-reload")],
                  "Nothing is written down any more. The old numbers stay.")
        return
    carry_out(ui, "Write down how busy the databases are?", measure_steps(), "The numbers are written down every 5 minutes. For charts, type: charts of the database", ["Connections, questions, sizes: only numbers, never what is in the databases.", "90 days are kept."])


def scaled(rows, value, width, height=6, seconds=86400):
    """A picture of characters, with its own scale."""
    now, slots = time.time(), [[] for _ in range(width)]
    for t, v in rows:
        n = int((t - (now - seconds)) / seconds * width)
        if 0 <= n < width and v is not None:
            slots[n].append(v)
    top = max((max(s) for s in slots if s), default=0) or 1
    bars = [max(s) if s else None for s in slots]
    out = [f"{value(top * level / height):>9} " + "".join(S["full"] if v is not None and v > top * (level - 1) / height + (0 if level > 1 else -1) else " " for v in bars) for level in range(height, 0, -1)]
    marks = [" "] * (width + 10)
    for k in range(0, 6):
        at, t = int(k * width / 6), now - seconds + k * seconds / 6
        for i, c in enumerate(time.strftime("%H:%M" if seconds <= 2 * 86400 else "%d %b", time.localtime(t))):
            if at + i < width:
                marks[at + i] = c
    return out + [" " * 10 + "".join(marks).rstrip()]


@action("db.charts")
@guided("Charts of the database", "Which time")
def charts(ui, w, target=None, **said):
    if not measuring(ui):
        return
    typed = getattr(ui, "typed", "").lower()
    seconds = w.pick("Which time", [(86400, "The last day"), (7 * 86400, "The last week"), (30 * 86400, "The last month"), (90 * 86400, "The last 90 days")], given=7 * 86400 if "week" in typed else 30 * 86400 if "month" in typed else 86400)
    width, out = max(24, min(96, ui.scr.getmaxyx()[1] - 18)), []
    for db in databases.engines():
        rows = [r for r in measured(db.service) if r["time"] > time.time() - seconds]
        if not rows:
            continue
        pairs = [(b["time"], rate(a, b)) for a, b in zip(rows, rows[1:])]
        for title, points in (("Questions per second" if db.kind == "mysql" else "Transactions per second", pairs), ("Connections", [(r["time"], r.get("connected")) for r in rows]), ("Time to answer, in ms", [(r["time"], r.get("answer")) for r in rows])):
            good = [v for _, v in points if v is not None]
            if good:
                out += [f"## {db.name}: {title}. Now {good[-1]:.1f}, usually {sum(good) / len(good):.1f}, most {max(good):.1f}"] + scaled(points, lambda v: f"{v:.0f}" if v >= 10 else f"{v:.1f}", width, seconds=seconds) + [""]
    ui.page("Charts of the databases", "\n".join(out) or "The first numbers are on their way. Look again in ten minutes.")


@action("db.compare_speed")
def compare_speed(ui, target=None):
    """The last hours against the same time on the day before: did a change help?"""
    if not measuring(ui):
        return
    out, now = [], time.time()
    for db in databases.engines():
        rows = measured(db.service)

        def part(a, b):
            some = [r for r in rows if a <= r["time"] < b and r.get("up")]
            rates = [x for x in (rate(p, c) for p, c in zip(some, some[1:])) if x is not None]
            if len(some) < 2 or not rates:
                return None
            ask_ = some[-1]["asked"] - some[0]["asked"]
            return (f"{sum(rates) / len(rates):.1f}", f"{sum(r['answer'] for r in some) / len(some):.0f} ms", f"{sum(r['working'] for r in some) / len(some):.1f}", f"{100 - 100 * (some[-1]['disk'] - some[0]['disk']) / ask_:.1f}%" if ask_ > 0 else "-", f"{some[-1]['slow'] - some[0]['slow']:.0f}" if db.kind == "mysql" else "-")
        cols = [("last hour", part(now - 3600, now)), ("the hour before", part(now - 7200, now - 3600)), ("this hour yesterday", part(now - 86400 - 3600, now - 86400)), ("today", part(now - 86400, now)), ("yesterday", part(now - 2 * 86400, now - 86400)), ("a week ago", part(now - 8 * 86400, now - 7 * 86400))]
        cols = [(n, c) for n, c in cols if c]
        if cols:
            names = ["Questions per second" if db.kind == "mysql" else "Transactions per second", "Time to answer", "Working at once", "Found in memory", "Slow questions"]
            out += [f"## {db.name}", "", table([[n] + [c[i] for _, c in cols] for i, n in enumerate(names)], [""] + [n for n, _ in cols]), ""]
    ui.page("Is the database faster than before?", "\n".join(map(str, out)) or "There are too few numbers yet. Look again in an hour.")


@action("db.growth")
def growth(ui, target=None):
    """How the databases grow, from the numbers, or from the sizes of their backups."""
    rows, out = {}, []
    for r in measured():
        for n, s in (r.get("sizes") or {}).items():
            rows.setdefault((r["server"], n), []).append((r["time"], s))
    for (server, n), points in sorted(rows.items(), key=lambda x: -x[1][-1][1]):
        days = (points[-1][0] - points[0][0]) / 86400
        grew = points[-1][1] - points[0][1]
        each = grew / days if days > 0.5 else None
        out.append((n, databases.SERVICES.get(server, server), system.gigabytes(points[-1][1]), f"{'+' if grew >= 0 else '-'}{system.gigabytes(abs(grew))} in {max(1, round(days))} days" if days >= 0.5 else "measured since today", f"in 3 months: about {system.gigabytes(max(0, points[-1][1] + each * 90))}" if each is not None else ""))
    if not out:
        old = {}
        for p, size, t in databases.saved(ui):
            old.setdefault(databases.database_of(p), []).append((t, size))
        out = [(n, "", system.gigabytes(max(v)[1]), f"{'+' if max(v)[1] >= min(v)[1] else '-'}{system.gigabytes(abs(max(v)[1] - min(v)[1]))} in {max(1, round((max(v)[0] - min(v)[0]) / 86400))} days, by its backups", "") for n, v in sorted(old.items()) if len(v) > 1 and max(v)[0] - min(v)[0] > 43200]
        if not measuring(ui) and not out:
            return
    ui.page("How the databases grow", table(out, ["Database", "Server", "Now", "Grew", ""]) or "The first sizes are on their way. Look again tomorrow.")


@action("disk.forecast")
def forecast(ui, target=None):
    """When the disk will be full, if it goes on like this."""
    points = [(r["time"], r["used"], r["size"]) for r in measured("disk")]
    if not points:
        from . import watch
        s = os.statvfs("/")
        size = s.f_blocks * s.f_frsize
        points = [(r["time"], r["disk"] / 100 * size, size) for r in watch.lines(watch.DAY) if r.get("disk") is not None]
    if len(points) < 2 or points[-1][0] - points[0][0] < 3 * 3600:
        if not os.path.exists("/etc/systemd/system/jpp-dbmeasure.timer"):
            measuring(ui)
        else:
            ui.say("j++ must watch the disk for a few hours first. Look again tomorrow.")
        return
    n = len(points)
    mt, mu = sum(p[0] for p in points) / n, sum(p[1] for p in points) / n
    slope = sum((t - mt) * (u - mu) for t, u, _ in points) / max(1, sum((t - mt) ** 2 for t, _, _ in points))
    used, size, free = points[-1][1], points[-1][2], os.statvfs("/").f_bavail * os.statvfs("/").f_frsize
    days = free / slope / 86400 if slope > 0 else None
    said = "It doesn't grow, so it won't be full." if not days or days > 3650 else f"In about {round(days)} days, around {time.strftime('%d %B %Y', time.localtime(time.time() + days * 86400))}." if days >= 1 else "TODAY, if it goes on like this."
    ui.page("When will the disk be full?", said + "\n\n" + table([("Used", f"{system.gigabytes(int(used))} of {system.gigabytes(int(size))}"), ("Free", system.gigabytes(free)), ("Grows each day", system.gigabytes(int(max(0, slope) * 86400))), ("Measured for", f"{(points[-1][0] - points[0][0]) / 86400:.1f} days")]) + "\n\nTo see what takes the room, type: what is filling the disk")


# ---------- a size limit for one database ----------

def limits():
    try:
        with open(LIMITS) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def writing(db, name, on):
    """SQL that lets programs write into a database again, or only read."""
    d = db.ident(name)
    if db.kind == "postgres":
        return f"ALTER DATABASE {d} {'RESET default_transaction_read_only' if on else 'SET default_transaction_read_only = on'};"
    return ""


def enforce(ui):
    """The part that runs by itself: what is over its limit can only be read, until it is smaller again."""
    rows, changed = limits(), False
    for r in rows:
        db = next((e for e in databases.engines() if e.service == r["server"]), None)
        if not db or system.is_active(db.service) != "active":
            continue
        try:
            size = next((s for n, s, _ in databases.databases(ui, db) if n == r["database"]), None)
        except Stop:
            continue
        over = size is not None and size > r["mb"] * 1048576
        if over == bool(r.get("over")) or not r["stop"]:
            changed |= over != bool(r.get("over"))
            r["over"] = over
            continue
        if db.kind == "postgres":
            text = writing(db, r["database"], not over) + (f" SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = {lit(r['database'])} AND state = 'idle';" if over else "")
        elif over:
            took = []
            for grantee, what in ask(ui, db, f"SELECT grantee, GROUP_CONCAT(privilege_type) FROM information_schema.schema_privileges WHERE table_schema = {lit(r['database'].replace('_', chr(92) + '_'))} OR table_schema = {lit(r['database'])} GROUP BY 1;"):
                some = [p for p in ("INSERT", "UPDATE", "CREATE") if p in what.split(",")]
                if some:
                    took.append([grantee, some])
            r["took"] = took
            text = " ".join(f"REVOKE {', '.join(p)} ON {db.ident(r['database'])}.* FROM {g};" for g, p in took)
        else:
            text = " ".join(f"GRANT {', '.join(p)} ON {db.ident(r['database'])}.* TO {g};" for g, p in r.pop("took", []))
        if text:
            subprocess.run(db.cmd(), input=text, capture_output=True, text=True)
        r["over"], changed = over, True
    if changed:
        with open(LIMITS + ".new", "w") as f:
            json.dump(rows, f, indent=2)
        os.replace(LIMITS + ".new", LIMITS)


@action("db.sizelimit")
@guided("Size limit for a database", "Which database", "How big", "What then")
def size_limit(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    name = databases.database(ui, w, db, said.get("database") or target)
    rows = limits()
    old = next((r for r in rows if (r["server"], r["database"]) == (db.service, name)), None)
    rest = [r for r in rows if r is not old]
    size = next(s for n, s, _ in databases.databases(ui, db) if n == name) // 1048576
    mb = int(w.ask("How big", f"How many MB may {name} have? It has {size} MB now." + (" 0 takes the limit away." if old else ""), str(old["mb"]) if old else str(max(100, size * 2)), check=is_number(0 if old else 1, 100000000), given=str(int(re.match(r"\d+", said["size"]).group()) * (1024 if "g" in said["size"].lower() else 1)) if said.get("size") else None))
    if not mb:
        again = [r for r in rest + [dict(old, mb=10 ** 9, stop=True)]] if old.get("over") else rest
        carry_out(ui, f"No size limit for {name} any more?", [Put(LIMITS, json.dumps(again, indent=2) + "\n", "600"), *([Run("systemctl start jpp-dbmeasure.service"), Put(LIMITS, json.dumps(rest, indent=2) + "\n", "600")] if old.get("over") else [])], f"{name} can grow as it likes.")
        return
    stop = w.pick("What then", [(True, "Programs can only read it, until it is smaller again"), (False, "Only warn me, by the alerts")])
    plan = [Put(LIMITS, json.dumps(rest + [{"server": db.service, "database": name, "mb": mb, "stop": stop}], indent=2) + "\n", "600")] + ([] if os.path.exists("/etc/systemd/system/jpp-dbmeasure.timer") else measure_steps())
    carry_out(ui, f"Let {name} have at most {mb} MB?", plan, f"{name} may have {mb} MB.", ["MariaDB and PostgreSQL have no such limit themselves, so j++ looks every 5 minutes.", "Between two looks it can get a little bigger."] + (["Over the limit, programs get an error when they write."] if stop else []))


# ---------- alerts ----------

def troubles(rules):
    """For the alerts: {key: (what is wrong, how often in a row before it counts)}"""
    bad, ui = {}, Quiet()
    for db in databases.engines():
        if system.is_active(db.service) != "active":
            continue
        try:
            if rules.get("dbconnections"):
                now = counters(ui, db)["connected"]
                most = float(ask(ui, db, "SELECT @@max_connections;" if db.kind == "mysql" else "SHOW max_connections;")[0][0])
                if now >= most * rules["dbconnections"] / 100:
                    bad[f"dbconnections {db.name}"] = (f"{db.name}: {now:.0f} of {most:.0f} connections are used.", 1)
            if rules.get("dbquery"):
                for r in databases.running(ui, db):
                    if int(float(r[2] or 0)) >= rules["dbquery"] * 60:
                        bad[f"dbquery {db.name}"] = (f"{db.name}: a question of {r[1]} runs for {int(float(r[2])) // 60} minutes: {r[3][:120]}", 1)
                        break
            if rules.get("dbcopy"):
                bad.update(copy_troubles(ui, db, rules["dbcopy"]))
        except (Stop, subprocess.TimeoutExpired, IndexError, ValueError):
            bad[f"dbanswer {db.name}"] = (f"{db.name} runs, but it doesn't answer: {ui.last_output[-200:]}", 1)
    for r in limits():
        if r.get("over"):
            bad[f"dblimit {r['database']}"] = (f"The database {r['database']} has more than its {r['mb']} MB." + (" Programs can only read it." if r["stop"] else ""), 1)
    return bad


def copy_troubles(ui, db, seconds):
    """Is a live copy behind, or did it stop? Asked where it can be seen: on the copy, or on the main one."""
    from . import dbcopy, servers
    script = dbcopy.ASK_MY if db.kind == "mysql" else dbcopy.ASK_PG
    found = []
    if dbcopy.is_copy(ui, db):
        found.append(("This server", *dbcopy.in_words(db, 0, ui.capture(["sh", "-c", script])[1])))
    for name in dbcopy.peers_of(ui, db):
        if db.kind == "postgres":                         # the main one sees its copies itself
            rows = ask(ui, db, "SELECT count(*), coalesce(max(extract(epoch FROM replay_lag))::int, 0) FROM pg_stat_replication WHERE state = 'streaming';")
            want = len(dbcopy.peers_of(ui, db))
            found.append((name, False, "it doesn't get the changes") if int(rows[0][0]) < want else (name, True, f"{rows[0][1]} seconds behind"))
            continue
        rows = ask(ui, db, "SELECT COUNT(*) FROM information_schema.processlist WHERE command LIKE 'Binlog Dump%';")
        s = next((s for s in servers.load() if s["name"] == name), None)
        code, out = servers.on(s, script, True, 25) if s and os.path.exists("/root/.ssh") else (1, "")
        found.append((name, *dbcopy.in_words(db, code, out)) if not code else (name, int(rows[0][0]) > 0, "it is no longer connected" if rows[0][0] == "0" else "connected"))
    bad = {}
    for name, good, text in found:
        late = re.match(r"(\d+) seconds behind", text)
        if not good or late and int(late.group(1)) >= max(60, int(seconds)):
            bad[f"dbcopy {name}"] = (f"The live copy of {db.name} ({name}): {text}.", 2 if good else 1)
    return bad


@action("dblook.failed")
def failed_logins(ui, target=None, **said):
    """Wrong passwords and names, from the logs of the database servers."""
    script = "journalctl -q --no-pager -o short-iso --since=-14days -u mariadb -u mysql -g 'Access denied' 2>/dev/null | tail -n 2000; for f in $(ls -t /var/log/postgresql/*.log 2>/dev/null | head -4) /var/log/mysql/error.log; do [ -f $f ] && grep -hE 'authentication failed|no pg_hba.conf entry|Access denied|role .* does not exist' $f | tail -n 1000; done; true"
    ok, out = look(ui, "sh", "-c", script, root=True, timeout=60)
    count = {}
    for ln in out.splitlines():
        m = re.search(r"Access denied for user '([^']*)'@'([^']*)'|authentication failed for user \"([^\"]*)\"|role \"([^\"]*)\" does not exist|no pg_hba.conf entry for host \"([^\"]*)\", user \"([^\"]*)\"", ln)
        if m:
            who, where = m.group(1) or m.group(3) or m.group(4) or m.group(6) or "?", m.group(2) or m.group(5) or ""
            when = " ".join(re.findall(r"\d{4}-\d\d-\d\d|\d\d:\d\d(?=:)", ln)[:2])
            n, _ = count.get((who, where), (0, ""))
            count[who, where] = n + 1, when
    rows = sorted(((u, h or "-", n, t) for (u, h), (n, t) in count.items()), key=lambda r: -r[2])
    ui.page("Failed logins at the databases", (table(rows, ["User", "From", "Times", "Last time"]) + "\n\nTo block who guesses, type: block addresses that guess database passwords") if rows else "Nobody failed to log in, as far as the logs of the databases go back.")


@action("db.tempfiles")
def temporary_files(ui, target=None, **said):
    """Files that a crash or a stopped job left behind."""
    db = engine(ui, service=target)
    data = ask(ui, db, "SELECT @@datadir;" if db.kind == "mysql" else "SHOW data_directory;")[0][0].rstrip("/")
    ok, out = look(ui, "find", data, *(["/tmp"] if db.kind == "mysql" else []), "-xdev", "(", "-name", "#sql*", "-o", "-path", "*pgsql_tmp*", ")", "-type", "f", "-printf", "%s\t%TY-%Tm-%Td %TH:%TM\t%p\n", root=True, timeout=60)
    rows = [ln.split("\t") for ln in out.splitlines() if ln.count("\t") == 2]
    if not rows:
        ui.say(f"{db.name} has no temporary files on the disk.")
        return
    text = table([(system.gigabytes(int(s)), t, p) for s, t, p in rows], ["Size", "From", "File"])
    ui.page(f"Temporary files of {db.name}", f"{text}\n\nThe ones from now belong to questions that run. The others were left behind, and {db.name} deletes them itself when it starts. To do that now, type: restart database server\n\nDon't delete them by hand: some belong to a table that is being changed.")



# ---------- the server under it ----------

@action("disk.speed")
@guided("How fast is the disk?", "Which folder")
def disk_speed(ui, w, target=None, **said):
    """Writes a test file of 512 MB, reads it, and takes it away."""
    from .upkeep import filesystems
    rows = [(f[6], f"{f[6]}   {system.gigabytes(f[4])} free") for f in filesystems() if f[4] > 3 * 1024 ** 3 and os.path.isdir(f[6]) and not f[6].startswith("/boot")]
    rows = list(dict.fromkeys(rows)) or [("/", "/")]
    folder = rows[0][0] if len(rows) == 1 else w.pick("Which disk", rows, given=target)
    path = f"{folder.rstrip('/')}/.jpp-speed-{os.getpid()}"
    ui.say("Writing and reading a test file. This takes up to a minute...")
    code, out = ui.capture(["sh", "-c", f"trap 'rm -f {q(path)}' EXIT; export LC_ALL=C; dd if=/dev/zero of={q(path)} bs=1M count=512 oflag=direct conv=fsync 2>&1 | tail -1; dd if={q(path)} of=/dev/null bs=1M iflag=direct 2>&1 | tail -1; "
                                         f"timeout 20 dd if=/dev/zero of={q(path)} bs=4k count=2000 oflag=dsync conv=notrunc 2>&1 | tail -1"], root=True, timeout=300, look=True)
    got = re.findall(r"(\d+) bytes.*?copied, ([\d.e-]+) s", out)
    if len(got) < 3:
        ui.fail("The speed test didn't work", out)
        return
    speed = [int(b) / float(s) / 1048576 for b, s in got]
    small = 2000 * int(got[2][0]) / (2000 * 4096) / float(got[2][1])
    ui.page(f"How fast is the disk of {folder}?", table([("Writing a big file", f"{speed[0]:.0f} MB per second"), ("Reading a big file", f"{speed[1]:.0f} MB per second"), ("Small safe writes, one after the other", f"{small:.0f} per second")])
            + "\n\n" + ("Fast, like an SSD." if small > 1500 else "Usual for a server in a cloud or an older SSD." if small > 300 else "Slow, like a spinning disk. A database with many changes waits for it.") + "\n\nThe last number matters most for a database: it writes every change safely, one by one.")


@action("disk.programs")
def disk_programs(ui, target=None):
    """Which program reads and writes the most, measured for five seconds."""
    script = "for p in /proc/[0-9]*; do n=$(cat $p/comm 2>/dev/null) && r=$(awk '/^read_bytes/{r=$2}/^write_bytes/{w=$2}END{print r, w}' $p/io 2>/dev/null) && echo \"${p#/proc/} $r $n\"; done"

    def once():
        out = {}
        for ln in look(ui, "sh", "-c", script, root=True)[1].splitlines():
            p = ln.split(None, 3)
            if len(p) == 4 and p[1].isdigit() and p[2].isdigit():
                out[p[0]] = (int(p[1]), int(p[2]), p[3])
        return out
    a = once()
    ui.say("Watching the disk for five seconds...")
    time.sleep(5)
    b, now, ever = once(), {}, {}
    for pid, (r, w_, name) in b.items():
        r0, w0, _ = a.get(pid, (0, 0, ""))
        now[name] = [x + y for x, y in zip(now.get(name, (0, 0)), (r - r0, w_ - w0))]
        ever[name] = [x + y for x, y in zip(ever.get(name, (0, 0)), (r, w_))]
    rows = [(n, f"{system.gigabytes(now[n][0] // 5)} per second", f"{system.gigabytes(now[n][1] // 5)} per second", system.gigabytes(ever[n][0]), system.gigabytes(ever[n][1])) for n in sorted(ever, key=lambda n: (-sum(now[n]), -sum(ever[n])))[:40] if sum(ever[n])]
    ui.page("Which program uses the disk the most", table(rows, ["Program", "Reads now", "Writes now", "Read since its start", "Written"]) or "No program used the disk.")


@action("server.restarts")
def restarts(ui, target=None):
    """Each start of the server: planned or not, how long it was off, and how much of the month it ran."""
    ok, out = look(ui, "journalctl", "--list-boots", "--no-pager", "-o", "json", root=True)
    try:
        boots = [(b["index"], b["first_entry"] / 1e6, b["last_entry"] / 1e6) for b in json.loads(out)] if ok else []
    except (ValueError, KeyError, TypeError):
        boots = []
    if not boots:
        ui.page("Restarts of the server", look(ui, "sh", "-c", "last -x reboot shutdown | head -60")[1] or "Linux has no record of restarts here.")
        return
    boots.sort(key=lambda b: b[1])
    rows, off, month = [], 0.0, time.time() - 30 * 86400
    for n, (_, first, _) in enumerate(boots):
        if n:
            before = boots[n - 1]
            gone = max(0, first - before[2])
            off += max(0, first - max(before[2], month)) if first > month else 0
            if n >= len(boots) - 25:
                tail = look(ui, "journalctl", "-q", "--no-pager", "-o", "cat", "-b", str(before[0]), "-n", "60", root=True)[1]
                planned = bool(re.search(r"(?i)systemd-shutdown|Shutting down\.|Reached target.*(Reboot|Power|Shutdown|Poweroff)|System is (rebooting|powering)|Received SIGTERM from PID 1|Journal stopped", tail))
                why = re.search(r"(?i)(kernel panic|out of memory|watchdog.*reset|hardware error)", tail)
                rows.append((time.strftime("%d %b %Y %H:%M", time.localtime(first)), "planned" if planned else "UNEXPECTED: power, reset or crash", f"off for {span(gone)}", why.group(1) if why else ""))
    since = max(month, boots[0][1])
    share = 100 - 100 * off / max(1, time.time() - since)
    head = f"It runs since {time.strftime('%d %B %Y %H:%M', time.localtime(boots[-1][1]))}.\n\nIn the last {max(1, round((time.time() - since) / 86400))} days it was on for {share:.2f}% of the time, and off for {span(off)}."
    down = {}
    for s in databases.here():
        some = [r for r in measured(s) if r["time"] > month]
        if len(some) > 10:
            down[databases.SERVICES[s]] = 100 * sum(1 for r in some if r.get("up")) / len(some)
    head += "".join(f"\n{n} answered {v:.2f}% of the time." for n, v in down.items())
    ui.page("Restarts of the server", head + "\n\n" + (table(rows[::-1], ["Start", "", "", ""]) if rows else "It wasn't restarted since Linux keeps this record."))


# ---------- a load test ----------

@action("db.benchmark")
@guided("Test the speed of the database", "How many users")
def benchmark(ui, w, target=None, **said):
    db = engine(ui, w)
    n = w.ask("How many users", "How many users at once?", "20", check=is_number(1, 1000), given=said.get("n"))
    limit = int(ask(ui, db, "SELECT @@max_connections;" if db.kind == "mysql" else "SHOW max_connections;")[0][0])
    if int(n) >= limit - 3:
        ui.say(f"{db.name} lets only {limit} connect at once. Take fewer than {limit - 3}.", bad=True)
        return
    if db.kind == "mysql":
        tool = "mariadb-slap" if system.have("mariadb-slap") else "mysqlslap"
        line = f"{tool} --auto-generate-sql --auto-generate-sql-load-type=mixed --auto-generate-sql-add-autoincrement --concurrency={n} --number-of-queries={int(n) * 100} --iterations=3 --create-schema=jpp_speedtest"
    else:
        tool = (sorted(glob.glob("/usr/lib/postgresql/*/bin/pgbench")) or ["pgbench"])[-1]
        run = "cd / && runuser -u postgres -- "
        line = f"{run}psql -qc 'CREATE DATABASE jpp_speedtest' && {{ {run}{tool} -i -q -s 5 jpp_speedtest 2>&1 | tail -1; {run}{tool} -c {n} -j 2 -T 15 jpp_speedtest 2>&1; x=$?; {run}psql -qc 'DROP DATABASE jpp_speedtest'; exit $x; }}"
    if not system.have(tool):
        ui.say(f"The test program ({tool}) isn't here.", bad=True)
        return
    if not carry_out(ui, f"Test {db.name} with {n} users at once?", [Run(line, timeout=600)], "The test is done.", ["It works for about half a minute in a database of its own, jpp_speedtest, and takes it away afterwards.", "Your databases aren't touched, but they are slower meanwhile."], undoable=False):
        return
    out = ui.last_output
    if db.kind == "mysql":
        avg = re.search(r"Average number of seconds.*?: ([\d.]+)", out)
        rows = [("Users at once", n), ("Questions in each round", str(int(n) * 100)), ("A round took", f"{avg.group(1)} seconds" if avg else "?"), ("Questions per second", f"{int(n) * 100 / max(0.001, float(avg.group(1))):.0f}" if avg else "?")]
    else:
        got = {k: re.search(p, out) for k, p in (("tps", r"tps = ([\d.]+)"), ("late", r"latency average = ([\d.]+)"))}
        rows = [("Users at once", n), ("Changes per second", f"{float(got['tps'].group(1)):.0f}" if got["tps"] else "?"), ("Each one takes", f"{got['late'].group(1)} ms" if got["late"] else "?")]
    history.add(f"Speed test of {db.name}: {', '.join(f'{a} {b}' for a, b in rows)}", line.split("&&")[0][:120], look=True)
    old = [(r["time"][:16], r["what"].split(": ", 1)[1]) for r in history.load() if r["what"].startswith(f"Speed test of {db.name}: ")][-8:]
    ui.page(f"Speed of {db.name}", table(rows) + ("\n\nEarlier tests:\n\n" + table(old) if len(old) > 1 else ""))


# ---------- a PostgreSQL whose disk was full ----------

@action("db.fulldisk")
def full_disk(ui, target=None):
    """The database stopped because the disk was full: what can go without losing data, then start it again."""
    folders = [(p, t) for p, t in (("/var/lib/postgresql", "PostgreSQL"), ("/var/lib/mysql", "MariaDB")) if os.path.isdir(p)]
    if not folders:
        ui.say("There's no database server here.")
        return
    while True:
        ok, out = look(ui, "sh", "-c", "df -B1 --output=avail,pcent " + folders[0][0] + " | tail -1; du -sb /var/cache/apt/archives 2>/dev/null | cut -f1; journalctl --disk-usage 2>/dev/null | grep -oE '[0-9.]+[KMGT]' | head -1; "
                       "find /var/log -name '*.gz' -o -name '*.[1-9]' | xargs -r du -cb | tail -1 | cut -f1; du -sb /var/backups/jpp 2>/dev/null | cut -f1; du -scb /var/lib/postgresql/*/main/pg_wal 2>/dev/null | tail -1 | cut -f1; du -sb /var/lib/systemd/coredump 2>/dev/null | cut -f1", root=True, timeout=120)
        got = out.splitlines() + [""] * 7
        free, full = (got[0].split() + ["0", "?"])[:2]
        size = [system.gigabytes(int(x)) if x.isdigit() else x or "0 MB" for x in got[1:7]]
        rows = [(f"Packages that were downloaded for updates   {size[0]}", lambda: Run("apt-get clean")), (f"Old entries of the server's log   {size[1]}", lambda: Run("journalctl --vacuum-size=100M")),
                (f"Old log files that were packed away   {size[2]}", lambda: Run("find /var/log \\( -name '*.gz' -o -name '*.[1-9]' \\) -mtime +1 -delete")), (f"Memory of programs that crashed   {size[5]}", lambda: Run("find /var/lib/systemd/coredump -type f -delete"))]
        stopped = [s for s in databases.here() if s != "redis-server" and (system.is_active(s) != "active" or s == "postgresql" and not units_of(s))]
        extra = [("Old backups that j++ made   " + size[3], "backup.old"), ("The biggest files on the disk", "files.big")] + [(f"Start {databases.SERVICES[s]} again", s) for s in stopped]
        i = ui.choose("The disk is full: what can go?", [a for a, _ in rows] + [a for a, _ in extra], status=[(f"{system.gigabytes(int(free)) if free.isdigit() else '?'} are free ({full} full). Never delete anything in pg_wal by hand ({size[4]}): the database needs it to start.", "warn")])
        if i is None:
            return
        if i < len(rows):
            carry_out(ui, rows[i][0].split("   ")[0] + ": delete them?", [rows[i][1]()], "That is gone.", ["Nothing of your data is in there. This can't be undone."], undoable=False)
        elif i < len(rows) + 2:
            ui.run_action(extra[i - len(rows)][1])
        else:
            s = extra[i - len(rows)][1]
            if carry_out(ui, f"Start {databases.SERVICES[s]} again?", [Run("systemctl reset-failed '" + s + "*'", fine=True), Run(f"systemctl restart {' '.join(system.with_parts(s))}", timeout=300)], f"{databases.SERVICES[s]} is started.", undoable=False) and s == "postgresql":
                db = databases.Postgres(s)
                slots = ask(ui, db, "SELECT slot_name, pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)) FROM pg_replication_slots WHERE NOT active;")
                fails = ask(ui, db, "SELECT failed_count FROM pg_stat_archiver WHERE last_failed_time > coalesce(last_archived_time, 'epoch');")
                note = "".join(f"\nThe copy {n} is gone and still holds {s_} of old changes. If it won't come back, inside the database type: SELECT pg_drop_replication_slot('{n}');" for n, s_ in slots) + ("\nSaving the changes for going back in time fails, so they pile up. Type: state of going back in time" if fails else "")
                if note:
                    ui.page("PostgreSQL runs again. What filled the disk:", note.strip())
        if ui.pending:
            return


# ---------- which updates of the database restart by themselves ----------

@action("db.again")
def crash_restart(ui, target=None):
    """Does each database server start again by itself after a crash?"""
    names = [s for s in databases.here()]
    if not names:
        ui.say("There's no database server here yet. Type: install a database")
        return
    typed = getattr(ui, "typed", "").lower()
    rows = []
    for s in names:
        unit = "postgresql@.service" if s == "postgresql" else f"{s}.service"
        ok, out = look(ui, "systemctl", "show", "-p", "Restart", "--value", (units_of(s) or [unit])[0])
        text = out.strip() if ok else ""
        rows.append((s, unit, text not in ("no", "")))
    given = target or next((s for s in names if s.split("-")[0][:7] in typed), None)
    i = next((n for n, r in enumerate(rows) if r[0] == given), None)
    if i is None:
        i = ui.choose("Start again by itself after a crash", lines_of([(databases.SERVICES[s], "yes" if on else "NO") for s, _, on in rows]))
    if i is None:
        return
    s, unit, on = rows[i]
    if on and not re.search(r"\b(off|not|stop|disable)\b", typed):
        if ui.choose(f"{databases.SERVICES[s]} starts again by itself after a crash", ["Leave it like that", "Turn it off"]) != 1:
            return
    path = f"/etc/systemd/system/{unit}.d/jpp-restart.conf"
    carry_out(ui, f"Start {databases.SERVICES[s]} again after a crash: {'off' if on else 'on'}?", [Put(path, f"# Written by j++\n[Service]\nRestart={'no' if on else 'on-failure'}\n" + ("" if on else "RestartSec=5\n"), "644"), Run("systemctl daemon-reload", undo="systemctl daemon-reload")],
              f"After a crash, {databases.SERVICES[s]} {'stays off' if on else 'starts again by itself, after 5 seconds'}.")


# ---------- compare two of them ----------

def fingerprint(db, name, exact=True):
    """A shell line that writes one line for each table: name, number of rows, checksum, columns. The same on every server."""
    if db.kind == "mysql":
        sums = "CHECKSUM TABLE" if exact else ""
        return (f"{db.client} -N -B {q(name)} -e \"SELECT CONCAT('columns ', table_name, ' ', MD5(GROUP_CONCAT(column_name, column_type, is_nullable ORDER BY ordinal_position))) FROM information_schema.columns WHERE table_schema = DATABASE() GROUP BY table_name\"; "
                f"for t in $({db.client} -N -B {q(name)} -e \"SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE'\"); do echo \"rows $t $({db.client} -N -B {q(name)} -e \"SELECT COUNT(*) FROM \\`$t\\`\") " + (f"$({db.client} -N -B {q(name)} -e \"{sums} \\`$t\\`\" | cut -f2)" if exact else "-") + "\"; done")
    pg = f"cd / && runuser -u postgres -- psql -XAt -d {q(name)}"
    return (f"{pg} -c \"SELECT 'columns ' || table_schema || '.' || table_name || ' ' || md5(string_agg(column_name || data_type || is_nullable, ',' ORDER BY ordinal_position)) FROM information_schema.columns WHERE table_schema NOT IN ('pg_catalog', 'information_schema') GROUP BY table_schema, table_name\"; "
            f"for t in $({pg} -c \"SELECT format('%I.%I', schemaname, relname) FROM pg_stat_user_tables\"); do echo \"rows $t $({pg} -F ' ' -c \"SELECT count(*), " + ("coalesce(sum(hashtext(x::text)::bigint), 0)" if exact else "'-'") + " FROM $t x\")\"; done")


def compare(ui, title, a, b, left, right):
    """Show what is different between two fingerprints."""
    def parts(text):
        out = {}
        for ln in text.splitlines():
            p = ln.split()
            if len(p) >= 3 and p[0] in ("columns", "rows"):
                out.setdefault(p[1].removeprefix("public."), {})[p[0]] = p[2:]
        return out
    a, b, rows = parts(a), parts(b), []
    for t in sorted({**a, **b}):
        x, y = a.get(t), b.get(t)
        if not x or not y:
            rows.append((t, "only in " + (left if x else right), "", ""))
            continue
        r, s = x.get("rows", ["-", "-"]), y.get("rows", ["-", "-"])
        what = ", ".join(w for w, differs in (("other columns", x.get("columns") != y.get("columns")), ("other number of rows", r[0] != s[0]), ("other content", r[0] == s[0] and r[1:] != s[1:])) if differs)
        rows.append((t, what or "the same", r[0], s[0]))
    bad = [r for r in rows if r[1] != "the same"]
    rows.sort(key=lambda r: r[1] == "the same")
    ui.page(title, (f"{system.many(len(bad), 'table')} of {len(rows)} {'is' if len(bad) == 1 else 'are'} different." if bad else f"All {len(rows)} tables are the same." if rows else "There are no tables in either of them.") + ("\n\n" + table(rows, ["Table", "", f"Rows in {left}", f"Rows in {right}"]) if rows else ""))


@action("db.compare")
@guided("Compare two databases", "The first", "The second")
def compare_two(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database"), service=said.get("server"))
    a = databases.database(ui, w, db, said.get("database") or target, name="The first")
    b = databases.database(ui, w, db, said.get("name") if said.get("name") != a else None, name="The second")
    if a == b:
        ui.say("That is the same database twice.")
        return
    ui.say("Counting and comparing. Big tables take a while...")
    out = [look(ui, "sh", "-c", fingerprint(db, n), root=True, timeout=3600)[1] for n in (a, b)]
    compare(ui, f"{a} and {b}", *out, a, b)


@action("db.comparefar")
@guided("Compare a database with another server", "Which database", "Which server")
def compare_far(ui, w, target=None, **said):
    from . import servers
    db = engine(ui, w, database=said.get("database") or target)
    name = databases.database(ui, w, db, said.get("database") or target)
    s = servers.pick(ui, w, said.get("server"), name="Which server", one=True)
    there = w.ask("Its name there", f"What is it called on {s['name']}?", name)
    ui.say("Counting and comparing on both servers. Big tables take a while...")
    here_ = look(ui, "sh", "-c", fingerprint(db, name), root=True, timeout=3600)[1]
    code, far = servers.on(s, fingerprint(db, there), True, 3600)
    if code and "rows " not in far:
        ui.fail(f"{s['name']} didn't answer", servers.reason(s, code, far) or far)
        return
    compare(ui, f"{name} here and on {s['name']}", here_, far, "this server", s["name"])


@action("db.comparesettings")
@guided("Compare the settings with another server", "Which server")
def compare_settings(ui, w, target=None, **said):
    from . import servers
    db = engine(ui, w)
    s = servers.pick(ui, w, said.get("server") or target, name="Which server", one=True)
    line = f"{db.client} -N -B -e 'SHOW GLOBAL VARIABLES'" if db.kind == "mysql" else "cd / && runuser -u postgres -- psql -XAt -F '\t' -c \"SELECT name, current_setting(name) FROM pg_settings\""
    a = dict(ln.split("\t", 1) for ln in look(ui, "sh", "-c", line, root=True)[1].splitlines() if "\t" in ln)
    code, out = servers.on(s, line, True, 40)
    b = dict(ln.split("\t", 1) for ln in out.splitlines() if "\t" in ln)
    if not b:
        ui.fail(f"{s['name']} didn't answer", servers.reason(s, code, out) or out or f"Is {db.name} there?")
        return
    skip = {"hostname", "timestamp", "pseudo_thread_id", "server_uid", "uptime", "gtid_binlog_pos", "gtid_binlog_state", "gtid_current_pos", "gtid_slave_pos", "last_insert_id", "rand_seed1", "rand_seed2", "insert_id", "identity", "warning_count", "error_count", "in_transaction"}
    rows = [(k, a.get(k, "not there")[:60], b.get(k, "not there")[:60]) for k in sorted({**a, **b}) if k not in skip and a.get(k) != b.get(k)]
    ui.page(f"Settings of {db.name}: here and on {s['name']}", f"{system.many(len(rows), 'setting')} {'is' if len(rows) == 1 else 'are'} different." + "\n\n" + table(rows, ["Setting", "This server", s["name"]]) if rows else "Every setting is the same.")


@action("db.checkdump")
@guided("Check a dump before you move it", "File", "Where should it go")
def check_dump(ui, w, target=None, **said):
    """Is it whole, does it fit the server it goes to, and does that have the room?"""
    from . import servers
    from .steps import there
    path = os.path.expanduser(w.ask("File", "Which dump? The path of a .sql or .sql.gz file:", (databases.saved(ui) or [("",)])[0][0], given=said.get("path") or target, check=there))
    some = servers.load()
    goal = w.pick("Where should it go", [("", "Onto this server")] + [(s["name"], f"{s['name']}   {s['host']}") for s in some]) if some else ""
    s = next((x for x in some if x["name"] == goal), servers.HERE)
    kind = databases.made_by(ui, path)
    if not kind:
        ui.say("That file is no dump of MariaDB, MySQL or PostgreSQL.", bad=True)
        return
    ui.say("Reading all of it...")
    cat = "zcat" if path.endswith(".gz") else "cat"
    ok, out = look(ui, "bash", "-c", f"{cat} {q(path)} | awk '{{n+=length($0)+1}} /^CREATE TABLE/{{t++}} /DEFINER=/{{d++}} /ENGINE=MyISAM/{{m++}} /^-- (Dump completed|PostgreSQL database dump complete)/{{e=1}} /utf8mb4_0900/{{c++}} /^-- (Dumped from database version|Server version)/{{v=$0}} /^CREATE EXTENSION/{{x=x\" \"$6}} END{{print n; print t+0; print d+0; print m+0; print e+0; print c+0; print v; print x}}'", root=True, timeout=3600)
    n, tables, definers, myisam, whole, new, version, ext = (out.splitlines() + [""] * 8)[:8]
    client = "mariadb" if kind == "mysql" else "psql"
    ask_ = f"command -v {client} >/dev/null && echo has; " + ("{ mariadb -NBe 'SELECT VERSION()' || mysql -NBe 'SELECT VERSION()'; }" if kind == "mysql" else "{ cd / && runuser -u postgres -- psql -XAtc 'SHOW server_version'; }") + " 2>/dev/null | head -1; df -B1 --output=avail /var/lib | tail -1"
    code, far = servers.on(s, ask_, True, 30)
    lines = far.split("\n") + ["", "", ""]
    has, to = lines[0] == "has", lines[1].strip()
    free = int((re.findall(r"(?m)^\s*(\d+)\s*$", far) or ["0"])[-1])
    need_ = int(float(n or 0) * 1.6)
    from_ = (re.findall(r"(\d+(?:\.\d+)*)", version) or ["?"])[0]
    rows = [("Whole", "yes" if whole == "1" else "NO: its end is missing. Make a new one"), ("Tables", tables), ("Comes from", f"{'PostgreSQL' if kind == 'postgres' else 'MariaDB or MySQL'} {from_}"), ("Goes to", f"{s['name']}, version {to}" if has else f"{s['name']}: NO {'PostgreSQL' if kind == 'postgres' else 'MariaDB'} there yet"),
            ("Room", f"needs about {system.gigabytes(need_)}, {system.gigabytes(free)} are free" + ("" if free > need_ else "   TOO LITTLE"))]
    old = has and re.match(r"\d+", to) and re.match(r"\d+", from_) and int(re.match(r"\d+", to).group()) < int(re.match(r"\d+", from_).group())
    rows += [("Version", "OLDER than the one it comes from. Some things may not work there")] if old else []
    rows += [("Letters", f"{new} places use utf8mb4_0900, which only MySQL 8 has. For MariaDB they must become utf8mb4_unicode_ci")] if new not in ("0", "") and "MariaDB" in to else []
    rows += [("Owners", f"{definers} views, triggers or procedures belong to a user who must be there too")] if definers not in ("0", "") else []
    rows += [("Engine", f"{myisam} tables use MyISAM, which isn't safe in a crash")] if myisam not in ("0", "") else []
    rows += [("Extensions", f"must be installed there too:{ext}")] if ext.strip() and ext.strip() != "plpgsql" else []
    good = whole == "1" and has and free > need_ and not old
    ui.page(f"Does {os.path.basename(path)} fit?", ("It fits. You can move it." if good else "Look at this first:") + "\n\n" + table(rows))
