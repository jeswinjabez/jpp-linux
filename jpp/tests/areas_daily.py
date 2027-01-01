"""What SREs, database people, DevOps engineers and Linux admins do every day and no other test does: mostly looking, and checked with plain Linux."""
import glob
import json
import os
import re
import subprocess
import time

from really import do, eq, gone, has, person, read_text, sh, test, undo, until_works, works, write_text
from robot import Robot

F = "/srv/daily"


def see(job, *answers):
    """Open something that only shows, and press Esc at every other question."""
    ui = Robot("esc", list(answers))
    ui.run_action(job)
    text = "\n".join(ui.log)
    assert not ui.crash, f"{job}: {ui.crash}\n{text}"
    assert text.strip() and not re.search(r"(?m)^fail ", text), f"{job}:\n{text}"
    return text


def folder():
    sh(f"rm -rf {F}; mkdir -p {F}/box/deep; seq 100 > {F}/numbers.txt; printf 'pear\\napple\\npear\\nfig\\n' > {F}/fruit.txt; head -c 3000000 /dev/urandom > {F}/big.bin; cp {F}/fruit.txt {F}/box/deep/again.txt")


# ---------- is it healthy? ----------

@test()
def looks_that_need_no_answer():
    """Every one of them has to say something that Linux says too."""
    for job, *parts in (("sys.uptime", "Running for"), ("disks.inodes", "/"), ("disks.free", "/"), ("disks.list", ""), ("updates.reboot", ""), ("server.restarts", ""), ("logs.kernel", ""), ("logs.boot", ""), ("logs.errors", ""), ("sys.time", sh("date +%Y")),
                        ("proc.cpu", ""), ("proc.mem", ""), ("proc.tree", "systemd"), ("users.who", ""), ("admin.log", ""), ("admin.list", "root"), ("admin.rules", "root"), ("net.use", "eth0"), ("net.connected", ""), ("net.routes", sh("ip route show default | awk '{print $3}'")),
                        ("net.ports", ""), ("net.dns", sh("awk '/^nameserver/ {print $2; exit}' /etc/resolv.conf")), ("net.ip", sh("hostname -I | cut -d' ' -f1")), ("sec.last", ""), ("sec.failed", ""), ("updates.history", ""), ("check.open", ""), ("updates.installed", sh("apt-mark showmanual | sort | head -1")),
                        ("services.all", "cron"), ("alerts.seen", ""), ("disks.swap", ""), ("modules.list", ""), ("usb.list", ""), ("armor.list", ""), ("env.list", ""), ("hosts.list", "localhost"), ("sys.hardware", "")):
        has(see(job), *parts)


@test()
def the_disk():
    folder()
    has(do("disk.programs").text, "")
    has(do("disk.speed", "?/").text, "MB")
    has(do("disk.forecast", "?Yes, from now on").text, "")
    assert do("disk.forecast").text.strip()
    has(do("disks.busy").text, "")
    has(do("find the biggest files").text, "")
    has(do(f"how big is {F}").text, "box")


@test()
def a_report():
    before = set(glob.glob("/root/*report*")) | set(glob.glob("/tmp/*report*"))
    ui = do("report.create", "?Yes", "?root")
    now = set(glob.glob("/root/*report*")) | set(glob.glob("/tmp/*report*"))
    assert now - before or "report" in ui.text.lower(), ui.text


# ---------- programs and services ----------

@test()
def end_a_program():
    sh("pkill -f '[s]leep 9876'", ok=False)
    p = subprocess.Popen(["sleep", "987654"])
    do("proc.close", "sleep 987654", "sleep 987654")
    p.wait(10)
    p = subprocess.Popen(["bash", "-c", "exec -a stubborn sleep 987655"])
    time.sleep(0.5)
    do("proc.kill", "stubborn", "stubborn")
    p.wait(10)


@test()
def the_failed_mark():
    unit = "/etc/systemd/system/fails.service"
    write_text(unit, "[Service]\nExecStart=/bin/false\n")
    sh("systemctl daemon-reload; systemctl start fails; sleep 1", ok=False)
    has(sh("systemctl --failed --plain"), "fails")
    has(do("services.failed", "?fails").text, "fails")
    do("services.clear", "?fails")
    assert "fails" not in sh("systemctl --failed --plain")
    sh(f"rm {unit}; systemctl daemon-reload")


@test()
def files_a_program_has_open():
    p = subprocess.Popen(["tail", "-f", "/etc/services"], stdout=subprocess.DEVNULL)
    try:
        has(do("proc.files", "tail").text, "/etc/services")
    finally:
        p.kill()
        p.wait()


@test()
def search_the_logs():
    sh("logger -t shopapp 'timeout while asking 10.0.0.7'; sleep 0.5; journalctl --sync")
    has(do("logs.search", "timeout while", "?Any").text, "asking 10.0.0.7")
    has(do("show the logs of cron").text, "ron")


# ---------- the network ----------

@test()
def ask_the_network():
    way = sh("ip route show default | awk '{print $3}'")
    has(do("net.ping", way).text, way)
    has(do("net.ping", "127.0.0.1").text, "ms")
    assert do("net.route", way).text.strip()
    sh("grep -q daily.test /etc/hosts || echo '127.0.0.1 daily.test' >> /etc/hosts")
    has(do("net.lookup", "daily.test").text, "127.0.0.1")
    sh("sed -i /daily.test/d /etc/hosts || (sed /daily.test/d /etc/hosts > /tmp/h; cat /tmp/h > /etc/hosts)", ok=False)
    has(do("net.cardspeed", "eth0").text, "eth0")
    has(do("net.porthere", "22").text, "22") if works("ss -Hltn 'sport = :22' | grep -q .") else None
    assert do("net.all").text.strip()
    assert do("net.public", fails=True).text.strip()


@test("curl")
def what_a_website_answers():
    p = subprocess.Popen(["python3", "-m", "http.server", "8099", "--directory", "/srv"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        until_works("curl -s http://127.0.0.1:8099/ >/dev/null", 10)
        has(do("net.headers", "http://127.0.0.1:8099/").text, "200")
        has(see("net.port", "8099"), "python3")
        do("net.freeport", "8099")
        p.wait(10)
    finally:
        p.kill()
        p.wait()


@test()
def restart_the_network():
    ui = do("net.restart", fails=True)
    assert ui.text.strip()
    until_works("ip route show default | grep -q .", 20)


# ---------- people ----------

@test()
def look_at_people():
    person("hanna")
    sh("groupadd -f daily; usermod -aG daily hanna")
    has(do("who is in the group daily").text, "hanna")
    has(do("which groups is hanna in", "?hanna").text, "daily")
    gone("hanna")
    sh("groupdel daily", ok=False)


@test()
def a_key_of_my_own():
    kept = {f: read_text(f) for f in glob.glob("/root/.ssh/id_*")}
    for f in kept:
        os.remove(f)
    try:
        do("keys.make", "?", "?")
        assert glob.glob("/root/.ssh/id_*.pub"), "there is no key"
        has(read_text(glob.glob("/root/.ssh/id_*.pub")[0]), "ssh-")
    finally:
        for f in glob.glob("/root/.ssh/id_*"):
            os.remove(f)
        for f, text in kept.items():
            write_text(f, text)
            os.chmod(f, 0o600)


@test()
def a_short_name():
    do("shell.alias", "?Add", "?Make", "ll9", "ls -la --color")
    has(sh("bash -ic 'alias ll9' 2>/dev/null"), "ls -la --color")
    undo()
    assert not works("bash -ic 'alias ll9' 2>/dev/null")


# ---------- files ----------

@test()
def work_with_text_files():
    folder()
    has(do("text.last", f"{F}/numbers.txt", "5").text, "96", "100")
    has(do("text.first", f"{F}/numbers.txt", "5").text, "1", "5")
    has(do("text.count", f"{F}/numbers.txt").text, "100")
    do("text.sort", f"{F}/fruit.txt", "A to Z", "In the file itself")
    eq(read_text(f"{F}/fruit.txt").split()[0], "apple")
    do("text.replace", f"{F}/fruit.txt", "pear", "plum")
    assert "pear" not in read_text(f"{F}/fruit.txt") and "plum" in read_text(f"{F}/fruit.txt")
    undo()
    has(read_text(f"{F}/fruit.txt"), "pear")
    has(do("files.recent").text, "fruit.txt")
    has(do("files.text", "apple", F).text, "fruit.txt")
    has(do("files.find", "again.txt").text, "deep")


@test()
def pack_a_folder():
    folder()
    do("zip.make", f"{F}/box", "?")
    do("zip.tar", f"{F}/box", "?")
    made = sh(f"find {F} -maxdepth 1 -name 'box*' -type f").split()
    eq(len(made), 2, str(made))
    has(sh(f"tar tzf {next(m for m in made if 'tar' in m)}"), "box/deep/again.txt")
    for m in made:
        has(do("zip.look", m).text, "box")
    sh(f"rm -rf {F}/box")
    do("zip.extract", next(m for m in made if "tar" in m))
    assert works(f"find {F}/box -name again.txt | grep -q .")


# ---------- software ----------

@test("apt:sl")
def a_downloaded_package():
    sh("cd /tmp && rm -f sl_*.deb && apt-get download -q sl")
    deb = glob.glob("/tmp/sl_*.deb")[0]
    do("updates.file", deb)
    assert works("dpkg -s sl")
    sh("apt-get remove -y -q sl")


@test("apt:sl")
def find_software():
    has(do("updates.find", "type sl by mistake").text, "sl")
    has(do("updates.about", "bash").text, sh("dpkg-query -W -f '${Version}' bash"))
    has(do("updates.what", "?").text, "") if works("apt list --upgradable 2>/dev/null | grep -q '\\['") else None


@test()
def the_next_debian():
    assert do("debian.upgrade", fails=True, no=True).text.strip()


# ---------- containers ----------

@test("docker")
def look_at_containers():
    sh("docker rm -f daily", ok=False)
    image = next(i for i in sh("docker images --format '{{.Repository}}:{{.Tag}}'").split() if "nginx" in i)
    sh(f"docker run -d --name daily -p 8097:80 {image}")
    try:
        until_works("curl -s http://127.0.0.1:8097/ >/dev/null", 20)
        sh("curl -s http://127.0.0.1:8097/nothing-there >/dev/null")
        has(do("apps.ports", "daily").text, "8097")
        has(do("apps.details", "daily").text, "daily")
        has(do("apps.use").text, "daily")
        has(do("apps.search", "?daily", "nothing-there", "?daily").text, "nothing-there")
        has(do("images.size", image).text, "MB")
        assert do("apps.space").text.strip()
        has(do("apps.events").text, "daily")
        do("apps.stop", "daily")
        has(do("apps.why", "daily").text, "daily")
    finally:
        sh("docker rm -f daily", ok=False)


# ---------- web ----------

@test(["nginx", "curl"])
def look_at_the_visits():
    sh("systemctl start nginx; for i in 1 2 3; do curl -s http://127.0.0.1/ >/dev/null; done; curl -s http://127.0.0.1/not-here >/dev/null")
    has(do("sitelogs.top").text, "/not-here")
    has(do("sitelogs.visitors").text, "127.0.0.1")
    has(do("sitelogs.codes").text, "404")
    has(do("web.check").text, "")
    assert do("web.errorlog").text.strip()


# ---------- MariaDB and PostgreSQL ----------

def my(sql):
    return sh(f"mariadb -NB <<'E'\n{sql}\nE")


def pg(sql, db="postgres"):
    return sh(f"su postgres -c \"psql -qAt {db}\" <<'E'\n{sql}\nE")


def both():
    if not works("mariadb -NBe 'select count(*) from dailyshop.orders' | grep -qx 50[01]"):             # a test that failed may have left less
        my("drop database if exists dailyshop; create database if not exists dailyshop; use dailyshop; create table orders (id int primary key auto_increment, what varchar(40), price decimal(8,2)); insert into orders (what, price) select concat('thing ', seq), seq from seq_1_to_500;")
    if not works("su postgres -c 'psql -lqtA' | grep -q ^dailycrm"):
        pg("create database dailycrm")
        pg("create table deals (id serial primary key, what text); insert into deals (what) select 'deal '||g from generate_series(1, 500) g;", "dailycrm")


@test(["mariadb", "psql"])
def look_at_the_databases():
    both()
    for job, *parts in (("db.status", "MariaDB", "PostgreSQL"), ("db.list", "dailyshop", "dailycrm"), ("db.logs", ""), ("db.busy", ""), ("db.connected", ""), ("dblook.failed", ""), ("db.running", ""), ("db.slow", ""), ("db.blockers", ""), ("dblook.deadlocks", ""), ("dblook.hit", "%"),
                        ("dblook.often", ""), ("dblook.encrypted", ""), ("dblook.transactions", ""), ("db.persecond", ""), ("db.whomay", ""), ("db.memory", ""), ("dbset.check", ""), ("db.settings", ""), ("db.took", ""), ("dbaudit.show", ""), ("db.why", ""), ("db.advice", "")):
        text = see(job)
        for server in ("MariaDB", "PostgreSQL") if "Which database server" in text else ():
            text += see(job, server)
        has(text, *parts)


@test(["mariadb", "psql"])
def settings_of_the_databases():
    both()
    for job, server, value, ask, want in (("dbset.longest", "PostgreSQL", "45", lambda: pg("show statement_timeout"), "45s"), ("dbset.sortmem", "PostgreSQL", "9", lambda: pg("show work_mem"), "9MB"), ("dbset.idle", "MariaDB", "60", lambda: my("select @@global.wait_timeout"), "3600"),
                                          ("dbset.slowlimit", "MariaDB", "3", lambda: my("select @@global.long_query_time"), "3.000000"), ("dbset.autovacuum", "PostgreSQL", "Often", lambda: pg("show autovacuum_vacuum_scale_factor"), "0.05")):
        before = ask()
        do(job, f"?{server}", value)
        until_works("mariadb -e 'select 1' && su postgres -c 'psql -c \"select 1\"'", 30)
        eq(ask(), want, job)
        undo()
        until_works("mariadb -e 'select 1' && su postgres -c 'psql -c \"select 1\"'", 30)
        until = time.time() + 5
        while ask() != before and time.time() < until:
            time.sleep(0.3)
        eq(ask(), before, f"undo of {job}")


@test(["mariadb", "psql"])
def port_and_address_of_the_database():
    both()
    do("dbset.port", "?MariaDB", "3399")
    until_works("mariadb -NBe 'select @@port' | grep -q 3399", 30)
    undo()
    until_works("mariadb -NBe 'select @@port' | grep -q 3306", 30)
    before = pg("show listen_addresses")
    do("dbset.listen", "?PostgreSQL", "At every address")
    until_works("ss -Hltn 'sport = :5432' | grep -qF -e '0.0.0.0:5432' -e '*:5432'", 30)
    undo()
    until_works("su postgres -c 'psql -c \"select 1\"'", 30)
    eq(pg("show listen_addresses"), before)


@test(["mariadb", "psql"])
def a_database_from_start_to_end():
    both()
    sh("mariadb -e 'drop database if exists dailynew; drop database if exists dailyold'")
    do("db.createas", "?MariaDB", "dailynew", "utf8mb4", "?", "?")
    has(my("select default_character_set_name from information_schema.schemata where schema_name='dailynew'"), "utf8mb4")
    my("create table dailynew.t (id int); insert into dailynew.t values (7);")
    do("db.rename", "?MariaDB", "dailynew", "dailyold")
    eq(my("select id from dailyold.t"), "7")
    do("db.structure", "?MariaDB", "dailyold")
    do("db.backup", "?MariaDB", "dailyold")
    has(do("db.backups").text, "dailyold")
    has(do("dbbackup.check", "dailyold").text, "")
    my("drop table dailyold.t")
    do("dbbackup.table", "?dailyold", "?t", "?back", "?In")
    my("drop database dailyold")


@test(["mariadb", "psql"])
def tables_as_files():
    both()
    folder()
    do("dbtable.export", "?MariaDB", "?dailyshop", "?orders ", f"{F}/orders.sql.gz")
    has(sh(f"zcat {F}/orders.sql.gz"), "thing 500")
    for kind, end in (("CSV", "csv"), ("JSON", "json"), ("Excel", "xlsx")):
        do("dbtable.sheet", "?MariaDB", "?dailyshop", "?orders ", kind, f"{F}/orders.{end}")
        assert os.path.getsize(f"{F}/orders.{end}") > 1000, end
    eq(len(json.load(open(f"{F}/orders.json"))), 500)
    my("drop table if exists dailyshop.copied")
    do("db.importrows", f"{F}/orders.csv", "?MariaDB", "?dailyshop", "copied")
    eq(my("select count(*) from dailyshop.copied"), "500")
    my("drop table dailyshop.copied")


@test(["mariadb", "psql"])
def end_connections():
    both()
    p = subprocess.Popen("mariadb -e 'select sleep(371)'", shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    until_works("mariadb -NBe \"select count(*) from information_schema.processlist where info like 'select sleep(371)'\" | grep -q 1", 10)
    has(do("db.running", "?MariaDB", "-").text, "sleep(371)")
    do("db.running", "?MariaDB", "sleep(371)")
    p.wait(15)


@test(["mariadb", "psql"])
def safety_of_the_databases():
    both()
    sh("mariadb -e 'create database if not exists test'")
    do("db.secure", "?MariaDB")
    assert not works("mariadb -e 'use test'")
    do("dbset.passrules", "?On", "?Turn", "12", "?")
    has(my("show plugins"), "password_check")
    undo()
    do("dbguard.guessers", "?On", "?Turn", "5", "?")
    assert works("fail2ban-client status | grep -qi -e maria -e mysql -e postgres"), sh("fail2ban-client status", ok=False)
    undo()


@test(["mariadb", "psql"])
def saved_questions_and_speed():
    both()
    sh("rm -f /etc/jpp/database-questions.json", ok=False)
    do("dbquery.save", "?MariaDB", "?dailyshop", "select count(*) from orders", "how-many-orders")
    has(do("dbquery.run", "how-many").text, "Tables in dailyshop", "orders")                 # it opens the database, with the question in its line
    do("dbquery.remove", "?how-many")
    has(do("db.benchmark", "?MariaDB", "4", "?").text, "")
    do("db.weekly", "?MariaDB", "?Every week", "?Sunday", "?")
    has(sh("systemctl list-timers --all --no-pager"), "jpp")
    undo()


@test(["mariadb", "psql"])
def every_change_is_saved():
    both()
    if not works("mariadb -NBe 'select @@log_bin' | grep -q 1"):
        do("dbtime.setup", "?MariaDB")
    until_works("mariadb -NBe 'select @@log_bin' | grep -q 1", 60)
    assert do("dbtime.state").text.strip()
    time.sleep(2)
    mark = sh("date '+%Y-%m-%d %H:%M:%S'")
    time.sleep(2)
    my("delete from dailyshop.orders where id > 100")
    do("dbtime.restore", "?MariaDB", "?dailyshop", mark, "?new", "?another")
    names = my("show databases").split()
    back = [n for n in names if n.startswith("dailyshop") and n != "dailyshop"]
    eq(my(f"select count(*) from {back[0] if back else 'dailyshop'}.orders"), "500")
    for n in back:
        my(f"drop database `{n}`")
    my("drop database dailyshop")


@test(["mariadb", "psql"])
def from_one_kind_to_the_other():
    both()
    my("delete from dailyshop.orders where id > 100")
    if works("su postgres -c 'psql -lqtA' | grep -q ^dailypg"):
        pg("drop database dailypg")
    do("db.convert", "?dailyshop", "dailypg")
    eq(pg("select count(*) from orders", "dailypg"), my("select count(*) from dailyshop.orders"))
    pg("drop database dailypg")


@test("redis-cli")
def redis_back_and_forth():
    sh("redis-cli set daily one")
    has(do("redis.status").text, "")
    do("redis.backup")
    sh("redis-cli set daily two")
    do("redis.restore", "?")
    eq(sh("redis-cli get daily"), "one")
    sh("redis-cli del daily")


@test()
def more_looks():
    for job, *parts in (("services.slowboot", ""), ("services.wrong", ""), ("sys.timeservers", ""), ("fw.log", ""), ("history.undo", ""), ("files.open", ""), ("sys.syncnow", ""), ("disks.fsck", "")):
        ui = Robot("esc", [])
        ui.run_action(job)
        assert not ui.crash and "\n".join(ui.log).strip(), f"{job}: {ui.crash}"
        has("\n".join(ui.log), *parts)
    has(do("status of the service cron").text, "cron")
    has(do("net.lookupat", "debian.org", "192.0.2.1", fails=True).text, "no answer")


@test("fail2ban-client")
def let_an_address_in_again():
    until_works("fail2ban-client status sshd", 20)
    sh("fail2ban-client set sshd banip 192.0.2.77")
    do("ban.free", "192.0.2.77")
    assert "192.0.2.77" not in sh("fail2ban-client status sshd")


@test()
def language_of_the_server():
    do("sys.language", "de_DE.UTF-8")
    has(read_text("/etc/default/locale"), "de_DE.UTF-8")
    undo()
    assert "de_DE" not in read_text("/etc/default/locale")


@test()
def my_own_password():
    person("hanna")
    do("pass.force", "hanna")
    has(sh("chage -l hanna"), "password must be changed")
    undo()
    gone("hanna")


@test(["mariadb", "psql"])
def more_about_databases():
    both()
    has(see("report.daily"), "By mail")
    assert see("db.growth") and see("db.charts", "?The last day")
    has(do("db.faster", "?MariaDB", "?Another one", "SELECT * FROM orders WHERE price = 77", "?dailyshop", "?-", fails=True).text, "price")
    p = subprocess.Popen("mariadb dailyshop -e 'select sleep(372)'", shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    until_works("mariadb -NBe \"select count(*) from information_schema.processlist where info like 'select sleep(372)'\" | grep -q 1", 10)
    do("db.endconn", "?MariaDB", "?dailyshop")
    p.wait(15)


@test(["mariadb", "psql"])
def the_administrator_and_what_is_written_down():
    both()
    do("dbset.querystats", "?PostgreSQL", "On")
    until_works("su postgres -c \"psql -qAtc 'show shared_preload_libraries'\" | grep -q pg_stat_statements", 40)
    do("dbaudit.set", "?MariaDB", "Everything, also reading")
    my("select count(*) from dailyshop.orders")
    has(see("dbaudit.show"), "orders")
    undo()
    do("dbset.binlogdays", "?MariaDB", "5")
    eq(my("select @@global.expire_logs_days"), "5.000000")
    undo()


@test(["mariadb", "psql"])
def files_and_backups_of_the_server():
    both()
    do("dbfiles.backup", "?MariaDB", "?Everything")
    do("db.backup", "?MariaDB", "?dailyshop")
    mine = max(glob.glob("/var/backups/**/dailyshop*", recursive=True), key=os.path.getmtime)
    do("dbbackup.remove", os.path.basename(mine))
    assert not os.path.exists(mine)


@test("psql")
def a_pool_of_connections():
    both()
    do("dbguard.pool", "6432", "20", "Only programs", "After each transaction")
    until_works("ss -Hltn 'sport = :6432' | grep -q .", 20)
    sh("cd /tmp; runuser -u postgres -- psql -qc \"DROP ROLE IF EXISTS swimmer\" -c \"CREATE ROLE swimmer LOGIN PASSWORD 'Swim-Word-7'\"")
    base = sh("cd /tmp; runuser -u postgres -- psql -Atc \"SELECT datname FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres' LIMIT 1\"") or "postgres"
    eq(sh(f"PGPASSWORD=Swim-Word-7 psql -h 127.0.0.1 -p 6432 -U swimmer -d {base} -Atc 'SELECT 7'"), "7")
    assert not works(f"PGPASSWORD=wrong psql -h 127.0.0.1 -p 6432 -U swimmer -d {base} -Atc 'SELECT 7'")
    has(do("dbguard.pool", "See how").text, "swimmer")
    do("dbguard.pool", "Turn it off")
    assert not works("systemctl is-active -q pgbouncer")


@test()
def a_file_and_a_service_over_there():
    """Needs a second server: JPP_PEER=ADDRESS, root may log in there with the key."""
    peer = os.environ.get("JPP_PEER")
    if not peer:
        return
    known = json.loads(read_text("/etc/jpp/servers.json")) if os.path.exists("/etc/jpp/servers.json") else []
    name = next((x["name"] for x in known if x["host"] == peer), "")            # another test may have added it, with its own name
    if not name:
        name = "daily2"
        do("servers.add", peer, name, "root", "22", "", "?No")
    there = "?" + name
    folder()
    do("servers.copy", f"{F}/fruit.txt", there, "/tmp", "-")
    eq(sh(f"ssh -o BatchMode=yes root@{peer} cat /tmp/fruit.txt"), read_text(f"{F}/fruit.txt").strip())
    was = sh(f"ssh -o BatchMode=yes root@{peer} systemctl show -p MainPID --value cron")
    do("servers.service", "cron", there, "-")
    assert sh(f"ssh -o BatchMode=yes root@{peer} systemctl show -p MainPID --value cron") != was
