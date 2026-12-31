"""Keeping databases safe, beyond one dump: only the structure, only the users, copies of the files, only what changed,
back to any minute, one table out of a backup, into the cloud, and jobs that a database server does by itself at night."""
import glob
import json
import os
import re
import shutil
import subprocess
import time

from . import databases, dbserver, jobs, system
from .databases import BACKUPS, ask, engine, lit, sql
from .steps import SELF, Put, Run, action, carry_out, guided, is_database, lines_of, look, need, q, read, table, there
from .things import Thing

OWN = "/var/backups/jpp-postgresql"             # PostgreSQL writes here itself, and may not go into the folder of the admins
TIME = f"{BACKUPS}/time"
FILES = f"{BACKUPS}/files"
UNITS = "/etc/systemd/system"
MINE = r"`?(root|mariadb\.sys|mysql|jpp_copy|jpp_cluster|debian-sys-maint)`?@|\b(postgres|jpp_copy)\b"


def stamp():
    return time.strftime("%Y%m%d-%H%M%S")


def when_text(name):
    m = re.search(r"(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)", name)
    return "{}-{}-{} {}:{}".format(*m.groups()[:5]) if m else name


# ---------- only the structure, only the users ----------

def structure_line(db, name):
    return db.dump_line(name).replace(f"{db.dump} ", f"{db.dump} --no-data ", 1) if db.kind == "mysql" else db.dump_line(name).replace("pg_dump ", "pg_dump --schema-only ", 1)


@action("db.structure")
@guided("Back up only the structure", "Which database")
def structure(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    name = databases.database(ui, w, db, said.get("database") or target)
    path = f"{BACKUPS}/structure/{name}-{stamp()}.sql.gz"         # in a folder of its own: putting it back would empty the tables
    carry_out(ui, f"Back up the structure of {name}", [Run(f"install -d -m 700 {BACKUPS} {BACKUPS}/structure"), Run(f"set -o pipefail; umask 077; ({structure_line(db, name)}) | gzip > {q(path)}", undo=f"rm -f {q(path)}", timeout=3600)],
              f"The structure of {name}, without its rows, is in {path}.", ["Tables, indexes, views, procedures: everything but the rows."], ask=False)


def users_line(db):
    """A shell line that writes the SQL of all database users with their rights, without the ones of the server itself."""
    if db.kind == "postgres":
        return "cd / && runuser -u postgres -- pg_dumpall --roles-only | grep -vE '(CREATE|ALTER) ROLE (postgres|jpp_copy)\\b|^\\\\\\\\'"
    names = f"{db.client} -N -B -e \"SELECT CONCAT(QUOTE(User), '@', QUOTE(Host)) FROM mysql.user WHERE User NOT IN ('root','mariadb.sys','mysql','mysql.sys','mysql.session','mysql.infoschema','jpp_copy','jpp_cluster','debian-sys-maint','PUBLIC','')\""
    return (f"{names} | while read -r u; do {db.client} -N -B --raw -e \"SHOW CREATE USER $u\" | sed 's/^CREATE USER/CREATE USER IF NOT EXISTS/; s/$/;/'; {db.client} -N -B --raw -e \"SHOW CREATE USER $u\" | sed 's/^CREATE USER/ALTER USER/; s/$/;/'; {db.client} -N -B --raw -e \"SHOW GRANTS FOR $u\" | sed 's/$/;/'; done")


def rights_in_databases(db):
    """PostgreSQL keeps the rights on tables in each database: this writes them too."""
    return "for d in $(cd / && runuser -u postgres -- psql -XAtc \"SELECT datname FROM pg_database WHERE NOT datistemplate\"); do echo \"\\\\connect $d\"; cd / && runuser -u postgres -- pg_dump --schema-only \"$d\" | grep -E '^(GRANT|REVOKE|ALTER DEFAULT PRIVILEGES)'; done" if db.kind == "postgres" else "true"


@action("dbuser.backup")
@guided("Back up only the users and their rights", "Which database server")
def users_backup(ui, w, target=None, **said):
    db = engine(ui, w, service=said.get("server"))
    path = f"{BACKUPS}/users-{db.service}-{stamp()}.users.gz"
    carry_out(ui, "Back up the database users", [Run(f"install -d -m 700 {BACKUPS}"), Run(f"set -o pipefail; umask 077; ({{ {users_line(db)}; }}; {rights_in_databases(db)}) | gzip > {path}", undo=f"rm -f {path}", show=f"write all users and rights to {path}", timeout=600)],
              f"The users of {db.name}, with passwords (scrambled) and rights, are in {path}.", ask=False)


@action("dbuser.restore")
@guided("Bring back only the users", "Which backup")
def users_restore(ui, w, target=None, **said):
    ok, out = look(ui, "sh", "-c", f"ls -1t {BACKUPS}/*.users.gz 2>/dev/null", root=True)
    files = [f for f in out.split() if f.endswith(".users.gz")]
    path = w.pick("Which backup", [(f, f"{when_text(f)}   {'PostgreSQL' if 'postgresql' in f else 'MariaDB'}") for f in files], given=said.get("path"), empty="There is no backup of the users yet. Type: back up only the database users")
    db = engine(ui, w, ("postgres",) if "postgresql" in path else ("mysql",))
    ok, text = look(ui, "zcat", path, root=True)
    names = sorted(set(re.findall(r"(?m)^CREATE ROLE \"?([\w.-]+)" if db.kind == "postgres" else r"(?m)^CREATE USER IF NOT EXISTS [`']([^`']+)", text)))
    line = f"zcat {q(path)} | (cd / && runuser -u postgres -- psql -X -q -d postgres 2>&1 | grep -v 'already exists' ; true)" if db.kind == "postgres" else f"zcat {q(path)} | {db.client} --force 2>&1 | grep -v \"doesn't exist\" ; true"
    safe = f"{BACKUPS}/users-{db.service}-{stamp()}.users.gz"
    carry_out(ui, f"Bring back {system.many(len(names), 'database user')}?", [Run(f"set -o pipefail; umask 077; ({{ {users_line(db)}; }}; {rights_in_databases(db)}) | gzip > {safe}", show=f"save the users of now in {safe}"), Run(line, show=f"zcat {path} | {db.client}", timeout=600)], f"The users are back: {', '.join(names[:12])}.",
              ["Each one gets the password and the rights from the backup. Users who are only here now stay.", f"They are: {', '.join(names[:20])}."], undoable=False)


@action("dbuser.copy")
@guided("Copy the database users to another server", "Which server")
def users_copy(ui, w, target=None, **said):
    from . import servers
    db = engine(ui, w)
    s = servers.pick(ui, w, said.get("server") or target, name="Which server", one=True)
    names = sorted({u for u, _, _ in databases.users(ui, db)})
    if not names:
        ui.say("There are no database users here.")
        return
    code, out = servers.on(s, f"command -v {db.client} >/dev/null && echo has", True, 30)
    if "has" not in out:
        ui.say(f"{s['name']}: {servers.reason(s, code, out) or 'there is no ' + db.name + ' yet'}", bad=True)
        return
    into = "cd / && runuser -u postgres -- psql -X -q -d postgres 2>&1 | grep -v 'already exists' ; true" if db.kind == "postgres" else f"{db.client} --force 2>&1 | grep -v \"doesn't exist\" ; true"
    carry_out(ui, f"Copy {system.many(len(names), 'database user')} to {s['name']}?", [Run(f"set -o pipefail; ({{ {users_line(db)}; }}; {rights_in_databases(db)}) | " + servers.far(s, into), show=f"(on {s['name']}) make the same users with the same rights", timeout=600)],
              f"{s['name']} has the same database users now.", [f"They are: {', '.join(names[:20])}.", "Their passwords go along, scrambled as they are. Rights on databases that aren't there yet are left out."], undoable=False)


# ---------- copies of the files ----------

def file_copies(ui, db):
    """[(folder, full or changes, size)] newest first."""
    base = f"{OWN}/files" if db.kind == "postgres" else FILES
    ok, out = look(ui, "sh", "-c", f"for d in {base}/{db.service}-*; do [ -d \"$d\" ] && echo \"$(du -sm \"$d\" | cut -f1) $d\"; done", root=True, timeout=120)
    rows = [(p, "full" if p.endswith("-full") else "changes", int(s)) for s, p in (ln.split(" ", 1) for ln in out.splitlines() if " /" in ln)]
    return sorted(rows, key=lambda r: r[0].rsplit("-", 3)[1:3], reverse=True)


def chain_to(rows, path):
    """The full copy and all changes up to this one, oldest first."""
    rows = rows[::-1]
    at = next(n for n, r in enumerate(rows) if r[0] == path)
    start = max(n for n in range(at + 1) if rows[n][1] == "full")
    return [r[0] for r in rows[start:at + 1]]


@action("dbfiles.backup")
@guided("Copy the files of the whole database server", "Which database server", "What")
def files_backup(ui, w, target=None, **said):
    """A physical backup: quicker than a dump for big databases, and all of them at once. Changes: only what is new."""
    db = engine(ui, w, service=said.get("server"))
    typed = getattr(ui, "typed", "").lower()
    if db.service == "mariadb" and not need(ui, "mariadb-backup", "It copies the files of MariaDB while it goes on working.", "mariadb-backup"):
        return
    old = file_copies(ui, db)
    version = int(ask(ui, db, "SELECT current_setting('server_version_num')::int / 10000;")[0][0]) if db.kind == "postgres" else 99
    summary = db.kind == "postgres" and version >= 17 and ask(ui, db, "SHOW summarize_wal;")[0][0] == "on"
    can = bool(old) and (db.kind == "mysql" or summary)
    what = w.pick("What", [("full", "Everything")] + ([("changes", f"Only what changed since {when_text(old[0][0])}")] if can else []), given="changes" if can and re.search(r"incremental|changed|changes", typed) else None,
                  hint="" if can else "Only what changed goes from the second time on." if db.kind == "mysql" or version >= 17 else "Saving only the changes needs PostgreSQL 17.")
    if db.kind == "mysql":
        tool = "mariadb-backup" if system.have("mariadb-backup") else "xtrabackup"
        to = f"{FILES}/{db.service}-{stamp()}-{what}"
        plan = [Run(f"install -d -m 700 {FILES}"), Run(f"{tool} --backup --target-dir={to}" + (f" --incremental-basedir={old[0][0]}" if what == "changes" else "") + " 2>&1 | tail -n 25 | tee /dev/stderr | grep -q 'completed OK'", undo=f"rm -rf {to}", show=f"{tool} --backup --target-dir={to}", timeout=36000)]
    else:
        to = f"{OWN}/files/{db.service}-{stamp()}-{what}"
        plan = [Run(f"install -d -m 700 -o postgres -g postgres {OWN} {OWN}/files")]
        if version >= 17 and not summary:
            plan += [sql(db, "ALTER SYSTEM SET summarize_wal = on;"), sql(db, "SELECT pg_reload_conf();", show="load the settings again"), Run("sleep 2", show="wait until it writes down what changes")]
        plan.append(Run(f"cd / && runuser -u postgres -- pg_basebackup -D {to} -X stream -c fast" + (f" --incremental={old[0][0]}/backup_manifest" if what == "changes" else ""), undo=f"rm -rf {to}", timeout=36000))
    carry_out(ui, f"Copy the files of {db.name}?", plan, f"The files of {db.name} are saved in {to}.", ["All databases, users and settings of the server at once. It goes on working meanwhile.", "Needs as much room as the databases have."] if what == "full" else ["Only what changed since the last copy. To bring it back, all copies since the full one are needed: don't delete them one by one."], undoable=False)


@action("dbfiles.list")
def files_list(ui, target=None):
    out = []
    for db in databases.engines():
        out += [(when_text(p), db.name, "everything" if k == "full" else "only the changes", f"{s} MB", p) for p, k, s in file_copies(ui, db)]
    ui.page("Copies of the files, newest first", table(out, ["When", "Server", "What", "Size", "Folder"], of=[Thing("dbfiles", r[4]) for r in out]) or "There are none yet. Type: make a physical backup of the database")


@action("dbfiles.restore")
@guided("Bring back a copy of the files", "Which copy")
def files_restore(ui, w, target=None, **said):
    db = engine_of_files(ui, w, target)
    rows = file_copies(ui, db)
    path = w.pick("Which copy", list(zip([r[0] for r in rows], lines_of([(when_text(p), "everything" if k == "full" else "with the changes until then", f"{s} MB") for p, k, s in rows]))), given=target, empty="There is no copy of the files yet. Type: make a physical backup of the database")
    chain, s = chain_to(rows, path), stamp()
    if db.kind == "mysql":
        tool, work = "mariadb-backup" if system.have("mariadb-backup") else "xtrabackup", f"{FILES}/work-{s}"
        data = "/var/lib/mysql"
        if system.is_active(db.service) == "active":
            data = ask(ui, db, "SELECT @@datadir;")[0][0].rstrip("/")
        plan = [Run(f"cp -a {chain[0]} {work}", undo=f"rm -rf {work}", timeout=7200), Run(f"{tool} --prepare --target-dir={work} >/dev/null 2>&1", show=f"{tool} --prepare", timeout=7200)]
        plan += [Run(f"{tool} --prepare --target-dir={work} --incremental-dir={c} >/dev/null 2>&1", show=f"{tool} --prepare --incremental-dir={c}", timeout=7200) for c in chain[1:]]
        plan += [Run(f"systemctl stop {db.service}", undo=f"systemctl start {db.service}", timeout=300), Run(f"mv {data} {data}.before-{s} && install -d -m 755 -o mysql -g mysql {data}", undo=f"rm -rf {data}; mv {data}.before-{s} {data}"),
                 Run(f"{tool} --move-back --target-dir={work} --datadir={data} >/dev/null 2>&1", show=f"{tool} --move-back", timeout=7200), Run(f"chown -R mysql:mysql {data} && rm -rf {work}"), Run(f"systemctl start {db.service}", undo=f"systemctl stop {db.service}", timeout=300)]
    else:
        folder = os.path.dirname(dbserver.folder_of(db)).split("/")[3]
        data = f"/var/lib/postgresql/{folder}/main"
        m = re.search(r"(?m)^data_directory\s*=\s*'([^']+)'", read(ui, f"/etc/postgresql/{folder}/main/postgresql.conf") or "")
        data = m.group(1) if m else data
        join = f"/usr/lib/postgresql/{folder}/bin/pg_combinebackup {' '.join(chain)} -o {data}" if len(chain) > 1 else f"cp -a {chain[0]}/. {data}/"
        plan = [Run(f"systemctl stop postgresql@{folder}-main", undo=f"systemctl start postgresql@{folder}-main", timeout=300), Run(f"mv {data} {data}.before-{s}" + ("" if len(chain) > 1 else f" && install -d -m 700 -o postgres -g postgres {data}"), undo=f"rm -rf {data}; mv {data}.before-{s} {data}"),
                Run(f"cd / && runuser -u postgres -- {join}" if len(chain) > 1 else join, show=join, timeout=7200), Run(f"chown -R postgres:postgres {data} && chmod 700 {data} && rm -f {data}/postmaster.pid"), Run(f"systemctl start postgresql@{folder}-main", undo=f"systemctl stop postgresql@{folder}-main", timeout=600)]
    if system.is_active(db.service) == "active" and time_on(ui, db):       # the server starts a new history, which doesn't follow the old one
        plan.insert(-1, set_aside(db, s))
        plan.append(Run(f"for i in $(seq 5); do {SELF} --db-time && break; sleep 3; done", fine=True, show="a new full copy, to go back to any minute from now on", timeout=7200))
    carry_out(ui, f"Bring {db.name} back to {when_text(path)}?", plan, f"{db.name} is as it was at {when_text(path)}. The files of before are in {data}.before-{s}: delete that folder when everything works.",
              [f"ALL databases of {db.name} go back to that moment. What changed since then is gone from them.", "It is off meanwhile. The files of now are kept next to it."], level=2, name=db.service)


def engine_of_files(ui, w, target):
    found = databases.engines()
    if target:
        return next((e for e in found if e.service == ("postgresql" if "postgresql" in target else "mariadb")), None) or found[0]
    if not found:
        ui.say("There's no database server here yet. Type: install a database")
        raise databases.Stop
    some = [e for e in found if file_copies(ui, e)]
    return (some or found)[0] if len(some or found) == 1 else next(e for e in found if e.name == w.pick("Which database server", [e.name for e in found]))


@action("dbfiles.remove")
@guided("Delete copies of the files", "Which copy")
def files_remove(ui, w, target=None, **said):
    rows = [(p, k, s, db) for db in databases.engines() for p, k, s in file_copies(ui, db)]
    fulls = [r for r in rows if r[1] == "full"]
    path = w.pick("Which copy", [(r[0], f"{when_text(r[0])}   {r[3].name}, with the changes that belong to it") for r in fulls], given=target, empty="There is no copy of the files.")
    db = next(r[3] for r in fulls if r[0] == path)
    mine = [r for r in rows if r[3] is db][::-1]
    at = next(n for n, r in enumerate(mine) if r[0] == path)
    gone = [mine[at]] + [r for r in mine[at + 1:next((n for n in range(at + 1, len(mine)) if mine[n][1] == "full"), len(mine))]]
    carry_out(ui, f"Delete {system.many(len(gone), 'copy', 'copies')} from {when_text(path)} on?", [Run("rm -rf " + " ".join(q(r[0]) for r in gone))], f"{sum(r[2] for r in gone)} MB are free again.", ["This can't be undone."], undoable=False)


# ---------- back to any minute ----------

DAYS = 7


def time_dir(db):
    return f"{OWN}/time" if db.kind == "postgres" else f"{TIME}/{db.service}"


def time_on(ui, db):
    if db.kind == "mysql":
        return ask(ui, db, "SELECT @@log_bin;")[0][0] == "1" and os.path.exists(f"{UNITS}/jpp-dbtime.timer")
    return ask(ui, db, "SHOW archive_mode;")[0][0] == "on" and "jpp-postgresql" in ask(ui, db, "SHOW archive_command;")[0][0]


def set_aside(db, s):
    """Puts away the full copies and the changes of an older history, with their place empty again."""
    d = time_dir(db)
    new = f" && install -d -m 700 -o postgres -g postgres {d} {d}/wal" if db.kind == "postgres" else ""
    return Run(f"mv {d} {d}.before-{s}{new}", undo=f"rm -rf {d}; mv {d}.before-{s} {d}", show=f"put away what was saved to go back to a minute, in {d}.before-{s}")


def history(ui, db):
    """What tells one history of a PostgreSQL server from another."""
    return " ".join(ask(ui, db, "SELECT system_identifier, current_setting('server_version_num')::int / 10000 FROM pg_control_system();")[0])


def new_history(ui, db):
    """Did the server begin again, after an upgrade or RESET MASTER? Then its changes don't follow the full copies any more."""
    if db.kind == "mysql":
        ok, out = look(ui, "sh", "-c", f"ls -1 {time_dir(db)}/logs 2>/dev/null | grep -E '\\.[0-9]+$' | sort | tail -n 1", root=True)
        logs = ask(ui, db, "SHOW BINARY LOGS;")
        return bool(out.strip() and logs) and out.strip() > logs[-1][0]
    ok, out = look(ui, "sh", "-c", f"cat {time_dir(db)}/.server 2>/dev/null", root=True)
    return bool(ok and out.strip()) and out.strip() != history(ui, db)


def moments(ui, db):
    """The full copies that going back starts from: [(folder, time)], newest first."""
    ok, out = look(ui, "sh", "-c", f"ls -1d {time_dir(db)}/base-* 2>/dev/null", root=True)
    rows = [(p, time.mktime(time.strptime(re.search(r"base-(\d{8}-\d{6})$", p).group(1), "%Y%m%d-%H%M%S"))) for p in out.split() if re.search(r"base-\d{8}-\d{6}$", p)]
    return sorted(rows, key=lambda r: -r[1])


@action("dbtime.setup")
@guided("Save every change, to go back to any minute", "Which database server", "Turn it off")
def time_setup(ui, w, target=None, **said):
    db = engine(ui, w, service=said.get("server"))
    if only_maria(ui, db):
        return
    on = time_on(ui, db)
    if on:
        if w.pick("Turn it off", [(False, "No, leave it on"), (True, "Yes, stop saving every change")]):
            stop = [sql(db, "ALTER SYSTEM SET archive_mode = off; ALTER SYSTEM RESET archive_command;"), dbserver.restart(db)] if db.kind == "postgres" else []
            other = [e for e in databases.engines() if e.service != db.service and system.is_active(e.service) == "active" and time_on(ui, e)]
            plan = stop + ([] if other else [Run("systemctl disable -q --now jpp-dbtime.timer"), Run(f"rm -f {UNITS}/jpp-dbtime.timer {UNITS}/jpp-dbtime.service && systemctl daemon-reload")])
            carry_out(ui, "Stop saving every change?", plan, "Changes aren't saved any more. What was saved stays.", undoable=False)
        else:
            time_state(ui)
        return
    service = f"# Made with j++.\n[Unit]\nDescription=Saves every change of the databases, to go back to any minute (made with j++)\n\n[Service]\nType=oneshot\nNice=10\nIOSchedulingClass=idle\nExecStart={SELF} --db-time\n"
    timer = "# Made with j++.\n[Unit]\nDescription=Saves the changes of the databases every hour\n\n[Timer]\nOnCalendar=hourly\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n"
    plan, lines = [], []
    if db.kind == "mysql":
        if ask(ui, db, "SELECT @@log_bin;")[0][0] != "1":
            plan += [Put(f"{dbserver.folder_of(db)}/99-jpp-binlog.cnf", "# Written by j++: every change is written down\n[mysqld]\nlog_bin = mysql-bin\nbinlog_format = ROW\nserver_id = 1\nexpire_logs_days = 8\n", "644"), dbserver.restart(db)]
            lines.append(dbserver.STOPS)
    else:
        plan += [Run(f"install -d -m 700 -o postgres -g postgres {OWN} {OWN}/time {OWN}/time/wal"),
                 sql(db, f"ALTER SYSTEM SET archive_mode = on; ALTER SYSTEM SET archive_command = 'gzip -c %p > {OWN}/time/wal/%f.gz.new && mv {OWN}/time/wal/%f.gz.new {OWN}/time/wal/%f.gz'; ALTER SYSTEM SET archive_timeout = '10min'; ALTER SYSTEM SET wal_level = {'logical' if ask(ui, db, 'SHOW wal_level;')[0][0] == 'logical' else 'replica'};".replace("wal_level = logical", "wal_level = 'logical'").replace("wal_level = replica", "wal_level = 'replica'"),
                     undo="ALTER SYSTEM SET archive_mode = off; ALTER SYSTEM RESET archive_command; ALTER SYSTEM RESET archive_timeout;"), dbserver.restart(db)]
        lines.append(dbserver.STOPS)
    plan += [Put(f"{UNITS}/jpp-dbtime.service", service, "644"), Put(f"{UNITS}/jpp-dbtime.timer", timer, "644"), Run("systemctl daemon-reload", undo="systemctl daemon-reload"), Run("systemctl enable -q --now jpp-dbtime.timer", undo="systemctl disable -q --now jpp-dbtime.timer"),
             Run(f"{SELF} --db-time", show="make the first full copy now", timeout=7200)]
    carry_out(ui, f"Save every change of {db.name}?", plan, f"From now on you can go back to any minute of the last {DAYS} days. Type: go back to a time",
              [f"A full copy each night, and every change after it, for {DAYS} days. In {time_dir(db)}.", *lines, "It is on the same disk. For safety, copy the backups to another server or the cloud too."])


def save_logs(ui, db):
    """The shell line that copies the logs with every change of MariaDB. When the data on the disk is encrypted, these are
    too, and nobody can read a copy of the file: then the server itself hands them out."""
    to = f"{time_dir(db)}/logs"
    fresh = f"{db.client} -e 'FLUSH BINARY LOGS' && "
    if [r[1] for r in ask(ui, db, "SHOW VARIABLES LIKE 'encrypt_binlog';")] != ["ON"]:
        return fresh + f"cp -pu $({db.client} -N -B -e 'SELECT @@log_bin_basename').[0-9]* {to}/"
    return (fresh + f"first=$({db.client} -N -B -e 'SHOW BINARY LOGS' | cut -f1 | awk -v f=\"$(cat {to}/.next 2>/dev/null)\" '$0 >= f' | head -n 1) && "
            f"(cd {to} && mariadb-binlog --no-defaults --read-from-remote-server --raw --to-last-log \"$first\" && chmod 600 *.[0-9]* && {db.client} -N -B -e 'SHOW BINARY LOGS' | cut -f1 | tail -n 1 > .next)")


def background(argv):
    """j++ --db-time: every hour. Saves the changes, and once a day a new full copy. Returns the exit code."""
    from .dblook import Quiet
    ui, worked = Quiet(), True
    for db in databases.engines():
        if system.is_active(db.service) != "active":
            continue
        try:
            if not (ask(ui, db, "SELECT @@log_bin;")[0][0] == "1" if db.kind == "mysql" else "jpp-postgresql" in ask(ui, db, "SHOW archive_command;")[0][0]):
                continue
            if new_history(ui, db):
                step = set_aside(db, stamp())
                subprocess.run(["bash", "-c", step.shell], check=True)
            for old in glob.glob(f"{time_dir(db)}.before-*"):
                if os.path.getmtime(old) < time.time() - DAYS * 86400:
                    subprocess.run(["rm", "-rf", "--", old])
            keep = moments(ui, db)
            base = f"{time_dir(db)}/base-{stamp()}"
            due = not keep or time.time() - keep[0][1] > 23 * 3600
            if db.kind == "mysql":
                names = " ".join(q(n) for n, _, _ in databases.databases(ui, db))
                save = (f"{db.dump} --system=users --insert-ignore | gzip > {base}.new/users.sql.gz && "
                        f"{db.dump} --single-transaction --routines --events --triggers --master-data=2 --databases {names} | gzip > {base}.new/all.sql.gz && ")
                line = f"set -o pipefail; umask 077; mkdir -p {time_dir(db)}/logs; " + (f"mkdir -p {base}.new && {save} mv {base}.new {base} && " if due and names else "") + save_logs(ui, db)
            else:
                line = "cd / && " + (f"runuser -u postgres -- pg_basebackup -D {base}.new -Ft -z -X fetch -c fast && mv {base}.new {base} && echo {q(history(ui, db))} > {time_dir(db)}/.server && " if due else "") + "runuser -u postgres -- psql -XAtqc 'SELECT pg_switch_wal()' >/dev/null"
            p = subprocess.run(["bash", "-c", line], capture_output=True, text=True)
            if p.returncode:
                print(f"{db.name}: {p.stderr.strip()[-500:]}")
                worked = False
                continue
            old = [m for m in moments(ui, db) if m[1] < time.time() - DAYS * 86400][1:] if due else []           # one older than the limit stays: the last days start from it
            for path, _ in old:
                subprocess.run(["rm", "-rf", path])
            if old:
                first = moments(ui, db)[-1][1]
                subprocess.run(["find", f"{time_dir(db)}/{'logs' if db.kind == 'mysql' else 'wal'}", "-type", "f", "!", "-newermt", f"@{int(first) - 3600}", "-delete"])
        except (databases.Stop, IndexError, ValueError, OSError, subprocess.CalledProcessError) as e:
            print(f"{db.name}: {ui.last_output or e}")
            worked = False
    return 0 if worked else 1


@action("dbtime.state")
def time_state(ui, target=None):
    rows = []
    for db in databases.engines():
        if system.is_active(db.service) != "active":
            continue
        if not time_on(ui, db):
            rows.append((db.name, "off", "To turn it on, type: save every change of the database"))
            continue
        some = moments(ui, db)
        size = look(ui, "du", "-sm", time_dir(db), root=True)[1].split() or ["?"]
        rows += [(db.name, "on", f"any minute since {time.strftime('%d %b %Y %H:%M', time.localtime(some[-1][1]))}" if some else "the first copy is on its way"), ("", "", f"{system.many(len(some), 'full copy', 'full copies')}, {size[0]} MB")]
        if db.kind == "postgres":
            f = ask(ui, db, "SELECT coalesce(last_archived_time::text, ''), coalesce(last_failed_time::text, ''), last_failed_time > coalesce(last_archived_time, 'epoch') FROM pg_stat_archiver;")[0]
            if len(f) > 2 and f[2] == "t":
                rows.append(("", "FAILS", f"The last change couldn't be saved ({f[1][:16]}). Is the disk full?"))
    st = system.show_unit("jpp-dbtime", "Result")
    if st.get("Result") not in ("success", None, ""):
        rows.append(("", "FAILED", "The last run didn't work: " + (look(ui, "journalctl", "-q", "-u", "jpp-dbtime", "-n", "2", "-o", "cat", "--no-pager", root=True)[1].strip()[-200:])))
    ui.page("Going back to any minute", table(rows) or "There's no database server here yet. Type: install a database")


def moment(text):
    """A time in words as seconds, or None: 14:30, yesterday 14:30, 2026-12-30 14:30, 2 hours ago."""
    t, now = " ".join(text.lower().replace(" at ", " ").split()), time.time()
    m = re.search(r"(\d+)\s*(minutes?|min|hours?|h|days?|d)\s*(?:ago|back)", t)
    if m:
        return now - int(m.group(1)) * {"m": 60, "h": 3600, "d": 86400}[m.group(2)[0]]
    c = re.search(r"\b(\d{1,2}):(\d\d)(?::(\d\d))?\b", t)
    if not c:
        return None
    clock = [int(c.group(1)), int(c.group(2)), int(c.group(3) or 0)]
    d = re.search(r"\b(\d{4})-(\d\d)-(\d\d)\b", t)
    if clock[0] > 23 or clock[1] > 59:
        return None
    if d:
        day = [int(x) for x in d.groups()]
    else:
        base = time.localtime(now - (86400 if "yesterday" in t else 0))
        day = [base.tm_year, base.tm_mon, base.tm_mday]
    try:
        at = time.mktime((*day, *clock, 0, 0, -1))
    except (ValueError, OverflowError):
        return None
    return at - 86400 if not d and "yesterday" not in t and "today" not in t and at > now else at


def only_maria(ui, db):
    if db.kind == "mysql" and db.service != "mariadb":
        ui.say("j++ can go back to any minute with MariaDB and PostgreSQL, not with MySQL yet. Backups work: type back up a database", bad=True)
        return True
    return False


SECOND = "/var/lib/mysql-jpptime"
# What the log says about users and rights may not fit the second server. That doesn't matter: only the data comes from there.
ABOUT_USERS = "1044|1045|1133|1141|1147|1227|1269|1396|1410|1524|1959|1960|1961"


def second_mariadb(ui, db, name, new, base, show, make):
    """The steps that bring a database back to a moment as a new one. A second MariaDB, that nobody can reach, gets the full
    copy and every change after it. It isn't done in the real one, because a change can name its database: DROP TABLE shop.x"""
    logs, client = f"{time_dir(db)}/logs", f"mariadb --no-defaults --socket={SECOND}/s --binary-mode --max-allowed-packet=1G"
    same = [r[0] for r in ask(ui, db, "SELECT CONCAT('--', REPLACE(LOWER(variable_name), '_', '-'), '=', variable_value) FROM information_schema.global_variables WHERE variable_name IN "
                                      "('SQL_MODE', 'CHARACTER_SET_SERVER', 'COLLATION_SERVER', 'LOWER_CASE_TABLE_NAMES', 'INNODB_PAGE_SIZE', 'EXPLICIT_DEFAULTS_FOR_TIMESTAMP', 'FILE_KEY_MANAGEMENT_FILENAME', 'FILE_KEY_MANAGEMENT_ENCRYPTION_ALGORITHM');")]
    if any(o.startswith("--file-key") for o in same):           # the data is encrypted, so it is here too
        same = ["--plugin-load-add=file_key_management", *same, "--innodb-encrypt-tables=ON", "--innodb-encrypt-log=ON", "--encrypt-tmp-files=ON"]
    same = " ".join(map(q, same))
    away = f"[ ! -s {SECOND}/pid ] || {{ p=$(cat {SECOND}/pid); kill $p; for i in $(seq 120); do kill -0 $p 2>/dev/null || break; sleep .5; done; }}; rm -rf --one-file-system {SECOND}"
    begin = (f"install -d -m 700 -o mysql -g mysql {SECOND} && mariadb-install-db --no-defaults --user=mysql --datadir={SECOND}/data --auth-root-authentication-method=socket --skip-test-db {same} > {SECOND}/log 2>&1 || {{ tail -n 5 {SECOND}/log; exit 1; }}; "
             f"cd / && setsid mariadbd --no-defaults --user=mysql --datadir={SECOND}/data --socket={SECOND}/s --pid-file={SECOND}/pid --log-error={SECOND}/err --skip-networking --skip-log-bin --event-scheduler=OFF --innodb-buffer-pool-size=256M --max-allowed-packet=1G {same} </dev/null >/dev/null 2>&1 & "
             f"for i in $(seq 240); do mariadb-admin --no-defaults --socket={SECOND}/s ping >/dev/null 2>&1 && exit 0; sleep .5; done; grep -i error {SECOND}/err | tail -n 5; exit 1")
    play = (f"set +o pipefail; line=$(zcat {base}/all.sql.gz | grep -m1 -a 'MASTER_LOG_FILE='); f=$(echo \"$line\" | sed \"s/.*MASTER_LOG_FILE='\\([^']*\\)'.*/\\1/\"); p=$(echo \"$line\" | sed 's/.*MASTER_LOG_POS=\\([0-9]*\\).*/\\1/'); "
            f"cd {logs} && [ -s \"$f\" ] || {{ echo \"The log $f is missing\"; exit 1; }}; "
            f"mariadb-binlog --no-defaults --start-position=\"$p\" --stop-datetime={q(show)} $(ls -1 | grep -E '\\.[0-9]+$' | sort | awk -v f=\"$f\" '$0 >= f') 2> {SECOND}/read | {client} --force > /dev/null 2> {SECOND}/play; "
            f"[ ${{PIPESTATUS[0]}} = 0 ] || {{ tail -n 5 {SECOND}/read; exit 1; }}; ! grep -a '^ERROR' {SECOND}/play | grep -avE '^ERROR ({ABOUT_USERS}) ' | head -n 5 | grep .")
    out = f"set -o pipefail; {client} -e {q('USE ' + db.ident(name))} 2>/dev/null || {{ echo {q(name + ' was not there at that moment.')}; exit 1; }}; {db.dump} --no-defaults --socket={SECOND}/s --max-allowed-packet=1G --single-transaction --routines --events --triggers {q(name)} | ({db.load_line(new)})"
    return [Run(save_logs(ui, db), show="save the last changes", timeout=3600), Run(away, show="take away what an earlier try left"), Run(begin, undo=away, show="a second MariaDB for a moment, that nobody can reach", timeout=300),
            Run(f"zcat {base}/users.sql.gz | {client} --force > /dev/null 2>&1", fine=True, show="the database users in it"), Run(f"set -o pipefail; zcat {base}/all.sql.gz | {client}", show=f"take the full copy of {when_text(base)}", timeout=36000),
            Run(play, show=f"play every change until {show}", timeout=36000), make, Run(out, show=f"copy {name} from there into {new}", timeout=36000), Run(away, show="take the second MariaDB away")]


@action("dbtime.restore")
@guided("Go back to a time", "Which database", "When", "Where to")
def time_restore(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    if only_maria(ui, db):
        return
    if not time_on(ui, db):
        ui.say(f"{db.name} doesn't save every change yet, so only backups can be restored: type restore a database. To be able to do it from now on, type: save every change of the database", bad=True)
        return
    name = databases.database(ui, w, db, said.get("database") or target)
    if new_history(ui, db):
        ui.say(f"{db.name} began again since the last full copy, after an upgrade or a reset of its log. The next full copy is made within the hour: from then on it works again.", bad=True)
        return
    some = moments(ui, db)
    if not some:
        ui.say("The first full copy isn't ready yet. Type: state of going back in time")
        return
    first, typed = some[-1][1], getattr(ui, "whole", "")

    def check(t):
        at = moment(t)
        return "Like 14:30, yesterday 14:30, or 2026-12-30 14:30" if at is None else "That is still to come." if at > time.time() else f"The oldest is {time.strftime('%Y-%m-%d %H:%M', time.localtime(first))}." if at < first else None
    given = typed if moment(typed) and re.search(r"\d", typed) else None
    at = moment(w.ask("When", f"To which moment? Since {time.strftime('%d %b %H:%M', time.localtime(first))}. Like 14:30, yesterday 14:30, or 10 minutes ago:", check=check, given=re.search(r"(?i)((?:yesterday|today|\d{4}-\d\d-\d\d)?\s*\d{1,2}:\d\d|\d+ (?:minutes?|hours?|days?) ago).*", given).group(1).strip() if given and re.search(r"(?i)(\d{1,2}:\d\d|ago)", given) else None))
    new = f"{name[:40]}_{time.strftime('%d%b_%H%M', time.localtime(at)).lower()}"
    names = [n for n, _, _ in databases.databases(ui, db)]
    place = w.pick("Where to", [("new", f"Into a new database called {new}, next to {name}. Then you pick what you need"), ("same", f"{name} itself goes back. What is in it now is saved first")])
    if new in names:
        ui.say(f"{new} is there already. Delete it first, or take another minute.", bad=True)
        return
    base = next(p for p, t in some if t <= at)
    size, room = sum(n for _, n, _ in databases.databases(ui, db)), shutil.disk_usage("/var/lib").free
    if room < size * 1.5 + (256 << 20):
        ui.say(f"There isn't enough room for it. All databases together have {system.gigabytes(size)}, and going back needs a second copy of them for a moment. Only {system.gigabytes(room)} are free. Type: what is filling the disk", bad=True)
        return
    show, s = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at)), stamp()
    make = sql(db, f"CREATE DATABASE {db.ident(new)}" + (" CHARACTER SET utf8mb4;" if db.kind == "mysql" else ";"), undo=f"DROP DATABASE IF EXISTS {db.ident(new)};")
    if db.kind == "mysql":
        plan = second_mariadb(ui, db, name, new, base, show, make)
    else:
        ver = os.path.dirname(dbserver.folder_of(db)).split("/")[3]
        port = next(p for p in range(5480, 5580) if str(p) not in look(ui, "sh", "-c", "ss -Hltn | awk '{print $4}' | sed 's/.*://'")[1].split())
        same = {r[0]: r[1] for r in ask(ui, db, "SELECT name, setting FROM pg_settings WHERE name IN ('max_connections','max_worker_processes','max_wal_senders','max_prepared_transactions','max_locks_per_transaction');")}
        data, conf = f"/var/lib/postgresql/{ver}/jpptime", f"/etc/postgresql/{ver}/jpptime/postgresql.conf"
        text = "\n# j++: going back in time\n" + "".join(f"{k} = {v}\n" for k, v in same.items()) + f"shared_buffers = 64MB\narchive_mode = off\nlisten_addresses = ''\nrestore_command = 'gunzip -c {OWN}/time/wal/%f.gz > %p'\nrecovery_target_time = '{show}'\nrecovery_target_action = 'promote'\n"
        plan = [Run("cd / && runuser -u postgres -- psql -XAtqc 'SELECT txid_current()' -c 'SELECT pg_switch_wal()' >/dev/null; for i in $(seq 30); do n=$(runuser -u postgres -- psql -XAtqc \"SELECT count(*) FROM pg_ls_archive_statusdir() WHERE name LIKE '%.ready'\"); [ \"$n\" = 0 ] && break; sleep 1; done", show="save the last changes", timeout=60),
                Run(f"pg_dropcluster --stop {ver} jpptime", fine=True, show="take away what an earlier try left"), Run(f"pg_createcluster {ver} jpptime -p {port} >/dev/null", undo=f"pg_dropcluster --stop {ver} jpptime", show=f"a second PostgreSQL for a moment, at port {port}"),
                Run(f"cd {data} && find . -mindepth 1 -delete && tar xzf {base}/base.tar.gz && {{ [ ! -e {base}/pg_wal.tar.gz ] || tar xzf {base}/pg_wal.tar.gz -C pg_wal; }} && rm -f postmaster.pid postgresql.auto.conf && touch postgresql.auto.conf recovery.signal && chown -R postgres:postgres {data} && chmod 700 {data}", show=f"take the full copy of {when_text(base)}", timeout=7200),
                Run(f"printf %s {q(text)} >> {conf}", show=f"every change until {show}"), Run(f"pg_ctlcluster {ver} jpptime start; for i in $(seq 7200); do [ \"$(cd / && runuser -u postgres -- psql -p {port} -XAtc 'SELECT pg_is_in_recovery()' 2>/dev/null)\" = f ] && exit 0; pg_lsclusters -h | grep -q 'jpptime.*down' && break; sleep 1; done; tail -n 12 /var/log/postgresql/postgresql-{ver}-jpptime.log; exit 1", show="play the changes", timeout=7300),
                make, Run(f"set -o pipefail; cd / && runuser -u postgres -- pg_dump -p {port} {q(name)} | ({db.load_line(new)})", timeout=7200, show=f"copy {name} from there into {new}"), Run(f"pg_dropcluster --stop {ver} jpptime", show="take the second PostgreSQL away")]
    if place == "same":
        safe = f"{BACKUPS}/{name}-before-restore-{s}.sql.gz"
        plan += [*databases.dump_steps(db, name, safe), Run(f"set -o pipefail; {db.empty_line(name)} && ({db.dump_line(new)}) | ({db.load_line(name)})", undo=databases.fill(db, name, safe), show=f"put it into {name}", timeout=7200), sql(db, f"DROP DATABASE {db.ident(new)};")]
    carry_out(ui, f"Bring {name} back to {show}?", plan, f"{name} is as it was at {show}." if place == "same" else f"{new} has everything of {name} as it was at {show}. To pick from it, type: open database {name if db.kind == 'mysql' else new}",
              [f"A second {db.name} runs for a moment, with a copy of all databases. Needs about {system.gigabytes(size)} of room."] + ([f"What changed in {name} after {show} is taken out of it. It is saved first."] if place == "same" else [f"{name} itself stays as it is."] + ([f"Inside {name} you can then type, for example: INSERT INTO customers SELECT * FROM {new}.customers WHERE id = 7;"] if db.kind == "mysql" else [])), level=2 if place == "same" else 1, name=name, undoable=True)


# ---------- one table out of a backup ----------

@action("dbbackup.table")
@guided("Take one table out of a backup", "Which backup", "Which table", "How")
def one_table(ui, w, target=None, **said):
    """Writes one table of a backup into a file. Putting it into the database is done inside, with SQL."""
    path = databases.one_backup(ui, w, target if target and "/" in target else said.get("path"), said.get("database"))[0]
    kind = databases.made_by(ui, path) or "mysql"
    db = engine(ui, w, (kind,))
    ok, out = look(ui, "bash", "-c", f"zcat {q(path)} | grep -aE '^CREATE TABLE'", root=True, timeout=600)
    names = [m.replace("public.", "", 1) for m in re.findall(r"(?m)^CREATE TABLE (?:IF NOT EXISTS )?[`\"]?([\w.$-]+)", out)]
    name = w.pick("Which table", names, given=said.get("table"), empty="There are no tables in that backup.")
    way = w.pick("How", [("old", f"As a second table, {name.split('.')[-1]}_old, to pick rows from"), ("same", f"As {name}, to put in the place of the one that is there")])
    short, tmp = name.split(".")[-1], f"jpp_tmp_{int(time.time())}"
    to = f"{BACKUPS}/tables/{short}-{stamp()}.sql"
    t = db.ident(name) if db.kind == "mysql" else ".".join(db.ident(x) for x in name.split("."))
    row = (short + "_old", 0, 0, f"public.{db.ident(short + '_old')}") if way == "old" else (name, 0, 0, t)
    plan = [Run(f"install -d -m 755 {BACKUPS}/tables"), sql(db, f"CREATE DATABASE {db.ident(tmp)};", undo=f"DROP DATABASE IF EXISTS {db.ident(tmp)};", show="a database for a moment"), Run(f"set -o pipefail; zcat {q(path)} | ({db.load_line(tmp)})", timeout=7200, show=f"read {path}")]
    if way == "old":
        plan.append(sql(db, f"CREATE TABLE {db.ident(short + '_old')} AS {'SELECT * FROM' if db.kind == 'mysql' else 'TABLE'} {t};", database=tmp, show=f"only the table {name}"))
    plan += [Run(f"set -o pipefail; ({databases.table_dump(db, tmp, row)}) > {q(to)} && chown {system.me()}: {q(to)}", undo=f"rm -f {q(to)}", show=f"write it to {to}", timeout=7200), sql(db, f"DROP DATABASE {db.ident(tmp)};")]
    into = databases.database_of(path)
    word = "source" if db.kind == "mysql" else "\\i"
    if carry_out(ui, f"Take {name} out of the backup?", plan, f"The table is in {to}.", ["Your databases stay as they are. The table goes into a file."], undoable=False):
        ui.page("What to do with it", f"The table {name} of {when_text(path)} is in this file:\n\n    {to}\n\nTo put it into the database {into}, open that database (type: open database {into}), and there type:\n\n    {word} {to}\n\n"
                + (f"It becomes a second table, {short}_old. Then take the rows you miss, for example:\n\n    INSERT INTO {short} SELECT * FROM {short}_old WHERE id = 7;\n\nWhen you are done: DROP TABLE {short}_old;" if way == "old" else f"The table {name} there is replaced by the one of the backup, with all its rows."))


# ---------- a running backup, its time ----------

@action("backup.stop")
def stop_backup(ui, target=None):
    """Backups that run right now, to stop one."""
    ok, out = look(ui, "systemctl", "list-units", "--plain", "--no-legend", "--state=activating,active,reloading", "jpp-backup-*.service", "jpp-dbtime.service", "jpp-dbcloud.service", "jpp-vault-*.service", "jpp-encrypted-*.service", "jpp-whole*.service")
    rows = [(ln.split()[0], "unit", ln.split()[0].removeprefix("jpp-").removesuffix(".service").replace("backup-", "the backup ").replace("dbtime", "saving the changes").replace("dbcloud", "copying to the cloud")) for ln in out.splitlines() if ln.split()]
    ok, out = look(ui, "ps", "-eo", "pid=,etimes=,args=")
    for ln in out.splitlines():
        m = re.match(r"\s*(\d+)\s+(\d+)\s+((?:/usr/bin/)?(?:/usr/lib/postgresql/\d+/bin/)?(mariadb-dump|mysqldump|pg_dump|pg_dumpall|pg_basebackup|mariadb-backup|xtrabackup|mongodump)\b.*)", ln)
        if m and not rows:
            rows.append((m.group(1), "process", f"{m.group(4)}, for {int(m.group(2))} seconds   {m.group(3)[:90]}"))
    if not rows:
        ui.say("No backup is running right now.")
        return
    i = 0 if len(rows) == 1 else ui.choose("Which one shall stop?", [r[2] for r in rows])
    if i is None:
        return
    what, kind, text = rows[i]
    carry_out(ui, f"Stop {text.split('   ')[0]}?", [Run(f"systemctl stop {what}" if kind == "unit" else f"kill {what}")], "It is stopped.", ["What it wrote so far is not complete and is thrown away with the next backup. Earlier backups stay."], undoable=False)


@action("backup.time")
@guided("Change the time of a backup", "Which backup", "How often", "Time")
def change_time(ui, w, target=None, **said):
    from . import backup
    s = backup.pick(ui, w, target if target in [x["name"] for x in backup.sets()] else None, "Which backup")
    name = s["name"]
    typed = getattr(ui, "whole", "").lower()
    clock = re.search(r"\b(?:to|at)\s+(\d{1,2}(?::\d\d)?\s*(?:am|pm)?)\b", typed)
    at = said.get("time") or said.get("text") or (clock.group(1) if clock else "")
    when = jobs.ask_when(w, "week" if "week" in typed else "month" if "month" in typed else None, at=(re.search(r"\d\d:\d\d", s.get("words", "")) or re.match("", "")).group() or "03:00", said_at=jobs.clock(at) if at else None)
    timer = read(ui, f"{UNITS}/jpp-backup-{name}.timer") or ""
    timer = re.sub(r"(?m)^OnCalendar=.*$", f"OnCalendar={when.calendar}", re.sub(r"(?m)^# When: .*$", f"# When: {when.words}", timer))
    again = f"systemctl daemon-reload; systemctl restart jpp-backup-{name}.timer"
    carry_out(ui, f"Run the backup {name} {when.words}?", [Put(f"{backup.SETS}/{name}.json", json.dumps(dict(s, words=when.words, calendar=when.calendar), indent=2) + "\n", "644"), Put(f"{UNITS}/jpp-backup-{name}.timer", timer, "644"), Run(again, undo=again)],
              f"The backup {name} runs {when.words} now.", [f"Until now it ran {s.get('words', '')}."])


# ---------- into the cloud ----------

@action("db.cloud")
@guided("Copy the database backups into the cloud", "Which storage", "Folder", "How often")
def cloud(ui, w, target=None, **said):
    from . import sync
    if os.path.exists(f"{UNITS}/jpp-dbcloud.timer") and w.pick("What now", [("change", "Change it"), ("off", "Stop copying to the cloud")]) == "off":
        carry_out(ui, "Stop copying the database backups into the cloud?", [Run("systemctl disable -q --now jpp-dbcloud.timer", undo="systemctl enable -q --now jpp-dbcloud.timer"), Run(f"mv {UNITS}/jpp-dbcloud.timer /etc/jpp/", undo=f"mv /etc/jpp/jpp-dbcloud.timer {UNITS}/"), Run("systemctl daemon-reload", undo="systemctl daemon-reload")], "They stay on this server only. What is in the cloud stays there.")
        return
    store = sync.pick_store(ui, w, target)
    kind = dict(sync.stores(ui)).get(store, "")
    folder = w.ask("Folder", "Which bucket and folder?" if re.search(r"(?i)s3|b2|azure|google cloud", kind) else "Which folder there?", "backups/databases", check=lambda t: None if re.fullmatch(r"[\w./ -]+", t) else "Letters, numbers, - and / only.")
    when = jobs.ask_when(w, "day", at="05:00")
    keep = f"{BACKUPS} {backup_sets()}".split()
    goal = f"{store}:{folder.strip('/')}/{os.uname().nodename}"
    lines = " && ".join(f"{sync.CLOUD} copy {k} {q(goal + '/' + os.path.basename(k))} --exclude 'time/**' --exclude 'files/**' --exclude 'tables/**' --exclude '*.partial/**' --include '*.gz' --stats-one-line --stats 0" for k in keep).replace("--exclude 'time/**' --exclude 'files/**' --exclude 'tables/**' --exclude '*.partial/**' --include '*.gz'", "--filter '- time/**' --filter '- files/**' --filter '- tables/**' --filter '- *.partial/**' --filter '+ *.gz' --filter '- *'")
    script = f"{jobs.HOME}/../database-cloud.sh".replace("/jobs/..", "")
    service = f"# Made with j++.\n[Unit]\nDescription=Copies the database backups into the cloud (made with j++)\nAfter=network-online.target\nWants=network-online.target\n\n[Service]\nType=oneshot\nNice=10\nExecStart=/bin/bash {script}\n"
    timer = f"# Made with j++.\n# When: {when.words}\n[Unit]\nDescription=Copies the database backups into the cloud\n\n[Timer]\nOnCalendar={when.calendar}\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n"
    if carry_out(ui, f"Copy the database backups to {store}, {when.words}?", [Put(script, f"#!/bin/bash\n# Made with j++: the database backups go into the cloud\n{lines}\n", "700"), Put(f"{UNITS}/jpp-dbcloud.service", service, "644"), Put(f"{UNITS}/jpp-dbcloud.timer", timer, "644"), Run("systemctl daemon-reload", undo="systemctl daemon-reload"),
                                                                                 Run("systemctl enable -q --now jpp-dbcloud.timer", undo="systemctl disable -q --now jpp-dbcloud.timer")], f"The database backups go to {goal}, {when.words}.",
                 ["Only what isn't there yet is copied. What you delete here stays there.", "They are packed, but not locked with a password. For that, type: make an encrypted backup"]):
        if ui.choose("Copy them now?", ["Yes, now", "No, wait for the first time"]) == 0:
            carry_out(ui, "Copy the database backups now", [Run("systemctl start jpp-dbcloud.service || { journalctl -q -u jpp-dbcloud -n 8 -o cat --no-pager; exit 1; }", show="systemctl start jpp-dbcloud", timeout=36000)], f"The backups are in {goal}.", undoable=False)


def backup_sets():
    """The folders of backup jobs that have databases in them."""
    from . import backup
    return " ".join(f"{s['to']}/{s['name']}" for s in backup.sets() if s.get("databases"))


# ---------- a database as a whole ----------

@action("db.empty")
@guided("Empty a whole database", "Which database")
def empty(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    name = databases.database(ui, w, db, said.get("database") or target)
    rows = databases.tables_of(ui, db, name)
    safe = f"{BACKUPS}/{name}-before-empty-{stamp()}.sql.gz"
    carry_out(ui, f"Empty the whole database {name}?", databases.dump_steps(db, name, safe) + [Run(db.empty_line(name), undo=databases.fill(db, name, safe), timeout=3600, show=f"take everything out of {name}")], f"{name} is empty. The database itself and who may use it stay. The last backup is in {safe}.",
              [f"{system.many(len(rows), 'table')} with all rows, views and procedures go. Programs that use {name} stop working.", f"A backup is made first: {safe}"], level=2, name=name)


@action("db.rename")
@guided("Rename a database", "Which database", "New name")
def rename(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    name = databases.database(ui, w, db, said.get("database") or target)
    names = [r[0] for r in databases.databases(ui, db)]
    new = w.ask("New name", f"The new name of {name}:", given=said.get("name"), check=lambda t: is_database(t) or (f"{t} is already there." if t in names else None))
    a, b = db.ident(name), db.ident(new)
    if db.kind == "postgres":
        plan = [sql(db, f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = {lit(name)};", show=f"end the connections to {name}"), sql(db, f"ALTER DATABASE {a} RENAME TO {b};", undo=f"ALTER DATABASE {b} RENAME TO {a};")]
    else:
        safe = f"{BACKUPS}/{name}-before-rename-{stamp()}.sql.gz"
        rights = [f"GRANT {what} ON {b}.* TO {who};" for who, what in ask(ui, db, f"SELECT grantee, GROUP_CONCAT(privilege_type SEPARATOR ', ') FROM information_schema.schema_privileges WHERE REPLACE(table_schema, '\\\\', '') = {lit(name)} GROUP BY 1;")]
        make = databases.making(ui, db, name)
        plan = databases.dump_steps(db, name, safe) + [sql(db, make[0].replace(f"`{name}`", b, 1), undo=f"DROP DATABASE IF EXISTS {b};"), Run(f"set -o pipefail; zcat {q(safe)} | ({db.load_line(new)})", timeout=7200)]
        plan += [sql(db, " ".join(rights), show=f"the same users may use {new}")] if rights else []
        gone = sql(db, f"DROP DATABASE {a};")
        gone.undo = [databases.in_shell(db, x) for x in make] + [f"set -o pipefail; zcat {q(safe)} | ({db.load_line(name)})"]
        plan.append(gone)
    carry_out(ui, f"Rename the database {name} to {new}?", plan, f"The database is called {new} now.", ["Programs that use it must know the new name too. Until then they don't work.", "To change it in the settings of websites, type: change the database address of the website"])


@action("db.createas")
@guided("Create a database with another character set", "Name", "Character set", "Sorted", "Whose is it")
def create_as(ui, w, target=None, **said):
    db = engine(ui, w)
    typed = getattr(ui, "whole", "").lower()
    names = [r[0] for r in databases.databases(ui, db)]
    name = w.ask("Name", "Name of the new database:", given=said.get("database") or (None if said.get("dbuser") else target), check=lambda t: is_database(t) or (f"{t} is already there." if t in names else None))
    if db.kind == "mysql":
        rows = ask(ui, db, "SELECT character_set_name, description FROM information_schema.character_sets ORDER BY FIELD(character_set_name, 'utf8mb4', 'latin1', 'utf8mb3') = 0, FIELD(character_set_name, 'utf8mb4', 'latin1', 'utf8mb3'), 1;")
        letters = w.pick("Character set", [(a, f"{a}   {b}") for a, b in rows], given=next((a for a, _ in rows if re.search(rf"\b{a}\b", typed)), None))
        ways = [r[0] for r in ask(ui, db, f"SELECT DISTINCT IF(collation_name LIKE 'uca1400%', CONCAT({lit(letters)}, '_', collation_name), collation_name) FROM information_schema.collation_character_set_applicability WHERE character_set_name = {lit(letters)} ORDER BY collation_name NOT LIKE '%unicode_ci', collation_name NOT LIKE '%general_ci', collation_name NOT LIKE '%\\_bin', 1 LIMIT 80;")]
        way = w.pick("Sorted", ways, given=next((x for x in ways if x.lower() in typed), None), hint="_ci doesn't tell small and big letters apart, _bin does")
        text = f"CREATE DATABASE {db.ident(name)} CHARACTER SET {letters} COLLATE {way};"
    else:
        letters = w.pick("Character set", [("UTF8", "UTF8   every language"), ("LATIN1", "LATIN1   Western Europe"), ("SQL_ASCII", "SQL_ASCII   no check at all")])
        ways = ["C", *sorted({ln.strip() for ln in look(ui, "locale", "-a")[1].splitlines() if ln.strip() not in ("C", "POSIX", "")})]
        way = w.pick("Sorted", ways, hint="C is the quickest. Others sort as in that language") if letters == "UTF8" else "C"
        text = f"CREATE DATABASE {db.ident(name)} ENCODING '{letters}' LC_COLLATE '{way}' LC_CTYPE '{way}' TEMPLATE template0;"
    people = sorted({u for u, _, _ in databases.users(ui, db)})
    whose = ""
    if people or said.get("dbuser"):
        whose = w.pick("Whose is it", [("", "Nobody's   only the administrator may use it")] + [(p, p) for p in people], given=said.get("dbuser"))
    plan = [sql(db, text, undo=f"DROP DATABASE {db.ident(name)};")]
    if whose and db.kind == "postgres":
        plan[0] = sql(db, text.replace(" ENCODING", f" OWNER {db.ident(whose)} ENCODING", 1), undo=f"DROP DATABASE {db.ident(name)};")
    elif whose:                             # MariaDB knows no owner: the user gets every right in it
        plan += databases.give_steps(db, whose, name, "all", databases.account(ui, db, whose))
    carry_out(ui, f"Create the database {name}{f' for {whose}' if whose else ''}?", plan, f"The database {name} is ready. " + (f"{whose} may do everything in it." if whose else "Next: add a database user"))


# ---------- jobs that run by themselves ----------

def by_itself(ui, name, title, script, when, done, lines=()):
    """A job of the server that runs this as admin. It shows up under "Jobs", to change its time or remove it."""
    service, timer = jobs.units(name, when, "root", f"/bin/bash {jobs.HOME}/{name}.sh")
    return carry_out(ui, title, [Run(f"install -d -m 755 {jobs.HOME}"), Put(f"{jobs.HOME}/{name}.sh", f"#!/bin/bash\n# The job {name}, made with j++.\nset -e -o pipefail\n{script}\n", "700"), Put(f"{UNITS}/jpp-job-{name}.service", service, "644"), Put(f"{UNITS}/jpp-job-{name}.timer", timer, "644"), jobs.RELOAD,
                                 Run(f"systemctl enable -q --now jpp-job-{name}.timer", undo=f"systemctl disable -q --now jpp-job-{name}.timer")], done, [*lines, "To see it, change its time or stop it, type: show jobs"])


@action("db.weekly")
@guided("Tidy up the databases by itself", "Which database server", "How often", "Day", "Time")
def weekly(ui, w, target=None, **said):
    db = engine(ui, w)
    typed = getattr(ui, "typed", "").lower()
    when = jobs.ask_when(w, "day" if re.search(r"every (night|day)", typed) else "month" if "month" in typed else "week")
    script = "mariadb-check --all-databases --optimize --silent || true\nmariadb-check --all-databases --analyze --silent" if db.kind == "mysql" else "cd / && runuser -u postgres -- vacuumdb --all --analyze --quiet"
    by_itself(ui, f"tidy-{db.service}", f"Tidy up {db.name} {when.words}?", script, when, f"{db.name} is tidied up {when.words}.", ["Free room inside the tables is given back, and the numbers for quick answers are made new. No row changes.", *(["Tables are locked for a moment each. Take a time when nobody works."] if db.kind == "mysql" else [])])


@action("db.copynightly")
@guided("Copy a database over another one, every night", "Which database", "Over which one", "How often", "Time")
def copy_nightly(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database"), service=said.get("server"))
    name = databases.database(ui, w, db, said.get("database") or target)
    new = w.ask("Over which one", "The name of the copy. Everything in it is replaced each time:", f"{name}_test", given=said.get("name"), check=lambda t: is_database(t) or ("That is the same one." if t == name else None))
    when = jobs.ask_when(w, "day" if re.search(r"every (night|day)", getattr(ui, "typed", "").lower()) else None)
    there_ = new in [r[0] for r in databases.databases(ui, db)]
    make = f"echo {q('CREATE DATABASE IF NOT EXISTS ' + db.ident(new) + ';')} | {db.client}" if db.kind == "mysql" else f"(cd / && runuser -u postgres -- psql -XAtc \"SELECT 1 FROM pg_database WHERE datname = '{new}'\" | grep -q 1 || runuser -u postgres -- createdb {new})"
    script = f"f=$(mktemp /var/tmp/jpp-XXXXXX.sql.gz); trap 'rm -f \"$f\"' EXIT\n{make}\n({db.dump_line(name)}) | gzip > \"$f\"\n{db.empty_line(new)}\nzcat \"$f\" | ({db.load_line(new)}) >/dev/null"
    by_itself(ui, f"copy-{re.sub('[^a-zA-Z0-9-]', '-', name + '-to-' + new)}", f"Copy {name} over {new}, {when.words}?", script, when, f"{new} becomes a fresh copy of {name} {when.words}.", [f"Everything in {new} is replaced each time" + (". It is there already: what is in it now goes with the first run!" if there_ else ". It is made the first time."), f"{name} itself is only read."])


@action("db.importnightly")
@guided("Import a file by itself", "File", "Which database", "How often", "Time")
def import_nightly(ui, w, target=None, **said):
    path = os.path.expanduser(w.ask("File", "Path of the .sql or .sql.gz file. It may be a new one each time:", given=said.get("path"), check=lambda t: there(t) and None or (None if t.startswith(("/", "~")) else "Give the whole path, starting with /")))
    db = engine(ui, w, service=said.get("server"))
    name = databases.database(ui, w, db, said.get("database") or target)
    when = jobs.ask_when(w, "day" if re.search(r"every (night|day)", getattr(ui, "typed", "").lower()) else None)
    keep = f"{BACKUPS}/{name}-before-import-$(date +%Y%m%d-%H%M%S).sql.gz"
    mark = f"/var/lib/jpp/databases/imported-{re.sub('[^a-zA-Z0-9]', '-', path)}"
    script = f"f={q(path)}; mark={q(mark)}\n[ -s \"$f\" ] || {{ echo \"$f isn't there\"; exit 1; }}\n[ ! -e \"$mark\" ] || [ \"$f\" -nt \"$mark\" ] || {{ echo 'nothing new'; exit 0; }}\ninstall -d -m 700 {BACKUPS} /var/lib/jpp/databases\numask 077\n({db.dump_line(name)}) | gzip > {keep}\ncase \"$f\" in *.gz) zcat \"$f\";; *) cat \"$f\";; esac | ({db.load_line(name)}) >/dev/null\ntouch -r \"$f\" \"$mark\"\nls -1t {BACKUPS}/{name}-before-import-*.sql.gz | tail -n +8 | xargs -r rm -f"
    by_itself(ui, f"import-{re.sub('[^a-zA-Z0-9-]', '-', name)}", f"Import {os.path.basename(path)} into {name}, {when.words}?", script, when, f"{path} is imported into {name} {when.words}, when there is a new one.", ["Each time a backup is made first. The last 7 of them are kept.", "When the file didn't change since the last time, nothing happens."])


# ---------- Redis ----------

@action("redis.restore")
@guided("Restore Redis from a backup", "Which backup")
def redis_restore(ui, w, target=None, **said):
    from .dbopen import redis_cmd
    if not system.unit_exists("redis-server"):
        ui.say("Redis isn't installed here. Type: install redis")
        return
    ok, out = look(ui, "sh", "-c", f"find {BACKUPS} /var/backups/jpp -name '*.rdb*' -size +0 -printf '%T@ %s %p\\n' 2>/dev/null | sort -rn | awk '!x[$3]++'", root=True)
    rows = [ln.split(" ", 2) for ln in out.splitlines() if ln.count(" ") >= 2]
    path = w.pick("Which backup", [(p, f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(float(t)))}   {system.gigabytes(int(s))}   {os.path.basename(p)}") for t, s, p in rows], given=said.get("path") or target, empty="There is no backup of Redis yet. Type: back up redis")
    base = " ".join(map(q, redis_cmd(ui)))
    ok, out = look(ui, "sh", "-c", f"{base} config get dir | tail -1; {base} config get dbfilename | tail -1; {base} config get appendonly | tail -1; {base} dbsize", root=True)
    got = out.splitlines() + ["", "", "", "?"]
    data, aof = f"{got[0] or '/var/lib/redis'}/{got[1] or 'dump.rdb'}", got[2] == "yes"
    safe = f"{BACKUPS}/redis-before-restore-{stamp()}.rdb"
    cat = "zcat" if path.endswith(".gz") else "cat"
    # with AOF on, Redis reads that file and not the dump. So it starts once without it, and AOF is turned on again while it runs
    start = "systemctl start redis-server" + (f" && sleep 1 && {base} config set appendonly yes && for i in $(seq 60); do {base} info persistence | grep -q 'aof_rewrite_in_progress:1' || break; sleep 1; done; sed -i '/^appendonly no # jpp$/d' {dbserver.RCONF}" if aof else "")
    off = [Run(f"echo 'appendonly no # jpp' >> {dbserver.RCONF}", undo=f"sed -i '/^appendonly no # jpp$/d' {dbserver.RCONF}", show="read the dump, not the AOF"), Run(f"mv {got[0]}/appendonlydir {got[0]}/appendonlydir.before-{stamp()}", fine=True)] if aof else []
    plan = [Run(f"install -d -m 700 {BACKUPS} && {base} save >/dev/null && cp {data} {safe}", show=f"save what is in Redis now: {safe}"), Run("systemctl stop redis-server", undo="systemctl start redis-server"), *off,
            Run(f"{cat} {q(path)} > {data} && chown redis:redis {data} && chmod 660 {data}", undo=f"systemctl stop redis-server; cp {safe} {data}; chown redis:redis {data}", show=f"cp {path} {data}"), Run(start, timeout=200)]
    if carry_out(ui, "Put this backup into Redis?", plan, "Redis is as it was in the backup.", [f"All keys that are in Redis now ({got[3]}) are replaced. They are saved first."], level=2, name="redis"):
        n = look(ui, "sh", "-c", f"{base} dbsize", root=True)[1].strip()
        ui.say(f"Redis is as it was in the backup, with {n} keys." + (" Type undo to take it back." if not aof else ""))


@action("redis.backup")
def redis_backup(ui, target=None):
    from .dbopen import redis_cmd
    if not system.unit_exists("redis-server"):
        ui.say("Redis isn't installed here. Type: install redis")
        return
    path = f"{BACKUPS}/redis-{stamp()}.rdb"
    base = " ".join(map(q, redis_cmd(ui)))
    carry_out(ui, "Back up Redis", [Run(f"install -d -m 700 {BACKUPS}"), Run(f"umask 077; {base} --rdb {path} >/dev/null 2>&1 && [ -s {path} ]", undo=f"rm -f {path}", show=f"redis-cli --rdb {path}", timeout=1800)], f"Redis is backed up in {path}.", ask=False)
