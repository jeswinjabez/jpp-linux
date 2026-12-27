"""Reading the state of the machine: health, services, people, web server."""
import glob
import os
import pwd
import re
import shutil
import subprocess
import time

from . import guard


def run(cmd, timeout=15, input_text=None, plain=False):
    """Run a command without root and return (code, output).

    plain=True asks for English output, for when j++ reads the text itself."""
    env = dict(os.environ, LC_ALL="C.UTF-8", LANGUAGE="") if plain else None
    # Without input the command gets an empty one, so it can't take keys typed in j++.
    source = {"input": input_text} if input_text is not None else {"stdin": subprocess.DEVNULL}
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           errors="replace", env=env, **source)
        out = (p.stdout or "") + (p.stderr or "")
        return p.returncode, out
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not installed"
    except OSError as e:
        return 126, f"{cmd[0]}: {e.strerror}"
    except subprocess.TimeoutExpired:
        return 124, "It took too long, so I stopped waiting."


def have(program):
    # /usr/sbin isn't on a normal person's PATH on Debian, but nginx, sshd and ufw live there.
    return shutil.which(program) is not None or \
        shutil.which(program, path="/usr/local/sbin:/usr/sbin:/sbin") is not None


def memory_percent():
    try:
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.split()[0])
        total = info["MemTotal"]
        avail = info.get("MemAvailable", info.get("MemFree", 0))
        return round(100 * (total - avail) / total)
    except Exception:
        return None


def disk_percent(path="/"):
    try:
        u = shutil.disk_usage(path)
        return round(100 * u.used / u.total)
    except Exception:
        return None


def failed_services():
    if not have("systemctl"):
        return []
    code, out = run(["systemctl", "--failed", "--no-legend", "--plain", "--type=service"])
    names = []
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0].endswith(".service"):
            names.append(parts[0][:-8])
    return names


def unit_exists(name):
    if not have("systemctl"):
        return False
    code, out = run(["systemctl", "list-unit-files", "--no-legend", f"{name}.service"])
    return any(line.split()[:1] == [f"{name}.service"] for line in out.splitlines())


ACTIVE_STATES = {"active", "inactive", "failed", "activating", "deactivating", "reloading"}
ENABLED_STATES = {"enabled", "disabled", "static", "masked", "indirect", "generated",
                  "enabled-runtime", "alias", "linked"}


def is_active(name):
    code, out = run(["systemctl", "is-active", name])
    word = out.strip().split("\n")[0].strip()
    return word if word in ACTIVE_STATES else "unknown"


def is_enabled(name):
    code, out = run(["systemctl", "is-enabled", name])
    word = out.strip().split("\n")[0].strip()
    return word if word in ENABLED_STATES else "unknown"


def web_server():
    """Return 'nginx', 'apache2' or None."""
    if have("nginx") or os.path.isdir("/etc/nginx"):
        return "nginx"
    if have("apache2") or os.path.isdir("/etc/apache2"):
        return "apache2"
    return None


def uptime():
    """How long the server has been running: "3 days", "5 hours", "12 min"."""
    try:
        with open("/proc/uptime") as f:
            minutes = int(float(f.read().split()[0]) // 60)
    except (OSError, ValueError, IndexError):
        return ""
    for size, word in ((1440, "day"), (60, "hour")):
        if minutes >= size:
            n = minutes // size
            return f"{n} {word}" if n == 1 else f"{n} {word}s"
    return f"{minutes} min"


class Cpu:
    """How busy the processor was since the last question, in percent."""

    def __init__(self):
        self.idle, self.total, self.percent = 0, 0, None

    def look(self):
        try:
            with open("/proc/stat") as f:
                numbers = [int(x) for x in f.readline().split()[1:9]]
        except (OSError, ValueError):
            return self.percent
        idle, total = numbers[3] + numbers[4], sum(numbers)
        if total > self.total:
            self.percent = round(100 * (1 - (idle - self.idle) / (total - self.total)))
        self.idle, self.total = idle, total
        return self.percent


def health():
    """Return (ok, problems, disk, mem). problems is a list of dicts."""
    problems = []
    disk = disk_percent("/")
    mem = memory_percent()
    for name in failed_services():
        problems.append({"kind": "service", "name": name,
                         "text": f"{name} stopped"})
    ws = web_server()
    if ws and unit_exists(ws) and is_enabled(ws) == "enabled" and is_active(ws) in ("inactive", "failed"):
        if not any(p["name"] == ws for p in problems):
            problems.append({"kind": "service", "name": ws, "text": f"{ws} stopped"})
    if disk is not None and disk >= 90:
        problems.append({"kind": "disk", "name": "/", "text": f"Disk almost full ({disk}%)"})
    if mem is not None and mem >= 90:
        problems.append({"kind": "memory", "name": "", "text": f"Memory almost full ({mem}%)"})
    return (not problems), problems, disk, mem


def list_services():
    """Return a list of (name, active, description)."""
    code, out = run(["systemctl", "list-units", "--type=service", "--all",
                     "--no-legend", "--plain", "--no-pager"])
    rows = []
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 4 and parts[0].endswith(".service"):
            desc = parts[4] if len(parts) > 4 else ""
            rows.append((parts[0][:-8], parts[3], desc))
    return rows


def nginx_sites():
    """Return list of (name, on, path)."""
    avail = "/etc/nginx/sites-available"
    enabled = "/etc/nginx/sites-enabled"
    rows = []
    if not os.path.isdir(avail):
        return rows
    on = set(os.listdir(enabled)) if os.path.isdir(enabled) else set()
    for name in sorted(os.listdir(avail)):
        path = os.path.join(avail, name)
        if os.path.isfile(path):
            rows.append((name, name in on, path))
    return rows


def site_values(path, key):
    """Read values like server_name or root out of an nginx site file."""
    vals = []
    try:
        with open(path) as f:
            for line in f:
                s = line.strip()
                if s.startswith("#"):
                    continue
                if s.startswith(key + " ") or s.startswith(key + "\t"):
                    v = s[len(key):].strip().rstrip(";").split()
                    vals.extend(v)
    except OSError:
        pass
    return vals


# ---------- people, remote login ----------

def me():
    return pwd.getpwuid(os.geteuid()).pw_name


def admins():
    """People who can manage the server: members of the sudo group who can log in."""
    gids, names = set(), set()
    try:
        with open("/etc/group") as f:
            for line in f:
                p = line.strip().split(":")
                if len(p) >= 4 and p[0] in guard.ADMIN_GROUPS:
                    gids.add(p[2])
                    names.update(x for x in p[3].split(",") if x)
    except OSError:
        return set()
    found = set()
    for u in pwd.getpwall():
        if (u.pw_name in names or str(u.pw_gid) in gids) and not u.pw_shell.endswith(guard.NO_LOGIN):
            found.add(u.pw_name)
    return found


def ssh_ports():
    """Port 22, plus whatever port SSH really uses here."""
    ports = {22}
    for path in ["/etc/ssh/sshd_config"] + glob.glob("/etc/ssh/sshd_config.d/*.conf"):
        try:
            with open(path) as f:
                for line in f:
                    m = re.match(r"\s*(?:Port\s+|ListenAddress\s+\S+:)(\d+)\s*$", line, re.I)
                    if m:
                        ports.add(int(m.group(1)))
        except OSError:
            pass
    here = os.environ.get("SSH_CONNECTION", "").split()
    if len(here) == 4 and here[3].isdigit():
        ports.add(int(here[3]))
    return frozenset(ports)


def client_ip():
    """Where this person is connected from, or None at the machine itself."""
    here = os.environ.get("SSH_CONNECTION", "").split()
    return here[0] if here else None


def ssh_service():
    return "ssh" if unit_exists("ssh") or not unit_exists("sshd") else "sshd"


# ---------- packages, services ----------

def installed(package):
    code, out = run(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}", package], plain=True)
    return code == 0 and out.startswith("ii")


def show_unit(name, *props):
    """Properties of a service, like {"ActiveState": "failed", "User": "www-data"}."""
    code, out = run(["systemctl", "show", name if "." in name else f"{name}.service"] +
                    [f"-p{p}" for p in props], plain=True)
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def started_at(name):
    """When a running service started, in seconds since 1970, or None."""
    p = show_unit(name, "ActiveState", "ActiveEnterTimestampMonotonic")
    mono = p.get("ActiveEnterTimestampMonotonic", "0")
    if p.get("ActiveState") != "active" or not mono.isdigit() or mono == "0":
        return None
    return time.time() - (time.clock_gettime(time.CLOCK_MONOTONIC) - int(mono) / 1e6)


def gigabytes(n):
    """62 GB, 1.4 GB, 350 MB: short, for people."""
    for unit, size in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6)):
        if n >= size:
            v = n / size
            return f"{v:.0f} {unit}" if v >= 10 else f"{v:.1f} {unit}"
    return f"{round(n / 1e3)} KB" if n >= 1000 else f"{n} bytes"
