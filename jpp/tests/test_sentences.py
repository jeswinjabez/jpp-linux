"""Plain English in, the right job out. Every sentence that j++ promises, and many that people just say."""
import glob
import os
import re
import shutil
import unittest
from unittest import mock

import helpers  # noqa: F401
from jpp import app, doctor, favorites, match, servers, spec  # noqa: F401
from jpp.steps import ACTIONS

NAMES = dict(person="anita", group="developers", site="shop", domain="shop.example.com", database="shopdb", dbuser="anitadb", app="grafana",
             image="redis:7", port="8443", ip="10.0.0.9", path="/srv/x", to="/srv/y", host="web9", server="web1", service="redis-server",
             package="htop", name="report", n="15", size="100M", time="14:30", date="2027-01-31", zone="Europe/Berlin",
             url="https://a.example.com", text="uptime -p", job="nightly", volume="pgdata", role="viewer", dir="x", table="orders", vm="web2",
             lxc="test1", device="anita-phone", email="anita@example.com", country="china", daemon="nginx")
# Programs on an ordinary server: the first word of these lines is also a Linux command.
PROGRAMS = set("""at apt batch bash cat chmod chown clear cp cron crontab curl cut date df dig docker echo expiry file find free git grep groups
head history host hostname id install ip join journalctl kill last less link locale locate login logs ls lsblk lock mail make man mkdir more mount mv mysql
mysqldump nano nft nginx nice node passwd paste patch php ping podman ps psql python3 reboot rename reset rm route rsync screen service
shutdown sort split ssh stat su sudo sync systemctl tail tar test time timeout top touch tree tty ufw umount unzip uptime useradd usermod users
vi watch who whoami which write zip""".split())

SAID = """
how do I add a new user|users.add
can you please create an account for ravi|users.add
delete ravi's account|users.remove
ravi forgot his password|pass.reset
reset the password for ravi|pass.reset
give ravi sudo rights|admin.give
add ravi to the developers team|groups.join
kick ravi out of developers|groups.leave
ravi left the company|users.remove
block ravi from logging in|users.lock
open port 8080 in the firewall|fw.open
please open port 443|fw.open
allow https through the firewall|fw.open
block the ip 1.2.3.4|fw.block
what's eating my memory|proc.mem
which process uses the most cpu|proc.cpu
how much space is left|disks.free
how much disk space do i have|disks.free
which folder is the biggest|disks.biggest
restart apache|services.restart
start docker|services.start
is mysql running|services.status
show me the last logins|sec.last
who tried to log in|sec.failed
backup the shop database|db.backup
restore the shop database from yesterday|db.restore
make a backup every night|backup.new
schedule a nightly backup|backup.new
run /usr/local/bin/x.sh every night|jobs.add
set the ip address to 10.0.0.20|net.fixed
i need a static ip address|net.fixed
what is my public ip address|net.public
change the hostname to web2|net.rename
install certbot|updates.add
get a certificate for shop.example.com|sites.https
renew the ssl certificate|https.renew
redirect old.example.com to https://new.example.com|domains.redirect
zip /var/log|zip.make
unzip backup.zip|zip.extract
find invoice.pdf|files.find
where is the file invoice|files.find
rename report.txt to old.txt|files.rename
share /srv/data with windows|shares.add
make a new folder|files.new
show the containers|apps.list
restart the grafana container|apps.restart
update grafana container|apps.update
email me when the disk is full|alerts.setup
send me a mail when a service stops|alerts.setup
join the active directory domain corp.example.com|ldap.join
let the helpdesk group only look|roles.give
make ravi an operator|roles.give
who did what|audit.show
who changed the settings|audit.show
undo that|history.undo
reboot tonight|sys.reboot
reboot|sys.reboot
turn on the firewall|fw.toggle
enable the firewall|fw.toggle
set the timezone to Europe/Berlin|sys.zone
my clock is wrong|sys.sync
update all my servers|servers.update
run df -h on all servers|servers.run
patch every server|servers.update
increase swap|disks.setswap
extend the disk|disks.grow
mount the usb disk|disks.mount
delete old logs|logs.size
uninstall htop|updates.remove
remove nginx|web.remove
show me the error log|logs.errors
turn off ssh passwords|ssh.password
disable root login|ssh.root
change the ssh port to 2222|ssh.port
ban 1.2.3.4|fw.block
unblock 1.2.3.4|fw.delete
add a cron job|jobs.add
show cron jobs|jobs.list
create a database for the shop|db.create
create a postgres database|db.create
who can access /srv/data|perm.show
give anita read access to /srv/data|perm.give
make script.sh executable|perm.run
"""

LINUX = """
ls -la
ls /srv
cat /etc/hosts
cd /tmp
cd
free -h
free
top
who
last
df -h
systemctl status nginx
systemctl restart nginx
sudo apt update
apt install htop
docker ps
docker compose up
docker logs web
git status
git pull
make
make install
make clean
make all
zip a.zip b.txt
kill 1234
kill -9 1234
find / -name x
find . -type f
date
time ls
set -x
export A=b
read x
ip a
ip address show
ping -c 1 google.com
ssh web1
ssh anita@web1
ssh web1 uptime
mount /dev/sdb1 /mnt
mount
umount /mnt
passwd
passwd anita
useradd bob
usermod -aG sudo bob
nginx -t
crontab -e
crontab -l
hostname
hostname -I
reboot
shutdown now
shutdown -h now
nano /etc/hosts
cp a.txt b.txt
mv a.txt b.txt
rm a.txt
mkdir test
touch report.txt
chmod 644 a.txt
chown anita a.txt
less /var/log/syslog
more a.txt
tail -f /var/log/syslog
grep error /var/log/syslog
echo hello
ps aux
test -f x
sort names.txt
file a.txt
link a b
split big.txt
cut -c1 x
host debian.org
dig debian.org
service nginx restart
service nginx status
ufw status
ufw allow 80
mysql shopdb
psql shopdb
python3 app.py
lsblk
uptime -p
whoami
id
id anita
su anita
su - anita
which python3
watch df
less notes.txt
stat a.txt
sync
clear
reset
"""

ENGLISH = """
set up a nightly backup of /home
read the file /etc/hosts
login to web1
link the folder /srv/a to /srv/b
export the database shopdb to a file
reset the password of anita
nginx is not working
nginx won't start
docker is full
set the time zone to Asia/Kolkata
mount the disk
kill the program on port 80
kill nginx
make a new user
make anita admin
find out who logged in
open port 80
lock anita
who is logged in
who used sudo
last logins
top processes
free up space
free space
date and time
mail is not sent
users
sort files by size
test the website shop
watch the logs of nginx
time zone
ssh is slow
ssh does not work
service nginx does not start
reboot the server tonight
file is too big
install htop
install the program htop
remove htop
update everything
update the server
clean the disk
history of changes
undo
less memory for java
cron does not run
split the file
ping my router
host is down
export users to excel
"""


def which(name, path=None, **k):
    return f"/usr/bin/{name}" if name in PROGRAMS else None


def filled(phrase):
    return re.sub(r"\{(\w+)\}", lambda m: NAMES[m.group(1)], phrase).replace("(", "").replace(")", "")


@mock.patch.object(shutil, "which", which)
@mock.patch.object(servers, "load", lambda: [{"name": "web1", "host": "10.0.0.1", "groups": ["web"], "user": "anita", "port": 22}])
class Sentences(unittest.TestCase):
    def test_every_job_is_there(self):
        for area, place, o in spec.every():
            self.assertIn(o["action"], ACTIONS, f"{place}: {o['label']}")
            self.assertTrue(o["label"] and o["say"] or o["action"] in spec.PHRASES, o)

    def test_every_promised_sentence_finds_its_job(self):
        for action, phrases in spec.PHRASES.items():
            for p in phrases:
                line = filled(p)
                with self.subTest(line):
                    found, _ = match.match(line)
                    self.assertTrue(found and match.sure(found), found[:3])
                    self.assertEqual(found[0][1], action)

    def test_promised_sentences_are_not_run_by_linux(self):
        fine = {"admin.rules", "admin.log", "net.ip", "net.hostname", "sys.reboot", "sys.language"}      # the same words do the same in Linux
        for action, phrases in spec.PHRASES.items():
            for p in phrases:
                line = filled(p)
                if action not in fine and not line.startswith("docker ") and " -p" not in line and line != "find /srv/x":
                    self.assertFalse(match.is_linux(line), line)

    def test_what_people_say(self):
        for row in SAID.strip().splitlines():
            line, action = row.rsplit("|", 1)
            with self.subTest(line):
                self.assertIn(match.route(line), ("job", "linux") if action == "sys.reboot" else ("job",))
                found, _ = match.match(line)
                self.assertEqual(found[0][1], action)

    def test_linux_stays_linux(self):
        for line in LINUX.strip().splitlines():
            self.assertTrue(match.is_linux(line), line)

    def test_english_stays_english(self):
        for line in ENGLISH.strip().splitlines():
            self.assertNotEqual(match.route(line), "linux", line)

    def test_every_hint_works(self):
        """What j++ tells people to type must work."""
        folder = os.path.dirname(match.__file__)
        for f in sorted(glob.glob(os.path.join(folder, "*.py"))):
            if f.endswith(("spec.py", "match.py")):
                continue
            with open(f) as source:
                text = source.read()
            for m in re.finditer(r"(?:(?<![a-z])[Tt]ype:|First:|Next:|then:|To stop it:|, type:|[Tt]ry:|To open more later:|To see which one:) ([a-z][^\"\\]*?)"
                                 r"(?=[\"\\]|\. |\.$|\)|, or: |, or\b|, and\b|$)", text):
                hint = re.sub(r"\{[^{}]*\}", lambda k: "/srv/data" if k.group() in ("{path}", "{first}") else "80" if "port" in k.group() else "notes.txt" if f.endswith("files.py") else "anita", m.group(1))
                hint = hint.strip().rstrip(".").replace("NAME", "anita").replace("DOMAIN", "shop.example.com").replace("PATH", "/srv/data")
                if hint.startswith(("save as ", "db.")):                    # only inside an opened database
                    continue
                if hint.startswith(("application/json", "sudo", "ssh-", "exit", "undo", "j++", "lock", "theme", "details")):
                    continue
                with self.subTest(hint, file=os.path.basename(f)):
                    found, _ = match.match(hint)
                    if favorites.PUT.match(hint):
                        continue
                    self.assertTrue(match.route(hint) == "trouble" or found and match.sure(found), found[:3])


if __name__ == "__main__":
    unittest.main()
