"""Questions in SQL, or in words like it, about the server (query.py, tables.py), and SQL in an opened database."""
import re
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import QuietApp
from jpp import databases, menus, query, spec, tables
from jpp.steps import ACTIONS, Stop
from jpp.things import Thing

NOW = time.time()
DAY = 86400
FAKE = {
    "people": [({"name": "anita", "full_name": "Anita B", "admin": "yes", "last_login": NOW - 3600, "shell": "/bin/bash", "password": "set"}, Thing("person", "anita")),
               ({"name": "ben", "full_name": "Ben C", "admin": "no", "last_login": NOW - 40 * DAY, "shell": "/bin/sh", "password": "locked"}, Thing("person", "ben")),
               ({"name": "carla", "full_name": "", "admin": "no", "last_login": None, "shell": "/bin/bash", "password": "set"}, Thing("person", "carla"))],
    "logins": [({"time": NOW - 3600, "person": "anita", "address": "10.0.0.5", "how": "ssh", "worked": "yes"}, None), ({"time": NOW - 7200, "person": "anita", "address": "10.0.0.6", "how": "ssh", "worked": "no"}, None),
               ({"time": NOW - 40 * DAY, "person": "ben", "address": "10.0.0.7", "how": "ssh", "worked": "yes"}, None)],
    "processes": [({"name": n, "memory": m * 10 ** 6, "cpu": c, "person": "root", "number": i}, Thing("process", str(i))) for i, (n, m, c) in enumerate((("mariadbd", 900, 3.5), ("nginx", 40, 0.1), ("java", 1500, 88)), 1)],
    "services": [({"name": n, "state": s, "at_start": b, "description": d}, Thing("service", n)) for n, s, b, d in (("ssh", "running", "yes", "Remote login"), ("web", "failed", "yes", "Shop"), ("old", "stopped", "no", "Not used"))],
}


class Asks(unittest.TestCase):
    def setUp(self):
        self.filled = []
        for name, rows in FAKE.items():
            def fill(ui, q, notes, want, name=name, rows=rows):
                self.filled.append((name, want))
                return rows
            p = mock.patch.object(tables.TABLES[name], "fill", fill)
            p.start()
            self.addCleanup(p.stop)

    def names(self, line):
        """The first column of the answer."""
        self.assertTrue(query.is_query(line), line)
        q = query.read(line)
        rows = {n: t.load(None, q, [])[0] for n, t in q.tables.items()}
        return [v[0] for v, _ in query.answer(q, rows)]

    def test_what_comes_out(self):
        for line, there in {
            "select name from people": ["anita", "ben", "carla"],
            "SELECT name FROM people WHERE admin = 'yes';": ["anita"],
            "people where admin": ["anita"],
            "people where not admin": ["ben", "carla"],
            "slect nme frm peple wher admn = yes": ["anita"],
            "select name people": ["anita", "ben", "carla"],
            "people where last login is never": ["carla"],
            "people where last_login is not empty": ["anita", "ben"],
            "people where last_login is null or shell like '%sh' and name = ben": ["ben", "carla"],
            "people where last_login older than 30 days": ["ben"],
            "people where last_login in the last 2 days": ["anita"],
            "people where name in (ben, carla)": ["ben", "carla"],
            "people where name not in ('ben', 'carla')": ["anita"],
            "people where name = BEN": ["ben"],
            "people where name is ben or carla": ["ben", "carla"],
            "people where name like a": ["anita", "carla"],
            "people where name like 'a%'": ["anita"],
            "people where name = *a": ["anita", "carla"],
            "people where name starts with be": ["ben"],
            "people where name ends with a and shell contains bash": ["anita", "carla"],
            "people where (admin = yes or name = ben) and not name = anita": ["ben"],
            "select name from people where name in (select person from logins where worked = no)": ["anita"],
            "select name from people where last_login = (select min(last_login) from people)": ["ben"],
            "select p.name, l.address from people p join logins l on p.name = l.person where l.worked = no": ["anita"],
            "select people.name from people left join logins on people.name = logins.person where logins.person is null": ["carla"],
            "select name from people where exists_not = 1": None,
            "SELECT * FROM processes WHERE memory > 500": ["mariadbd", "java"],
            "processes where memory over 500 MB order by memory desc": ["java", "mariadbd"],
            "processes where memory > 1 gb": ["java"],
            "processes where memory between 30 mb and 1 gb": ["mariadbd", "nginx"],
            "processes where memory > 30 mb and < 1000 mb": ["mariadbd", "nginx"],
            "processes where cpu above 50%": ["java"],
            "top 2 processes order by memory": ["java", "mariadbd"],
            "select name from processes order by cpu biggest first limit 1": ["java"],
            "select name from processes order by memory limit 1 offset 1": ["mariadbd"],
            "services where state is failed or stopped": ["web", "old"],
            "services where state is not running": ["web", "old"],
            "services where state != running and at start": ["web"],
            "select count(*) from services": [3],
            "select sum(memory) from processes": [2440 * 10 ** 6],
            "select person, count(*) as n from logins group by person having n > 1": ["anita"],
            "select distinct person from logins order by person": ["anita", "ben"],
            "select name from people union select name from services order by name": ["anita", "ben", "carla", "old", "ssh", "web"],
            "select upper(name) from people limit 1": ["ANITA"],
            "select ‘name’ from people where name = “ben”": ["ben"],
        }.items():
            with self.subTest(line):
                if there is None:
                    self.assertRaises(query.Wrong, query.read, line)
                else:
                    self.assertEqual(self.names(line), there)

    def test_a_value_is_never_changed(self):
        """Only the words, the tables and the columns are corrected. "bne" stays "bne"."""
        q = query.read("select nme from peple where name = bne")
        self.assertEqual((q.shown, q.fixed), ("select name from people where name = bne", [("peple", "people"), ("nme", "name")]))
        self.assertEqual(self.names("people where name = anitta"), [])
        self.assertIn("'where name = ben'", query.read("people where full_name = 'where name = ben'").sql)

    def test_what_was_understood_can_be_typed_again(self):
        for line in ("people where last login is never", "files from '/srv/my files' where size over 3", "people where last_login older than 30 days", "people where name = *a", "processes where memory > 30 mb and < 40 gb",
                     "services where state is failed or stopped", "people where not admin", "top 3 processes order by memory", "people where name starts with be", "select upper(name) from people limit 3",
                     "select person, count(*) as n from logins group by person having n > 1 order by n desc", "select p.name from people p join logins l on p.name = l.person", "logs where text contains 'failed password'"):
            q = query.read(line)
            again = query.read(q.shown)
            tidy = [re.sub(r"\d{10}\.\d+", "T", x.sql).replace(" ", "") for x in (q, again)]
            self.assertEqual((tidy[0], q.shown, q.folder), (tidy[1], again.shown, again.folder), line)
            self.assertTrue(query.is_query(q.shown), q.shown)

    def test_no_columns_typed(self):
        self.assertEqual(query.read("processes wher memry over 40 order by memory desc").shown, "processes where memory > 40 MB order by memory desc")
        self.assertEqual(query.read("files from /var/log where size over 1 gb").shown, "files from /var/log where size > 1 gb")
        self.assertEqual(query.read("select people").shown, "select name, full_name, admin, last_login from people")

    def test_wrong_ones_say_why(self):
        for line, why in {"select name from people where": "missing at the end", "select foo from people": "has no \"foo\"", "select * from customers": "no table \"customers\"", "files where size > lots": "no size",
                          "people where last_login > soon": "no time", "people where admin = maybe": "yes or no", "select name from people where (admin = yes": "missing", "processes where cpu > x": "is a number",
                          "select name from people where name = 'ben": "quote", "select name from people; select name from groups": "One question", "select name from people limit many": "limit 10",
                          "select name from people where name between 1": "two values", "select name from people order by": "comes a column", "select count(name from people": ")"}.items():
            with self.subTest(line), self.assertRaises(query.Wrong) as e:
                query.read(line)
            self.assertIn(why, str(e.exception), line)

    def test_nothing_else_is_taken_for_a_question(self):
        fill = {"name": "anita", "path": "/var/log", "text": "error", "port": "443"}
        said = [p if isinstance(p, str) else p[0] for p in spec.PHRASES] + [job["label"] for _, _, job in spec.every()]
        for p in said:
            line = re.sub(r"\{(\w+)\}", lambda m: fill.get(m.group(1), "shop"), str(p))
            self.assertFalse(query.is_query(line), line)
        for line in ("logs from nginx", "restore files from backup", "drop table customers", "show tables", "where is nginx", "files in /var/log", "people who never logged in", "delete from trash", "delete user anita",
                     "remove anita from sudo", "update packages", "update all", "find files where i can write", "sites where", "select a database", "sort by size", "cat /etc/passwd | grep where", "programs from anita",
                     "mysql -e 'select 1'", "ls", "", "select", "order by size", "get a file from another server", "what is using the most memory"):
            self.assertFalse(query.is_query(line), line)

    def test_it_only_reads(self):
        """SQLite itself refuses everything but reading, whatever comes through."""
        q = query.read("select name from people")
        rows = {"people": [{"name": "anita"}]}
        for bad in ("DELETE FROM people", "DROP TABLE people", "ATTACH '/tmp/jpp-x.db' AS x", "PRAGMA writable_schema = 1", "SELECT load_extension('x')", "SELECT readfile('/etc/passwd')", "SELECT randomblob(9)", "INSERT INTO people (name) VALUES ('x')"):
            q.sql = bad
            self.assertRaises(query.Wrong, query.answer, q, rows)
        self.assertFalse(Path("/tmp/jpp-x.db").exists())

    def test_an_endless_one_stops(self):
        rows = {"logins": [{"person": str(n)} for n in range(3000)]}
        with mock.patch.object(query, "TOO_LONG", 0.3), self.assertRaises(query.Wrong) as e:
            query.answer(query.read("select count(*) from logins a, logins b, logins c"), rows)
        self.assertIn("stopped", str(e.exception))

    def test_only_what_is_needed_is_looked_up(self):
        """Questions that need the admin password are asked only when their column is."""
        self.names("select name from people where admin = yes")
        self.assertEqual(self.filled, [("people", {"name", "admin"})])

    # ---------- on the screen ----------
    def ask(self, line, *answers):
        a = QuietApp(answers)
        shown, choose = [], a.choose

        def see(title, items, hint="", status="health", heads=None, start=0, things=None, toggle=None):
            shown.append((items, hint, status, heads, things, a.running))
            return choose(title, items)
        a.choose = see
        a.folder = "/"
        a.ask_server(line)
        return a, shown

    def test_the_list(self):
        a, shown = self.ask("slect name, admin from peple")
        items, hint, status, heads, things, running = shown[0]
        self.assertEqual([t.split() for t in items], [["anita", "yes"], ["ben", "no"], ["carla", "no"]])
        self.assertEqual((hint, [t.name for t in things], heads[0].split(), running), ("select name, admin from people", ["anita", "ben", "carla"], ["Name", "Admin"], "users.list"))
        self.assertIn('I read "slect" as "select"', status[0][0])
        self.assertIn("3 lines", status[0][0])
        self.assertEqual(a.said, [])

    def test_a_line_opens(self):
        opened = []
        with mock.patch.dict(ACTIONS, {"users.details": lambda ui, target=None, **said: opened.append(target)}):
            self.ask("people where name = ben", 0)
        self.assertEqual(opened, ["ben"])
        a, _ = self.ask("select person, count(*) from logins group by person", 0)          # no single thing: its values
        self.assertIn("anita", a.pages[0][1])

    def test_long_cells(self):
        rows = [["Path", "Size", "Person"], ["/var/log/" + "deep/" * 30 + "system.journal", "8.4 MB", "root"]]
        out = query.fitting(rows, ["path", "size", "person"], 72)
        self.assertTrue(out[1][0].endswith("system.journal"))
        self.assertLessEqual(sum(map(len, out[1])) + 6, 72)
        self.assertEqual(out[1][1:], ["8.4 MB", "root"])

    def test_short_answers(self):
        self.assertIn("count: 3", self.ask("select count(*) from people")[0].said[-1])
        self.assertIn("2.4 GB", self.ask("select sum(memory) from processes")[0].said[-1])
        nothing = self.ask("services where state = broken")[0].said[-1]
        self.assertIn("Nothing fits", nothing)
        self.assertIn("In state there is: failed, running, stopped", nothing)

    def test_changing_words_change_nothing(self):
        done = []
        with mock.patch.dict(ACTIONS, {"users.remove": lambda ui, target=None, **said: done.append(target)}):
            a, shown = self.ask("delete from people where name = ben", 0)
            self.assertIn("Nothing was deleted: this search only reads.", shown[0][2][0][0])
            self.assertEqual((shown[0][0][0], done), ("Remove a person: ben", ["ben"]))
            self.ask("DELETE FROM people", 0)
            self.assertEqual(done, ["ben", None])
            a, shown = self.ask("delete from people where name = nobody", 0)
            self.assertEqual((shown, done), ([], ["ben", None]))
            self.assertIn("nothing to delete", a.said[-1])
            self.ask("delete from people where admin = yes or name = ben")
        for table in tables.TABLES.values():
            for what, line in (("delete", f"DELETE FROM {table.name}"), ("insert", f"insert into {table.name} values (1)"), ("update", f"update {table.name} set x = 1")):
                self.assertTrue(query.is_query(line), line)
                a, shown = self.ask(line)
                self.assertTrue(shown or "only reads" in a.said[-1], line)
                self.assertEqual((a.confirmed, a.pages), ([], []))

    def test_unknown_tables(self):
        with mock.patch.object(databases, "here", lambda: ["x"]):
            for line in ("select * from customers", "DELETE FROM customers;", "select * from tables"):
                _, shown = self.ask(line)
                self.assertEqual(shown[0][0][-1], "Open a database")
        a, _ = self.ask("describe people")
        self.assertIn("last_login", a.pages[0][1])

    def test_the_tables_fit_the_jobs(self):
        said = {}
        for t in tables.TABLES.values():
            self.assertIn(t.home, menus.PLACE, t.name)
            self.assertLessEqual(set(t.usual), set(t.types), t.name)
            self.assertLessEqual({j for js in t.jobs.values() for j in js}, set(spec.JOBS), t.name)
            for word in t.said:
                self.assertNotIn(word, said)
                said[word] = t.name
            self.assertNotIn("select", t.words)

    # ---------- the real server ----------
    def test_files(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "sub", "deep").mkdir(parents=True)
            for name, size in (("a.log", 3_000_000), ("sub/b.log", 200), ("sub/deep/C.TXT", 5_000_000), ("sub/it's.log", 1)):
                Path(d, name).write_bytes(b"x" * size)
            for line, there in {f"files from {d} where size over 2 mb": ["a.log", "C.TXT"], f"select name from {d} where name = *.log": ["a.log", "b.log", "it's.log"], f"select name from files where folder = '{d}/sub' and kind = file": [],
                                f"files from {d} where ending = txt": ["C.TXT"], f"files from '{d}/sub' where name contains \"it's\"": ["it's.log"], f"files in {d} where kind = folder": ["sub", "deep"], f"files from {d} where changed today": 6}.items():
                q = query.read(line)
                notes = []
                rows, things = q.tables["files"].load(QuietApp(), q, notes)
                found = query.answer(q, {"files": rows})
                names = sorted(Path(str(v[0])).name for v, _ in found)
                if there != []:
                    self.assertEqual(len(names) if isinstance(there, int) else names, there if isinstance(there, int) else sorted(there), line)
                for v, n in found:
                    self.assertTrue(things[n].name.endswith(Path(str(v[0])).name))
            self.assertRaises(query.Wrong, query.folder_of, QuietApp(), query.read(f"files from {d}/nothing where size > 1"))
            with mock.patch.object(tables, "MOST_FILES", 2):
                notes = []
                q = query.read(f"files from {d} where size > 1 b")
                q.tables["files"].load(QuietApp(), q, notes)
                self.assertIn("only the first 2 files", " ".join(notes))


class RealTables(unittest.TestCase):
    def test_every_table_of_this_machine(self):
        """Whatever is missing on it: every table can be filled, and has the columns that it says."""
        a = QuietApp()
        for t in tables.TABLES.values():
            with self.subTest(t.name), mock.patch.object(tables, "MOST_FILES", 500):
                q = query.read(f"select * from {t.name}" + (" from /etc" if t.name == "files" else ""))
                try:
                    rows, things = t.load(a, q, [])
                except Stop:
                    self.assertTrue(a.said, t.name)                  # like: Docker is installed but not running
                    continue
                self.assertEqual(len(rows), len(things))
                for r in rows[:50]:
                    self.assertLessEqual(set(r), set(t.types), t.name)
                query.answer(q, {t.name: rows})


class OpenDatabase(unittest.TestCase):
    """SQL typed while a database is open goes to that database, unchanged."""

    class Db:
        def __init__(self, kind):
            self.kind, self.name, self.service, self.client = kind, {"mysql": "MariaDB", "postgres": "PostgreSQL"}[kind], kind, "client"

        def cmd(self, database=None):
            return ["client", "-N", "-B", database] if self.kind == "mysql" else ["client", "-A", "-t", "-F", "\t", "-d", database]

        dump_line = load_line = empty_line = lambda self, name: f"x {name}"

    def send(self, kind, line, out=""):
        a, sent = QuietApp(), []

        def capture(cmd, root=False, input_text=None, **more):
            sent.append((cmd, input_text))
            return 0, out
        a.capture = capture
        with mock.patch.object(databases, "databases", lambda ui, db: [("shop", 1, 1), ("blog", 1, 1)]), mock.patch("jpp.history.add"):
            databases.typed_sql(a, self.Db(kind), "shop", line)
        return a, sent

    def test_what_is_sql(self):
        for line in ("select * from stock", "SELECT 1", "show tables;", "describe stock", "insert into stock values (1)", "update stock set n = 2 where id = 1", "delete from stock where id = 1", "drop table stock", "create table x (a int)",
                     "create unique index i on x (a)", "alter table x add b int", "truncate stock", "with a as (select 1) select * from a", "explain select 1", "values (1), (2)"):
            self.assertTrue(databases.sql_word(line), line)
        for line in ("show me the tables", "create a table", "create a database", "drop the table stock", "update my server", "delete anita", "insert", "with love", "back", "help", "drop database shop", "create user anita", "select", "sizes of the tables"):
            self.assertFalse(databases.sql_word(line), line)

    def test_reading(self):
        for kind, out in (("mysql", "id\tname\n1\tpen\n2\tink\\nwell\n"), ("postgres", "id\x1fname\x1e1\x1fpen\x1e2\x1fink\nwell\n")):
            a, sent = self.send(kind, "SELECT  id, name FROM stock WHERE name <> 'a;b';", out)
            self.assertEqual(len(sent), 1)
            self.assertIn("SELECT  id, name FROM stock WHERE name <> 'a;b'\n;", sent[0][1])            # every letter as it was typed
            self.assertIn("READ ONLY", sent[0][1])
            self.assertNotIn("-N", sent[0][0])
            self.assertNotIn("-t", sent[0][0])
            self.assertEqual((a.pages[0][0], a.confirmed), ("Answer", []))
            self.assertIn("pen", a.pages[0][1])

    def test_changing_is_asked_after_a_copy(self):
        for kind in ("mysql", "postgres"):
            self.assertEqual(self.send(kind, "update stock set n = 2 where id = 'where'")[0].confirmed[0][2], 1)
            self.assertEqual(self.send(kind, "drop table stock")[0].confirmed[0][2], 2)
            a, sent = self.send(kind, "update stock set n = 2")
            self.assertEqual((len(a.confirmed), a.confirmed[0][2]), (1, 2))
            self.assertEqual(sent[-1][1], "update stock set n = 2\n;")
            self.assertIn("gzip", str(sent[-2][0]))
        a = self.send("mysql", "delete from blog.posts where id = 1")
        self.assertEqual((a[0].confirmed, a[1]), ([], []))
        self.assertIn("Open blog first", a[0].said[-1])

    def test_what_is_never_sent(self):
        for line in ("select 1; drop table stock", "select 1 \\! ls", "select * from stock into outfile '/tmp/x'", "select 1 /*!50000 into outfile '/tmp/x' */", "select 'a\\'; drop table stock; -- '", "select 1 /* /* */ ' */; drop table stock; '"):
            for kind in ("mysql", "postgres"):
                a, sent = self.send(kind, line)
                self.assertEqual((sent, a.confirmed), ([], []), line)

    def test_the_database_stays_open(self):
        """After an answer the tables are there again, more SQL can be typed under an answer, and anything else leaves."""
        pages, sent = [], []
        typed = ["select 1", "select 2", None, "selct * from stock", "home"]

        def page(title, text, *a, **k):
            pages.append(title)
            ui.pending = typed.pop(0) if typed else None

        def send(ui, db, name, line):
            sent.append((name, line))
            page("Answer", "")
        ui = QuietApp()
        ui.page = page
        with mock.patch.object(databases, "typed_sql", send), mock.patch.object(databases, "tables_of", lambda *a: [("stock", 1, 1, 1)]), \
                mock.patch.object(databases, "engine", lambda *a, **k: self.Db("mysql")), mock.patch.object(databases, "database", lambda *a: "shop"):
            ui.run_action("db.tables", "shop")
        self.assertEqual((pages, sent, ui.pending), (["Tables in shop", "Answer", "Answer", "Tables in shop", "Tables in shop"], [("shop", "select 1"), ("shop", "select 2")], "home"))
        self.assertIn("looks like select", ui.said[-1])

    def test_a_no_keeps_it_open(self):
        """Esc or no on "Are you sure?" goes back to the tables of the open database."""
        pages, typed = [], ["delete from stock", None]

        def page(title, text, *a, **k):
            pages.append(title)
            ui.pending = typed.pop(0)

        def sure(*a, **k):
            ui.went_back = True
            return False
        ui = QuietApp()
        ui.page, ui.sure, ui.capture = page, sure, lambda *a, **k: (0, "")
        with mock.patch.object(databases, "tables_of", lambda *a: [("stock", 1, 1, 1)]), mock.patch.object(databases, "databases", lambda *a: []), \
                mock.patch.object(databases, "engine", lambda *a, **k: self.Db("mysql")), mock.patch.object(databases, "database", lambda *a: "shop"):
            ui.run_action("db.tables", "shop")
        self.assertEqual((pages, typed), (["Tables in shop", "Tables in shop"], []))

    def test_only_an_open_database_gets_it(self):
        """The same line on the home screen is a question to the server's own tables, and no database is asked."""
        a = QuietApp()
        a.capture = lambda *x, **y: self.fail("something ran")
        with mock.patch.object(databases, "here", lambda: ["x"]):
            a.handle_text("select * from stock where id = 1")
        a.running = ""


if __name__ == "__main__":
    unittest.main()
