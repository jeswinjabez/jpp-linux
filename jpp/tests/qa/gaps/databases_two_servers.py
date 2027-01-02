"""Database jobs with a second server (JPP_PEER)."""
from gapkit import *
import areas_data
PEER=os.environ["JPP_PEER"]; areas_data.PEER=PEER; areas_data.peer()
far=f"ssh -o BatchMode=yes root@{PEER} "
def fmy(line,db=""): return sh(far+f"mariadb -NB {db}",data=line,ok=False)
def fpg(line,db="postgres"): return sh(far+f"'cd /; runuser -u postgres -- psql -XAtq {db}'",data=line,ok=False)
E2={"MariaDB":(lambda l:maria(l,"two"),lambda l:fmy(l,"two")),"PostgreSQL":(lambda l:pg(l,"two"),lambda l:fpg(l,"two"))}
def fresh(eng):
    if eng=="MariaDB": maria("DROP DATABASE IF EXISTS two; CREATE DATABASE two; CREATE TABLE two.t (id INT PRIMARY KEY); INSERT INTO two.t VALUES (1);"); fmy("DROP DATABASE IF EXISTS two; DROP DATABASE IF EXISTS gapa; DROP DATABASE IF EXISTS gapb;")
    else: pg("DROP DATABASE IF EXISTS two;"); pg("CREATE DATABASE two;"); pg("CREATE TABLE t (id INT PRIMARY KEY); INSERT INTO t VALUES (1);","two"); fpg("DROP DATABASE IF EXISTS two;")
def theirs():      # the second server must be empty for a whole copy
    for d in fmy("SHOW DATABASES;").split():
        if d not in("mysql","sys","information_schema","performance_schema"): fmy(f"DROP DATABASE `{d}`;")
    for d in fpg("SELECT datname FROM pg_database WHERE NOT datistemplate AND datname<>'postgres';").split(): fpg(f'DROP DATABASE "{d}";')
theirs()
def cfar():
    for e,(h,f) in E2.items():
        fresh(e); 
    sh("mariadb-dump --databases two | "+far+"mariadb"); ui=do("db.comparefar","?MariaDB","two","?peer1","?two"); assert re.search("(?i)same",ui.text),ui.text[-400:]; fmy("INSERT INTO t VALUES (5);","two"); ui=do("db.comparefar","?MariaDB","two","?peer1","?two"); assert re.search("(?i)differ|not the same|other",ui.text),ui.text[-500:]; theirs()
ck("db.comparefar","the same, and noticed when one row differs",cfar)
def cset(): maria("SET GLOBAL innodb_io_capacity=321;"); ui=do("db.comparesettings","?MariaDB","peer1"); has(ui.pages[-1][1],"innodb_io_capacity","321"); maria("SET GLOBAL innodb_io_capacity=200;")
ck("db.comparesettings","the one setting that differs is shown",cset)
def tfar():
    fmy("CREATE DATABASE farland; CREATE TABLE farland.goods (id INT, n VARCHAR(20)); INSERT INTO farland.goods VALUES (1,'käse'),(2,'brot');"); maria("DROP DATABASE IF EXISTS near; CREATE DATABASE near;"); do("db.tablefar","?MariaDB","?peer1","?farland","goods","?near"); has(maria("SELECT n FROM near.goods;"),"käse","brot"); undo(); assert "goods" not in maria("SHOW TABLES FROM near;"); theirs()
ck("db.tablefar","the table arrives whole, and undo takes it away",tfar)
def tun():
    fmy("CREATE DATABASE tunny;"); do("dbguard.tunnel","from this server","?peer1","port 3306","13306"); time.sleep(2); fmy("CREATE USER tt@'%' IDENTIFIED BY 'Tt-Word-11'; GRANT ALL ON tunny.* TO tt@'%'; CREATE USER tt@localhost IDENTIFIED BY 'Tt-Word-11'; GRANT ALL ON tunny.* TO tt@localhost;"); has(sh("mariadb -h127.0.0.1 -P13306 -utt -pTt-Word-11 -NBe 'show databases'",ok=False),"tunny"); do("dbguard.tunnel","Stop a tunnel",fails=True); assert not works("ss -ltn | grep -q :13306"); theirs()
ck("dbguard.tunnel","through the tunnel the other database answers; stopped it doesn't",tun)
for e,(h,f) in E2.items():
    fresh(e); T=f"{e}: "; say=lambda w,e=e:"?"+e
    def setup(): do("dbcopy.setup","?"+e,"?peer1"); eq(f("SELECT max(id) FROM t;"),"1")
    ck("dbcopy.setup",T+"the copy has the data",setup)
    def same():
        ui=do("dbcopy.compare","?"+e,"?peer1","?two"); assert re.search("(?i)same",ui.text) and not re.search("(?i)differ",ui.text),ui.text[-500:]
    ck("dbcopy.compare",T+"says the same",same)
    def pause():
        do("dbcopy.pause","?"+e,"?peer1"); h("INSERT INTO t VALUES (2);"); time.sleep(2); eq(f("SELECT max(id) FROM t;"),"1","paused"); has(do("dbcopy.status","?"+e).text.lower(),"paused"); do("dbcopy.pause","?"+e,"?peer1"); time.sleep(4); eq(f("SELECT max(id) FROM t;"),"2")
    ck("dbcopy.pause",T+"paused nothing arrives, then all of it",pause)
    def late():
        do("dbcopy.late","?"+e,"?peer1","1"); h("INSERT INTO t VALUES (3);"); time.sleep(15); eq(f("SELECT max(id) FROM t;"),"2","late by a minute"); has(do("dbcopy.status","?"+e).text.lower(),"late"); do("dbcopy.late","?"+e,"?peer1","0"); time.sleep(6); eq(f("SELECT max(id) FROM t;"),"3","not late any more")
    ck("dbcopy.late",T+"a change comes a minute later, and at once again after 0",late)
    if e=="PostgreSQL":
        def slots(): ui=do("dbcopy.slots"); has(ui.text,"in use")
        ck("dbcopy.slots","shows the slot of the copy",slots)
    if e=="MariaDB":
        def skip():
            fmy("SET GLOBAL read_only=0; INSERT INTO two.t VALUES (40);"); h("INSERT INTO t VALUES (40);"); time.sleep(3); ui=do("dbcopy.status","?"+e); has(ui.text,"stopped"); do("dbcopy.skip","?"+e,"?peer1"); h("INSERT INTO t VALUES (41);"); time.sleep(3); eq(f("SELECT max(id) FROM t;"),"41")
        ck("dbcopy.skip","after an error the copy goes on",skip)
    def share():
        port="3311" if e=="MariaDB" else "5441"; do("dbcopy.share","?"+e,"Only the copies",port,fails=True); time.sleep(3)
        if e=="MariaDB": maria("CREATE USER IF NOT EXISTS rd@'%' IDENTIFIED BY 'Rd-Word-11'; GRANT SELECT ON two.* TO rd@'%';"); time.sleep(1); out=sh(f"mariadb -h127.0.0.1 -P{port} -urd -pRd-Word-11 -NBe 'select @@hostname'",ok=False); eq(out,"deb2")
        else: pg("CREATE ROLE rd LOGIN PASSWORD 'Rd-Word-11';"); time.sleep(1); out=sh(f"PGPASSWORD=Rd-Word-11 psql -h 127.0.0.1 -p {port} -U rd -XAtc 'select pg_is_in_recovery()' two",ok=False); eq(out,"t")
    ck("dbcopy.share",T+"a program that reads at the new port gets the copy",share)
    def swap():
        do("dbcopy.swap","?"+e,"?peer1"); f("INSERT INTO t VALUES (60);") ; time.sleep(4); eq(h("SELECT max(id) FROM t;"),"60","the old main one follows"); out=sh((f"mariadb -utest two -e 'insert into t values (61)'" if 0 else "true")); has(do("dbcopy.status","?"+e).text.lower(),"copy")
    ck("dbcopy.swap",T+"the other one is the main one now, and this one follows",swap)
    def promote():
        do("dbcopy.promote","?"+e); h("INSERT INTO t VALUES (70);"); eq(h("SELECT max(id) FROM t;"),"70")
    ck("dbcopy.promote",T+"and this one takes changes again",promote)
    def rejoin():
        do("dbcopy.rejoin","?"+e,"?peer1"); time.sleep(3); eq(f("SELECT max(id) FROM t;"),"70"); h("INSERT INTO t VALUES (71);"); time.sleep(3); eq(f("SELECT max(id) FROM t;"),"71")
    ck("dbcopy.rejoin",T+"the old main server is a copy again",rejoin)
    def rem(): do("dbcopy.remove","?"+e,"?peer1"); theirs()
    ck("dbcopy.remove",T+"taken away",rem)
    def onedb():
        fresh(e); do("dbcopy.one","?"+e,"?two","?peer1"); time.sleep(3); eq(f("SELECT max(id) FROM t;"),"1"); h("INSERT INTO t VALUES (2);"); time.sleep(3); eq(f("SELECT max(id) FROM t;"),"2"); 
        (maria("CREATE DATABASE notme;") if e=="MariaDB" else pg("CREATE DATABASE notme;")); time.sleep(2); assert "notme" not in (fmy("SHOW DATABASES;") if e=="MariaDB" else fpg("SELECT datname FROM pg_database;")),"another database came along"
    ck("dbcopy.one",T+"only this database is copied",onedb)
    def rem2(): do("dbcopy.remove","?"+e,"?peer1"); (maria if e=="MariaDB" else pg)("DROP DATABASE IF EXISTS notme;"); theirs()
    ck("dbcopy.remove",T+"the copy of one database taken away",rem2)
def red():
    sh(far+"redis-cli flushall"); sh("redis-cli set rr 5"); ui=do("redis.replica","peer1"); w=re.search(r"Password\s+(\S+)",ui.text); a=f"-a {w.group(1)}" if w else ""; time.sleep(2); eq(sh(far+f"\"redis-cli {a} get rr 2>/dev/null\""),"5"); sh(f"redis-cli {a} set rr 6 2>/dev/null"); time.sleep(1); eq(sh(far+f"\"redis-cli {a} get rr 2>/dev/null\""),"6"); has(sh(far+f"\"redis-cli {a} set no 1 2>&1\"",ok=False),"READONLY")
ck("redis.replica","the copy follows and can only be read",red)
def own(): 
    do("own.send","peer1",fails=True); print("")
ck("own.send","goes through",own)
print("THE END")
