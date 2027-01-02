"""Jobs of the system that no check has proved yet."""
from gapkit import *
import pwd
def skel():
    person("skelly0"); write_text("/etc/skel/hello.txt","hi\n"); sh("useradd -m skelly1"); eq(read_text("/home/skelly1/hello.txt"),"hi\n"); ui=do("users.skel","-"); has(ui.text,"hello.txt"); sh("rm /etc/skel/hello.txt"); gone("skelly0","skelly1")
ck("users.skel","the folder opens and shows what new people get",skel)
def um():
    do("shell.umask","(027)"); eq(sh("bash -lc umask"),"0027"); undo(); eq(sh("bash -lc umask"),"0022")
ck("shell.umask","new rights count at the next login, and back",um)
def path():
    sh("mkdir -p /root/tools; printf '#!/bin/sh\necho found-me\n' > /root/tools/mytool; chmod +x /root/tools/mytool"); do("shell.path","/root/tools"); eq(sh("bash -ic mytool 2>/dev/null"),"found-me"); undo(); assert not works("bash -ic mytool")
ck("shell.path","the program is found in a new shell, and not after undo",path)
def pyenv():
    sh("mkdir -p /srv/proj"); do("python.env","/srv/proj","six"); eq(sh("/srv/proj/.venv/bin/python -c 'import six; print(1)'"),"1")
    ui=do("python.env","/srv/proj",fails=True); has(ui.text,"has one already")
ck("python.env","an environment with a package, and a second time it says so",pyenv)
def pybad(): sh("mkdir -p /srv/proj2"); ui=do("python.env","/srv/proj2","no-such-package-xyzzy-1",fails=True); assert re.search("(?m)^fail",ui.text),ui.text[-500:]; 
ck("python.env","a package that doesn't exist: a clear error",pybad)
def swap():
    if not sh("swapon --show --noheadings"):
        sh("fallocate -l 64M /swapx && chmod 600 /swapx && mkswap -q /swapx && swapon /swapx",ok=False)
    a=sh("swapon --show=NAME --noheadings"); assert a,"no swap can be made here (UNTESTED)"
    do("disks.swaptoggle","?"+a.split()[0]); eq(sh("swapon --show=NAME --noheadings | wc -l"),str(len(a.split())-1)); undo(); eq(sh("swapon --show=NAME --noheadings"),a)
ck("disks.swaptoggle","off and on again",swap)
def sync():
    a=sh("timedatectl show -p NTP --value"); ui=do("sys.sync",fails=True); b=sh("timedatectl show -p NTP --value"); assert a!=b,f"{a} {b} {ui.text[-500:]}"; undo(); eq(sh("timedatectl show -p NTP --value"),a)
ck("sys.sync","the clock sets itself: on/off, and back",sync)
def fwp():
    sh("ufw --force reset; ufw allow 22/tcp; ufw allow 8123/tcp; ufw --force enable"); do("fw.pause","8123"); assert "8123" not in sh("ufw status"); do("fw.pause","8123"); has(sh("ufw status"),"8123")
ck("fw.pause","a rule off and on again",fwp)
def fwself():
    ui=do("fw.pause","22",fails=True); print(ui.text[-300:])
ck("fw.pause","the rule for SSH",fwself)
sh("ufw disable",ok=False)
def bpw():
    ui=do("boot.password","Changing how","Boot-Word-99x","Boot-Word-99x",fails=True); print(ui.text[-600:]); t=sh("cat /etc/grub.d/01_jpp 2>/dev/null",ok=False); assert t and "Boot-Word" not in t or "GRUB" in ui.text,t
ck("boot.password","the password isn't readable in the file, or it says that there is no GRUB",bpw)
def isoget():
    sh("mkdir -p /srv/web1; dd if=/dev/urandom of=/srv/web1/tiny.iso bs=1k count=300 2>/dev/null; cd /srv/web1; (setsid python3 -m http.server 8231 >/dev/null 2>&1 &)"); time.sleep(1)
    ui=do("iso.get","Another","http://127.0.0.1:8231/tiny.iso","tiny.iso"); f=sh("find / -xdev -name tiny.iso -not -path '/srv/*' | head -1"); eq(sh(f"md5sum < {f}"),sh("md5sum < /srv/web1/tiny.iso"))
ck("iso.get","the disc arrives whole",isoget)
def isobad():
    ui=do("iso.get","Another","http://127.0.0.1:8231/none.iso","none.iso",fails=True); assert re.search("(?m)^(fail|say BAD)",ui.text),ui.text[-600:]; assert not sh("find / -xdev -name 'none.iso*' | head -1"),"a piece of the broken download stays"
ck("iso.get","an address that doesn't exist: an error, and nothing stays",isobad)
def backt():
    sh("mkdir -p /srv/keepme; echo a > /srv/keepme/a"); ui=do("backup.time","-",fails=True); print(ui.text[-300:])
ck("backup.time","without a backup",backt)
def bstop(): ui=do("backup.stop",fails=True); has(ui.text,"No backup is running")
ck("backup.stop","none is running: says so",bstop)
def mdrop():
    assert works("which postsuper") or works("DEBIAN_FRONTEND=noninteractive apt-get install -yq postfix"),"no postfix"
    sh("postconf -e 'default_transport = smtp:[192.0.2.1]' 'relay_transport=smtp:[192.0.2.1]'; systemctl restart postfix; printf 'Subject: x\n\nhi\n' | sendmail nobody@far.example; printf 'Subject: y\n\nhi\n' | sendmail other@far.example; sleep 2"); n=sh("postqueue -j | wc -l")
    do("mailflow.drop","nobody@far"); eq(sh("postqueue -j | wc -l"),str(int(n)-1)); assert "nobody@far" not in sh("postqueue -p")
ck("mailflow.drop","only the chosen mail goes",mdrop)
def raof():
    do("redis.aof","Every change (AOF)"); until_works("redis-cli ping | grep -q PONG"); eq(sh("redis-cli config get appendonly | tail -1"),"yes"); undo(); until_works("redis-cli ping | grep -q PONG"); eq(sh("redis-cli config get appendonly | tail -1"),"no")
ck("redis.aof","every change is saved, and back",raof)
def raof2():
    sh("redis-cli set keepit 77"); do("redis.aof","Every change, and all"); until_works("redis-cli ping | grep -q PONG"); eq(sh("redis-cli get keepit"),"77"); undo(); until_works("redis-cli ping | grep -q PONG"); eq(sh("redis-cli get keepit"),"77")
ck("redis.aof","the keys are still there afterwards",raof2)
def rslow():
    sh("redis-cli config set slowlog-log-slower-than 0; redis-cli set slowone 1"); ui=do("redis.slow"); has(ui.text.lower(),"set slowone"); sh("redis-cli config set slowlog-log-slower-than 10000")
ck("redis.slow","shows the slow command",rslow)
def sqo():
    sh("which sqlite3 || apt-get install -yq sqlite3; rm -f /srv/n.db; sqlite3 /srv/n.db 'create table t(a); insert into t values (42)'"); ui=do("sqlite.open","/srv/n.db","-"); print(ui.text[-300:])
ck("sqlite.open","opens a file",sqo)
def sqbad(): write_text("/srv/no.db","this is text\n"); ui=do("sqlite.open","/srv/no.db",fails=True); has(ui.text,"is no SQLite database")
ck("sqlite.open","a file that is none: says so",sqbad)
def spare():
    ui=do("sys.poweroff",no=True,fails=True); assert "confirm" in ui.text,ui.text
ck("sys.poweroff","asks first, and a no changes nothing",spare)
def fwset(): ui=do("firmware.setup",fails=True,no=True); print(ui.text[-300:])
ck("firmware.setup","says what is possible",fwset)
def td(): ui=do("temp.driver",fails=True); print(ui.text[-300:])
ck("temp.driver","hard disks too",td)
def kj(): ui=do("kube.join","10.0.0.9","K10nope","-",fails=True); has(ui.text,"whole token")
ck("kube.join","a wrong token is refused",kj)
def sj():
    if "active" in sh("docker info -f '{{.Swarm.LocalNodeState}}'") and sh("docker info -f '{{.Swarm.LocalNodeState}}'")=="active": sh("docker swarm leave --force")
    ui=do("swarm.join","10.0.0.9","SWM","-",fails=True); has(ui.text,"whole token")
ck("swarm.join","a wrong token is refused",sj)
def ust(): ui=do("usb.write","/srv/web1/tiny.iso",fails=True); print(ui.text[-300:])
ck("usb.write","without a stick: says so",ust)
def vn(): ui=do("vm.net",fails=True); print(ui.text[-300:])
ck("vm.net","without a machine: says so",vn)
print("THE END")
