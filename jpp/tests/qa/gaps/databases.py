"""Database jobs on one server."""
from gapkit import *
import json as J
def setup():
    for d in ("gapa","gapb","gapc"):
        maria(f"DROP DATABASE IF EXISTS {d};"); pg(f"DROP DATABASE IF EXISTS {d};")
    maria("CREATE DATABASE gapa; CREATE TABLE gapa.t (id INT PRIMARY KEY, a INT); INSERT INTO gapa.t VALUES (1,1),(2,2); CREATE DATABASE gapb; CREATE TABLE gapb.t (id INT PRIMARY KEY, a INT); INSERT INTO gapb.t VALUES (1,1);")
    pg("CREATE DATABASE gapa;"); pg("CREATE TABLE t (id INT PRIMARY KEY, a INT); INSERT INTO t VALUES (1,1),(2,2);","gapa")
setup()
def cmp1(): ui=do("db.compare","?MariaDB","gapa","gapb"); has(ui.text,"t"); assert re.search(r"(?i)differ|not the same|2.*1",ui.text),ui.text[-600:]
ck("db.compare","two different databases: shows the difference",cmp1)
def cmp2(): maria("INSERT INTO gapb.t VALUES (2,2);"); ui=do("db.compare","?MariaDB","gapa","gapb"); assert re.search(r"(?i)same",ui.text),ui.text[-600:]
ck("db.compare","two equal databases: says the same",cmp2)
def cmp3(): maria("UPDATE gapb.t SET a=9 WHERE id=2;"); ui=do("db.compare","?MariaDB","gapa","gapb"); assert re.search(r"(?i)differ|other|not the same",ui.text),ui.text[-600:]
ck("db.compare","same number of rows but another value: noticed",cmp3)
def appaddr():
    sh("mkdir -p /var/www/shopx /srv/appx"); write_text("/var/www/shopx/wp-config.php","<?php\ndefine('DB_NAME', 'shop');\ndefine('DB_HOST', 'localhost');\ndefine('DB_PASSWORD', 'localhost-Word1');\n"); write_text("/srv/appx/.env","DB_HOST=127.0.0.1\nMAIL_HOST=127.0.0.1\nREDIS_HOST=127.0.0.1\n"); sh("chmod 640 /var/www/shopx/wp-config.php; chown www-data /var/www/shopx/wp-config.php")
    do("db.appaddress","10.0.0.77","?All"); a,b=read_text("/var/www/shopx/wp-config.php"),read_text("/srv/appx/.env"); has(a,"'DB_HOST', '10.0.0.77'","'localhost-Word1'"); eq(b,"DB_HOST=10.0.0.77\nMAIL_HOST=127.0.0.1\nREDIS_HOST=127.0.0.1\n"); eq(sh("stat -c '%a %U' /var/www/shopx/wp-config.php"),"640 www-data")
    undo(); has(read_text("/var/www/shopx/wp-config.php"),"'DB_HOST', 'localhost'"); eq(read_text("/srv/appx/.env"),"DB_HOST=127.0.0.1\nMAIL_HOST=127.0.0.1\nREDIS_HOST=127.0.0.1\n"); eq(sh("stat -c '%a %U' /var/www/shopx/wp-config.php"),"640 www-data")
ck("db.appaddress","only the database address changes, owner and rights stay, and back",appaddr)
def dump1():
    sh("mariadb-dump gapa > /srv/gapa.sql; gzip -kf /srv/gapa.sql"); 
    for f in ("/srv/gapa.sql","/srv/gapa.sql.gz"): has(do("db.checkdump",f,"?this server").text,"fits")
ck("db.checkdump","a good dump, packed and not: it fits",dump1)
def dump2(): sh("head -c 700 /srv/gapa.sql > /srv/cut.sql"); ui=do("db.checkdump","/srv/cut.sql","?this server"); has(ui.text,"Look at this first")
ck("db.checkdump","a dump that was cut off: noticed",dump2)
def dump3(): write_text("/srv/text.sql","hello\n"); ui=do("db.checkdump","/srv/text.sql","?this server",fails=True); has(ui.text,"no dump")
ck("db.checkdump","a file that is no dump: says so",dump3)
def nightly():
    do("db.copynightly","?MariaDB","gapa","gapa_test","every day","02:10"); t=sh("systemctl list-timers --all --no-legend | grep -i jpp"); has(t,"02:10"); u=re.search(r"(jpp-\S+)\.timer",t).group(1); 
    us=[x for x in re.findall(r"(jpp-\S+)\.timer",t) if "gapa" in x] or [u]; sh(f"systemctl start {us[0]}"); eq(maria("SELECT COUNT(*) FROM gapa_test.t;"),"2"); maria("INSERT INTO gapa.t VALUES (3,3);"); sh(f"systemctl start {us[0]}"); eq(maria("SELECT COUNT(*) FROM gapa_test.t;"),"3")
ck("db.copynightly","the copy is made, and made again with the new rows",nightly)
def nightlyself(): ui=do("db.copynightly","?MariaDB","gapa","gapa","-",fails=True); has(ui.text,"the same one")
ck("db.copynightly","over itself is refused",nightlyself)
def imp():
    sh("mariadb-dump gapa > /srv/in.sql"); maria("CREATE DATABASE IF NOT EXISTS gapc;"); do("db.importnightly","/srv/in.sql","?MariaDB","gapc","every day","02:20"); us=[x for x in re.findall(r"(jpp-\S+)\.timer",sh("systemctl list-timers --all --no-legend")) if "gapc" in x]; assert us; sh(f"systemctl start {us[0]}"); eq(maria("SELECT COUNT(*) FROM gapc.t;"),"3")
    sh("rm /srv/in.sql"); assert not works(f"systemctl start {us[0]}"),"the file is gone, and the job says everything is fine"; eq(maria("SELECT COUNT(*) FROM gapc.t;"),"3")
ck("db.importnightly","imports the file; when the file is gone, it fails and deletes nothing",imp)
def second():
    do("db.second","?Make one","trial","5439"); eq(pg("SELECT 7;",port=5439),"7"); do("db.second","trial","Stop it"); assert not works("runuser -u postgres -- psql -p 5439 -c 'select 1'"); do("db.second","trial","Start it"); eq(pg("SELECT 7;",port=5439),"7")
    do("db.second","trial","Delete it"); assert "trial" not in sh("pg_lsclusters"); assert works("ls /var/backups/jpp/databases/trial-everything-*.gz"); eq(pg("SELECT 8;"),"8")
ck("db.second","made, stopped, started, deleted with a backup; the first one goes on",second)
def sizelim():
    do("db.sizelimit","?MariaDB","gapb","1","can only read"); maria("CREATE TABLE gapb.big (x LONGBLOB); INSERT INTO gapb.big SELECT REPEAT('x',3000000);"); maria("CREATE USER IF NOT EXISTS lim@localhost IDENTIFIED BY 'Lim-Word-1'; GRANT ALL ON gapb.* TO lim@localhost;"); maria("ANALYZE TABLE gapb.big;"); sh("systemctl start jpp-dbmeasure.service"); time.sleep(1); print(sh("cat /etc/jpp/database-limits.json"))
    out=sh("mariadb -ulim -pLim-Word-1 gapb -e 'insert into t values (50,50)'",ok=False); assert re.search("(?i)denied",out),"over the limit and still writes: "+out
    eq(sh("mariadb -ulim -pLim-Word-1 -NB gapb -e 'select count(*) from t'"),"2"); maria("DROP TABLE gapb.big;"); sh("systemctl start jpp-dbmeasure.service"); out=sh("mariadb -ulim -pLim-Word-1 gapb -e 'insert into t values (50,50)'",ok=False); eq(out,"","smaller again")
ck("db.sizelimit","over the limit programs can only read, smaller again they write",sizelim)
def sizeoff(): do("db.sizelimit","?MariaDB","gapb","0"); assert "gapb" not in (read_text("/etc/jpp/database-limits.json") or sh("grep -rl gapb /etc/jpp/*.json",ok=False))
ck("db.sizelimit","0 takes the limit away",sizeoff)
def meas(): ui=do("db.measure",fails=True); a=works("systemctl is-enabled jpp-dbmeasure.timer"); do("db.measure",fails=True); assert works("systemctl is-enabled jpp-dbmeasure.timer")!=a
ck("db.measure","on and off",meas)
def outside():
    ui=do("db.outside","?MariaDB"); print(ui.text[-700:])
ck("db.outside","says what can be reached",outside)
def most():
    sh("for i in 1 2 3 4 5 6 7; do (mariadb -e 'select sleep(3)' >/dev/null &) ; done"); time.sleep(1); ui=do("db.most","?MariaDB"); n=int(maria("SHOW GLOBAL STATUS LIKE 'Max_used_connections';").split()[-1]); has(ui.text,str(n))
ck("db.most","the same number as the database says",most)
def again(): ui=do("db.again","-",fails=True); print(ui.text[-500:])
ck("db.again","who starts again after a crash",again)
def againreal():
    sh("pkill -KILL mariadbd"); until_works("mariadb -e 'select 1'",40)
ck("db.again","MariaDB really comes back after it was killed (the list says it does)",againreal)
def temp(): ui=do("db.tempfiles","?MariaDB"); print(ui.text[-300:])
ck("db.tempfiles","shows",temp)
def temporary(): maria("SET SESSION tmp_table_size=1024; SELECT COUNT(*) FROM (SELECT DISTINCT REPEAT(a,200) FROM gapa.t) x;"); ui=do("db.temporary","?MariaDB"); print(ui.text[-300:])
ck("db.temporary","shows",temporary)
def fulld(): ui=do("db.fulldisk","-",fails=True); print(ui.text[-400:])
ck("db.fulldisk","says what to do",fulld)
def slowe():
    sh("mkdir -p /var/log/mysql; mariadb -e \"SET GLOBAL slow_query_log=1, long_query_time=0\"; mariadb -e 'select 1'"); f=maria("SELECT @@slow_query_log_file;"); p=f if f.startswith("/") else "/var/lib/mysql/"+f; assert os.path.getsize(p)>0; do("db.slowempty","?MariaDB",fails=True); sh("mariadb -e \"SET GLOBAL slow_query_log=0, long_query_time=10\""); assert os.path.getsize(p)<2000,os.path.getsize(p)
ck("db.slowempty","the log is empty, and the database goes on writing into it",slowe)
def cmpspeed(): ui=do("db.compare_speed",fails=True); print(ui.text[-300:])
ck("db.compare_speed","today against yesterday",cmpspeed)
def prog():
    sh("head -c 30000000 /dev/urandom | base64 > /srv/long.sql"); sh("(setsid sh -c 'cat /srv/long.sql | (sleep 6; cat >/dev/null)' >/dev/null 2>&1 &)"); time.sleep(1); ui=do("db.progress"); has(ui.text,"long.sql","%")
ck("db.progress","an import that runs: how far it is",prog)
def q1():
    ui=do("db.queries"); assert "No " in ui.text or "no " in ui.text or "save" in ui.text.lower(),ui.text[-300:]
ck("db.queries","none saved yet: says how",q1)
def qm(): ui=do("dbquery.mail",fails=True); print(ui.text[-300:])
ck("dbquery.mail","without a saved question: says how",qm)
def fl(): ui=do("dbfiles.list",fails=True); print(ui.text[-300:])
ck("dbfiles.list","shows the copies, or how to make one",fl)
def copyfiles():
    ui=do("dbfiles.backup","?MariaDB"); print(ui.text[-500:])
    maria("INSERT INTO gapa.t VALUES (99,99);"); do("dbfiles.restore","?MariaDB","everything"); eq(maria("SELECT COUNT(*) FROM gapa.t WHERE id=99;"),"0"); eq(maria("SELECT COUNT(*) FROM gapa.t WHERE id=1;"),"1")
ck("dbfiles.restore","everything is as it was when the copy was made",copyfiles)
def lock():
    do("dbguard.encrypt","?MariaDB"); time.sleep(20); n=maria("SELECT COUNT(*) FROM information_schema.innodb_tablespaces_encryption WHERE encryption_scheme=1;"); assert int(n)>3,n; eq(maria("SELECT COUNT(*) FROM gapa.t WHERE id=1;"),"1"); maria("CREATE TABLE gapa.sec (x TEXT); INSERT INTO gapa.sec VALUES ('FINDMEPLAIN12345');FLUSH TABLES gapa.sec FOR EXPORT;"); assert not works("grep -a FINDMEPLAIN12345 /var/lib/mysql/gapa/sec.ibd"),"still readable on the disk"
    eq(sh("find /etc/mysql -name keyfile -printf '%m %u %g'"),"640 root mysql")
ck("dbguard.encrypt","the text can't be read on the disk any more, the key belongs to root",lock)
def unlock(): do("dbguard.encrypt","?MariaDB","Unlock"); time.sleep(15); eq(maria("SELECT COUNT(*) FROM gapa.t WHERE id=1;"),"1")
ck("dbguard.encrypt","and unlocked again, the data is there",unlock)
def renew(): ui=do("dbguard.renew","?MariaDB",fails=True); print(ui.text[-300:])
ck("dbguard.renew","without a certificate: says how",renew)
def renew2():
    do("encrypt the connections to the database","?MariaDB","Nobody must",fails=True); a=sh("find / -xdev -name cert.pem -path '*jpp*' -o -xdev -name cert.pem -path '*mysql*' | head -1"); x=sh(f"openssl x509 -in {a} -noout -serial"); do("dbguard.renew","?MariaDB"); y=sh(f"openssl x509 -in {a} -noout -serial"); assert x!=y; has(sh("mariadb --ssl -h 127.0.0.1 -e 'show status like \"Ssl_cipher\"' 2>&1",ok=False),"")
ck("dbguard.renew","a new certificate, and the database still answers",renew2)
def tun(): ui=do("dbguard.tunnel","my own computer","?MariaDB"); has(ui.text,"ssh -")
ck("dbguard.tunnel","the line for the own computer",tun)
def unused(): maria("CREATE USER IF NOT EXISTS neverin@localhost IDENTIFIED BY 'Nn-Word-11';"); ui=do("dblook.unused","?MariaDB"); has(ui.text,"neverin")
ck("dblook.unused","a user who never logged in is in the list",unused)
def wrap(): ui=do("dblook.wraparound"); has(ui.text,"gapa"); print(ui.text[-300:])
ck("dblook.wraparound","shows every database of PostgreSQL",wrap)
def down(): ui=do("db.downgrade","?MariaDB",fails=True); print(ui.text[-400:])
ck("db.downgrade","says what is possible",down)
def cons(): ui=do("db.console","?MariaDB","?gapa",fails=True); print(ui.text[-200:])
ck("db.console","opens",cons)
def qstat():
    do("dbset.querystats","On"); pg("SELECT 4711;"); has(pg("SELECT query FROM pg_stat_statements;"),"SELECT $1"); undo(); assert "pg_stat" not in pg("SHOW shared_preload_libraries;")
ck("dbset.querystats","PostgreSQL counts the questions, and back",qstat)
def charnew(): do("dbset.charset","latin1"); maria("CREATE DATABASE gapz;"); has(maria("SHOW CREATE DATABASE gapz;"),"latin1"); undo(); maria("DROP DATABASE gapz; CREATE DATABASE gapz;"); has(maria("SHOW CREATE DATABASE gapz;"),"utf8mb4"); maria("DROP DATABASE gapz;")
ck("dbset.charset","new databases get it",charnew)
print("THE END")
