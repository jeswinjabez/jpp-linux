"""Databases that go somewhere else or come from there: CSV, Excel and JSON files, another server, the cloud, a container,
another kind of database; and questions that are saved, to look at again or to get by mail every morning."""
import csv
import datetime
import decimal
import io
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from xml.sax.saxutils import escape

from . import databases, dbsafe, jobs, servers, system
from .databases import engine, lit, sql
from .steps import SELF, Put, Run, action, carry_out, guided, is_database, is_email, is_host, is_name, is_port, lines_of, look, need, q, read, strong_password, table, there
from .things import Thing

QUERIES = "/etc/jpp/database-questions.json"
UNITS = "/etc/systemd/system"


# ---------- CSV and Excel ----------

def all_rows(ui, db, name, question):
    """(names of the columns, rows) of a question that only reads. None in a row is an empty value."""
    if db.kind == "mysql":
        ok, out = look(ui, db.client, "-B", "--column-names", "--default-character-set=utf8mb4", "-e", f"SET SESSION TRANSACTION READ ONLY; START TRANSACTION; {question.rstrip().rstrip(';')};", name, root=True, timeout=1800)
        if not ok:
            ui.fail(f"{db.name} gave an error", out)
            raise databases.Stop
        plain = {"\\n": "\n", "\\t": "\t", "\\0": "\0", "\\\\": "\\"}
        rows = [[None if c == "NULL" else re.sub(r"\\[nt0\\]", lambda m: plain[m.group()], c) for c in ln.split("\t")] for ln in out.split("\n") if ln != ""]
        return (rows[0], rows[1:]) if rows else ([], [])
    ok, out = look(ui, "env", "-C", "/", "runuser", "-u", "postgres", "--", "psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", name, "-c", f"COPY ({question.rstrip().rstrip(';')}) TO STDOUT WITH (FORMAT csv, HEADER, NULL '\\N')", root=True, timeout=1800)
    if not ok:
        ui.fail(f"{db.name} gave an error", out)
        raise databases.Stop
    rows = [[None if c == "\\N" else c for c in r] for r in csv.reader(io.StringIO(out))]
    return (rows[0], rows[1:]) if rows else ([], [])


def as_csv(heads, rows):
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(heads)
    w.writerows([["" if c is None else c for c in r] for r in rows])
    return out.getvalue().encode()


def as_json(heads, rows):
    """A list with one {column: value} for each row. Numbers are numbers, an empty value is null."""
    def value(c):
        return int(c) if c and re.fullmatch(r"-?(0|[1-9]\d{0,14})", c) else float(c) if c and re.fullmatch(r"-?(0|[1-9]\d{0,11})\.\d{1,3}", c) else c
    return ("[\n" + ",\n".join(json.dumps(dict(zip(heads, map(value, r))), ensure_ascii=False) for r in rows) + "\n]\n").encode()


def as_excel(heads, rows, sheet="Sheet1"):
    """A small .xlsx file: numbers are numbers, the first row is bold and stays in sight."""
    def cell(c, style=0):
        if c is None or c == "":
            return "<c/>"
        if not style and re.fullmatch(r"-?(0|[1-9]\d{0,14})(\.\d+)?", str(c)):
            return f"<c><v>{c}</v></c>"
        text = escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(c))[:32767])
        return f'<c t="inlineStr"{" s=" + chr(34) + "1" + chr(34) if style else ""}><is><t xml:space="preserve">{text}</t></is></c>'
    body = "<row>" + "".join(cell(h, 1) for h in heads) + "</row>" + "".join("<row>" + "".join(map(cell, r)) + "</row>" for r in rows[:1048575])
    wide = "".join(f'<col min="{n + 1}" max="{n + 1}" width="{min(60, max([len(str(h))] + [len(str(r[n] or "")) for r in rows[:200] if n < len(r)]) + 2)}" customWidth="1"/>' for n, h in enumerate(heads))
    main, rel = "http://schemas.openxmlformats.org/spreadsheetml/2006/main", "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    top = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    name = escape(re.sub(r"[\[\]:*?/\\]", "-", sheet)[:31])
    files = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                               '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets><sheet name="{name}" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="{rel}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": f'<styleSheet xmlns="{main}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
                         '<cellXfs count="2"><xf fontId="0"/><xf fontId="1" applyFont="1"/></cellXfs></styleSheet>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{main}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>' + (f"<cols>{wide}</cols>" if wide else "") + f"<sheetData>{body}</sheetData></worksheet>"}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, text in files.items():
            z.writestr(path, top + text)
    return out.getvalue()


@action("dbtable.sheet")
@guided("Export a table as CSV, Excel or JSON", "Which database", "Which table", "What kind", "Save as")
def sheet(ui, w, target=None, **said):
    db, name, row = databases.one_table(ui, w, target, said)
    typed = getattr(ui, "whole", "").lower()
    kind = w.pick("What kind", [("csv", "CSV   every program can read it"), ("xlsx", "Excel   (.xlsx)"), ("json", "JSON   for programs")], given="json" if "json" in typed else "xlsx" if re.search(r"excel|xlsx|spreadsheet", typed) else "csv" if "csv" in typed else None)
    to = os.path.expanduser(w.ask("Save as", "Save it as:", f"~/{row[0].split('.')[-1]}-{time.strftime('%Y%m%d')}.{kind}"))
    if os.path.isdir(os.path.dirname(to)) and os.path.exists(to):
        ui.say(f"{to} is there already. Take another name.", bad=True)
        return
    ui.say("Reading the table...")
    heads, rows = all_rows(ui, db, name, f"SELECT * FROM {row[3]}")
    if kind == "xlsx" and len(rows) > 1048575:
        ui.say(f"Excel can hold only 1048575 rows, and {row[0]} has {len(rows)}. Take CSV.", bad=True)
        return
    write_out(ui, to, as_csv(heads, rows) if kind == "csv" else as_json(heads, rows) if kind == "json" else as_excel(heads, rows, row[0]), f"{system.many(len(rows), 'row')} of {row[0]} are in {to}.")


def write_out(ui, to, data, done):
    from . import history
    if not ui.may_change(f"write {to}"):
        return False
    try:
        with open(os.open(to, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(data)
    except OSError as e:
        ui.say(f"{to} can't be written: {e.strerror}.", bad=True)
        return False
    history.add(f"Wrote {to}", f"write {to}", undo=[f"rm -f {q(to)}"], undo_what=f"Delete {to}")
    ui.say(done + " Type undo to delete it.")
    from .steps import ACTIONS
    if "files.download" in ACTIONS:
        ACTIONS["files.download"](ui, to)
    return True


# ---------- a JSON or CSV file becomes a new table ----------

def rows_of(path, separator=None):
    """Rows of a JSON or CSV file as dicts, one after the other, so big files fit too."""
    opener = __import__("gzip").open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8-sig", errors="replace") as f:
        start = f.read(4096)
        f.seek(0)
        if re.search(r"\.(csv|tsv|txt)(\.gz)?$", path, re.I) or not start.lstrip()[:1] in "[{":
            yield from csv.DictReader(f, delimiter=separator or max(",;\t|", key=start.split("\n")[0].count))
            return
        if start.lstrip()[:1] == "{":
            try:                                             # one object on each line
                json.loads(start.split("\n")[0] if "\n" in start else start)
                for ln in f:
                    if ln.strip():
                        yield json.loads(ln)
                return
            except ValueError:
                f.seek(0)
        data = json.load(f)
        if isinstance(data, dict):                           # {"orders": [...]}: the first list in it
            data = next((v for v in data.values() if isinstance(v, list) and v and isinstance(v[0], dict)), [data])
        yield from (r if isinstance(r, dict) else {"value": r} for r in data)


def kind_of(v):
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int" if abs(v) < 2 ** 63 else "num"
    if isinstance(v, (float, decimal.Decimal)):
        return "num"
    if isinstance(v, (dict, list)):
        return "json"
    v = str(v)
    if re.fullmatch(r"-?(0|[1-9]\d{0,17})", v):
        return "int"
    if re.fullmatch(r"-?(0|[1-9]\d*)\.\d+", v):
        return "num"
    if re.fullmatch(r"\d{4}-(0\d|1[0-2])-([0-2]\d|3[01])", v):
        return "date"
    if re.fullmatch(r"\d{4}-(0\d|1[0-2])-([0-2]\d|3[01])[T ]\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:?\d\d)?", v):
        return "time"
    return "text" if len(v) <= 190 else "long"


TYPES = {"mysql": {"bool": "BOOLEAN", "int": "BIGINT", "num": "DOUBLE", "json": "LONGTEXT", "date": "DATE", "time": "DATETIME(3)", "text": "VARCHAR(255)", "long": "LONGTEXT", "bytes": "LONGBLOB"},
         "postgres": {"bool": "boolean", "int": "bigint", "num": "double precision", "json": "jsonb", "date": "date", "time": "timestamptz", "text": "text", "long": "text", "bytes": "bytea"}}


def wider(a, b):
    if a == b or b is None:
        return a
    if a is None:
        return b
    if {a, b} == {"int", "num"}:
        return "num"
    if {a, b} == {"date", "time"}:
        return "time"
    return "long" if "long" in (a, b) or "json" in (a, b) else "text"


def find_types(rows):
    types = {}
    for r in rows:
        for k, v in r.items():
            if k is not None:
                types[str(k)] = wider(types.get(str(k)), kind_of(v))
    return {k: v or "text" for k, v in types.items()}


def value(v, kind, engine_kind):
    """A value as SQL writes it."""
    if v is None or v == "" and kind not in ("text", "long"):
        return "NULL"
    if kind in ("int", "num"):
        return str(int(v)) if isinstance(v, bool) else str(v)
    if kind == "bool":
        return "TRUE" if str(v).lower() in ("true", "1", "yes", "t") else "FALSE"
    if kind == "json" or isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
    if kind == "bytes":
        return ("X'" if engine_kind == "mysql" else "'\\x") + str(v) + "'"
    v = str(v)
    if kind == "time" and engine_kind == "mysql":
        m = re.fullmatch(r"(.*?)(Z|[+-]\d\d:?\d\d)?", v)
        v = m.group(1).replace("T", " ")
        if m.group(2) and m.group(2) != "Z":
            try:
                t = datetime.datetime.fromisoformat(str(v) + re.sub(r"(\d\d)(\d\d)$", r"\1:\2", m.group(2)))
                v = t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
            except ValueError:
                pass
    if engine_kind == "mysql":
        return "'" + v.replace("\\", "\\\\").replace("'", "''").replace("\0", "\\0").replace("\r", "\\r") + "'"      # the client itself would drop the \\r of a line end
    v = v.replace("\0", "")
    return "'" + v.replace("'", "''") + "'"


def table_sql(kind, name, types, rows, out, key=None, declared=None):
    """Write the SQL that makes a table and fills it. Returns the number of rows."""
    mark = (lambda x: "`" + x.replace("`", "") + "`") if kind == "mysql" else (lambda x: '"' + x.replace('"', "") + '"')
    cols, n, batch, size = list(types), 0, [], 0
    if key is None:
        key = next((c for c in cols if c.lower() == "id" and types[c] == "int"), None)
    out.write(f"CREATE TABLE {mark(name)} (" + ", ".join(f"{mark(c[:60])} {(declared or {}).get(c) or TYPES[kind][types[c]]}" for c in cols) + (f", PRIMARY KEY ({', '.join(mark(k[:60]) for k in ([key] if isinstance(key, str) else key))})" if key else "") + ")" + (" DEFAULT CHARSET=utf8mb4" if kind == "mysql" else "") + ";\n")
    out.write("SET autocommit = 0;\n" if kind == "mysql" else "BEGIN;\n")
    head = f"INSERT INTO {mark(name)} ({', '.join(mark(c[:60]) for c in cols)}) VALUES\n"
    for r in rows:
        batch.append("(" + ", ".join(value(r.get(c), types[c], kind) for c in cols) + ")")
        n += 1
        size += len(batch[-1])
        if len(batch) == 500 or size > 2_000_000:         # one line may not be longer than the server takes at once
            out.write(head + ",\n".join(batch) + ";\n")
            batch, size = [], 0
    if batch:
        out.write(head + ",\n".join(batch) + ";\n")
    out.write("COMMIT;\n")
    return n


def file_to_sql(argv):
    """j++ --rows-to-sql KIND TABLE FILE: writes SQL. Returns the exit code."""
    kind, name, path = argv[:3]
    try:
        types = find_types(rows_of(path))
        if not types:
            print("There are no rows in that file.", file=sys.stderr)
            return 1
        table_sql(kind, name, types, rows_of(path), sys.stdout)
    except (OSError, ValueError, csv.Error) as e:
        print(f"{path} can't be read: {e}", file=sys.stderr)
        return 1
    return 0


@action("db.importrows")
@guided("Import a JSON or CSV file as a new table", "File", "Which database", "Name of the table")
def import_rows(ui, w, target=None, **said):
    path = os.path.expanduser(w.ask("File", "Path of the .json or .csv file:", given=said.get("path") or target, check=there))
    db = engine(ui, w, service=said.get("server"))
    name = databases.database(ui, w, db, said.get("database"))
    taken = [r[0] for r in databases.tables_of(ui, db, name)]
    guess = re.sub(r"[^a-z0-9_]", "_", os.path.basename(path).split(".")[0].lower()).strip("_") or "imported"
    new = w.ask("Name of the table", "Name of the new table:", guess if guess not in taken else "", given=said.get("name") or said.get("table"), check=lambda t: is_database(t) or (f"There is a table {t} already. Take another name. To add rows to it, open the database {name} and use SQL there." if t in taken else None))
    drop = f"DROP TABLE IF EXISTS {db.ident(new)};"
    if carry_out(ui, f"Import {os.path.basename(path)} into {name} as the table {new}?", [Run(f"set -o pipefail; {SELF} --rows-to-sql {db.kind} {q(new)} {q(path)} | ({db.load_line(name)}) >/dev/null", undo=databases.in_shell(db, drop, name), show=f"make the table {new} and fill it from {path}", timeout=7200)],
                 f"{name} has a new table {new}.", ["A new table is made. The other tables stay as they are.", "The columns and their kinds come from the file."]):
        ui.run_action("dbtable.first", None, {"server": db.service, "database": name, "table": new})


# ---------- another kind of database ----------

def pg_type(t, extra=""):
    """A column type of MariaDB as PostgreSQL has it."""
    t = t.lower()
    base = re.match(r"\w+", t).group()
    size = (re.search(r"\(([\d,]+)\)", t) or re.match("()", "")).group(1)
    big = "unsigned" in t
    if "auto_increment" in extra:
        return "bigserial" if base == "bigint" or big else "serial"
    if t.startswith("tinyint(1)"):
        return "boolean"
    if base == "enum":
        return "text"
    return {"tinyint": "smallint", "smallint": "integer" if big else "smallint", "mediumint": "integer", "int": "bigint" if big else "integer", "integer": "bigint" if big else "integer", "bigint": "numeric(20)" if big else "bigint", "decimal": f"numeric({size})" if size else "numeric", "float": "real", "double": "double precision", "bit": "bigint",
            "date": "date", "datetime": "timestamp", "timestamp": "timestamptz", "time": "interval", "year": "smallint", "char": f"char({size})", "varchar": f"varchar({size})", "set": "text", "json": "jsonb", "uuid": "uuid", "inet4": "inet", "inet6": "inet", "binary": "bytea", "varbinary": "bytea"}.get(base, "bytea" if "blob" in base else "text")


def convert(argv):
    """j++ --db-convert OLD NEW: a database of MariaDB becomes one of PostgreSQL. Says what couldn't go along."""
    old, new = argv[:2]
    my, pg = next(e for e in databases.engines() if e.kind == "mysql"), next(e for e in databases.engines() if e.kind == "postgres")

    def rows(question):
        p = subprocess.run([*my.cmd(old), "-e", question], capture_output=True, text=True)
        if p.returncode:
            raise SystemExit(p.stderr.strip())
        return [ln.split("\t") for ln in p.stdout.splitlines() if ln]

    def run(text, fine=False):
        p = subprocess.run(pg.cmd(new), input=text, capture_output=True, text=True)
        if p.returncode and not fine:
            print(f"{p.stderr.strip()}\n{text[:400]}")
            raise SystemExit(1)
        return p.returncode == 0
    marked = lambda x: '"' + x.replace('"', "") + '"'  # noqa: E731
    left, total = [], 0
    names = [r[0] for r in rows("SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' ORDER BY 1")]
    for t in names:
        cols = rows(f"SELECT column_name, column_type, is_nullable, COALESCE(column_default, 'NULL'), extra, data_type FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = {lit(t)} ORDER BY ordinal_position")
        parts, picks = [], []
        for c, kind, null, default, extra, data in cols:
            to = pg_type(kind, extra)
            text = f"{marked(c)} {to}" + (" NOT NULL" if null == "NO" else "")
            d = default.strip()
            if "generated" in extra.lower():
                left.append(f"{t}.{c} was worked out by itself. It is a usual column now")
            elif re.match(r"(?i)current_timestamp", d):
                text += " DEFAULT now()"
            elif d not in ("NULL", "") and "serial" not in to:
                bare = d if d.startswith("'") or re.fullmatch(r"-?[\d.]+", d) else lit(d)
                text += f" DEFAULT {'true' if to == 'boolean' and '1' in d else 'false' if to == 'boolean' else bare}"
            if "on update" in extra.lower():
                left.append(f"{t}.{c}: ON UPDATE has to become a trigger")
            if data == "enum":
                text += f" CHECK ({marked(c)} IN {kind[4:]})"
            parts.append(text)
            col = f"`{c}`"
            if to == "bytea":
                picks.append(f"COALESCE(CONCAT('\\\\\\\\x', HEX({col})), '\\\\N')")
            elif data == "bit":
                picks.append(f"COALESCE({col} + 0, '\\\\N')")
            elif data in ("date", "datetime", "timestamp"):          # 0000-00-00 is no date for PostgreSQL
                picks.append(f"IF({col} IS NULL OR {col} = 0, '\\\\N', {col})")
            else:
                picks.append(f"COALESCE(REPLACE(REPLACE(REPLACE(REPLACE({col}, '\\\\', '\\\\\\\\'), '\\t', '\\\\t'), '\\n', '\\\\n'), '\\r', '\\\\r'), '\\\\N')")
        run(f"CREATE TABLE {marked(t)} ({', '.join(parts)});")
        a = subprocess.Popen([my.client, "-N", "-B", "--raw", "--quick", "--default-character-set=utf8mb4", old, "-e", f"SELECT {', '.join(picks)} FROM `{t}`"], stdout=subprocess.PIPE)
        b = subprocess.run([*pg.cmd(new), "-c", f"COPY {marked(t)} ({', '.join(marked(c[0]) for c in cols)}) FROM STDIN"], stdin=a.stdout, capture_output=True, text=True)
        a.stdout.close()
        if a.wait() or b.returncode:
            print(f"{t}: {b.stderr.strip()[-600:]}")
            return 1
        n = subprocess.run([*pg.cmd(new), "-c", f"SELECT count(*) FROM {marked(t)}"], capture_output=True, text=True).stdout.strip()
        total += int(n or 0)
        serial = next((c[0] for c in cols if "auto_increment" in c[4]), None)
        if serial:
            run(f"SELECT setval(pg_get_serial_sequence({lit(marked(t))}, {lit(serial)}), greatest((SELECT max({marked(serial)}) FROM {marked(t)}), 1));")
    for t, i, unique, kind, cols in rows("SELECT table_name, index_name, non_unique, index_type, GROUP_CONCAT(column_name ORDER BY seq_in_index) FROM information_schema.statistics WHERE table_schema = DATABASE() GROUP BY 1, 2, 3, 4"):
        listed = ", ".join(marked(c) for c in cols.split(","))
        if kind == "FULLTEXT":
            run(f"CREATE INDEX ON {marked(t)} USING gin (to_tsvector('simple', " + " || ' ' || ".join(f"coalesce({marked(c)}, '')" for c in cols.split(",")) + "));", fine=True)
            left.append(f"{t}: MATCH ... AGAINST is written to_tsvector(...) @@ to_tsquery(...) in PostgreSQL")
        elif kind == "SPATIAL":
            left.append(f"{t}: the index {i} on places needs the extension postgis")
        else:
            run(f"ALTER TABLE {marked(t)} ADD PRIMARY KEY ({listed});" if i == "PRIMARY" else f"CREATE {'UNIQUE ' if unique == '0' else ''}INDEX {marked((t + '_' + i)[:63])} ON {marked(t)} ({listed});")
    for t, c, cols, t2, cols2, gone, change in rows("SELECT k.table_name, k.constraint_name, GROUP_CONCAT(k.column_name ORDER BY k.ordinal_position), k.referenced_table_name, GROUP_CONCAT(k.referenced_column_name ORDER BY k.ordinal_position), r.delete_rule, r.update_rule FROM information_schema.key_column_usage k JOIN information_schema.referential_constraints r ON r.constraint_schema = k.table_schema AND r.constraint_name = k.constraint_name AND r.table_name = k.table_name WHERE k.table_schema = DATABASE() AND k.referenced_table_name IS NOT NULL GROUP BY 1, 2, 4, 6, 7"):
        text = f"ALTER TABLE {marked(t)} ADD CONSTRAINT {marked(c)} FOREIGN KEY ({', '.join(map(marked, cols.split(',')))}) REFERENCES {marked(t2)} ({', '.join(map(marked, cols2.split(',')))}) ON DELETE {gone} ON UPDATE {change};"
        if not run(text, fine=True):
            left.append(f"{t}: the foreign key {c} doesn't fit the data, so it was left out")
    for kind, question in (("view", "SELECT table_name FROM information_schema.views WHERE table_schema = DATABASE()"), ("procedure or function", "SELECT routine_name FROM information_schema.routines WHERE routine_schema = DATABASE()"), ("trigger", "SELECT trigger_name FROM information_schema.triggers WHERE trigger_schema = DATABASE()"), ("event", "SELECT event_name FROM information_schema.events WHERE event_schema = DATABASE()")):
        some = [r[0] for r in rows(question)]
        if some:
            left.append(f"Not moved, because its SQL is different: {kind} {', '.join(some)}")
    run("ANALYZE;")
    print(f"TABLES {len(names)}\nROWS {total}\n" + "\n".join(f"LEFT {x}" for x in left))
    return 0


@action("db.convert")
@guided("Move a database from MariaDB to PostgreSQL", "Which database", "Name in PostgreSQL")
def to_postgres(ui, w, target=None, **said):
    found = databases.engines()
    my, pg = next((e for e in found if e.kind == "mysql"), None), next((e for e in found if e.kind == "postgres"), None)
    if not my:
        ui.say("This moves a database of MariaDB or MySQL, and there is none here.")
        return
    if not pg:
        if not need(ui, "postgresql", "The database goes there, so PostgreSQL has to be here too.", "psql"):
            return
        pg = next(e for e in databases.engines() if e.kind == "postgres")
    name = databases.database(ui, w, my, said.get("database") or target)
    names = [n for n, _, _ in databases.databases(ui, pg)]
    new = w.ask("Name in PostgreSQL", "What shall it be called in PostgreSQL?", name if name not in names else f"{name}_pg", given=said.get("name"), check=lambda t: is_database(t) or (f"{t} is already there." if t in names else None))
    if not carry_out(ui, f"Move {name} from {my.name} to PostgreSQL?", [sql(pg, f"CREATE DATABASE {pg.ident(new)};", undo=f"DROP DATABASE {pg.ident(new)};"), Run(f"{SELF} --db-convert {q(name)} {q(new)}", show="make every table again in PostgreSQL and copy its rows", timeout=36000)],
                     f"PostgreSQL has {name} now, as {new}.", [f"{name} in {my.name} stays as it is.", "Tables, rows, indexes and foreign keys go along. Views, procedures and triggers are written differently there: j++ lists them afterwards.", "Programs need another driver, and some of their SQL may have to change."]):
        return
    out = ui.last_output
    got = {k: v for k, v in re.findall(r"(?m)^(TABLES|ROWS) (\d+)$", out)}
    left = re.findall(r"(?m)^LEFT (.*)$", out)
    ui.page(f"{name} is in PostgreSQL", f"{got.get('TABLES', '?')} tables with {got.get('ROWS', '?')} rows are in the database {new}.\n\n" + ("Look at this yourself:\n\n" + "\n".join(f"-  {x}" for x in left) if left else "Everything went along.") + "\n\nTo let a program in, type: add a database user")


# ---------- from Microsoft SQL Server and Oracle ----------

MS = {"int": "int", "bigint": "int", "smallint": "int", "tinyint": "int", "bit": "bool", "decimal": "num", "numeric": "num", "money": "num", "smallmoney": "num", "float": "num", "real": "num", "date": "date", "datetime": "time", "datetime2": "time", "smalldatetime": "time", "datetimeoffset": "time", "uniqueidentifier": "text", "varbinary": "bytes", "binary": "bytes", "image": "bytes", "timestamp": "bytes", "xml": "long", "text": "long", "ntext": "long"}
SQLCMD = "/opt/mssql-tools18/bin/sqlcmd"


def foreign_reader(kind, how, user, word, base):
    """A function that runs a question in SQL Server or Oracle and gives back its lines."""
    if kind == "sqlserver":
        cmd = ([*how, SQLCMD, "-C", "-S", base["host"], "-U", user, "-d", base["database"], "-y", "0", "-b", "-x", "-f", "65001"])

        def run(question):
            """Line by line, so that a big table doesn't have to fit into the memory. A line ends only where one really ends."""
            with subprocess.Popen(cmd + ["-Q", "SET NOCOUNT ON; " + question], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=dict(os.environ, SQLCMDPASSWORD=word)) as p:
                last = []
                for raw in p.stdout:
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    last = [*last[-3:], line[:200]]
                    yield line
            if p.returncode:
                raise SystemExit("\n".join(last).strip()[-600:])
        return run

    def run(question):
        text = f"connect {user}/\"{word}\"@//{base['host']}/{base['database']}\nSET PAGESIZE 0 LINESIZE 32767 LONG 2000000000 LONGCHUNKSIZE 32767 FEEDBACK OFF HEADING OFF TRIMSPOOL ON TAB OFF WRAP OFF VERIFY OFF\nWHENEVER SQLERROR EXIT 1\nALTER SESSION SET NLS_DATE_FORMAT='YYYY-MM-DD HH24:MI:SS';\n{question};\nEXIT\n"
        p = subprocess.run([*how, "sqlplus", "-s", "/nolog"], input=text, capture_output=True, text=True, errors="replace")
        if p.returncode or re.search(r"(?m)^(ORA|SP2)-\d+", p.stdout):
            raise SystemExit(p.stdout.strip()[-600:])
        return [ln for ln in p.stdout.split("\n") if ln.strip()]
    return run


def ms_type(c, engine_kind, keys, wide):
    """A column of SQL Server as the database here has it, so that nothing is rounded or cut."""
    d, n, my = c["d"].lower(), int(c.get("n") or 0), engine_kind == "mysql"
    after = "" if c.get("f") is None else f"({min(int(c['f']), 6)})"
    if d in ("decimal", "numeric"):
        kind = f"DECIMAL({c.get('p') or 18},{c.get('q') or 0})"
    elif d in ("char", "nchar", "varchar", "nvarchar"):
        fits = 0 < n <= (768 if c["c"] in keys else 250) and (c["c"] in keys or not wide)
        kind = f"VARCHAR({n})" if fits or n > 0 and not my else "LONGTEXT" if my else "text"
    else:
        kind = {"bit": ("BOOLEAN", "boolean"), "tinyint": ("SMALLINT", "smallint"), "smallint": ("SMALLINT", "smallint"), "int": ("INT", "integer"), "bigint": ("BIGINT", "bigint"), "money": ("DECIMAL(19,4)",) * 2,
                "smallmoney": ("DECIMAL(10,4)",) * 2, "float": ("DOUBLE", "double precision"), "real": ("DOUBLE", "real"), "date": ("DATE", "date"), "datetime": ("DATETIME(3)", "timestamp(3)"), "smalldatetime": ("DATETIME", "timestamp(0)"),
                "datetime2": (f"DATETIME{after}", f"timestamp{after}"), "datetimeoffset": (f"DATETIME{after}", f"timestamptz{after}"), "time": (f"TIME{after}", f"time{after}"), "uniqueidentifier": ("CHAR(36)", "uuid"),
                "varbinary": ("LONGBLOB", "bytea"), "binary": ("LONGBLOB", "bytea"), "image": ("LONGBLOB", "bytea"), "timestamp": ("BINARY(8)", "bytea")}.get(d, ("LONGTEXT", "text"))[0 if my else 1]
    counts = c.get("i") and [c["c"]] == keys[:1]
    return kind + (" NOT NULL" if c.get("z") == "NO" or c["c"] in keys else "") + ("" if not counts else " AUTO_INCREMENT" if my else " GENERATED BY DEFAULT AS IDENTITY")


def ms_pick(c):
    """The same column as text without losing a digit."""
    name, d = f"[{c['c'].replace(']', ']]')}]", c["d"].lower()
    if MS.get(d) == "bytes":
        return f"CONVERT(varchar(max), CAST({name} AS varbinary(max)), 2)"
    if d in ("money", "smallmoney", "float", "real"):
        return f"CONVERT(varchar(60), {name}, {2 if 'money' in d else 3})"
    if d in ("decimal", "numeric"):
        return f"CAST({name} AS varchar(60))"
    return name if d in MS and MS[d] != "long" or d in ("char", "nchar", "varchar", "nvarchar", "time") else f"CAST({name} AS nvarchar(max))"


def pieces(lines):
    """Puts lines together that came in pieces: a + in front means that more follows."""
    parts = []
    for ln in lines:
        if ln[:1] in ("+", "."):
            parts.append(ln[1:])
            if ln[0] == ".":
                yield "".join(parts)
                parts = []


def fetch(argv):
    """j++ --db-fetch SETTINGS: tables of SQL Server or Oracle as SQL for the database here. The password comes in by stdin."""
    s, word = json.loads(argv[0]), sys.stdin.readline().rstrip("\n")
    how = ["docker", "exec", "-i", "-e", "SQLCMDPASSWORD", s["app"]] if s.get("app") else ["docker", "run", "-i", "--rm", "--network", "host", "-e", "SQLCMDPASSWORD", s["image"]]
    run = foreign_reader(s["kind"], how, s["user"], word, s)
    owner = s["user"].upper()
    if s["kind"] == "sqlserver":
        cols = [json.loads(ln) for ln in run("SELECT (SELECT c.TABLE_SCHEMA s, c.TABLE_NAME t, c.COLUMN_NAME c, c.DATA_TYPE d, c.CHARACTER_MAXIMUM_LENGTH n, c.NUMERIC_PRECISION p, c.NUMERIC_SCALE q, c.DATETIME_PRECISION f, c.IS_NULLABLE z, "
                                             "COLUMNPROPERTY(OBJECT_ID(QUOTENAME(c.TABLE_SCHEMA) + '.' + QUOTENAME(c.TABLE_NAME)), c.COLUMN_NAME, 'IsIdentity') i FOR JSON PATH, WITHOUT_ARRAY_WRAPPER) FROM INFORMATION_SCHEMA.COLUMNS c "
                                             "JOIN INFORMATION_SCHEMA.TABLES x ON x.TABLE_NAME = c.TABLE_NAME AND x.TABLE_SCHEMA = c.TABLE_SCHEMA WHERE x.TABLE_TYPE = 'BASE TABLE' ORDER BY c.TABLE_SCHEMA, c.TABLE_NAME, c.ORDINAL_POSITION") if ln.startswith("{")]
        keys = [ln.split("\t") for ln in run("SELECT CONCAT(k.TABLE_SCHEMA, CHAR(9), k.TABLE_NAME, CHAR(9), k.COLUMN_NAME) FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE k JOIN INFORMATION_SCHEMA.TABLE_CONSTRAINTS c ON c.CONSTRAINT_NAME = k.CONSTRAINT_NAME "
                                             "AND c.TABLE_SCHEMA = k.TABLE_SCHEMA AND c.TABLE_NAME = k.TABLE_NAME WHERE CONSTRAINT_TYPE = 'PRIMARY KEY' ORDER BY k.TABLE_SCHEMA, k.TABLE_NAME, k.ORDINAL_POSITION") if "\t" in ln]
    else:
        cols = [dict(zip("stcdn", ln.split("|"))) for ln in run(f"SELECT owner||'|'||table_name||'|'||column_name||'|'||data_type||'|'||data_scale FROM all_tab_columns c WHERE owner = '{owner}' AND EXISTS (SELECT 1 FROM all_tables t WHERE t.owner = c.owner AND t.table_name = c.table_name) ORDER BY table_name, column_id") if ln.count("|") >= 4]
        keys = [ln.split("|") for ln in run(f"SELECT c.owner||'|'||c.table_name||'|'||c.column_name FROM all_cons_columns c JOIN all_constraints k ON k.constraint_name = c.constraint_name AND k.owner = c.owner WHERE k.constraint_type = 'P' AND c.owner = '{owner}'") if ln.count("|") == 2]
    tables = {}
    for c in cols:
        d = c["d"].lower()
        kind = MS.get(d) or ("long" if c.get("n") in (-1, None) or int(c.get("n") or 0) > 250 else "text") if s["kind"] == "sqlserver" else \
            ("int" if d == "number" and str(c.get("n")) == "0" else "num" if d in ("number", "float", "binary_float", "binary_double") else "time" if d == "date" or d.startswith("timestamp") else "bytes" if d in ("blob", "raw", "long raw") else "long" if "clob" in d or d == "long" else "text")
        tables.setdefault((c["s"], c["t"]), {})[c["c"]] = kind
    left = []
    for (schema, t), types in tables.items():
        mine = [k[2] for k in keys if (k[0], k[1]) == (schema, t)]
        those = [c for c in cols if (c["s"], c["t"]) == (schema, t)]
        if s["kind"] == "sqlserver":
            tab = f"[{schema.replace(']', ']]')}].[{t.replace(']', ']]')}]"
            picks = ", ".join(f"{ms_pick(c)} c{i}" for i, c in enumerate(those))          # short names: a dot in a name has a meaning in JSON
            one = f"(SELECT {picks} FOR JSON PATH, WITHOUT_ARRAY_WRAPPER, INCLUDE_NULL_VALUES)"
            big = [f"COALESCE(MAX(DATALENGTH([{c['c'].replace(']', ']]')}])), 0)" for c in those if types[c["c"]] in ("long", "bytes")]
            total, longest = map(int, next(ln for ln in run(f"SELECT CONCAT(COUNT_BIG(*), ' ', {' + '.join(big) or '0'}) FROM {tab}") if ln.strip()).split())
            if longest < 200000:
                lines = (ln for ln in run(f"SELECT {one} FROM {tab}") if ln.startswith("{"))
            else:                   # sqlcmd cuts a line after 1 MB, so long ones come in pieces
                lines = pieces(run(f"SELECT CONCAT(CASE WHEN (v.n + 1) * 150000 >= LEN(x.j) THEN '.' ELSE '+' END, SUBSTRING(x.j, v.n * 150000 + 1, 150000)) FROM (SELECT ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) r, {one} j FROM {tab}) x "
                                   "CROSS APPLY (SELECT TOP (CAST((LEN(x.j) - 1) / 150000 AS int) + 1) ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) - 1 n FROM sys.all_columns a CROSS JOIN sys.all_columns b) v ORDER BY x.r, v.n"))
            names = {f"c{i}": c["c"] for i, c in enumerate(those)}
            rows = ({names[c]: v for c, v in json.loads(ln).items()} for ln in lines)
            wide = sum(int(c.get("n") or 0) for c in those if 0 < int(c.get("n") or 0) <= 250) > 12000
            declared = {c["c"]: ms_type(c, s["to"], mine, wide) for c in those}
            left += [f"{t}.{c['c']}: MariaDB keeps no time zone, so these times are in UTC" for c in those if c["d"].lower() == "datetimeoffset" and s["to"] == "mysql"]
        else:
            some = {c: k for c, k in types.items() if k != "bytes"}
            left += [f"{t}.{c}: pictures and files in Oracle (BLOB) are left out" for c, k in types.items() if k == "bytes"]
            types, total = some, None
            picks = ", ".join(f"'{c}' VALUE \"{c}\"" for c in types)
            rows = (json.loads(ln, parse_float=str) for ln in run(f"SELECT JSON_OBJECT({picks} NULL ON NULL RETURNING CLOB) FROM \"{schema}\".\"{t}\"") if ln.startswith("{"))
            declared = {c["c"].lower(): "numeric" if s["to"] == "postgres" else f"DECIMAL(38,{c['n']})" for c in those if types.get(c["c"]) == "num" and c["d"].lower() == "number" and re.fullmatch(r"[1-9]|[12]\d|30", str(c.get("n")))}
        name = t if schema in ("dbo", owner) else f"{schema}_{t}"
        name, low = (name.lower(), {c: c.lower() for c in types}) if s["kind"] == "oracle" else (name, {c: c for c in types})
        n = table_sql(s["to"], name, {low[c]: k for c, k in types.items()}, ({low[c]: v for c, v in r.items() if c in low} for r in rows), sys.stdout, key=[low[k] for k in mine if k in low], declared=declared)
        for c, kind in declared.items():
            if "IDENTITY" in kind:              # the next new row gets the next number
                a, b = '"' + name.replace('"', "") + '"', '"' + c[:60].replace('"', "") + '"'
                sys.stdout.write(f"SELECT setval(pg_get_serial_sequence('{a.replace(chr(39), chr(39) * 2)}', '{c[:60].replace(chr(39), chr(39) * 2)}'), GREATEST((SELECT COALESCE(MAX({b}), 1) FROM {a}), 1));\n")
        if total is not None and total != n:
            left.append(f"{name}: {total} rows there, {n} came along. Did somebody change it meanwhile?")
        print(f"DONE {name} {n}", file=sys.stderr)
    for x in left:
        print(f"LEFT {x}", file=sys.stderr)
    return 0 if tables else (print("There are no tables for this user there.", file=sys.stderr) or 1)


@action("db.fromother")
@guided("Import from SQL Server or Oracle", "From", "Where is it", "User", "Password", "Which database there", "Into which database server", "Name here")
def from_other(ui, w, target=None, **said):
    from . import containers, otherdb
    typed = getattr(ui, "typed", "").lower()
    kind = w.pick("From", [("sqlserver", "Microsoft SQL Server"), ("oracle", "Oracle")], given="oracle" if "oracle" in typed else "sqlserver" if re.search(r"sql ?server|mssql", typed) else None)
    if not containers.docker_here(ui, "The program that talks to it comes from its maker, as an image for Docker."):
        return
    here_ = [r[0] for r in otherdb.there(ui) if r[1] == kind and r[2] == "running"]
    app = w.pick("Where is it", [(a, f"The one here, {a}") for a in here_] + [("", "On another server")]) if here_ else ""
    port = {"sqlserver": "1433", "oracle": "1521"}[kind]
    host = ("localhost" if kind == "sqlserver" else "localhost:1521") if app else w.ask("Server", f"Its name or address. With another port than {port}: 10.0.0.5:1444", given=said.get("host") or said.get("ip"), check=lambda t: is_host(t.split(":")[0]))
    if kind == "sqlserver":
        host = host.replace(":", ",")
    user = w.ask("User", "Which user? It must be allowed to read the tables.", "sa" if kind == "sqlserver" else "system")
    word = w.ask("Password", f"The password of {user}:", secret=True)
    there_ = w.ask("Which database there", "Name of the database there:" if kind == "sqlserver" else "Name of its service, like FREEPDB1 or ORCLPDB1:", "" if kind == "sqlserver" else "FREEPDB1")
    db = engine(ui, w)
    names = [n for n, _, _ in databases.databases(ui, db)]
    guess = re.sub(r"[^a-z0-9_]", "_", there_.lower()) or "imported"
    new = w.ask("Name here", "What shall it be called here? A new database is made.", guess if guess not in names else f"{guess}_2", check=lambda t: is_database(t) or (f"{t} is already there." if t in names else None))
    image = otherdb.KINDS[kind]["image"]
    settings = json.dumps({"kind": kind, "app": app, "image": image, "host": host, "user": user, "database": there_, "to": db.kind})
    log = f"/var/lib/jpp/databases/import-{int(time.time())}.log"
    plan = [*([] if app else [containers.step(ui, f"pull {image}", timeout=2400, show=f"docker pull {image}")]), sql(db, f"CREATE DATABASE {db.ident(new)}" + (" CHARACTER SET utf8mb4;" if db.kind == "mysql" else ";"), undo=f"DROP DATABASE {db.ident(new)};"),
            Run(f"install -d -m 700 /var/lib/jpp/databases; set -o pipefail; {SELF} --db-fetch {q(settings)} 2>{log} | ({db.load_line(new)}) >/dev/null; x=$?; cat {log}; rm -f {log}; exit $x", data=word + "\n", show=f"read every table of {there_} and write it into {new}", timeout=36000)]
    if carry_out(ui, f"Import {there_} from {'SQL Server' if kind == 'sqlserver' else 'Oracle'}?", plan, f"{new} has the tables of {there_}.", ["It is only read there.", "Tables, rows and their numbers (primary keys) come along. Views, procedures, foreign keys and other indexes don't: make them again here."]):
        rows, left = re.findall(r"(?m)^DONE (.+) (\d+)$", ui.last_output), re.findall(r"(?m)^LEFT (.*)$", ui.last_output)
        ui.page(f"{new} is here", table(rows, ["Table", "Rows"]) + ("\n\n" + "\n".join(left) if left else ""))


# ---------- to and from another server ----------

def ready_there(ui, s, db):
    """Is a database server of this kind on the other one? Returns (has it, its databases), or None after saying why not."""
    names = f"{db.client} -N -B -e 'SHOW DATABASES'" if db.kind == "mysql" else "cd / && runuser -u postgres -- psql -XAtc 'SELECT datname FROM pg_database WHERE NOT datistemplate'"
    code, out = servers.on(s, f"command -v apt-get >/dev/null && echo debian; command -v {'mariadbd || command -v mysqld' if db.kind == 'mysql' else 'pg_lsclusters'} >/dev/null 2>&1 && echo has; {names} 2>/dev/null | sed 's/^/db /'", True, 40)
    if "debian" not in out:
        ui.say(f"{s['name']}: {servers.reason(s, code, out) or 'it is no Debian server, or I may not do admin work there.'}", bad=True)
        return None
    return "has" in out.split(), re.findall(r"(?m)^db (.+)$", out)


def one_users_line(db, names):
    """The SQL of some database users, with their rights."""
    line = dbsafe.users_line(db)
    if db.kind == "mysql":
        return line.replace("WHERE User NOT IN", f"WHERE User IN ({', '.join(map(lit, names))}) AND User NOT IN", 1)
    return line + " | grep -E " + q("ROLE \"?(" + "|".join(map(re.escape, names)) + ")\"?( |;|$)|^GRANT ")


@action("db.tofar")
@guided("Copy or move a database to another server", "Which database", "Which server", "Name there", "Its users")
def to_far(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    name = databases.database(ui, w, db, said.get("database") or target)
    s = servers.pick(ui, w, said.get("to") or next((x["name"] for x in servers.load() if re.search(rf"\b{re.escape(x['name'])}\b", getattr(ui, "typed", ""))), None), name="Which server", one=True)
    got = ready_there(ui, s, db)
    if not got:
        return
    has, taken = got
    new = w.ask("Name there", f"What shall it be called on {s['name']}?", name, check=lambda t: is_database(t) or (f"{s['name']} has a database {t} already. I don't touch it." if t in taken else None))
    folk = [u for u, _, what in databases.users(ui, db) if name in re.sub(r" \(reading\)", "", what).split()]
    along = w.pick("Its users", [(True, f"Copy them too, with password and rights: {', '.join(folk)}"), (False, "No, only the database")]) if folk else False
    package = "mariadb-server" if db.kind == "mysql" else "postgresql"
    make = f"echo {q('CREATE DATABASE ' + db.ident(new) + (' CHARACTER SET utf8mb4' if db.kind == 'mysql' else '') + ';')} | " + " ".join(map(q, db.cmd()))
    plan = [] if has else [Run(servers.far(s, f"export DEBIAN_FRONTEND=noninteractive; apt-get update -q; apt-get install -y {package}"), show=f"(on {s['name']}) apt-get install {package}", timeout=1800)]
    drop = f"echo {q('DROP DATABASE ' + db.ident(new) + ';')} | " + " ".join(map(q, db.cmd()))
    if along:
        into = "cd / && runuser -u postgres -- psql -X -q -d postgres 2>&1 | grep -v 'already exists'; true" if db.kind == "postgres" else f"{db.client} --force 2>&1 | grep -v \"doesn't exist\"; true"
        users = Run(f"set -o pipefail; ({one_users_line(db, folk)}) | " + servers.far(s, into), show=f"(on {s['name']}) make the users {', '.join(folk)}", timeout=300)
    plan.append(Run(servers.far(s, make), undo=servers.far(s, drop), show=f"(on {s['name']}) CREATE DATABASE {new}"))
    plan += [users] if along and db.kind == "postgres" else []                # PostgreSQL: the owners must be there before the tables
    plan.append(Run(f"set -o pipefail; ({db.dump_line(name)}) | gzip -1 | " + servers.far(s, f"gunzip | ({db.load_line(new)}) >/dev/null"), show=f"copy {name} to {s['name']}", timeout=36000))
    plan += [users] if along and db.kind == "mysql" else []
    if not carry_out(ui, f"Copy {name} to {s['name']}?", plan, f"{name} is on {s['name']} now.", [f"{name} here stays as it is, so nothing is lost when something is wrong there.", "Stop the programs that write into it before, or what they change meanwhile is missing there."]):
        return
    from . import dblook
    ui.say("Comparing both...")
    a = look(ui, "sh", "-c", dblook.fingerprint(db, name), root=True, timeout=3600)[1]
    b = servers.on(s, dblook.fingerprint(db, new), True, 3600)[1]
    dblook.compare(ui, f"{name} here and on {s['name']}", a, b, "this server", s["name"])
    ui.say(f"Next, let your programs use it there: type change the database address of the website. When everything works, type: delete the database {name}")


@action("db.tablefar")
@guided("Copy a table from another server", "Which server", "Which database there", "Which table", "Into which database")
def table_from_far(ui, w, target=None, **said):
    db = engine(ui, w)
    s = servers.pick(ui, w, said.get("server"), name="Which server", one=True)
    got = ready_there(ui, s, db)
    if not got:
        return
    there_ = w.pick("Which database there", [d for d in got[1] if d.lower() not in databases.SYSTEM], given=said.get("database"), empty=f"{s['name']} has no databases of {db.name}.")
    ask_ = f"{db.client} -N -B -e \"SELECT table_name FROM information_schema.tables WHERE table_schema = '{there_}' AND table_type = 'BASE TABLE'\"" if db.kind == "mysql" else f"cd / && runuser -u postgres -- psql -XAt -d {q(there_)} -c \"SELECT relname FROM pg_stat_user_tables ORDER BY 1\""
    names = [ln for ln in servers.on(s, ask_, True, 40)[1].splitlines() if ln.strip()]
    name = w.pick("Which table", names, given=said.get("table") or target, empty="There are no tables in it.")
    into = databases.database(ui, w, db, name="Into which database", first=there_)
    if name in [r[0] for r in databases.tables_of(ui, db, into)]:
        ui.say(f"{into} has a table {name} already. j++ doesn't write over it. Inside {into} you can rename it first: ALTER TABLE {name} RENAME TO {name}_old;", bad=True)
        return
    line = f"{'mariadb-dump' if db.kind == 'mysql' else 'cd / && runuser -u postgres -- pg_dump --no-owner --no-acl -t ' + q(db.ident(name))} " + (f"--single-transaction {q(there_)} {q(name)}" if db.kind == "mysql" else q(there_))
    carry_out(ui, f"Copy the table {name} from {s['name']} into {into}?", [Run(f"set -o pipefail; {servers.far(s, line + ' | gzip -1')} | gunzip | ({db.load_line(into)}) >/dev/null", undo=databases.in_shell(db, f"DROP TABLE {db.ident(name)};", into), show=f"copy {there_}.{name} from {s['name']} into {into}", timeout=36000)],
              f"{into} has the table {name} now.", [f"It is new in {into}. The other tables stay as they are, and {s['name']} is only read."])


@action("db.tords")
@guided("Move a database into the cloud", "Which database", "Address", "User", "Password", "Name there")
def to_cloud(ui, w, target=None, **said):
    """Into a database that a cloud runs: Amazon RDS, Azure, Google Cloud SQL, DigitalOcean."""
    db = engine(ui, w, database=said.get("database") or target, service=said.get("server"))
    name = databases.database(ui, w, db, said.get("database") or target)
    text = w.ask("Address", "The address of the database in the cloud, like shop.abc123.eu-central-1.rds.amazonaws.com. Make it there first, of the same kind and version, and let this server in:", given=said.get("host"), check=lambda t: is_host(t.split(":")[0]) or (is_port(t.split(":")[1]) if ":" in t else None))
    host, _, port = text.partition(":")
    port = port or ("3306" if db.kind == "mysql" else "5432")
    user = w.ask("User", "The administrator that you chose there:", "admin" if db.kind == "mysql" else "postgres", check=lambda t: None if re.fullmatch(r"[\w.@-]+", t) else "Letters and numbers only.")
    word = w.ask("Password", f"The password of {user} there:", secret=True)
    new = w.ask("Name there", "What shall it be called there?", name, check=is_database)
    if db.kind == "mysql":
        client = f"MYSQL_PWD=\"$w\" {db.client} --connect-timeout=15 -h {host} -P {port} -u {user} --ssl"
        test, make = f"{client} -N -B -e 'SELECT 1'", f"{client} -e {q('CREATE DATABASE IF NOT EXISTS ' + db.ident(new) + ' CHARACTER SET utf8mb4')}"
        # who may log in there differs, so views and procedures belong to the administrator there
        load = f"({db.dump_line(name)}) | sed -E 's/DEFINER=`[^`]*`@`[^`]*`//g; /^\\/\\*M?!999999/d' | {client} {q(new)}"
    else:
        client = f"PGPASSWORD=\"$w\" PGSSLMODE=require PGCONNECT_TIMEOUT=15 psql -X -q -v ON_ERROR_STOP=1 -h {host} -p {port} -U {user}"
        test, make = f"{client} -d postgres -Atc 'SELECT 1'", f"{client} -d postgres -Atc \"SELECT 1 FROM pg_database WHERE datname = '{new}'\" | grep -q 1 || {client} -d postgres -c {q('CREATE DATABASE ' + db.ident(new))}"
        load = f"(cd / && runuser -u postgres -- pg_dump --no-owner --no-acl {q(name)}) | {client} -d {q(new)} >/dev/null"
    note = lambda out: "The cloud doesn't answer. Is this server let in there (security group, firewall, public access)?" if re.search(r"(?i)timed? ?out|can't connect|could not connect|no route", out) else "User or password is wrong." if re.search(r"(?i)access denied|password authentication", out) else None  # noqa: E731
    plan = [Run(f"read -r w; {test}", data=word + "\n", show=f"does {host} answer?", explain=note, timeout=40), Run(f"read -r w; {make}", data=word + "\n", show=f"CREATE DATABASE {new}   (there)", explain=note), Run(f"set -o pipefail; read -r w; {load}", data=word + "\n", show=f"copy {name} to {host}", timeout=36000)]
    if carry_out(ui, f"Copy {name} into the cloud?", plan, f"{name} is in the cloud, as {new} at {host}.", [f"{name} here stays as it is.", "The way there is encrypted.", "Database users don't go along: make them there."], undoable=False):
        ui.page("What comes next", f"Address:   {host}\nPort:      {port}\nDatabase:  {new}\n\n1. Make a user there for your program, with only the rights it needs.\n2. Let your programs use it: type change the database address of the website\n3. When everything works for some days, type: delete the database {name}")


# ---------- programs learn the new address ----------

PLACES = r"wp-config\.php|\.env|\.env\.\w+|configuration\.php|settings\.php|local\.xml|env\.php|config\.php|config\.inc\.php|database\.ya?ml|settings\.py|parameters\.ya?ml|docker-compose\.ya?ml|compose\.ya?ml|application\.(?:properties|ya?ml)|appsettings\.json|LocalSettings\.php|parameters\.php"
HOSTS = [r"(define\(\s*['\"]DB_HOST['\"]\s*,\s*['\"])([^'\"]+)(['\"])", r"(?m)(^\s*(?:export\s+)?(?:DB|DATABASE|MYSQL|MARIADB|POSTGRES|PG|PGSQL|WORDPRESS_DB)_?HOST(?:NAME)?\s*[=:]\s*['\"]?)([^\s'\"#]+)(['\"]?)", r"((?:mysql2?|mariadb|postgres(?:ql)?|pgsql|jdbc:\w+)(?:\+\w+)?://(?:[^@/\s'\"]+@)?)([\w.-]+)((?::\d+)?/)",
         r"((?:mysql|pgsql):host=)([\w.-]+)()", r"(['\"](?:db_?)?(?:host|hostname|dbhost|db_host|servername)['\"]\s*(?:=>|:)\s*['\"])([^'\"]+)(['\"])", r"(public \$host\s*=\s*['\"])([^'\"]+)(['\"])", r"(?m)(^\s*(?:host|db_host|dbserver)\s*[:=]\s*['\"]?)([\w.-]+)(['\"]?\s*$)", r"(\$wgDBserver\s*=\s*['\"])([^'\"]+)(['\"])", r"(\$(?:db_?host|cfg\['Servers'\]\[\$i\]\['host'\])\s*=\s*['\"])([^'\"]+)(['\"])"]


@action("db.appaddress")
@guided("Change the database address in programs", "The new address", "Which programs")
def app_address(ui, w, target=None, **said):
    """Finds the settings files of websites and programs that name a database server, and changes the address there."""
    ok, out = look(ui, "sh", "-c", f"find /var/www /srv /opt /home /etc/wordpress -xdev -type f -size -200k -regextype posix-extended -regex '.*/({PLACES.replace('(?:', '(').replace(chr(92) + 'w', '[a-zA-Z0-9_]')})' -not -path '*/node_modules/*' -not -path '*/vendor/*' -not -path '*/.git/*' 2>/dev/null | head -400", root=True, timeout=60)
    found = {}
    for path in out.splitlines():
        text = read(ui, path) or ""
        for p in HOSTS:
            for m in re.finditer(p, text):
                if not re.search(r"(?i)smtp|mail|redis|cache", text[max(0, m.start() - 60):m.start(2)].split("\n")[-1]):
                    found.setdefault(path, [text, set()])[1].add(m.group(2))
    if not found:
        ui.say("I found no settings of a website or program that names a database server.")
        return
    new = w.ask("The new address", "Name or address of the server where the database is now, like 10.0.0.5:", given=said.get("ip") or said.get("host") or target, check=lambda t: is_host(t.split(":")[0]))
    rows = [(p, ", ".join(sorted(h))) for p, (_, h) in found.items()]
    which = w.pick("Which programs", ([("", f"All {len(rows)} of them")] if len(rows) > 1 else []) + list(zip([p for p, _ in rows], lines_of([(p, f"uses {h}") for p, h in rows]))))
    plan = []
    for path in [which] if which else list(found):
        text = found[path][0]
        for p in HOSTS:
            text = re.sub(p, lambda m: m.group() if re.search(r"(?i)smtp|mail|redis|cache", m.string[max(0, m.start() - 60):m.start(2)].split("\n")[-1]) else m.group(1) + new + m.group(3), text)
        if text != found[path][0]:
            plan.append(Put(path, text, secret=False))
    if not plan:
        ui.say(f"They use {new} already.")
        return
    carry_out(ui, f"Let {system.many(len(plan), 'program')} use the database at {new}?", plan, f"{system.many(len(plan), 'settings file')} {'says' if len(plan) == 1 else 'say'} {new} now.", ["Only the address changes. Name, user and password of the database stay.", "The database there must let this server in: type remote database access on that server.", "Programs that run all the time must be restarted to see it."])


# ---------- database users from a list ----------

@action("dbuser.many")
@guided("Add many database users from a list", "File", "Which database", "What may they do")
def many_users(ui, w, target=None, **said):
    path = os.path.expanduser(w.ask("File", "A text file with one user in each line. Like: berta   or with more: berta,password,database,read", given=said.get("path") or target, check=there))
    db = engine(ui, w)
    text = read(ui, path) or ""
    taken, names = {u for u, _, _ in databases.users(ui, db)}, [n for n, _, _ in databases.databases(ui, db)]
    rows, wrong = [], []
    for n, ln in enumerate(text.splitlines(), 1):
        p = [x.strip().strip('"') for x in re.split(r"[,;\t]", ln)] if ln.strip() and not ln.lstrip().startswith("#") else []
        if not p or p[0].lower() in ("name", "user", "username"):
            continue
        name, word, on, what = (p + ["", "", ""])[:4]
        why = is_database(name) or (f"{name} is already there." if name in taken | {r[0] for r in rows} else None) or (f"there is no database {on}" if on and on not in names else None)
        if why:
            wrong.append(f"line {n}: {why}")
        else:
            rows.append([name, word, on, "read" if re.match(r"(?i)read", what) else "all" if what else ""])
    if not rows:
        ui.say("No line of that file is a new user. " + "; ".join(wrong[:3]), bad=True)
        return
    base = w.pick("Which database", [(n, n) for n in names] + [("", "None yet")], given=said.get("database")) if any(not r[2] for r in rows) else ""
    may = w.pick("What may they do", [("all", "Everything in it"), ("read", "Only read")]) if any(not r[3] for r in rows) and (base or any(r[2] for r in rows)) else "all"
    plan, shown = [], []
    for name, word, on, what in rows:
        word = word or strong_password()
        plan += databases.user_steps(ui, db, name, word) + (databases.give_steps(db, name, on or base, what or may) if on or base else [])
        shown.append((name, word, on or base or "-", "read" if (what or may) == "read" else "everything"))
    if carry_out(ui, f"Add {system.many(len(rows), 'database user')}?", plan, f"{system.many(len(rows), 'database user')} {'is' if len(rows) == 1 else 'are'} there.", [f"{', '.join(r[0] for r in rows[:20])}.", *([f"Left out: {'; '.join(wrong[:5])}"] if wrong else [])]):
        ui.page("The new users", table(shown, ["User", "Password", "Database", "May"]) + "\n\nWrite the passwords down now. j++ doesn't keep them.")


# ---------- saved questions ----------

def saved_questions():
    try:
        with open(QUERIES) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def keep_questions(ui, rows, title, done, plan=(), ask_=False):
    return carry_out(ui, title, [Put(QUERIES, json.dumps(rows, indent=2) + "\n", "644"), *plan], done, ask=ask_)


def only_reads(text):
    from . import dbopen
    one = dbopen.statements(text)
    return None if len(one) == 1 and re.match(r"(?i)\s*(select|with|show|table|values|explain|describe)\b", text) and not re.search(r"(?i)\binto\s+(outfile|dumpfile)\b", text) else "One question that only reads, like: SELECT * FROM orders WHERE ..."


@action("dbquery.save")
@guided("Save a question", "Which database", "Question", "Name")
def save_question(ui, w, target=None, **said):
    db = engine(ui, w, database=said.get("database"), service=said.get("server"))
    name = databases.database(ui, w, db, said.get("database"))
    text = w.ask("Question", "The question in SQL, like SELECT * FROM orders WHERE created > NOW() - INTERVAL 1 DAY", given=said.get("sql"), check=only_reads)
    rows = saved_questions()
    label = w.ask("Name", "A name to find it again, like new-orders:", given=said.get("name"), check=lambda t: is_name(t) or (f"There is one called {t} already." if any(r["name"] == t for r in rows) else None))
    keep_questions(ui, rows + [{"name": label, "server": db.service, "database": name, "sql": text.strip().rstrip(";")}], "Save the question", f"It is saved. Type: run my saved question {label}")


def pick_question(ui, w, given=None):
    rows = saved_questions()
    typed = getattr(ui, "typed", "").lower()
    given = given or next((r["name"] for r in rows if re.search(rf"\b{re.escape(r['name'].lower())}\b", typed)), None)
    n = w.pick("Which question", list(zip([r["name"] for r in rows], lines_of([(r["name"], r["database"], r["sql"][:90]) for r in rows]))), given=given, empty="No question is saved yet. Type: save a question")
    return next(r for r in rows if r["name"] == n)


@action("dbquery.run")
@guided("Run a saved question", "Which question")
def run_question(ui, w, target=None, **said):
    r = pick_question(ui, w, target or said.get("name"))
    db = engine(ui, w, service=r["server"])
    ui.say("Asking...")
    heads, rows = all_rows(ui, db, r["database"], r["sql"])
    ui.page(f"{r['name']}: {system.many(len(rows), 'row')}", (table([["" if c is None else c for c in x] for x in rows[:2000]], heads) or "No rows.") + f"\n\n{r['sql']}")


@action("dbquery.remove")
@guided("Forget a saved question", "Which question")
def remove_question(ui, w, target=None, **said):
    r = pick_question(ui, w, target or said.get("name"))
    unit = f"jpp-job-mail-{r['name']}"
    plan = [Run(f"systemctl disable -q --now {unit}.timer; rm -f {UNITS}/{unit}.timer {UNITS}/{unit}.service {jobs.HOME}/mail-{r['name']}.sh; systemctl daemon-reload", show="and its mail stops")] if os.path.exists(f"{UNITS}/{unit}.timer") else []
    keep_questions(ui, [x for x in saved_questions() if x["name"] != r["name"]], f"Forget the question {r['name']}?", f"{r['name']} is forgotten.", plan, ask_=True)


@action("dbquery.mail")
@guided("Get the answer of a question by mail", "Which question", "To", "How often", "Time", "How")
def mail_question(ui, w, target=None, **said):
    from . import watch
    rows = saved_questions()
    if not rows:
        ui.say("Save the question first: type save a question. Then this can send its answer.")
        return
    r = pick_question(ui, w, target or said.get("name"))
    s = watch.settings() or {}
    to = w.ask("To", "To which mail address?", s.get("mail", ""), given=said.get("email"), check=is_email)
    when = jobs.ask_when(w, "day" if re.search(r"every (morning|day|night)", getattr(ui, "typed", "").lower()) else None, at="07:00")
    how = w.pick("How", [("text", "In the mail itself"), ("csv", "As a CSV file"), ("xlsx", "As an Excel file")])
    if not system.have("sendmail"):
        ui.say("This server can't send mail yet. Type: set up mail", bad=True)
        return
    dbsafe.by_itself(ui, f"mail-{r['name']}", f"Send {r['name']} to {to}, {when.words}?", f"{SELF} --mail-question {q(r['name'])} {q(to)} {how}", when, f"{to} gets the answer of {r['name']} {when.words}.", [f"    {r['sql'][:200]}"])


def mail_background(argv):
    """j++ --mail-question NAME TO HOW. Returns the exit code."""
    from .dblook import Quiet
    from .websites import send_mail
    name, to, how = argv[:3]
    r = next((x for x in saved_questions() if x["name"] == name), None)
    db = next((e for e in databases.engines() if r and e.service == r["server"]), None)
    if not r or not db:
        print(f"The question {name} is gone.")
        return 1
    ui = Quiet()
    try:
        heads, rows = all_rows(ui, db, r["database"], r["sql"])
        text = f"{system.many(len(rows), 'row')}\n\n" + (str(table([["" if c is None else c for c in x] for x in rows[:500]], heads)) if how == "text" else "The answer is in the file.")
        files = [] if how == "text" else [(f"{name}-{time.strftime('%Y%m%d')}.{how}", as_csv(heads, rows) if how == "csv" else as_excel(heads, rows, name))]
    except databases.Stop:
        text, files = f"It didn't work.\n\n{ui.last_output}", []
    ok, why = send_mail(to, f"{name} ({r['database']}), {time.strftime('%d %b %Y')}", text, *([files] if files else []))
    print(why or "sent")
    return 0 if ok else 1


# ---------- a report every day ----------

def report_text():
    """What happened on this server in the last day, in plain words."""
    from . import backup, dblook, watch
    ui, now, out = dblook.Quiet(), time.time(), []
    with open("/proc/uptime") as f:
        up = float(f.read().split()[0])
    bad = system.failed_services()
    out.append(("The server", f"runs for {dblook.span(up)}. Disk {system.disk_percent('/')}%, memory {system.memory_percent()}% full."))
    out.append(("Services", "all work." if not bad else "FAILED: " + ", ".join(bad)))
    for s in backup.sets():
        st = backup.status(s["name"])
        out.append((f"Backup {s['name']}", "never ran yet." if not st else (f"{time.strftime('%d %b %H:%M', time.localtime(st['time']))}, {st['message'][:160]}" if st["ok"] else f"FAILED: {st['message'][:200]}")))
    for db in databases.engines():
        if system.is_active(db.service) != "active":
            out.append((db.name, "is STOPPED."))
            continue
        try:
            sizes = databases.databases(ui, db)
            seen = [r for r in dblook.measured(db.service) if r["time"] > now - 90000]
            before = next((r["sizes"] for r in seen if r.get("sizes")), {})
            grew = sum(s for _, s, _ in sizes) - sum(before.get(n, s) for n, s, _ in sizes)
            rates = [x for x in (dblook.rate(a, b) for a, b in zip(seen, seen[1:])) if x is not None]
            text = f"{system.many(len(sizes), 'database')}, {system.gigabytes(sum(s for _, s, _ in sizes))}" + (f", {'+' if grew >= 0 else '-'}{system.gigabytes(abs(grew))} since yesterday" if before else "") + "."
            if rates:
                text += f" {sum(rates) / len(rates):.1f} questions per second, most {max(rates):.1f}. At most {max(r.get('connected') or 0 for r in seen):.0f} connections."
            if db.kind == "mysql" and len(seen) > 1 and (seen[-1].get("slow") or 0) >= (seen[0].get("slow") or 0):
                text += f" {seen[-1]['slow'] - seen[0]['slow']:.0f} slow questions."
            text += "".join(f" The live copy {k.split(' ', 1)[1]}: {t[0]}" for k, t in dblook.copy_troubles(ui, db, 60).items())
            out.append((db.name, text))
        except (databases.Stop, ValueError, IndexError, subprocess.TimeoutExpired):
            out.append((db.name, f"doesn't answer: {ui.last_output[-160:]}"))
    past = [r for r in watch.lines(watch.PAST) if r["time"] > now - 86400]
    out.append(("Alerts", "none in the last day." if not past else ""))
    text = "\n".join(f"{a}: {b}" for a, b in out)
    return text + "".join(f"\n  {time.strftime('%H:%M', time.localtime(r['time']))} {r['text']}" for r in past)


@action("report.daily")
@guided("A report every day", "How often", "Time")
def daily(ui, w, target=None, **said):
    from . import watch
    if os.path.exists(f"{UNITS}/jpp-job-report.timer"):
        i = ui.choose("The daily report", ["Show it now", "Send it now", "Stop sending it"])
        if i == 0:
            ui.page("The report", report_text())
        elif i == 1:
            carry_out(ui, "Send the report", [Run(f"{SELF} --daily-report", timeout=120)], "The report is on its way.", undoable=False)
        elif i == 2:
            carry_out(ui, "Stop the daily report?", [Run("systemctl disable -q --now jpp-job-report.timer", undo="systemctl enable -q --now jpp-job-report.timer"), *[Run(f"mv {UNITS}/jpp-job-report.{x} /etc/jpp/", undo=f"mv /etc/jpp/jpp-job-report.{x} {UNITS}/") for x in ("timer", "service")], jobs.RELOAD], "The report isn't sent any more.")
        return
    watch.need_setup(ui)
    when = jobs.ask_when(w, "week" if "week" in getattr(ui, "typed", "").lower() else "day", at="07:00")
    from .dblook import measure_steps
    if databases.engines() and not os.path.exists(f"{UNITS}/jpp-dbmeasure.timer"):
        ui.ready()
        if carry_out(ui, "Write down how busy the databases are", measure_steps(), "The numbers are written down.") is False:
            return
    dbsafe.by_itself(ui, "report", f"Send a report {when.words}?", f"{SELF} --daily-report", when, f"The report comes {when.words}, to where the alerts go.", ["The server, its services, backups, databases, their growth and the alerts of the day, in a few lines."])


def daily_background(argv):
    from . import watch
    s = watch.settings()
    if not s:
        print("Alerts aren't set up, so nobody can get the report.")
        return 1
    host = os.uname().nodename
    ok, why = watch.send(s, f"{host}: report of {time.strftime('%d %b %Y')}", report_text())
    print(why or "sent")
    return 0 if ok else 1


@action("db.queries")
def question_list(ui, target=None):
    rows = saved_questions()
    ui.page("Saved questions", table([(r["name"], r["database"], r["sql"][:140], "by mail" if os.path.exists(f"{UNITS}/jpp-job-mail-{r['name']}.timer") else "") for r in rows], ["Name", "Database", "Question", ""], of=[Thing("dbquestion", r["name"]) for r in rows]) or "No question is saved yet. Type: save a question")

