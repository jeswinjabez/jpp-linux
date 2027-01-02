"""An opened database. What is typed there is SQL (or, for Redis and MongoDB, their own language) and goes to it exactly as
it was typed. What only reads runs at once. What changes something is asked first. Nothing else in j++ changes what is
inside a database: plain English and the right mouse button are for the server around it.
"""
import os
import re
import select
import shlex
import subprocess
import time

from . import history, query, system
from .steps import ACTIONS, Run, action, carry_out, guided, lines_of, look, need, q, table
from .theme import S
from .things import Thing

BACKUPS = "/var/backups/jpp/databases"
MOST_ROWS = 500

# ---------- is it SQL? ----------

READS = ("select", "show", "explain", "describe", "desc", "with", "values", "table", "checksum")
THINGS = r"(?:or replace |unique |temporary |temp |global |local |unlogged |materialized |recursive |fulltext |spatial |clustered |aggregate |definer\s*=\s*\S+ |algorithm\s*=\s*\w+ |sql security \w+ |foreign |event |procedural |trusted |access |text search |virtual |constraint |default |large |operator )*" \
         r"(?:tables?|index|view|trigger|sequence|type|function|procedure|database|schema|user|role|group|event|extension|server|tablespace|publication|subscription|policy|rule|domain|aggregate|collation|conversion|cast|class|family|operator|statistics|language|routine|package|wrapper|method|privileges|mapping|object|configuration|dictionary|parser|template|transform|logfile|system|owned|prepare)\b\s*(?:\S|$)"
SHOWN = r"(?:full |global |session |extended |local |all )*(?:tables?|databases|schemas|columns|fields|index(?:es)?|keys|create|variables|status|processlist|triggers|engines?|events|functions?|procedure|package|grants|plugins?|privileges|warnings|errors|count|binary|master|slave|slaves|replicas?|relaylog|binlog|all|open|collation|character|charset|profiles?|explain|search_path|server_version|port|timezone|ssl|fsync|transaction|is_superuser|[a-z]+_[\w.]+)\b"
NAME = r"[\w.$`\"\[\]-]+"
# The word that SQL starts with, and what comes behind it. A sentence like "show me the tables" has something else there.
STARTS = {
    "select": r"\S", "with": r"\w+.*\bas\b", "values": r"\(|row\b", "table": rf"{NAME}(?: (?:order|limit)\b.*)?$", "show": SHOWN, "explain": r"(select|insert|update|delete|replace|with|table|analyze|analyse|verbose|extended|partitions|format|for|merge|\(|[\w`.]+$)",
    "describe": r"\S+(?: \S+)?$", "desc": r"\S+(?: \S+)?$", "checksum": r"tables?\b",
    "insert": r"(?:low_priority |delayed |high_priority |ignore )*into\b", "update": r".*\bset\b", "delete": r"(?:low_priority |quick |ignore )*(?:from\b|.+\bfrom\b.+\bwhere\b)", "replace": r"into\b", "truncate": r"\S+", "merge": r"into\b",
    "create": THINGS, "alter": THINGS, "drop": THINGS, "rename": r"(?:tables?|user)\b", "comment": r"on\b", "security": r"label\b",
    "analyze": rf"(?:(?:no_write_to_binlog |local )?table\b|verbose\b|\(|(?:format\s*=\s*\w+\s+)?(?:select|with|insert|update|delete|replace)\b.+|{NAME}(?:\s*\(.*\))?$)", "analyse": rf"{NAME}", "optimize": r"(?:no_write_to_binlog |local )?table\b", "repair": r"(?:no_write_to_binlog |local )?table\b", "check": r"tables?\b",
    "vacuum": rf"(?:$|full\b|verbose\b|freeze\b|analy[sz]e\b|\(|{NAME}$)", "reindex": r"\S", "cluster": rf"(?:$|{NAME})", "refresh": r"materialized\b", "checkpoint": r"$",
    "grant": r".+\b(?:on|to)\b", "revoke": r".+\bfrom\b", "set": rf"(?:global|session|persist|persist_only|local|@@?[\w.]+|names|role|transaction|password|default|constraints|character|charset|statement|{NAME}\s*(?:=|\bto\b))", "reset": r"(?:master|slave|replica|query cache|all|persist|session|role|[a-z]+_\w+)\b", "flush": r"(?:no_write_to_binlog |local )*(?:tables?|privileges|logs|hosts|status|binary|engine|error|general|slow|relay|query|user_resources|ssl|userstat|optimizer_costs)\b",
    "call": r"\w", "do": r"[\$'(\w]", "execute": r"\w", "prepare": r"\w+\s+(?:from|as|\()", "deallocate": r"\w", "declare": r"\w+ .*cursor\b", "fetch": r".*\b(?:from|in)\b", "close": r"[\w]+$", "handler": r"\w+ (?:open|read|close)\b",
    "begin": r"(?:$|work\b|transaction\b|isolation\b|read\b|not atomic\b)", "start": r"(?:transaction|slave|replica|all slaves|group_replication)\b", "stop": r"(?:slave|replica|all slaves|group_replication)\b", "commit": r"(?:$|work\b|and\b|prepared\b|transaction\b)", "rollback": r"(?:$|work\b|to\b|and\b|prepared\b|transaction\b)", "abort": r"$", "end": r"(?:$|transaction$|work$)",
    "savepoint": r"\w+$", "release": r"savepoint\b", "xa": r"\w", "lock": r"(?:tables?\b.+|\S+ in .* mode)", "unlock": r"tables?$", "purge": r"(?:binary|master) logs\b", "kill": r"(?:hard |soft )?(?:query |connection )?(?:id )?(?:\d+|user\b.*)$",
    "load": r"(?:data|xml|index)\b", "copy": r".+\b(?:from|to)\b.*(?:'|stdin|stdout|program)", "import": r"foreign schema\b", "change": r"(?:master|replication)\b", "install": r"(?:plugin|soname)\b", "uninstall": r"(?:plugin|soname)\b", "notify": r"\w+", "listen": r"\w+$", "unlisten": r"\S+$", "discard": r"\w+$",
    "use": r"[`\w-]+$", "cache": r"index\b", "pragma": r"\w", "attach": r"\S", "detach": r"\S"}
# What only counts as long as the same line to the database stays open.
IN_ONE_LINE = re.compile(r"(?is)^(?:begin\b(?!\s+not\b)|start\s+transaction|commit\b(?!\s+prepared)|rollback\b(?!\s+prepared)|abort$|end\b|savepoint|release\s|set\s+(?!global\b|persist|password|default\s+role|@@global)|lock\s|unlock\s|create\s+(?:or\s+replace\s+)?(?:global\s+|local\s+)?temp(?:orary)?\s|prepare\b(?!\s+transaction)|execute\s|deallocate|declare\s|fetch\s|close\s|handler\s|listen\s|unlisten\s|discard\s|reset\s+(?!master|slave|replica|query|persist)|xa\s)")
# The database server itself, not what is in this database: a copy of the database would not bring it back.
ABOUT_SERVER = re.compile(r"(?is)^(?:grant|revoke|set|reset|flush|purge|kill|install|uninstall|change|start|stop|analy[sz]e|optimize|repair|check|vacuum|reindex|cluster|checkpoint|cache|notify|alter\s+system"
                          r"|(?:create|alter|drop|rename)\s+(?:or\s+replace\s+)?(?:user|role|group|server|database|tablespace|publication|subscription|logfile|resource|default\s+role)|alter\s+default\s+privileges|drop\s+owned|comment\s+on\s+(?:role|database|tablespace)|(?:commit|rollback)\s+prepared)\b")
# Functions of PostgreSQL that do something, though they stand behind SELECT.
DOES = re.compile(r"(?i)\b(?:pg_(?:terminate_backend|cancel_backend|reload_conf|rotate_logfile|switch_wal|promote|wal_replay_(?:pause|resume)|(?:create|drop|copy|advance)\w*_slot|replication_slot_advance|logical_slot_get\w*|logical_emit_message|stat_(?:statements_)?reset\w*|create_restore_point|backup_(?:start|stop)|log_backend_memory_contexts|prewarm|import_system_collations)|setval|nextval|lo_\w+|dblink_exec|set_config)\s*\(")


def sql_word(line, nearly=False):
    """The SQL word a line starts with, when it reads like SQL and not like a sentence. nearly: also "selct * from stock"."""
    m = re.match(r"\(*\s*(\w+)\b\s*(.*)", line.strip().rstrip("; "), re.S)
    word = m.group(1).lower() if m else ""
    if nearly and word not in STARTS and len(word) > 3 and re.search(r"\b(from|into|set|table)\b|[*=(]", m.group(2), re.I):
        word = query.near(word, {w: w for w in STARTS if len(w) > 4})
    return word if word in STARTS and re.match(STARTS[word], m.group(2), re.I | re.S) else None


OF_PSQL = re.compile(r"\\(?:d\w*[S+]*|l\+?|sf\+?|sv\+?|copy|conninfo|encoding|h|dt|errverbose)(?=\s|$)", re.I)


A_FILE = re.compile(r"(?i)^(?:source\s+|\\i[r]?\s+|\\\.\s*|\.read\s+)(\S.*)$")            # source FILE, \i FILE, .read FILE: run the SQL that is in it
SAVE_AS = re.compile(r"(?i)^save (?:(?:this |the |my )?(?:question|query) )?as ([\w-]+(?: +[\w-]+)*)$")


def is_command(line, nearly=False):
    """Does this line belong to the opened database?"""
    return bool(sql_word(line, nearly) or OF_PSQL.match(line.strip()))


def on_the_server(line):
    """Real SQL that was typed outside a database, like ALTER TABLE orders ADD COLUMN note text. A question with SELECT can
    be one to the server itself (query.py), and "create user anita" is plain English."""
    word = sql_word(line)
    if not word or OF_PSQL.match(line.strip()):
        return bool(OF_PSQL.match(line.strip()))
    text = " ".join(line.split()).rstrip("; ")
    if word in ("select", "with", "values", "show", "describe", "desc", "kill", "use", "do", "check", "close", "begin", "end", "abort", "start", "stop", "lock", "unlock", "execute", "notify", "listen", "attach", "detach", "import", "reset", "set", "call", "analyze", "analyse", "table", "discard", "fetch", "cluster", "load", "repair", "cache", "xa", "pragma", "unlisten"):
        sure = {"select": r"(?i)select .+ from |select .*\(", "with": r"(?i)with \w+ as \(", "values": r"(?i)values ?\(", "show": r"(?i)show (?:create (?:table|view|procedure|function|database)|columns from|index(?:es)? (?:from|on)|keys from|full tables|table status|engine |engines|triggers|events|grants|variables|(?:global|session) \w+|binary logs|master status|(?:slave|replica) status|processlist|procedure status|function status|plugins)\b", "start": r"(?i)start (?:transaction|slave|replica|all slaves)$", "stop": r"(?i)stop (?:slave|replica|all slaves)$",
                "begin": r"(?i)begin(?: work| transaction)?$", "lock": r"(?i)lock tables? \S+ (?:read|write|in)\b", "unlock": r"(?i)unlock tables$", "set": r"(?i)set (?:global|session|persist|names|role|password|@@?\w+|\w+ ?= ?\S)", "call": r"(?i)call [\w.`]+ ?\(", "analyze": r"(?i)analyze (?:table|verbose|select|with|format ?= ?\w+) ", "load": r"(?i)load data ", "repair": r"(?i)repair table ", "check": r"(?i)check table ", "do": r"(?i)do (?:\$\$|\$\w+\$|')", "import": r"(?i)import foreign schema ", "table": r"(?i)table \w+;$",
                "reset": r"(?i)reset (?:master|slave|replica|query cache)$", "xa": r"(?i)xa (?:start|end|prepare|commit|rollback|recover)", "describe": r"(?i)describe [\w.`]+$", "desc": r"(?i)desc [\w.`]+$", "execute": r"(?i)execute \w+(?: using |\()", "cluster": r"(?i)cluster \w+ using ", "fetch": r"(?i)fetch (?:next|all|forward|\d+) .*from "}.get(word)
        return bool(sure and re.match(sure, line.strip() if word == "table" else text))
    if word in ("create", "alter", "drop", "rename", "truncate", "update", "delete", "comment", "copy", "vacuum", "reindex", "purge", "flush", "grant", "revoke", "optimize"):
        from . import match
        if re.match(r"(?i)create (?:database|schema|user|role) ", text) and not re.search(r"[=;'\"`(]", line) and match.understand(line):
            return False                    # "create database shop2 with its own user"
        return as_sql(word, text)
    return True


def as_sql(word, text):
    """Tells "CREATE INDEX i ON orders (city)" from "create a user", "delete table orders" and "update everything"."""
    low = text.lower()
    said = {"create": r"create (?:or replace |unique |temporary |temp |materialized |unlogged |recursive |fulltext |spatial )*(?:table (?:if not exists )?[\w.`\"]+ ?(?:\(|as\b|like\b|partition\b)|(?:index|view|trigger|sequence|type|function|procedure|event|extension|schema|publication|subscription|policy|tablespace|server|domain|rule|role|database|foreign table)\b ?(?:if not exists |concurrently )?[\w.`\"]+.*(?:\bon\b|\bas\b|\(|\bfor\b|\bbefore\b|\bafter\b|\bstart\b|\bwith\b|\bowner\b|\bcharacter set\b|\blocation\b|\bschedule\b)|(?:extension|schema) (?:if not exists )?\w+$|user .+(?:identified by|password '|@'))",
            "alter": r"alter (?:table|index|view|materialized view|sequence|type|function|procedure|database|schema|user|role|event|extension|system|default|publication|subscription|policy|tablespace|server|domain|foreign table) (?:if exists |only )?\S+.* (?:add|drop|alter|modify|change|rename|set|reset|owner|engine|enable|disable|convert|auto_increment|comment|with|password|identified|account|require|attach|detach|order|force|partition|character|connection|restart|increment|refresh|attribute|discard|import|validate|reorganize|coalesce|exchange|update|nologin|login|valid|row_format)\b",
            "drop": r"drop (?:temporary |materialized |foreign )*(?:table|index|view|trigger|sequence|type|function|procedure|event|extension|schema|publication|subscription|policy|tablespace|server|domain|rule|role|owned)\b(?: if exists| concurrently)? [\w.`\", ]+(?: on \S+| cascade| restrict| by \S+|\(.*\))*$",
            "rename": r"rename (?:tables? \S+ to \S+|user \S+@\S+ to )", "truncate": r"truncate (?:table )?[\w.`\"]+(?: cascade| restart identity| continue identity)*$", "update": r"update (?:only )?[\w.`\"]+(?: \w+)? set [\w.`\"]+ ?=", "delete": r"delete from [\w.`\"]+(?: \w+)?(?: where .*(?:[=<>(]| in | like | is | between ).*| using .*|$)",
            "comment": r"comment on \w+ \S+.* is ", "copy": r"copy (?:\(.+\)|[\w.]+(?: ?\(.*\))?) (?:from|to) (?:'|std|program)", "vacuum": r"vacuum(?: full| verbose| freeze| analyze| \(.*\))+(?: \S+)?$", "reindex": r"reindex (?:\(.*\) )?(?:table|index|database|schema|system)\b", "purge": r"purge (?:binary|master) logs (?:to|before) ", "flush": r"flush (?:privileges|tables|logs|hosts|status|binary logs)", "optimize": r"optimize table \S+$",
            "grant": r"grant .+ (?:on .+ )?to \S+", "revoke": r"revoke .+ (?:on .+ )?from \S+"}[word]
    if not re.match(said, low):
        return False
    if word in ("grant", "revoke"):             # "grant anita access to shop" is plain English
        return bool(re.search(r"\b(?:select|insert|update|delete|all|usage|execute|connect|create|references|trigger|process|super|reload|replication|temporary|option|privileges|index|alter|drop|event|file|references)\b.* on ", low)) or bool(re.match(r"(?:grant|revoke) \w+ (?:to|from) \w+$", low)) and text.split()[0].isupper()
    if word in ("drop", "truncate", "optimize") or low.startswith(("create extension", "create schema")):            # "drop table orders" is SQL, "create schema archive in crm" isn't
        return True
    return True


def bare(text):
    """SQL without what stands in quotes and in comments, to look at its words."""
    return re.sub(r"\$(\w*)\$.*?\$\1\$|'(?:[^'\\]|''|\\.)*'|\"(?:[^\"]|\"\")*\"|`[^`]*`|/\*.*?\*/|--\s[^\n]*", " x ", text, flags=re.S)


def statements(text):
    """The statements of a line with ; between them. The body of a procedure stays in one piece."""
    if re.match(r"(?is)\s*(?:create|alter)\s.*?\b(?:procedure|function|trigger|event|package)\b.*\bbegin\b|\s*begin\s+not\s+atomic", bare(text)):
        return [text]
    out, start = [], 0
    for m in re.finditer(r"\$(\w*)\$.*?\$\1\$|'(?:[^'\\]|''|\\.)*'|\"(?:[^\"]|\"\")*\"|`[^`]*`|/\*.*?\*/|--\s[^\n]*|(;)", text, re.S):
        if m.group(2):
            out.append(text[start:m.start()])
            start = m.end()
    return [t.strip() for t in out + [text[start:]] if t.strip()]


# ---------- one line that stays open ----------

class Session:
    """The same line to the database for several statements: BEGIN, SET, LOCK TABLES and temporary tables only count there."""

    def __init__(self, db, name):
        self.db, self.name, self.busy, self.locks = db, name, False, False
        self.rows, self.cells = ("\n", "\t") if db.kind == "mysql" else ("\x1e", "\x1f")
        cmd = [c for c in db.cmd(name) if c not in ("-N", "-t")]
        if db.kind == "mysql":
            cmd[1:1] = ["--force", "--unbuffered"]
        else:
            cmd = [c for c in cmd if c != "ON_ERROR_STOP=1"]
            cmd.pop(cmd.index("-v"))
            cmd += ["-P", "footer=off", "-F", "\x1f", "-R", "\x1e"]
        cut = cmd.index("psql") if "psql" in cmd else 0
        cmd = (["sudo", "-n"] if os.geteuid() != 0 else []) + cmd[:cut] + ["stdbuf", "-o0", "-e0"] + cmd[cut:]
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def send(self, text, timeout=7200):
        """(worked, answer)"""
        mark = f"jpp{time.monotonic_ns()}"
        end = f"SELECT '{mark}' AS {mark};\n" if self.db.kind == "mysql" else f"\\echo {mark}\n"
        try:
            self.p.stdin.write((delimited(self.db, text) + end).encode())
            self.p.stdin.flush()
        except OSError:
            return False, "The line to the database is closed."
        got, until = b"", time.monotonic() + timeout
        last = (f"{mark}\n{mark}\n" if self.db.kind == "mysql" else f"{mark}\n").encode()
        while not got.endswith(last):
            if not select.select([self.p.stdout], [], [], max(0, until - time.monotonic()))[0]:
                self.close()
                return False, "It took too long."
            more = os.read(self.p.stdout.fileno(), 65536)
            if not more:
                break
            got += more
        out = got.decode(errors="replace").removesuffix(last.decode())
        bad = re.search(r"(?m)^(?:psql:.*?)?(?:ERROR|FATAL|ERROR \d+.*?):", out) or re.search(r"(?m)^(?:--------------\n.*\n)?ERROR \d+", out)
        return not bad, out

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(3)
        except (OSError, subprocess.TimeoutExpired):
            self.p.terminate()


def delimited(db, text):
    """What the client program gets. A procedure has ; inside, so it ends with something else."""
    if db.kind == "mysql" and ";" in bare(text):
        return f"DELIMITER $jpp$\n{text}\n$jpp$\nDELIMITER ;\n"
    return f"{text}\n;\n"


# ---------- the page ----------

HOW = ("Inside a database it goes with SQL", "Here it is SQL", "It is a command of Redis", "Here it is a command of Redis", "Type SQL here")


def stay_open(ui, draw, takes, send):
    """A page that stays: what is typed there and reads like its language goes to it, and it is drawn again."""
    while True:
        draw()
        if not takes(str(ui.pending or "")):
            if not ui.pending and ui.msg.startswith(HOW):
                ui.msg = ""                                 # how it looks in here says nothing outside
            return
        while takes(str(ui.pending or "")):                 # also typed under an answer
            line, ui.pending, ui.msg, ui.details = ui.pending, None, "", None
            form, ui.form = ui.form, None                   # Esc on "Are you sure?" comes back here, not to the form
            try:
                send(line)
            finally:
                ui.form = form
        if ui.pending:
            return


@action("db.tables")
@guided("What's in a database", "Which database")
def tables(ui, w, target=None, **said):
    from . import databases as d
    db = d.engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    name = d.database(ui, w, db, said.get("database") or target)
    opened(ui, db, name, said.get("sql", ""), said.get("hint", ""))


def opened(ui, db, name, typed="", hint=""):
    """The page of an opened database. typed: SQL that was typed before it was open. hint: how its SQL looks."""
    from . import inside, match
    place = {"name": name, "session": None}
    ui.prefill = typed
    ui.opened(f"Opened the database {name}", f"sudo -u postgres psql {q(name)}" if db.kind == "postgres" else f"sqlite3 {q(name)}" if db.kind == "sqlite" else f"sudo {db.client} {q(name)}")
    if hint:
        ui.say(hint)

    def draw():
        from .databases import tables_of
        session = place["session"]
        status = [(waiting(session), "warn")] if session else "health"
        rows = tables_of(ui, db, place["name"])
        plain = {t: t if re.fullmatch(r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)?", t) else name_ for t, _, _, name_ in rows}
        ui.page(f"Tables in {place['name']}", table([(t, n, system.gigabytes(s)) for t, n, s, _ in rows], ["Table", "Rows (about)", "Size"],
                                                    of=lambda r: Thing("table", r[0], database=place["name"], server=db.service, path=place["name"] if db.kind == "sqlite" else None, sql=plain.get(r[0])))
                or "This database is empty.", status=status)

    def in_words(line):
        """Plain English about what is in this database, like "add a column to orders": how that looks in SQL, or "".
        Plain English doesn't change what is in a database."""
        if db.kind == "sqlite" or is_command(line, True) or match.place(line)[0] or SAVE_AS.match(line) or A_FILE.match(line):
            return ""
        from .app import DB_JOBS
        if any(a.startswith((*DB_JOBS, "backup.")) for _, a, _ in match.understand(line)[:1]) or match.named(line):
            return ""
        found = inside.about(ui, line, here=True)
        here = next((r for r in found.rows if r[0].service == db.service and r[1] == place["name"]), (db, place["name"], "") if found.who and not found.base else None)
        if not here or not (found.deep or here[2] and not found.everyday) or inside.server_job(found, line):
            return ""
        return "Inside a database it goes with SQL. " + (inside.hint(db, line, here[2], place["name"], inside.written(ui, db, found.user)) or "Type SQL here.").replace("Here it is SQL, like:", "Here, like:")

    def send(line):
        text = line.strip()
        if in_words(text):
            ui.say(in_words(text))
            return
        if A_FILE.match(text):
            run_file(ui, db, place["name"], A_FILE.match(text).group(1).strip().rstrip(";").strip("'\""))
            return
        if SAVE_AS.match(text):
            if place.get("asked"):
                ACTIONS["dbquery.save"](ui, None, database=place["name"], server=db.service, sql=place["asked"], name=re.sub(r"\s+", "-", SAVE_AS.match(text).group(1)))
            else:
                ui.say("Ask a question first, like: SELECT * FROM orders. After that you can type: save as NAME", bad=True)
            return
        word = sql_word(text, True)
        if not OF_PSQL.match(text) and word != sql_word(text):
            ui.say(f"Nothing was sent. The first word looks like {word}, and a database needs it spelled right.", bad=True)
            return
        parts = [text] if text.startswith("\\") else statements(text)
        again = AGAIN.match("; ".join(parts))
        if again and again.group(1).lower() == again.group(2).lower() == place["name"].lower() and db.kind != "sqlite" or db.kind == "postgres" and AGAIN_PUBLIC.match("; ".join(parts)):
            leave(ui, place)
            make_empty(ui, db, place["name"], "; ".join(parts))
            return
        for part in parts:
            if not typed_sql(ui, db, place["name"], part, place):
                return
            if sql_word(part) in ("select", "with", "show", "table", "values"):
                place["asked"] = part
            if ui.pending:
                return
    try:
        stay_open(ui, draw, lambda line: is_command(line, True) or bool(A_FILE.match(line.strip()) or SAVE_AS.match(line.strip()) or line.strip() and in_words(line.strip())), send)
    finally:
        leave(ui, place)


# "DROP DATABASE shop; CREATE DATABASE shop;" in one line: how a database is emptied.
AGAIN = re.compile(r"(?is)^drop\s+(?:database|schema)\s+(?:if\s+exists\s+)?[`\"]?([\w$-]+)[`\"]?(?:\s+with\s*\(\s*force\s*\))?\s*;\s*create\s+(?:database|schema)\s+(?:if\s+not\s+exists\s+)?[`\"]?([\w$-]+)[`\"]?[^;]*$")


# The same for PostgreSQL, where a database can't drop itself: DROP SCHEMA public CASCADE; CREATE SCHEMA public; and who may use it.
AGAIN_PUBLIC = re.compile(r'(?is)^drop\s+schema\s+(?:if\s+exists\s+)?"?public"?\s+cascade\s*;\s*create\s+schema\s+(?:if\s+not\s+exists\s+)?"?public"?(?:\s+authorization\s+[^;]+)?(?:\s*;\s*(?:grant|alter)\s[^;]*\bschema\s+"?public"?\b[^;]*)*\s*;?\s*$')


def make_empty(ui, db, name, text):
    """The database goes and comes back empty. It is one change, so it is asked once, and undo puts all of it back."""
    from . import databases as d
    safe = f"{BACKUPS}/{name}-before-sql-{time.strftime('%Y%m%d-%H%M%S')}.sql.gz"
    if AGAIN_PUBLIC.match(text):
        step = Run(db.cmd(name), data=f"SET client_min_messages = warning;\nBEGIN;\n{text};\nCOMMIT;\n", show=f"{db.client}: {text}", undo=d.fill(db, name, safe), timeout=3600)
        carry_out(ui, f"Run this in the database {name}?", d.dump_steps(db, name, safe) + [step], f"The schema public of {name} is empty.",
                  ["This changes your real data, exactly as you typed it: everything in the schema public goes. That is where the tables are, unless you made another schema.",
                   f"The whole database is saved first, in {safe}. Undo puts all of it back as it was then."], level=2, name=name, log=f"SQL in {name}: {text[:80]}")
        return
    step = Run(db.cmd(), data=text + ";\n", show=f"{db.client}: {text}", timeout=3600)
    step.undo = [d.in_shell(db, f"DROP DATABASE IF EXISTS {db.ident(name)};")] + [d.in_shell(db, line) for line in d.making(ui, db, name)] + [f"set -o pipefail; zcat {q(safe)} | ({db.load_line(name)})"]
    carry_out(ui, f"Run this in the database {name}?", d.dump_steps(db, name, safe) + [step], f"{name} is empty.",
              ["This changes your real data, exactly as you typed it: everything in it goes, and the empty database comes back.", f"The whole database is saved first, in {safe}. Undo puts all of it back as it was then."], level=2, name=name, log=f"SQL in {name}: {text[:80]}")


def run_file(ui, db, name, path):
    """source FILE: everything in the file, after a copy of the whole database."""
    from . import databases as d
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(path):
        ui.say(f"There's no file called {path}.", bad=True)
        return
    base = os.path.basename(name)
    safe = f"{BACKUPS}/{base}-before-sql-{time.strftime('%Y%m%d-%H%M%S')}.sql.gz"
    cat = "zcat" if path.endswith(".gz") else "cat"
    carry_out(ui, f"Run {os.path.basename(path)} in the database {base}?", d.dump_steps(db, name, safe) + [Run(f"set -o pipefail; {cat} {q(path)} | ({db.load_line(name)})", undo=d.fill(db, name, safe), show=f"{db.client}: source {path}", timeout=36000)], f"Everything in {os.path.basename(path)} ran in {base}.",
              ["This changes your real data, exactly as it stands in the file.", f"The whole database is saved first, in {safe}. Undo puts all of it back as it was then."], log=f"SQL file in {base}: {path}")


def waiting(session):
    return "Changes are open: COMMIT keeps them, ROLLBACK takes them back" if session.busy else "Tables are locked until you type UNLOCK TABLES or leave" if session.locks else "What you set counts until you leave this database"


def leave(ui, place):
    session, place["session"] = place["session"], None
    if not session:
        return
    if session.busy:
        pending, ui.pending = ui.pending, None
        i = ui.choose("The changes are still open", ["Keep them (COMMIT)", "Take them back (ROLLBACK)"])
        ok, out = session.send("COMMIT" if i == 0 else "ROLLBACK", 600)
        ui.say(("The changes are kept." if i == 0 else "The changes are taken back.") if ok else out.strip(), bad=not ok)
        ui.pending = ui.pending or pending
    session.close()


# ---------- one statement ----------

def typed_sql(ui, db, name, text, place=None):
    """Send it to the database exactly as it was typed. True when it worked. What only reads runs at once, and the
    database itself refuses to write then. What changes something is asked first, after a copy of the whole database."""
    place = place if place is not None else {"name": name, "session": None}
    text = text.strip().rstrip("; \n")
    tall = db.kind == "mysql" and text.endswith(("\\G", "\\g"))
    text = text[:-2].rstrip() if tall else text
    if text.startswith("\\"):
        return of_psql(ui, db, name, text)
    word, inner = sql_word(text), bare(text)
    if re.search(r"\0", text) or "\\" in inner and db.kind == "mysql":
        ui.say("That one can't be sent from here: \\ is for the client program. Type: type SQL yourself", bad=True)
        return False
    if word == "use" and db.kind == "mysql":
        return switch(ui, db, text.split()[1].strip("`"), place)
    if word == "analyze" and re.match(r"(?is)analyze\s+(?:format\s*=\s*\w+\s+)?(?:select|with)\b", inner.strip()):
        word = "explain"                # MariaDB: runs the question, and says how long each part took
    if place["session"] or IN_ONE_LINE.match(inner.strip()):
        return in_session(ui, db, name, text, inner, word, place)
    if reads(db, word, inner, text):
        done = ask_rows(ui, db, name, text, word, tall)
        if done is not None:
            return done
    return change(ui, db, name, text, inner, word)


def reads(db, word, inner, text):
    """Does it only look? What it can't tell, the database says: it runs in a transaction that may only read."""
    if word not in READS:
        return False
    if re.search(r"\binto\s+(outfile|dumpfile|@|\w)", inner, re.I) and word == "select" or DOES.search(inner) or re.search(r"/\*M?!", text):
        return False
    if db.kind == "postgres" and ("\\'" in text or re.search(r"/\*(?:(?!\*/).)*/\*", text, re.S)):
        return False                    # PostgreSQL reads \' and /* /* */ differently than others do: better ask
    return not (word == "explain" and re.search(r"(?i)\banaly[sz]e\b.*\b(insert|update|delete|merge|replace|create|refresh|execute)\b", inner))


def ask_rows(ui, db, name, text, word, tall=False):
    """Run something that only looks. None when it wants to change something after all."""
    if db.kind == "mysql":
        data = f"SET SESSION TRANSACTION READ ONLY; SET SESSION sql_select_limit={MOST_ROWS + 1}; {text}\n;"
        cmd = [c for c in db.cmd(name) if c != "-N"]
    elif db.kind == "sqlite":
        data, cmd = f"{text}\n;", ["sqlite3", "-readonly", "-header", "-separator", "\x1f", "-newline", "\x1e", name]
    else:
        ask_it = f"DECLARE jpp_c NO SCROLL CURSOR FOR\n{text}\n;\nFETCH {MOST_ROWS + 1} FROM jpp_c;" if word in ("select", "with", "values", "table") else f"{text}\n;"
        data = f"SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY;\nBEGIN;\n{ask_it}\nROLLBACK;"
        cmd = [c for c in db.cmd(name) if c != "-t"] + ["-P", "footer=off", "-F", "\x1f", "-R", "\x1e"]
    ok, out = look(ui, *cmd, root=getattr(db, "root", True), data=data, timeout=120)
    if not ok:
        if re.search(r"read-only transaction|READ ONLY transaction|readonly database", out):
            return None
        ui.fail(f"{db.name} says", out.replace("LINE 2: ", "") + in_its_words(db, text, name))
        return False
    line, cell = ("\n", "\t") if db.kind == "mysql" else ("\x1e", "\x1f")
    show_rows(ui, text, out, line, cell, name, tall)
    return True


# The words of MariaDB, and how PostgreSQL says the same.
OTHER_WORDS = [(r"show (full )?tables", "\\dt"), (r"show (databases|schemas)", "\\l"), (r"(describe|desc|show (full )?columns (from|in)) (\S+)", "\\d {t}"), (r"show (index|indexes|keys) (from|in|on) (\S+)", "\\d {t}"), (r"show create table (\S+)", "\\d {t}"),
               (r"show processlist|show full processlist", "select pid, usename, state, query from pg_stat_activity"), (r"show triggers", "select tgname, tgrelid::regclass from pg_trigger where not tgisinternal"), (r"show grants.*", "\\dp"), (r"show variables.*", "show all"), (r"show (procedure|function) status", "\\df"), (r"show status", "select * from pg_stat_database")]


def in_its_words(db, text, name):
    if db.kind != "postgres":
        return ""
    for pattern, said in OTHER_WORDS:
        if re.fullmatch(pattern, " ".join(text.lower().split())):
            return f"\n\nThat is how MariaDB says it. In PostgreSQL, type: {said.format(t=text.split()[-1])}"
    return ""


def show_rows(ui, text, out, line, cell, name, tall=False):
    """The answer of a database as a page."""
    out = out.strip("\n")
    rows = [ln.split(cell) for ln in out.split(line)] if out else []
    if rows and rows[-1] == [""]:
        rows.pop()
    heads, rows = (rows[0], rows[1:]) if rows else ([], [])
    more = len(rows) > MOST_ROWS
    whole = [[c.replace("\\n", "\n").replace("\\t", "\t") if line == "\n" else c for c in r] for r in rows[:MOST_ROWS]]
    if len(whole) == 1 and any(len(c) > 200 or "\n" in c for c in whole[0]):           # how a table was made, a plan, a report: all of it
        shown = "\n\n".join((f"{h}\n" if len(whole[0]) > 1 else "") + c for h, c in zip(heads, whole[0]))
    else:
        rows = [[" ".join(c.split())[:200] if len(heads) > 1 else c.replace("\n", " ") for c in r] for r in whole]
        shown = table(rows, heads)
        if rows and (tall or len(heads) > 1 and max(map(len, shown.split("\n"))) > ui.scr.getmaxyx()[1] - 4):            # too wide: one value per line
            shown = "\n\n".join(f"Row {n}\n" + "\n".join("  " + ln for ln in lines_of(list(zip(heads, r)))) for n, r in enumerate(rows, 1))
    ui.page("Answer", f"{text}\n\n" + (shown or "Nothing fits." + (f" The columns are: {', '.join(heads)}." if heads and any(heads) else "")),
            status=[(f"{f'The first {MOST_ROWS} rows' if more else system.many(len(rows), 'row')} from {name}", "ok")])


def switch(ui, db, to, place):
    from .databases import databases
    if to not in [r[0] for r in databases(ui, db)]:
        ui.say(f"{db.name} has no database {to}.", bad=True)
        return False
    leave(ui, place)
    place["name"] = to
    ui.say(f"{to} is open now.")
    return True


SECRET = re.compile(r"""(?is)\b(identified\s+(?:by|via)\b[^'"$]{0,80}|\w*password\s*(?:for\b[^=]{1,120})?(?:=\s*)?(?:password\s*)?\(?\s*E?|using\s+password\s*\(\s*)('(?:[^'\\]|''|\\.)*'|"(?:[^"\\]|""|\\.)*"|\$(\w*)\$.*?\$\3\$)""")


def masked(text):
    """SQL as it is shown and remembered: CREATE USER anna IDENTIFIED BY '...'. The real password goes only to the database."""
    return SECRET.sub(lambda m: m.group(1) + "'...'", text)


def in_session(ui, db, name, text, inner, word, place):
    """BEGIN, SET, LOCK TABLES...: from here on, everything uses the same line until the database is left."""
    session = place["session"]
    look_only = reads(db, word, inner, text)
    opens = re.match(r"(?i)\s*(?:begin|start)\b", inner)
    ends = re.match(r"(?i)\s*(?:commit|rollback|abort|end)\b(?!\s+(?:to|prepared))", inner)
    if not look_only and not opens and not re.match(r"(?i)\s*(?:rollback|abort|savepoint|release|set\s+(?:session\s+|local\s+)?(?:transaction|\w+)|unlock|declare|fetch|close|prepare|deallocate|discard|reset|listen|unlisten)\b", inner):
        lines = {"commit": ["The open changes stay for good then."], "end": ["The open changes stay for good then."], "lock": ["Nobody else can change these tables until you type UNLOCK TABLES or leave this database.", "Programs that want to write there wait meanwhile."]}.get(
            word, ["This changes your real data, exactly as you typed it.", "Nothing is final yet: COMMIT keeps it, and ROLLBACK takes it back." if session and session.busy else "No copy is made first, because it only counts on this open line."])
        if not ui.confirm(f"Run this in the database {name}?", [*lines, "", f"This runs: {db.client}: {' '.join(masked(text).split())}"], 1):
            return False
    elif not look_only and not ui.may_change("work in an open transaction"):
        return False
    if not session:
        if os.geteuid() != 0 and not ui.ensure_root(f"to work in the database {name}"):
            return False
        session = place["session"] = Session(db, name)
        ok, out = session.send("SELECT 1", 30)
        if not ok:
            place["session"] = None
            session.close()
            ui.fail(f"{db.name} says", out)
            return False
    ui.say("Working" + S["dots"])
    ok, out = session.send(text)
    ui.msg = ""
    if not ok:
        ui.fail(f"{db.name} says", re.sub(r"(?m)^psql:.*?(?=ERROR|FATAL)", "", out).strip())
        return False
    session.busy = True if opens else False if ends else session.busy
    session.locks = True if word == "lock" and not session.busy else False if word == "unlock" else session.locks
    if not look_only and word not in ("set", "begin", "start", "rollback"):
        shown = " ".join(masked(text).split())
        history.add(f"SQL in {name}: {shown[:80]}", f"{db.client}: {shown}", root=True)
    if out.strip(session.rows + session.cells + "\n") and (look_only or word in ("fetch", "execute", "call", "check", "insert", "update", "delete")):
        show_rows(ui, text, out, session.rows, session.cells, name)
    else:
        said = {"commit": "The changes are kept.", "end": "The changes are kept.", "rollback": "The changes are taken back.", "abort": "The changes are taken back.", "unlock": "The tables are free again."}.get(word)
        if not said or re.search(r"(?i)\bto\b", inner):
            said = f"Done in {name}." + (" It isn't final yet: COMMIT keeps it, ROLLBACK takes it back." if session.busy else "")
        ui.say(said)
    if not session.busy and not session.locks and ends:
        session.close()
        place["session"] = None
    return True


NOT_BACK = "j++ can't undo this one for you."


def folder_first(out):
    """CREATE TABLESPACE needs a folder that belongs to the database server: that is a job outside the database."""
    m = re.search(r'directory "(/[^"]+)" does not exist|permissions on directory "(/[^"]+)": Operation not permitted', out)
    if not m:
        return None
    owner = f"change the owner of {m.group(1) or m.group(2)} to postgres"
    return (f"The folder {m.group(1)} has to be there first, and belong to PostgreSQL. On the home screen, type: create folder {m.group(1)}. After that: {owner}" if m.group(1) else f"The folder {m.group(2)} has to belong to PostgreSQL. On the home screen, type: {owner}") + ". Then try this again."


def change(ui, db, name, text, inner, word):
    """Something that changes: ask, save the database first when it is about what is in it, and run it."""
    from . import databases as d
    head = " ".join(inner.lower().split())
    others = [n for n in [r[0] for r in d.databases(ui, db)] + sorted(d.SYSTEM) if n != name] if db.kind == "mysql" else []
    shown = re.sub(r"\s+", " ", masked(text))
    gone = re.match(r"(?i)drop\s+(?:database|schema)\s+(?:if\s+exists\s+)?[`\"]?([\w$-]+)", text) if db.kind == "mysql" else re.match(r"(?i)drop\s+database\s+(?:if\s+exists\s+)?\"?([\w$-]+)", text)
    if gone:
        return drop_database(ui, db, name, gone.group(1), text)
    server = bool(ABOUT_SERVER.match(head)) or word == "select" and DOES.search(inner) and not re.search(r"(?i)\b(?:setval|lo_\w+|dblink_exec)\s*\(", inner) or bool(re.search(r"(?i)\binto\s+(?:outfile|dumpfile)\b", inner)) or word == "copy" and bool(re.search(r"(?i)\bto\b\s*(?:x|program|stdout)", inner))
    if db.kind == "mysql" and re.match(r"(?i)create\s+(?:or\s+replace\s+)?(?:database|schema)\b", head):
        server = True
    if server:
        note = ["This is about the database server, exactly as you typed it.", NOT_BACK]
        step = step_of(db, text, shown, None if re.match(r"(?i)(?:create|alter)\s+database", head) and db.kind == "postgres" else name)
        step.explain = folder_first
        if not carry_out(ui, "Run this in the database server?", [step], "Done.", note, level=1, log=f"SQL in {name}: {shown[:80]}", undoable=False):
            return False
        return answer_of(ui, text)
    away = None if re.match(r"(?i)rename\s+table", head) else next((n for n in others if re.search(rf"(?<![\w`'@.]){re.escape(n)}\s*\.|`{re.escape(n)}`\s*\.", bare_names(text), re.I)), None)
    into = [away] if away else [n for n in others if re.match(r"(?i)rename\s+table", head) and re.search(rf"(?<![\w`]){re.escape(n)}\s*\.|`{re.escape(n)}`\s*\.", text, re.I)]
    if any(n in d.SYSTEM for n in into):
        ui.say(f"That changes the database {next(n for n in into if n in d.SYSTEM)}, which {db.name} needs for itself. For its users and settings there are own commands, like GRANT and SET GLOBAL.", bad=True)
        return False
    stamp = time.strftime("%Y%m%d-%H%M%S")
    saved = [(n, f"{BACKUPS}/{os.path.basename(n)}-before-sql-{stamp}.sql.gz") for n in [name] + into]
    step = step_of(db, text, shown, name)
    step.undo = [d.fill(db, n, path) for n, path in saved]
    much = word in ("drop", "truncate") or word in ("delete", "update") and not re.search(r"\bwhere\b", inner, re.I)
    base = os.path.basename(name)
    if not carry_out(ui, f"Run this in the database {base}?", [s for n, path in saved for s in d.dump_steps(db, n, path)] + [step], f"Done in {base}.",
                     ["This changes your real data, exactly as you typed it.", f"The whole database is saved first, in {' and '.join(p for _, p in saved)}. Undo puts all of it back as it was then."], level=2 if much else 1, name=base,
                     log=f"SQL in {base}: {shown[:80]}"):
        return False
    return answer_of(ui, text)


def bare_names(text):
    """Without what stands in '...', but with the names in `...`."""
    return re.sub(r"'(?:[^'\\]|''|\\.)*'|/\*.*?\*/|--\s[^\n]*", " x ", text, flags=re.S)


def step_of(db, text, shown, name):
    cmd = db.cmd(name)
    if db.kind == "mysql" and re.match(r"(?i)load\s+data\s+(?:low_priority\s+|concurrent\s+)?local\b", text):
        cmd = [cmd[0], "--local-infile=1"] + cmd[1:]
        text = re.sub(r"(?i)(infile\s+['\"])~/", lambda m: m.group(1) + os.path.expanduser("~/"), text)
    return Run(cmd, data=delimited(db, text), show=f"{db.client}: {shown}", timeout=36000, root=getattr(db, "root", True))


def answer_of(ui, text):
    """What a change said, like the rows of CALL or RETURNING."""
    out = (ui.last_output or "").strip()
    if out:
        lines = out.split("\n")
        ui.page("Answer", f"{text}\n\n" + ("\n".join(lines[:MOST_ROWS])).replace("\t", "   "))
    return True


def drop_database(ui, db, name, gone, text):
    from . import databases as d
    if gone not in [r[0] for r in d.databases(ui, db)]:
        ui.say(f"{db.name} has no database {gone} that may be deleted.", bad=True)
        return False
    ACTIONS["db.drop"](ui, gone, server=db.service, database=gone)
    if gone == name and gone not in [r[0] for r in d.databases(ui, db)]:
        ui.pending = ui.pending or "databases"
    return False


# ---------- the backslash commands of psql ----------

def of_psql(ui, db, name, text):
    r"""\dt, \d orders, \l and \copy. The others are for the client program itself."""
    if db.kind != "postgres" or not OF_PSQL.match(text):
        ui.say(f"{db.name} has no commands with \\. Type SQL, like: show tables" if db.kind != "postgres" else "That one is for the client program. Type: type SQL yourself", bad=True)
        return False
    m = re.match(r"(?is)\\copy\s+(.*?)\s+(from|to)\s+'((?:[^']|'')+)'\s*(.*)$", text)
    if text.lower().startswith("\\copy"):
        if not m:
            ui.say("Write it like: \\copy orders from '/srv/orders.csv' csv header", bad=True)
            return False
        what, way, path, how = m.group(1), m.group(2).lower(), os.path.expanduser(m.group(3).replace("''", "'")), m.group(4)
        return csv_way(ui, db, name, f"COPY {what} {'FROM STDIN' if way == 'from' else 'TO STDOUT'} {how}".strip(), way, path, text)
    cmd = ["env", "-C", "/", "runuser", "-u", "postgres", "--", "psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-P", "pager=off", "-d", name, "-c", text]
    ok, out = look(ui, *cmd, root=True, timeout=60)
    if not ok:
        ui.fail(f"{db.name} says", out)
        return False
    ui.page("Answer", f"{text}\n\n{out.strip()}")
    return True


def csv_way(ui, db, name, copy, way, path, text):
    r"""\copy: j++ reads or writes the file itself, so it works in every folder."""
    from . import databases as d
    line = f"cd / && runuser -u postgres -- psql -X -q -v ON_ERROR_STOP=1 -d {q(name)} -c {q(copy)}"
    shown = " ".join(text.split())
    if way == "to":
        if os.path.exists(path) and not ui.confirm(f"Write over {path}?", [f"{path} is there already."], 1):
            return False
        return carry_out(ui, f"Write {path}", [Run(f"set -o pipefail; ({line}) > {q(path)} && chown {system.me()}: {q(path)}", show=f"psql: {shown}", timeout=7200)], f"The answer is saved in {path}.", ask=False)
    if not os.path.exists(path):
        ui.say(f"There's no file called {path}.", bad=True)
        return False
    safe = f"{BACKUPS}/{name}-before-sql-{time.strftime('%Y%m%d-%H%M%S')}.sql.gz"
    return carry_out(ui, f"Run this in the database {name}?", d.dump_steps(db, name, safe) + [Run(f"({line}) < {q(path)}", undo=d.fill(db, name, safe), show=f"psql: {shown}", timeout=36000)], f"Done in {name}.",
                     ["This changes your real data, exactly as you typed it.", f"The whole database is saved first, in {safe}. Undo puts all of it back as it was then."], log=f"SQL in {name}: {shown[:80]}")


# ---------- SQLite: a database that is one file ----------

class Sqlite:
    kind, client, name, service, dump = "sqlite", "sqlite3", "SQLite", "", "sqlite3"

    def __init__(self, path):
        from .steps import needs_admin
        self.path, self.root = path, needs_admin(path)

    def cmd(self, database=None):
        return ["sqlite3", "-batch", "-bail", database or self.path]

    def ident(self, name):
        return '"' + name.replace('"', "") + '"'

    def dump_line(self, name):
        return f"sqlite3 -readonly {q(name)} .dump"

    def load_line(self, name):
        return f"sqlite3 -batch -bail {q(name)}"

    def empty_line(self, name):
        return f"truncate -s0 {q(name)}"


def is_sqlite(path):
    try:
        with open(path, "rb") as f:
            head = f.read(16)
        return head.startswith(b"SQLite format 3") or not head
    except OSError:
        return False


@action("sqlite.open")
@guided("A SQLite file", "File")
def sqlite_open(ui, w, target=None, **said):
    path = w.path("File", "Which file? A new name makes a new, empty database. Like: ~/notes.db", "any", given=said.get("path") or target, check=lambda t: None if os.path.isdir(os.path.dirname(t) or "/") and not os.path.isdir(t) else "That folder isn't there.")
    if os.path.exists(path) and not is_sqlite(path):
        ui.say(f"{path} is no SQLite database.", bad=True)
        return
    if not need(ui, "sqlite3", "SQLite is a database in one file. This is its program."):
        return
    db = Sqlite(path)
    if not os.path.exists(path):
        if not carry_out(ui, f"Make the SQLite database {os.path.basename(path)}?", [Run(f"sqlite3 {q(path)} 'VACUUM;'", undo=f"rm -f {q(path)}", root=db.root)], f"{path} is ready. Type SQL here, like: create table notes (id integer primary key, text text)"):
            return
    opened(ui, db, path)


# ---------- Redis ----------

REDIS_WORDS = set("""append auth bgrewriteaof bgsave bitcount bitfield bitop bitpos blpop brpop client cluster command config copy dbsize debug decr decrby del discard dump echo eval evalsha
exists expire expireat expiretime failover fcall flushall flushdb function geoadd geodist geohash geopos geosearch get getbit getdel getex getrange getset hdel hexists hget hgetall hincrby hincrbyfloat hkeys
hlen hmget hmset hrandfield hscan hset hsetnx hstrlen hvals incr incrby incrbyfloat info keys lastsave latency lcs lindex linsert llen lmove lolwut lpop lpos lpush lpushx lrange lrem lset ltrim memory mget
migrate module mset msetnx object persist pexpire pexpireat pfadd pfcount pfmerge ping psetex pttl publish pubsub randomkey rename renamenx replicaof restore role rpop rpoplpush rpush rpushx sadd save scan scard
script sdiff sdiffstore select set setbit setex setnx setrange sinter sintercard sinterstore sismember slaveof slowlog smembers smismember smove sort spop srandmember srem sscan strlen sunion
sunionstore swapdb time touch ttl type unlink xack xadd xautoclaim xclaim xdel xgroup xinfo xlen xpending xrange xread xrevrange xtrim zadd zcard zcount zdiff zincrby zinter zinterstore zlexcount zmscore zpopmax
zpopmin zrandmember zrange zrangebylex zrangebyscore zrank zrem zremrangebyrank zremrangebyscore zrevrange zrevrank zscan zscore zunion zunionstore""".split())
ALONE = {"dbsize", "flushall", "flushdb", "info", "lastsave", "lolwut", "ping", "randomkey", "role", "save", "bgsave", "bgrewriteaof", "time", "command", "client", "slowlog", "latency", "memory", "cluster"}
REDIS_LOOKS = re.compile(r"(?i)^(?:(?:config\s+get|client\s+(?:list|info|id|getname|no-evict)|slowlog\s+(?:get|len|help)|memory\s+(?:usage|stats|doctor|help)|object\s+\w+|latency\s+(?!reset)\w+|cluster\s+(?:info|nodes|slots|shards|keyslot|countkeysinslot)|pubsub\s+\w+|xinfo\s+\w+|command|script\s+exists|function\s+(?:list|stats|dump)|module\s+list|debug\s+object|echo|ping|time|role|lastsave|info|dbsize|select)\b)")
REDIS_READS = set("bitcount bitpos dump exists expiretime geodist geohash geopos geosearch get getbit getrange hexists hget hgetall hkeys hlen hmget hrandfield hscan hstrlen hvals keys lcs lindex llen lolwut lpos lrange mget pfcount pttl randomkey scan scard sdiff sinter sintercard sismember smembers smismember srandmember sscan strlen sunion ttl type xlen xpending xrange xread xrevrange zcard zcount zdiff zinter zlexcount zmscore zrandmember zrange zrangebylex zrangebyscore zrank zrevrange zrevrank zscan zscore zunion".split())


def is_redis(line):
    words = line.strip().split()
    return bool(words) and words[0].lower() in REDIS_WORDS and (len(words) > 1 or words[0].lower() in ALONE)


def redis_cmd(ui):
    """How to call redis-cli, with the password when j++ made one."""
    from .dbserver import RCONF, ROWN
    ok, out = look(ui, "sh", "-c", f"cat {ROWN} {RCONF} 2>/dev/null | grep -m1 -E '^requirepass '", root=True)
    m = re.search(r"(?m)^requirepass \"?([^\s\"]+)", out)
    return (["env", f"REDISCLI_AUTH={m.group(1)}"] if m else []) + ["redis-cli"]


def first_lines(out, most=5000):
    """An answer for the screen: KEYS * can have a million lines."""
    lines = out.rstrip().split("\n")
    return "\n".join(lines[:most]) + (f"\n\nThese are the first {most:,} of {len(lines):,} lines." if lines[most:] else "")


@action("redis.open")
def redis_open(ui, target=None, **said):
    from .databases import redis
    redis(ui, "ping")
    base, number = redis_cmd(ui), ["0"]
    ui.prefill = said.get("sql", "")
    if said.get("hint"):
        ui.say(said["hint"])

    def draw():
        facts = dict(re.findall(r"(?m)^(\w+):(.*?)\r?$", redis(ui, "info")))
        kept = {k[2:]: re.search(r"keys=(\d+),expires=(\d+)", v) for k, v in facts.items() if re.fullmatch(r"db\d+", k)}
        rows = [("Keys" if n == "0" else f"Keys in number {n}", f"{int(m.group(1)):,}" + (f"   {int(m.group(2)):,} of them run out by themselves" if m.group(2) != "0" else "")) for n, m in sorted(kept.items(), key=lambda x: int(x[0])) if m]
        ui.page("Redis" + (f", number {number[0]}" if number[0] != "0" else ""), table([*(rows or [("Keys", "none yet")]), ("Memory", facts.get("used_memory_human", "?") + "B"), ("Version", facts.get("redis_version", "?"))])
                + "\n\nWhat is in it goes with the commands of Redis, like KEYS * or GET name.", status="health")

    def in_words(line):
        """"delete the key cart:1": how that looks as a command of Redis, or "". Plain English doesn't change what is in it."""
        from . import inside, match
        if is_redis(line) or match.place(line)[0] or match.understand(line) or match.named(line):
            return ""
        return inside.redis_hint(line, here=True).replace("Here it is a command", "It is a command")

    def send(line):
        if in_words(line):
            ui.say(in_words(line))
            return
        try:
            words = shlex.split(line)
        except ValueError:
            ui.say("A quote is missing at the end.", bad=True)
            return
        first = words[0].lower()
        if first == "select":
            number[0] = words[1] if words[1].isdigit() else number[0]
            return
        cmd = base + ["-n", number[0], *words]
        if first in REDIS_READS or REDIS_LOOKS.match(line.strip()) and first != "select":
            ok, out = look(ui, *cmd)
            bad = not ok or re.match(r"(?:ERR|WRONGTYPE|NOAUTH|\(error\))", out)
            ui.fail("Redis says", out) if bad else ui.page("Answer", f"{line.strip()}\n\n{first_lines(out) or 'Nothing.'}")
            return
        much = first in ("flushall", "flushdb")
        kept = f"/var/lib/jpp/databases/redis-{time.strftime('%Y%m%d-%H%M%S')}.rdb"
        script = " ".join(map(q, cmd))
        carry_out(ui, "Run this in Redis?", [Run(f"install -d -m 700 /var/lib/jpp/databases && {' '.join(map(q, base))} --rdb {kept} >/dev/null", show=f"redis-cli --rdb {kept}", fine=True),
                                             Run(f"out=$({script} 2>&1); echo \"$out\"; case \"$out\" in ERR*|WRONGTYPE*|NOAUTH*|'(error)'*) exit 1;; esac", show="redis-cli " + " ".join(words), root=False)], "Done in Redis.",
                  ["This changes your real data, exactly as you typed it.", f"Everything in Redis is saved first, in {kept}. To get it back, type: restore redis"], level=2 if much else 1, name="redis", undoable=False, log=f"Redis: {line.strip()[:80]}")
        out = (ui.last_output or "").strip()
        if out and out != "OK" and not ui.msg_bad and ui.msg.startswith("Done"):
            ui.say(f"Done in Redis: {out.splitlines()[0][:100]}")
    stay_open(ui, draw, lambda line: is_redis(line) or bool(line.strip() and in_words(line)), send)


# ---------- MongoDB ----------

MONGO = re.compile(r"(?i)^(?:db\.|db$|rs\.|sh\.|use\s+[\w-]+$|show\s+(?:dbs|databases|collections|tables|users|roles|profile|logs?)$|it$|print(?:json)?\(|var\s+\w+|for\s*\(|new\s)")
MONGO_READS = re.compile(r"(?is)^(?:show\s|db$|it$|rs\.(?:status|conf|config|hello|isMaster|printReplicationInfo|printSecondaryReplicationInfo)\(|sh\.(?:status)\(|db\.(?:version|stats|serverStatus|hostInfo|getCollectionNames|getCollectionInfos|getName|getUsers|getUser|getRoles|currentOp|getProfilingStatus|hello|getMongo|listCommands|getReplicationInfo|printCollectionStats)\(|db\.(?:getCollection\([^)]*\)|getSiblingDB\([^)]*\)|\w+)(?:\.[\w-]+)*?\.(?:find|findOne|count|countDocuments|estimatedDocumentCount|distinct|stats|dataSize|storageSize|totalSize|totalIndexSize|getIndexes|explain|validate|latencyStats|isCapped|getShardDistribution)\()")


def is_mongo(line):
    return bool(MONGO.match(line.strip()))


def mongo_reads(text):
    looks = MONGO_READS.match(text) or re.match(r"(?s)db\.[\w.\-]+\.aggregate\(", text) and not re.search(r"\$(?:out|merge)\b", text)
    return bool(looks) and not re.search(r"(?i)\.(?:drop\w*|insert\w*|update\w*|delete\w*|replace\w*|remove|rename\w*|create\w*|save|bulkWrite|findOneAnd\w+|findAndModify|runCommand|adminCommand|shutdownServer|setProfilingLevel)\(", re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", "x", text))


@action("mongo.open")
@guided("Open MongoDB", "Which one")
def mongo_open(ui, w, target=None, **said):
    from . import otherdb
    from .containers import root_for
    name, kind, state, _, _ = otherdb.pick(ui, w, target, only=lambda d: d.get("name") == "MongoDB")
    if state != "running":
        ui.say(f"{name} is off. Type: start app {name}", bad=True)
        return
    login = otherdb.KINDS["mongodb"]["console"].replace("mongosh --quiet", "$(command -v mongosh || command -v mongo) --quiet")
    root, now = root_for("docker"), ["test"]
    ui.prefill = said.get("sql", "")
    typed = getattr(ui, "typed", "").lower()
    hint = said.get("hint") or next((h for words, h in ((r"\buser\b", "In MongoDB a user is made like this: db.createUser({user: 'anna', pwd: 'secret', roles: [{role: 'readWrite', db: 'shop'}]})"), (r"\bindex", "An index is made like this: db.orders.createIndex({status: 1})"),
                                                       (r"\bslow\b", "First: db.setProfilingLevel(1, 100). Later, the slow ones: db.system.profile.find()")) if re.search(words, typed)), "")
    if hint:
        ui.say(hint)

    def run(text, look_=True):
        inside = f"{login} {q(now[0])} --eval {q(text)}"
        return ["docker", "exec", name, "sh", "-c", inside]

    def draw():
        ok, out = look(ui, *run("db.adminCommand({listDatabases:1}).databases.forEach(function(d){ if (['admin','config','local'].indexOf(d.name)<0) { var s=db.getSiblingDB(d.name); s.getCollectionNames().forEach(function(c){ print(d.name+'\\t'+c+'\\t'+s.getCollection(c).estimatedDocumentCount()+'\\t'+s.getCollection(c).totalSize()); }); } })"), root=root, timeout=60)
        rows = [r for r in (ln.split("\t") for ln in out.splitlines()) if len(r) == 4]
        ui.page(f"In {name}", table([(d, c, n, system.gigabytes(int(float(s or 0)))) for d, c, n, s in rows], ["Database", "Collection", "Documents", "Size"]) or ("It is empty." if ok else out), status=[(f"The database {now[0]} is open", "plain")])

    def send(line):
        text = line.strip().rstrip(";")
        m = re.match(r"(?i)use\s+([\w-]+)$", text)
        if m:
            now[0] = m.group(1)
            ui.say(f"{now[0]} is open now.")
            return
        named = re.match(r"(?i)show\s+(\w+)$", text)
        js = {"dbs": "db.adminCommand({listDatabases:1}).databases.forEach(function(d){print(d.name+'   '+d.sizeOnDisk)})", "databases": "db.adminCommand({listDatabases:1}).databases.forEach(function(d){print(d.name+'   '+d.sizeOnDisk)})", "collections": "db.getCollectionNames().forEach(function(c){print(c)})", "tables": "db.getCollectionNames().forEach(function(c){print(c)})",
              "users": "printjson(db.getUsers())", "roles": "printjson(db.getRoles())"}.get(named.group(1).lower(), text) if named else text
        js = f"var r = ({js}); r && r.toArray ? printjson(r.limit ? r.limit({MOST_ROWS}).toArray() : r.toArray()) : r === undefined || printjson(r)" if not named and not re.match(r"(?i)(?:var|for|print|new)\b", js) else js
        if mongo_reads(text):
            ok, out = look(ui, *run(js), root=root, timeout=120)
            ui.fail("MongoDB says", out) if not ok or re.search(r"(?m)^(?:Mongo\w*Error|\w*Error):", out) else ui.page("Answer", f"{text}\n\n{out.strip() or 'Nothing.'}")
            return
        d = otherdb.KINDS["mongodb"]
        path = f"{BACKUPS}/{name}-{time.strftime('%Y%m%d-%H%M%S')}.archive.gz"
        much = bool(re.search(r"(?i)\.(?:drop\w*|deleteMany|remove)\(", text))
        if carry_out(ui, f"Run this in {name}?", [Run(f"install -d -m 700 {BACKUPS} && set -o pipefail; docker exec {name} sh -c {q(d['backup'])} > {path} && chmod 600 {path}", show=f"save all of it in {path}", timeout=7200),
                                                 Run(run(js), undo=f"docker exec -i {name} sh -c {q(d['restore'])} < {path}", show=f"mongosh: {' '.join(text.split())}", timeout=7200)], f"Done in {name}.",
                     ["This changes your real data, exactly as you typed it.", f"All of {name} is saved first, in {path}. Undo puts all of it back as it was then."], level=2 if much else 1, name=name, log=f"MongoDB: {text[:80]}"):
            answer_of(ui, text)
    stay_open(ui, draw, is_mongo, send)
