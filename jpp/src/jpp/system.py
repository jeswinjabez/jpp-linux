"""Reading the state of the machine: health, services, people, web server."""
import contextlib
import functools
import glob
import grp
import hashlib
import os
import pwd
import re
import shutil
import signal
import subprocess
import threading
import time

from . import guard


# What the settings files said when the running job read them. Two admins can work at the same time: before j++ writes a
# file, it looks whether somebody else changed it meanwhile (steps.carry_out).
SEEN = {}


def mark(text):
    return "nothing" if text is None else hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def saw(path, text):
    """Remember what was in a file. Only for the job itself, not for what looks around in the background."""
    if threading.current_thread() is threading.main_thread():
        SEEN[path] = mark(text)
    return text


class Left(KeyboardInterrupt):
    """Somebody pressed Esc, or clicked on Back, while j++ waited for something."""


MEANWHILE = None                # what the screen does while j++ waits: the clock goes on, and Esc gets out (App.breathe)
CARRYING = False                # something is being changed right now. That isn't left halfway


def _on_screen():
    return MEANWHILE if threading.current_thread() is threading.main_thread() else None


def rest(seconds):
    """Wait, and let the screen live on."""
    look, end = _on_screen(), time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        time.sleep(min(left, 0.1) if look else left)
        if look:
            look()


ASKED = None                    # while a form looks for its questions: what the network said already, so nobody waits for the same answer twice


def aside(fn):
    """For a function that waits for the network without a command: the screen lives on meanwhile, and Esc gets out."""
    @functools.wraps(fn)
    def waiting(*a, **k):
        look, key = _on_screen(), (getattr(fn, "__qualname__", fn), *(repr(x) if isinstance(x, (str, int, float, list, tuple, dict, bytes)) else type(x) for x in (*a, *k.items())))
        known = ASKED if threading.current_thread() is threading.main_thread() else None
        if known is not None and key in known:
            got, wrong = known[key]
        elif not look and known is None:
            return fn(*a, **k)
        else:
            said = []

            def ask():
                try:
                    said.append((fn(*a, **k), None))
                except BaseException as e:                  # it is raised again where somebody waits for it
                    said.append((None, e))
            t = threading.Thread(target=ask, daemon=True)
            t.start()
            while t.is_alive():
                t.join(0.1)
                if look and t.is_alive():
                    look()
            got, wrong = said[0]
            if known is not None:
                known[key] = got, wrong
        if wrong:
            raise wrong
        return got
    return waiting


@contextlib.contextmanager
def to_the_end():
    """What is begun here is finished, also when the connection breaks meanwhile, and Esc doesn't leave it halfway."""
    global CARRYING
    main = threading.current_thread() is threading.main_thread()
    was, old, CARRYING = CARRYING, signal.signal(signal.SIGHUP, signal.SIG_IGN) if main else None, CARRYING or main
    try:
        yield
    finally:
        CARRYING = was
        if main:
            signal.signal(signal.SIGHUP, old if old is not None else signal.SIG_DFL)


def _wait(p, given, timeout):
    """Like communicate() of subprocess, but the screen lives on, and may end it."""
    look, end = _on_screen(), time.monotonic() + (timeout or 10 ** 9)
    while True:
        left = end - time.monotonic()
        try:
            return p.communicate(given, timeout=max(0, min(left, 0.1 if look else 60)))
        except subprocess.TimeoutExpired:
            if left <= 0:
                raise
            given = None                    # it has all of it already
            if look:
                look()


def _tell(p, how):
    """Send a signal to a program. With sudo it belongs to root, so sudo has to do that, too."""
    try:
        p.send_signal(how)
    except PermissionError:
        subprocess.Popen(["sudo", "-n", "kill", f"-{int(signal.SIGTERM if how == signal.SIGKILL else how)}", str(p.pid)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _end(p):
    """End a program and don't wait for it. One that changes something gets a few seconds to end properly."""
    if CARRYING:
        _tell(p, signal.SIGINT)
        with contextlib.suppress(subprocess.TimeoutExpired, KeyboardInterrupt):
            p.wait(5)
    if p.poll() is None:
        _tell(p, signal.SIGKILL)
    for pipe in (p.stdin, p.stdout, p.stderr):
        if pipe:
            with contextlib.suppress(OSError):
                pipe.close()


def run(cmd, timeout=15, input_text=None, plain=False):
    """Run a command without root and return (code, output).

    plain=True asks for English output, for when j++ reads the text itself."""
    env = dict(os.environ, LC_ALL="C.UTF-8", LANGUAGE="") if plain else None
    # Without input the command gets an empty one, so it can't take keys typed in j++.
    # Letters that aren't UTF-8 go in just as they were read ("surrogateescape"), so a file isn't changed by saving it.
    given = None if input_text is None else input_text.encode("utf-8", "surrogateescape")
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL if given is None else subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not installed"
    except OSError as e:
        return 126, f"{cmd[0]}: {e.strerror}"
    try:
        out, more = _wait(p, given, timeout)
    except subprocess.TimeoutExpired:
        _end(p)
        return 124, "It took too long, so I stopped waiting."
    except BaseException:
        _end(p)
        raise
    return p.returncode, (out + more).decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")


def many(n, word, words=""):
    """1 update, 2 updates, 3 addresses; words: when it is another word, like 2 copies."""
    return f"{n} {word}" if n == 1 else f"{n} {words or word + ('es' if word.endswith(('s', 'x', 'ch')) else 's')}"


_ONE = re.compile(r"(?<![\w.,:/+-])1 (day|hour|minute|second|time|file|table|key|update|server|service|program|app|image|person|line|try|address|connection|backup|job|row|byte)s\b")


def one(text):
    """"1 days" becomes "1 day"."""
    return _ONE.sub(r"1 \1", text)


def no_answer(e):
    """Why something on the network didn't answer, in plain words."""
    import http.client
    import socket
    import ssl
    e = getattr(e, "reason", e)
    if isinstance(e, socket.gaierror) and e.errno == socket.EAI_AGAIN:
        return "the DNS servers don't answer, so names can't be looked up. Type: test dns"
    if isinstance(e, http.client.HTTPException):
        return "something answers there, but it isn't a web server"
    if isinstance(e, socket.gaierror):
        return "the name isn't known. Is it typed right?"
    if isinstance(e, ConnectionRefusedError):
        return "nothing listens on that port there"
    if isinstance(e, (TimeoutError, socket.timeout)):
        return "it didn't answer in time. A firewall may block it"
    if isinstance(e, ssl.SSLCertVerificationError):
        return f"its certificate isn't right: {e.verify_message}"
    if isinstance(e, ssl.SSLError):
        return "it doesn't speak HTTPS on that port"
    if isinstance(e, OSError) and e.errno in (101, 113):
        return "there's no way to it over the network"
    return str(e)


def started_too_often(line):
    """The services in a line like "systemctl restart nginx" that systemd refuses for now, because they
    were started many times in a few seconds."""
    names = [n for m in re.findall(r"systemctl (?:--\S+ )*(?:try-)?(?:re|reload-or-re)?start ((?:[\w@.:-]+ ?)+)|systemctl enable --now ((?:[\w@.:-]+ ?)+)", line) for n in " ".join(m).split()]
    return [n for n in dict.fromkeys(names) if "start-limit-hit" in run(["systemctl", "show", "-p", "Result", "--value", n])[1]]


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
    """How full a disk is, like df says it: the room that Linux keeps for itself is not free."""
    try:
        u = shutil.disk_usage(path)
        return -(-100 * u.used // (u.used + u.free))
    except Exception:
        return None


def failed_services():
    if not have("systemctl"):
        return []
    code, out = run(["systemctl", "--failed", "--no-legend", "--plain", "--type=service"])
    names = []
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0].endswith(".service") and parts[1:2] != ["not-found"] and not parts[0].startswith(("user@", "user-runtime-dir@")):
            # not-found: it was removed. user@: somebody's programs were closed when the person left
            names.append(parts[0][:-8])
    return names


_asked = threading.local()          # what systemd said about services, for the block below
UNIT = ("LoadState", "ActiveState", "UnitFileState", "ActiveEnterTimestampMonotonic")


@contextlib.contextmanager
def asked_once(names):
    """In this block, what the others here say about these services comes from one question to systemd, not from one for each."""
    names = list(dict.fromkeys(names))
    _asked.units = dict(zip(names, show_units([f"{n}.service" for n in names], *UNIT))) if have("systemctl") else {}
    try:
        yield
    finally:
        _asked.units = {}


def _told(name):
    """What asked_once knows about a service, or None."""
    return getattr(_asked, "units", {}).get(name.removesuffix(".service")) or None


def unit_exists(name):
    if not have("systemctl"):
        return False
    if _told(name):
        return _told(name).get("LoadState") != "not-found"
    code, out = run(["systemctl", "list-unit-files", "--no-legend", f"{name}.service"])
    return any(line.split()[:1] == [f"{name}.service"] for line in out.splitlines()) or \
        run(["systemctl", "show", "-p", "LoadState", "--value", "--", name])[1].strip() == "loaded"       # postgresql@17-main, backup.timer


UNIT_FOLDERS = ("/etc/systemd/system", "/run/systemd/system", "/usr/local/lib/systemd/system", "/usr/lib/systemd/system", "/lib/systemd/system", "/run/systemd/generator", "/run/systemd/generator.late")


def has_unit_file(name):
    """The same for a service with a file of its own, without asking systemd: every search needs this. A link to /dev/null
    is what a removed package leaves behind."""
    return any(os.path.isfile(f"{d}/{name}.service") for d in UNIT_FOLDERS)


def unit_files(kind):
    """The names of all units of a kind ("timer") that have a file. "systemctl list-unit-files" says the same, but it takes
    five seconds on a server with a thousand of them."""
    found = set()
    for d in UNIT_FOLDERS:
        with contextlib.suppress(OSError):
            found.update(n for n in os.listdir(d) if n.endswith("." + kind) and "@." not in n)
    return sorted(found)


ACTIVE_STATES = {"active", "inactive", "failed", "activating", "deactivating", "reloading"}
ENABLED_STATES = {"enabled", "disabled", "static", "masked", "indirect", "generated",
                  "enabled-runtime", "alias", "linked"}


def is_active(name):
    if _told(name):
        return _told(name).get("ActiveState", "unknown")
    code, out = run(["systemctl", "is-active", name])
    word = out.strip().split("\n")[0].strip()
    return word if word in ACTIVE_STATES else "unknown"


# What apt and dpkg hold on to while they work. A second apt gives up at once when one of these is taken. Debian's own daily
# check lets go of them now and then, and takes them again: only its own lock says whether it is done.
APT_LOCKS = ("/var/lib/apt/daily_lock", "/var/lib/dpkg/lock-frontend", "/var/lib/dpkg/lock", "/var/lib/apt/lists/lock", "/var/cache/apt/archives/lock")
APT = re.compile(r"\bapt(?:-get)?\b(?![^|;&]* -s\b)[^|;&]*\s(?:install|remove|purge|update|upgrade|full-upgrade|dist-upgrade|autoremove|build-dep)\b|\bdpkg\s+(?:-i|-r|-P|--configure|--install|--remove|--purge)\b")


def uses_apt(command):
    """Does this command install, update or remove something?"""
    return bool(APT.search(command if isinstance(command, str) else " ".join(command)))


def apt_cut_off():
    """Was installing stopped halfway, by a power cut for example? dpkg keeps notes with numbers as names while it works."""
    try:
        return any(name.isdigit() for name in os.listdir("/var/lib/dpkg/updates")) and not apt_busy()
    except OSError:
        return False


def apt_busy():
    """Is something being installed or updated right now, like Debian's own daily updates? Everybody may read /proc/locks."""
    files = set()
    for path in APT_LOCKS:
        try:
            files.add(str(os.stat(path).st_ino))
        except OSError:
            pass
    try:
        with open("/proc/locks") as f:
            return any(m.group(1) in files for m in re.finditer(r"\b[0-9a-f]+:[0-9a-f]+:(\d+) \d+ ", f.read()))
    except OSError:
        return False


def with_parts(name):
    """The units to start or stop for a service. PostgreSQL in Debian is only a name for its clusters, like postgresql@17-main:
    "systemctl stop postgresql" comes back before the database has stopped, and its files may not be touched yet."""
    if name.removesuffix(".service") != "postgresql":
        return [name]
    parts = []
    for path in sorted(glob.glob("/etc/postgresql/*/*/postgresql.conf")):
        folder = os.path.dirname(path)
        try:
            with open(os.path.join(folder, "start.conf")) as f:
                by_itself = "auto" in re.sub(r"#.*", "", f.read()).split()
        except OSError:
            by_itself = True
        if by_itself:
            parts.append("postgresql@{}-{}".format(*folder.split("/")[-2:]))
    return [name, *parts]


def is_enabled(name):
    if _told(name):
        return _told(name).get("UnitFileState") or "unknown"
    code, out = run(["systemctl", "is-enabled", name])
    word = out.strip().split("\n")[0].strip()
    return word if word in ENABLED_STATES else "unknown"


def web_server():
    """Return 'nginx', 'apache2' or None."""
    if have("nginx"):                   # its settings can stay behind after it is removed
        return "nginx"
    if have("apache2"):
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


BUSY = 80                       # above this many percent, the disk, the memory and the processor are red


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
    if disk is not None and disk > BUSY:
        problems.append({"kind": "disk", "name": "/", "text": f"The disk is {disk}% full"})
    if mem is not None and mem > BUSY:
        problems.append({"kind": "memory", "name": "", "text": f"The memory is {mem}% full"})
    return (not problems), problems, disk, mem


def list_services():
    """Return a list of (name, active, description), without the ones that were removed."""
    code, out = run(["systemctl", "list-units", "--type=service", "--all",
                     "--no-legend", "--plain", "--no-pager"])
    rows = []
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 4 and parts[0].endswith(".service") and parts[1] != "not-found":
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


def nginx_lines(text, key):
    """Where an nginx file says "key values;": matches of (what is before it, key, values). Several can be on
    one line, like: server { listen 80; server_name example.com; }"""
    found = re.finditer(rf"(?m)(^[ \t]*|(?<=[;{{}}])[ \t]*)({key})\s+([^;{{}}]*);", text)
    return [m for m in found if "#" not in text[text.rfind("\n", 0, m.start(2)) + 1:m.start(2)]]       # not in a comment


def site_values(path, key):
    """Read values like server_name or root out of an nginx site file."""
    try:
        with open(path) as f:
            return [v for m in nginx_lines(f.read(), key) for v in m.group(3).split()]
    except OSError:
        return []


# ---------- people, remote login ----------

def reads_logs():
    """Does this login see the whole log of the server, also without admin rights?"""
    mine = set(os.getgroups())
    return os.geteuid() == 0 or any(g.gr_gid in mine for g in grp.getgrall() if g.gr_name in ("adm", "systemd-journal"))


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

def owner_of(path):
    """The package that a file came with, or None. Also None when several packages use the folder."""
    real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    for p in dict.fromkeys((path, real, real.removeprefix("/usr"))):
        code, out = run(["dpkg", "-S", "--", re.sub(r"([\\*?\[\]])", r"\\\1", p)], plain=True)
        m = re.match(r"([\w.+-]+)(:\w+)?: ", out) if code == 0 else None
        if m:
            return m.group(1)
    return None


def needed(path):
    """Why the server can't do without this file or folder where it is, in plain words, or None."""
    path = os.path.normpath(os.path.expanduser(path))
    home = next((u.pw_name for u in pwd.getpwall() if u.pw_dir == path and (u.pw_uid >= 1000 or u.pw_uid == 0)), None)
    if home:
        return f"{path} is the home folder of {home}." + (f" To remove the person, type: remove user {home}" if home != "root" else "")
    m = re.match(r"/var/lib/(mysql|postgresql|redis|docker|containerd|containers)\b", path)
    if m:
        return f"{path} belongs to your {'databases. Look in the area Databases' if m.group(1) in ('mysql', 'postgresql', 'redis') else 'containers. Look in the area Containers'}."
    owner = None if path in guard.SYSTEM_DIRS or path.startswith(("/etc/", "/srv/", "/var/www", "/home/", "/root/")) else owner_of(path)
    kind = run(["dpkg-query", "-W", "-f", "${Essential} ${Priority}", owner], plain=True)[1] if owner else ""
    if owner and not re.search(r"yes|required|important|standard", kind):
        return f"{path} belongs to the software {owner}. If you don't need that, type: remove software {owner}"
    return f"The server needs {path} where it is." if guard.core(path) else None



def installed(package):
    code, out = run(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}", package], plain=True)
    return code == 0 and out[1:2] == "i"                # "ii", and "hi" when it is held back at its version


def show_unit(name, *props):
    """Properties of a service, like {"ActiveState": "failed", "User": "www-data"}."""
    if _told(name) and set(props) <= set(UNIT):
        return {p: _told(name).get(p, "") for p in props}
    code, out = run(["systemctl", "show", name if "." in name else f"{name}.service"] +
                    [f"-p{p}" for p in props], plain=True)
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def blocks(out):
    """What "systemctl show" says about several units, one dict each."""
    return [dict(ln.split("=", 1) for ln in b.splitlines() if "=" in ln) for b in out.strip("\n").split("\n\n")]


def show_units(names, *props):
    """show_unit for several units, with one question: a list in the same order."""
    code, out = run(["systemctl", "show", *names] + [f"-p{p}" for p in props], plain=True) if names else (0, "")
    found = blocks(out) if names else []
    return found if len(found) == len(names) else [show_unit(n, *props) for n in names]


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
    return f"{round(n / 1e3)} KB" if n >= 1000 else one(f"{n} bytes")
