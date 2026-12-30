"""Databases: MariaDB, MySQL and PostgreSQL, and starting and watching Redis.

j++ talks to the database as the machine's own admin, so no database password is needed or kept.
SQL always goes in through standard input, so passwords never show up on a command line.
"""
import glob
import os
import re
import time

from . import query, system
from .steps import (Put, Run, Stop, action, carry_out, guided, is_database, is_number, lines_of, look, need, q, read, table,
                    there)
from .things import Thing

KEEP = "/var/lib/jpp/databases"
BACKUPS = "/var/backups/jpp/databases"
SERVICES = {"mariadb": "MariaDB", "mysql": "MySQL", "postgresql": "PostgreSQL", "redis-server": "Redis"}
SYSTEM = {"mysql", "information_schema", "performance_schema", "sys", "postgres", "template0", "template1"}


def lit(text):
    """A text inside SQL."""
    return "'" + text.replace("\\", "\\\\").replace("'", "''") + "'"


class MySql:
    kind = "mysql"

    def __init__(self, service):
        self.service, self.name = service, SERVICES[service]
        self.client = "mariadb" if system.have("mariadb") else "mysql"
        self.dump = "mariadb-dump" if system.have("mariadb-dump") else "mysqldump"

    def cmd(self, database=None):
        return [self.client, "-N", "-B"] + ([database] if database else [])

    def ident(self, name):
        return "`" + name.replace("`", "") + "`"

    def dump_line(self, name):
        return f"{self.dump} --single-transaction --routines --events {q(name)}"

    def load_line(self, name):
        return f"{self.client} {q(name)}"

    def empty_line(self, name):
        """Take everything out of a database. The database itself and who may use it stay."""
        what = [("tables", "table_schema", "table_name", "IF(table_type = 'VIEW', 'VIEW', 'TABLE')"),
                ("routines", "routine_schema", "routine_name", "routine_type"), ("events", "event_schema", "event_name", "'EVENT'")]
        find = " UNION ALL ".join(f"SELECT CONCAT('DROP ', {kind}, ' IF EXISTS `', REPLACE({col}, '`', '``'), '`;') FROM information_schema.{t} WHERE {db} = '{name}'"
                                  for t, db, col, kind in what)
        return f"({{ echo 'SET FOREIGN_KEY_CHECKS=0;'; {self.client} -N -B --raw -e {q(find)}; }} | {self.client} {q(name)})"

    def shell(self, name=None):
        return self.client + (f" {q(name)}" if name else "")


# What belongs to an extension stays: it isn't the person's own.
PG_EMPTY = """SET client_min_messages = warning;
DO $$ DECLARE todo text[]; line text; BEGIN
SELECT array_agg(x) INTO todo FROM (
  SELECT format('DROP SCHEMA IF EXISTS %I CASCADE', nspname) x FROM pg_namespace n WHERE nspname NOT LIKE 'pg\\_%' AND nspname NOT IN ('information_schema', 'public')
    AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = n.oid AND d.deptype = 'e')
  UNION ALL SELECT format('DROP %s IF EXISTS public.%I CASCADE', CASE relkind WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW' WHEN 'S' THEN 'SEQUENCE' WHEN 'f' THEN 'FOREIGN TABLE' ELSE 'TABLE' END, relname)
    FROM pg_class c WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p', 'v', 'm', 'S', 'f') AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = c.oid AND d.deptype = 'e')
  UNION ALL SELECT format('DROP ROUTINE IF EXISTS public.%I(%s) CASCADE', proname, pg_get_function_identity_arguments(p.oid))
    FROM pg_proc p WHERE pronamespace = 'public'::regnamespace AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')
  UNION ALL SELECT format('DROP TYPE IF EXISTS public.%I CASCADE', typname)
    FROM pg_type t WHERE typnamespace = 'public'::regnamespace AND (typtype IN ('e', 'd', 'r') OR typtype = 'c' AND (SELECT relkind FROM pg_class WHERE oid = typrelid) = 'c')
      AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = t.oid AND d.deptype = 'e')) every;
FOREACH line IN ARRAY coalesce(todo, '{}') LOOP EXECUTE line; END LOOP;
END $$;"""


def units(db):
    """What to start and stop, so that systemctl waits until it is really done."""
    return " ".join(system.with_parts(db.service))


class Postgres:
    kind, client = "postgres", "psql"

    def __init__(self, service):
        self.service, self.name = service, SERVICES[service]

    def cmd(self, database=None):
        return ["env", "-C", "/", "runuser", "-u", "postgres", "--", "psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-A", "-t",
                "-F", "\t", "-d", database or "postgres"]

    def ident(self, name):
        return '"' + name.replace('"', "") + '"'

    def dump_line(self, name):
        return f"cd / && runuser -u postgres -- pg_dump --clean --if-exists {q(name)}"

    def load_line(self, name):
        return f"cd / && runuser -u postgres -- psql -X -q -v ON_ERROR_STOP=1 -d {q(name)}"

    def empty_line(self, name):
        """Take everything out of a database. The database itself and who may use it stay."""
        return f"(printf %s {q(PG_EMPTY)} | ({self.load_line(name)} >/dev/null))"

    def shell(self, name=None):
        return f"cd / && runuser -u postgres -- psql {q(name) if name else ''}"


def here():
    """The database services on this machine."""
    found = [s for s in SERVICES if system.unit_exists(s)]
    if "mariadb" in found and "mysql" in found:
        found.remove("mysql")
    return found


def engines():
    return [Postgres(s) if s == "postgresql" else MySql(s) for s in here() if s != "redis-server"]


def made_by(ui, path):
    """The kind of database server that wrote a dump, or None."""
    ok, out = look(ui, "sh", "-c", f"{'zcat' if path.endswith('.gz') else 'cat'} {q(path)} | head -c 2000", root=True)
    return "postgres" if "PostgreSQL database dump" in out else "mysql" if re.search(r"(?m)^-- (MariaDB|MySQL) dump|^/\*!\d+ SET", out) else None


def other_kind(ui, db, path):
    """True, and it says so, when a dump was made by the other kind of database server."""
    made = made_by(ui, path) or db.kind
    if made != db.kind:
        ui.say(f"That file comes from {'PostgreSQL' if made == 'postgres' else 'MariaDB or MySQL'}, so it doesn't fit in {db.name}. Nothing was changed.", bad=True)
    return made != db.kind


def engine(ui, w=None, kinds=("mysql", "postgres"), database=None, user=None, service=None):
    """The database server to use. With two of them: the one that has this database or user, else it asks."""
    found = [e for e in engines() if e.kind in kinds]
    found = [e for e in found if e.service == service] or found
    if not found:
        ui.say("There's no database server here yet. Type: install a database" if not here() else
               "This works with MariaDB, MySQL and PostgreSQL, and there's none here.")
        raise Stop
    up = [e for e in found if system.is_active(e.service) == "active"] or found[:1]
    if len(up) > 1 and (database or user):
        fits = [e for e in up if database in [r[0] for r in databases(ui, e)] or user and user in [r[0] for r in users(ui, e)]]
        up = fits if len(fits) == 1 else up
    if len(up) > 1:
        names = [e.name for e in up]
        name = w.pick("Which database server", names) if w else names[_chosen(ui.choose("Which database server?", names))]
        return next(e for e in up if e.name == name)
    db = up[0]
    if system.is_active(db.service) != "active":
        ui.say(f"{db.name} is stopped. Type: start {db.service}", bad=True)
        raise Stop
    return db


def _chosen(i):
    if i is None:
        raise Stop
    return i


def ask(ui, db, sql, database=None):
    """Rows of an SQL question, as lists of texts."""
    ok, out = look(ui, *db.cmd(database), root=True, data=sql, timeout=60)
    if not ok:
        ui.fail(f"{db.name} gave an error", out)
        raise Stop
    return [ln.split("\t") for ln in out.splitlines() if ln]


def in_shell(db, text, database=None):
    """One SQL command as a line for the shell."""
    return f"printf %s {q(text)} | " + " ".join(map(q, db.cmd(database)))


def sql(db, text, undo=None, show=None, database=None):
    """One SQL command as a step of a plan."""
    return Run(db.cmd(database), undo=undo and in_shell(db, undo, database), data=text, show=f"{db.client}: {show or text}")


def databases(ui, db):
    """[(name, size in bytes, tables)]"""
    if db.kind == "mysql":
        rows = ask(ui, db, "SELECT s.schema_name, COALESCE(SUM(t.data_length+t.index_length),0), COUNT(t.table_name) FROM "
                           "information_schema.schemata s LEFT JOIN information_schema.tables t ON t.table_schema=s.schema_name "
                           "GROUP BY s.schema_name;")
    else:
        rows = ask(ui, db, "SELECT datname, pg_database_size(datname), 0 FROM pg_database WHERE NOT datistemplate;")
    return sorted((n, int(float(size)), int(c)) for n, size, c in rows if n.lower() not in SYSTEM)


def database(ui, w, db, given=None, name="Which database"):
    rows = databases(ui, db)
    return w.pick(name, list(zip([r[0] for r in rows], lines_of([(n, system.gigabytes(s)) for n, s, _ in rows]))), given=given,
                  empty=f"{db.name} has no databases yet. Type: create a database")


# ---------- databases ----------

@action("db.list")
def show(ui, target=None):
    if not here():
        ui.say("There's no database server here yet. Type: install a database")
        return
    rows = []

    def of(r):
        s = next(k for k, v in SERVICES.items() if v == r[3])
        return Thing("dbserver", s, title=r[3]) if r[2] == "stopped" or r[3] == "Redis" or r[0] == "none yet" else Thing("database", r[0], server=s)
    for s in here():
        if system.is_active(s) != "active":
            rows.append((s, "-", "stopped", SERVICES[s]))
        elif s == "redis-server":
            ok, out = look(ui, "redis-cli", "dbsize")
            rows.append(("Redis", "-", (out.split() or ["?"])[-1] + " keys", "Redis"))
        else:
            db = Postgres(s) if s == "postgresql" else MySql(s)
            found = sorted(databases(ui, db), key=lambda r: -r[1])
            rows += [(n, system.gigabytes(size), system.many(int(t), "table") if str(t).isdigit() and t else "", db.name) for n, size, t in found]
            if not found:
                rows.append(("none yet", "", "", db.name))
    ui.page("Databases, biggest first", table(rows, ["Database", "Size", "", "Server"], of=of))


@action("db.create")
@guided("Create a database", "Name")
def create(ui, w, target=None, **said):
    db = engine(ui, w)
    names = [r[0] for r in databases(ui, db)]
    name = w.ask("Name", "Name of the new database:", given=said.get("database") or target,
                 check=lambda t: is_database(t) or (f"{t} is already there." if t in names else None))
    extra = w.pick("Who will use it", [("new", "A new user with the same name"), ("none", "Nobody yet, only admins")])
    plan = [sql(db, f"CREATE DATABASE {db.ident(name)}" + (" CHARACTER SET utf8mb4;" if db.kind == "mysql" else ";"),
                undo=f"DROP DATABASE {db.ident(name)};")]
    word = None
    if extra == "new":
        word, made = w.password()
        plan += user_steps(ui, db, name[:32], word) + give_steps(db, name[:32], name, "all")
    if carry_out(ui, f"Create the database {name}?", plan, f"The database {name} is ready.", undo_what=f"Delete {name} again") and word:
        ui.page("How to connect", f"Database:  {name}\nUser:      {name[:32]}\nPassword:  {word}\nServer:    localhost\n\n"
                                  "Write the password down now. j++ doesn't keep it.")


@action("db.tables")
@guided("What's in a database", "Which database")
def tables(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    name = database(ui, w, db, said.get("database") or target)
    while True:                                             # the database is open: SQL that is typed here goes to it
        ui.page(f"Tables in {name}", table([(t, n, system.gigabytes(s)) for t, n, s, _ in tables_of(ui, db, name)], ["Table", "Rows (about)", "Size"],
                                           of=lambda r: Thing("table", r[0], database=name, server=db.service))
                or "This database is empty.")
        if not sql_word(str(ui.pending or ""), True):
            return
        while sql_word(str(ui.pending or ""), True):        # also typed under an answer
            line, ui.pending, ui.msg, ui.details = ui.pending, None, "", None
            word = sql_word(line, True)
            if word == sql_word(line):
                form, ui.form = ui.form, None               # Esc on "Are you sure?" comes back here, not to the form
                try:
                    typed_sql(ui, db, name, line)
                finally:
                    ui.form = form
            else:
                ui.say(f"Nothing was sent. The first word looks like {word}, and a database needs it spelled right.", bad=True)
        if ui.pending:
            return


# ---------- SQL typed while a database is open ----------

READS = ("select", "show", "explain", "describe", "desc", "with", "values")
THINGS = r"(or replace |unique |temporary |materialized )*(table|index|view|trigger|sequence|type|function|procedure)\b"
# The word that SQL starts with, and what comes behind it. A sentence like "show me the tables" has something else there.
STARTS = {"select": r"\S", "show": r"(tables|databases|columns|index|create|full|variables|status|processlist|triggers|engines|all|search_path|server_version)\b", "explain": r"(select|insert|update|delete|replace|with|analyze|extended|format|\()",
          "describe": r"\S+$", "desc": r"\S+$", "with": r"\w+.*\bas\b", "values": r"\(", "insert": r"into\b", "update": r".*\bset\b", "delete": r"from\b", "replace": r"into\b", "truncate": r"\S+",
          "create": THINGS, "alter": THINGS, "drop": THINGS, "rename": r"table\b", "comment": r"on\b", "analyze": r"\S", "optimize": r"table\b", "reindex": r"\S"}
MOST_ROWS = 500


def sql_word(line, nearly=False):
    """The SQL word a line starts with, when it reads like SQL and not like a sentence. nearly: also "selct * from stock"."""
    m = re.match(r"(\w+)\b\s*(.*)", line.strip().rstrip("; "), re.S)
    word = m.group(1).lower() if m else ""
    if nearly and word not in STARTS and len(word) > 3 and re.search(r"\b(from|into|set|table)\b|[*=(]", m.group(2), re.I):
        word = query.near(word, {w: w for w in STARTS if len(w) > 4})
    return word if word in STARTS and re.match(STARTS[word], m.group(2), re.I | re.S) else None


def bare(text):
    """SQL without what stands in quotes and in comments, to look at its words."""
    return re.sub(r"'(?:[^'\\]|''|\\.)*'|\"(?:[^\"]|\"\")*\"|`[^`]*`|/\*.*?\*/|--\s[^\n]*", " x ", text, flags=re.S)


def typed_sql(ui, db, name, text):
    """Send it to the database exactly as it was typed. What only reads runs at once, and the database itself refuses to
    write then. What changes something is asked first, after a copy of the whole database."""
    text = text.strip().rstrip("; \n")
    word, inner = sql_word(text), bare(text)
    if ";" in inner:
        ui.say("One question at a time, please. For more, type: type SQL yourself", bad=True)
        return
    if re.search(r"[\\\0]|/\*M?!|/\*.*/\*", text) or re.search(r"\binto\s+(outfile|dumpfile)\b", inner, re.I):
        ui.say("That one can't be sent from here. Type: type SQL yourself", bad=True)       # words for the client program, or a file on the disk
        return
    if word in READS:
        if db.kind == "mysql":
            data = f"SET SESSION TRANSACTION READ ONLY; SET SESSION sql_select_limit={MOST_ROWS + 1}; {text}\n;"
            cmd = [c for c in db.cmd(name) if c != "-N"]
        else:
            ask_it = f"DECLARE jpp_c NO SCROLL CURSOR FOR\n{text}\n;\nFETCH {MOST_ROWS + 1} FROM jpp_c;" if word in ("select", "with", "values") else f"{text}\n;"
            data = f"SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY;\nBEGIN;\n{ask_it}\nROLLBACK;"
            cmd = [c for c in db.cmd(name) if c != "-t"] + ["-P", "footer=off", "-F", "\x1f", "-R", "\x1e"]
        ok, out = look(ui, *cmd, root=True, data=data, timeout=60)
        if not ok:
            ui.fail(f"{db.name} says", out.replace("LINE 2: ", ""))
            return
        line, cell = ("\n", "\t") if db.kind == "mysql" else ("\x1e", "\x1f")
        rows = [ln.split(cell) for ln in out.strip("\n").split(line)] if out.strip("\n") else []
        heads, rows = (rows[0], rows[1:]) if rows else ([], [])
        more, rows = len(rows) > MOST_ROWS, [[" ".join(c.split())[:200] for c in r] for r in rows[:MOST_ROWS]]
        shown = table(rows, heads)
        if rows and max(map(len, shown.split("\n"))) > ui.scr.getmaxyx()[1] - 4:            # too wide: one value per line
            shown = "\n\n".join(f"Row {n}\n" + "\n".join("  " + ln for ln in lines_of(list(zip(heads, r)))) for n, r in enumerate(rows, 1))
        ui.page("Answer", f"{text}\n\n" + (shown or "Nothing fits." + (f" The columns are: {', '.join(heads)}." if heads else "")),
                status=[(f"{f'The first {MOST_ROWS} rows' if more else system.many(len(rows), 'row')} from {name}", "ok")])
        return
    others = [n for n in [r[0] for r in databases(ui, db)] + sorted(SYSTEM) if n != name] if db.kind == "mysql" else []
    away = next((n for n in others if re.search(rf"(?<![\w`]){re.escape(n)}\s*\.|`{re.escape(n)}`\s*\.", text, re.I)), None)
    if away:
        ui.say(f"That changes the database {away}, and {name} is open. Open {away} first.", bad=True)
        return
    safe = f"{BACKUPS}/{name}-before-sql-{time.strftime('%Y%m%d-%H%M%S')}.sql.gz"
    step = sql(db, text + "\n;", show=re.sub(r"\s+", " ", text), database=name)
    step.undo = [fill(db, name, safe)]
    much = word in ("drop", "truncate") or word in ("delete", "update") and not re.search(r"\bwhere\b", inner, re.I)
    carry_out(ui, f"Run this in the database {name}?", dump_steps(db, name, safe) + [step], f"Done in {name}.",
              ["This changes your real data, exactly as you typed it.", f"The whole database is saved first, in {safe}. Undo puts all of it back as it was then."], level=2 if much else 1, name=name,
              log=f"SQL in {name}: {' '.join(text.split())[:80]}")


def tables_of(ui, db, name):
    """[(table, rows, size, how SQL writes it)] of a database, biggest first."""
    if db.kind == "mysql":
        rows = ask(ui, db, f"SELECT table_name, COALESCE(table_rows,0), COALESCE(data_length+index_length,0), CONCAT('`', REPLACE(table_name,'`','``'), '`') FROM "
                           f"information_schema.tables WHERE table_schema={lit(name)} AND table_type <> 'VIEW' ORDER BY 3 DESC;")
    else:
        rows = ask(ui, db, "SELECT CASE WHEN schemaname = 'public' THEN relname ELSE schemaname || '.' || relname END, n_live_tup, pg_total_relation_size(relid), "
                           "format('%I.%I', schemaname, relname) FROM pg_stat_user_tables ORDER BY 3 DESC;", name)
    return [(t, n, int(float(s)), sql_name) for t, n, s, sql_name in rows]


# ---------- one table ----------

def one_table(ui, w, target, said):
    """Ask for a table. Returns (database server, database, its row of tables_of)."""
    db = engine(ui, w, database=said.get("database"), service=said.get("server"))
    name = database(ui, w, db, said.get("database"))
    rows = tables_of(ui, db, name)
    picked = w.pick("Which table", list(zip([r[0] for r in rows], lines_of([(r[0], r[1], system.gigabytes(r[2])) for r in rows]))), given=said.get("table") or target,
                    empty=f"There are no tables in {name}.")
    return db, name, next(r for r in rows if r[0] == picked)


def table_dump(db, name, row, rows_only=False):
    """The shell line that writes one table out."""
    if db.kind == "mysql":
        return f"{db.dump} --single-transaction{' --no-create-info --skip-triggers' if rows_only else ''} {q(name)} {q(row[0])}"
    return f"cd / && runuser -u postgres -- pg_dump {'--data-only' if rows_only else '--clean --if-exists'} -t {q(row[3])} {q(name)}"


@action("dbtable.first")
@guided("First rows of a table", "Which database", "Which table")
def first_rows(ui, w, target=None, **said):
    db, name, row = one_table(ui, w, target, said)
    if db.kind == "mysql":
        heads = [r[0] for r in ask(ui, db, f"SELECT column_name FROM information_schema.columns WHERE table_schema={lit(name)} AND table_name={lit(row[0])} ORDER BY ordinal_position;")]
        cells = ", ".join("COALESCE(LEFT(`" + h.replace("`", "``") + "`, 60), '-')" for h in heads)
    else:
        heads = [r[0] for r in ask(ui, db, f"SELECT attname FROM pg_attribute WHERE attrelid = {lit(row[3])}::regclass AND attnum > 0 AND NOT attisdropped ORDER BY attnum;", name)]
        cells = ", ".join("COALESCE(left(regexp_replace(" + db.ident(h) + "::text, '\\s+', ' ', 'g'), 60), '-')" for h in heads)
    rows = ask(ui, db, f"SELECT {cells} FROM {row[3]} LIMIT 20;", name) if heads else []
    text = table(rows, heads)
    if max(map(len, text.split("\n"))) > ui.scr.getmaxyx()[1] - 4:           # too wide: one value per line
        text = "\n\n".join(f"Row {n}\n" + "\n".join("  " + ln for ln in lines_of(list(zip(heads, r)))) for n, r in enumerate(rows, 1))
    ui.page(f"First rows of {row[0]}", text if rows else f"{row[0]} is empty. It has these columns: {', '.join(heads)}.",
            things=Thing("table", row[0], database=name, server=db.service))


@action("dbtable.size")
@guided("Row count and size of a table", "Which database", "Which table")
def table_size(ui, w, target=None, **said):
    db, name, row = one_table(ui, w, target, said)
    ui.say("Counting...")
    count = ask(ui, db, f"SELECT COUNT(*) FROM {row[3]};", name)[0][0]
    ui.page(f"The table {row[0]}", table([("Database", name), ("Rows", f"{int(count):,}"), ("Size on disk", system.gigabytes(row[2]))]),
            things=Thing("table", row[0], database=name, server=db.service))


@action("dbtable.check")
@guided("Check and repair one table", "Which database", "Which table")
def table_check(ui, w, target=None, **said):
    db, name, row = one_table(ui, w, target, said)
    if db.kind == "mysql":
        cmd = f"{'mariadb-check' if system.have('mariadb-check') else 'mysqlcheck'} --auto-repair {q(name)} {q(row[0])}"
    else:
        tool = amcheck(ui)
        if not tool:
            return
        cmd = f"cd / && runuser -u postgres -- {tool} --install-missing -d {q(name)} -t {q(row[3])}"
    if carry_out(ui, f"Check the table {row[0]}", [Run(cmd, timeout=7200)], f"{row[0]} is checked.", ask=False):
        bad = [ln for ln in ui.last_output.splitlines() if ln.strip() and not re.search(r"\bOK$|up to date", ln)]
        ui.say(f"{row[0]} is fine. No mistakes found." if not bad else f"{row[0]} is checked, and this came out:")
        if bad:
            ui.page(f"Check of {row[0]}", "\n".join(bad))


@action("dbtable.export")
@guided("Export one table", "Which database", "Which table", "Save as")
def table_export(ui, w, target=None, **said):
    db, name, row = one_table(ui, w, target, said)
    to = os.path.expanduser(w.ask("Save as", "Save it as:", f"~/{name}-{row[0]}-{time.strftime('%Y%m%d')}.sql.gz"))
    if carry_out(ui, f"Export the table {row[0]}?", [Run(f"set -o pipefail; umask 077; ({table_dump(db, name, row)}) | gzip > {q(to)}", timeout=7200),
                                                    Run(f"chown {system.me()}: {q(to)}")], f"{row[0]} is saved in {to}.", ask=False):
        from .steps import ACTIONS
        ACTIONS["files.download"](ui, to)


def table_gone(ui, w, target, said, word, line):
    """Empty or delete a table, after saving it."""
    db, name, row = one_table(ui, w, target, said)
    safe = f"{KEEP}/{name}-{row[0].replace('/', '-')}-before-{word}-{time.strftime('%Y%m%d-%H%M%S')}.sql.gz"
    step = sql(db, f"{line} {row[3]};", database=name)
    step.undo = [f"set -o pipefail; zcat {q(safe)} | ({db.load_line(name)})"]
    done = "is empty" if word == "empty" else "is deleted"
    carry_out(ui, f"{word.capitalize()} the table {row[0]} in {name}?", [
        Run(f"install -d -m 700 {KEEP}"), Run(f"set -o pipefail; umask 077; ({table_dump(db, name, row, word == 'empty')}) | gzip > {q(safe)}", timeout=7200), step],
        f"The table {row[0]} {done}. What was in it is kept in {safe}.",
        [f"All {row[1]} rows go (about). Programs that need them can stop working.", f"The table is saved first: {safe}"], level=2, name=row[0])


@action("dbtable.empty")
@guided("Empty a table", "Which database", "Which table")
def table_empty(ui, w, target=None, **said):
    table_gone(ui, w, target, said, "empty", "TRUNCATE TABLE")


@action("dbtable.drop")
@guided("Delete a table", "Which database", "Which table")
def table_drop(ui, w, target=None, **said):
    table_gone(ui, w, target, said, "delete", "DROP TABLE")


@action("db.import")
@guided("Import a file", "File", "Which database")
def load(ui, w, target=None, **said):
    path = os.path.expanduser(w.ask("File", "Path of the .sql or .sql.gz file:", given=said.get("path") or target, check=there))
    db = engine(ui, w, service=said.get("server"))
    if other_kind(ui, db, path):
        return
    name = database(ui, w, db, said.get("database"))
    safe = f"{BACKUPS}/{name}-before-import-{time.strftime('%Y%m%d-%H%M%S')}.sql.gz"
    cat = "zcat" if path.endswith(".gz") else "cat"
    carry_out(ui, f"Import {os.path.basename(path)} into {name}?", dump_steps(db, name, safe) + [
        Run(f"set -o pipefail; {cat} {q(path)} | ({db.load_line(name)})",
            undo=fill(db, name, safe), timeout=7200)], f"Imported into {name}.",
        [f"A backup of {name} is made first, so undo can put it back."])


def fill(db, name, path):
    """Shell lines that make a database exactly what is in a dump: what isn't in the dump goes."""
    return f"set -o pipefail; gzip -t {q(path)} && {db.empty_line(name)} && zcat {q(path)} | ({db.load_line(name)})"


def dump_steps(db, name, path):
    return [Run(f"install -d -m 700 {q(os.path.dirname(path))}"),
            Run(f"set -o pipefail; umask 077; ({db.dump_line(name)}) | gzip > {q(path)}", timeout=7200)]


@action("db.export")
@guided("Export a database", "Which database", "Save as")
def export(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    name = database(ui, w, db, said.get("database") or target)
    to = os.path.expanduser(w.ask("Save as", "Save it as:", f"~/{name}-{time.strftime('%Y%m%d')}.sql.gz"))
    if carry_out(ui, f"Export {name}?", [Run(f"set -o pipefail; umask 077; ({db.dump_line(name)}) | gzip > {q(to)}", timeout=7200),
                                         Run(f"chown {system.me()}: {q(to)}")], f"{name} is saved in {to}.", ask=False):
        from .steps import ACTIONS
        ACTIONS["files.download"](ui, to)


@action("db.console")
@guided("Type SQL yourself", "Which database")
def console(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    name = database(ui, w, db, said.get("database") or target)
    ui.interactive(db.shell(name), root=True, wait=False, note="Type SQL and end with ;   Type exit or \\q to come back.")


@action("db.restart")
def restart(ui, target=None):
    from .steps import ACTIONS
    found = here()
    if not found:
        ui.say("There's no database server here yet. Type: install a database")
        return
    states = {s: system.is_active(s) for s in found}
    acts = []
    for s in found:
        if states[s] == "active":
            acts += [(f"Restart {SERVICES[s]}", "services.restart", s), (f"Stop {SERVICES[s]}", "services.stop", s)]
        else:
            acts.append((f"Start {SERVICES[s]}", "services.start", s))
    i = ui.choose("Start, stop or restart", [a[0] for a in acts])
    if i is not None:
        name, what, s = acts[i]
        if what != "services.restart" or ui.confirm(f"{name}?", ["Programs that use it lose their connection for a moment.",
                                                                f"This runs: sudo systemctl restart {s}"], 1):
            ACTIONS[what](ui, s)


@action("db.install")
@guided("Install a database server", "Which one")
def install(ui, w, target=None, **said):
    typed = getattr(ui, "typed", "").lower()
    given = "mariadb" if re.search(r"mariadb|mysql", typed) else "postgresql" if "postgres" in typed else "redis" if "redis" in typed else None
    kinds = [("mariadb", "MariaDB   (most websites and shops, also fits MySQL)"), ("postgresql", "PostgreSQL   (many business apps)"),
             ("redis", "Redis   (fast memory for apps)")]
    kind = w.pick("Which one", kinds, given=given)
    package, program = {"mariadb": ("mariadb-server", "mariadbd"), "postgresql": ("postgresql", "psql"),
                        "redis": ("redis-server", "redis-server")}[kind]
    service = package if kind == "redis" else kind
    if system.unit_exists(service):
        ui.say(f"{SERVICES[service]} is already installed and {'running' if system.is_active(service) == 'active' else 'stopped'}.")
    elif need(ui, package, f"Installs {SERVICES[service]} and starts it.", program):
        ui.say(f"{SERVICES[service]} is installed. " + ("" if kind == "redis" else "Next: create a database"))


@action("db.remove")
@guided("Remove a database server", "Which one")
def uninstall(ui, w, target=None, **said):
    s = w.pick("Which one", [(s, SERVICES[s]) for s in here()], empty="There's no database server here.")
    package = {"mariadb": "mariadb-server", "mysql": "mysql-server", "postgresql": "postgresql"}.get(s, s)
    ok, out = look(ui, "dpkg-query", "-W", "-f", "${Package} ${db:Status-Abbrev}\\n", f"{package}*")
    names = " ".join(sorted(ln.split()[0] for ln in out.splitlines() if " ii" in ln)) or package
    carry_out(ui, f"Remove {SERVICES[s]}?", [Run(f"DEBIAN_FRONTEND=noninteractive apt-get remove -y {names}",
                                                 undo=f"DEBIAN_FRONTEND=noninteractive apt-get install -y {names}")],
              f"{SERVICES[s]} is removed. Its databases are still on the disk.",
              ["Programs that use it stop working. The databases stay on the disk, so undo brings them back."])


@action("db.copy")
@guided("Copy a database", "Which database", "Name of the copy")
def copy(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    name = database(ui, w, db, said.get("database") or target)
    names = [r[0] for r in databases(ui, db)]
    new = w.ask("Name of the copy", "Name of the copy:", f"{name}_copy", given=said.get("name"),
                check=lambda t: is_database(t) or (f"{t} is already there." if t in names else None))
    carry_out(ui, f"Copy {name} to {new}?", [
        sql(db, f"CREATE DATABASE {db.ident(new)};", undo=f"DROP DATABASE {db.ident(new)};"),
        Run(f"set -o pipefail; ({db.dump_line(name)}) | ({db.load_line(new)})", timeout=7200)], f"{new} is a copy of {name}.")


@action("db.status")
def status(ui, target=None):
    rows = []
    for s in here():
        p = system.show_unit(s, "ActiveEnterTimestamp", "MemoryCurrent")
        active = system.is_active(s) == "active"
        if active and s != "redis-server":
            db = Postgres(s) if s == "postgresql" else MySql(s)
            version = ask(ui, db, "SELECT version();")[0][0].removeprefix("PostgreSQL ").split("-")[0].split(" ")[0]
        elif s == "redis-server":
            version = (re.findall(r"v=([\d.]+)", system.run(["redis-server", "--version"])[1]) or ["-"])[0]
        else:
            version = "-"
        mem = p.get("MemoryCurrent", "")
        rows.append((SERVICES[s], "running" if active else "stopped", version, system.gigabytes(int(mem)) if mem.isdigit() else "-",
                     p.get("ActiveEnterTimestamp", "")))
    ui.page("Database servers", table(rows, ["Server", "", "Version", "Memory", "Running since"], of=[Thing("dbserver", s, title=SERVICES[s]) for s in here()]) or
            "There's no database server here yet. Type: install a database")


@action("db.settings")
@guided("Database settings", "Which file")
def settings(ui, w, target=None, **said):
    from .actions import edit_settings
    db = engine(ui, w)
    files = sorted(glob.glob("/etc/postgresql/*/main/*.conf") if db.kind == "postgres" else
                   glob.glob("/etc/mysql/mariadb.conf.d/*.cnf") + glob.glob("/etc/mysql/mysql.conf.d/*.cnf") + ["/etc/mysql/my.cnf"])
    path = w.pick("Which file", files, hint="50-server.cnf has the settings of the server" if db.service == "mariadb" else "")
    edit_settings(ui, path, os.path.basename(path), db.service)


@action("db.logs")
def logs(ui, target=None):
    db = engine(ui, service=target)
    files = glob.glob("/var/log/postgresql/*.log") if db.kind == "postgres" else glob.glob("/var/log/mysql/*error*") + \
        glob.glob("/var/log/mysql/*.err")
    ok, out = look(ui, "tail", "-n", "200", *files, root=True) if files else (False, "")
    if not ok or not out.strip():
        ok, out = look(ui, "journalctl", "-u", db.service, "-u", "postgresql@*", "-n", "200", "--no-pager", root=True)
    ui.page(f"{db.name} log (newest last)", out)


def making(ui, db, name):
    """The SQL that makes this database again, with its owner and who may use it."""
    d = db.ident(name)
    if db.kind == "mysql":
        rows = ask(ui, db, f"SHOW CREATE DATABASE {d};")
        return [(rows[0][1] if rows else f"CREATE DATABASE {d}") + ";"]
    owner = ask(ui, db, f"SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = {lit(name)};")
    rights = ask(ui, db, f"SELECT CASE WHEN grantee = 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(grantee)) END, privilege_type FROM pg_database, aclexplode(datacl) WHERE datname = {lit(name)};")
    return [f"CREATE DATABASE {d}" + (f" OWNER {db.ident(owner[0][0])}" if owner else "") + ";"] + (
        [f"REVOKE ALL ON DATABASE {d} FROM PUBLIC; " + " ".join(f"GRANT {r[1]} ON DATABASE {d} TO {r[0]};" for r in rights)] if rights else [])


@action("db.drop")
@guided("Delete a database", "Which database")
def drop(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    name = database(ui, w, db, said.get("database") or target)
    safe = f"{BACKUPS}/{name}-before-delete-{time.strftime('%Y%m%d-%H%M%S')}.sql.gz"
    gone = sql(db, f"DROP DATABASE {db.ident(name)};")
    gone.undo = [in_shell(db, line) for line in making(ui, db, name)] + [f"set -o pipefail; zcat {q(safe)} | ({db.load_line(name)})"]
    carry_out(ui, f"Delete the database {name}?", dump_steps(db, name, safe) + [gone],
              f"{name} is deleted. The last backup is in {safe}.",
              [f"Everything in {name} is deleted, and programs that use it stop working.",
               f"A backup is made first: {safe}"], level=2, name=name)


# ---------- access ----------

PG_USER = "(rolcanlogin OR rolpassword IS NOT NULL)"            # a user who is locked still has the password


def locked_users(ui, db):
    """The users who can't log in because of dbuser.lock."""
    if db.kind == "postgres":
        rows = ask(ui, db, f"SELECT rolname FROM pg_authid WHERE {PG_USER} AND NOT rolcanlogin;")
    elif db.service == "mariadb" or "MariaDB" in ask(ui, db, "SELECT version();")[0][0]:
        rows = ask(ui, db, "SELECT User FROM mysql.global_priv WHERE Priv LIKE '%\"account_locked\":true%';")
    else:
        rows = ask(ui, db, "SELECT User FROM mysql.user WHERE account_locked = 'Y';")
    return {r[0] for r in rows}


def users(ui, db):
    """[(name, host, what it may use)]"""
    if db.kind == "mysql":
        rows = ask(ui, db, "SELECT User, Host FROM mysql.user ORDER BY 1;")
        rights = {}
        for d, u, sel, ins in ask(ui, db, "SELECT Db, User, Select_priv, Insert_priv FROM mysql.db;"):
            rights.setdefault(u, []).append(d.replace("\\_", "_") + ("" if ins == "Y" else " (reading)"))
        hide = {"root", "mysql", "mariadb.sys", "mysql.sys", "mysql.session", "mysql.infoschema", "debian-sys-maint", "PUBLIC", ""}
        return [(u, h, " ".join(rights.get(u, []))) for u, h in rows if u not in hide]
    rows = ask(ui, db, f"SELECT rolname FROM pg_authid WHERE {PG_USER} AND rolname !~ '^pg_' AND rolname <> 'postgres' ORDER BY 1;")
    can = ask(ui, db, f"SELECT r.rolname, d.datname FROM pg_authid r, pg_database d WHERE {PG_USER} AND NOT d.datistemplate AND "
                      "r.rolname <> 'postgres' AND (pg_get_userbyid(d.datdba)=r.rolname OR EXISTS (SELECT 1 FROM "
                      "aclexplode(d.datacl) a WHERE a.grantee=r.oid));")
    return [(r[0], "", " ".join(d for u, d in can if u == r[0])) for r in rows]


def user(ui, w, db, given=None):
    names = sorted({u for u, _, _ in users(ui, db)})
    return w.pick("Which user", names, given=given, empty="There are no database users yet. Type: add a database user")


def account(ui, db, name):
    """How the user is written in SQL, for each place it may come from."""
    if db.kind == "postgres":
        return [db.ident(name)]
    return [f"{lit(name)}@{lit(h)}" for u, h, _ in users(ui, db) if u == name] or [f"{lit(name)}@'localhost'"]


def user_steps(ui, db, name, word):
    if any(u == name for u, _, _ in users(ui, db)):
        return [sql(db, f"ALTER USER {a} {'IDENTIFIED BY' if db.kind == 'mysql' else 'PASSWORD'} {lit(word)};",
                    show=f"ALTER USER {a} (new password)") for a in account(ui, db, name)]
    who = f"{lit(name)}@'localhost'" if db.kind == "mysql" else db.ident(name)
    how = "IDENTIFIED BY" if db.kind == "mysql" else "PASSWORD"
    return [sql(db, f"CREATE USER {who} {how} {lit(word)};", undo=f"DROP USER {who};", show=f"CREATE USER {who} (with the password)")]


def remember(ui, db, name, rights=False):
    """Keep how a user logs in (scrambled, for admins only), so undo can put it back. Returns (step, undo line)."""
    file = f"{KEEP}/{name}-{time.strftime('%Y%m%d-%H%M%S')}.sql"
    if db.kind == "postgres":
        asks = [in_shell(db, f"SELECT format('ALTER USER %I PASSWORD %L;', rolname, rolpassword) FROM pg_authid WHERE rolname = {lit(name)};")]
    else:
        first = "SET print_identified_with_as_hex=ON; " if db.service == "mysql" else ""
        change = "s/$/;/" if rights else "s/^CREATE/ALTER/; s/$/;/"
        asks = [in_shell(db, f"{first}SHOW CREATE USER {a};") + f" | sed '{change}'" for a in account(ui, db, name)]
        if rights:
            asks += [in_shell(db, f"SHOW GRANTS FOR {a};") + " | sed 's/$/;/'" for a in account(ui, db, name)]
    return Run(f"install -d -m 700 {KEEP} && umask 077 && ({'; '.join(asks)}) > {q(file)} && test -s {q(file)}", show=f"(remember the old login of {name})"), f"{' '.join(map(q, db.cmd()))} < {q(file)}"


def give_steps(db, name, on, what, places=None):
    d = db.ident(on)
    if db.kind == "mysql":
        rights = "ALL PRIVILEGES" if what == "all" else "SELECT, SHOW VIEW"
        return [sql(db, f"GRANT {rights} ON {d}.* TO {a};", undo=f"REVOKE {rights} ON {d}.* FROM {a};")
                for a in places or [f"{lit(name)}@'localhost'"]]
    u = db.ident(name)
    if what == "all":
        return [sql(db, f"GRANT ALL ON DATABASE {d} TO {u};", undo=f"REVOKE ALL ON DATABASE {d} FROM {u};"),
                sql(db, f"GRANT ALL ON SCHEMA public TO {u}; GRANT ALL ON ALL TABLES IN SCHEMA public TO {u}; "
                        f"GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO {u}; "
                        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO {u};",
                    show="GRANT ALL on everything in it", database=on)]
    return [sql(db, f"GRANT CONNECT ON DATABASE {d} TO {u};", undo=f"REVOKE CONNECT ON DATABASE {d} FROM {u};"),
            sql(db, f"GRANT USAGE ON SCHEMA public TO {u}; GRANT SELECT ON ALL TABLES IN SCHEMA public TO {u}; "
                    f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO {u};",
                show="GRANT SELECT on everything in it", database=on)]


@action("dbuser.list")
def user_list(ui, target=None):
    db = engine(ui)
    locked = locked_users(ui, db)
    ui.page("Database users", table([(u, h or "-", r or "nothing yet", "locked" if u in locked else "") for u, h, r in users(ui, db)],
                                    ["User", "From", "May use", ""], of=lambda r: Thing("dbuser", r[0], server=db.service, locked=r[0] in locked))
            or "There are no database users yet. Type: add a database user")


@action("dbuser.show")
@guided("What a database user can reach", "Which user")
def user_show(ui, w, target=None, **said):
    db = engine(ui, w, user=said.get("dbuser") or target, service=said.get("server"))
    name = user(ui, w, db, said.get("dbuser") or target)
    mine = [(h, r) for u, h, r in users(ui, db) if u == name]
    rows = [("May use", next((r for _, r in mine if r), "") or "no database yet"), ("Can log in", "no, locked" if name in locked_users(ui, db) else "yes")]
    if db.kind == "mysql":
        rows.insert(1, ("From", " ".join(sorted(h for h, _ in mine))))
        exact = [re.sub(r" IDENTIFIED .*?(?= WITH |$)", "", r[0]) for a in account(ui, db, name) for r in ask(ui, db, f"SHOW GRANTS FOR {a};")]
    else:
        exact = [f"{r[1]}: {r[0]}" for d, _, _ in databases(ui, db) for r in ask(ui, db, "SELECT string_agg(DISTINCT privilege_type, ', '), table_schema || '.' || table_name "
                 f"FROM information_schema.role_table_grants WHERE grantee = {lit(name)} GROUP BY 2 ORDER BY 2 LIMIT 100;", d)]
    ui.page(f"What {name} can reach in {db.name}", table(rows) + ("\n\nExactly:\n\n" + "\n".join(exact) if exact else ""),
            things=Thing("dbuser", name, server=db.service, locked=rows[-1][1] != "yes"))


@action("dbuser.lock")
@guided("Lock or unlock a database user", "Which user")
def user_lock(ui, w, target=None, **said):
    db = engine(ui, w, user=said.get("dbuser") or target, service=said.get("server"))
    name = user(ui, w, db, said.get("dbuser") or target)
    locked = name in locked_users(ui, db)
    off, on = ("ACCOUNT LOCK", "ACCOUNT UNLOCK") if db.kind == "mysql" else ("NOLOGIN", "LOGIN")
    now, back = (on, off) if locked else (off, on)
    carry_out(ui, f"{'Unlock' if locked else 'Lock'} the database user {name}?", [sql(db, f"ALTER USER {a} {now};", undo=f"ALTER USER {a} {back};") for a in account(ui, db, name)],
              f"{name} can {'log in again' if locked else 'not log in any more'}.",
              [f"{name} can use the databases again, with the same password."] if locked else
              [f"Programs that log in as {name} stop working. The rights and the password stay, so you can unlock later.", "Who is connected right now stays connected until they stop."])


@action("dbuser.add")
@guided("Add a database user", "Name", "Password", "Which database", "What may they do")
def user_add(ui, w, target=None, **said):
    db = engine(ui, w)
    taken = {u for u, _, _ in users(ui, db)}
    name = w.ask("Name", "Name of the new user:", given=said.get("dbuser") or target,
                 check=lambda t: is_database(t) or (f"{t} is already there." if t in taken else None))
    word, made = w.password()
    rows = [(r[0], r[0]) for r in databases(ui, db)] + [("", "None yet")]
    on = w.pick("Which database", rows)
    plan = user_steps(ui, db, name, word)
    if on:
        plan += give_steps(db, name, on, w.pick("What may they do", [("all", "Everything in it"), ("read", "Only read")]))
    if carry_out(ui, f"Add the database user {name}?", plan, f"{name} can use {on or 'the database server'} now.") and made:
        ui.page("The new password", f"User:      {name}\nPassword:  {word}\n\nWrite it down now. j++ doesn't keep it.")


@action("dbuser.give")
@guided("Give access to a database", "Which user", "Which database", "What may they do")
def give(ui, w, target=None, **said):
    db = engine(ui, w, user=said.get("dbuser") or target, service=said.get("server"))
    name = user(ui, w, db, said.get("dbuser") or target)
    on = database(ui, w, db, said.get("database"))
    what = w.pick("What may they do", [("all", "Everything in it"), ("read", "Only read")],
                  given="read" if re.search(r"\bread", getattr(ui, "typed", "")) else None)
    carry_out(ui, f"Give {name} access to {on}?", give_steps(db, name, on, what, account(ui, db, name)),
              f"{name} can {'use' if what == 'all' else 'read'} {on} now.")


@action("dbuser.take")
@guided("Take access away", "Which user", "Which database")
def take(ui, w, target=None, **said):
    db = engine(ui, w, user=said.get("dbuser") or target, service=said.get("server"))
    name = user(ui, w, db, said.get("dbuser") or target)
    can = next((r for u, _, r in users(ui, db) if u == name), "")
    on = w.pick("Which database", [d for d in can.split() if d != "(reading)"], given=said.get("database"),
                empty=f"{name} can't use any database.")
    d = db.ident(on)
    if db.kind == "mysql":
        plan = [sql(db, f"REVOKE ALL PRIVILEGES ON {d}.* FROM {a};", undo=f"GRANT ALL PRIVILEGES ON {d}.* TO {a};")
                for a in account(ui, db, name)]
    else:
        u = db.ident(name)
        plan = [sql(db, f"REVOKE ALL ON DATABASE {d} FROM {u};", undo=f"GRANT ALL ON DATABASE {d} TO {u};"),
                sql(db, f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {u}; REVOKE ALL ON SCHEMA public FROM {u}; "
                        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM {u};",
                    undo=f"GRANT ALL ON ALL TABLES IN SCHEMA public TO {u};", database=on, show="REVOKE ALL on everything in it")]
    carry_out(ui, f"Take {on} away from {name}?", plan, f"{name} can't use {on} any more.")


@action("dbuser.password")
@guided("New password for a database user", "Which user")
def new_password(ui, w, target=None, **said):
    db = engine(ui, w, user=said.get("dbuser") or target, service=said.get("server"))
    name = user(ui, w, db, said.get("dbuser") or target)
    word, made = w.password()
    keep, back = remember(ui, db, name)
    plan = user_steps(ui, db, name, word)
    plan[-1].undo = [back]
    if carry_out(ui, f"Give {name} a new password?", [keep] + plan, f"{name} has a new password.",
                 ["Programs that log in with the old password stop working until you change it there too."]) and made:
        ui.page("The new password", f"User:      {name}\nPassword:  {word}\n\nWrite it down now. j++ doesn't keep it.")


@action("dbuser.remove")
@guided("Remove a database user", "Which user")
def user_remove(ui, w, target=None, **said):
    db = engine(ui, w, user=said.get("dbuser") or target, service=said.get("server"))
    name = user(ui, w, db, said.get("dbuser") or target)
    note = f"{name} can't log in to {db.name} any more. The databases stay."
    if db.kind == "mysql":
        keep, back = remember(ui, db, name, rights=True)
        plan = [keep] + [sql(db, f"DROP USER {a};") for a in account(ui, db, name)]
        plan[-1].undo = [back]
    else:
        note += " This can't be undone."
        u = db.ident(name)
        plan = [sql(db, f"REASSIGN OWNED BY {u} TO postgres; DROP OWNED BY {u};", database=d, show=f"take back the rights of {u} in {d}")
                for d, _, _ in databases(ui, db)] + [sql(db, f"DROP USER {u};")]
    carry_out(ui, f"Remove the database user {name}?", plan, f"The database user {name} is removed.",
              [note])


@action("db.connected")
def connected(ui, target=None):
    db = engine(ui, service=target)
    known = {u for u, _, _ in users(ui, db)}
    if db.kind == "mysql":
        rows = ask(ui, db, "SELECT user, host, COALESCE(db,'-'), command, time FROM information_schema.processlist ORDER BY 5 DESC;")
    else:
        rows = ask(ui, db, "SELECT COALESCE(usename,'-'), COALESCE(client_addr::text,'here'), COALESCE(datname,'-'), COALESCE(state,'-'), "
                           "COALESCE(extract(epoch FROM now()-state_change)::int,0) FROM pg_stat_activity WHERE backend_type='client backend';")
    ui.page("Connected to the database now", table([r[:4] + [f"{r[4]} s"] for r in rows], ["User", "From", "Database", "Doing", "For"],
                                                    of=lambda r: Thing("dbuser", r[0], server=db.service) if r[0] in known else None))


@action("db.remote")
@guided("Allow other servers to connect", "On or off")
def remote(ui, w, target=None, **said):
    db = engine(ui, w)
    if db.kind == "mysql":
        folder = "/etc/mysql/mariadb.conf.d" if os.path.isdir("/etc/mysql/mariadb.conf.d") else "/etc/mysql/conf.d"
        path, text = f"{folder}/99-jpp-remote.cnf", "[mysqld]\nbind-address = {}\n"
        port = 3306
    else:
        folder = (sorted(glob.glob("/etc/postgresql/*/main")) or [""])[-1]
        path, text = f"{folder}/conf.d/99-jpp-remote.conf", "listen_addresses = '{}'\n"
        port = 5432
    on = w.pick("On or off", [(True, "Allow other servers to connect"), (False, "Only programs on this server")])
    listen = ("0.0.0.0" if db.kind == "mysql" else "*") if on else ("127.0.0.1" if db.kind == "mysql" else "localhost")
    plan, where = [Put(path, text.format(listen))], ""
    if on:
        from .steps import is_address
        where = w.ask("Which servers", "Address or network that may connect, like 10.0.0.5 or 10.0.0.0/24:", check=is_address)
        if db.kind == "postgres":
            hba = f"{folder}/pg_hba.conf"
            net = where if "/" in where else where + ("/128" if ":" in where else "/32")
            plan.append(Put(hba, (read(ui, hba) or "").rstrip("\n") + f"\nhost all all {net} scram-sha-256   # j++\n"))
        if system.have("ufw"):
            plan.append(Run(f"ufw allow from {where} to any port {port} proto tcp", undo=f"ufw delete allow from {where} to any port {port} proto tcp"))
    plan.append(Run(f"systemctl restart {units(db)}", undo=f"systemctl restart {units(db)}", timeout=300))
    note = ["The database server restarts, so programs lose their connection for a moment."]
    if on and db.kind == "mysql":
        note.append("Database users can log in from this server only, until you make one for the other server too.")
    carry_out(ui, f"{'Allow ' + where + ' to connect' if on else 'Allow only this server'}?", plan,
              f"{db.name} now listens to {'other servers' if on else 'this server only'}.", note)


# ---------- backups ----------

def saved(ui):
    """[(path, size, time)] of database backups, newest first."""
    ok, out = look(ui, "find", BACKUPS, "/var/backups/jpp", "-name", "*.sql.gz", "-printf", r"%T@ %s %p\n", root=True)
    rows = {}
    for ln in out.splitlines():
        m = re.match(r"([\d.]+) (\d+) (/.*)", ln)
        if m:
            rows[m.group(3)] = (m.group(3), int(m.group(2)), float(m.group(1)))
    return sorted(rows.values(), key=lambda r: -r[2])


@action("db.backup")
@guided("Back up a database", "Which database")
def backup(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    name = database(ui, w, db, said.get("database") or target)
    path = f"{BACKUPS}/{name}-{time.strftime('%Y%m%d-%H%M%S')}.sql.gz"
    carry_out(ui, f"Back up {name}", dump_steps(db, name, path), f"{name} is backed up in {path}.", ask=False)


@action("db.backupall")
def backup_all(ui, target=None):
    """target: the service of one database server, or all of them."""
    servers = [e for e in engines() if system.is_active(e.service) == "active" and target in (None, e.service)] or [engine(ui, service=target)]
    names, plan = [], []
    for i, db in enumerate(servers):
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() + i))         # both can have a database with the same name
        for n in [r[0] for r in databases(ui, db)]:
            plan += dump_steps(db, n, f"{BACKUPS}/{n}-{stamp}.sql.gz")[1 if names else 0:]
            names.append(n)
    if not names:
        ui.say("There are no databases to back up yet.")
        return
    carry_out(ui, "Back up all databases", plan, f"{system.many(len(names), 'database')} {'is' if len(names) == 1 else 'are'} backed up in {BACKUPS}.", ask=False)


@action("db.nightly")
def nightly(ui, target=None):
    from . import backup as b
    b.set_up(ui, what="databases")


@action("db.backups")
def backups(ui, target=None):
    rows = saved(ui)
    ui.page("Database backups, newest first", table([(time.strftime("%Y-%m-%d %H:%M", time.localtime(t)), system.gigabytes(s), p)
                                                     for p, s, t in rows], ["When", "Size", "File"], of=[backup_thing(p) for p, _, _ in rows]) or
            "There are no database backups yet. Type: back up all databases")


def backup_thing(path):
    return Thing("dbbackup", path, title=os.path.basename(path), database=database_of(path))


def database_of(path):
    """The database that a backup was made of."""
    return re.sub(r"(-before-\w+)?-\d{8}-\d{6}\.sql\.gz$", "", os.path.basename(path))


def one_backup(ui, w, target, database=None):
    """Ask for a database backup. Returns (path, size, time)."""
    rows = saved(ui)
    rows = [r for r in rows if not database or os.path.basename(r[0]).startswith(database + "-")] or rows
    texts = lines_of([(os.path.basename(p), time.strftime("%d %b %H:%M", time.localtime(t)), system.gigabytes(s)) for p, s, t in rows])
    path = w.pick("Which backup", list(zip([r[0] for r in rows], texts)), given=target, empty="There are no database backups yet.")
    return next(r for r in rows if r[0] == path)


@action("dbbackup.check")
@guided("Check a database backup", "Which backup")
def backup_look(ui, w, target=None, **said):
    path, size, made = one_backup(ui, w, target)
    ui.say("Reading all of it...")
    ok, why = look(ui, "gzip", "-t", path, root=True, timeout=1800)
    ok2, out = look(ui, "bash", "-c", f"zcat {q(path)} | grep -aE '^(CREATE TABLE|-- (MariaDB|MySQL|PostgreSQL|Dump completed))'", root=True, timeout=1800)
    count, whole = len(re.findall(r"(?m)^CREATE TABLE", out)), bool(re.search(r"(?m)^-- (Dump completed|PostgreSQL database dump complete)", out))
    ui.page(f"The backup {os.path.basename(path)}", ("It opens, and it is whole. You can restore it." if ok and whole else
                                                     "It opens, but its end is missing. Don't trust it: make a new one." if ok else "It is damaged and can't be used. Make a new one.\n\n" + why.strip())
            + "\n\n" + table([("Database", database_of(path)), ("Made", time.strftime("%d %B %Y %H:%M", time.localtime(made))), ("Size", system.gigabytes(size)),
                              ("Tables in it", str(count)), ("File", path)]), things=backup_thing(path))


@action("dbbackup.remove")
@guided("Delete a database backup", "Which backup")
def backup_remove(ui, w, target=None, **said):
    path, size, made = one_backup(ui, w, target)
    rest = [r for r in saved(ui) if database_of(r[0]) == database_of(path) and r[0] != path]
    carry_out(ui, f"Delete the backup {os.path.basename(path)}?", [Run(f"rm -f {q(path)}")], f"The backup {os.path.basename(path)} is deleted.",
              [f"It is from {time.strftime('%d %B %Y %H:%M', time.localtime(made))}, {system.gigabytes(size)}.",
               f"There {'is' if len(rest) == 1 else 'are'} {system.many(len(rest), 'other backup')} of {database_of(path)}." if rest else f"Careful: this is the only backup of {database_of(path)}.",
               "This can't be undone."], level=2, name=database_of(path), undoable=False)


@action("db.restore")
@guided("Restore a database", "Which backup", "Into which database")
def restore(ui, w, target=None, **said):
    made = made_by(ui, said["path"]) if said.get("path") else None
    db = engine(ui, w, **({"kinds": (made,)} if made else {}), service=said.get("server"))
    path = one_backup(ui, w, said.get("path"), said.get("database"))[0]
    put_back(ui, w, db, path, database_of(path))


def put_back(ui, w, db, path, old):
    """Load a dump into a database, after saving what is in it now."""
    name = w.ask("Into which database", "Put it into which database?", old, check=is_database)
    if other_kind(ui, db, path):
        return
    exists = name in [r[0] for r in databases(ui, db)]
    safe = f"{BACKUPS}/{name}-before-restore-{time.strftime('%Y%m%d-%H%M%S')}.sql.gz"
    plan = dump_steps(db, name, safe) if exists else [sql(db, f"CREATE DATABASE {db.ident(name)};", undo=f"DROP DATABASE {db.ident(name)};")]
    plan.append(Run(fill(db, name, path) if exists else f"set -o pipefail; zcat {q(path)} | ({db.load_line(name)})",
                    undo=fill(db, name, safe) if exists else None, timeout=7200, show=f"empty {name}; zcat {q(path)} | ({db.load_line(name)})" if exists else None))
    note = [f"Everything in {name} is replaced by what is in the backup.", f"What is there now is saved first: {safe}"] if exists \
        else [f"{name} isn't there yet, so it is made."]
    carry_out(ui, f"Restore {name}?", plan, f"{name} is restored.", note, level=2 if exists else 1, name=name)


# ---------- speed ----------

@action("db.busy")
def busy(ui, target=None):
    db = engine(ui)
    if db.kind == "mysql":
        s = dict(r[:2] for r in ask(ui, db, "SHOW GLOBAL STATUS;") if len(r) > 1)
        v = dict(r[:2] for r in ask(ui, db, "SHOW GLOBAL VARIABLES LIKE 'max_connections';"))
        up = max(1, int(s.get("Uptime", 1)))
        rows = [("Connected now", f"{s.get('Threads_connected')} of {v.get('max_connections')}"),
                ("Working now", s.get("Threads_running")), ("Questions per second", f"{int(s.get('Questions', 0)) / up:.1f}"),
                ("Slow questions so far", s.get("Slow_queries")), ("Most connections at once", s.get("Max_used_connections")),
                ("Running for", f"{up // 3600} hours")]
    else:
        a = ask(ui, db, "SELECT (SELECT count(*) FROM pg_stat_activity WHERE backend_type='client backend'), "
                        "current_setting('max_connections'), (SELECT count(*) FROM pg_stat_activity WHERE state='active' AND "
                        "backend_type='client backend'), (SELECT round(100.0*sum(blks_hit)/greatest(sum(blks_hit+blks_read),1),1) "
                        "FROM pg_stat_database), (SELECT sum(xact_commit+xact_rollback) FROM pg_stat_database);")[0]
        rows = [("Connected now", f"{a[0]} of {a[1]}"), ("Working now", a[2]), ("Found in memory", f"{a[3]}%"), ("Transactions so far", a[4])]
    ui.page(f"How busy is {db.name}", table(rows))


def running(ui, db):
    if db.kind == "mysql":
        return ask(ui, db, "SELECT id, user, time, REPLACE(REPLACE(LEFT(info,200),'\\n',' '),'\\t',' ') FROM information_schema.processlist "
                           "WHERE info IS NOT NULL AND info NOT LIKE '%information_schema.processlist%' ORDER BY time DESC;")
    return ask(ui, db, "SELECT pid, usename, extract(epoch FROM now()-query_start)::int, regexp_replace(left(query,200),'\\s+',' ','g') FROM "
                       "pg_stat_activity WHERE state='active' AND pid<>pg_backend_pid() ORDER BY 3 DESC;")


@action("db.running")
def show_running(ui, target=None):
    db = engine(ui)
    rows = running(ui, db)
    if not rows:
        ui.say("The database has nothing to do right now.")
        return
    i = ui.choose("What the database is doing (pick one to stop it)", lines_of([(r[1], f"{r[2]} s", r[3]) for r in rows]))
    if i is not None:
        stop = f"KILL QUERY {rows[i][0]};" if db.kind == "mysql" else f"SELECT pg_cancel_backend({rows[i][0]});"
        carry_out(ui, "Stop this question to the database?", [sql(db, stop)], "It is stopped.", [f"    {rows[i][3]}"])


@action("db.slow")
def slow(ui, target=None):
    db = engine(ui, service=target)
    if db.kind == "mysql":
        v = dict(r[:2] for r in ask(ui, db, "SHOW GLOBAL VARIABLES WHERE Variable_name IN ('slow_query_log','slow_query_log_file','datadir');"))
        if v.get("slow_query_log") != "ON":
            ui.say("Slow queries aren't remembered yet. Type: turn on slow query log")
            return
        path = os.path.join(v.get("datadir", "/var/lib/mysql"), v.get("slow_query_log_file", ""))
        ok, out = look(ui, "tail", "-n", "300", path, root=True)
        text = table([(f"{t:.1f} s", s[:300]) for t, s in slow_ones(out)[:40]], ["Took", "Question"])
    else:
        files = sorted(glob.glob("/var/log/postgresql/*.log"))
        ok, out = look(ui, "grep", "-h", "duration:", *files[-3:], root=True) if files else (False, "")
        rows = sorted(((float(m.group(1)), m.group(2)) for m in re.finditer(r"duration: ([\d.]+) ms\s+(?:statement|execute[^:]*): (.*)", out)), reverse=True)
        if not rows and ask(ui, db, "SHOW log_min_duration_statement;")[0][0] == "-1":
            ui.say("Slow queries aren't remembered yet. Type: turn on slow query log")
            return
        text = table([(f"{t / 1000:.1f} s", s[:300]) for t, s in rows[:40]], ["Took", "Question"])
    ui.page("Slow queries, slowest first", text or "No slow queries so far.")


def slow_ones(log):
    """[(seconds, question)] in the slow query log of MariaDB or MySQL, slowest first. Newer versions
    write more lines that start with # between the time and the question."""
    rows = re.findall(r"(?m)^# Query_time: ([\d.]+).*\n(?:#.*\n)*((?:(?!# ).*\n?)+)", log)
    rows = [(float(t), " ".join(x for x in s.split("\n") if not re.match(r"(use |SET timestamp)", x)).strip()) for t, s in rows]
    return sorted((r for r in rows if r[1]), reverse=True)


@action("db.slowlog")
def slow_log(ui, target=None):
    db = engine(ui)
    if db.kind == "mysql":
        folder = "/etc/mysql/mariadb.conf.d" if os.path.isdir("/etc/mysql/mariadb.conf.d") else "/etc/mysql/conf.d"
        on = dict(r[:2] for r in ask(ui, db, "SHOW GLOBAL VARIABLES LIKE 'slow_query_log';")).get("slow_query_log") == "ON"
        plan = [Put(f"{folder}/99-jpp-slow.cnf", f"[mysqld]\nslow_query_log = {0 if on else 1}\nlong_query_time = 1\n"),
                sql(db, f"SET GLOBAL slow_query_log={0 if on else 1}; SET GLOBAL long_query_time=1;",
                    undo=f"SET GLOBAL slow_query_log={1 if on else 0};")]
    else:
        on = ask(ui, db, "SHOW log_min_duration_statement;")[0][0] != "-1"
        plan = [sql(db, f"ALTER SYSTEM SET log_min_duration_statement = {-1 if on else 1000};",
                    undo=f"ALTER SYSTEM SET log_min_duration_statement = {1000 if on else -1};"),
                sql(db, "SELECT pg_reload_conf();", undo="SELECT pg_reload_conf();")]
    carry_out(ui, f"{'Stop remembering' if on else 'Remember'} slow queries?", plan,
              "Slow queries aren't remembered any more." if on else "Questions that take longer than a second are remembered from now on.")


@action("db.big")
def big(ui, target=None):
    db = engine(ui)
    if db.kind == "mysql":
        rows = ask(ui, db, "SELECT table_schema, table_name, COALESCE(data_length+index_length,0), COALESCE(table_rows,0) FROM "
                           "information_schema.tables WHERE table_schema NOT IN ('mysql','sys','information_schema','performance_schema') "
                           "ORDER BY 3 DESC LIMIT 40;")
    else:
        rows = [[d] + r for d, _, _ in databases(ui, db) for r in ask(
            ui, db, "SELECT relname, pg_total_relation_size(relid), n_live_tup FROM pg_stat_user_tables ORDER BY 2 DESC LIMIT 40;", d)]
        rows = sorted(rows, key=lambda r: -int(r[2]))[:40]
    ui.page("Biggest tables", table([(t, d, system.gigabytes(int(float(s))), n) for d, t, s, n in rows],
                                    ["Table", "Database", "Size", "Rows (about)"], of=lambda r: Thing("table", r[0], database=r[1], server=db.service)) or "There are no tables yet.")


def amcheck(ui):
    tools = sorted(glob.glob("/usr/lib/postgresql/*/bin/pg_amcheck"), key=lambda p: int(re.sub(r"\D", "", p.split("/")[4]) or 0))
    if not tools:
        ui.say("The check program of PostgreSQL (pg_amcheck) isn't here.", bad=True)
    return tools and tools[-1]


@action("db.check")
def check(ui, target=None):
    db = engine(ui)
    if db.kind == "mysql":
        tool = "mariadb-check" if system.have("mariadb-check") else "mysqlcheck"
        cmd, note = f"{tool} --all-databases --auto-repair", "Tables are checked one by one and repaired if needed. Big tables can be slow meanwhile."
    else:
        tool = amcheck(ui)
        if not tool:
            return
        cmd = "cd / && runuser -u postgres -- " + tool + " --all --install-missing"
        note = "Every table is read and checked. Nothing is changed."
    if carry_out(ui, "Check all tables?", [Run(cmd, timeout=7200)], "All tables are checked.", [note]):
        bad = [ln for ln in ui.last_output.splitlines() if ln.strip() and not re.search(r"\bOK$|up to date", ln)]
        ui.page("Check of all tables", "\n".join(bad) if bad else "No mistakes found.")


@action("db.optimize")
def optimize(ui, target=None):
    db = engine(ui)
    tool = "mariadb-check" if system.have("mariadb-check") else "mysqlcheck"
    cmd = f"{tool} --all-databases --optimize" if db.kind == "mysql" else "cd / && runuser -u postgres -- vacuumdb --all --analyze"
    carry_out(ui, "Tidy up all tables?", [Run(cmd, timeout=7200)], "The tables are tidy again.",
              ["This gives back unused space and makes searching faster. Big tables can be slow meanwhile."])


@action("db.limit")
@guided("Most connections allowed", "How many")
def limit(ui, w, target=None, **said):
    db = engine(ui, w)
    now = ask(ui, db, "SELECT @@max_connections;" if db.kind == "mysql" else "SHOW max_connections;")[0][0]
    n = w.ask("How many", f"How many connections at once? It is {now} now.", check=is_number(10, 10000))
    if db.kind == "mysql":
        folder = "/etc/mysql/mariadb.conf.d" if os.path.isdir("/etc/mysql/mariadb.conf.d") else "/etc/mysql/conf.d"
        plan = [Put(f"{folder}/99-jpp-connections.cnf", f"[mysqld]\nmax_connections = {n}\n"),
                sql(db, f"SET GLOBAL max_connections={n};", undo=f"SET GLOBAL max_connections={now};")]
        note = ["It works straight away, without a restart."]
    else:
        plan = [sql(db, f"ALTER SYSTEM SET max_connections = {n};", undo=f"ALTER SYSTEM SET max_connections = {now};"),
                Run("systemctl restart postgresql", undo="systemctl restart postgresql")]
        note = ["PostgreSQL restarts for this, so programs lose their connection for a moment."]
    carry_out(ui, f"Allow {n} connections?", plan, f"{db.name} allows {n} connections now.", note + ["Each one can use some memory."])


# ---------- Redis ----------

def redis(ui, *cmd):
    """Ask Redis something. Returns its answer."""
    if not system.unit_exists("redis-server"):
        ui.say("Redis isn't here. Type: install redis")
        raise Stop
    if system.is_active("redis-server") != "active":
        ui.say("Redis is stopped. Type: start redis-server", bad=True)
        raise Stop
    ok, out = look(ui, "redis-cli", *cmd)
    if not ok or re.search(r"NOAUTH|^ERR|WRONGPASS", out):
        ui.fail("Redis gave no answer", "Redis asks for a password, and j++ doesn't know it.\n\n" * ("NOAUTH" in out) + out, "redis-cli " + " ".join(cmd))
        raise Stop
    return out


@action("redis.status")
def redis_status(ui, target=None):
    s = dict(ln.split(":", 1) for ln in redis(ui, "info").splitlines() if ":" in ln)
    keys = sum(int(n) for n in re.findall(r"keys=(\d+)", " ".join(v for k, v in s.items() if re.fullmatch(r"db\d+", k))))
    top = int(s.get("maxmemory", 0))
    saved_at = int(s.get("rdb_last_save_time", 0))
    ui.page("Redis", table([("Now", "running"), ("Version", s.get("redis_version", "-")), ("Memory in use", system.gigabytes(int(s.get("used_memory", 0)))),
                            ("Most memory allowed", system.gigabytes(top) if top else "no limit"), ("Keys", f"{keys:,}"), ("Clients connected", s.get("connected_clients", "-")),
                            ("Questions per second", s.get("instantaneous_ops_per_sec", "-")), ("Last saved to disk", time.strftime("%d %b %H:%M", time.localtime(saved_at)) if saved_at else "-"),
                            ("Running for", f"{int(s.get('uptime_in_seconds', 0)) // 3600} hours")]), things=Thing("dbserver", "redis-server", title="Redis"))


@action("redis.clients")
def redis_clients(ui, target=None):
    rows = [dict(p.split("=", 1) for p in ln.split() if "=" in p) for ln in redis(ui, "client", "list").splitlines()]
    ui.page("Connected to Redis now", table([(r.get("addr", "-"), r.get("name") or "-", f"{r.get('age', '?')} s", f"{r.get('idle', '?')} s", r.get("cmd", "-")) for r in rows if r],
                                            ["From", "Name", "Connected for", "Quiet for", "Last question"]), things=Thing("dbserver", "redis-server", title="Redis"))


@action("redis.save")
def redis_save(ui, target=None):
    redis(ui, "ping")
    carry_out(ui, "Save Redis to disk", [Run("out=$(redis-cli save); echo \"$out\"; test \"$out\" = OK", root=False)], "Everything in Redis is on the disk now.", ask=False)


@action("redis.flush")
def redis_flush(ui, target=None):
    keys = sum(int(n) for n in re.findall(r"keys=(\d+)", redis(ui, "info", "keyspace")))
    if not keys:
        ui.say("Redis is empty already.")
        return
    carry_out(ui, "Delete everything in Redis?", [Run("out=$(redis-cli flushall); echo \"$out\"; test \"$out\" = OK", root=False)], "Redis is empty.",
              [f"{system.many(keys, 'key')} {'is' if keys == 1 else 'are'} deleted. Programs that keep logins or shopping carts there forget them.", "This can't be undone."],
              level=2, name="redis", undoable=False)
