"""Questions in SQL, or in words like it, about the server (query.py, tables.py), and SQL in an opened database."""
import re
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import QuietApp
from jpp import databases, dbopen, menus, query, spec, tables
from jpp.steps import ACTIONS, Stop
from jpp.things import Thing

NOW = time.time()
DAY = 86400
FAKE = {
    "people": [({"name": "anita", "full_name": "Anita B", "admin": "yes", "permission": "admin", "last_login": NOW - 3600, "shell": "/bin/bash", "password": "set"}, Thing("person", "anita")),
               ({"name": "ben", "full_name": "Ben C", "admin": "no", "permission": "normal", "last_login": NOW - 40 * DAY, "shell": "/bin/sh", "password": "locked"}, Thing("person", "ben")),
               ({"name": "carla", "full_name": "", "admin": "no", "permission": "normal", "last_login": None, "shell": "/bin/bash", "password": "set"}, Thing("person", "carla"))],
    "logins": [({"time": NOW - 3600, "person": "anita", "address": "10.0.0.5", "how": "ssh", "worked": "yes"}, None), ({"time": NOW - 7200, "person": "anita", "address": "10.0.0.6", "how": "ssh", "worked": "no"}, None),
               ({"time": NOW - 40 * DAY, "person": "ben", "address": "10.0.0.7", "how": "ssh", "worked": "yes"}, None)],
    "processes": [({"name": n, "memory": m * 10 ** 6, "cpu": c, "person": "root", "number": i, "runtime": r, "started": NOW - r}, Thing("process", str(i))) for i, (n, m, c, r) in enumerate((("mariadbd", 900, 3.5, 7200), ("nginx", 40, 0.1, 30), ("java", 1500, 88, 3 * DAY)), 1)],
    "services": [({"name": n, "state": s, "at_start": b, "description": d}, Thing("service", n)) for n, s, b, d in (("ssh", "running", "yes", "Remote login"), ("web", "failed", "yes", "Shop"), ("old", "off", "no", "Not used"))],
}

# Typed like this, understood like that. Read by a person, line by line.
BROKEN = {
    "select users where permission = ‘admin’": "people where permission = admin",
    "select process where runtime > 2 mins": "processes where runtime > 2 mins",
    "display services where (select service status like ‘off’)": "services where (state like off)",
    "select * from people ben": "select * from people where name contains ben",
    "select * from logs today": "select * from logs where time = today",
    "select * from services failed": "select * from services where state = failed",
    "select users where permission = normal shell like bash": "people where permission = normal and shell like bash",
    "select * users": "select * from people",
    "select from users": "select name, full_name, permission, groups from people",
    "select name, from users": "select name from people",
    "from users select name": "select name from people",
    "select name in users where admin = yes": "select name from people where admin = yes",
    "users where permission admin": "people where permission = admin",
    "select users permission = admin": "people where permission = admin",
    "select process memory where cpu > 5": "select memory from processes where cpu > 5",
    "select process runtime > 2 mins": "processes where runtime > 2 mins",
    "select services status off": "services where state = off",
    "select services failed": "services where state = failed",
    "services where failed": "services where state = failed",
    "services where not running": "services where not state = running",
    "select users where name = 'ben": 'people where name = ben',
    "select users where name = ben'": 'people where name = ben',
    "select users where (admin = yes": "people where (admin = yes)",
    "select users where admin = yes)": "people where admin = yes",
    "select users where admin = yes and": "people where admin = yes",
    "select process order memory desc": "processes order by memory desc",
    "select process sort by memory": "processes order by memory",
    "select process where memory => 100": "processes where memory >= 100 MB",
    "select process where memory = > 100": "processes where memory >= 100 MB",
    "select users where admin = yes && name like a": "people where admin = yes and name like a",
    "select users where admin = yes || name = ben": "people where admin = yes or name = ben",
    "select count users": "select count(*) from people",
    "select count(users)": "select count(*) from people",
    "count users": "select count(*) from people",
    "count users where admin = yes": "select count(*) from people where admin = yes",
    "select user name from users": "select name from people",
    "select users.name where users.permission = admin": "select name from people where permission = admin",
    "select services where status = active": "services where state = running",
    "select services where status != on": "services where state <> running",
    "select services where status = runing": "services where state = running",
    "select name where permission = admin": "select name from people where permission = admin",
    "select users with permission admin": "people where permission = admin",
    "select user whose name is ben": "people where name = ben",
    "select process where runtime > 2": "processes where runtime > 2 minutes",
    "select process where runtime > 1h30m": "processes where runtime > 1h30m",
    "select process where started > 1 hour ago": "processes where started > 1 hour ago",
    "select process where status = running": "processes where state = running",
    "selct proces wher memry > 100mb ordr by memry": "processes where memory > 100mb order by memory",
    'SELECT * FORM users WHER permission = "admin" ODER BY name': 'select * from people where permission = admin order by name',
    "select logs error today": "logs where level = error and time = today",
    "select logs where level = err": "logs where level = error",
    "fetch users where permission = admin": "people where permission = admin",
    "i want users where permission = admin": "people where permission = admin",
    "select * from users where where admin = yes": "select * from people where admin = yes",
    "select * from from users": "select * from people",
    "select * from users users where admin = yes": "select * from people where admin = yes",
    "select * from the users where the permission is admin": "select * from people where permission = admin",
    "select * from (select * from users where permission = admin)": "select * from people where (permission = admin)",
    "select files bigger than 100 mb": "files where size > 100 mb",
    "select files where size bigger 100 mb": "files where size > 100 mb",
    "select files larger than 1 gb in /var": "files from /var where size > 1 gb",
    "select users where permission = admin;;": "people where permission = admin",
    "select, users, where, permission = admin": "people where permission = admin",
    "(select users where permission = admin)": "people where permission = admin",
    "select users where last_login = today or yesterday": "people where last_login = today or last_login = yesterday",
    "select services where state in failed, stopped": "services where state in (failed, off)",
    "select process where memory > 100 mb, cpu > 1": "processes where memory > 100 mb and cpu > 1",
    "select top5 process by memory": "processes order by memory desc limit 5",
    "select process limit = 5": "select name, memory, cpu, person, number from processes limit 5",
    "select name, permission users": "select name, permission from people",
    "select users where name = ben or name = anita and": "people where name = ben or name = anita",
    "select users where permission is not admin": "people where permission <> admin",
    "select users where permission != admin": "people where permission <> admin",
    "select users where not admin": "people where not admin = yes",
    "select process where user = root and runtime longer than 1 hour": "processes where person = root and runtime > 1 hour",
    "select process where user root": "processes where person = root",
    "select process older than 2 days": "processes where started older than 2 days",
    "select logs from ssh today": "logs where service = ssh and time = today",
    "select logs where service ssh and level error": "logs where service = ssh and level = error",
    "select logs where text like failed": "logs where text like failed",
    "select logs contains failed": "logs where text contains failed",
    'select logs where message contains "failed password" limit 10': "logs where text contains 'failed password' limit 10",
    "select file where extension = log and size > 10mb": "files where ending = log and size > 10mb",
    "select files in /etc where name like conf": "files from /etc where name like conf",
    "select files modified today": "files where changed = today",
    "select files where modified < 2 days ago": "files where changed < 2 days ago",
    "select disks full > 80": "disks where full > 80",
    "select disk where usage > 80%": "disks where full > 80%",
    "select port 22": "ports where port = 22",
    "select port where port 22": "ports where port = 22",
    "select ports open": "ports where others = yes",
    "select containers stopped": "containers where state = stopped",
    "select sites where ssl = false": "sites where https = no",
    "select site where status off": "sites where active = no",
    "select jobs failed": "jobs where worked = no",
    "select packages nginx": "packages where name contains nginx",
    "select packages where name nginx": "packages where name = nginx",
    "select updates where security": "updates where security = yes",
    "select average(memory) from process": "select avg(memory) from processes",
    "select sum memory from process": "select sum(memory) from processes",
    "select max cpu process": "select max(cpu) from processes",
    "select count(*) process group user": "select count(*) from processes group by person",
    "select user, count(*) from process group user": "select person, count(*) from processes group by person",
    "select users order by last login newest first": "people order by last_login desc",
    "show me the top 5 processes by memory where user = root": "processes where person = root order by memory desc limit 5",
    "get all services where status = running order name": "services where state = running order by name",
    "give me users with admin permission": "people where permission = admin",
    "find process where name = nginx": "processes where name = nginx",
    "search logs where text = error": "logs where text = error",
    "select everything from services": "select * from services",
    "select services name status": "select name, state from services",
    "select services.name, services.status": "select name, state from services",
    "SELECT NAME STATUS FROM SERVICES WHERE STATUS=RUNNING": "select name, state from services where state = RUNNING",
    "select name from services where (status = running or status = failed": "select name from services where (state = running or state = failed)",
    "select process where memory > 100 mb and < 1 gb": "processes where memory > 100 mb and memory < 1 gb",
    "select process where memory between 10 and 100": "processes where memory between 10 MB and 100 MB",
    "select users where last login > 7 days": "people where last_login older than 7 days",
    "select users where last login < 7 days": "people where last_login newer than 7 days",
    "select users where last login is null": "people where last_login is empty",
    "select users where login = never": "people where last_login is never",
    "select users where lastlogin yesterday": "people where last_login = yesterday",
    "select [name] from [users]": "select name from people",
    "select `name` from `users`;": "select name from people",
    'select users where name == "ben";': 'people where name = ben',
    "select users where name === ben": "people where name = ben",
    "select users where name equals ben": "people where name = ben",
    "select users where name is equal to ben": "people where name = ben",
    "select process where name=nginx": "processes where name = nginx",
    "select process where memory>50mb": "processes where memory > 50mb",
    "select process where memory > 1,000 mb": "processes where memory > 1000 mb",
    "select service where memory > 50mb": "services where memory > 50mb",
    "select services where runtime > 1 hour": "services where runtime > 1 hour",
    "select machines where state = running": "machines where state = running",
    "select history where undone = no": "history where undone = no",
    "select alerts": "select text, kind, name from alerts",
    "select users limit 2": "select name, full_name, permission, groups from people limit 2",
    "select user": "select name, full_name, permission, groups from people",
    "select process where pid = 1": "processes where number = 1",
    "select process whose user is mysql": "processes where person = mysql",
    "SELECT TOP 10 * FROM process ORDER BY cpu": "select * from processes order by cpu desc limit 10",
    "select distinct user from process": "select distinct person from processes",
    "select unique user process": "select distinct person from processes",
    "select process where cpu > 0.5": "processes where cpu > 0.5",
    "select process where cpu is highest": "processes order by cpu desc",
    "select the biggest files in /var/log": "files from /var/log order by size desc",
    "select biggest files": "files order by size desc",
    "select newest files in /etc": "files from /etc order by changed desc",
    "select logs where time > yesterday and level in (err, warn)": "logs where time > yesterday and level in (error, warning)",
    "select logs last hour": "logs where time newer than 1 hour",
    "select logs last 2 hours": "logs where time newer than 2 hours",
    "select users where login = never": "people where last_login is never",
    "select users where login > 30 days": "people where last_login older than 30 days",
    "top 1 process by memory": "processes order by memory desc limit 1",
    "top 5 processes by memory": "processes order by memory desc limit 5",
    "give me users with admin permission": "people where permission = admin",
    "users whose name is ben": "people where name = ben",
    "show users with permission admin": "people where permission = admin",
    "select process where runtime > 2 mins order by runtime desc": "processes where runtime > 2 mins order by runtime desc",
    "display process where (select process runtime > 2 mins)": "processes where (runtime > 2 mins)",
    "display users where (select users permission = 'admin')": 'people where (permission = admin)',
    "display services where (select status from service where status like 'off')": 'services where (state like off)',
    "select users where permission = 'admin' and (select last login < 7 days)": 'people where permission = admin and (last_login newer than 7 days)',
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
        self.assertEqual(query.read("select people").shown, "select name, full_name, permission, groups from people")

    def test_wrong_ones_say_why(self):
        for line, why in {"select * from customers": "no table \"customers\"", "files where size > lots": "no size", "people where last_login > soon": "no time", "people where admin = maybe": "yes or no",
                          "processes where cpu > x": "is a number", "processes where runtime > long": "length of time", "select name from people; select name from groups": "One question",
                          "select name from people where name between 1": "two values", "select users where foo = 1": "has no \"foo\"", "select users where last_login": "What about last_login", "select * where memory > 500": "which table"}.items():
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

    # ---------- broken SQL ----------
    def test_broken_ones_work(self):
        """What nobody would call SQL any more. The right question stands above the answer."""
        for line, there in BROKEN.items():
            with self.subTest(line):
                self.assertTrue(query.is_query(line), line)
                q = query.read(line)
                self.assertEqual(q.short, there)
                query.answer(q, {n: [] for n in q.tables})
                again = query.read(q.shown)                         # and it is a good one now
                self.assertEqual((again.shown, again.left), (q.shown, []), line)

    def test_the_answers_of_broken_ones(self):
        for line, there in {"select users where permission = ‘admin’": ["anita"], "display services where (select service status like ‘off’)": ["old"], "select process where runtime > 2 mins": ["mariadbd", "java"],
                            "select services failed": ["web"], "select users where permission = normal shell like bash": ["carla"], "select users ben": ["ben"], "count services where status = on": [1],
                            "select users where name in (select person logins where worked = no)": ["anita"], "select * where cpu > 50": ["java"], "top 1 process by memory": ["java"]}.items():
            with self.subTest(line):
                self.assertEqual(self.names(line), there)

    def test_no_password_for_what_nobody_asked(self):
        """Only the last login needs admin rights, so it isn't among the columns that show by themselves."""
        self.assertNotIn("last_login", query.read("select users where permission = 'admin'").used["people"])
        self.assertIn("last_login", query.read("select users where last login < 7 days").used["people"])

    def test_a_filter_is_never_lost(self):
        """Words that mean nothing are left out and named. A filter that means nothing is an error, never an answer."""
        self.assertEqual(query.read("select foo, name from users").left, ["foo"])
        for line in ("select users where colour = red", "select process where memory > 5 and foo > 3", "display services where (select foo like 'off')", "select users where name = ben and shoe size > 40"):
            with self.subTest(line), self.assertRaises(query.Wrong):
                self.fail(query.read(line).shown)

    def test_proper_sql_is_not_touched(self):
        from jpp import mend
        with mock.patch.object(mend, "read", lambda *a: self.fail("it was mended")):
            for line in ("select name from people", "SELECT p.name, l.time FROM people p JOIN logins l ON p.name = l.person WHERE l.time > '2026-01-01' ORDER BY l.time DESC LIMIT 5", "select person, count(*) as n from logins group by person having n > 1",
                         "select name from people where name in (select person from logins) and not admin = 'yes'"):
                query.read(line)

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
        nothing = self.ask("services where state = sleeping")[0].said[-1]
        self.assertIn("Nothing fits", nothing)
        self.assertIn("In state there is: failed, off, running", nothing)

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
        for there in ([], ["mariadb"]):
            with mock.patch.object(databases, "here", lambda: there):
                for line in ("select * from customers", "DELETE FROM customers;", "select * from tables"):
                    _, shown = self.ask(line)
                    self.assertEqual(shown[0][0][-1] == "Open a database", bool(there))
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
            dbopen.typed_sql(a, self.Db(kind), "shop", line)
        return a, sent

    def test_what_is_sql(self):
        for line in ("select * from stock", "SELECT 1", "show tables;", "describe stock", "insert into stock values (1)", "update stock set n = 2 where id = 1", "delete from stock where id = 1", "drop table stock", "create table x (a int)",
                     "create unique index i on x (a)", "alter table x add b int", "truncate stock", "with a as (select 1) select * from a", "explain select 1", "values (1), (2)"):
            self.assertTrue(dbopen.sql_word(line), line)
        for line in ("show me the tables", "create a table", "create a database", "drop the table stock", "update my server", "delete anita", "insert", "with love", "back", "help", "select", "sizes of the tables"):
            self.assertFalse(dbopen.sql_word(line), line)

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
            self.assertEqual(sent[-1][1], "update stock set n = 2\n;\n")
            self.assertIn("gzip", str(sent[-2][0]))
        a, sent = self.send("mysql", "delete from blog.posts where id = 1")           # another database: that one is saved too
        self.assertEqual(len(a.confirmed), 1)
        self.assertIn("blog-before-sql", str(sent))

    def test_nothing_changes_without_a_question(self):
        """Tricks with quotes, comments and ; never get a change past the question, and the rest is sent as read only."""
        for line in ("select 1; drop table stock", "select 1 \\! ls", "select * from stock into outfile '/tmp/x'", "select 1 /*!50000 into outfile '/tmp/x' */", "select 'a\\'; drop table stock; -- '", "select 1 /* /* */ ' */; drop table stock; '"):
            for kind in ("mysql", "postgres"):
                for part in dbopen.statements(line):
                    a, sent = self.send(kind, part)
                    self.assertTrue(a.confirmed or all("READ ONLY" in (t or "") for _, t in sent), (kind, part, sent))
                    if "\\'" in part or "/* /*" in part:
                        self.assertTrue(kind == "mysql" or a.confirmed, (kind, part))

    def test_the_database_stays_open(self):
        """After an answer the tables are there again, more SQL can be typed under an answer, and anything else leaves."""
        pages, sent = [], []
        typed = ["select 1", "select 2", None, "selct * from stock", "home"]

        def page(title, text, *a, **k):
            pages.append(title)
            ui.pending = typed.pop(0) if typed else None

        def send(ui, db, name, line, place=None):
            sent.append((name, line))
            page("Answer", "")
            return True
        ui = QuietApp()
        ui.page = page
        with mock.patch.object(dbopen, "typed_sql", send), mock.patch.object(databases, "tables_of", lambda *a: [("stock", 1, 1, 1)]), \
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
        with mock.patch.object(databases, "here", lambda: []):
            a.handle_text("select * from stock where id = 1")
        a.running = ""


if __name__ == "__main__":
    unittest.main()
