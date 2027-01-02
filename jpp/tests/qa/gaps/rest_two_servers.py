"""The jobs that were still without proof, on a fresh server; the second server is peer1."""
from gapkit import *
import areas_data
PEER=os.environ["JPP_PEER"]; areas_data.PEER=PEER; areas_data.peer()
far=f"ssh -o BatchMode=yes root@{PEER} "
def fmy(line,db=""): return sh(far+f"mariadb -NB {db}",data=line,ok=False)
maria("CREATE DATABASE IF NOT EXISTS gapa; CREATE TABLE IF NOT EXISTS gapa.t (id INT PRIMARY KEY, n INT); REPLACE INTO gapa.t VALUES (1,1),(2,2); CREATE DATABASE IF NOT EXISTS gapb; CREATE TABLE IF NOT EXISTS gapb.t (id INT PRIMARY KEY, n INT); REPLACE INTO gapb.t VALUES (1,1);")
def tfar():
    fmy("DROP DATABASE IF EXISTS farland; CREATE DATABASE farland; CREATE TABLE farland.goods (id INT, n VARCHAR(20)) CHARACTER SET utf8mb4; INSERT INTO farland.goods VALUES (1,'kaese'),(2,'brot');"); do("db.tablefar","?MariaDB","?peer1","farland","?goods","gapa"); eq(maria("SELECT COUNT(*) FROM gapa.goods;").strip(),"2"); undo(); assert "goods" not in maria("SHOW TABLES FROM gapa;")
ck("db.tablefar","the table arrives whole, and undo takes it away",tfar)
def tords():
    fmy("DROP DATABASE IF EXISTS gapcloud; CREATE USER IF NOT EXISTS admin@'%' IDENTIFIED BY 'Ad-Word-123'; GRANT ALL ON *.* TO admin@'%' WITH GRANT OPTION;"); sh(far+"\"printf '[mysqld]\\nbind-address=0.0.0.0\\n' > /etc/mysql/mariadb.conf.d/99-qa.cnf; systemctl restart mariadb\""); ui=do("db.tords","?MariaDB","gapa",PEER,"admin","Ad-Word-123","gapcloud",fails=True); print(ui.text[-1200:]); eq(fmy("SELECT COUNT(*) FROM gapcloud.t;").strip(),maria("SELECT COUNT(*) FROM gapa.t;").strip())
ck("db.tords","the database is at the other address, with all rows",tords)
def osend(): ui=do("own.send","The one server in the list","-",fails=True); print(ui.text[-600:]); has(sh(far+"cat /etc/jpp/servers.json",ok=False),"peer1")
ck("own.send","the settings arrive on the other server",osend)
def cloud():
    sh("mkdir -p /srv/dav; systemd-run -q --unit=davserver rclone serve webdav /srv/dav --addr 127.0.0.1:8733 --user anita --pass Soup-1234; sleep 1"); do("connect cloud storage","Nextcloud","store","http://127.0.0.1:8733/","anita","Soup-1234",fails=True); do("db.backup","?MariaDB","gapa",fails=True); ui=do("db.cloud","?store","backups/databases","Every day","05:00","Yes, now",fails=True); print(ui.text[-1200:]); sh("systemctl start jpp-dbcloud.service"); l=sh("find /srv/dav -type f"); print(l); assert ".gz" in l
ck("db.cloud","the backups of the databases are in the cloud storage",cloud)
print("THE END")
