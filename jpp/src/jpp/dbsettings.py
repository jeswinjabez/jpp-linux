"""One screen with every setting of the database servers, in plain words, with what it is now. Each one can also be found
with the search. Nobody has to know the names of the settings or their file."""
import difflib
import os
import re

from . import databases, dbserver, system
from .databases import ask, engine, lit, sql
from .steps import ACTIONS, Put, Run, Stop, action, carry_out, guided, is_number, is_port, lines_of, look, q, read

RESTARTS = "The database server restarts for this, so programs lose their connection for a moment."
AT_ONCE = "It works straight away, without a restart, and also after the next one."


class Setting:
    """my, pg: (name in MariaDB or PostgreSQL, kind). Kinds: mb, sec, onoff, n:low-high, or a list of (value, words)."""

    def __init__(self, key, label, question, my=None, pg=None, notes=(), restart=False, also=None, note=""):
        self.key, self.label, self.question, self.my, self.pg, self.restart, self.also, self.note = key, label, question, my, pg, restart, also or {}, note


ZONES = [("SYSTEM", "The same as the server"), ("+00:00", "UTC"), ("Europe/Berlin", "Berlin"), ("Europe/London", "London"), ("America/New_York", "New York"), ("America/Los_Angeles", "Los Angeles"), ("Asia/Kolkata", "Kolkata"), ("Asia/Dubai", "Dubai"), ("Asia/Singapore", "Singapore"), ("Asia/Tokyo", "Tokyo"), ("Australia/Sydney", "Sydney"), ("other", "Another one")]
ALL = [Setting(*a, **k) for a, k in [
    (("sortmem", "Memory for one sort", "How many MB may one question use for sorting?", ("sort_buffer_size", "mb"), ("work_mem", "mb")), {"note": "Each connection can use this much, more than once. Too much for many connections fills the memory."}),
    (("tmptable", "Size of temporary tables in memory", "Up to how many MB stays a temporary table in memory?", ("tmp_table_size", "mb"), ("temp_buffers", "mb")), {"also": {"mysql": ["max_heap_table_size"]}, "note": "Bigger ones are written to the disk, which is slower."}),
    (("idle", "End idle connections", "After how many minutes without a question? 0 means never.", ("wait_timeout", "min"), ("idle_session_timeout", "min")), {"also": {"mysql": ["interactive_timeout"]}, "note": "Programs that keep connections open must connect again after that."}),
    (("longest", "Longest time for one question", "After how many seconds is a question stopped? 0 means never.", ("max_statement_time", "sec"), ("statement_timeout", "sec")), {"note": "Careful: backups and big jobs are stopped too when they take longer."}),
    (("packet", "Biggest packet allowed", "How many MB may one question or one row have?", ("max_allowed_packet", "mb"), None), {"note": "Programs notice it with their next connection."}),
    (("charset", "Character set of the server", "Which one do new databases get?", ("character_set_server", [("utf8mb4", "utf8mb4   every language, and emoji"), ("latin1", "latin1   only Western Europe, for very old programs"), ("utf8mb3", "utf8mb3   the older kind of utf8")]), None), {"note": "Databases that are there already stay as they are."}),
    (("zone", "Time zone of the database", "Which time zone?", ("time_zone", ZONES), ("timezone", ZONES)), {}),
    (("sqlmode", "How strict SQL is", "How strict?", ("sql_mode", [("STRICT_TRANS_TABLES,ERROR_FOR_DIVISION_BY_ZERO,NO_AUTO_CREATE_USER,NO_ENGINE_SUBSTITUTION", "The usual   wrong values are refused"), ("ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,NO_ZERO_IN_DATE,NO_ZERO_DATE,ERROR_FOR_DIVISION_BY_ZERO,NO_AUTO_CREATE_USER,NO_ENGINE_SUBSTITUTION", "Very strict   like MySQL 8"),
     ("NO_AUTO_CREATE_USER,NO_ENGINE_SUBSTITUTION", "Relaxed   for old programs: wrong values are cut to fit"), ("ANSI,STRICT_TRANS_TABLES", "ANSI   as the SQL standard says")]), None), {"note": "Programs notice it with their next connection."}),
    (("slowlimit", "From when a question is slow", "From how many seconds on is a question remembered as slow?", ("long_query_time", "sec"), ("log_min_duration_statement", "sec")), {"also": {"mysql": ["slow_query_log=1"]}, "note": "To see them, type: slow queries"}),
    (("allqueries", "Write down every question", "On or off", ("general_log", "onoff"), ("log_statement", [("all", "On   every question goes into the log"), ("ddl", "Only changes of tables"), ("none", "Off")])), {"note": "The log grows quickly and can show what is private. Turn it off again soon."}),
    (("noindex", "Remember questions that read whole tables", "On or off", ("log_queries_not_using_indexes", "onoff"), None), {"also": {"mysql": ["slow_query_log=1"]}, "note": "They show up with the slow queries. To see them, type: slow queries"}),
    (("binlog", "Binary log: remember every change", "On or off", ("log_bin", [("mysql-bin", "On"), ("off", "Off")]), None), {"restart": True, "note": "It is needed for a live copy, and to go back to any minute. It uses room on the disk: 7 days are kept."}),
    (("binlogdays", "How long the binary logs are kept", "How many days?", ("expire_logs_days", "n:0-99"), ("wal_keep_size", "mb")), {"note": "0 keeps all of them."}),
    (("checkpoint", "How much is written between two checkpoints", "How many MB? More is faster, but starting after a crash takes longer.", ("innodb_log_file_size", "mb"), ("max_wal_size", "mb")), {"restart": "mysql"}),
    (("localfile", "Read files of the client (local_infile)", "On or off", ("local_infile", "onoff"), None), {"note": "Off is safer. LOAD DATA LOCAL doesn't work then."}),
    (("perfschema", "Performance schema: numbers about every question", "On or off", ("performance_schema", "onoff"), None), {"restart": True, "note": "It uses some memory, about 100 MB."}),
    (("querystats", "Remember how often each question runs", "On or off", None, ("shared_preload_libraries", "onoff")), {"restart": True}),
    (("tablestats", "Count how often tables are read", "On or off", ("userstat", "onoff"), None), {"note": "It costs very little. To see the numbers, open a database and type: SELECT * FROM information_schema.table_statistics;"}),
    (("idletrans", "End idle transactions", "After how many minutes? 0 means never.", ("idle_transaction_timeout", "min"), ("idle_in_transaction_session_timeout", "min")), {"note": "A program that began a change and forgot it blocks others. Its change is taken back then."}),
    (("autovacuum", "Tidy up by itself (autovacuum)", "How often?", None, ("autovacuum_vacuum_scale_factor", [("0.2", "The usual   when a fifth of a table changed"), ("0.05", "Often   for big tables with many changes"), ("0.01", "Very often"), ("off", "Never   not good for long")])), {"note": "Without it, tables grow and get slow."}),
    (("logins", "Write down every login", "On or off", ("server_audit_logging", "onoff"), ("log_connections", "onoff")), {"note": "To see them, type: database log"}),
    (("lockwaits", "Write down deadlocks and long waits", "On or off", ("innodb_print_all_deadlocks", "onoff"), ("log_lock_waits", "onoff")), {"note": "To see them, type: database log"}),
    (("events", "Jobs inside the database (event scheduler)", "On or off", ("event_scheduler", "onoff"), None), {}),
    (("walkeep", "Longest time between two checkpoints", "After how many minutes at the latest?", None, ("checkpoint_timeout", "min")), {}),
]]
BY_KEY = {s.key: s for s in ALL}


# ---------- what it is now ----------

def values(ui, db):
    """{name of a setting: what it is now, as text}"""
    if db.kind == "mysql":
        return {r[0].lower(): (r[1] if len(r) > 1 else "") for r in ask(ui, db, "SHOW GLOBAL VARIABLES;")}
    return {r[0].lower(): (r[1] if len(r) > 1 else "") for r in ask(ui, db, "SELECT name, current_setting(name) FROM pg_settings;")}


def number(text, kind):
    """A value of the database in the unit of the question: MB, seconds or minutes."""
    m = re.fullmatch(r"(-?[\d.]+)\s*([a-zA-Z]*)", text.strip())
    if not m:
        return text
    n, unit = float(m.group(1)), m.group(2)
    if n < 0:
        return "0"
    if kind == "mb":
        n = n / 1048576 if not unit else n * {"B": 1 / 1048576, "kB": 1 / 1024, "MB": 1, "GB": 1024, "TB": 1048576}.get(unit, 1)
    else:
        n = n * {"": 1, "ms": 0.001, "s": 1, "min": 60, "h": 3600, "d": 86400}.get(unit, 1) / (60 if kind == "min" else 1)
    return f"{n:.2f}".rstrip("0").rstrip(".")


def is_on(text):
    return text.lower() in ("on", "1", "yes", "true", "all", "mysql-bin")


def now_words(s, db, have):
    name, kind = (s.my if db.kind == "mysql" else s.pg)
    text = have.get(name, "")
    if s.key == "querystats":
        return "on" if "pg_stat_statements" in text else "off"
    if s.key == "autovacuum" and not is_on(have.get("autovacuum", "on")):
        return "never"
    if s.key == "logins" and db.kind == "mysql":
        return "on" if is_on(text) else "off"
    if s.key == "logins" and db.kind == "postgres":
        return "off" if text in ("off", "") else "on"
    if kind == "onoff":
        return "on" if is_on(text) else "off"
    if str(kind).startswith("n:"):
        return number(text, "sec")
    if kind in ("mb", "sec", "min"):
        n = number(text, kind)
        return {"mb": f"{n} MB", "sec": "no limit" if n == "0" and s.key in ("longest",) else "off" if n == "0" and text == "-1" else f"{n} seconds", "min": "never" if n == "0" else f"{n} minutes"}[kind]
    if isinstance(kind, list):
        return next((w.split("  ")[0] for v, w in kind if v == text or v == "off" and not is_on(text) or v == "mysql-bin" and is_on(text)), text or "none")
    return text


# ---------- change one ----------

def store(db, s, value, have):
    """The steps that make it so, now and after the next start."""
    name, kind = s.my if db.kind == "mysql" else s.pg
    old = have.get(name, "")
    if db.kind == "mysql":
        raw = str(int(float(value) * 1048576)) if kind == "mb" else str(int(float(value) * 60)) if kind == "min" else value
        if name == "wait_timeout" and raw == "0":
            raw = "31536000"
        path = f"{dbserver.folder_of(db)}/99-jpp-{s.key}.cnf"
        in_file = {"time_zone": "default_time_zone", "character_set_server": "character-set-server"}.get(name, name)
        lines = [f"{in_file} = {raw}"] if name != "log_bin" else (["log_bin = mysql-bin", "binlog_format = ROW", "server_id = 1", "expire_logs_days = 7"] if raw != "off" else ["skip-log-bin"])
        both = [f"SET GLOBAL {name} = {quoted(raw)};"]
        back = [f"SET GLOBAL {name} = {quoted(old)};"]
        for extra in s.also.get("mysql", []):
            other, _, fixed = extra.partition("=")
            lines.append(f"{other} = {fixed or raw}")
            both.append(f"SET GLOBAL {other} = {fixed or raw};")
            back.append(f"SET GLOBAL {other} = {quoted(have.get(other, '0'))};")
        if name == "character_set_server":
            lines.append(f"collation-server = {raw}_{'unicode_ci' if raw.startswith('utf8') else 'swedish_ci'}")
        plan = [Put(path, "# Written by j++: Database settings\n[mysqld]\n" + "\n".join(lines) + "\n", "644")]
        if s.restart in (True, "mysql"):
            return plan + [dbserver.restart(db)]
        return plan + [sql(db, " ".join(both), undo=" ".join(back))]
    raw = f"{value}MB" if kind == "mb" else f"{value}min" if kind == "min" else f"{value}s" if kind == "sec" else value
    if name == "log_min_duration_statement" and value == "0" or name == "log_min_duration_statement" and value == "-1":
        raw = "-1"
    if s.key == "zone" and raw in ("SYSTEM", "+00:00"):
        raw = "UTC" if raw != "SYSTEM" else (open("/etc/timezone").read().strip() if os.path.exists("/etc/timezone") else os.path.realpath("/etc/localtime").partition("zoneinfo/")[2]) or "UTC"
    pairs = [(name, raw)]
    if s.key == "logins":
        pairs.append(("log_disconnections", raw))
    if s.key == "zone":
        pairs.append(("log_timezone", raw))
    if s.key == "autovacuum":
        pairs = [("autovacuum", "off")] if raw == "off" else [("autovacuum", "on"), (name, raw), ("autovacuum_analyze_scale_factor", str(float(raw) / 2))]
    plan = [sql(db, " ".join(f"ALTER SYSTEM SET {n} = {lit(v)};" for n, v in pairs), undo=" ".join(f"ALTER SYSTEM SET {n} = {lit(have.get(n, ''))};" for n, v in pairs))]
    if s.restart is True:
        return plan + [dbserver.restart(db)]
    return plan + [sql(db, "SELECT pg_reload_conf();", undo="SELECT pg_reload_conf();", show="load the settings again")]


def quoted(value):
    return value if re.fullmatch(r"\d+(\.\d+)?|ON|OFF|DEFAULT", str(value)) else lit(str(value))


def a_server(ui, w, s, said=()):
    kinds = tuple(k for k, has in (("mysql", s.my), ("postgres", s.pg)) if has)
    found = [e for e in databases.engines() if e.kind in kinds]
    if databases.engines() and not found:
        ui.say(f"That is a setting of {'MariaDB and MySQL' if kinds == ('mysql',) else 'PostgreSQL'}, and there is none here.")
        raise Stop
    line = getattr(ui, "whole", "").lower()             # "set work_mem to 64 MB": that is a word of PostgreSQL
    meant = tuple(e.kind for e in found if (s.my if e.kind == "mysql" else s.pg)[0] and typed_name(s, line) == (s.my if e.kind == "mysql" else s.pg)[0])
    return engine(ui, w, meant or kinds, service=dict(said).get("server"))


def typed_name(s, line):
    """The real name of this setting, when the line has it."""
    return next((x[0] for x in (s.my, s.pg) if x and re.search(rf"\b{re.escape(x[0])}\b", line)), "")


PARTS = {"mb": [(r"k(?:i?b|ilobytes?)?", 1 / 1024), (r"m(?:i?b|egabytes?)?", 1), (r"g(?:i?b|igabytes?)?", 1024), (r"t(?:i?b|erabytes?)?", 1048576)],
         "sec": [(r"ms|milliseconds?", 0.001), (r"s|secs?|seconds?", 1), (r"m|mins?|minutes?", 60), (r"h|hours?", 3600), (r"d|days?", 86400)]}


# The unit that a setting itself counts in, for "set wait_timeout to 600". Of MariaDB: bytes and seconds.
KILO, PAGE, MEGA, MILLI = 1 / 1024, 8 / 1024, 1, 0.001
OWN_UNIT = {"work_mem": KILO, "maintenance_work_mem": KILO, "autovacuum_work_mem": KILO, "logical_decoding_work_mem": KILO, "temp_buffers": PAGE, "shared_buffers": PAGE, "effective_cache_size": PAGE, "wal_buffers": PAGE,
            "max_wal_size": MEGA, "min_wal_size": MEGA, "wal_keep_size": MEGA, "max_slot_wal_keep_size": MEGA, "statement_timeout": MILLI, "idle_session_timeout": MILLI, "idle_in_transaction_session_timeout": MILLI,
            "lock_timeout": MILLI, "deadlock_timeout": MILLI, "log_min_duration_statement": MILLI, "transaction_timeout": MILLI}


def from_words(ui, kind, said, name=""):
    """The value in a sentence like "set work_mem to 64 MB". name: the real name, whose own unit counts when it was typed."""
    typed = " ".join([getattr(ui, "typed", ""), *(str(v) for v in said.values())]).lower()      # its names were taken out of the line
    number_said = next((m for m in (re.search(r"(?<![\w.])(\d+(?:\.\d+)?)\s*([a-z]*)", str(said.get(k, "")).lower()) for k in ("size", "n", "text")) if m), None)
    if not number_said and len(re.findall(r"(?<![\w.])\d", getattr(ui, "typed", ""))) == 1:               # "limit redis to 200 MB"
        number_said = re.search(r"(?<![\w.])(\d+(?:\.\d+)?)\s*([a-z]*)", ui.typed.lower())
    if number_said and (kind in ("mb", "sec", "min") or str(kind).startswith("n:")):
        n, unit = float(number_said.group(1)), number_said.group(2)
        some = PARTS["mb" if kind == "mb" else "sec"]
        own = [f for p, f in some if unit and re.fullmatch(p, unit)] or [f for p, f in some if len(p) > 1 and re.search(rf"\b(?:{p})\b", re.sub(r"\b[a-z]\b", " ", typed))] or [60 if kind == "min" else 1]
        if name and not unit and kind in ("mb", "sec", "min") and re.search(rf"\b{re.escape(name)}\b", getattr(ui, "whole", "").lower()):
            real = OWN_UNIT.get(name, 1 / 1048576 if kind == "mb" else 1)
            own = [real] if n * real >= 1 or not n else own         # "work_mem 64" can only mean 64 MB
        if kind in ("mb", "sec", "min"):
            n = n * own[0] / (60 if kind == "min" else 1)
        return str(max(int(n), 1 if n else 0)) if kind != "sec" or n == int(n) else str(n)
    if kind == "onoff" and re.search(r"\b(on|off|enable|disable)\b", typed):
        return "1" if re.search(r"\b(on|enable)\b", typed) else "0"
    if isinstance(kind, list):
        words = re.sub(r"[^\w/+-]", " ", typed).split()
        for v, text in kind:
            if v.lower() in words or v == "other":
                continue
        hit = next((v for v, text in kind if v.lower() in words or text.split("  ")[0].lower() in typed and text.split("  ")[0].lower() not in ("on", "off")), None)
        return hit or (next((v for v, t in kind if t.startswith("On")), None) if re.search(r"\b(turn on|enable)\b", typed) else next((v for v, t in kind if t == "Off"), None) if re.search(r"\b(turn off|disable)\b", typed) else None)
    return None


def change(ui, w, key, said):
    s = BY_KEY[key]
    db = a_server(ui, w, s, said.items())
    if s.key == "logins" and db.kind == "mysql":
        audit(ui, w, "CONNECT")
        return
    have = values(ui, db)
    name, kind = s.my if db.kind == "mysql" else s.pg
    if db.kind == "mysql" and name not in have and s.key != "logins":
        ui.say(f"{db.name} here doesn't have this setting.", bad=True)
        return
    was, given = now_words(s, db, have), from_words(ui, kind, said, typed_name(s, getattr(ui, "whole", "").lower()))
    if kind == "onoff":
        value = w.pick("On or off", [("1", "On"), ("0", "Off")], given=given, hint=f"Now it is {was}. {s.note}".strip())
        value = {"1": "ON" if db.kind == "mysql" else "on", "0": "OFF" if db.kind == "mysql" else "off"}[value]
    elif isinstance(kind, list):
        zone = re.search(r"\b[A-Z][a-z]+/[A-Z]\w+", getattr(ui, "whole", "")) if s.key == "zone" else None
        value = zone.group() if zone and os.path.exists(f"/usr/share/zoneinfo/{zone.group()}") else w.pick("Which one", kind, given=given, hint=f"Now it is {was}. {s.note}".strip())
        if value == "other":
            value = w.ask("Zone", "Which one? Like Europe/Paris:", check=lambda t: None if os.path.exists(f"/usr/share/zoneinfo/{t}") and "/" in t else "I don't know that one. Like: Europe/Paris")
    else:
        low, high = (int(x) for x in kind[2:].split("-")) if kind.startswith("n:") else (0, 100000000)
        first = number(have.get(name, "0"), kind) if kind in ("mb", "sec", "min") else number(have.get(name, "0"), "sec")
        value = w.ask({"mb": "MB", "sec": "Seconds", "min": "Minutes"}.get(kind, "How many"), f"{s.question} It is {was} now.", first, check=lambda t: None if kind == "sec" and re.fullmatch(r"\d{1,8}\.\d{1,6}", t) else is_number(low, min(high, 2147483 if kind == "sec" else high))(t), given=given)
    if s.key == "querystats":
        query_stats(ui, db, have, value)
        return
    plan = store(db, s, value, have)
    if s.key == "zone" and db.kind == "mysql" and "/" in str(value):
        plan.insert(0, Run(f"mariadb-tzinfo-to-sql /usr/share/zoneinfo 2>/dev/null | {db.client} mysql || mysql_tzinfo_to_sql /usr/share/zoneinfo 2>/dev/null | {db.client} mysql", show="load the names of the time zones into the database", timeout=300))
    after = {"mb": f"{value} MB", "sec": f"{value} seconds", "min": f"{value} minutes" if str(value) != "0" else "never", "onoff": value.lower()}.get(kind if isinstance(kind, str) else "", "") or (next((t.split("  ")[0] for v, t in kind if v == value), value) if isinstance(kind, list) else str(value))
    if carry_out(ui, f"{s.label}: {after}?", plan, f"{s.label}: {after}. It was {was}.", [f"In {db.name}. Now it is {was}.", *([s.note] if s.note else []), RESTARTS if s.restart is True or s.restart == db.kind else AT_ONCE]):
        said_so = now_words(s, db, values(ui, db))
        if said_so == was and after != was:
            ui.say(f"{db.name} still says {said_so}. Another file may set it too. To look, type: edit the database settings file", bad=True)


def query_stats(ui, db, have, value):
    old = have.get("shared_preload_libraries", "")
    some = [x.strip() for x in old.split(",") if x.strip(' "') and x.strip() != "pg_stat_statements"] + (["pg_stat_statements"] if value == "on" else [])
    names = [r[0] for r in databases.databases(ui, db)] + ["postgres"]

    def load(libraries):            # an empty text would be the name of a library to PostgreSQL, and it wouldn't start any more
        return f"ALTER SYSTEM SET shared_preload_libraries = {', '.join(map(lit, libraries))};" if libraries else "ALTER SYSTEM RESET shared_preload_libraries;"
    plan = [sql(db, load(some), undo=load([x.strip() for x in old.split(",") if x.strip(' "')])), dbserver.restart(db)]
    plan += [sql(db, "CREATE EXTENSION IF NOT EXISTS pg_stat_statements;", undo="DROP EXTENSION IF EXISTS pg_stat_statements;", database="postgres")] if value == "on" else []
    carry_out(ui, f"Remember how often each question runs: {value}?", plan, "PostgreSQL counts every question from now on. Type: which queries run most often" if value == "on" else "The questions aren't counted any more.", [f"Databases here: {', '.join(names[:8])}.", RESTARTS])


def register():
    for s in ALL:
        @action(f"dbset.{s.key}")
        @guided(s.label, "Which database server", s.question if len(s.question) < 30 else "How much")
        def run(ui, w, target=None, _key=s.key, **said):
            change(ui, w, _key, said)


register()


# ---------- any other setting ----------

@action("dbset.any")
@guided("Any other setting, by its name", "Which database server", "Name", "Value")
def any_setting(ui, w, target=None, **said):
    """For somebody who knows the name of a setting that isn't on the screen."""
    want = (said.get("name") or target or "").lower()
    up = [e for e in databases.engines() if system.is_active(e.service) == "active"]
    here = [e for e in up if want and want in values(ui, e)]
    if want and not here:                                           # a typing mistake: the server that has the most similar name
        near = sorted(((difflib.SequenceMatcher(None, want, n).ratio(), i) for i, e in enumerate(up) for n in difflib.get_close_matches(want, values(ui, e), n=1, cutoff=0.6)), reverse=True)
        here = [up[near[0][1]]] if near and near[0][0] >= 0.85 and (not near[1:] or near[0][0] > near[1][0]) else []
    db = engine(ui, w, service=said.get("server") or (here[0].service if len(here) == 1 else None))
    have = values(ui, db)

    def known(t):
        t = t.strip().lower()
        near = difflib.get_close_matches(t, have, n=3, cutoff=0.6) or [n for n in have if t and t in n][:3]
        return None if t in have else f"{db.name} has no setting called {t}." + (f" Is it one of these? {', '.join(near)}" if near else "")
    name = w.ask("Name", "The name of the setting, like innodb_io_capacity or random_page_cost:", given=want or None, check=known).strip().lower()
    own = next((s.key for s in ALL if name in [x[0] for x in (s.my, s.pg) if x]), None)
    if own:
        change(ui, w, own, {**said, "server": db.service})
        return
    was = have[name]
    if db.kind == "postgres":
        kind = ask(ui, db, f"SELECT context FROM pg_settings WHERE name = {lit(name)};")[0][0]
    else:
        rows = ask(ui, db, f"SELECT read_only FROM information_schema.system_variables WHERE variable_name = {lit(name.upper())};") if db.service == "mariadb" else []
        kind = "postmaster" if not rows or rows[0][0] == "YES" else "sighup"
    if kind == "internal":
        ui.say(f"{name} is {was or 'empty'}. It is fixed in the program, so it can't be changed.")
        return
    value = w.ask("Value", f"{name} is {was or 'empty'} now. What shall it be?", was, given=said.get("text"), check=lambda t: "No line breaks or quotes, please." if re.search(r"[\n'\"\\\\]", t) else None).strip()
    if db.kind == "mysql":
        m = re.fullmatch(r"(\d+)\s*([kmgKMG])[bB]?", value)
        value = str(int(m.group(1)) * {"k": 1024, "m": 1048576, "g": 1073741824}[m.group(2).lower()]) if m else value
        plan = [Put(f"{dbserver.folder_of(db)}/99-jpp-any-{name}.cnf", f"# Written by j++: Database settings\n[mysqld]\n{name} = {value}\n", "644")]
        plan += [dbserver.restart(db)] if kind == "postmaster" else [sql(db, f"SET GLOBAL {name} = {quoted(value)};", undo=f"SET GLOBAL {name} = {quoted(was)};")]
    else:
        plan = [sql(db, f"ALTER SYSTEM SET {name} = {lit(value)};", undo=f"ALTER SYSTEM SET {name} = {lit(was)};"), dbserver.restart(db) if kind == "postmaster" else sql(db, "SELECT pg_reload_conf();", undo="SELECT pg_reload_conf();", show="load the settings again")]
    carry_out(ui, f"Set {name} to {value}?", plan, f"{name} is {value} now. It was {was or 'empty'}.", [f"In {db.name}. Now it is {was or 'empty'}.", "j++ doesn't know this setting, so it can't say if the value is a good one. The database refuses a wrong one, and then everything stays as it was.", RESTARTS if kind == "postmaster" else AT_ONCE])


# ---------- port and address ----------

def pg_file(ui, db, pairs):
    """Steps that write settings straight into postgresql.conf, for those that Debian's own tools read there."""
    path = os.path.dirname(dbserver.folder_of(db)) + "/postgresql.conf"
    text = read(ui, path) or ""
    for name, value in pairs:
        line = f"{name} = {value}"
        live = rf"(?m)^[ \t]*{name}[ \t]*=.*$"                 # not the example in a comment above it: the last real one counts
        text = re.sub(live, lambda _, line=line: line, text) if re.search(live, text) else text.rstrip("\n") + f"\n{line}\n"
    return Put(path, text)


@action("dbset.port")
@guided("Port of the database", "Which database server", "Port")
def port(ui, w, target=None, **said):
    from . import router
    db = engine(ui, w, service=said.get("server"))
    now = ask(ui, db, "SELECT @@port;" if db.kind == "mysql" else "SHOW port;")[0][0]
    busy = look(ui, "sh", "-c", "ss -Hltn | awk '{print $4}' | sed 's/.*://' | sort -u")[1].split()
    new = w.ask("Port", f"The new port. It is {now} now.", given=said.get("port"), check=lambda t: is_port(t) or ("That is the one it has." if t == now else f"Port {t} is in use already." if t in busy else None))
    plan = [Put(f"{dbserver.folder_of(db)}/99-jpp-port.cnf", f"# Written by j++: Database settings\n[mysqld]\nport = {new}\n", "644") if db.kind == "mysql" else pg_file(ui, db, [("port", new)]), dbserver.restart(db)]
    from .security import fw_rules
    rules = [ln for ln in (fw_rules(ui) if system.have("ufw") else []) if re.search(rf"\b{now}(/tcp)?\b", ln)]
    plan += router.allow(ui, *[re.sub(rf"\b{now}\b", new, ln) for ln in rules])
    carry_out(ui, f"Let {db.name} use port {new}?", plan, f"{db.name} answers on port {new} now.", [f"It is {now} now. Programs on other servers must use the new port from then on.", "Programs on this server that connect directly, without a port, don't notice.", RESTARTS])


@action("dbset.listen")
@guided("Where the database listens", "Which database server", "Where")
def listen(ui, w, target=None, **said):
    db = engine(ui, w, service=said.get("server"))
    now = ask(ui, db, "SELECT @@bind_address;" if db.kind == "mysql" else "SHOW listen_addresses;")[0][0]
    mine = re.findall(r"inet (\d[\d.]+)", look(ui, "ip", "-4", "addr", "show", "scope", "global")[1])
    where = w.pick("Where", [("here", "Only this server"), *((a, f"This server, and at the address {a}") for a in mine), ("all", "At every address")], given=said.get("ip"), hint=f"Now: {now or 'nowhere'}. Who may connect is asked separately: allow other servers to use the database")
    text = {"here": "127.0.0.1", "all": "0.0.0.0"}.get(where, f"127.0.0.1,{where}" if db.service == "mariadb" else where) if db.kind == "mysql" else {"here": "'localhost'", "all": "'*'"}.get(where, f"'localhost, {where}'")
    plan = [Put(f"{dbserver.folder_of(db)}/99-jpp-remote.cnf", f"[mysqld]\nbind-address = {text}\n", "644") if db.kind == "mysql" else pg_file(ui, db, [("listen_addresses", text)]), dbserver.restart(db)]
    old = f"{dbserver.folder_of(db)}/99-jpp-remote.conf"
    if db.kind == "postgres" and read(ui, old):
        plan.insert(1, Put(old, f"listen_addresses = {text}\n"))
    carry_out(ui, f"Let {db.name} listen {'only on this server' if where == 'here' else 'at every address' if where == 'all' else 'at ' + where}?", plan, f"{db.name} listens {'only on this server' if where == 'here' else 'at every address' if where == 'all' else 'at ' + where} now.", ["Listening alone lets nobody in: database users and the firewall decide that.", RESTARTS])


# ---------- the rest ----------

@action("dbset.recovery")
@guided("Start MariaDB in recovery mode", "How far")
def recovery(ui, w, target=None, **said):
    found = [e for e in databases.engines() if e.kind == "mysql"]
    if not found:
        ui.say("This is for MariaDB and MySQL, and there is none here.")
        return
    db = found[0]
    path = f"{dbserver.folder_of(db)}/99-jpp-recovery.cnf"
    on = re.search(r"(?m)^innodb_force_recovery = (\d)", read(ui, path) or "")
    level = w.pick("How far", [("0", "Normal again   when everything is saved")] * bool(on) + [("1", "1   skip broken pages. Try this first"), ("2", "2   no tidying up"), ("3", "3   don't take back unfinished changes"), ("4", "4   no inserts are merged. Data can get lost"), ("5", "5   ignore the undo logs. Data can get lost"), ("6", "6   ignore the redo log. The last way")],
                   hint=f"Now: {'recovery mode ' + on.group(1) if on else 'normal'}. For when the database doesn't start any more because its files are damaged.")
    if level == "0":
        carry_out(ui, f"Start {db.name} normally again?", [Run(f"rm -f {path}"), dbserver.restart(db)], f"{db.name} works normally again.", [RESTARTS], undoable=False)
        return
    carry_out(ui, f"Start {db.name} in recovery mode {level}?", [Put(path, f"# Written by j++: recovery mode. Remove it as soon as everything is saved\n[mysqld]\ninnodb_force_recovery = {level}\n", "644"), Run("systemctl reset-failed mariadb mysql", fine=True), Run(f"systemctl restart {db.service}", undo=f"systemctl restart {db.service}", timeout=300)],
              f"{db.name} runs in recovery mode {level}. Now type: back up all databases. Then restore them into a fresh server",
              ["In recovery mode you can read and save your data, but hardly change it.", *(["From 4 on, data can be damaged for good. Copy the folder /var/lib/mysql first."] if int(level) > 3 else []), "When everything is saved, open this again and choose normal."])


@action("dbset.check")
def check(ui, target=None):
    """Look for mistakes in the settings files before a restart."""
    out = []
    for db in databases.engines():
        if db.kind == "mysql":
            program = "mariadbd" if system.have("mariadbd") else "mysqld"
            ok, text = look(ui, program, "--verbose", "--help", root=True, timeout=60)
            bad = [ln for ln in text.splitlines() if re.search(r"\[ERROR\]|unknown (?:variable|option|suffix)|ambiguous option|Aborting", ln)]
            ok2, text = look(ui, "sh", "-c", f"{program} --verbose --help 2>&1 >/dev/null | head -20", root=True, timeout=60)
            bad += [ln for ln in text.splitlines() if re.search(r"\[ERROR\]|unknown|ambiguous", ln) and ln not in bad]
        elif system.is_active(db.service) == "active":
            bad = [f"{r[0]} line {r[1]}: {r[2]} {r[3]}" for r in ask(ui, db, "SELECT sourcefile, sourceline, name, error FROM pg_file_settings WHERE error IS NOT NULL;") if len(r) > 3]
            bad += [f"pg_hba.conf line {r[0]}: {r[1]}" for r in ask(ui, db, "SELECT line_number, error FROM pg_hba_file_rules WHERE error IS NOT NULL;") if len(r) > 1]
            waits = [r[0] for r in ask(ui, db, "SELECT name FROM pg_settings WHERE pending_restart;")]
            bad += [f"{n} is changed, and counts only after a restart" for n in waits]
        else:
            ok, text = look(ui, "sh", "-c", "for f in /etc/postgresql/*/main/postgresql.conf; do v=$(echo $f | cut -d/ -f4); runuser -u postgres -- /usr/lib/postgresql/$v/bin/postgres -C port -c config_file=$f >/dev/null; done 2>&1", root=True)
            bad = [ln for ln in text.splitlines() if ln.strip()]
        out += [f"{db.name}: " + ("the settings are fine. It can restart." if not bad else "this is wrong:")] + [f"  {b}" for b in bad] + [""]
    ui.page("Check of the database settings", "\n".join(out).strip() or "There's no database server here yet. Type: install a database")


HUGE = "/etc/systemd/system/jpp-hugepages.service"


@action("dbset.huge")
def huge(ui, target=None):
    on = not os.path.exists(HUGE)
    now = re.search(r"\[(\w+)\]", open("/sys/kernel/mm/transparent_hugepage/enabled").read()) if os.path.exists("/sys/kernel/mm/transparent_hugepage/enabled") else None
    if not now:
        ui.say("This server has no huge pages.")
        return
    if not on:
        carry_out(ui, "Use the usual memory pages again?", [Run("systemctl disable -q --now jpp-hugepages; rm -f " + HUGE + "; systemctl daemon-reload; echo madvise > /sys/kernel/mm/transparent_hugepage/enabled", show="turn huge pages on again (madvise)")], "Huge pages are as Debian sets them again.", undoable=False)
        return
    unit = "# Written by j++\n[Unit]\nDescription=Transparent huge pages off, for databases (j++)\nBefore=mariadb.service mysql.service postgresql.service redis-server.service\n\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/bin/sh -c 'echo never > /sys/kernel/mm/transparent_hugepage/enabled; echo never > /sys/kernel/mm/transparent_hugepage/defrag'\n\n[Install]\nWantedBy=multi-user.target\n"
    carry_out(ui, "Turn huge pages off for the databases?", [Put(HUGE, unit, "644"), Run("systemctl daemon-reload", undo="systemctl daemon-reload"), Run("systemctl enable -q --now jpp-hugepages", undo=f"systemctl disable -q --now jpp-hugepages; echo {now.group(1)} > /sys/kernel/mm/transparent_hugepage/enabled")],
              "Transparent huge pages are off, also after a restart of the server.", [f"Now they are: {now.group(1)}.", "Databases often answer more evenly without them: Linux then doesn't move big pieces of memory around."])


def unit_of(service):
    """The unit that really runs, for its own settings: PostgreSQL has one for each cluster."""
    return "postgresql@" if service == "postgresql" else service


@action("dbset.files")
@guided("Files a service may keep open", "Which service", "How many")
def files(ui, w, target=None, **said):
    typed = getattr(ui, "typed", "").lower()
    some = [s for s in ("mariadb", "mysql", "postgresql", "redis-server", "nginx", "apache2", "docker") if system.unit_exists(s)]
    given = said.get("service") or target
    given = given if given and system.unit_exists(given) else next((s for s in some if s.split("-")[0] in typed or s == "postgresql" and "postgres" in typed), None)
    if given and given not in some:
        some.append(given)
    name = w.pick("Which service", some, given=given, empty="There's no database or web server here.")
    unit = unit_of(name)
    real = "postgresql@*-main" if name == "postgresql" else name
    now = re.search(r"LimitNOFILE=(\d+)", look(ui, "sh", "-c", f"systemctl show -p LimitNOFILE '{real}' | head -1")[1])
    n = w.ask("How many", f"How many open files at once? Now: {now.group(1) if now else 'the usual'}.", "65536", check=is_number(1024, 10000000), given=said.get("n"))
    plan = [Put(f"/etc/systemd/system/{unit}.service.d/jpp-files.conf", f"# Written by j++\n[Service]\nLimitNOFILE={n}\n", "644")]
    if name in ("mariadb", "mysql"):
        db = databases.MySql(name)
        plan.append(Put(f"{dbserver.folder_of(db)}/99-jpp-files.cnf", f"# Written by j++\n[mysqld]\nopen_files_limit = {n}\n", "644"))
    reload_ = Run("systemctl daemon-reload", undo="systemctl daemon-reload")
    restart = f"systemctl restart {' '.join(system.with_parts(name))}"
    if carry_out(ui, f"Let {name} keep {n} files open?", [*plan, reload_, Run(restart, undo=restart, timeout=300)], f"{name} may keep {n} files open.", [f"{name} restarts for this, so programs lose their connection for a moment."]):
        pid = look(ui, "sh", "-c", f"systemctl show -p MainPID --value '{real}' | grep -v '^0$' | head -n 1")[1].strip()
        may = re.search(r"Max open files\s+(\d+)", look(ui, "cat", f"/proc/{pid}/limits", root=True)[1]) if pid.isdigit() else None
        if may and int(may.group(1)) < int(n):
            ui.say(f"{name} got only {may.group(1)}, not {n}. More isn't allowed here: the limit of this server itself is lower, or another settings file says so. Type undo to take it back.", bad=True)


@action("dbset.passrules")
@guided("Rules for database passwords", "On or off", "Letters")
def passrules(ui, w, target=None, **said):
    found = [e for e in databases.engines() if e.service == "mariadb"]
    if not found:
        ui.say("This works with MariaDB. PostgreSQL never sees the passwords that programs send scrambled, so it can't judge them.")
        return
    db = engine(ui, w, ("mysql",))
    on = ask(ui, db, "SELECT COUNT(*) FROM information_schema.plugins WHERE plugin_name = 'simple_password_check';")[0][0] != "0"
    if on and w.pick("What now", [("change", "Change the rules"), ("off", "No rules any more")]) == "off":
        carry_out(ui, "No rules for database passwords?", [sql(db, "UNINSTALL SONAME 'simple_password_check';"), Run(f"rm -f {dbserver.folder_of(db)}/99-jpp-passwords.cnf")], "Every password is allowed again.", undoable=False)
        return
    n = w.ask("Letters", "At least how many letters?", "12", check=is_number(6, 60), given=said.get("n"))
    way = w.pick("What must be in it", [("1", "A number, a capital letter and a sign like !"), ("0", "Anything, only the length counts")])
    rules = {"minimal_length": n, "digits": way, "letters_same_case": way, "other_characters": way}
    plan = [] if on else [sql(db, "INSTALL SONAME 'simple_password_check';", undo="UNINSTALL SONAME 'simple_password_check';")]
    plan += [sql(db, " ".join(f"SET GLOBAL simple_password_check_{k} = {v};" for k, v in rules.items())), Put(f"{dbserver.folder_of(db)}/99-jpp-passwords.cnf", "# Written by j++\n[mariadb]\n" + "".join(f"loose-simple_password_check_{k} = {v}\n" for k, v in rules.items()), "644")]
    carry_out(ui, f"Ask for at least {n} letters in database passwords?", plan, f"New database passwords need at least {n} letters.", ["Passwords that are there already stay."])


# ---------- who did what: the audit log of MariaDB ----------

def audit(ui, w, only=""):
    db = engine(ui, w, ("mysql",))
    path = f"{dbserver.folder_of(db)}/99-jpp-audit.cnf"
    have = read(ui, path) or ""
    if have and w.pick("What now", [("change", "Change it"), ("off", "Turn it off")]) == "off":
        carry_out(ui, "Turn the record off?", [sql(db, "SET GLOBAL server_audit_logging = OFF;", undo="SET GLOBAL server_audit_logging = ON;"), Run(f"mv {path} {path}.off", undo=f"mv {path}.off {path}")], "Nothing is written down any more. What was written stays in /var/log/mysql/audit.log.")
        return
    what = only or w.pick("What", [("CONNECT", "Who logs in and out"), ("CONNECT,QUERY_DDL,QUERY_DCL", "Logins, and changes of tables and rights"), ("CONNECT,QUERY_DDL,QUERY_DCL,QUERY_DML_NO_SELECT", "Logins and every change"), ("CONNECT,QUERY", "Everything, also reading")])
    there = ask(ui, db, "SELECT COUNT(*) FROM information_schema.plugins WHERE plugin_name = 'SERVER_AUDIT';")[0][0] != "0"
    log = "/var/log/mysql/audit.log"
    plan = [Run("install -d -o mysql -g adm -m 2750 /var/log/mysql")] + ([] if there else [sql(db, "INSTALL SONAME 'server_audit';", undo="UNINSTALL SONAME 'server_audit';")])
    plan += [sql(db, f"SET GLOBAL server_audit_events = {lit(what)}; SET GLOBAL server_audit_file_path = '{log}'; SET GLOBAL server_audit_file_rotate_size = 50000000; SET GLOBAL server_audit_logging = ON;", undo="SET GLOBAL server_audit_logging = OFF;"),
             Put(path, f"# Written by j++: who did what\n[mariadb]\nplugin_load_add = server_audit\nloose-server_audit_events = {what}\nloose-server_audit_file_path = {log}\nloose-server_audit_file_rotate_size = 50000000\nloose-server_audit_logging = ON\n", "644")]
    carry_out(ui, "Write down who does what in the database?", plan, "It is written down from now on. To see it, type: show the database audit log", ["It goes into " + log + ", at most 10 files of 50 MB.", *(["What people read and write can be private. Only admins may see this file."] if "QUERY" in what else [])])


@action("dbaudit.set")
@guided("Record who reads or changes what", "Which database server", "What")
def audit_set(ui, w, target=None, **said):
    if engine(ui, w).kind == "mysql":
        audit(ui, w)
    else:
        change(ui, w, "allqueries", said)


@action("dbaudit.show")
def audit_show(ui, target=None):
    ok, out = look(ui, "sh", "-c", "tail -n 400 /var/log/mysql/audit.log 2>/dev/null", root=True)
    rows = []
    for ln in reversed(out.splitlines()):
        p = ln.split(",", 8)
        if len(p) > 7 and re.match(r"\d{8} ", p[0]):
            rows.append((f"{p[0][6:8]}.{p[0][4:6]}. {p[0][9:14]}", p[2], p[3], p[7], {"CONNECT": "logged in", "DISCONNECT": "logged out", "FAILED_CONNECT": "wrong password"}.get(p[6], p[8].rsplit(",", 1)[0].strip("'")[:160] if len(p) > 8 else p[6])))
    if not rows:
        db = next((e for e in databases.engines() if e.kind == "postgres"), None)
        ok, out = look(ui, "sh", "-c", "tail -q -n 300 /var/log/postgresql/*.log | grep -E 'connection authorized|statement:|AUTH|password authentication failed' | tail -n 200", root=True) if db else (False, "")
        ui.page("Database audit log", "\n".join(reversed(out.splitlines())) or "Nothing is recorded yet. Type: record who changes what in the database")
        return
    from .steps import table
    ui.page("Database audit log, newest first", table(rows, ["When", "Who", "From", "Database", "What"]))


# ---------- the screen ----------

OTHERS = [("db.tune", "Memory for the database"), ("db.limit", "Most connections at once"), ("db.slowlog", "Remember slow questions"), ("dbset.port", "Port"), ("dbset.listen", "Where it listens"), ("db.remote", "Let other servers connect"), ("db.tls", "Encrypted connections")]


@action("db.settings")
def screen(ui, target=None, **said):
    """Every setting with what it is now. Pick one to change it."""
    up = [e for e in databases.engines() if system.is_active(e.service) == "active" and target in (None, e.service)]
    redis = system.unit_exists("redis-server")
    if not up and not redis:
        ui.say("No database server runs here. Type: install a database", bad=True)
        return
    at = 0
    while True:
        rows, does, heads = [], [], {}
        for db in up:
            have = values(ui, db)
            heads[len(rows)] = db.name
            first = {"db.tune": have.get("innodb_buffer_pool_size", have.get("shared_buffers", "")), "db.limit": have.get("max_connections", ""), "dbset.port": have.get("port", ""), "dbset.listen": have.get("bind_address", have.get("listen_addresses", "")),
                     "db.slowlog": ("on" if is_on(have.get("slow_query_log", "off")) else "off") if db.kind == "mysql" else "off" if have.get("log_min_duration_statement") == "-1" else "on", "db.tls": ("on" if have.get("have_ssl", have.get("ssl", "")).lower() in ("yes", "on") else "off"), "db.remote": ""}
            first["db.tune"] = f"{number(first['db.tune'], 'mb')} MB"
            for job, label in OTHERS:
                rows.append((label, {"*": "every address", "0.0.0.0": "every address", "localhost": "only this server", "127.0.0.1": "only this server"}.get(first[job], first[job])))
                does.append((job, db.service))
            for s in ALL:
                if (s.my if db.kind == "mysql" else s.pg) and (db.kind == "postgres" or s.my[0] in have or s.key == "logins"):
                    rows.append((s.label, now_words(s, db, have)))
                    does.append((f"dbset.{s.key}", db.service))
            rows += [("Record who changes what", "")] + ([("Rules for database passwords", "")] if db.service == "mariadb" else [])
            does += [("dbaudit.set", db.service)] + ([("dbset.passrules", db.service)] if db.service == "mariadb" else [])
        if redis:
            heads[len(rows)] = "Redis"
            rows += [("Password", ""), ("Memory limit", ""), ("How Redis saves to the disk", "")]
            does += [("redis.password", None), ("redis.memory", None), ("redis.aof", None)]
        heads[len(rows)] = "Both the database and the server"
        rows += [("Files it may keep open", ""), ("Huge pages", "off" if os.path.exists(HUGE) else "as Debian sets them"), ("Advice for better settings", ""), ("Check the settings files for mistakes", ""), ("Edit the settings file yourself", "")]
        does += [("dbset.files", None), ("dbset.huge", None), ("db.advice", None), ("dbset.check", None), ("dbset.any", None), ("db.file", None)]
        i = ui.choose("Database settings", lines_of(rows), heads=heads if len(heads) > 1 else None, start=at)
        if i is None:
            return
        at = i
        job, service = does[i]
        ACTIONS[job](ui, None, **({"server": service} if service else {}))
        if ui.pending:
            return


@action("dbset.root")
@guided("A password for the database administrator", "Which database server", "Password")
def root_password(ui, w, target=None, **said):
    """MariaDB lets root of the server in without a password. This adds one for programs that need it, and keeps the direct way."""
    db = engine(ui, w)
    who = "root" if db.kind == "mysql" else "postgres"
    word, made = w.password(who=who)
    if db.kind == "mysql":
        way = f"ALTER USER 'root'@'localhost' IDENTIFIED VIA unix_socket OR mysql_native_password USING PASSWORD({lit(word)});" if db.service == "mariadb" else f"ALTER USER 'root'@'localhost' IDENTIFIED BY {lit(word)};"
        undo = "ALTER USER 'root'@'localhost' IDENTIFIED VIA unix_socket;" if db.service == "mariadb" else None
    else:
        way, undo = f"ALTER USER postgres PASSWORD {lit(word)};", "ALTER USER postgres PASSWORD NULL;"
    if carry_out(ui, f"Give {who} of {db.name} a password?", [sql(db, way, undo=undo, show=f"ALTER USER {who} (with the password)")], f"{who} of {db.name} has a password now.",
                 ["Admins of this server still come in directly, without it. So does j++.", f"Programs should not use {who}. Better make them a user of their own, inside a database: CREATE USER"]) and made:
        ui.page("The new password", f"User:      {who}\nPassword:  {word}\n\nWrite it down now. j++ doesn't keep it.")


# ---------- how Redis saves ----------

@action("redis.aof")
@guided("How Redis saves to the disk", "How")
def redis_saves(ui, w, target=None, **said):
    from .databases import redis
    have = dict(zip(*[iter(redis(ui, "config", "get", "appendonly").split() + redis(ui, "config", "get", "save").split("\n")[:2])] * 2))
    aof, every = have.get("appendonly") == "yes", have.get("save", "").strip()
    now = "every change" + (" and now and then all of it" if every else "") if aof else "all of it now and then" if every else "nothing"
    typed = getattr(ui, "typed", "").lower()
    given = "aof" if re.search(r"\b(turn on|enable|use)\b.*\baof|\baof on\b", typed) else "rdb" if re.search(r"\b(turn off|disable)\b.*\baof|\buse rdb\b", typed) else None
    way = w.pick("How", [("both", "Every change, and all of it now and then   the safest"), ("aof", "Every change (AOF)   at most one second is lost"), ("rdb", "All of it now and then (RDB)   faster, but the last minutes can be lost"), ("off", "Not at all   after a restart Redis is empty")], given=given, hint=f"Now it saves {now}.")
    # AOF is turned on in the running Redis first: it writes the file from what is in memory. After a restart alone, Redis would start with an empty one
    lines = {"appendonly": "yes" if way in ("both", "aof") else "no", "appendfsync": "everysec", "save": '""' if way in ("aof", "off") else "3600 1 300 100 60 10000"}
    from .dbopen import redis_cmd
    base = " ".join(map(q, redis_cmd(ui)))
    old = dict(re.findall(r"(?m)^(\S+) (.*)$", read(ui, dbserver.ROWN) or ""))
    new = {**old, **lines}
    main = read(ui, dbserver.RCONF) or ""
    plan = [Put(dbserver.ROWN, "# Written by j++: Databases, Database server\n" + "".join(f"{k} {v}\n" for k, v in new.items()), "640", secret="requirepass" in new), Run(f"chgrp redis {dbserver.ROWN}")]
    if f"include {dbserver.ROWN}" not in main:
        plan.append(Put(dbserver.RCONF, main.rstrip("\n") + f"\n\n# settings of j++\ninclude {dbserver.ROWN}\n"))
    plan.append(Run(f"{base} config set appendonly {lines['appendonly']} && {base} config set save {lines['save'] if lines['save'] == chr(34) * 2 else q(lines['save'])} && for i in $(seq 60); do {base} info persistence | grep -q 'aof_rewrite_in_progress:1' || break; sleep 1; done",
                    undo=f"{base} config set appendonly {'yes' if aof else 'no'}; {base} config set save {q(every) if every else chr(34) * 2}", show=f"redis-cli config set appendonly {lines['appendonly']}"))
    carry_out(ui, "Change how Redis saves?", plan, {"both": "Redis saves every change, and all of it now and then.", "aof": "Redis saves every change.", "rdb": "Redis saves all of it now and then.", "off": "Redis saves nothing any more."}[way], [f"Now it saves {now}.", "No restart is needed."] + (["After a restart of Redis or the server, everything in it is gone."] if way == "off" else []))


def advice_of(ui, db):
    """[(what, now, better, why, job)]: settings that could be better, from the numbers of the server itself."""
    total, out = dbserver.total_memory(), []
    v = values(ui, db)
    if db.kind == "mysql":
        s = {r[0].lower(): r[1] for r in ask(ui, db, "SHOW GLOBAL STATUS;") if len(r) > 1}
        n = lambda key: float(s.get(key, 0) or 0)  # noqa: E731
        size = int(float(ask(ui, db, "SELECT COALESCE(SUM(data_length + index_length), 0) FROM information_schema.tables;")[0][0])) // 1048576
        pool = int(v["innodb_buffer_pool_size"]) // 1048576
        reads, asked = n("innodb_buffer_pool_reads"), n("innodb_buffer_pool_read_requests")
        if size > pool * 0.8 and pool < total * 0.4:
            out.append(("Memory for the database", f"{pool} MB", f"{min(int(size * 1.2), int(total * 0.5))} MB", f"The data has {size} MB, so not all of it fits into the memory" + (f". {100 - 100 * reads / asked:.1f}% is found there now" if asked else ""), "db.tune"))
        if n("max_used_connections") > float(v["max_connections"]) * 0.8:
            out.append(("Most connections at once", v["max_connections"], str(int(float(v["max_connections"]) * 1.5)), f"There were {int(n('max_used_connections'))} at once already", "db.limit"))
        elif n("uptime") > 86400 and n("max_used_connections") < float(v["max_connections"]) * 0.1 and float(v["max_connections"]) > 300:
            out.append(("Most connections at once", v["max_connections"], "150", f"There were never more than {int(n('max_used_connections'))}. Fewer keep the memory free", "db.limit"))
        if n("created_tmp_tables") > 100 and n("created_tmp_disk_tables") / n("created_tmp_tables") > 0.25:
            out.append(("Size of temporary tables in memory", f"{number(v['tmp_table_size'], 'mb')} MB", "64 MB", f"{100 * n('created_tmp_disk_tables') / n('created_tmp_tables'):.0f}% of them were written to the disk", "dbset.tmptable"))
        if not is_on(v.get("slow_query_log", "off")):
            out.append(("Remember slow questions", "off", "on", "Then you can see what makes the database slow", "db.slowlog"))
        if n("select_full_join") > 100:
            out.append(("Questions that read whole tables", f"{int(n('select_full_join'))} so far", "an index", "Joins without an index read everything. Inside a database: SELECT * FROM sys.schema_tables_with_full_table_scans;", "db.tables"))
        if v.get("innodb_flush_log_at_trx_commit") == "0":
            out.append(("Safe writing", "off", "on", "innodb_flush_log_at_trx_commit is 0: a crash can lose the last second", "db.file"))
        if is_on(v.get("general_log", "off")):
            out.append(("Write down every question", "on", "off", "It slows everything down and fills the disk", "dbset.allqueries"))
    else:
        size = int(ask(ui, db, "SELECT sum(pg_database_size(datname))::bigint / 1048576 FROM pg_database;")[0][0])
        shared = float(number(v["shared_buffers"], "mb"))
        if shared < min(total * 0.15, max(size, 128)) and total > 1000:
            out.append(("Memory for the database", f"{shared:.0f} MB", f"{total // 4} MB", f"The data has {size} MB and the server {total} MB of memory", "db.tune"))
        used, most = (int(x) for x in ask(ui, db, "SELECT count(*), current_setting('max_connections')::int FROM pg_stat_activity WHERE backend_type = 'client backend';")[0])
        if used > most * 0.8:
            out.append(("Most connections at once", str(most), str(int(most * 1.5)), f"{used} are open now. For many short ones, a pool is better: set up pgbouncer", "db.limit"))
        if v.get("log_min_duration_statement") == "-1":
            out.append(("Remember slow questions", "off", "on", "Then you can see what makes the database slow", "db.slowlog"))
        if not is_on(v.get("autovacuum", "on")):
            out.append(("Tidy up by itself", "never", "the usual", "Without it, tables grow and get slow", "dbset.autovacuum"))
        if v.get("idle_in_transaction_session_timeout", "0") == "0":
            out.append(("End idle transactions", "never", "10 minutes", "A forgotten change blocks others and stops the tidying", "dbset.idletrans"))
        if v.get("fsync") == "off" or v.get("full_page_writes") == "off":
            out.append(("Safe writing", "off", "on", "fsync is off: a crash can destroy the whole database", "db.file"))
        waits = ask(ui, db, "SELECT coalesce(sum(num_requested), 0), coalesce(sum(num_timed), 0) FROM pg_stat_checkpointer;") if int(v.get("server_version_num", "0") or 0) >= 170000 else ask(ui, db, "SELECT checkpoints_req, checkpoints_timed FROM pg_stat_bgwriter;")
        if float(waits[0][0]) > 10 and float(waits[0][0]) > float(waits[0][1]):
            out.append(("How much is written between two checkpoints", v.get("max_wal_size", ""), "4 GB", "It is written out too often", "dbset.checkpoint"))
    if any(ln.split()[1:3] == ["/", "tmpfs"] for ln in open("/proc/mounts")):
        pass
    return out


@action("db.advice")
def advice(ui, target=None, **said):
    db = engine(ui, service=target or said.get("server"))
    while True:
        rows = advice_of(ui, db)
        if not rows:
            ui.say(f"The settings of {db.name} fit this server well. There is nothing to change.")
            return
        i = ui.choose(f"Advice for {db.name}", lines_of([(a, f"{b} now", f"better: {c}", d) for a, b, c, d, _ in rows]), hint="These numbers say most when the server has run for a day or longer.")
        if i is None:
            return
        ui.run_action(rows[i][4], None, {"server": db.service})
        if ui.pending:
            return
