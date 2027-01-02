"""The jobs that were still without proof, on a fresh server; the second server is peer1."""
from gapkit import *
import areas_data
PEER=os.environ["JPP_PEER"]; areas_data.PEER=PEER; areas_data.peer()
far=f"ssh -o BatchMode=yes root@{PEER} "
def fmy(line,db=""): return sh(far+f"mariadb -NB {db}",data=line,ok=False)
maria("CREATE DATABASE IF NOT EXISTS gapa; CREATE TABLE IF NOT EXISTS gapa.t (id INT PRIMARY KEY, n INT); REPLACE INTO gapa.t VALUES (1,1),(2,2); CREATE DATABASE IF NOT EXISTS gapb; CREATE TABLE IF NOT EXISTS gapb.t (id INT PRIMARY KEY, n INT); REPLACE INTO gapb.t VALUES (1,1);")
def sizelim():
    do("db.sizelimit","?MariaDB","gapb","1","can only read"); maria("CREATE TABLE gapb.big (x LONGBLOB); INSERT INTO gapb.big SELECT REPEAT('x',3000000); CREATE USER IF NOT EXISTS lim@localhost IDENTIFIED BY 'Lim-Word-1'; GRANT ALL ON gapb.* TO lim@localhost; ANALYZE TABLE gapb.big;"); sh("systemctl start jpp-dbmeasure.service"); time.sleep(1)
    w=lambda l: sh(f"mariadb -ulim -pLim-Word-1 -NB gapb -e '{l}'",ok=False); out=w("insert into t values (50,50)"); assert re.search("(?i)denied",out),"over the limit and still writes: "+out
    eq(w("select count(*) from t"),"1"); maria("DROP TABLE gapb.big;"); sh("systemctl start jpp-dbmeasure.service"); eq(w("insert into t values (50,50)"),"","smaller again")
ck("db.sizelimit","over the limit programs can only read, smaller again they write",sizelim)
def copyfiles():
    ui=do("dbfiles.backup","?MariaDB",fails=True); print(ui.text[-900:]); maria("INSERT INTO gapa.t VALUES (99,99);"); do("dbfiles.restore","?MariaDB","?everything"); eq(maria("SELECT COUNT(*) FROM gapa.t WHERE id=99;").strip(),"0"); eq(maria("SELECT COUNT(*) FROM gapa.t WHERE id=1;").strip(),"1")
ck("dbfiles.restore","everything is as it was when the copy was made",copyfiles)
def tfar():
    fmy("DROP DATABASE IF EXISTS farland; CREATE DATABASE farland; CREATE TABLE farland.goods (id INT, n VARCHAR(20)) CHARACTER SET utf8mb4; INSERT INTO farland.goods VALUES (1,'kaese'),(2,'brot');"); do("db.tablefar","?MariaDB","?peer1","farland","goods","gapa"); eq(maria("SELECT COUNT(*) FROM gapa.goods;").strip(),"2"); undo(); assert "goods" not in maria("SHOW TABLES FROM gapa;")
ck("db.tablefar","the table arrives whole, and undo takes it away",tfar)
def cset():
    maria("SET GLOBAL innodb_io_capacity=321;"); ui=do("db.comparesettings","?MariaDB",fails=True); has(ui.pages[-1][1],"innodb_io_capacity","321"); maria("SET GLOBAL innodb_io_capacity=200;")
ck("db.comparesettings","the one setting that differs is shown",cset)
def tords():
    fmy("DROP DATABASE IF EXISTS gapcloud; CREATE USER IF NOT EXISTS admin@'%' IDENTIFIED BY 'Ad-Word-123'; GRANT ALL ON *.* TO admin@'%' WITH GRANT OPTION;"); sh(far+"\"printf '[mysqld]\\nbind-address=0.0.0.0\\n' > /etc/mysql/mariadb.conf.d/99-qa.cnf; systemctl restart mariadb\""); ui=do("db.tords","gapa",PEER,"admin","Ad-Word-123","gapcloud",fails=True); print(ui.text[-1200:]); eq(fmy("SELECT COUNT(*) FROM gapcloud.t;").strip(),maria("SELECT COUNT(*) FROM gapa.t;").strip())
ck("db.tords","the database is at the other address, with all rows",tords)
def osend(): ui=do("own.send","The one server in the list",fails=True); print(ui.text[-600:]); has(sh(far+"cat /etc/jpp/servers.json",ok=False),"peer1")
ck("own.send","the settings arrive on the other server",osend)
def cloud():
    sh("mkdir -p /srv/dav; systemd-run -q --unit=davserver rclone serve webdav /srv/dav --addr 127.0.0.1:8733 --user anita --pass Soup-1234; sleep 1"); do("connect cloud storage","Nextcloud","store","http://127.0.0.1:8733/","anita","Soup-1234",fails=True); do("db.backup","gapa",fails=True); ui=do("db.cloud","?store","backups/databases","Every day","05:00",fails=True); print(ui.text[-1200:]); sh("systemctl start jpp-dbcloud.service"); l=sh("find /srv/dav -type f"); print(l); assert ".gz" in l
ck("db.cloud","the backups of the databases are in the cloud storage",cloud)
def ldap():
    sh("DEBIAN_FRONTEND=noninteractive dpkg-reconfigure slapd >/dev/null 2>&1; systemctl start slapd",ok=False); print(sh("slapcat 2>/dev/null | head -5; slapcat | grep ^dn",ok=False)); ui=do("dbguard.ldap","?PostgreSQL","ldap://127.0.0.1","ou=people,dc=nodomain","OpenLDAP","127.0.0.0/8",fails=True); print(ui.text[-1300:]); has(sh("grep -r ldap /etc/postgresql/17/main/pg_hba.conf",ok=False),"ldap"); eq(pg("SELECT 1;").strip(),"1"); undo(); assert "ldapserver" not in sh("cat /etc/postgresql/17/main/pg_hba.conf")
ck("dbguard.ldap","PostgreSQL asks the company server, others still get in, undo",ldap)
def bstop():
    sh("mkdir -p /srv/bt"); [sh(f"head -c 3000000 /dev/urandom > /srv/bt/f{i}") for i in range(3)]; do("backup.new","Folders that I choose","/srv/bt","Every day","03:00","?This server","?7","?bt",fails=True); sh("mkdir -p /etc/systemd/system/jpp-backup-bt.service.d; printf '[Service]\\nExecStartPre=/bin/sleep 25\\n' > /etc/systemd/system/jpp-backup-bt.service.d/slow.conf; systemctl daemon-reload; systemctl start --no-block jpp-backup-bt.service"); time.sleep(1); act=sh("systemctl is-active jpp-backup-bt.service",ok=False).strip(); ui=do("backup.stop",fails=True); print(act,ui.text[-500:]); assert act=="activating",act; assert sh("systemctl is-active jpp-backup-bt.service",ok=False).strip() in("inactive","failed")
ck("backup.stop","a running backup is stopped",bstop)
def root_():
    do("dbset.root","?MariaDB","Top-Secret-77","Top-Secret-77",fails=True); eq(sh("mariadb -uroot -pTop-Secret-77 -h127.0.0.1 -NBe 'select 5' 2>&1; su -s /bin/sh nobody -c \"mariadb -uroot -pTop-Secret-77 -NBe 'select 6'\" 2>&1",ok=False).split()[-1],"6"); eq(maria("SELECT 7;").strip(),"7","root without a password"); undo(); assert "denied" in sh("su -s /bin/sh nobody -c \"mariadb -uroot -pTop-Secret-77 -NBe 'select 6'\" 2>&1",ok=False).lower()
ck("dbset.root","MariaDB: the password works, root of the server needs none, undo",root_)
def rootp(): do("dbset.root","?PostgreSQL","Top-Secret-78","Top-Secret-78",fails=True); eq(sh("PGPASSWORD=Top-Secret-78 psql -h 127.0.0.1 -U postgres -XAtc 'select 6' 2>&1",ok=False).strip(),"6")
ck("dbset.root","PostgreSQL: the password works",rootp)
def logins(): do("dbset.logins","?MariaDB",fails=True); print(maria("SHOW VARIABLES LIKE 'server_audit%';")); eq(maria("SELECT @@server_audit_logging;").strip(),"1"); sh("mariadb -unobodyx -px -e 1",ok=False); has(sh("cat /var/log/mysql/audit.log"),"nobodyx"); undo(); eq(maria("SHOW VARIABLES LIKE 'server_audit_logging';").split()[-1:] in([],["OFF"]),True)
ck("dbset.logins","MariaDB: a login that failed is written down, undo stops it",logins)
print("THE END")
