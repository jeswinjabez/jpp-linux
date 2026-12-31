"""Plain English and the right mouse button stand for Linux commands. What is inside a database or Redis goes with its own
command: such a sentence opens the right database, and says how the command looks. No database is needed for this."""
import re
import shutil
import unittest
from unittest import mock

import helpers

from jpp import databases, dbopen, inside, match, menus, spec
from jpp.steps import ACTIONS
from jpp.things import Thing


class Server:
    def __init__(self, kind, name, service):
        self.kind, self.name, self.service, self.client = kind, name, service, kind

    def ident(self, name):
        return f"`{name}`" if self.kind == "mysql" else f'"{name}"'


MARIA, POSTGRES = Server("mysql", "MariaDB", "mariadb"), Server("postgres", "PostgreSQL", "postgresql")
NAMES = [(MARIA, {"shop": ["orders", "customers"], "blog": ["posts"]}, {"webapp": "localhost", "berta": "%"}), (POSTGRES, {"crm": ["deals"]}, {"sales": ""})]
# Jobs that j++ had once. They do what SQL or a command of Redis does, so they must not come back.
GONE = ("db.empty", "db.big", "dbtable.first", "dbtable.size", "dbuser.list", "dbuser.add", "dbuser.give", "dbuser.take", "dbuser.password", "dbuser.remove", "dbuser.show", "dbuser.lock", "dbuser.rules", "dbuser.many", "dbuser.backup", "dbuser.restore", "dbuser.copy",
        "dblook.rights", "dblook.used", "dblook.noindex", "dblook.engines", "redis.flush", "redis.big")


class Inside(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(databases, "engines", lambda: [MARIA, POSTGRES]), mock.patch.object(databases, "here", lambda: ["mariadb", "postgresql", "redis-server"]), mock.patch.object(inside, "names", lambda ui, ask=False: NAMES),
                  mock.patch.object(match, "is_program", lambda w: False), mock.patch.object(shutil, "which", lambda *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)

    def test_sql_through_linux_belongs_into_the_linux_shell(self):
        for line, name in (("createuser anna", "createuser"), ("sudo -u postgres createdb shop", "createdb"), ("dropdb shop", "dropdb"), ("su - postgres -c 'dropuser anna'", "dropuser"),
                           ("mysql -e 'drop database x'", "mysql"), ("sudo mariadb shop -Ne \"select 1\"", "mariadb"), ("mysql -uroot -p shop --execute='select 1'", "mysql"), ("echo 'select 1' | sudo mysql shop", "mysql"),
                           ("mysql shop < shop.sql", "mysql"), ("mysql shop <<< 'select 1'", "mysql"), ("psql shop -c 'select 1'", "psql"), ("runuser -u postgres -- psql -tAc 'select 1' shop", "psql"),
                           ("psql -f x.sql shop", "psql"), ("bash -c 'mysql -e \"x\"'", "mysql"), ("docker exec -i db mysql -e 'select 1'", "mysql"), ("redis-cli flushall", "redis-cli"), ("redis-cli -p 6380 set a b", "redis-cli"),
                           ("sqlite3 a.db 'delete from x'", "sqlite3"), ("echo $(mysql -e 'select 1')", "mysql"), ("cd /tmp && zcat a.sql.gz | mysql shop", "mysql"), ("mysqladmin create shop", "mysqladmin"),
                           ("mongosh --eval 'db.x.drop()'", "mongosh"), ("l createuser anna", "createuser"), ("mysql -e 'drop database x", "mysql")):
            app = helpers.QuietApp()
            app.leave = lambda: self.fail(f"{line} was run")
            app.handle_text(line)
            self.assertIn(f"{name} sends", app.msg, line)
            self.assertIn("Press L", app.msg)
        for line in ("mysql", "mysql -u root -p shop", "psql -l", "sudo -u postgres psql shop", "mysqldump shop > shop.sql", "pg_dump shop | gzip > a.gz", "mysqladmin status", "systemctl restart mysql", "psql --version",
                     "createuser --help", "apt install psql", "man createuser", "grep mysql /etc/services", "redis-cli", "redis-cli -h 10.0.0.5", "sqlite3 a.db", "install mysql", "mysql shop | tee a", "cd /tmp; mysql", "which createdb"):
            self.assertIsNone(inside.through_linux(line), line)

    def top(self, line, area=""):
        """(first line of the list, the hint that goes along)"""
        shown, started = [], []

        class App(helpers.QuietApp):
            def run_action(self, action, target=None, said=None):
                started.append((action, said or {}))

            def by_name(self, line, own=False):
                return [], False

            def pick_found(self, title, rows, *more, **also):
                shown.append(rows)
        app = App()
        if area:
            app.run_action = lambda *a, **k: helpers.QuietApp.run_action(app, *a, **k)
            app.go_to((area,)) if hasattr(app, "go_to") else None
            app.typed_in = (area, "")
            del app.run_action
        app.handle_text(line)
        self.assertTrue(shown, (line, app.msg))
        shown[-1][0][2]()
        return shown[-1][0][0], started[-1][0], started[-1][1].get("hint", "")

    def test_these_jobs_are_gone(self):
        self.assertEqual([j for j in GONE if j in spec.JOBS or j in ACTIONS], [])

    def test_the_right_mouse_button_has_none_of_them(self):
        for kind in ("database", "table", "dbuser", "dbserver"):
            thing = Thing(kind, "shop" if kind == "database" else "webapp" if kind == "dbuser" else "redis-server" if kind == "dbserver" else "orders", server="mariadb", database="shop")
            with mock.patch.object(menus.system, "is_active", lambda s: "active"):
                said = [e.label for e in menus.MENUS[kind](helpers.QuietApp(), thing) if e]
            for word in ("rights", "password", "give", "take", "rows", "flush", "empty", "remove the user"):
                self.assertFalse([x for x in said if word in x.lower()], (kind, word, said))

    def test_a_sentence_opens_the_right_database(self):
        for line, name, hint in (
                ("add a database user", "Open database shop", "CREATE USER 'name'@'localhost'"), ("add database user carla", "Open database shop", "CREATE USER 'carla'@'localhost'"),
                ("give berta access to database blog", "Open database blog", "GRANT ALL PRIVILEGES ON blog.* TO 'berta'@'%'"), ("let berta read database blog", "Open database blog", "GRANT SELECT ON blog.*"),
                ("reset database password of sales", "Open database crm", "ALTER USER sales PASSWORD"), ("lock database user webapp", "Open database shop", "ACCOUNT LOCK"), ("unlock database user webapp", "Open database shop", "ACCOUNT UNLOCK"),
                ("delete database user webapp", "Open database shop", "DROP USER 'webapp'@'localhost'"), ("who can use the database shop", "Open database shop", "mysql.db"), ("show database users", "Open database shop", "mysql.user"),
                ("allow webapp only 10 connections", "Open database shop", "MAX_USER_CONNECTIONS 10"), ("make sales a database admin", "Open database crm", "SUPERUSER"), ("who is a database admin", "Open database shop", "Super_priv"),
                ("empty the database shop", "Open database shop", "DROP DATABASE shop; CREATE DATABASE shop;"), ("delete everything in crm", "Open database crm", "DROP SCHEMA public"), ("empty a database", "Open database shop", "DROP DATABASE"),
                ("first rows of table orders", "Open database shop", "SELECT * FROM orders LIMIT 20"), ("empty the table orders", "Open database shop", "TRUNCATE TABLE orders"), ("biggest tables", "Open database shop", "information_schema.tables"),
                ("back up only the database users", "Open database shop", "SHOW CREATE USER"), ("save all database users to a file", "Open database shop", "SHOW GRANTS"), ("back up the database users", "Open database shop", "SHOW CREATE USER"),
                ("copy the database users to another server", "Open database shop", "SHOW CREATE USER 'name'@'localhost'"), ("restore the database users", "Open database shop", "source /path/users.sql"), ("bring back the database users", "Open database shop", "CREATE USER"),
                ("back up the user webapp of the database", "Open database shop", "SHOW CREATE USER 'webapp'@'localhost'"), ("copy the database user sales to another server", "Open database crm", "rolpassword"),
                ("add a column to orders", "Open database shop", "ALTER TABLE orders ADD COLUMN"), ("which indexes are missing", "Open database shop", "full_table_scans")):
            with self.subTest(line):
                got, action, said = self.top(line)
                self.assertEqual((got.split("   ")[0], action), (name, "db.tables"))
                self.assertIn(hint, said)

    def test_a_sentence_about_keys_opens_redis(self):
        for line, hint in (("empty redis", "FLUSHALL"), ("flush redis", "FLUSHALL"), ("show the keys in redis", "KEYS *"), ("show the key cart:1 in redis", "GET cart:1"), ("delete the key cart:1 in redis", "DEL cart:1"),
                           ("change the key cart:1 in redis", "SET cart:1"), ("biggest keys in redis", "MEMORY USAGE")):
            with self.subTest(line):
                got, action, said = self.top(line)
                self.assertEqual((got.split("   ")[0], action), ("Open Redis", "redis.open"))
                self.assertIn(hint, said)

    def test_what_a_linux_command_does_stays_in_plain_english(self):
        for line, want in (("back up database shop", "db.backup"), ("restore shop", "db.restore"), ("delete the database shop", "db.drop"), ("export the database shop", "db.export"), ("install a database", "db.install"), ("restart mariadb", "db.restart"),
                           ("set the root password of mariadb", "dbset.root"), ("rules for database passwords", "dbset.passrules"),
                           ("who may connect to the database", "db.whomay"), ("let other servers use the database", "db.remote"), ("end all connections of webapp", "db.endconn"), ("which database users are not used", "dblook.unused"),
                           ("back up redis", "redis.backup"), ("restart redis", "services.restart"), ("set a redis password", "redis.password"), ("add a user called anita", "users.add"), ("make anita an admin", "admin.give"),
                           ("empty the trash", "trash.empty"), ("empty the slow query log", "db.slowempty")):
            with self.subTest(line):
                self.assertEqual(self.top(line)[1], want)

    def test_every_hint_is_filled_in(self):
        for db in (MARIA, POSTGRES):
            for pattern, *_ in inside.USER_HINTS:
                for line in ("add a database user", "let webapp connect only from 10.0.0.5", "webapp must use an encrypted connection", "limit webapp to 1000 queries per hour", "rename the database user webapp to web2", "make webapp the owner of shop",
                             "database password of webapp must change every 90 days", "add database users from a list", "empty shop", "show the rights of webapp"):
                    said = inside.hint(db, line, "", "shop", inside.written(None, db, "webapp") if "webapp" in line else "")
                    self.assertFalse(re.search(r"\{\w*\}", said) or not said, (db.name, line, said))

    def test_a_database_is_emptied_in_one_go(self):
        """The hint for it is one change, so it is asked once, and one undo puts everything back."""
        for db, pattern in ((MARIA, dbopen.AGAIN), (POSTGRES, dbopen.AGAIN_PUBLIC)):
            said = inside.hint(db, "empty the database shop", "", "shop", "")
            self.assertTrue(pattern.match("; ".join(dbopen.statements(said.split("like: ")[1]))), said)
        for text in ("DROP SCHEMA public CASCADE", "DROP SCHEMA public CASCADE; CREATE SCHEMA other", "DROP SCHEMA public CASCADE; CREATE SCHEMA public; DROP TABLE x"):
            self.assertFalse(dbopen.AGAIN_PUBLIC.match(text), text)

    def test_a_name_that_needs_quotes_gets_them(self):
        self.assertIn("DROP DATABASE `my-shop`; CREATE DATABASE `my-shop`;", inside.hint(MARIA, "empty the database my-shop", "", "my-shop", ""))
        self.assertIn('INTO "Orders"', inside.hint(POSTGRES, "add a row to Orders", "Orders", "crm", ""))
        self.assertIn("GRANT readers TO", inside.hint(POSTGRES, "give the role readers to sales", "", "crm", "sales"))
        self.assertIn("UNLOCK TABLES", inside.hint(MARIA, "unlock the tables", "", "shop", ""))
        self.assertIn("ALTER DATABASE crm CONNECTION LIMIT", inside.hint(POSTGRES, "allow only 20 connections to the database crm", "", "crm", ""))

    def test_no_password_in_the_history(self):
        for text in ("CREATE USER 'anna'@'%' IDENTIFIED BY 'Se''cret-1'", "ALTER USER anna PASSWORD 'Secret-1'", "SET PASSWORD FOR 'anna'@'localhost' = PASSWORD('Secret-1')", 'GRANT ALL ON shop.* TO anna IDENTIFIED BY "Secret-1"',
                     "CREATE ROLE anna LOGIN ENCRYPTED PASSWORD 'Secret-1' VALID UNTIL '2027-01-01'", "ALTER USER anna IDENTIFIED VIA mysql_native_password USING PASSWORD('Secret-1')", "ALTER USER anna PASSWORD $$Secret-1$$",
                     "CHANGE MASTER TO MASTER_HOST='10.0.0.2', MASTER_PASSWORD='Secret-1'", "CREATE USER a IDENTIFIED BY 'Secret-1', b IDENTIFIED BY 'Secret-1'", "CREATE USER a IDENTIFIED BY PASSWORD 'Secret-1'"):
            with self.subTest(text):
                self.assertNotRegex(dbopen.masked(text), "(?i)cret-1")
        for text in ("UPDATE users SET password = 'x' WHERE id = 1", "SELECT * FROM users WHERE name = 'anna'", "INSERT INTO notes VALUES ('password', 'anna')"):
            self.assertIn("anna" if "anna" in text else "id = 1", dbopen.masked(text))


if __name__ == "__main__":
    unittest.main()
