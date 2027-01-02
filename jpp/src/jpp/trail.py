"""The Linux commands of everything that was done in j++ since it was opened.

They stand above the Linux shell (L), and its Up arrow brings them back, so what was clicked can be read, run again and
learned. Only this j++ knows them, in memory: nothing of it goes to History, to the log of the server or to ~/.bash_history.
A change stands there with the commands that History has. For something that was only looked at it is the command that shows
the same: from SHOWS, or the one j++ really asked. What refreshes by itself stands there once. Passwords never do.
"""
import os
import re
import shlex
import shutil
import threading
import time

from . import spec
from .report import redact

MOST = 500                          # the older ones go

# What shows the same in Linux. {}: what the job was about. {web}: nginx or apache2, the one that is here.
SHOWS = {
    "admin.can": "sudo -l -U {}", "admin.list": "getent group sudo", "admin.log": "sudo journalctl -t sudo", "admin.rules": "sudo grep -rv '^#' /etc/sudoers /etc/sudoers.d",
    "alarm.show": "sudo aide --check", "alerts.current": "systemctl --failed", "appnet.list": "sudo docker network ls", "apache.check": "sudo apachectl configtest", "apache.list": "sudo apachectl -S",
    "apps.autolog": "sudo journalctl -u jpp-app-updates.service", "apps.events": "sudo docker events --since 24h --until 0s", "apps.healthy": "sudo docker ps", "apps.list": "sudo docker ps -a", "apps.live": "sudo docker stats",
    "apps.space": "sudo docker system df", "apps.state": "sudo docker ps -a", "apps.use": "sudo docker stats --no-stream", "apps.details": "sudo docker inspect {}", "apps.logs": "sudo docker logs --tail 200 {}", "apps.ports": "sudo docker port {}",
    "armor.list": "sudo aa-status", "armor.refused": "sudo journalctl -k --since -7d -g 'apparmor=\"DENIED\"'", "audit.show": "sudo journalctl -t jpp-audit", "audit.person": "sudo journalctl -t jpp-audit -g {}",
    "ban.list": "sudo fail2ban-client status sshd", "ban.status": "sudo fail2ban-client status", "backup.list": "sudo ls -l /var/backups/jpp",
    "check.open": "sudo find / -xdev -type f -perm -0002", "check.root": "sudo find / -xdev -perm -4000 -type f", "check.changed": "sudo dpkg --verify", "clock.who": "sudo chronyc clients", "cloud.list": "sudo rclone listremotes",
    "compose.list": "sudo docker compose ls -a", "crypt.list": "lsblk -f",
    "db.backups": "sudo ls -l /var/backups/jpp/databases", "db.list": "{dbs}", "db.logs": "sudo journalctl -u mariadb -u postgresql -n 200", "db.memory": "ps -C mariadbd,postgres,redis-server -o rss,pcpu,args", "db.status": "systemctl status mariadb postgresql redis-server",
    "db.outside": "sudo ss -tlnp", "dblook.failed": "sudo journalctl -u mariadb -u postgresql -g 'denied|failed'", "dbaudit.show": "sudo tail -n 400 /var/log/mysql/audit.log",
    "dhcp.status": "cat /var/lib/misc/dnsmasq.leases", "disk.programs": "sudo iotop -b -n 1", "disks.busy": "iostat -x 1 3", "disks.free": "df -h", "disks.health": "sudo smartctl --scan", "disks.inodes": "df -i", "disks.list": "lsblk -f",
    "disks.swap": "swapon --show", "domains.list": "sudo grep -rh server_name /etc/nginx/sites-enabled", "env.list": "cat /etc/environment",
    "files.big": "sudo find / -xdev -type f -size +10M", "files.recent": "sudo find / -xdev -type f -mmin -60", "files.details": "stat {}", "files.checksum": "sha256sum {}", "files.find": "sudo find / -xdev -iname '*{}*'",
    "fw.log": "sudo journalctl -k -g 'UFW BLOCK'", "fw.show": "sudo ufw status verbose", "fwout.show": "sudo ufw status verbose", "gpu.show": "lspci -nnk", "groups.list": "getent group", "groups.show": "getent group {}",
    "history.show": "sudo journalctl -t jpp-audit", "hosts.list": "cat /etc/hosts", "https.list": "sudo certbot certificates", "https.test": "sudo certbot renew --dry-run", "images.list": "sudo docker images", "iscsi.list": "sudo iscsiadm -m session",
    "iso.list": "ls -l /var/lib/libvirt/images", "jobs.failed": "systemctl --failed --type=timer,service", "jobs.list": "systemctl list-timers --all", "jobs.result": "sudo journalctl -u {} -n 60",
    "kernel.list": "dpkg -l 'linux-image-*'", "kernel.settings": "sudo sysctl -a", "keys.list": "cat ~/.ssh/authorized_keys", "kube.apps": "sudo k3s kubectl get deployments -A", "kube.events": "sudo k3s kubectl get events -A", "kube.status": "sudo k3s kubectl get nodes",
    "kube.spaces": "sudo k3s kubectl get namespaces", "kube.disks": "sudo k3s kubectl get pvc -A", "kube.crons": "sudo k3s kubectl get cronjobs -A", "limits.list": "systemd-cgtop -b -n 1", "logrot.list": "cat /etc/logrotate.d/*",
    "logs.boot": "sudo journalctl -b", "logs.errors": "sudo journalctl -p err -b", "logs.kernel": "sudo journalctl -k", "logs.live": "sudo journalctl -f", "logs.size": "journalctl --disk-usage", "logs.search": "sudo journalctl -r -g {}",
    "lvm.list": "sudo vgs", "lxc.list": "sudo lxc-ls -f", "mail.queue": "mailq", "mailflow.log": "sudo journalctl -u 'postfix*' -n 200", "mailserver.status": "systemctl status postfix dovecot", "modules.list": "lsmod", "monitor.status": "systemctl status prometheus grafana-server",
    "net.all": "ip addr; ip route; ping -c 2 debian.org", "net.cardip": "ip addr show {}", "net.cardspeed": "ip -s link show {}", "net.connected": "sudo ss -tnp state established", "net.dns": "cat /etc/resolv.conf", "net.extras": "ip -d link", "net.hostname": "hostnamectl",
    "net.ip": "ip addr", "net.links": "ip link", "net.owner": "ip neigh show {}", "net.ports": "sudo ss -tulnp", "net.programs": "sudo ss -tunp", "net.public": "curl https://ifconfig.me", "net.routes": "ip route", "net.testdns": "ping -c 2 debian.org", "net.use": "ip -s link",
    "net.ping": "ping -c 4 {}", "net.lookup": "getent hosts {}", "net.route": "ip route get {}", "onfile.list": "systemctl list-units --type=path", "otherdb.list": "sudo docker ps -a --filter label=jpp.database",
    "own.manual": "man jpp", "own.version": "apt-cache policy jpp", "pass.check": "sudo passwd -S -a", "perm.show": "ls -ld {}", "php.versions": "ls /etc/php", "pool.list": "sudo zpool list; sudo btrfs filesystem show", "printer.list": "lpstat -p", "printer.queue": "lpstat -o",
    "proc.about": "ps -fp {}", "proc.cpu": "ps aux --sort=-pcpu | head", "proc.crashes": "coredumpctl list", "proc.files": "sudo ls -l /proc/{}/fd", "proc.find": "pgrep -af {}", "proc.mem": "ps aux --sort=-rss | head", "proc.top": "top", "proc.tree": "ps axf",
    "proxy.log": "sudo tail -n 200 /var/log/squid/access.log", "proxy.status": "systemctl status squid", "quota.list": "sudo repquota -a", "raid.list": "cat /proc/mdstat", "redis.clients": "redis-cli client list", "redis.live": "redis-cli monitor", "redis.open": "redis-cli info", "redis.slow": "redis-cli slowlog get",
    "redis.status": "redis-cli info", "record.list": "sudo ls -l /var/log/sessions", "registry.list": "cat ~/.docker/config.json", "roles.about": "sudo ls /etc/sudoers.d", "roles.list": "sudo ls /etc/sudoers.d", "roles.who": "getent group jpp-operators", "runner.list": "systemctl list-units 'actions.runner.*'",
    "sec.address": "sudo journalctl -t sshd -t sshd-session -g {}", "sec.attackers": "sudo journalctl -t sshd -t sshd-session -g Failed", "sec.failed": "sudo journalctl -t sshd -t sshd-session -g Failed", "sec.last": "sudo journalctl -g 'session opened for user'", "sec.person": "sudo journalctl -g 'session opened for user {}'",
    "sec.ssh": "sudo sshd -T", "server.restarts": "journalctl --list-boots", "servers.list": "cat /etc/jpp/servers.json", "services.all": "systemctl list-units --type=service --all", "services.failed": "systemctl --failed", "services.logs": "sudo journalctl -u {} -n 200", "services.needs": "systemctl list-dependencies {}",
    "services.slowboot": "systemd-analyze blame", "services.status": "systemctl status {}", "services.wrong": "systemctl --failed", "set.about": "hostnamectl", "set.devices": "lspci", "sftp.list": "sudo sshd -T", "shares.list": "testparm -s", "shares.who": "sudo smbstatus", "shop.list": "sudo docker ps -a",
    "sitelogs.access": "sudo tail -n 200 /var/log/{web}/access.log", "sitelogs.codes": "sudo awk '{print $9}' /var/log/{web}/access.log | sort | uniq -c", "sitelogs.days": "sudo awk '{print substr($4, 2, 11)}' /var/log/{web}/access.log | uniq -c", "sitelogs.live": "sudo tail -f /var/log/{web}/access.log",
    "sitelogs.search": "sudo grep -r {} /var/log/{web}", "sitelogs.today": "sudo tail -n 200 /var/log/{web}/error.log", "sitelogs.top": "sudo awk '{print $7}' /var/log/{web}/access.log | sort | uniq -c | sort -rn | head", "sitelogs.visitors": "sudo awk '{print $1}' /var/log/{web}/access.log | sort | uniq -c | sort -rn | head",
    "sitelogs.visitor": "sudo grep {} /var/log/{web}/access.log", "sites.all": "ls -l /etc/{web}/sites-enabled", "spam.status": "sudo rspamc stat", "ssh.finger": "ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub", "swarm.apps": "sudo docker service ls", "swarm.status": "sudo docker node ls",
    "sync.list": "ls /etc/jpp", "sys.hardware": "lscpu; free -h; lsblk", "sys.kernel": "uname -a", "sys.time": "timedatectl", "sys.timeservers": "timedatectl show-timesync", "sys.uptime": "uptime", "temp.show": "sensors", "text.count": "wc {}", "text.first": "head {}", "text.last": "tail {}",
    "updates.about": "apt show {}", "updates.check": "apt list --upgradable", "updates.files": "dpkg -L {}", "updates.find": "apt search {}", "updates.history": "less /var/log/apt/history.log", "updates.installed": "apt list --installed", "updates.owner": "dpkg -S {}", "updates.reboot": "ls /run/reboot-required",
    "updates.secwait": "apt list --upgradable", "updates.sources": "cat /etc/apt/sources.list /etc/apt/sources.list.d/*", "updates.testsource": "sudo apt update", "ups.show": "upsc -l", "usb.list": "lsusb", "users.details": "id {}", "users.idle": "sudo lastlog2", "users.list": "getent passwd", "users.who": "who",
    "virus.scan": "sudo clamscan -r {}", "vm.check": "systemd-detect-virt", "vm.details": "sudo virsh dominfo {}", "vm.list": "sudo virsh list --all", "volumes.list": "sudo docker volume ls", "vpn.status": "sudo wg show", "web.check": "sudo {web_test}",
    "web.errorlog": "sudo tail -n 80 /var/log/{web}/error.log", "web.status": "systemctl status {web}", "webapp.list": "ls -l /var/www", "whole.list": "sudo ls -l /var/backups/jpp", "wifi.list": "nmcli device wifi list", "zip.look": "unzip -l {}",
    "apache.logs": "sudo tail -n 80 /var/log/apache2/error.log", "backup.copies": "sudo ls -l /var/backups/jpp", "backup.size": "sudo du -sh /var/backups/jpp", "balance.status": "systemctl status haproxy", "db.progress": "pgrep -af 'dump|restore'",
    "db.queries": "ls ~/.local/share/jpp", "db.took": "sudo ls -l /var/backups/jpp/databases", "dbcopy.slots": "sudo -u postgres psql -c 'select * from pg_replication_slots'", "dbguard.encrypt": "lsblk -f", "dc.groups": "sudo samba-tool group list", "dc.people": "sudo samba-tool user list", "dc.status": "sudo samba-tool domain info 127.0.0.1",
    "desk.status": "systemctl status xrdp", "disk.forecast": "df -h", "disk.speed": "dd if=/dev/zero of=/var/tmp/speed bs=1M count=512 oflag=direct; rm /var/tmp/speed", "domains.check": "getent hosts {}", "domains.lookup": "dig {}", "dyndns.list": "ls -l /etc/jpp/dyndns",
    "files.compare": "diff -ru {} {2}", "firmware.show": "sudo fwupdmgr get-devices", "fwland.show": "sudo nft list ruleset", "gitsite.list": "sudo ls -l /srv/git-sites", "hook.list": "sudo cat /etc/jpp/webhooks.json", "hours.list": "cat /etc/security/time.conf",
    "https.check": "sudo certbot certificates", "https.one": "sudo certbot certificates", "https.sites": "sudo certbot certificates", "images.size": "sudo docker system df", "keys.finger": "ssh-keygen -lf ~/.ssh/authorized_keys",
    "kube.settings": "sudo k3s kubectl get configmaps,secrets -A", "ldap.status": "systemctl status sssd", "mailbox.list": "sudo doveadm user '*'", "names.list": "cat /etc/dnsmasq.d/jpp.conf", "net.lookupat": "dig {} @{2}", "net.testport": "nc -zv {} {2}",
    "php.install": "ls /etc/php", "router.status": "sysctl net.ipv4.ip_forward", "servers.check": "for s in $(grep -oP '\"host\": \"\\K[^\"]+' /etc/jpp/servers.json); do ssh $s uptime; done", "sites.test": "curl -I {}", "standby.status": "systemctl status keepalived",
    "updates.what": "apt changelog {}", "vault.list": "sudo ls -l /etc/jpp/encrypted-backups", "volumes.size": "sudo docker system df -v", "wake.list": "cat /etc/jpp/wake.json",
}

# What j++ only asks on the way, to know what is here
PROBE = re.compile(r"^(sudo )?(systemctl (is-active|is-enabled|list-unit-files|show -p LoadState)|systemd-detect-virt|dpkg-query|dpkg -s|ps -o comm=|file -b|ssh-keygen -l -f /dev/stdin|sudo -n|mktemp|test |cat /etc/jpp/|loginctl list-sessions|getent shadow|env -C )")
# How a person would type what j++ asks
PLAIN = [(re.compile(p), new) for p, new in (
    (r"^systemctl show (\S+?)(\.service)? .*", r"systemctl status \1"), (r"^lsblk -.*", "lsblk -f"), (r"^ip -j (-d )?", "ip "), (r"^ss -H", "ss -"), (r"^ps -o \S+ -p (\d+)$", r"ps -fp \1"), (r"^(docker .*?) --format .*", r"\1"), (r"^df -PTB1$", "df -h"), (r"^df -PiT$", "df -i"),
    (r"^du -axB1 --max-depth=1 (.*)", r"du -axh --max-depth=1 \1 | sort -h"), (r"^(journalctl .*)", lambda m: re.sub(r" (-q|--no-pager|-o (cat|json|short-unix|short-iso))(?= |$)", "", m.group(1))))]

ASKS = {"mariadb": ("sudo mariadb", "-e"), "mysql": ("sudo mysql", "-e"), "psql": ("sudo -u postgres psql", "-c")}         # a question to a database
_QUOTED = r"('[^']*'|\"[^\"]*\"|[^\s|;&]+)"
_IN = r"[^|;&]*?"                   # the same command, and not the next one
GONE = "[removed]"
# More ways to give a password than redact() knows: they only matter in commands that somebody typed
SECRETS = [(re.compile(p), new) for p, new in (
    (rf"(\b(?:mysql|mariadb|mysqldump|mysqladmin|mariadb-dump|mariadb-admin|mysqlimport|7z\w?)\b{_IN}\s-p){_QUOTED}", rf"\1{GONE}"),
    (rf"(\b(?:curl|wget|ab|http|https)\b{_IN}\s(?:-\w*[uUAPa]|--user|--proxy-user)[ =]?['\"]?[^\s:'\"/]+:)[^\s'\"]+", rf"\1{GONE}"),
    (rf"(\b(?:smbclient|rpcclient|net|smbmap|smbget)\b{_IN}\s-U[ =]?['\"]?[^\s%'\"]+%)[^\s'\"]+", rf"\1{GONE}"),
    (rf"(\blftp\b{_IN}\s-u ?[^\s,]+,)\S+", rf"\1{GONE}"),
    (rf"(\bsshpass\b{_IN}\s-p ?){_QUOTED}", rf"\1{GONE}"),
    (rf"(\bredis-cli\b{_IN}\s(?:-a|--pass) ){_QUOTED}", rf"\1{GONE}"),
    (rf"(\b(?:useradd|usermod|(?:docker|podman|helm registry|skopeo) login|mongosh?|mongodump|mongorestore)\b{_IN}\s-p ?){_QUOTED}", rf"\1{GONE}"),
    (rf"(\b(?:zip|unzip|sqlcmd|mosquitto_pub|mosquitto_sub)\b{_IN}\s-P ?){_QUOTED}", rf"\1{GONE}"),
    (rf"(\brabbitmqctl\s+(?:add_user|change_password)\s+\S+\s+){_QUOTED}", rf"\1{GONE}"),
    (rf"(\bldap\w+\b{_IN}\s-w ?){_QUOTED}", rf"\1{GONE}"),
    (rf"(\bopenssl\b{_IN}\s-(?:k|K) ){_QUOTED}", rf"\1{GONE}"),
    (r"\b((?:pass|passin|passout)[ :]pass:)[^\s'\"]+", rf"\1{GONE}"),
    (rf"(\bhtpasswd\b{_IN}\s-\w*b{_IN}\s)(?:'[^']*'|\"[^\"]*\"|[^\s|;&'\"]+)(?=\s*(?:$|[|;&]))", rf"\1{GONE}"),
    (rf"(\bwpa_passphrase\s+\S+\s+){_QUOTED}", rf"\1{GONE}"),
    (rf"(\b(?:nmcli|iwctl|wpa_cli)\b{_IN}(?:password|psk|wep-key\d?)\s+){_QUOTED}", rf"\1{GONE}"),
)]
# A password that goes to a program through its input: echo SECRET | sudo -S, chpasswd <<< name:SECRET
FED = re.compile(r"\bsudo\b[^|;&]*\s(?:-\w*S\w*|--stdin)\b|\bchpasswd\b|--password-stdin|\bpasswd\b|\bsmbpasswd\b|\bcryptsetup\b|\bgpg\b|\bssh-add\b|\bkinit\b|\bvncpasswd\b")
FEEDS = re.compile(r"(\b(?:echo|printf)\s)[^|]+(?=\|)|(<<<\s*)('[^']*'|\"[^\"]*\"|[^\s|;&]+)")

WORDS = {"cd", "echo", "printf", "true", "false", "test", "[", "export", "set", "unset", "source", ".", "umask", "ulimit", "type", "command", "exec", "eval", "read", "kill", "wait", "pwd", "history", "for", "case", "jpp", "j++"}
BEFORE = {"sudo", "env", "nohup", "time", "!", "if", "then", "else", "do", "while", "{", "nice", "done", "fi", "}"}
SBIN = "/usr/local/sbin:/usr/sbin:/sbin"


def quote(path):
    """A name for the shell, in one line, also when it has line breaks or colours in it."""
    if re.search(r"[\x00-\x1f\x7f]", path):
        return "$'" + "".join(f"\\x{ord(c):02x}" if ord(c) < 32 or ord(c) == 127 else "\\" + c if c in "\\'" else c for c in path) + "'"
    return shlex.quote(path)


def mask(line, secrets=()):
    """The line without the passwords in it."""
    for s in sorted(secrets, key=len, reverse=True):
        line = line.replace(s, GONE)
    line = redact(line)
    for pattern, new in SECRETS:
        line = pattern.sub(new, line)
    if FED.search(line):
        line = FEEDS.sub(lambda m: (m.group(1) or m.group(2)) + GONE + (" " if m.group(1) else ""), line)
    return line


def program(name):
    return name in WORDS or (os.access(name, os.X_OK) if "/" in name else bool(shutil.which(name) or shutil.which(name, path=SBIN)))


def runs(line):
    """Can this line be run as it is? Its quotes are closed, and its programs are on this server."""
    if re.match(r"sudo -[lvkV]\b", line):                         # a question to sudo itself
        return program("sudo")
    try:
        shlex.split(line)
    except ValueError:
        return False
    lex = shlex.shlex(re.sub(r"(?<=[\s=])'[^']*[();|&<>][^']*'", "x", line), posix=True, punctuation_chars=True)     # a quoted ( is no new command
    lex.whitespace_split, lex.commenters = True, ""
    first = skip = False
    try:
        words = list(lex)
    except ValueError:
        return False
    first = True
    for w in words:
        if w and all(c in "();|&<>" for c in w):
            first = first if w[0] in "<>" else True
        elif skip:
            skip = False
        elif first and w in ("-u", "-g", "-C", "-n") and w != "-n":
            skip = True
        elif first and (w in BEFORE or w.startswith("-") or re.match(r"\w+=", w)):
            continue
        elif first:
            if w in ("for", "case"):
                return True
            if not program(w):
                return False
            first = False
    return bool(words)


def linux(line):
    """What History calls "write" and "edit" is work in an editor, and "reload nginx" is a command of systemctl."""
    editor = next((e for e in ("nano", "vim", "vi") if shutil.which(e)), "nano")
    line = re.sub(rf"(^|; )(sudo )?(?:write|edit) {_QUOTED}(?: \(with the password in it\))?", rf"\1\2{editor} \3", line)
    return re.sub(r"(^|; )(sudo )?(reload|restart) ([\w@.-]+)(?=;|$)", r"\1sudo systemctl \3 \4", line)


class Job:
    """What one action has asked and done so far."""
    def __init__(self, name=None, target=None):
        self.name, self.target, self.looked, self.did, self.told = name, target, [], [], False
        self.sql, self.answer, self.changed, self.seen, self.quiet = [], "", False, 0, False         # seen: how much of looked is in the list already. quiet: the next page is, too


class Trail:
    def __init__(self, ui):
        self.ui, self.rows, self.secrets, self.job, self.main = ui, [], set(), None, threading.get_ident()

    # ---------- what the other parts of j++ tell ----------
    def secret(self, text):
        """Somebody typed a password, or j++ made one: it never stands in a line."""
        if text and len(str(text)) > 3:
            self.secrets.add(str(text))

    def add(self, what, line, typed=False):
        """One action. typed: the person typed this line, so it stays word for word."""
        line = line.strip()
        if not line or threading.get_ident() != self.main:
            return
        if not typed:
            line = self.rights(linux(line))
        line = mask(line, self.secrets)
        if "\n" in line or "\r" in line:
            line = "# " + re.sub(r"\s*[\r\n]+\s*", " \u23ce ", line)
        elif GONE in line or "removed]" in line or not typed and not runs(line):
            line = "# " + line                                  # only to read: run as it is, it would do something else
        line = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", line)
        if len(line) > 600:
            line = "# " + line[:600].removeprefix("# ") + "..."
        if self.rows and self.rows[-1]["line"] == line and not typed:
            return
        self.rows.append({"time": time.strftime("%H:%M"), "what": mask(str(what), self.secrets), "line": line, "typed": typed, "undone": False})
        del self.rows[:-MOST]

    def heard(self, entry):
        """History got a new entry."""
        what, line = entry["what"], entry["command"]
        if self.job:
            self.job.told = self.job.changed = True
        if what.startswith("SQL in "):                          # a database is no Linux: it stays in History
            return
        if what.startswith("Undid: "):
            for r in reversed(self.rows):
                if r["what"] == mask(what[7:], self.secrets) and not r["undone"]:
                    r["undone"] = True
                    break
        if entry.get("root") and "sudo " not in line and what != "Linux command":
            line = "sudo " + line if not re.search(r"[|&;<>$`\n]", line) else f"sudo sh -c {shlex.quote(line)}"
        self.add(what, line, typed=what == "Linux command")

    def opened(self, what, line):
        """A folder, a file or a database is open now."""
        if self.job:
            self.job.told = True
        self.add(what, line)

    def inner(self, name, target):
        """A job inside another one, about one thing. The one that was started itself is no inner one."""
        if self.job and self.job.name != name and name in SHOWS and isinstance(target, (str, int)):
            for line in self.shows(Job(name, target)):
                self.add(self.label(name), line)
                self.job.quiet = True

    def answered(self, text):
        """What was typed for a job that asks without a form."""
        if self.job and not self.job.answer:
            self.job.answer = text

    def ran(self, cmd, root=False, look=False, data=None):
        """j++ runs this for the action that goes on right now."""
        if self.job is None or threading.get_ident() != self.main or len(self.job.did) + len(self.job.looked) - self.job.seen > 60:
            return
        cmd = [str(c) for c in cmd] if not isinstance(cmd, str) else ["sh", "-c", cmd]
        asks = next((c for c in cmd if c in ASKS), None) if look and isinstance(data, str) else None
        if asks:
            sql, base = " ".join(data.split()), cmd[-1] if asks == "psql" and "-d" in cmd else cmd[-1] if not cmd[-1].startswith("-") and cmd[-1] != asks else ""
            if len(sql) < 540 and not re.match(r"(?i)select (1|version\(\)|@@)", sql):
                self.job.sql.append(f"{ASKS[asks][0]} {quote(base) + ' ' if base and base != 'postgres' else ''}{ASKS[asks][1]} {quote(sql)}")
            return
        script = len(cmd) == 3 and cmd[:2] in (["sh", "-c"], ["bash", "-c"])
        line = cmd[2].strip() if script else " ".join(map(quote, cmd))
        if root:
            line = f"sudo sh -c {shlex.quote(line)}" if script and re.search(r"[|&;<>$`]", line) else "sudo " + line
        (self.job.looked if look else self.job.did).append(line)

    # ---------- one action ----------
    def begin(self, name=None, target=None):
        before, self.job = self.job, Job(name, target)
        return before

    def shown(self, page=True, title=""):
        """Something is on the screen now. page=False: a list, which can also be a question of the job."""
        job = self.job
        if job is None or job.did and job.name not in SHOWS:
            return
        if job.told:
            if page and not job.changed and not job.quiet:      # one thing of a list was opened, like a program in the Live view
                for line in self.asked(job.looked[job.seen:]):
                    self.add(title or self.label(job.name), line)
            job.seen, job.quiet = len(job.looked), False
            return
        job.seen = len(job.looked)
        lines = self.shows(job)
        if not lines and page:
            lines = self.asked(job.looked) or list(dict.fromkeys(job.sql))[-2:]
        for line in lines:
            self.add(self.label(job.name), line)
        job.told = bool(lines) or page

    def end(self, before, stopped=False):
        job, self.job = self.job, before
        if not job or job.told:
            return
        if job.did and job.name not in SHOWS:
            for line in list(dict.fromkeys(job.did))[:5]:
                if len(line) <= 600 and "\n" not in line:
                    self.add(self.label(job.name), line)
        elif not stopped:
            for line in self.shows(job):
                self.add(self.label(job.name), line)

    @staticmethod
    def label(name):
        return (spec.JOBS.get(name) or {}).get("label") or "j++"

    def rights(self, line):
        """Without sudo for root, and for somebody who may not use it."""
        return line if os.geteuid() and self.ui.can_admin() else re.sub(r"(^|[;|&(] ?)sudo (?!-)", r"\1", line)

    def shows(self, job):
        line = SHOWS.get(job.name)
        if not line:
            return []
        web = "apache2" if os.path.isdir("/etc/apache2") and not os.path.isdir("/etc/nginx") else "nginx"
        line = line.replace("{web_test}", "nginx -t" if web == "nginx" else "apachectl configtest").replace("{web}", web)
        if line == "{dbs}":
            return [c for p, c in (("mariadb", "sudo mariadb -e 'show databases'"), ("psql", "sudo -u postgres psql -l")) if shutil.which(p)]
        if "{2}" in line:
            second = self.about(job, 1)
            if not second:
                return []
            line = line.replace("{2}", quote(second))
        if re.search(r"\{\}", line):
            about = self.about(job)
            if not about:
                return []
            inside = re.search(r"'[^']*\{\}[^']*'", line)
            line = line.replace("{}", re.sub(r"'", "", about) if inside else quote(about))
        return [line]

    def about(self, job, nth=0):
        """What the action is about: what was clicked, or the first answer in its form (nth=1: the second)."""
        if job.target is not None and isinstance(job.target, (str, int)) and not nth:
            return str(job.target)
        form = getattr(self.ui, "form", None)
        values = [getattr(answer, "value", None) for answer in (form.answers.values() if form else ())]
        values = [str(v) for v in values if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v)] or [job.answer]
        return values[nth] if nth < len(values) else ""

    @staticmethod
    def asked(looked):
        """The commands that j++ really asked, as a person would type them, without what it only asks on the way."""
        lines = []
        for line in looked:
            root = line.startswith("sudo ")
            if PROBE.match(line) or len(line) > 140 or "\n" in line or "sh -c" in line:
                continue
            line = line.removeprefix("sudo ")
            for pattern, new in PLAIN:
                line = pattern.sub(new, line)
            line = ("sudo " if root else "") + line
            if line not in lines:
                lines.append(line)
        return lines[:3]

    # ---------- for the shell ----------
    def above(self, most=10):
        """The last ones, for reading."""
        out = []
        for r in self.rows[-most:]:
            line = r["line"] if r["line"].startswith("# ") else "$ " + r["line"]
            out += [f"{r['time']}  {line}"] if r["typed"] else [f"{r['time']}  {r['what']}" + ("  (undone)" if r["undone"] else ""), f"       {line}"]
        many = f" (the last {most} of {len(self.rows)}, the Up arrow has all of them)" if len(self.rows) > most else ""
        return [f"What j++ ran{many}:", ""] + out + [""] if out else []

    def lines(self, most=200):
        """All of them, for the Up arrow: the newest last, each only once."""
        newest = list(dict.fromkeys(r["line"] for r in reversed(self.rows)))[:most]
        return newest[::-1]
