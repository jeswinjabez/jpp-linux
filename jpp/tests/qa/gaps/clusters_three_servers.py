"""Clusters of three servers, for real, with a server that fails. JPP_CLUSTER="this second third" are their addresses."""
from gapkit import *
A,B2,C2=os.environ.get("JPP_CLUSTER","172.17.0.2 172.17.0.3 172.17.0.4").split(); NET=A.rsplit(".",1)[0]+".0/24"
def at(ip,line,data=None): return sh(f"ssh -o BatchMode=yes root@{ip} {really.q(line) if hasattr(really,'q') else __import__('shlex').quote(line)}",data=data,ok=False) if ip!=A else sh(line,data=data,ok=False)
def wait(fn,want,most=60):
    end=time.time()+most
    while time.time()<end:
        v=fn()
        if v==want or (callable(want) and want(v)): return v
        time.sleep(1)
    raise AssertionError(f"{v!r} after {most} s, not {want!r}")
sh("mkdir -p /etc/jpp"); write_text("/etc/jpp/servers.json",json.dumps([dict(name="deb2",host=B2,user="root",port=22,groups=[]),dict(name="deb3",host=C2,user="root",port=22,groups=[])]))
for ip in (B2,C2):
    for d in at(ip,"mariadb -NBe 'show databases'").split():
        if d not in("mysql","sys","information_schema","performance_schema") and re.fullmatch(r"\w+",d): at(ip,f"mariadb -e 'drop database {d}'")
    for d in at(ip,"cd /; runuser -u postgres -- psql -XAtc \"select datname from pg_database where not datistemplate and datname<>'postgres'\"").split(): at(ip,f"cd /; runuser -u postgres -- dropdb {d}")
my=lambda ip,l: at(ip,"mariadb -NB",data=l).strip()
pp=lambda ip,l,db="two": at(ip,f"cd /; runuser -u postgres -- psql -XAtq {db}",data=l).strip()
# ---- MariaDB Galera
def gal():
    maria("DROP DATABASE IF EXISTS near; DROP DATABASE IF EXISTS two; CREATE DATABASE two; CREATE TABLE two.t (id INT PRIMARY KEY); INSERT INTO two.t VALUES (1);"); ui=do("dbcluster.galera","?MariaDB","deb2 deb3"); print(ui.pages[-1][1][:900])
    for ip in (B2,C2): eq(my(ip,"select max(id) from two.t"),"1")
    my(B2,"insert into two.t values (2)"); my(C2,"insert into two.t values (3)"); wait(lambda:my(A,"select count(*) from two.t"),"3",10)
ck("dbcluster.galera","three servers, a change on each of them is on all",gal)
def gstat(): ui=do("dbcluster.status"); has(ui.text,"deb2","deb3"); at(C2,"systemctl stop mariadb"); time.sleep(3); ui=do("dbcluster.status"); print(ui.pages[-1][1][:900]); assert re.search("(?i)deb3.*(off|answer|not|stopp|gone)",ui.text),ui.text[-700:]
ck("dbcluster.status","Galera: shows the three, and the one that is off",gstat)
def gone1(): maria("INSERT INTO two.t VALUES (4);"); eq(my(B2,"select count(*) from two.t"),"4"); do("dbcluster.start"); wait(lambda:my(C2,"select count(*) from two.t"),"4",30)
ck("dbcluster.start","one server was off: the others go on, and it takes what it missed",gone1)
def gaddr():
    do("dbcluster.address","3307"); maria("CREATE USER IF NOT EXISTS gg@'%' IDENTIFIED BY 'Gg-Word-11'; GRANT ALL ON two.* TO gg@'%';"); q1=lambda: sh("mariadb -h127.0.0.1 -P3307 -ugg -pGg-Word-11 -NBe 'select count(*) from two.t' 2>&1",ok=False); wait(q1,"4",20); at(B2,"systemctl stop mariadb"); time.sleep(8); eq(q1(),"4","after one failed"); at(B2,"systemctl start mariadb"); wait(lambda:my(B2,"select count(*) from two.t"),"4",30)
ck("dbcluster.address","Galera: one address, it answers on when a server fails",gaddr)
def gall():
    maria("INSERT INTO two.t VALUES (5);"); at(C2,"systemctl stop mariadb"); at(B2,"systemctl stop mariadb"); time.sleep(2); sh("systemctl stop mariadb"); do("dbcluster.start"); 
    for ip in (A,B2,C2): wait(lambda:my(ip,"select count(*) from two.t"),"5",30)
ck("dbcluster.start","all three were off: they start again with the last change",gall)
def grem():
    do("dbcluster.remove","?Galera",fails=True); eq(maria("SELECT count(*) FROM two.t;").strip(),"5"); assert works("systemctl is-active mariadb"); maria("INSERT INTO two.t VALUES (6);"); time.sleep(2); print("there now:",my(B2,"select count(*) from two.t"),my(C2,"select count(*) from two.t")); sh("systemctl restart mariadb"); eq(maria("SELECT count(*) FROM two.t;").strip(),"6")
ck("dbcluster.remove","Galera taken apart: this server works alone with all its data, also after a restart",grem)
# ---- PostgreSQL Patroni
def pat():
    pg("DROP DATABASE IF EXISTS two;"); pg("CREATE DATABASE two;"); pg("CREATE TABLE t (id INT PRIMARY KEY); INSERT INTO t VALUES (1);","two"); ui=do("dbcluster.patroni","?PostgreSQL","deb2 deb3"); print(ui.pages[-1][1][:900] if ui.pages else ui.text[-500:])
    for ip in (B2,C2): wait(lambda:pp(ip,"select max(id) from t"),"1",20)
    pp(A,"insert into t values (2)"); wait(lambda:pp(C2,"select max(id) from t"),"2",10)
ck("dbcluster.patroni","three servers, a change arrives on the other two",pat)
def pstat(): has(do("dbcluster.status").text,"deb2","deb3")
ck("dbcluster.status","Patroni: shows the three",pstat)
def psw(): do("dbcluster.switch","?PostgreSQL","deb2"); wait(lambda:pp(B2,"select pg_is_in_recovery()"),"f",40); pp(B2,"insert into t values (3)"); wait(lambda:pp(A,"select max(id) from t"),"3",30)
ck("dbcluster.switch","another server takes the changes, and this one follows",psw)
ctl=lambda: sh("patronictl -c /etc/patroni/17-main.yml list",ok=False)
HB="/etc/postgresql/17/main/pg_hba.conf"
def let():
    wait(lambda:ctl().count("streaming"),2,120)
    do("db.remote","?PostgreSQL","Allow other",NET); wait(lambda:ctl().count("streaming"),2,60); print(ctl())
    for ip in (A,B2,C2): has(at(ip,f"grep j++ {HB}"),NET)
ck("db.remote","in a Patroni cluster, other servers are let in on all three",let)
def paddr():
    if "db-main" in sh("cat /etc/haproxy/jpp.cfg",ok=False): do("balance.remove","db-main")
    if "db-read" in sh("cat /etc/haproxy/jpp.cfg",ok=False): do("balance.remove","?db-read")
    do("dbcluster.address","5000"); time.sleep(5); has(do("balance.status").text,"it isn.t the main one" if False else "main one", "isn't a copy")
    pp(B2,"do $x$ begin create role gg login password 'Gg-Word-11'; exception when others then null; end $x$; grant all on t to gg"); q1=lambda p,l="select max(id) from t": sh(f"PGPASSWORD=Gg-Word-11 psql -h 127.0.0.1 -p {p} -U gg -XAtc \"{l}\" two 2>&1",ok=False).strip(); wait(lambda:q1(5000),"3",30); eq(q1(5000,"select pg_is_in_recovery()"),"f"); eq(q1(5001,"select pg_is_in_recovery()"),"t")
    at(B2,"systemctl stop patroni@17-main; systemctl stop etcd"); wait(lambda:q1(5000,"select pg_is_in_recovery()"),"f",90); eq(q1(5000),"3","after the main one failed"); at(B2,"systemctl start etcd patroni@17-main")
ck("dbcluster.address","Patroni: the address for changes goes to the new main server when the main one fails",paddr)
def prem():
    wait(lambda:ctl().count("streaming"),2,90)
    if not re.search(r"\| deb +\|[^|]*\| Leader",ctl()): do("dbcluster.switch","?PostgreSQL","?deb"); wait(lambda:bool(re.search(r"\| deb +\|[^|]*\| Leader",ctl())),True,60); wait(lambda:ctl().count("streaming"),2,90)
    do("dbcluster.remove","?PostgreSQL",fails=True); time.sleep(3); assert works("systemctl is-active postgresql@17-main"),sh("systemctl status postgresql@17-main",ok=False); eq(pg("SELECT max(id) FROM t;","two").strip(),"3"); pg("INSERT INTO t VALUES (9);","two"); sh("systemctl restart postgresql"); time.sleep(2); eq(pg("SELECT max(id) FROM t;","two").strip(),"9")
ck("dbcluster.remove","Patroni taken apart: this server works alone with all its data, also after a restart",prem)
def mon():
    ui=do("otherdb.install","?MongoDB",fails=True) if "otherdb.install" in __import__("jpp.steps",fromlist=["ACTIONS"]).ACTIONS else do("install mongodb",fails=True); print(ui.text[-600:]); ui=do("otherdb.cluster","deb2 deb4",fails=True); print(ui.text[-700:]); has(do("dbcluster.status").text,"PRIMARY","SECONDARY")
ck("otherdb.cluster","MongoDB on three servers",mon)
print("THE END")
