"""Sentences about what is inside a database, like "add a column to orders" or "add a database user". Plain English stands
for Linux commands, and here there is none: it is SQL. So j++ doesn't do these itself. It shows in which database the
table is, opens that, and says how the SQL looks. To find the right one it reads only the names of databases, tables and
database users, never what is in them. For Redis it is the same, with its own commands.
"""
import os
import re
import shlex
import time

from . import databases, guard, lookup, match, system
from .things import Thing

# ---------- SQL sent into a database with a Linux command ----------

MAKERS = {"createdb", "createuser", "dropdb", "dropuser"}               # each of them sends one line of SQL
CLIENTS = {"mysql", "mariadb", "psql", "sqlite3", "redis-cli", "valkey-cli", "mongosh", "mongo", "mysqladmin", "mariadb-admin", "mysqlimport", "mariadb-import"}
WITH_VALUE = {"-h", "-p", "-s", "-a", "-u", "-n", "-r", "-i", "-t", "--user", "--pass", "--sni", "--cacert", "--cert", "--key", "-cmd", "-separator"}
ADMIN_SQL = ("create", "drop", "password", "old-password", "flush-", "reload", "refresh", "kill")
AS_SOMEBODY = re.compile(r"^(?:.*\s)?(?:runuser|setpriv|docker|podman|ssh|chroot|nsenter)\s.*?\s(?=(?:/\S*/)?(?:" + "|".join(sorted(MAKERS | CLIENTS)) + r")\b)", re.S)


def _sends(argv, fed):
    """Does this command send something into a database? fed: it gets its lines from a file or from another command."""
    name, args = os.path.basename(argv[0]), argv[1:]
    if any(a in ("--help", "--version", "-V", "-?") for a in args):
        return False
    if name in MAKERS or name in ("mysqlimport", "mariadb-import"):
        return True
    if name == "psql":
        return fed or any(re.match(r"-[A-Za-z]*[cf]|--(command|file)\b", a) for a in args)
    if name in ("mysql", "mariadb"):
        return fed or any(re.match(r"-[BNsrtvfqEHXA]*e|--(execute|init-command)\b", a) for a in args)
    if name in ("mysqladmin", "mariadb-admin"):
        return any(a.startswith(ADMIN_SQL) for a in args)
    if name in ("mongosh", "mongo"):
        return fed or any(a.startswith("--eval") or a in ("-f", "--file") or a.endswith(".js") for a in args)
    plain = [a for i, a in enumerate(args) if not a.startswith("-") and (i == 0 or args[i - 1] not in WITH_VALUE)]
    if name == "sqlite3":
        return fed or len(plain) > 1
    return fed or "--eval" in args or bool(plain) and plain[0].lower() not in ("info", "ping", "monitor")           # redis-cli


def through_linux(line):
    """The program that sends SQL (or a command of Redis) into a database in this Linux line, like createuser or mysql -e.
    None when there is none: a client that only opens, mysqldump and mysqladmin status are Linux jobs."""
    if not re.search(r"\b(?:" + "|".join(sorted(MAKERS | CLIENTS)) + r")\b", line):
        return None
    try:
        tokens = guard._tokens(line)
    except ValueError:                          # a quote isn't closed
        tokens = [("word", w) for w in line.replace("'", " ").replace('"', " ").split()]
    part, fed, piped = [], False, False
    for kind, text in [*tokens, ("op", ";")]:
        if kind == "sub":
            if through_linux(text):
                return through_linux(text)
        elif kind == "op" and text in ("<", "<<", "<<<"):
            fed = True
        elif kind == "op" and text in guard.SEPARATORS:
            for c in guard.expand(part) if part else []:
                argv = c.argv
                while argv and os.path.basename(argv[0]) not in MAKERS | CLIENTS:
                    behind = AS_SOMEBODY.match(shlex.join(argv))            # runuser -u postgres -- psql ..., docker exec db mysql ...
                    if not behind:
                        argv = []
                        break
                    argv = shlex.split(shlex.join(argv)[behind.end():])
                if argv and _sends(argv, fed or piped):
                    return os.path.basename(argv[0])
            part, fed, piped = [], False, text in ("|", "|&")
        elif kind == "word":
            part.append(text)
    return None


KEPT = 60           # seconds that the names are good for
_seen = {}          # {service: (when, {database: [tables]}, {database user: from where})}


def names(ui, ask=False):
    """[(database server, {database: [tables]}, {user: from where})]. ask: the admin password may be asked for that."""
    found = []
    if not databases.engines():
        return found
    if ask and not ui.can_look():
        ui.ensure_root("to look at the names of your databases and tables")
    for db in databases.engines():
        old = _seen.get(db.service)
        if old and time.monotonic() - old[0] < KEPT:
            found.append((db, old[1], old[2]))
            continue
        with lookup.quietly(ui):
            if system.is_active(db.service) != "active":
                continue
            tables = {n: [] for n, _, _ in sorted(databases.databases(ui, db), key=lambda r: -r[1])}
            if db.kind == "mysql":
                hidden = ", ".join(databases.lit(s) for s in databases.SYSTEM)
                for d, t in databases.ask(ui, db, f"SELECT table_schema, table_name FROM information_schema.tables WHERE table_schema NOT IN ({hidden}) LIMIT 20000;"):
                    tables.setdefault(d, []).append(t)
            else:
                for d in list(tables)[:30]:
                    tables[d] = [r[0] for r in databases.ask(ui, db, "SELECT relname FROM pg_class c JOIN pg_namespace n ON n.oid = relnamespace WHERE relkind IN ('r','p','v','m','f') AND nspname NOT LIKE 'pg\\_%' AND nspname <> 'information_schema' LIMIT 5000;", d)]
            people = {r[0]: r[1] for r in databases.users(ui, db)}
            _seen[db.service] = time.monotonic(), tables, people
            found.append((db, tables, people))
    return found


def forget():
    _seen.clear()


def where(ui, line, said):
    """The names of a sentence, with the database server and the database that they belong to, when there is only one."""
    if "server" in said or not ({"table", "database", "dbuser"} & set(said)) or not databases.engines():
        return said
    fits = set()
    for db, tables, people in names(ui):
        if "database" in said:
            fits |= {(db.service, d) for d in tables if d.lower() == said["database"].lower()}
        elif "table" in said:
            fits |= {(db.service, d) for d, some in tables.items() if said["table"].lower() in [t.lower() for t in some]}
        elif said["dbuser"] in people:
            fits.add((db.service, ""))
    if len(fits) != 1:
        return said
    service, d = fits.pop()
    return {**said, "server": service, **({"database": d} if d else {})}


# What is done with a whole database, as its sentence begins. These stay jobs of the server.
SERVER_JOBS = [(r"back\s?up|save", "db.backup", "Back up database {d}"), (r"restore|bring back", "db.restore", "Restore {d}"), (r"export|download|dump", "db.export", "Export {d} to a file"),
               (r"how big is|how large is|size of", "db.list", "All databases, with their size"), (r"(?:delete|drop|remove)", "db.drop", "Delete database {d}"), (r"copy", "db.copy", "Copy database {d}"), (r"rename", "db.rename", "Rename database {d}"),
               (r"open|show", "db.tables", "Open database {d}")]


WHOLE = re.compile(rf"(?i)(?:please\s+)?(?:{'|'.join(s for s, _, _ in SERVER_JOBS)}|empty|clear|wipe|who (?:can|may) use)\s+(?:the\s+|my\s+)?(?:database\s+)?[a-z_][\w-]*(?:\s+database)?(?:\s+(?:now|please|into|to|as)\b.*)?[.?!]?$")


def server_job(found, line):
    """(job, what it must know, words) when a sentence does something with a whole database that it names, or None."""
    if not found.rows or not found.named or found.deep or found.table or found.user:
        return None
    db, d, _ = found.rows[0]
    for start, job, words in SERVER_JOBS:
        if re.match(rf"(?i)(?:please\s+)?(?:{start})\s+(?:the\s+|my\s+)?(?:database\s+)?{re.escape(d)}(?:\s+database)?\s*(?:now|please)?[.?!]?$", line.strip()):
            return job, {"server": db.service, "database": d}, words.replace("{d}", d)
    return None


# Words that only make sense inside a database.
DEEP = re.compile(r"""(?ix)\b(?: columns? | ind(?:ex(?:es)?|ices) (?!\.|\s+page) | triggers? | (?:stored\s+)?procedures? | (?:a|the|every|slow|stored)\s+function | materiali[sz]ed | primary\s+keys? | foreign\s+keys? | foreign\s+data | unique\s+(?:rule|key|index) | constraints? | check\s+(?:rule|that\s+the\s+price)
    | partitions?\s+(?:of|for|to|from|by|in)\s+(?:the\s+)?(?:table\s+)?\w+ | split\s+(?:the\s+)?(?:table\s+)?\w+\s+(?:by|into)\s+(?:month|year|partitions?|day) | sequences? | schemas? | tablespaces? | auto[ -]?increment | row[ -]level | publications? | subscriptions?\s+(?:of|to)\s+the\s+database | transactions? | wraparound | deadlocks?
    | (?:a|the|every|new|materialized)\s+view\b(?!\s+of\s+the\s+server) | views | rows? | records? (?=\s+(?:in|from|of|to)\s+(?:the\s+)?table) | tables? | innodb | myisam | engine\s+of | event\s+scheduler | prepared | query\s+plan | explain | full\s?text | null | duplicates?\s+in | bloat(?:ed)? | vacuum | autovacuum | statistics\s+of\s+(?:all\s+)?quer(?:y|ies) | replication\s+slots?
    | only\s+\d+\s+connections?\s+(?:to|for)\s+(?:the\s+)?(?:database\s+)? | (?:make|set)\s+(?:the\s+)?database\s+\w+\s+(?:to\s+)?read[ -]?only | (?:give|take)\s+the\s+role | extensions?\s+(?:of|in|to|from)\s+(?:the\s+)?(?:database|postgres\w*) | (?:the|an?|postgres\w*)\s+extensions?\b(?!\s+of\s+(?:the\s+)?(?:file|browser)) | average\s+of | sum\s+of | add\s+up )\b""")
# ... unless the sentence is about one of these.
ELSEWHERE = re.compile(r"(?i)\b(?:rout(?:e|es|ing)\s+tables?|dns|zone|file ?name|php\s+extension|firefox|browser|partition table|nginx|website|index\.(?:html|php)|(?:disk|usb|sd[a-z]\d?|nvme\w*|swap|boot|root)\s+partitions?|partitions?\s+(?:of|on|for)\s+(?:the\s+)?(?:disk|usb|sd[a-z]|nvme\w*|server)|iptables|mail(?:box)?|spreadsheet)\b")
# Users of a database and their rights: inside it too. These words count when the sentence is about a database at all.
WHO = re.compile(r"(?i)\b(?:users?|accounts?|rights?|privileges?|permissions?|passwords?|admins?|administrators?|superusers?|grants?|revoke|access)\b")
# And these when it names a database or one of its users.
WHO_DOES = re.compile(r"(?i)\bonly\s+\d+\s+(?:connections?|quer(?:y|ies)|questions?)\b|\bto\s+\d+\s+(?:connections?|quer(?:y|ies)|questions?)\b|\bmust\s+use\b|\bconnects?\s+(?:only\s+)?from\b|^what\s+(?:can|may)\b"
                      r"|^who\s+(?:can|may)\b|\blet\s+\w+\s+(?:only\s+)?(?:use|read|write|change|connect|see)\b|^(?:un)?lock\b|\bowner\b|\bonly\s+from\b")
# Everything in it goes, and the database stays: "empty the database shop", "delete everything in shop".
WIPE = re.compile(r"(?i)^(?:please\s+)?(?:(?:empty|clear|wipe|erase)\s+(?:(?:out|the|a|my|whole|entire)\s+)*|(?:delete|remove|empty|clear|erase|wipe)\s+(?:everything|all(?:\s+(?:the\s+)?(?:data|tables))?)\s+(?:in|from|of)\s+(?:the\s+|my\s+)?)(?:database\s+)?(\w[\w$-]*(?:\.\w+)*)(?:\s+database)?(?:\s+completely)?[.?!]?$")
# Other kinds of databases have their own page, and their users aren't in there.
OTHERS = re.compile(r"(?i)\b(?:redis|valkey|mongo\w*|sqlite|couchdb|elastic\w*|oracle|sql\s?server|influx\w*|websites?|web\s?page|wordpress|nextcloud)\b")
LOOKS = re.compile(r"(?i)^(?:show|list|see|look|find|which|what|how|where|who|count|display|is|are|get|search|open|view)\b")


def who_words(text):
    return {w.lower().rstrip("s").replace("administrator", "admin") for w in WHO.findall(text)}


def outside(line, phrases):
    """Is this about users or passwords, but a job of the server all the same, like "rules for database passwords"?"""
    said = who_words(line)
    return any(who_words(p) and who_words(p) <= said for p in phrases)


def said_names(line):
    """The words of a sentence that can be names, small letters, without quotes."""
    return [w for w in re.findall(r"[a-z0-9_$][\w$-]*", line.lower().replace("\u2019", "'").replace("'s", ""))]


def one(word):
    """The ways a table can be called for a word: customer, customers, categories."""
    out = {word, word + "s", word + "es", re.sub(r"y$", "ies", word)}
    return out | ({word[:-1]} if word.endswith("s") and len(word) > 3 else set()) | ({word[:-3] + "y"} if word.endswith("ies") else set())


# Names of tables that are also everyday words of the server: they count only next to a word like "table".
EVERYDAY = {"users", "user", "groups", "group", "logs", "log", "files", "file", "jobs", "job", "servers", "server", "services", "service", "sites", "site", "settings", "setting", "sessions", "session", "backups", "backup", "mail", "mails", "messages", "keys", "key", "ports", "disks", "packages", "updates", "images", "containers", "apps", "networks",
            "people", "accounts", "passwords", "alerts", "events", "processes", "folders", "history", "time", "domains", "test", "data", "status", "tables", "address", "addresses", "roles", "rules", "names", "name"}


SMALL = {"a", "an", "the", "not", "no", "in", "on", "of", "to", "is", "are", "it", "do", "at"}       # never a table, though "notes" may be one


class Found:
    """Where a sentence belongs. rows: [(database server, database, its table that was named or "")]. named: a name of
    this server was said. base: that of a database itself. deep: it is about something inside a database. who: about its
    users and what they may do."""

    def __init__(self, rows, deep, named, table="", user="", everyday=False, base=False, who=False):
        self.rows, self.deep, self.named, self.table, self.user, self.everyday, self.base, self.who = rows, deep, named, table, user, everyday, base, who

    def __bool__(self):
        return bool(self.rows)


NONE = Found([], False, False)


def about(ui, line, may_ask=False, here=False):
    """Which databases a sentence is about. may_ask: for the admin password too, when it could be about one ("back up shop"):
    without it nobody knows the names of the databases. here: it was typed in the area Databases, so "add a user" means a
    user of a database."""
    away = ELSEWHERE.search(line)
    deep = bool(DEEP.search(line)) and not away
    says = bool(re.search(r"(?i)\b(?:databases?|db|mariadb|mysql|postgres\w*|sql)\b", line)) or here
    other = bool(OTHERS.search(line))
    who = bool(says and WHO.search(line)) and not away and not other
    if len(line.split()) < 2:
        return NONE
    if not databases.engines():
        return Found([], says and (deep or who), False, who=who)
    m = WIPE.match(line.strip())
    unknown = [w for w in match.strange(line) if re.fullmatch(r"[a-z_][\w-]*", w) and not any(os.path.lexists(os.path.join(f, w)) for f in (os.path.expanduser("~"), os.getcwd()))]
    known = names(ui, ask=(deep or who or m and says and not other) and len(line.split()) > 2 or may_ask and bool(unknown) and (says or bool(WHOLE.match(line.strip()))))
    words = said_names(re.sub(r"(?<!\S)(?:~?/\S+|\S+\.(?:sql|csv|json|gz|zip|txt|conf|cnf|xlsx))(?!\S)", " ", line))       # a file isn't a table, also with its name
    dbs = [(db, d) for db, tables, _ in known for d in tables if d.lower() in words]
    m = re.match(r"(?i)run\s+[a-z]\w*\s+in\s+(?:the\s+)?(?:database\s+)?(\w+)", line)
    deep = deep or bool(m and m.group(1).lower() in [d.lower() for _, d in dbs])         # "run clean_up in shop every night"
    m = WIPE.match(line.strip())
    deep = deep or bool(m and not other and (re.search(r"(?i)\bdatabase\b", line) or m.group(1).lower() in [d.lower() for _, d in dbs]))
    user = next((w for _, _, people in known for w in words if w in {p.lower() for p in people} and w not in EVERYDAY), "")
    if not who and not away and not other and (dbs and (WHO.search(line) or WHO_DOES.search(line)) or user and not match.is_here("person", user) and (WHO.search(line) or WHO_DOES.search(line))):
        who = True
    deep = deep or who
    plain = any(w in ("table", "tables", "column", "columns", "index", "indexes", "rows", "row") for w in words)
    hits, everyday = [], False
    for db, tables, _ in known:
        for d, some in tables.items():
            low = {t.lower(): t for t in some}
            t = next((low[x] for w in words if w not in SMALL for x in [w] + sorted(one(w)) if x in low and x != d.lower()), None)
            if t:
                usual = t.lower() in EVERYDAY or any(x in EVERYDAY for x in one(t.lower()) & set(words))
                everyday |= usual and not plain and not deep
                hits.append((db, d, t, usual))
    said = {x.lower().split(".")[-1] for x in re.findall(r"(?i)\b(?:from|into|update|table|join|on)\s+(?:if\s+(?:not\s+)?exists\s+|only\s+)?[`\"]?([\w.]+)", line)}
    hits = [h for h in hits if h[2].lower() in said] or hits            # in ALTER TABLE orders ADD note, only orders is a table
    if re.search(r"(?i)\bpostgres\w*\b", line):
        hits, dbs = [h for h in hits if h[0].kind == "postgres"] or hits, [h for h in dbs if h[0].kind == "postgres"] or dbs
    elif re.search(r"(?i)\b(?:mariadb|mysql)\b", line):
        hits, dbs = [h for h in hits if h[0].kind == "mysql"] or hits, [h for h in dbs if h[0].kind == "mysql"] or dbs
    if dbs:
        inside = [h for h in hits if (h[0].service, h[1]) in [(db.service, d) for db, d in dbs]]
        rows = [(db, d, next((t for b, e, t, _ in inside if (b.service, e) == (db.service, d)), "")) for db, d in dbs]
        return Found(rows, deep, True, next((r[2] for r in rows if r[2]), ""), user=user, base=True, who=who)
    if hits and not away and not (who and everyday):
        return Found([h[:3] for h in hits], deep, True, hits[0][2], user=user if who else "", everyday=everyday, who=who)
    if deep or user and says or user and not away:
        rows = [(db, d, "") for db, tables, people in known if not user or user in {p.lower() for p in people} for d in list(tables)[:4]]
        if re.search(r"(?i)\bpostgres\w*\b", line):
            rows = [r for r in rows if r[0].kind == "postgres"] or rows
        elif re.search(r"(?i)\b(?:mariadb|mysql)\b", line):
            rows = [r for r in rows if r[0].kind == "mysql"] or rows
        return Found(rows[:6], deep, bool(user), user=user, who=who)
    if says:
        return Found([(db, d, "") for db, tables, _ in known for d in list(tables)[:3]][:4], False, False)
    return NONE


def lines(ui, found, sql="", line=""):
    """[(name, where, what to do, Thing)]: "Open database shop", with the reason."""
    out = []
    for db, d, t in found.rows[:6]:
        why = f"it has a table called {t}" if t else db.name
        said = {"server": db.service, "database": d, "sql": sql, "hint": "" if sql else hint(db, line, t, d, written(ui, db, found.user))}
        out.append((f"Open database {d}", why, lambda s=said: ui.run_action("db.tables", None, s), Thing("database", d, server=db.service)))
    return out


def close_jobs(found):
    """The server jobs that go with the first of these databases: [(job, what it must know, words)]."""
    if not found.rows:
        return []
    db, d, t = found.rows[0]
    if not found.named or found.user or found.who:
        return []
    said = {"server": db.service, "database": d}
    out = [("db.backup", said, f"Back up database {d}")]
    if t:
        out.append(("dbtable.export", {**said, "table": t}, f"Export {t} to a file"))
    return out + [("db.export", said, f"Export {d} to a file"), ("db.restore", said, f"Restore {d}")]


# ---------- how it looks in SQL ----------

# (what the sentence says, for MariaDB, for PostgreSQL). {t} is the table that was named. "=" is the same as the one before.
HINTS = [(re.compile(rf"(?i){p}"), my, my if pg == "=" else pg) for p, my, pg in [
    (r"^(?:add|create|make|new)\b.*\brole\b", "CREATE ROLE {role};", "="), (r"\bto (?:innodb|myisam|aria)\b", "ALTER TABLE {t} ENGINE = InnoDB;", None), (r"\btidy up\b.*\btable\b|\boptimi[sz]e\b.*\btable\b", "OPTIMIZE TABLE {t};", "VACUUM ANALYZE {t};"),
    (r"\bown rows\b", "CREATE VIEW name AS SELECT * FROM {t} WHERE owner = SUBSTRING_INDEX(USER(), '@', 1);", "ALTER TABLE {t} ENABLE ROW LEVEL SECURITY; CREATE POLICY name ON {t} USING (owner = current_user);"),
    (r"\b(?:must|may) (?:always |never |not )?be (?:above|below|over|under|more|less|at least|at most|between|bigger|smaller|greater)\b", "ALTER TABLE {t} ADD CHECK (price > 0);", "="),
    (r"^who owns\b", "~MariaDB knows no owner. Who may use it: SELECT user, host FROM mysql.db WHERE db = '{d}';", "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = '{d}';"),
    (r"^(?:please )?(?:lock|close|block)\b.*\bdatabase\b", "~MariaDB can't lock one database. Lock its users: ALTER USER 'name'@'localhost' ACCOUNT LOCK;", "ALTER DATABASE {d} ALLOW_CONNECTIONS false;"),
    (r"\bfirst (?:\d+ )?rows\b", "SELECT * FROM {t} LIMIT 20;", "="),
    (r"\bbiggest\b.*\btables?\b|\btables?\b.*\bbiggest\b", "SELECT table_name, data_length + index_length FROM information_schema.tables WHERE table_schema = DATABASE() ORDER BY 2 DESC;", "SELECT relname, pg_total_relation_size(relid) FROM pg_stat_user_tables ORDER BY 2 DESC;"),
    (r"\b(?:size of|how big is|how large is)\b.*\btable\b", "SELECT data_length + index_length FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = '{t}';", "SELECT pg_size_pretty(pg_total_relation_size('{t}'));"),
    (r"\btables?\b.*\b(?:read|used|written|changed) (?:the )?most\b|\btables?\b.*\b(?:not|never|un) ?used\b|\bunused tables\b", "SELECT table_name, rows_read, rows_changed FROM information_schema.table_statistics; (counted since SET GLOBAL userstat = ON;)", "SELECT relname, seq_scan + coalesce(idx_scan, 0), n_tup_ins + n_tup_upd + n_tup_del FROM pg_stat_user_tables ORDER BY 2 DESC;"),
    (r"\bindex(?:es)?\b.*\bmissing\b|\bmissing\b.*\bindex|\btables?\b.*\bwithout (?:an? )?index|\b(?:whole|entire|full) tables?\b", "SELECT * FROM sys.schema_tables_with_full_table_scans; or for one question: EXPLAIN SELECT ...;", "SELECT relname, seq_scan, idx_scan, n_live_tup FROM pg_stat_user_tables ORDER BY 2 DESC;"),
    (r"\bonly \d+ connections?\b|\bto \d+ connections?\b", None, "ALTER DATABASE {d} CONNECTION LIMIT 20;"), (r"\bdatabase\b.*\bread[ -]?only\b", None, "ALTER DATABASE {d} SET default_transaction_read_only = on;"), (r"\brole\b.*\bto\b", "GRANT {role} TO {u};", "="), (r"\brole\b.*\bfrom\b", "REVOKE {role} FROM {u};", "="),
    (r"^run \w+ in\b.*\bevery\b", "CREATE EVENT name ON SCHEDULE EVERY 1 DAY DO CALL name();", None), (r"\b(add|new|create)\b.*\bcolumn", "ALTER TABLE {t} ADD COLUMN name VARCHAR(100);", "ALTER TABLE {t} ADD COLUMN name text;"),
    (r"\b(remove|delete|drop)\b.*\bcolumn", "ALTER TABLE {t} DROP COLUMN name;", "="), (r"\brename\b.*\bcolumn", "ALTER TABLE {t} RENAME COLUMN old TO new;", "="),
    (r"\b(type|required|not null|null)\b.*\bcolumn|\bcolumn\b.*\b(type|required|null)\b|\bmake\b.*\brequired", "ALTER TABLE {t} MODIFY name VARCHAR(100) NOT NULL;", "ALTER TABLE {t} ALTER COLUMN name SET NOT NULL;"),
    (r"\bdefault\b", "ALTER TABLE {t} ALTER COLUMN name SET DEFAULT 'value';", "="), (r"\bfull ?text\b", "ALTER TABLE {t} ADD FULLTEXT INDEX name (column);", "CREATE INDEX name ON {t} USING gin (to_tsvector('english', column));"),
    (r"\b(show|see|list|which|what)\b.*\bcolumns\b.*\bpersonal|\bpersonal data\b", "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = DATABASE() AND column_name REGEXP 'mail|name|phone|birth|street';", "SELECT table_name, column_name FROM information_schema.columns WHERE column_name ~ 'mail|name|phone|birth|street';"),
    (r"\bfind\b.*\bcolumn", "SELECT table_name, column_name FROM information_schema.columns WHERE column_name = 'name';", "="), (r"\bcolumns?\b", "DESCRIBE {t};", "\\d {t}"),
    (r"\b(double|duplicate)\b.*\bindex", "SELECT table_name, column_name, COUNT(*) FROM information_schema.statistics WHERE table_schema = DATABASE() AND seq_in_index = 1 GROUP BY 1, 2 HAVING COUNT(*) > 1;", "SELECT indrelid::regclass, array_agg(indexrelid::regclass) FROM pg_index GROUP BY indrelid, indkey HAVING count(*) > 1;"),
    (r"\b(nobody|unused|not used|never used)\b.*\bindex|\bindex\w*\b.*\b(nobody|unused|not used|never)", "SELECT * FROM sys.schema_unused_indexes;", "SELECT relname, indexrelname FROM pg_stat_user_indexes WHERE idx_scan = 0;"),
    (r"\bsize\b.*\bindex|\bindex\w*\b.*\bsize\b|\bhow big\b.*\bindex", "SELECT table_name, index_length FROM information_schema.tables WHERE table_schema = DATABASE();", "SELECT relname, pg_size_pretty(pg_indexes_size(relid)) FROM pg_stat_user_tables;"),
    (r"\b(rebuild|reindex)\b", "OPTIMIZE TABLE {t};", "REINDEX TABLE {t};"), (r"\brename\b.*\bindex", "ALTER TABLE {t} RENAME INDEX old TO new;", "ALTER INDEX old RENAME TO new;"), (r"\b(remove|delete|drop)\b.*\bindex", "DROP INDEX name ON {t};", "DROP INDEX name;"),
    (r"\bunique\b.*\bindex", "CREATE UNIQUE INDEX name ON {t} (column);", "="), (r"\bwithout (blocking|locking)\b.*|\bindex\b.*\bwithout", "ALTER TABLE {t} ADD INDEX name (column), ALGORITHM=INPLACE, LOCK=NONE;", "CREATE INDEX CONCURRENTLY name ON {t} (column);"),
    (r"\b(add|create|new|make|build)\b.*\bindex", "CREATE INDEX name ON {t} (column);", "="), (r"\buses?\b.*\bindex", "EXPLAIN SELECT * FROM {t} WHERE column = 1;", "="), (r"\bhow far\b.*\bindex", "SHOW PROCESSLIST;", "SELECT * FROM pg_stat_progress_create_index;"),
    (r"\bindex", "SHOW INDEX FROM {t};", "\\d {t}"), (r"\brefresh\b.*\bview", None, "REFRESH MATERIALIZED VIEW name;"), (r"\b(remove|delete|drop)\b.*\bview", "DROP VIEW name;", "="), (r"\b(add|create|new|make)\b.*\bview", "CREATE VIEW name AS SELECT * FROM {t} WHERE column = 1;", "="),
    (r"\bviews?\b", "SHOW FULL TABLES WHERE table_type = 'VIEW';", "\\dv"), (r"\b(code|source)\b.*\b(procedure|function)", "SHOW CREATE PROCEDURE name;", "\\sf name"), (r"\b(run|call|start|execute)\b.*\bprocedure", "CALL name();", "="), (r"\b(remove|delete|drop)\b.*\bprocedure", "DROP PROCEDURE name;", "="),
    (r"\b(add|create|new|make)\b.*\b(procedure|function)", "CREATE PROCEDURE name() UPDATE {t} SET column = 1;", "CREATE PROCEDURE name() LANGUAGE sql AS $$ UPDATE {t} SET column = 1 $$;"), (r"\b(procedures?|functions?)\b", "SHOW PROCEDURE STATUS WHERE Db = DATABASE();", "\\df"),
    (r"\b(turn off|disable|stop)\b.*\btrigger|\btrigger\b.*\boff\b", "DROP TRIGGER name;", "ALTER TABLE {t} DISABLE TRIGGER name;"), (r"\b(remove|delete|drop)\b.*\btrigger", "DROP TRIGGER name;", "DROP TRIGGER name ON {t};"),
    (r"\b(add|create|new|make)\b.*\btrigger", "CREATE TRIGGER name BEFORE INSERT ON {t} FOR EACH ROW SET NEW.column = NOW();", "CREATE TRIGGER name BEFORE INSERT ON {t} FOR EACH ROW EXECUTE FUNCTION name();"), (r"\btriggers?\b", "SHOW TRIGGERS;", "SELECT tgname, tgrelid::regclass FROM pg_trigger WHERE NOT tgisinternal;"),
    (r"\bevent scheduler\b", "SET GLOBAL event_scheduler = ON;", None), (r"\b(database )?events?\b", "SHOW EVENTS;", None), (r"\bevery (night|day|hour)\b", "CREATE EVENT name ON SCHEDULE EVERY 1 DAY DO DELETE FROM {t} WHERE created < NOW() - INTERVAL 1 YEAR;", None),
    (r"\breset\b.*\bsequence|\bsequence\b.*\breset|\bnext (?:number|id)\b", "ALTER TABLE {t} AUTO_INCREMENT = 1000;", "SELECT setval('{t}_id_seq', (SELECT max(id) FROM {t}));"), (r"\bsequences?\b", "SELECT table_name, auto_increment FROM information_schema.tables WHERE table_schema = DATABASE();", "\\ds"),
    (r"\bnumbers\b.*\brun out\b|\bauto.?increment\b", "SELECT table_name, auto_increment FROM information_schema.tables WHERE table_schema = DATABASE();", "SELECT * FROM pg_sequences;"),
    (r"\b(remove|delete|drop)\b.*\bforeign key", "ALTER TABLE {t} DROP FOREIGN KEY name;", "ALTER TABLE {t} DROP CONSTRAINT name;"), (r"\b(add|create|new)\b.*\bforeign key", "ALTER TABLE {t} ADD FOREIGN KEY (customer_id) REFERENCES customers (id);", "="),
    (r"\bforeign keys?\b", "SELECT constraint_name, table_name, referenced_table_name FROM information_schema.referential_constraints WHERE constraint_schema = DATABASE();", "\\d {t}"), (r"\b(without|no)\b.*\bprimary key", "SELECT table_name FROM information_schema.tables t WHERE table_schema = DATABASE() AND NOT EXISTS (SELECT 1 FROM information_schema.table_constraints c WHERE c.table_schema = t.table_schema AND c.table_name = t.table_name AND constraint_type = 'PRIMARY KEY');", "SELECT relname FROM pg_class c WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace AND NOT EXISTS (SELECT 1 FROM pg_index WHERE indrelid = c.oid AND indisprimary);"),
    (r"\bprimary key", "ALTER TABLE {t} ADD PRIMARY KEY (id);", "="), (r"\bunique\b", "ALTER TABLE {t} ADD UNIQUE (column);", "="), (r"\bcheck\b.*\b(rule|price|above|that)\b", "ALTER TABLE {t} ADD CHECK (price > 0);", "="), (r"\b(constraints?|rules)\b", "SHOW CREATE TABLE {t};", "\\d {t}"),
    (r"\b(add|new|create)\b.*\bpartition", "ALTER TABLE {t} ADD PARTITION (PARTITION name VALUES LESS THAN (2027));", "CREATE TABLE name PARTITION OF {t} FOR VALUES FROM ('2027-01-01') TO ('2027-02-01');"), (r"\b(remove|delete|drop)\b.*\bpartition", "ALTER TABLE {t} DROP PARTITION name;", "DROP TABLE name;"), (r"\bsplit\b", "ALTER TABLE {t} PARTITION BY RANGE (YEAR(created)) (PARTITION p2026 VALUES LESS THAN (2027));", "CREATE TABLE {t}_new (LIKE {t}) PARTITION BY RANGE (created);"),
    (r"\bpartitions?\b", "SELECT partition_name, table_rows FROM information_schema.partitions WHERE table_name = '{t}';", "\\d+ {t}"), (r"^(?:which|what|show|list)\b.*\b(?:myisam|engine)\b|\bengine of the tables\b", "SELECT table_name, engine FROM information_schema.tables WHERE table_schema = DATABASE();", None), (r"\bmyisam\b.*|\bengine\b", "ALTER TABLE {t} ENGINE = InnoDB;", None), (r"\b(create|new|make)\b.*\bschema|\bschema\b.*\bcreate", None, "CREATE SCHEMA name;"), (r"\bschemas?\b", None, "\\dn"),
    (r"\b(add|install|create|turn on)\b.*\bextension", None, "CREATE EXTENSION name;"), (r"\bextensions?\b", None, "\\dx"), (r"\bsince\b.*\bvacuum|\bautovacuum\b|\blast vacuum", None, "SELECT relname, last_vacuum, last_autovacuum FROM pg_stat_user_tables;"), (r"\bbloat", None, "SELECT relname, n_dead_tup, n_live_tup FROM pg_stat_user_tables ORDER BY 2 DESC;"),
    (r"\b(space|vacuum)\b.*\bback|\bgive\b.*\bspace|\bvacuum\b", "OPTIMIZE TABLE {t};", "VACUUM FULL {t};"), (r"\bmove\b.*\bold\b|\barchive\b", "CREATE TABLE {t}_old AS SELECT * FROM {t} WHERE created < '2025-01-01';", "="), (r"\bmove\b.*\bto\b.*\bdisk|\btablespace\b.*|\bmove\b.*\btablespace", "ALTER TABLE {t} TABLESPACE name;", "ALTER TABLE {t} SET TABLESPACE name;"), (r"\bmove\b.*\btable\b", "RENAME TABLE {t} TO other.{t};", "ALTER TABLE {t} SET SCHEMA name;"),
    (r"\brename\b", "RENAME TABLE {t} TO {to};", "ALTER TABLE {t} RENAME TO {to};"), (r"\bempty\b.*\btables\b|\btables\b.*\bempty\b", "SELECT table_name FROM information_schema.tables WHERE table_rows = 0 AND table_schema = DATABASE();", "SELECT relname FROM pg_stat_user_tables WHERE n_live_tup = 0;"), (r"\bempty\b", "TRUNCATE TABLE {t};", "="), (r"\bowner\b", None, "ALTER TABLE {t} OWNER TO name;"), (r"\bcomment\b", "ALTER TABLE {t} COMMENT = 'text';", "COMMENT ON TABLE {t} IS 'text';"),
    (r"\bcompress", "ALTER TABLE {t} ROW_FORMAT = COMPRESSED;", None), (r"\bcharacter set\b", "ALTER TABLE {t} CONVERT TO CHARACTER SET utf8mb4;", None), (r"\bcopy\b.*\btable\b|\bcopy of\b", "CREATE TABLE {t}_copy AS SELECT * FROM {t};", "="), (r"\bhow\b.*\btable\b.*\bmade\b|\bcreate command\b", "SHOW CREATE TABLE {t};", "\\d {t}"),
    (r"\bunlock\b", "UNLOCK TABLES;", "COMMIT;"), (r"\block\b", "LOCK TABLES {t} READ;", "LOCK TABLE {t} IN SHARE MODE;"), (r"\bdeadlocks?\b", "SHOW ENGINE INNODB STATUS;", "SELECT datname, deadlocks FROM pg_stat_database;"), (r"\bprepared\b", "XA RECOVER;", "SELECT * FROM pg_prepared_xacts;"), (r"\btransactions?\b", "SELECT * FROM information_schema.innodb_trx;", "SELECT pid, xact_start, state, query FROM pg_stat_activity WHERE xact_start IS NOT NULL ORDER BY 2;"),
    (r"\bslots?\b", None, "SELECT slot_name, active FROM pg_replication_slots;"), (r"\bpublication", None, "CREATE PUBLICATION name FOR TABLE {t};"), (r"\brow[ -]level", None, "ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;"), (r"\bstatistics\b.*\bquer|\bmost often\b", "SELECT digest_text, count_star FROM performance_schema.events_statements_summary_by_digest ORDER BY 2 DESC LIMIT 20;", "SELECT calls, query FROM pg_stat_statements ORDER BY 1 DESC LIMIT 20;"),
    (r"\breal times\b|\banalyze\b", "ANALYZE SELECT * FROM {t};", "EXPLAIN ANALYZE SELECT * FROM {t};"), (r"\bplan\b|\bexplain\b", "EXPLAIN SELECT * FROM {t};", "="), (r"\bonly read\b|\bread only\b|\blet\b.*\bread\b", "GRANT SELECT ON {t} TO {u};", "="), (r"\blet\b.*\bwrite\b", "GRANT SELECT, INSERT, UPDATE ON {t} TO {u};", "="),
    (r"\bdouble\b|\bduplicate", "SELECT column, COUNT(*) FROM {t} GROUP BY column HAVING COUNT(*) > 1;", "="), (r"\b(delete|remove)\b.*\bold\b", "DELETE FROM {t} WHERE created < '2025-01-01';", "="), (r"\b(remove|delete|drop)\b.*\btable\b", "DROP TABLE {t};", "="), (r"\b(remove|delete|erase)\b", "DELETE FROM {t} WHERE id = 1;", "="), (r"\b(create|new|make)\b.*\btable\b", "CREATE TABLE name (id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(100));", "CREATE TABLE name (id serial PRIMARY KEY, name text);"),
    (r"\b(add|insert|new)\b", "INSERT INTO {t} (column) VALUES ('value');", "="), (r"\breplace\b", "UPDATE {t} SET column = REPLACE(column, 'old', 'new');", "="), (r"\b(change|set|update|raise|hide)\b", "UPDATE {t} SET column = 'value' WHERE id = 1;", "="), (r"\bjoin\b|\btogether\b", "SELECT * FROM {t} JOIN other ON other.id = {t}.other_id;", "="), (r"\bwithout a\b", "SELECT * FROM {t} LEFT JOIN other ON other.id = {t}.other_id WHERE other.id IS NULL;", "="),
    (r"\b(count|how many)\b.*\b(by|per|each)\b", "SELECT column, COUNT(*) FROM {t} GROUP BY column;", "="), (r"\bhow many\b|\bcount\b", "SELECT COUNT(*) FROM {t};", "="), (r"\bsum\b|\badd up\b|\btotal\b", "SELECT SUM(column) FROM {t};", "="), (r"\baverage\b", "SELECT AVG(column) FROM {t};", "="), (r"\b(newest|latest|last)\b", "SELECT * FROM {t} ORDER BY id DESC LIMIT 20;", "="), (r"\btables\b", "SHOW TABLES;", "\\dt"), (r"", "SELECT * FROM {t} WHERE column = 'value';", "="),
]]


# The same for the users of a database. {u} is the user, as SQL writes it. A text that starts with "~" is no SQL. The hint
# with {u} needs a user: "only 10 connections to shop" has none, and that is about the database.
USER_HINTS = [(re.compile(rf"(?i){p}"), my, my if pg == "=" else pg) for p, my, pg in [
    (r"^(?:please )?(?:back ?up|save|export|dump|copy|move|transfer)\b.*\b(?:users?|accounts?|rights|privileges|permissions|grants)\b", "SHOW CREATE USER {u}; SHOW GRANTS FOR {u}; (what they show makes the same user again, also on another server)",
     "SELECT rolname, rolpassword FROM pg_authid WHERE rolcanlogin; (CREATE USER name PASSWORD 'SCRAM-...'; makes the same user again, also on another server)"),
    (r"^(?:please )?(?:restore|bring back|get back|import|load)\b.*\b(?:users?|accounts?|rights|privileges|permissions|grants)\b", "~One line for each of them: CREATE USER {u} IDENTIFIED BY 'password'; or a file with all lines: source /path/users.sql",
     "~One line for each of them: CREATE USER {u} PASSWORD 'password'; or a file with all lines: \\i /path/users.sql"),
    (r"\bpassword\b.*\b(?:every|expires?|after|runs? out|days?)\b", "ALTER USER {u} PASSWORD EXPIRE INTERVAL {n} DAY;", "ALTER USER {u} VALID UNTIL '{day}';"),
    (r"^(?:add|create|make|new)\b(?=.*\busers?\b).*\b(?:only read|read[ -]only|only reading)\b", "CREATE USER {u} IDENTIFIED BY 'password'; GRANT SELECT ON {d}.* TO {u};", "CREATE USER {u} PASSWORD 'password'; GRANT SELECT ON ALL TABLES IN SCHEMA public TO {u};"),
    (r"^(?:add|create|make|new)\b.*\busers?\b.*\blist\b", "CREATE USER 'anna'@'localhost' IDENTIFIED BY 'password', 'ben'@'localhost' IDENTIFIED BY 'password';", "~One line for each of them: CREATE USER name PASSWORD 'password'; or a file with all lines: \\i /path/users.sql"),
    (r"\b(?:make|let)\b.*\b(?:admin|administrator|superuser)\b", "GRANT ALL PRIVILEGES ON *.* TO {u} WITH GRANT OPTION;", "ALTER USER {u} SUPERUSER;"),
    (r"\b(?:admins?|administrators?|superusers?)\b", "SELECT user, host FROM mysql.user WHERE Super_priv = 'Y';", "SELECT rolname FROM pg_roles WHERE rolsuper;"),
    (r"^(?:add|create|new)\b.*\busers?\b", "CREATE USER {u} IDENTIFIED BY 'password'; GRANT ALL PRIVILEGES ON {d}.* TO {u};", "CREATE USER {u} PASSWORD 'password'; GRANT ALL ON SCHEMA public TO {u}; GRANT ALL ON ALL TABLES IN SCHEMA public TO {u};"),
    (r"^(?:delete|drop|remove)\b.*\busers?\b", "DROP USER {u};", "="), (r"^rename\b", "RENAME USER {u} TO '{to}'@'localhost';", "ALTER USER {u} RENAME TO {to};"),
    (r"\b(?:no|without a?)\s*passwords?\b", "SELECT user, host FROM mysql.user WHERE authentication_string = '';", "SELECT rolname FROM pg_authid WHERE rolcanlogin AND rolpassword IS NULL;"),
    (r"\bpassword\b", "ALTER USER {u} IDENTIFIED BY 'new password';", "ALTER USER {u} PASSWORD 'new password';"),
    (r"^(?:please )?unlock\b", "ALTER USER {u} ACCOUNT UNLOCK;", "ALTER USER {u} LOGIN;"), (r"^(?:please )?(?:lock|block|disable)\b", "ALTER USER {u} ACCOUNT LOCK;", "ALTER USER {u} NOLOGIN;"),
    (r"\b\d+ (?:quer(?:y|ies)|questions?)\b", "ALTER USER {u} WITH MAX_QUERIES_PER_HOUR {n};", "~PostgreSQL can't limit how many questions a user asks. Only the connections: ALTER USER {u} CONNECTION LIMIT 10;"),
    (r"\b\d+ connections?\b", "ALTER USER {u} WITH MAX_USER_CONNECTIONS {n};", "ALTER USER {u} CONNECTION LIMIT {n};"),
    (r"\bencrypted\b|\bencryption\b", "ALTER USER {u} REQUIRE SSL;", "~In PostgreSQL that isn't SQL, but a line in a file: hostnossl all {u} all reject. Type: edit pg_hba.conf"),
    (r"\bconnects?\b.*\bfrom\b|\bonly from\b", "CREATE USER {u2} IDENTIFIED BY 'password'; GRANT ALL PRIVILEGES ON {d}.* TO {u2};", "~In PostgreSQL that isn't SQL, but a line in a file: host all {u} {ip}/32 scram-sha-256. Type: edit pg_hba.conf"),
    (r"\bowner\b", "~MariaDB knows no owner. Every right in it comes with: GRANT ALL PRIVILEGES ON {d}.* TO {u};", "ALTER DATABASE {d} OWNER TO {u};"),
    (r"^(?:take|remove|revoke|delete)\b", "REVOKE ALL PRIVILEGES ON {d}.* FROM {u};", "REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {u};"),
    (r"^(?:what|which)\b.*\b(?:can|may)\b|\b(?:rights?|privileges?|permissions?|grants?)\b.*\bof (?!all\b)", "SHOW GRANTS FOR {u};", "SELECT table_name, privilege_type FROM information_schema.role_table_grants WHERE grantee = '{u}';"),
    (r"^(?:list|show|see|which|what|all)\b.*\b(?:rights|privileges|permissions|grants)\b", "SELECT * FROM information_schema.schema_privileges;", "\\dp"),
    (r"^(?:who)\b|\bwho (?:can|may|has)\b", "SELECT user, host FROM mysql.db WHERE db = '{d}';", "SELECT DISTINCT grantee FROM information_schema.role_table_grants;"),
    (r"^(?:show|list|see|which|how many|all)\b.*\busers?\b", "SELECT user, host FROM mysql.user;", "\\du"),
    (r"\blet\b.*\bread\b|\bonly read|\bread[ -]only\b", "GRANT SELECT ON {d}.* TO {u};", "GRANT SELECT ON ALL TABLES IN SCHEMA public TO {u};"),
    (r"^(?:give|let|grant|allow|add)\b", "GRANT ALL PRIVILEGES ON {d}.* TO {u};", "GRANT ALL ON ALL TABLES IN SCHEMA public TO {u};"),
    (r"\busers?\b", "SELECT user, host FROM mysql.user;", "\\du"),
]]
NO_NAME = {"another", "other", "server", "servers", "file", "files", "backup", "copy", "list", "table", "tables", "row", "rows", "role", "roles", "column", "columns", "them", "it", "remote", "that", "who", "with", "from", "of", "to", "for", "in", "on", "can", "may", "must", "only", "password", "passwords", "rights", "and", "a", "an", "the", "new", "all", "user", "users", "database", "databases", "access", "this", "my", "is", "are",
           "do", "does", "every", "not", "no", "me", "us", "people", "somebody", "someone", "everybody", "called", "named", "read", "connections", "or", "at", "by", "right", "account", "accounts", "admin", "administrator", "as", "use", "how", "what", "mariadb", "mysql", "postgresql", "postgres"}


def called(line):
    """The name of the user in a sentence, when it isn't one that is there yet: "add database user carla"."""
    for p in (r"\buser\s+(?:called\s+|named\s+)?([a-z_][\w-]*)", r"\b(?:give|let|make|lock|unlock|allow|limit|to|of|for|from)\s+(?:the\s+)?(?:database\s+)?(?:user\s+)?([a-z_][\w-]*)"):
        for m in re.finditer(p, line, re.I):
            if m.group(1).lower() not in NO_NAME and not m.group(1).isdigit():
                return m.group(1)
    return ""


def written(ui, db, user):
    """A user as SQL writes it, with where it comes from, or ""."""
    if not user:
        return ""
    people = next((p for d, _, p in names(ui) if d.service == db.service), {})
    name = next((p for p in people if p.lower() == user.lower()), user)
    if db.kind != "mysql":
        return name if re.fullmatch(r"[a-z_][a-z0-9_]*", name) else db.ident(name)
    return f"{databases.lit(name)}@{databases.lit((people.get(name) if isinstance(people, dict) else '') or 'localhost')}"


def plain(db, name):
    """A name as SQL takes it. my-shop needs quotes, shop doesn't."""
    return name if re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?" if db.kind == "mysql" else r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)?", name) else db.ident(name)


def hint(db, line, table="", name="", user=""):
    """How the SQL for a sentence looks, or "" when there is no sentence. user: as SQL writes it."""
    if not line:
        return ""
    line, my = " ".join(line.split()), db.kind == "mysql"
    new = called(re.sub(rf"(?i)\b(?:for|to|of|in|on|from) {re.escape(name)}\b", " ", line) if name else line)
    new = "" if new.lower() == name.lower() else new
    ip = (re.search(r"\d+(?:\.\d+){3}", line) or [""])[0]
    whom = user or (f"'{new or 'name'}'@'{ip or 'localhost'}'" if my else new or "name")
    to = re.search(r"(?i)\bto\s+([\w-]+)[.?!]?$", line)
    n = (re.findall(r"(?<![\d.])(\d+)(?![\d.])", line) or ["10"])[-1]
    m = WIPE.match(line)
    if m and not table:
        said = "DROP DATABASE {d}; CREATE DATABASE {d};" if my else "DROP SCHEMA public CASCADE; CREATE SCHEMA public AUTHORIZATION pg_database_owner; GRANT USAGE ON SCHEMA public TO public;"
    else:
        says_who = not table and (WHO.search(line) or WHO_DOES.search(line))
        said = next((a if my else b for p, a, b in USER_HINTS if p.search(line) and (user or new or "{u" not in (a if my else b) or WHO.search(line))), None) if says_who else None
        for pattern, a, b in HINTS if said is None else ():
            if pattern.search(line):
                said = a if my else b
                if said is None or not table and pattern.pattern == "(?i)":
                    return "Type SQL here."
                break
    if said is None:
        return ""
    if "{u2}" in said:                          # the same user, but from another address
        said = said.replace("{u2}", re.sub(r"@'[^']*'$", "", whom) + f"@'{ip or '%'}'")
    role = re.search(r"(?i)\brole\s+(?:called\s+|named\s+)?(?!to\b|from\b|in\b|for\b|of\b)([a-z_][\w-]*)", line)
    said = said.replace("'{d}'", databases.lit(name or "name")).replace("'{t}'", databases.lit(table or "table"))
    for k, v in (("{t}", plain(db, table or "table")), ("{d}", plain(db, name or "name")), ("{u}", whom), ("{role}", role.group(1) if role else "name"), ("{n}", n), ("{ip}", ip or "10.0.0.5"), ("{to}", to.group(1) if to else "new"), ("{day}", time.strftime("%Y-%m-%d", time.localtime(time.time() + min(int(n), 9999) * 86400)))):
        said = said.replace(k, v)
    return said[1:] if said.startswith("~") else "Here it is SQL, like: " + said


# ---------- Redis ----------

KEY = r"\bkeys?\s+(?!in\b|of\b|names?\b|from\b|use\b|and\b|with\b|that\b)([^\s,;?]+)"
REDIS_HINTS = [(re.compile(rf"(?i){p}"), said) for p, said in [
    (r"^(?:please\s+)?(?:empty|flush|clear|wipe|erase)\b|^(?:delete|remove)\s+(?:everything|all)\b", "FLUSHALL"), (r"^(?:delete|remove)\b.*\bkeys?\b", "DEL {k}"), (r"^rename\b.*\bkey", "RENAME {k} new"),
    (r"\b(?:expires?|run out|how long)\b.*|\bkey\b.*\bseconds\b", "EXPIRE {k} 3600"), (r"^(?:change|set|add|create|make|write|update)\b.*\bkey", "SET {k} value"), (r"\bbiggest keys\b|\bkeys\b.*\bmost memory\b|\b(?:size|memory)\b.*\bkey", "MEMORY USAGE {k}"),
    (r"\bhow many keys\b|\bcount\b.*\bkeys\b", "DBSIZE"), (KEY, "GET {k}, or HGETALL {k} when it has fields"), (r"\bkeys\b", "KEYS *"),
]]


def redis_hint(line, here=False):
    """How a sentence about what is in Redis goes there, or "". here: Redis is open, so it needn't be named."""
    if not here and not re.search(r"(?i)\b(?:redis|valkey)\b", line):
        return ""
    said = next((s for p, s in REDIS_HINTS if p.search(line.strip())), "")
    m = re.search(rf"(?i){KEY}", line)
    return "Here it is a command of Redis, like: " + said.replace("{k}", m.group(1) if m else "name") if said else ""
