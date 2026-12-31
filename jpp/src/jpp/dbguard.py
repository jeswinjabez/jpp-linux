"""Around the database server: who gets in and how (guessers, company login, SSH tunnel), its data locked on the disk, a
pool of connections, a second PostgreSQL, and back to the version of before."""
import glob
import ipaddress
import os
import re
import time

from . import databases, dbserver, router, servers, system
from .databases import ask, engine, lit, sql
from .steps import Put, Run, action, carry_out, guided, is_address, is_number, is_port, look, need, q, read, strong_password, table
from .things import Thing

UNITS = "/etc/systemd/system"


# ---------- block those who guess ----------

JAIL = "/etc/fail2ban/jail.d/jpp-database.local"
PG_FILTER = "/etc/fail2ban/filter.d/jpp-postgresql.conf"
MY_FILTER = "/etc/fail2ban/filter.d/jpp-mariadb.conf"


@action("dbguard.guessers")
@guided("Block addresses that guess database passwords", "Wrong passwords", "Blocked for")
def guessers(ui, w, target=None, **said):
    found = [e for e in databases.engines() if system.is_active(e.service) == "active"]
    if not found:
        ui.say("No database server runs here. Type: install a database")
        return
    if read(ui, JAIL):
        what = w.pick("What now", [("see", "See who is blocked"), ("change", "Change it"), ("off", "Turn it off")])
        if what == "see":
            rows = []
            for j in ("jpp-mariadb", "jpp-postgresql"):
                ok, out = look(ui, "fail2ban-client", "status", j, root=True)
                if ok:
                    rows += [(ip, databases.SERVICES["mariadb" if "maria" in j else "postgresql"]) for ip in (re.findall(r"Banned IP list:\s*(.*)", out) or [""])[0].split()]
            ui.page("Blocked, because they guessed database passwords", table(rows, ["Address", "At"], of=lambda r: Thing("banned", r[0])) or "Nobody is blocked right now. The protection is on.")
            return
        if what == "off":
            carry_out(ui, "Turn the protection of the databases off?", [Run(f"mv {JAIL} {JAIL}.off", undo=f"mv {JAIL}.off {JAIL}"), Run("systemctl restart fail2ban", undo="systemctl restart fail2ban")], "Database passwords can be tried without end again.")
            return
    tries = w.ask("Wrong passwords", "After how many wrong passwords in 10 minutes?", "5", check=is_number(2, 100), given=said.get("n"))
    span = w.pick("Blocked for", [("1h", "One hour"), ("1d", "One day"), ("1w", "One week")])
    if not need(ui, "fail2ban python3-systemd nftables", "fail2ban reads the log of the database and blocks addresses that try too many wrong passwords.", "fail2ban-client"):
        return
    text, plan = "# Written by j++: who guesses database passwords is blocked\n", []
    for db in found:
        port = ask(ui, db, "SELECT @@port;" if db.kind == "mysql" else "SHOW port;")[0][0]
        if db.kind == "mysql":
            plan += [Put(MY_FILTER, "# Written by j++\n[Definition]\nfailregex = Access denied for user '[^']*'@'<HOST>'\nignoreregex =\n", "644"), Put(f"{dbserver.folder_of(db)}/99-jpp-warnings.cnf", "# Written by j++: wrong passwords go into the log\n[mysqld]\nlog_warnings = 2\n", "644"), sql(db, "SET GLOBAL log_warnings = 2;")]
            logged = (ask(ui, db, "SELECT @@log_error;") or [[""]])[0]
            place = f"logpath = {logged[0] if logged and logged[0].startswith('/') else '/var/lib/mysql/' + logged[0]}\nbackend = auto" if logged and logged[0] else f"backend = systemd\njournalmatch = _SYSTEMD_UNIT={db.service}.service"
            text += f"\n[jpp-mariadb]\nenabled = true\nfilter = jpp-mariadb\nport = {port}\n{place}\nmaxretry = {tries}\nfindtime = 10m\nbantime = {span}\n"
        else:
            old = ask(ui, db, "SHOW log_line_prefix;")[0][0]
            plan += [Put(PG_FILTER, "# Written by j++\n[Definition]\nfailregex = \\[<HOST>\\] \\S* ?FATAL:\\s+(?:password authentication failed|no pg_hba\\.conf entry|role \".*\" does not exist)\n            host=<HOST> .*FATAL:\\s+password authentication failed\nignoreregex =\n", "644")]
            plan += [] if "%h" in old else [sql(db, "ALTER SYSTEM SET log_line_prefix = '%m [%p] %q%u@%d [%h] ';", undo="ALTER SYSTEM RESET log_line_prefix;"), sql(db, "SELECT pg_reload_conf();", undo="SELECT pg_reload_conf();", show="load the settings again")]
            text += f"\n[jpp-postgresql]\nenabled = true\nfilter = jpp-postgresql\nport = {port}\nlogpath = /var/log/postgresql/*.log\nbackend = auto\nmaxretry = {tries}\nfindtime = 10m\nbantime = {span}\n"
    plan += [Put(JAIL, text, "644"), Run("systemctl enable -q fail2ban"), Run("systemctl restart fail2ban", undo="systemctl restart fail2ban"), Run("for n in 1 2 3 4 5 6 7 8; do fail2ban-client status | grep -q jpp- && exit 0; sleep 1; done; fail2ban-client status", show="fail2ban-client status")]
    carry_out(ui, "Block addresses that guess database passwords?", plan, f"After {tries} wrong passwords, an address is blocked for {dict([('1h', 'one hour'), ('1d', 'one day'), ('1w', 'one week')])[span]}.", ["This server itself is never blocked.", "Programs on other servers with an old password in their settings are blocked too."])


# ---------- the company login ----------

@action("dbguard.ldap")
@guided("Company login for database users", "Which database server", "Company server", "Where the people are", "Who", "Which database", "What may they do")
def ldap(ui, w, target=None, **said):
    """The password is checked by the company server (LDAP). The database still says who may do what."""
    db = engine(ui, w)
    if db.kind == "mysql":
        from . import directory
        if db.service != "mariadb":
            ui.say("This works with MariaDB and PostgreSQL.")
            return
        joined = directory.connected(ui)
        if not joined:
            ui.say("Connect the server itself first, then the database can use the same login. Type: join the company domain")
            return
        who = w.ask("Who", "The name of the person in the company login:", given=said.get("dbuser") or said.get("person"), check=lambda t: None if re.fullmatch(r"[\w.@-]{1,60}", t) else "Letters, numbers, dots and dashes only.")
        plan = [Put("/etc/pam.d/jpp-mariadb", "# Written by j++: database users log in with the company password.\n# They needn't be allowed to log in to the server itself. A blocked person fails at the password already.\nauth required pam_sss.so\naccount required pam_permit.so\n", "644")]
        if ask(ui, db, "SELECT COUNT(*) FROM information_schema.plugins WHERE plugin_name = 'pam';")[0][0] == "0":
            plan.append(sql(db, "INSTALL SONAME 'auth_pam';", undo="UNINSTALL SONAME 'auth_pam';"))
        plan.append(sql(db, f"CREATE USER {lit(who)}@'%' IDENTIFIED VIA pam USING 'jpp-mariadb';", undo=f"DROP USER {lit(who)}@'%';"))
        places = [f"{lit(who)}@'%'"]
        note = ["Programs must send the password as it is, so let them connect encrypted: type encrypt the connections to the database.", "This is only for the database: nobody may log in to the server itself because of it."]
    else:
        hba = os.path.dirname(dbserver.folder_of(db)) + "/pg_hba.conf"
        text = read(ui, hba) or ""
        old = re.search(r"(?m)^host\S*\s+all\s+\+jpp_company.*ldap.*$", text)
        plan, note = [], ["The way to the company server is encrypted when its address starts with ldaps://."]
        if not old:
            url = w.ask("Company server", "Its address, like ldaps://dc1.example.com:", given=said.get("url") or said.get("host"), check=lambda t: None if re.fullmatch(r"(ldaps?://)?[\w.-]+(:\d+)?", t) else "Like ldaps://dc1.example.com")
            m = re.fullmatch(r"(?:(ldaps?)://)?([\w.-]+?)(?::(\d+))?", url)
            base = w.ask("Where the people are", "The part of the directory with the people, like ou=people,dc=example,dc=com:", check=lambda t: None if re.search(r"(?i)\bdc=|\bo=", t) else "Like ou=people,dc=example,dc=com")
            attr = w.pick("Names", [("uid", "OpenLDAP or FreeIPA   (uid)"), ("sAMAccountName", "Microsoft Active Directory   (sAMAccountName)")])
            net = w.ask("From where", "From which network may they connect?", "0.0.0.0/0", check=is_address)
            scheme = m.group(1) or "ldap"
            who_reads = w.ask("Reader", "A user of the directory who may search it, or empty when everybody may:", optional=True, blank="everybody may search")
            word = w.ask("Reader's password", "Its password:", secret=True) if who_reads else ""
            line = f"host all +jpp_company {net} ldap ldapscheme={scheme} ldapserver={m.group(2)} ldapport={m.group(3) or ('636' if scheme == 'ldaps' else '389')} ldapbasedn=\"{base}\" ldapsearchattribute={attr}" + (f" ldapbinddn=\"{who_reads}\" ldapbindpasswd=\"{word}\"" if who_reads else "")
            # the first line that fits counts, so this one goes before the others
            at = re.search(r"(?m)^(local|host)\S*\s", text)
            plan += [sql(db, "DO $$ BEGIN CREATE ROLE jpp_company NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$;", show="a group jpp_company for people with the company login"),
                     Put(hba, text[:at.start()] + f"# j++: company login\n{line}\n\n" + text[at.start():] if at else text + f"\n{line}\n", "640", secret=bool(word)), sql(db, "SELECT pg_reload_conf();", undo="SELECT pg_reload_conf();", show="load the settings again")]
        who = w.ask("Who", "The name of the person in the company login:", given=said.get("dbuser") or said.get("person"), check=lambda t: None if re.fullmatch(r"[\w.@-]{1,60}", t) else "Letters, numbers, dots and dashes only.")
        there = any(u == who for u, _, _ in databases.users(ui, db)) or bool(ask(ui, db, f"SELECT 1 FROM pg_roles WHERE rolname = {lit(who)};"))
        plan += [sql(db, ("" if there else f"CREATE ROLE {db.ident(who)} LOGIN; ") + f"GRANT jpp_company TO {db.ident(who)};", undo=f"REVOKE jpp_company FROM {db.ident(who)};" if there else f"DROP ROLE {db.ident(who)};")]
        places = None
    on = w.pick("Which database", [(n, n) for n, _, _ in databases.databases(ui, db)] + [("", "None yet")])
    if on:
        plan += databases.give_steps(db, who, on, w.pick("What may they do", [("all", "Everything in it"), ("read", "Only read")]), places)
    carry_out(ui, f"Let {who} log in to {db.name} with the company password?", plan, f"{who} can log in to {db.name} with the company password." + (f" They can use {on}." if on else ""), [*note, "The password isn't in the database: when it changes in the company, it changes here too."])


# ---------- the way through SSH ----------

@action("dbguard.tunnel")
@guided("Reach the database through SSH", "From where", "Which server", "Port here")
def tunnel(ui, w, target=None, **said):
    db_port = {"mariadb": "3306", "mysql": "3306", "postgresql": "5432", "redis-server": "6379"}
    mine = [p for p in glob.glob(f"{UNITS}/jpp-tunnel-*.service")]
    way = w.pick("From where", [("laptop", "From my own computer to the database here"), ("server", "From this server to a database on another server, all the time")] + ([("off", "Stop a tunnel of this server")] if mine else []))
    if way == "off":
        rows = [(os.path.basename(p)[:-8], (re.findall(r"(?m)^Description=(.*)$", read(ui, p) or "") or [p])[0]) for p in mine]
        unit = w.pick("Which one", rows)
        carry_out(ui, "Stop this tunnel?", [Run(f"systemctl disable -q --now {unit}", undo=f"systemctl enable -q --now {unit}"), Run(f"mv {UNITS}/{unit}.service /etc/jpp/", undo=f"mv /etc/jpp/{unit}.service {UNITS}/"), Run("systemctl daemon-reload", undo="systemctl daemon-reload")], "The tunnel is closed. Programs that used it don't reach the database any more.")
        return
    if way == "laptop":
        rows = []
        for s in databases.here():
            port = db_port[s]
            if s != "redis-server" and system.is_active(s) == "active":
                db = databases.Postgres(s) if s == "postgresql" else databases.MySql(s)
                port = ask(ui, db, "SELECT @@port;" if db.kind == "mysql" else "SHOW port;")[0][0]
            rows.append((databases.SERVICES[s], port))
        if not rows:
            ui.say("There's no database server here yet. Type: install a database")
            return
        ssh = (re.findall(r"(?m)^port (\d+)", look(ui, "sshd", "-T", root=True)[1]) or ["22"])[0]
        me, who = dbserver.address(ui), system.me()
        text = "The database itself listens only on this server, and the way goes through the login of the server (SSH). Nobody else can reach it.\n\nOn your own computer, open a terminal (on Windows: PowerShell) and type:\n"
        for name, port in rows:
            text += f"\n{name}:\n\n    ssh -N -L 1{port[-4:]}:127.0.0.1:{port} " + (f"-p {ssh} " if ssh != "22" else "") + f"{who}@{me}\n\n  Leave that window open. In your database program: address 127.0.0.1, port 1{port[-4:]}, and a database user with its password.\n"
        ui.page("Through SSH to the database", text + "\nDBeaver, HeidiSQL and pgAdmin can do it themselves: look for \"SSH tunnel\" in the settings of the connection.")
        return
    s = servers.pick(ui, w, said.get("server") or target, name="Which server", one=True)
    code, out = servers.on(s, "ss -Hltn | awk '{print $4}'", False, 20)
    if code:
        ui.say(f"{s['name']}: {servers.reason(s, code, out) or out[-200:]}", bad=True)
        return
    open_ = {p for p in re.findall(r":(\d+)\s*$", out, re.M)}
    kinds = [("3306", "MariaDB or MySQL"), ("5432", "PostgreSQL"), ("6379", "Redis"), ("27017", "MongoDB"), ("1433", "SQL Server"), ("1521", "Oracle")]
    far = w.pick("Which database there", [(p, f"{n}   port {p}") for p, n in kinds if p in open_] + [("other", "Another port")])
    far = w.ask("Port there", "Which port?", check=is_port) if far == "other" else far
    busy = look(ui, "sh", "-c", "ss -Hltn | awk '{print $4}' | sed 's/.*://'")[1].split()
    here_ = w.ask("Port here", "At which port of this server shall it be?", next(str(p) for p in range(10000 + int(far) % 50000, 65000) if str(p) not in busy), check=lambda t: is_port(t) or (f"Port {t} is in use." if t in busy else None))
    unit, me = f"jpp-tunnel-{s['name']}-{far}", system.me()
    text = (f"# Made with j++.\n[Unit]\nDescription=Tunnel to port {far} of {s['name']}, at port {here_} here (j++)\nAfter=network-online.target\nWants=network-online.target\nStartLimitIntervalSec=0\n\n[Service]\nUser={me}\nExecStart=/usr/bin/ssh -N -p {s['port']} -o BatchMode=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=20 -o ServerAliveCountMax=3 "
            f"-o StrictHostKeyChecking=accept-new -L 127.0.0.1:{here_}:127.0.0.1:{far} {s['user']}@{s['host']}\nRestart=always\nRestartSec=5\n\n[Install]\nWantedBy=multi-user.target\n")
    carry_out(ui, f"Keep a tunnel to {s['name']} open?", [Put(f"{UNITS}/{unit}.service", text, "644"), Run("systemctl daemon-reload", undo="systemctl daemon-reload"), Run(f"systemctl enable -q --now {unit}", undo=f"systemctl disable -q --now {unit}"),
                                                           Run(f"for i in 1 2 3 4 5 6 7 8 9 10; do ss -Hltn | grep -q ':{here_} ' && exit 0; sleep 1; done; journalctl -q -u {unit} -n 5 -o cat --no-pager; exit 1", show="wait until the tunnel is open")], f"The database of {s['name']} answers at 127.0.0.1, port {here_}.",
              ["Programs on this server use that address. The way is encrypted, and the database there needs no open port.", "It starts with the server and comes back by itself."])


# ---------- the data locked on the disk ----------

@action("dbguard.encrypt")
@guided("Lock the data of the database on the disk", "Which database server")
def encrypt(ui, w, target=None, **said):
    db = engine(ui, w)
    if db.service != "mariadb":
        ui.page("Lock the data on the disk", f"{db.name} can't do it itself. The whole disk under it can:\n\n1. Type: encrypt a disk   (for a new, empty disk)\n2. Type: move the database to another disk   and choose a folder on it\n\nThen nobody can read the data who takes the disk or gets an old copy of it. Backups are files of their own: type make an encrypted backup.")
        return
    folder, conf = "/etc/mysql/keys", f"{dbserver.folder_of(db)}/99-jpp-encryption.cnf"
    state = ask(ui, db, "SELECT COUNT(*), COALESCE(SUM(encryption_scheme = 1 AND current_key_version > 0), 0) FROM information_schema.innodb_tablespaces_encryption;") if read(ui, conf) else []
    if state:
        what = w.pick("What now", [("see", f"See how far it is   ({state[0][1]} of {state[0][0]} files are locked)"), ("key", "Show where the key is"), ("off", "Unlock everything again")])
        if what == "off":
            carry_out(ui, "Unlock the data on the disk again?", [sql(db, "SET GLOBAL innodb_encryption_threads = 4; SET GLOBAL innodb_encrypt_tables = OFF;"), Put(conf, re.sub(r"(?m)^(innodb_encrypt_tables|innodb_encrypt_log|innodb_encrypt_temporary_tables|encrypt_binlog|encrypt_tmp_files|aria_encrypt_tables) = .*$", r"\1 = OFF", read(ui, conf) or ""), "644")],
                      "MariaDB unlocks the files in the background. The key must stay until all of them are done.", undoable=False)
        else:
            ui.page("The data on the disk", f"{state[0][1]} of {state[0][0]} files are locked." + ("" if state[0][0] == state[0][1] else " MariaDB does the rest in the background.") + f"\n\nThe key is in {folder}/keyfile.\n\nWithout it, nobody can open the data any more, not even you. Keep a copy somewhere else, not with the backups.")
        return
    keyfile = f"{folder}/keyfile"
    text = (f"# Written by j++: the data is locked on the disk\n[mariadb]\nplugin_load_add = file_key_management\nfile_key_management_filename = {keyfile}\nfile_key_management_encryption_algorithm = AES_CTR\ninnodb_encrypt_tables = ON\ninnodb_encrypt_temporary_tables = ON\ninnodb_encrypt_log = ON\ninnodb_encryption_threads = 4\n"
            "innodb_encryption_rotate_key_age = 1\nencrypt_tmp_files = ON\nencrypt_binlog = ON\naria_encrypt_tables = ON\n")
    if carry_out(ui, "Lock the data of MariaDB on the disk?", [Run(f"install -d -m 750 -g mysql {folder} && {{ [ -s {keyfile} ] || {{ umask 027; echo \"1;$(openssl rand -hex 32)\" > {keyfile}; }}; }} && chown root:mysql {keyfile} && chmod 640 {keyfile}", show="make a key"), Put(conf, text, "644"), dbserver.restart(db)],
                 "The data is locked on the disk from now on. MariaDB does the tables that are there already in the background.", [dbserver.STOPS, "It protects the files when somebody takes the disk or gets a copy of it. Who logs in sees everything as before.", "SQL backups are not locked by this. For them, type: make an encrypted backup"], undoable=False):
        ui.page("Keep the key", f"The key is in {keyfile}.\n\nWithout it, nobody can open the data any more, not even you. Copy it to a safe place that is not this server, and not with the backups:\n\n    sudo cat {keyfile}\n\nTo see how far MariaDB is, open this again.")


@action("dbguard.renew")
def renew(ui, target=None):
    """A new certificate for encrypted connections, with the same names."""
    db = engine(ui, service=target)
    keep = f"/etc/jpp/database-{db.kind}"
    path = f"{dbserver.folder_of(db)}/99-jpp-tls.{'cnf' if db.kind == 'mysql' else 'conf'}"
    if not read(ui, path):
        ui.say("j++ made no certificate for this database yet. Type: encrypt the connections to the database")
        return
    ok, out = look(ui, "openssl", "x509", "-in", f"{keep}/cert.pem", "-noout", "-enddate", "-subject", "-issuer", root=True)
    end = (re.findall(r"notAfter=(.*)", out) or ["?"])[0]
    name = (re.findall(r"subject=.*?CN\s*=\s*([^,\n/]+)", out) or [system.run(["hostname", "-f"])[1].strip() or "database"])[0].strip()
    own = (re.findall(r"subject=(.*)", out) or [""])[0] == (re.findall(r"issuer=(.*)", out) or ["-"])[0]
    if not own:
        carry_out(ui, "Renew the certificate of the database?", [Run(f"certbot renew --cert-name {q(name)} --force-renewal", timeout=300), Run(f"systemctl reload {db.service}", undo=f"systemctl reload {db.service}", fine=True)], "The certificate is new, and the database uses it.", [f"It belongs to the website {name} and is good until {end}. It is usually renewed by itself."], undoable=False)
        return
    s = time.strftime("%Y%m%d-%H%M%S")
    user = "mysql" if db.kind == "mysql" else "postgres"
    load = sql(db, "FLUSH SSL;" if db.kind == "mysql" else "SELECT pg_reload_conf();", undo="FLUSH SSL;" if db.kind == "mysql" else "SELECT pg_reload_conf();")
    carry_out(ui, "Make a new certificate for the database?", [Run(f"cd {keep} && cp -p key.pem key-{s}.pem && cp -p cert.pem cert-{s}.pem", show="keep the old one"), Run(f"cd {keep} && openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -subj {q('/CN=' + name)} -addext {q('subjectAltName=DNS:' + name)} -keyout key.pem -out cert.pem 2>/dev/null && chown root:{user} key.pem cert.pem && chmod 640 key.pem && chmod 644 cert.pem", undo=f"cd {keep} && mv key-{s}.pem key.pem && mv cert-{s}.pem cert.pem", show="openssl req -x509 ..."), load],
              "The database uses the new certificate, good for 10 years.", [f"The old one is good until {end}.", f"Programs on other servers that check it need the new file {keep}/cert.pem.", "No restart is needed."])


# ---------- a pool of connections ----------

POOL = "/etc/pgbouncer/pgbouncer.ini"


@action("dbguard.pool")
@guided("A pool of connections (PgBouncer)", "Port", "Connections", "Who may use it")
def pool(ui, w, target=None, **said):
    """PgBouncer stands before PostgreSQL: many programs share a few connections."""
    db = engine(ui, w, ("postgres",))
    old = read(ui, POOL) or ""
    if "Written by j++" in old:
        what = w.pick("What now", [("see", "See how it is used"), ("change", "Change it"), ("off", "Turn it off")])
        if what == "see":
            port = (re.findall(r"(?m)^listen_port = (\d+)", old) or ["6432"])[0]
            ok, out = look(ui, "sh", "-c", f"cd /tmp && runuser -u postgres -- psql -X -h /var/run/postgresql -p {port} -U pgbouncer pgbouncer -c 'SHOW POOLS'", root=True)
            ui.page("The pool", out if ok else "The pool doesn't answer. Type: what's wrong with pgbouncer")
            return
        if what == "off":
            carry_out(ui, "Turn the pool off?", [Run("systemctl disable -q --now pgbouncer", undo="systemctl enable -q --now pgbouncer")], "The pool is off. Programs must use the port of PostgreSQL itself again.")
            return
    busy = look(ui, "sh", "-c", "ss -Hltnp | grep -v pgbouncer | awk '{print $4}' | sed 's/.*://'", root=True)[1].split()
    port = w.ask("Port", "At which port? Programs use this one from then on.", "6432", check=lambda t: is_port(t) or (f"Port {t} is in use." if t in busy else None), given=said.get("port"))
    size = w.ask("Connections", "How many connections to each database at most?", "20", check=is_number(1, 1000))
    who = w.pick("Who may use it", [("", "Only programs on this server"), ("all", "Other servers too")])
    how = w.pick("How it shares", [("transaction", "After each transaction   the most saving, right for most programs"), ("session", "After each program logs off   for programs that use SET, LISTEN or prepared statements")])
    if not need(ui, "pgbouncer", "PgBouncer keeps a few connections to PostgreSQL open and shares them among many programs.", "pgbouncer"):
        return
    word = strong_password(24)
    text = (f"; Written by j++: a pool of connections for PostgreSQL\n[databases]\n* = host=127.0.0.1 port={ask(ui, db, 'SHOW port;')[0][0]} auth_user=jpp_pool\n\n[pgbouncer]\nlisten_addr = {'*' if who else '127.0.0.1'}\nlisten_port = {port}\nunix_socket_dir = /var/run/postgresql\nauth_type = scram-sha-256\nauth_file = /etc/pgbouncer/userlist.txt\n"
            f"auth_query = SELECT usename, passwd FROM jpp_pool_login($1)\nauth_dbname = postgres\nadmin_users = postgres, pgbouncer\npool_mode = {how}\nmax_client_conn = 1000\ndefault_pool_size = {size}\nreserve_pool_size = 5\nserver_reset_query = DISCARD ALL\nignore_startup_parameters = extra_float_digits,options\nmax_prepared_statements = 200\nlogfile = /var/log/postgresql/pgbouncer.log\npidfile = /var/run/postgresql/pgbouncer.pid\n")
    make = (f"DO $$ BEGIN CREATE ROLE jpp_pool LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$; ALTER ROLE jpp_pool PASSWORD {lit(word)}; CREATE OR REPLACE FUNCTION jpp_pool_login(name text) RETURNS TABLE (usename name, passwd text) LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS 'SELECT usename, passwd FROM pg_shadow WHERE usename = $1'; "
            "REVOKE ALL ON FUNCTION jpp_pool_login(text) FROM PUBLIC; GRANT EXECUTE ON FUNCTION jpp_pool_login(text) TO jpp_pool;")
    plan = [sql(db, make, undo="DROP FUNCTION IF EXISTS jpp_pool_login(text); DROP ROLE IF EXISTS jpp_pool;", show="a database user jpp_pool that may only look up passwords (scrambled)")]
    plan += [Put("/etc/pgbouncer/userlist.txt", f"\"jpp_pool\" \"{word}\"\n", "640", secret=True), Put(POOL, text, "640"), Run("chown postgres:postgres /etc/pgbouncer/userlist.txt /etc/pgbouncer/pgbouncer.ini"), Run("systemctl enable -q pgbouncer"), Run("systemctl restart pgbouncer", undo="systemctl stop pgbouncer"),
             Run(f"for i in 1 2 3 4 5 6 7 8; do ss -Hltn | grep -q ':{port} ' && exit 0; sleep 1; done; tail -n 8 /var/log/postgresql/pgbouncer.log; exit 1", show=f"wait until port {port} answers")]
    plan += router.allow(ui, f"allow {port}/tcp") if who else []
    if carry_out(ui, "Set up a pool of connections?", plan, f"The pool is at port {port}.", ["Up to 1000 programs can connect. PostgreSQL itself sees only a few connections.", "Users and passwords stay the ones of PostgreSQL."]):
        ui.page("How programs use it", f"In the settings of your program, change only the port:\n\n    address   {dbserver.address(ui) if who else '127.0.0.1'}\n    port      {port}\n\nEverything else stays: database, user and password." + ("\n\nThe way from other servers isn't encrypted. Use it inside your own network only." if who else ""))


# ---------- a second PostgreSQL ----------

@action("db.second")
@guided("A second PostgreSQL on this server", "What", "Name", "Port")
def second(ui, w, target=None, **said):
    ok, out = look(ui, "pg_lsclusters", "-h")
    if not system.have("pg_lsclusters"):
        ui.say("PostgreSQL isn't installed here yet. Type: install postgresql")
        return
    rows = [ln.split() for ln in out.splitlines() if len(ln.split()) >= 6]
    more = [r for r in rows if r[1] != "main"]
    what = w.pick("What", [("new", "Make one")] + [(f"{r[0]} {r[1]}", f"{r[1]}   PostgreSQL {r[0]}, port {r[2]}, {'runs' if r[3].startswith('online') else 'OFF'}") for r in more], given="new" if not more else None)
    if what == "new":
        versions = sorted({p.split("/")[4] for p in glob.glob("/usr/lib/postgresql/*/bin/postgres")}, key=float)
        name = w.ask("Name", "A name for it, like test:", given=said.get("name"), check=lambda t: (None if re.fullmatch(r"[a-z][a-z0-9_]{0,30}", t) else "Small letters and numbers only, like test") or (f"There is one called {t} already." if any(r[1] == t for r in rows) else None))
        busy = look(ui, "sh", "-c", "ss -Hltn | awk '{print $4}' | sed 's/.*://'")[1].split() + [r[2] for r in rows]
        port = w.ask("Port", "At which port?", next(str(p) for p in range(5433, 5500) if str(p) not in busy), given=said.get("port"), check=lambda t: is_port(t) or (f"Port {t} is in use." if t in busy else None))
        v = versions[-1]
        carry_out(ui, f"Make a second PostgreSQL called {name}?", [Run(f"pg_createcluster {v} {name} -p {port}", undo=f"pg_dropcluster --stop {v} {name}"), Run(f"systemctl daemon-reload; systemctl enable -q --now postgresql@{v}-{name}", undo=f"systemctl disable -q --now postgresql@{v}-{name}")],
                  f"The PostgreSQL {name} runs at port {port}. To use SQL there: sudo -u postgres psql -p {port}", ["It has its own databases, users and settings, in the folder " + f"/etc/postgresql/{v}/{name}.", "The other jobs of j++ work with the first one."])
        return
    v, name = what.split()
    r = next(r for r in more if (r[0], r[1]) == (v, name))
    on = r[3].startswith("online")
    unit = f"postgresql@{v}-{name}"
    do = w.pick("What now", [("sql", "Type SQL there"), ("toggle", "Stop it" if on else "Start it"), ("restart", "Restart it"), ("remove", "Delete it, with all its databases")])
    if do == "sql":
        ui.interactive(f"cd / && runuser -u postgres -- psql -p {r[2]}", root=True, wait=False, note="Type SQL and end with ;   Type \\q to come back.")
    elif do == "remove":
        carry_out(ui, f"Delete the PostgreSQL {name}?", [Run(f"install -d -m 700 /var/backups/jpp/databases && cd / && set -o pipefail && runuser -u postgres -- pg_dumpall -p {r[2]} | gzip > /var/backups/jpp/databases/{name}-everything-{time.strftime('%Y%m%d-%H%M%S')}.gz", fine=not on, timeout=3600), Run(f"pg_dropcluster --stop {v} {name}")], f"{name} is gone.", ["All its databases are deleted." + (" They are backed up first." if on else " It is off, so there is NO backup.")], level=2, name=name, undoable=False)
    else:
        verb = "restart" if do == "restart" else "stop" if on else "start"
        carry_out(ui, f"{verb.capitalize()} the PostgreSQL {name}?", [Run(f"systemctl {verb} {unit}", undo=f"systemctl {'start' if verb == 'stop' else 'stop' if verb == 'start' else 'restart'} {unit}")], f"{name} {'is off' if verb == 'stop' else 'runs'}.")


# ---------- back to the version of before ----------

@action("db.downgrade")
@guided("Go back to the version of before", "Which one", "Which version")
def downgrade(ui, w, target=None, **said):
    """After an update that made trouble. Debian keeps every version it ever had at snapshot.debian.org."""
    db = engine(ui, w)
    main = {"mariadb": "mariadb-server", "mysql": "mysql-server"}.get(db.service) or next((p for p in look(ui, "sh", "-c", "dpkg-query -W -f '${Package} ${db:Status-Abbrev}\\n' 'postgresql-[0-9]*' | awk '$2==\"ii\"{print $1}' | grep -E '^postgresql-[0-9]+$' | tail -1")[1].split()), "postgresql")
    ok, out = look(ui, "sh", "-c", "for f in $(ls -tr /var/log/apt/history.log*); do case $f in *.gz) zcat $f;; *) cat $f;; esac; done", root=True)
    now = look(ui, "dpkg-query", "-W", "-f", "${Version}", main)[1].strip()
    past, when = [], ""
    for block in out.split("\n\n"):
        d = re.search(r"Start-Date: (\S+)", block)
        for old, new in re.findall(rf"(?:^|[\s,]){re.escape(main)}:\w+ \((\S+), (\S+?)\)", block):
            past.append((old, new, d.group(1) if d else ""))
    known = [v for v in re.findall(r"\|\s*(\S+)\s*\|", look(ui, "apt-cache", "madison", main)[1]) if v != now]
    options = list(dict.fromkeys([p[0] for p in reversed(past) if p[0] != now] + known))
    if not options:
        ui.page("Back to the version of before", f"{db.name} has version {now}. It was never updated on this server, and Debian offers no other version here.\n\nTo go back to a moment before a change, type: bring back a copy of the files, or: restore a database.")
        return
    v = w.pick("Which version", [(o, f"{o}" + next((f"   it was here until {d}" for a, b, d in past if a == o), "   Debian has it now")) for o in options])
    when = next((d for a, b, d in past if a == v), "")
    # everything of this server that came with the same version goes back together
    same = [p for p in look(ui, "sh", "-c", f"dpkg-query -W -f '${{Package}} ${{Version}} ${{db:Status-Abbrev}}\\n' | awk '$2==\"{now}\" && $3==\"ii\"{{print $1}}'")[1].split()]
    pins = " ".join(f"{p}={v}" for p in same or [main])
    code = (re.findall(r"(?m)^VERSION_CODENAME=(\S+)", read(ui, "/etc/os-release") or "") or ["trixie"])[0]
    src = "/etc/apt/sources.list.d/jpp-snapshot.list"
    plan = [Run(f"install -d -m 700 /var/backups/jpp/databases && set -o pipefail && ({'cd / && runuser -u postgres -- pg_dumpall' if db.kind == 'postgres' else db.dump + ' --all-databases --single-transaction --routines --events'}) | gzip > /var/backups/jpp/databases/everything-{time.strftime('%Y%m%d-%H%M%S')}.gz", show="back up every database first", timeout=7200)]
    fetch = v not in known and when
    if fetch:
        day = when.replace("-", "") + "T000000Z"
        plan += [Run(f"printf '%s\\n' 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/{day} {code} main' 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian-security/{day} {code}-security main' > {src} && apt-get update -q", undo=f"rm -f {src}; apt-get update -q", show=f"take the old version from snapshot.debian.org, as of {when}", timeout=600)]
    plan += [Run(f"DEBIAN_FRONTEND=noninteractive apt-get install -y --allow-downgrades {pins}", timeout=1800, show=f"apt-get install {main}={v} and what belongs to it")]
    if fetch:
        plan.append(Run(f"rm -f {src}; apt-get update -q", fine=True, timeout=600))
    plan += [Run(f"apt-mark hold {' '.join(same or [main])}", undo=f"apt-mark unhold {' '.join(same or [main])}", show="keep it, so the next update doesn't bring the new one again"), Run(f"systemctl restart {databases.units(db)}", timeout=300)]
    carry_out(ui, f"Go back to {db.name} {v}?", plan, f"{db.name} {v} is back. It stays at this version: no updates come until you type: let {main} update again", [f"Now it is {now}.", dbserver.STOPS, "Everything is backed up first.", "It also gets no security updates meanwhile. Don't stay there for long."] + (["Going back over a big step (like 11 to 10) damages the files. This only goes back within the same one."] if v.split(":")[-1].split(".")[0] == now.split(":")[-1].split(".")[0] else ["THIS IS A BIG STEP BACK. The files of the newer version can't be read by the older one: rather put the old backup into a fresh server."]), level=2, name=db.service, undoable=False)


# ---------- rules for one database user ----------

def hba_first(ui, db, name, lines):
    """pg_hba.conf with these lines for one user before all others. The first line that fits counts."""
    path = os.path.dirname(dbserver.folder_of(db)) + "/pg_hba.conf"
    text = "".join(ln for ln in (read(ui, path) or "").splitlines(True) if not re.search(rf"# j\+\+: rule for {re.escape(name)} *$", ln))
    return [Put(path, "".join(f"{ln}   # j++: rule for {name}\n" for ln in lines) + text), Run("systemctl reload postgresql", undo="systemctl reload postgresql")]


@action("dbuser.rules")
@guided("Rules for one database user", "Which user", "What", "How much")
def user_rules(ui, w, target=None, **said):
    from .databases import account, remember, user
    typed = re.sub(rf"\b{re.escape(str(said.get('dbuser') or target or ''))}\b", " ", getattr(ui, "whole", "").lower())
    db = engine(ui, w, user=said.get("dbuser") or target, service=said.get("server"))
    name = user(ui, w, db, said.get("dbuser") or target)
    my = db.kind == "mysql"
    guess = next((what for words, what in (("per hour", "queries"), ("connections", "most"), ("encrypted", "tls"), ("days", "expire"), ("admin", "admin"), ("from", "from")) if words in typed), None)
    what = w.pick("What", [("from", "Where they may connect from"), ("tls", "They must use an encrypted connection"), ("expire", "Their password runs out" + ("" if my else " on a day")), ("most", "Most connections at the same time")] + ([("queries", "Most questions in an hour")] if my else []) +
                  [("admin", "Make them an administrator of the database server"), ("free", "Take all these rules away again")], given=guess if my or guess != "queries" else None)
    keep, back = remember(ui, db, name)
    who, n = account(ui, db, name), re.search(r"\b(\d+)\b", re.sub(r"\d+(?:\.\d+){3}\S*", "", typed))
    lines, plan = [], []
    if what == "from":
        found = re.search(r"\d+(?:\.\d+){3}(?:/\d+)?", typed)
        where = w.ask("How much", "From which address, or network? Like 10.0.0.5 or 10.0.0.0/24. Nothing: only from this server.", optional=True, given=found.group() if found else None, check=is_address)
        if my:
            to = "localhost" if not where else str(ipaddress.ip_network(where, strict=False).with_netmask) if "/" in where else where
            if any(a.endswith(f"@{lit(to)}") for a in who):
                ui.say(f"{name} may connect from {where or 'this server'} already.")
                return
            plan = [sql(db, f"RENAME USER {who[0]} TO {lit(name)}@{lit(to)};", undo=f"RENAME USER {lit(name)}@{lit(to)} TO {who[0]};")]
        else:
            plan = hba_first(ui, db, name, ([f"host all {db.ident(name)} {where if '/' in where else where + '/32'} scram-sha-256"] if where else []) + [f"host all {db.ident(name)} all reject"])
        done, title = f"{name} can connect from {where or 'this server'}, and from nowhere else.", f"Let {name} connect only from {where or 'this server'}?"
        lines = ["The database server must listen there, and its port must be open: type let other servers use the database"] if where else []
    elif what == "tls":
        plan = [sql(db, f"ALTER USER {a} REQUIRE SSL;") for a in who] if my else hba_first(ui, db, name, [f"hostnossl all {db.ident(name)} all reject"])
        done, title = f"{name} must use an encrypted connection now.", f"Only encrypted connections for {name}?"
        lines = [f"Programs that log in as {name} without encryption stop working" + (", also on this server." if my else "."), "Is encryption on? Type: are database connections encrypted"]
    elif what == "expire":
        days = w.ask("How much", "After how many days?", "90", given=n.group(1) if n else None, check=is_number(1, 3650))
        day = time.strftime("%Y-%m-%d", time.localtime(time.time() + int(days) * 86400))
        plan = [sql(db, f"ALTER USER {a} PASSWORD EXPIRE INTERVAL {days} DAY;") for a in who] if my else [sql(db, f"ALTER USER {who[0]} VALID UNTIL {lit(day)};", undo=f"ALTER USER {who[0]} VALID UNTIL 'infinity';")]
        done, title = f"The password of {name} must be new every {days} days." if my else f"The password of {name} counts until {day}.", f"Let the password of {name} run out?"
        lines = [f"When it runs out, programs that log in as {name} can't work until it is new. Type then: change password of database user {name}"]
    elif what in ("most", "queries"):
        most = w.ask("How much", "How many connections at the same time?" if what == "most" else "How many questions in an hour?", "10" if what == "most" else "1000", given=n.group(1) if n else None, check=is_number(1, 10_000_000))
        old = "" if my else ask(ui, db, f"SELECT rolconnlimit FROM pg_roles WHERE rolname = {lit(name)};")[0][0]
        plan = [sql(db, f"ALTER USER {a} WITH {'MAX_USER_CONNECTIONS' if what == 'most' else 'MAX_QUERIES_PER_HOUR'} {most};") for a in who] if my else [sql(db, f"ALTER ROLE {who[0]} CONNECTION LIMIT {most};", undo=f"ALTER ROLE {who[0]} CONNECTION LIMIT {old};")]
        done = f"{name} may have {most} connections at the same time." if what == "most" else f"{name} may ask {most} questions in an hour."
        title = f"Limit {name}?"
    elif what == "admin":
        plan = [sql(db, f"GRANT ALL PRIVILEGES ON *.* TO {a} WITH GRANT OPTION;", undo=f"REVOKE ALL PRIVILEGES, GRANT OPTION FROM {a};") for a in who] if my else [sql(db, f"ALTER ROLE {who[0]} SUPERUSER CREATEDB CREATEROLE;", undo=f"ALTER ROLE {who[0]} NOSUPERUSER NOCREATEDB NOCREATEROLE;")]
        done, title = f"{name} is an administrator of {db.name} now.", f"Make {name} an administrator of {db.name}?"
        lines = [f"{name} may then read, change and delete every database, and make and remove users."] + (["Undo takes all rights away. Give the database they had again then."] if my else [])
    else:
        plan = [sql(db, f"ALTER USER {a} REQUIRE NONE WITH MAX_USER_CONNECTIONS 0 MAX_QUERIES_PER_HOUR 0;") for a in who] + [sql(db, f"ALTER USER {a} PASSWORD EXPIRE NEVER;") for a in who] if my else \
            [sql(db, f"ALTER ROLE {who[0]} CONNECTION LIMIT -1 VALID UNTIL 'infinity';"), *hba_first(ui, db, name, [])]
        done, title = f"No rules for {name} any more.", f"Take the rules of {name} away?"
        lines = ["Their rights and their password stay."]
    if my and what in ("tls", "expire", "most", "queries", "free"):             # one file remembers all of it
        keep.undo = [back]
        plan = [keep] + plan
    carry_out(ui, title, plan, done, lines)


@action("db.secure")
def secure(ui, target=None, **said):
    """Nobody without a name, nobody without a password, no test database, no administrator from outside."""
    db = engine(ui, service=target)
    plan, found = [], []
    if db.kind == "mysql":
        for u, h in ask(ui, db, "SELECT User, Host FROM mysql.user WHERE User = '';"):
            found.append(f"Anybody may log in without a name, from {h}. That goes.")
            plan.append(sql(db, f"DROP USER ''@{lit(h)};"))
        for u, h in ask(ui, db, "SELECT User, Host FROM mysql.user WHERE User = 'root' AND Host NOT IN ('localhost', '127.0.0.1', '::1');"):
            found.append(f"The administrator root may log in from {h}. That goes. On this server root still can.")
            plan.append(sql(db, f"DROP USER 'root'@{lit(h)};"))
        if any(r[0] == "test" for r in databases.databases(ui, db)):
            safe = f"{databases.BACKUPS}/test-before-secure-{time.strftime('%Y%m%d-%H%M%S')}.sql.gz"
            found.append(f"There is a database called test, which anybody may use. It is saved in {safe}, then it goes.")
            plan += databases.dump_steps(db, "test", safe) + [sql(db, "DROP DATABASE test;", undo=f"{' '.join(db.cmd())} -e 'CREATE DATABASE test' && {databases.fill(db, 'test', safe)}")]
        bare = [r[0] for r in ask(ui, db, "SELECT DISTINCT User FROM mysql.user WHERE authentication_string = '' AND plugin IN ('mysql_native_password', '') AND User NOT IN ('', 'root', 'mysql', 'mariadb.sys', 'PUBLIC');")]
    else:
        bare = [r[0] for r in ask(ui, db, "SELECT rolname FROM pg_authid WHERE rolcanlogin AND rolpassword IS NULL AND rolname <> 'postgres';")]
        trust = [ln for ln in (read(ui, os.path.dirname(dbserver.folder_of(db)) + "/pg_hba.conf") or "").splitlines() if re.match(r"\s*host\w*\s.*\btrust\b", ln)]
        found += [f"Without a password from the network: {' '.join(ln.split())}. That line goes to scram-sha-256." for ln in trust]
        if trust:
            path = os.path.dirname(dbserver.folder_of(db)) + "/pg_hba.conf"
            plan += [Put(path, re.sub(r"(?m)^(\s*host\w*\s.*?)\btrust\b", r"\1scram-sha-256", read(ui, path) or "")), Run("systemctl reload postgresql", undo="systemctl reload postgresql")]
    note = [f"Without a password: {', '.join(bare)}. Type: change password of database user {bare[0]}"] if bare else []
    if not plan:
        ui.page(f"Is {db.name} safe?", "\n".join(note or [f"{db.name} is as safe as a new one should be: nobody without a name, no test database, and the administrator only from this server.", "", "More to do: type who may connect to the database, or: encrypt the connections to the database"]))
        return
    carry_out(ui, f"Make {db.name} safe?", plan, f"{db.name} is safe now.", found + note)
