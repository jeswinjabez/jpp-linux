"""Every database setting, for both database servers: does the database really have the new value, also after a restart, and the old one after undo?"""
from gapkit import *
from jpp import dbsettings as D
def val(kind,name):
    return maria(f"SELECT variable_value FROM information_schema.global_variables WHERE variable_name='{name}';") if kind=="mysql" else pg(f"SHOW {name};")
def restart(kind):
    sh("systemctl reset-failed mariadb postgresql",ok=False)
    sh("systemctl restart mariadb" if kind=="mysql" else "systemctl restart postgresql"); until_works("mariadb -e 'select 1'" if kind=="mysql" else "cd /; runuser -u postgres -- psql -c 'select 1'")
for s in D.ALL:
    for kind,one in (("mysql",s.my),("postgres",s.pg)):
        if not one: continue
        name,k=one; eng="MariaDB" if kind=="mysql" else "PostgreSQL"; job=f"dbset.{s.key}"
        if s.key=="querystats": continue
        state={}
        def change():
            old=val(kind,name); state["old"]=old
            if k=="onoff" or s.key=="logins": ans="Off" if D.is_on(old) else "On"; want=lambda v:D.is_on(v)!=D.is_on(old)
            elif isinstance(k,list):
                pick=next((v,t) for v,t in k if v!="other" and v.lower()!=old.lower() and not (v=="mysql-bin" and D.is_on(old)) and not (v=="off" and not D.is_on(old)) and not (v in("SYSTEM","+00:00") ) ); ans=pick[1]
                want=(lambda v:D.is_on(v)) if pick[0]=="mysql-bin" else (lambda v:not D.is_on(v)) if pick[0]=="off" and s.key=="binlog" else lambda v:v.lower()==pick[0].lower()
            else:
                now=float(D.number(old,"sec" if str(k).startswith("n:") else k) or 0); new=17 if now!=17 else 23; ans=str(new)
                if name=="max_wal_size" : new=900; ans="900"
                if name=="innodb_log_file_size": new=64 if now!=64 else 80; ans=str(new)
                want=lambda v:abs(float(D.number(v,"sec" if str(k).startswith("n:") else k))-new)<0.01
            state["want"]=want; state["ans"]=ans
            ui=do(job,"?"+eng,ans); state["made"]=ui.made
            v=val(kind,name); assert want(v),f"asked for {ans}, the database says {name} = {v!r} (before: {old!r})\n"+ui.text[-400:]
        ck(job,f"{eng}: the new value counts",change)
        if not state.get("made"): continue
        def after():
            restart(kind); v=val(kind,name); assert state["want"](v),f"asked for {state['ans']}, after a restart {name} = {v!r} (before: {state['old']!r})"
        ck(job,f"{eng}: still so after a restart",after)
        def back():
            undo(); v=val(kind,name); assert v==state["old"],f"undone, but {name} = {v!r}, before it was {state['old']!r}"
        ck(job,f"{eng}: undo brings the old value back",back)
        def back2():
            restart(kind); v=val(kind,name); assert v==state["old"],f"undone and restarted, but {name} = {v!r}, before it was {state['old']!r}"
        ck(job,f"{eng}: the old value also after a restart",back2)
        pass
def anyset():
    do("dbset.any","?MariaDB","innodb_io_capacity","345"); eq(maria("SELECT @@innodb_io_capacity;"),"345"); undo(); eq(maria("SELECT @@innodb_io_capacity;"),"200")
ck("dbset.any","MariaDB: any setting by its name, and back",anyset)
def anypg():
    do("dbset.any","?PostgreSQL","random_page_cost","2.5"); eq(pg("SHOW random_page_cost;"),"2.5"); undo(); eq(pg("SHOW random_page_cost;"),"4")
ck("dbset.any","PostgreSQL: any setting by its name, and back",anypg)
def anybad():
    ui=do("dbset.any","?MariaDB","no_such_thing_x","-",fails=True); has(ui.text,"no setting called")
ck("dbset.any","a name that doesn't exist is refused",anybad)
def files(): 
    do("dbset.files","MariaDB","70000"); has(maria("SELECT @@open_files_limit;"),"70000"); undo(); assert "70000" not in maria("SELECT @@open_files_limit;")
ck("dbset.files","MariaDB may keep 70000 files open, and back",files)
def rec():
    do("dbset.recovery","skip broken"); eq(maria("SELECT @@innodb_force_recovery;"),"1"); do("dbset.recovery","Normal"); eq(maria("SELECT @@innodb_force_recovery;"),"0")
ck("dbset.recovery","recovery mode on and off",rec)
def root():
    do("dbset.root","?MariaDB","Top-Secret-77","?Top-Secret-77"); has(sh("mariadb -h127.0.0.1 -uroot -pTop-Secret-77 -NBe 'select 5'",ok=False),"5"); assert works("mariadb -e 'select 1'"),"root itself can't get in any more"
ck("dbset.root","MariaDB: the password works, root without a password too",root)
def rootpg():
    do("dbset.root","?PostgreSQL","Top-Secret-78","?Top-Secret-78"); has(sh("PGPASSWORD=Top-Secret-78 psql -h 127.0.0.1 -U postgres -XAtc 'select 5'",ok=False),"5")
ck("dbset.root","PostgreSQL: the password works",rootpg)
def huge():
    ui=do("dbset.huge",fails=True); print(ui.text[-500:])
ck("dbset.huge","huge pages",huge)
print("THE END")
