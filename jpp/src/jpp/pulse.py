"""What moves on the home screen: how busy a server is right now, and the numbers on its boxes.

This server and every server in the list (servers.py) are measured with the same small script, so the boxes mean the same
everywhere. It only reads. What this person may not see is left out; nobody is asked for a password. For another server it
runs over one SSH connection that stays open. j++ doesn't have to be installed there.
"""
import atexit
import calendar
import collections
import os
import re
import select
import shlex
import signal
import socket
import subprocess
import threading
import time

from . import servers, system

KEEP = 180                      # how many moments are remembered for the moving lines
FAST = 1.0                      # seconds between two looks at this server
FAR = 2                         # and at another one
AGAIN = 30                      # before a server that didn't answer is tried again
PAST = 120                      # minutes that make the average, for the visits and for what goes through the network

# The quick part: Linux gives these numbers for free.
QUICK = r"""echo @quick; head -n 1 /proc/stat; grep -E '^Mem(Total|Available):' /proc/meminfo; grep : /proc/net/dev; echo "up $(cut -d. -f1 /proc/uptime)"
echo "talks $(cat /proc/net/tcp /proc/net/tcp6 2>/dev/null | awk '$4 == "01"' | wc -l)"; echo @end"""

# The slow part. $turn counts up: what takes long is only looked up now and then.
SLOW = r"""echo @slow
echo "name $(uname -n)"
{ df -P -k /; df -P -k -x tmpfs -x devtmpfs -x overlay -x squashfs -x efivarfs -x iso9660; } 2>/dev/null | awk '$1 != "Filesystem" && $6 !~ "^/etc/" && !seen[$1]++ {print "disk", $5, $4, $6}' | while read -r a b c d; do [ -d "$d" ] && echo "$a $b $c $d"; done
echo "users $(awk -F: '$3 >= 1000 && $3 < 60000' /etc/passwd | wc -l)"
echo "groups $(awk -F: '$3 >= 1000 && $3 < 60000' /etc/group | wc -l)"
[ -r /etc/shadow ] && echo "locked $(awk -F: -v now=$(($(date +%s) / 86400)) 'NR == FNR {if ($3 >= 1000 && $3 < 60000) man[$1] = 1; next} man[$1] && $8 != "" && $8 < now' /etc/passwd /etc/shadow | wc -l)"
ids=$(loginctl list-sessions --no-legend --no-pager 2>/dev/null | awk '{print $1}')
{ [ -n "$me" ] && echo "${SUDO_USER:-$(id -un)}"
  if [ -n "$ids" ]; then loginctl show-session $ids -p Id -p Name -p Class -p State 2>/dev/null | awk -F= -v own="$own" '
    function one() {if (v["Class"] ~ /^user/ && v["State"] != "closing" && v["Id"] != own) print v["Name"]; split("", v)}
    $0 == "" {one()} $0 != "" {v[$1] = $2} END {one()}'
  else who 2>/dev/null | awk '{print $1}'; fi; } | sort -u | awk '$0 == "root" {r = 1; next} $0 != "" {n++} END {print "here", n + 0; print "rooted", r + 0}'
units=$(systemctl show -p Id -p ActiveState -p UnitFileState mariadb mysql postgresql redis-server valkey-server mongod nginx apache2 postfix nftables firewalld ssh sshd ssh.socket 2>/dev/null | awk -F= '
  function one(u, s) {u = v["Id"]; s = v["ActiveState"]; sub(/\.service$/, "", u); if (u ~ /^(nftables|firewalld)$/) {if (s == "active") wall = 1} else if (u ~ /^sshd?(\.socket)?$/) {if (s == "active") ssh = 1}
    else if (u != "" && !seen[u]++) {if (s == "active") print "app", u, "on"; else if (s == "failed" || s == "inactive" && v["UnitFileState"] == "enabled") print "app", u, "off"} split("", v)}
  $0 == "" {one()} $0 != "" {v[$1] = $2} END {one(); print "ssh", ssh ? "on" : "off"; if (wall) print "wall"}')
printf '%s\n' "$units" | grep -v '^wall'
echo "failed $(systemctl --failed --no-legend --plain --type=service 2>/dev/null | awk '$2 != "not-found" && $1 !~ /^user(-runtime-dir)?@/ {sub(/\.service$/, "", $1); print $1}' | tr '\n' ' ')"
seen=0; for e in docker podman; do command -v $e >/dev/null && r=$(timeout 8 $e ps -a --format '{{.State}}' 2>/dev/null) && seen=1 && printf '%s\n' "$r" | sort | uniq -c | awk '$2 != "" {print "box", $2, $1}'; done
[ $seen = 0 ] && [ -d /run/docker ] && echo "box running $(systemctl list-units --type=scope --no-legend --plain 'docker-*' 'libpod-*' 2>/dev/null | wc -l)"
echo "sites $(ls /etc/nginx/sites-enabled /etc/apache2/sites-enabled 2>/dev/null | grep -vc -e '^$' -e ':$')"
now=$(date +%d/%b/%Y:%H:%M:%S); echo "clock $now"
if ls /var/log/nginx/*access*.log /var/log/apache2/*access*.log 2>/dev/null | while read -r f; do [ -r "$f" ] && echo yes; done | grep -q yes; then
  many=20000; [ $turn = 0 ] && many=100000
  find /var/log/nginx /var/log/apache2 -maxdepth 1 \( -name '*access*.log' -o -name '*access*.log.1' \) -mmin -125 2>/dev/null | while read -r f; do [ -r "$f" ] && tail -n $many "$f"; done |
  awk -v now="$now" -v hours="$(for i in 0 1 2; do date -d "-$i hour" +%d/%b/%Y:%H; done | tr '\n' ' ')" '
    BEGIN {m = split(hours, a, " "); for (i = 1; i <= m; i++) ok[a[i]] = 1; split(now, c, ":"); at = c[2] * 3600 + c[3] * 60 + c[4]}
    {when = substr($0, index($0, "[") + 1, 20)}
    substr(when, 1, 14) in ok {split($0, q, "\""); split(q[3], r, " "); k = substr(when, 1, 17); n[k]++; b[k] += r[2]; split(when, t, ":")
      if ((at - t[2] * 3600 - t[3] * 60 - t[4] + 86400) % 86400 < 60) {late++; size += r[2]}}
    END {for (k in n) printf "visits %s %d %.0f\n", k, n[k], b[k]; printf "lately %d %.0f\n", late, size}'
fi
echo "ports $(ss -Hltun 2>/dev/null | awk '{print $5}' | grep -v -e '^127\.' -e '^\[::1\]' -e '%lo:' | sed 's/.*://' | sort -u | wc -l)"
ls /sys/class/net 2>/dev/null | grep -Eq '^(wg|tun|vpn)' && echo "vpn on" || echo "vpn off"
way=$(ip route show default 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "via") {print $(i + 1); exit}}')
[ -n "$way" ] && command -v ping >/dev/null && echo "ping $(ping -n -c 1 -W 1 "$way" 2>/dev/null | sed -n 's/.*time=\([0-9.]*\).*/\1/p')"
if grep -qi '^enabled=yes' /etc/ufw/ufw.conf 2>/dev/null; then echo "firewall on"; else case "$units" in *wall*) echo "firewall on";; *) echo "firewall off";; esac; fi
ls /run/libvirt/qemu/*.pid 2>/dev/null | sed -n 's|.*/||; /^driver.pid$/d; s/\.pid$//p' | awk '{print "vm", $0; n++} END {print "vms", n + 0}'; echo "small $(ls -d /sys/fs/cgroup/lxc.payload.* 2>/dev/null | wc -l)"
[ -d /sys/fs/cgroup/kubepods.slice ] && echo "pods $(find /sys/fs/cgroup/kubepods.slice -maxdepth 3 -name 'kubepods*-pod*.slice' 2>/dev/null | wc -l)"
echo "backup $(stat -c %Y /var/backups/jpp /var/backups/jpp/* /var/backups/jpp/*/* 2>/dev/null | sort -n | tail -n 1) $(date +%s)"
echo "shares $( (grep -h '^[[:space:]]*\[' /etc/samba/smb.conf 2>/dev/null | grep -vi -e '\[global' -e '\[homes' -e '\[print' ; grep -hs '^[[:space:]]*/' /etc/exports /etc/exports.d/*.exports) | wc -l)"
command -v j++ >/dev/null && echo "jpp yes"
if [ $((turn % 3)) = 0 ]; then n=$(timeout 15 journalctl -q --no-pager -o cat -t sshd -t sshd-session --since=-24h 2>/dev/null | grep -c -e '^Failed ' -e '^Invalid user'); journalctl -q -n 1 -t systemd --no-pager 2>/dev/null | grep -q . && echo "tries $n"
  { ls /etc/letsencrypt/live/*/fullchain.pem; cat /etc/nginx/sites-enabled/* /etc/nginx/conf.d/*.conf /etc/nginx/jpp/*/*.conf | sed 's/#.*//' | tr '{;' '\n\n' | sed -n 's/^[[:space:]]*ssl_certificate[[:space:]]\{1,\}"\{0,1\}\([^";]*\).*/\1/p'
    cat /etc/apache2/sites-enabled/*.conf | sed -n 's/^[[:space:]]*SSLCertificateFile[[:space:]]\{1,\}"\{0,1\}\([^"[:space:]]*\).*/\1/p'; } 2>/dev/null | sort -u | while read -r c; do [ -r "$c" ] && e=$(openssl x509 -enddate -noout -in "$c" 2>/dev/null | cut -d= -f2) && echo "cert $((($(date -d "$e" +%s) - $(date +%s)) / 86400))"; done; fi
if [ $((turn % 45)) = 0 ]; then echo "updates $(LC_ALL=C timeout 60 apt list --upgradable 2>/dev/null | grep -c '\[')"; fi
echo @end"""

# For another server: both parts, for ever. It stops by itself when the connection is gone, because nobody reads any more.
# Its own login there isn't somebody at work.
# How busy the processor is needs two looks: the first two come right after each other, before the slow part, so the number is there with the others.
LOOP = "export LC_ALL=C; own=$1; turn=0; n=0\n" + QUICK + "\nsleep 0.5\nwhile :; do\n" + QUICK + "\nif [ $((n % 10)) = 0 ]; then\n" + SLOW + "\nturn=$((turn + 1)); fi\nn=$((n + 1)); sleep " + str(FAR) + "\ndone\n"

# Some numbers are only for admins (locked accounts, failed logins, certificates). A login that may use sudo without a
# password gets them too, so the boxes show the same as j++ on that server itself.
START = 'if [ "$(id -u)" != 0 ] && sudo -n sh -c : 2>/dev/null; then exec sudo -n sh -s "$XDG_SESSION_ID"; else exec sh -s "$XDG_SESSION_ID"; fi'
NOTICE = servers.NOTICE
ADMIN = ["sudo", "-n", "-k"]    # the same here: only where sudo never asks. -k: a password that was typed a moment ago doesn't count


STILL = ("exited", "dead", "stopped", "restarting")         # containers that should run and don't


class Machine:
    """What is known about one server. Everything can be None: not measured yet, or this person may not see it."""

    def __init__(self, server):
        self.server, self.name = server, server["name"] if server["host"] else socket.gethostname()
        self.here = not server["host"]
        self.state, self.why = "on" if self.here else "wait", ""        # on, wait (connecting), away
        self.cpu = self.mem = self.up = self.talks = None
        self.down_now = self.up_now = None                              # bytes per second, in and out
        self.cpus, self.downs, self.ups = (collections.deque(maxlen=KEEP) for _ in range(3))
        self.moved = collections.deque(maxlen=PAST * 60)                # (when, bytes per second, in and out together)
        self.clock, self.lately = None, None                            # the minute that it is there, (visits, bytes) in the last 60 seconds
        self.facts, self.disks, self.apps, self.boxes, self.visits, self.certs, self.failed = {}, [], {}, {}, {}, [], []
        self.vms = []                                                   # the names of the virtual machines that run on it
        self._cpu = self._net = None

    # ---------- reading what the script says ----------
    def quick(self, lines, now=None):
        now = now or time.monotonic()
        memory, net = {}, [0, 0]
        for ln in lines:
            if ln.startswith("cpu "):
                n = [int(x) for x in ln.split()[1:9]]
                idle, total = n[3] + n[4], sum(n)
                if self._cpu and total > self._cpu[1]:
                    self.cpu = max(0, min(100, round(100 * (1 - (idle - self._cpu[0]) / (total - self._cpu[1])))))
                    self.cpus.append(self.cpu)
                self._cpu = idle, total
            elif ln.startswith("Mem"):
                memory[ln.split(":")[0]] = int(ln.split()[1])
            elif ln.startswith("up "):
                self.up = int(ln.split()[1])
            elif ln.startswith("talks "):
                self.talks = int(ln.split()[1])
            elif ":" in ln:
                card, rest = ln.strip().split(":", 1)
                n = rest.split()
                if len(n) >= 9 and not re.match(r"(lo|docker|br-|veth|virbr|vnet|lxc|cni|flannel|cali|podman|wg|tun|tap)", card):
                    net[0] += int(n[0])
                    net[1] += int(n[8])
        if memory.get("MemTotal"):
            self.mem = round(100 * (1 - memory.get("MemAvailable", 0) / memory["MemTotal"]))
        if self._net and now > self._net[2]:
            wait = now - self._net[2]
            self.down_now, self.up_now = (max(0, net[i] - self._net[i]) / wait for i in (0, 1))
            self.downs.append(self.down_now)
            self.ups.append(self.up_now)
            self.moved.append((now, self.down_now + self.up_now))
            while now - self.moved[0][0] > PAST * 60:
                self.moved.popleft()
        self._net = net[0], net[1], now

    def slow(self, lines):
        facts, disks, apps, boxes, certs, vms, self.lately = dict(self.facts), [], {}, {}, [], [], None
        for key in ("locked", "ping", "tries", "pods"):                 # it can go away again
            facts.pop(key, None) if key != "tries" else None
        for ln in lines:
            key, _, rest = ln.partition(" ")
            word = rest.split()
            if key == "disk" and len(word) >= 3:
                disks.append((" ".join(word[2:]), int(word[0].rstrip("%") or 0), int(word[1]) * 1024))
            elif key == "app" and len(word) == 2:
                apps[word[0]] = word[1] == "on"
            elif key == "box" and len(word) == 2:
                boxes[word[0]] = boxes.get(word[0], 0) + int(word[1])
            elif key == "clock" and word:
                self.clock = minute(word[0])
            elif key == "visits" and len(word) == 3:                    # a later look may see only the end of a minute
                known, at = self.visits.get(minute(word[0]), (0, 0)), minute(word[0])
                self.visits[at] = max(known[0], int(word[1])), max(known[1], int(word[2]))
            elif key == "lately" and len(word) == 2:
                self.lately = int(word[0]), int(word[1])
            elif key == "cert" and word:
                certs.append(int(word[0]))
            elif key == "failed":
                self.failed = word
            elif key == "name" and word:
                facts["name"] = word[0]
            elif key == "vm" and word:
                vms.append(rest)
            elif word:
                facts[key] = rest
        self.facts, self.apps, self.boxes, self.vms = facts, apps, boxes, vms
        self.visits = {at: seen for at, seen in self.visits.items() if self.clock and self.clock - PAST <= at <= self.clock}
        self.disks = sorted(disks, key=lambda d: (d[0] != "/", d[0] == "/boot/efi", -d[1]))
        self.certs = certs or self.certs

    # ---------- numbers for the boxes ----------
    def number(self, key):
        text = str(self.facts.get(key, "")).split()
        return int(float(text[0])) if text and re.fullmatch(r"[\d.]+", text[0]) else None

    def running(self):
        """(how many apps and websites run, how many stand still, how many sites are on)"""
        up = sum(self.apps.values()) + self.boxes.get("running", 0)
        off = [n for n, on in self.apps.items() if not on]
        down = len(off) + sum(n for s, n in self.boxes.items() if s in STILL)
        return up, down, self.number("sites")

    @property
    def known(self):
        """Did it say everything once? Before that, nothing may look like a number."""
        return bool(self.facts)

    def saved_at(self):
        """When the last backup was: 02:00 in the last day, or 3d. None: there is none."""
        at = self.facts.get("backup", "").split()
        if len(at) < 2:
            return None
        ago = int(at[1]) - int(at[0])
        return time.strftime("%H:%M", time.localtime(int(at[0]))) if ago < 86400 else short_time(ago).replace(" ", "")

    def requests(self, many):
        """How many visits all websites had, and how many bytes they sent: ([visits per minute], their average, bytes in the last minute).
        The last number is about the last 60 seconds, the ones before it about whole minutes. The average is about the last two hours,
        or as long as the log knows. None: nobody came, there is no web server, or this person may not read its log."""
        if not self.visits or self.lately is None:
            return None
        whole = [self.visits.get(self.clock - n, (0, 0))[0] for n in range(self.clock - min(self.visits), 0, -1)]
        return ([0] * many + whole + [self.lately[0]])[-many:], sum(whole or [self.lately[0]]) / max(1, len(whole)), self.lately[1]

    def traffic(self, many, step=10):
        """What goes through the network, in and out together: ([bytes per minute], their average, bytes in the last minute). Each
        number is about 10 seconds. The average is about the last two hours, or since j++ was opened."""
        if not self.moved:
            return None
        last, parts = int(self.moved[-1][0] // step), collections.defaultdict(list)
        for at, n in self.moved:
            parts[int(at // step)].append(n)
        lately = [n for at, n in self.moved if self.moved[-1][0] - at < 60]
        return [60 * sum(parts[at]) / len(parts[at]) if at in parts else 0 for at in range(last - many + 1, last + 1)], 60 * sum(n for _, n in self.moved) / len(self.moved), 60 * sum(lately) / len(lately)

    def alerts(self):
        """What is wrong on it, in plain words."""
        found = [f"{n} stopped" for n in self.failed]
        root = next((p for m, p, _ in self.disks if m == "/"), 0)
        found += [f"The disk is {root}% full"] if root > system.BUSY else []
        return found + ([f"The memory is {self.mem}% full"] if (self.mem or 0) > system.BUSY else [])

    @property
    def busy(self):
        return self.state == "away" or max(self.cpu or 0, self.mem or 0) > system.BUSY


MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def minute(text):
    """31/Dec/2026:19:20:33, as web servers write it, as a number that counts the minutes."""
    day, month, rest = text.split("/")
    year, hour, minutes = rest.split(":")[:3]
    return calendar.timegm((int(year), MONTHS.index(month) + 1, int(day), int(hour), int(minutes), 0)) // 60


def amount(n):
    """42 MB, 1.4 MB, 350 KB"""
    return speed(n).removesuffix("/s")


def short_time(seconds):
    """5 min, 3 h, 12 d: for a small box."""
    minutes = max(0, int(seconds)) // 60
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h" if minutes < 48 * 60 else f"{minutes // 1440} d"


def speed(n):
    """42 MB/s, 1.4 MB/s, 350 KB/s, 0 KB/s"""
    if n is None:
        return "-"
    for unit, size in (("GB", 1e9), ("MB", 1e6)):
        if n >= size:
            return f"{f'{n / size:.1f}'.removesuffix('.0') if n / size < 10 else f'{n / size:.0f}'} {unit}/s"
    return f"{n / 1e3:.0f} KB/s"


def _read(path):
    try:
        with open(path) as f:
            return f.read().splitlines()
    except OSError:
        return []


class Pulse:
    """Looks at all servers in the background. Read .here, .others and .viewed."""

    def __init__(self):
        self.here = Machine(servers.HERE)
        self.others, self.view = [], None                   # view: the name of the server that the boxes show, None for this one
        self._far, self._list, self._wake, self.running = {}, None, threading.Event(), False
        self._admin = self._shell = None                    # may this person read what only admins see, and the shell for it

    @property
    def viewed(self):
        return next((m for m in self.others if m.name == self.view), self.here)

    @property
    def all(self):
        return [self.here, *self.others]

    @property
    def strangers(self):
        """The virtual machines that run here and aren't in the list of servers: what happens in them isn't known yet."""
        known = {str(n).lower() for m in self.others for n in (m.name, m.facts.get("name"))}
        return [n for n in self.here.vms if n.lower() not in known]

    def find(self, name):
        return next((m for m in self.others if m.name == name), None)

    def start(self):
        self.running = True
        atexit.register(self.stop)
        self.look_here()
        for job in (self._quickly, self._slowly):
            threading.Thread(target=job, daemon=True).start()

    def refresh(self):
        self._wake.set()

    def stop(self):
        self.running = False
        for p in list(self._far.values()):
            self._end(p)
        self._close()

    # ---------- this server ----------
    def look_here(self):
        lines = _read("/proc/stat")[:1] + [ln for ln in _read("/proc/meminfo") if ln.startswith(("MemTotal", "MemAvailable"))] + _read("/proc/net/dev")[2:]
        up = _read("/proc/uptime")
        talks = sum(1 for f in ("/proc/net/tcp", "/proc/net/tcp6") for ln in _read(f)[1:] if ln.split()[3:4] == ["01"])
        self.here.quick(lines + [f"up {int(float(up[0].split()[0]))}"] * bool(up) + [f"talks {talks}"])

    def _quickly(self):
        while self.running:
            time.sleep(FAST)
            try:
                self.look_here()
            except (ValueError, IndexError):
                pass

    def _slowly(self):
        turn = 0
        while self.running:
            try:
                self.know_servers()
                self.here.slow([ln for ln in self._ask(f"export LC_ALL=C; me=yes; turn={turn}\n{SLOW}").splitlines() if not ln.startswith("@")])
            except Exception:                               # a number on a box is never worth an error on the screen
                pass
            turn += 1
            self._wake.wait(20)
            self._wake.clear()

    def _ask(self, script):
        """What the script says, read with the rights of an admin where sudo never asks this person for a password."""
        if self._admin is None:
            self._admin = os.geteuid() != 0 and system.have("sudo") and system.me() in system.admins() and not subprocess.run(
                [*ADMIN, "sh", "-c", ":"], capture_output=True, stdin=subprocess.DEVNULL, timeout=20).returncode
        if self._admin:
            out = self._ask_admin(script)
            if out is not None:
                return out
            self._admin = False
        return subprocess.run(["sh", "-c", script], capture_output=True, text=True, errors="replace", timeout=120, stdin=subprocess.DEVNULL, start_new_session=True).stdout

    def _ask_admin(self, script, patience=120):
        """One shell for as long as j++ is open: sudo writes one line into the log, and not one every 20 seconds."""
        try:
            if self._shell is None:
                self._shell = subprocess.Popen([*ADMIN, "sh", "-s"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, start_new_session=True)
            p, out, end = self._shell, b"", time.monotonic() + patience
            p.stdin.write(f"(\n{script}\n) < /dev/null\n".encode())
            while not out.endswith(b"@end\n"):
                new = os.read(p.stdout.fileno(), 65536) if select.select([p.stdout], [], [], max(0, end - time.monotonic()))[0] else b""
                if not new:                                 # it ended, or something in it hangs
                    self._close()
                    return None
                out += new
            return out.decode(errors="replace")
        except (OSError, ValueError):
            self._close()
            return None

    def _close(self):
        """The shell ends by itself when nobody can write to it any more."""
        p, self._shell = self._shell, None
        for end in (p.stdin, p.stdout) if p else ():
            try:
                end.close()
            except OSError:
                pass

    # ---------- the others ----------
    def know_servers(self):
        """Follow the list of servers: a new one is looked at, one that was removed isn't any more."""
        try:
            stamp = os.stat(servers.FILE).st_mtime_ns
        except OSError:
            stamp = 0
        if stamp == self._list:
            return
        self._list = stamp
        rows, old = servers.load(), {m.name: m for m in self.others}
        self.others = [old[s["name"]] if s["name"] in old and old[s["name"]].server == s else Machine(s) for s in rows]
        for m in old.values():
            if m not in self.others and m.name in self._far:
                self._end(self._far.pop(m.name))
        for m in self.others:
            if m not in old.values():
                threading.Thread(target=self._follow, args=(m,), daemon=True).start()
        if self.view and not self.find(self.view):
            self.view = None

    def _follow(self, m):
        """One SSH connection that stays open. When it breaks, or can't be made, it is tried again later."""
        while self.running and m in self.others:
            said = []
            try:
                p = subprocess.Popen(["ssh", *NOTICE, *servers.ssh(m.server)[1:], f"sh -c {shlex.quote(START)}"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                                     start_new_session=True)
                self._far[m.name] = p
                p.stdin.write(LOOP)
                p.stdin.close()
                block, kind = [], ""
                for ln in p.stdout:
                    ln = ln.rstrip("\n")
                    if ln in ("@quick", "@slow"):
                        block, kind = [], ln
                    elif ln == "@end":
                        m.state, m.why = "on", ""
                        try:
                            (m.quick if kind == "@quick" else m.slow)(block)
                        except (ValueError, IndexError):
                            pass
                        kind = ""
                    elif kind:
                        block.append(ln)
                    else:
                        said = [*said[-20:], ln]
                p.wait()
            except OSError as e:
                said = [str(e)]
            m.state, m.cpu, m.mem = "away", None, None
            m.why = servers.reason(m.server, 255, "\n".join(said)) or "it doesn't answer"
            for _ in range(AGAIN):
                if not self.running or m not in self.others:
                    return
                time.sleep(1)

    @staticmethod
    def _end(p):
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except (OSError, ProcessLookupError):
            pass


