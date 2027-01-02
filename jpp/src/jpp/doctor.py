"""What's wrong? Finds common problems, explains them in plain words, offers a fix.

Two ways to find something:
  checks  look at the machine itself (disk, memory, network, packages...)
  rules   recognise error messages in a service's logs, or in text somebody pasted

Looking never changes anything: every command here has to pass guard.read_only().
A fix is only run after the person says yes, and is undoable where that is possible.
"""
import collections
import difflib
import glob
import os
import re
import shlex
import socket
import time

from . import configs, guard, history, match, system
from .ui import Item, Screen

q = shlex.quote

# Every problem j++ knows, in the order they are shown.
PROBLEMS = collections.OrderedDict([
    ("disk_full", "The disk is full"),
    ("inodes", "Too many small files"),
    ("readonly", "The disk is read-only"),
    ("oom", "The server ran out of memory"),
    ("memory", "Memory is almost full"),
    ("config", "A mistake in a settings file"),
    ("port", "Another program uses the port"),
    ("permission", "Permission denied"),
    ("ipv6", "IPv6 is asked for but switched off"),
    ("cert", "An HTTPS certificate is missing or expired"),
    ("exec", "The program itself can't be started"),
    ("user", "The service's user doesn't exist"),
    ("workdir", "The service's folder doesn't exist"),
    ("missing", "A file or folder is missing"),
    ("open_files", "Too many open files"),
    ("database", "The database doesn't answer"),
    ("upstream", "The app behind the site doesn't answer"),
    ("masked", "The service is blocked from starting"),
    ("not_installed", "It isn't installed"),
    ("network", "No network connection"),
    ("dns", "Names can't be looked up (DNS)"),
    ("clock", "The clock isn't kept right"),
    ("apt_interrupted", "An installation was cut off"),
    ("apt_broken", "Installed software is missing parts"),
    ("apt_locked", "Another installation is running"),
    ("fstab", "A disk that isn't there is set to connect at start"),
    ("busy", "The server is very busy"),
    ("colours", "Printing waits for its colour helper"),
    ("timeout", "The service takes too long to start"),
    ("too_often", "The service failed too many times in a row"),
    ("stopped", "The service is switched off"),
    ("logins", "Many wrong login tries"),
    ("reboot", "A restart is needed"),
])
# Only shown when nothing more telling was found.
WEAK = {"timeout", "too_often", "stopped"}

DEFAULT_PORT = {"nginx": 80, "apache2": 80, "ssh": 22, "mariadb": 3306, "mysql": 3306, "postgresql": 5432,
                "redis-server": 6379}
OWN_LOGS = {"nginx": ["/var/log/nginx/error.log"], "apache2": ["/var/log/apache2/error.log"],
            "mariadb": ["/var/log/mysql/error.log"], "mysql": ["/var/log/mysql/error.log"],
            "redis-server": ["/var/log/redis/redis-server.log"], "cups": ["/var/log/cups/error_log"],
            "postgresql": ["/var/log/postgresql/*.log"]}
SECRET_PATH = re.compile(r"^/root(/|$)|/\.ssh(/|$)|^/etc/(shadow|gshadow|sudoers)|/private(/|$)|\.key$|\.pem$")


class Fix:
    """One way out. cmds are shell lines run with admin rights, undo puts them back.
    files is {path: new text}. do is a function for fixes that need more than commands."""

    def __init__(self, label, cmds=(), undo=(), undo_what="", why="", desc="", files=None, do=None,
                 terminal=False, after=None, preview=()):
        self.label, self.cmds, self.undo, self.undo_what = label, list(cmds), list(undo), undo_what
        self.why, self.desc, self.files, self.do = why, desc, files or {}, do
        self.terminal, self.after, self.preview = terminal, after, list(preview)


class Finding:
    def __init__(self, key, cause, title=None, seen="", fixes=(), show=()):
        self.key, self.cause, self.title = key, cause, title or PROBLEMS[key]
        self.seen, self.fixes, self.show = seen, [f for f in fixes if f], list(show)


class Look:
    """Read-only access to the machine while looking for the cause."""
    said = ()                   # what the service wrote since its last start

    def __init__(self, service=None, root=False):
        self.service, self.root = service, root
        self.unit = {}
        if service:
            self.unit = system.show_unit(
                service, "LoadState", "ActiveState", "SubState", "Result", "User", "FragmentPath", "NRestarts",
                "WorkingDirectory", "ExecStart", "StateChangeTimestampMonotonic", "ActiveEnterTimestampMonotonic")

    def run(self, *cmd, root=False, timeout=20):
        if not guard.read_only(list(cmd)):
            raise ValueError(f"not a read-only command: {cmd}")
        if root and self.root and os.geteuid() != 0:
            cmd = ("sudo", "-n") + cmd
        return system.run(list(cmd), timeout=timeout, plain=True)

    def read(self, path):
        try:
            with open(path, errors="replace", newline="") as f:      # keep Windows line ends visible
                return f.read()
        except OSError:
            code, out = self.run("cat", path, root=True)
            return out if code == 0 else None

    def stat(self, path):
        """(mode, owner, group) or None. Follows links."""
        code, out = self.run("stat", "-L", "-c", "%a %U %G", path, root=True)
        p = out.split()
        return (int(p[0], 8), p[1], p[2]) if code == 0 and len(p) == 3 else None

    @property
    def user(self):
        """The Linux user the service works as."""
        if self.service == "nginx":
            m = re.search(r"^\s*user\s+([\w-]+)", self.read("/etc/nginx/nginx.conf") or "", re.M)
            return m.group(1) if m else "www-data"
        if self.service == "apache2":
            return "www-data"
        return self.unit.get("User") or ("root" if self.service else system.me())

    def since(self):
        """When the last try to start began (or the current run), in seconds since 1970."""
        active = self.unit.get("ActiveState") == "active"
        mono = self.unit.get("ActiveEnterTimestampMonotonic" if active else "StateChangeTimestampMonotonic", "0")
        if not mono.isdigit() or mono == "0":
            return time.time() - 3600
        return time.time() - (time.clock_gettime(time.CLOCK_MONOTONIC) - int(mono) / 1e6) - (1 if active else 60)

    def logs(self):
        """What the service said since then, oldest first."""
        since = self.since()
        code, out = self.run("journalctl", "-u", self.service, f"--since=@{int(since)}", "-n", "120", "-o", "cat",
                             "--no-pager", "-q", root=True)
        lines = out.splitlines() if code == 0 else []
        for pattern in OWN_LOGS.get(configs.known_name(self.service), []):
            for path in glob.glob(pattern) or [pattern]:
                code, out = self.run("tail", "-n", "60", path, root=True)
                if code == 0:
                    lines += [ln for ln in out.splitlines() if _recent(ln, since)]
        self.said = [ln for ln in lines if not harmless(ln)]
        return self.said


MONTHS = "JanFebMarAprMayJunJulAugSepOctNovDec"
MONTH = re.compile(r"(\d\d)/(" + "|".join(re.findall("...", MONTHS)) + r")/(\d{4}):")


def _recent(line, since):
    """False when a log line carries a date from before since."""
    line = MONTH.sub(lambda m: f"{m.group(3)}-{MONTHS.index(m.group(2)) // 3 + 1:02}-{m.group(1)} ", line)       # 01/Jan/2027:17:49:02, like CUPS
    m = re.search(r"(\d{4})[-/](\d\d)[-/](\d\d)[ T](\d\d):(\d\d):(\d\d)", line)
    if not m:
        return True
    try:
        return time.mktime(tuple(int(x) for x in m.groups()) + (0, 0, -1)) >= since - 1
    except (ValueError, OverflowError):
        return True


# Errors that Linux writes on healthy servers too. Nobody can or has to do something about them.
HARMLESS = re.compile("|".join((
    r"AF_VSOCK|systemd-ssh-generator",                                              # no virtual socket: normal
    r"sudo\S*: +\S+ : a password is required|sudo:auth\): (conversation failed|auth could not identify password)",   # j++ asking first
    r"COMMAND=(validate|list|/usr/bin/true)\b|pam_unix\(sudo:session\)",
    r"ACPI (BIOS )?(Error|Warning|Exception)|ACPI: .*AE_NOT_FOUND|AE_ALREADY_EXISTS",
    r"vmwgfx|vmw_host_printf|piix4_smbus|shpchp|i8042|pcieport .*AER: Corrected|hdaudio|RAPL|cros-ec",
    r"Assuming drive cache|No Caching mode page|Asking for cache data failed",
    r"unhandled (rd|wr)msr|RETBleed|Spectre|MDS CPU bug|MMIO Stale Data|TSA|x86/cpu: |SRBDS",
    r"blkmapd.*blocklayout|gkr-pam|Failed to connect to coldplug|bluetoothd|wpa_supplicant.*bgscan",
    r"kauditd_printk_skb|watchdog did not stop|lpc_ich|sp5100_tco|iTCO_wdt")))


def harmless(line):
    """Is this one of the errors that every healthy server has?"""
    return HARMLESS.search(line) is not None


FORGET = "systemctl reset-failed "


def restart(service):
    """Forget earlier failures and start again."""
    return [FORGET + q(service), "systemctl restart " + " ".join(map(q, system.with_parts(service)))]


def again(look):
    return restart(look.service) if look.service else []


# ---------- rules: error messages and what they mean ----------

RULES = []


def rule(pattern):
    def add(fn):
        RULES.append((re.compile(pattern, re.I), fn))
        return fn
    return add


@rule(r"No space left on device|disk quota exceeded")
def _r_space(look, m, line):
    found = check_disk(look, limit=97) or check_inodes(look, limit=97)
    return found[0] if found else Finding(
        "disk_full", "A program couldn't save its data because there was no room left. There is room again now, so "
        "starting it again should be enough.", seen=line,
        fixes=[Fix(f"Start {look.service} again", again(look))] if look.service else [])


def _port_in(line, service):
    for pattern in (r"(?:[\d.\]*]|localhost):(\d{1,5})\b", r"\bport[:= ]+(\d{1,5})\b"):
        m = re.search(pattern, line, re.I)
        if m and 0 < int(m.group(1)) < 65536:
            return int(m.group(1))
    return DEFAULT_PORT.get(configs.known_name(service or ""))


def port_users(look, port):
    """[(program, pid, service or None)] listening on a port."""
    code, out = look.run("ss", "-H", "-ltnup", f"sport = :{port}", root=True)
    found = {}
    for name, pid in re.findall(r'\("([^"]+)",pid=(\d+)', out):
        try:
            with open(f"/proc/{pid}/cgroup") as f:
                m = re.search(r"/([^/\n]+)\.service", f.read())
        except OSError:
            m = None
        unit = m.group(1) if m else None
        found.setdefault(unit or name, (name, int(pid), unit))
    return list(found.values())


@rule(r"address already in use|port \S+ (?:is )?(?:already )?(?:in use|allocated)|\(98:|EADDRINUSE")
def _r_port(look, m, line):
    port, me = _port_in(line, look.service), look.service
    if not port:
        return Finding("port", "Two programs want the same port, and only one can have it.", seen=line)
    users = port_users(look, port)
    if not users:
        return Finding("port", f"Port {port} was taken by another program when this happened. It is free now, so "
                       f"starting again should work.", seen=line,
                       fixes=[Fix(f"Start {me} again", again(look))] if me else [])
    name, pid, unit = users[0]
    if unit and me and configs.known_name(unit) == configs.known_name(me):
        return Finding("port", f"An older copy of {me} still runs and holds port {port}.", seen=line,
                       fixes=[Fix(f"Restart {me}", again(look))])
    want = me or "The program"
    cause = (f"{want} needs port {port}, but {unit or name} already uses it. Only one program can use a port "
             f"at a time.")
    if unit:
        fix = Fix(f"Stop {unit}" + (f" and start {me}" if me else ""),
                  [f"systemctl stop {q(unit)}"] + again(look),
                  ([f"systemctl stop {q(me)}"] if me else []) + [f"systemctl start {q(unit)}"],
                  f"Start {unit} again", desc=f"{unit} stays off until you start it")
    else:
        fix = Fix(f"Close {name}" + (f" and start {me}" if me else ""), [f"kill {pid}", "sleep 1"] + again(look),
                  desc=f"Closes process {pid}", why=f"Anything {name} hasn't saved is lost.")
    other = Fix(f"Give {me} another port", do=lambda ui: _open_settings(ui, me),
                desc="Opens its settings") if me in configs.KNOWN else None
    return Finding("port", cause, seen=line, fixes=[fix, other])


def _open_settings(ui, service):
    files = sorted(configs.files_of(service))
    i = ui.choose(f"Settings of {service}", files)
    if i is not None:
        from . import actions
        actions.edit_settings(ui, files[i], os.path.basename(files[i]), service)


PATH_RE = r"(?<![\w./*])(/[^\s\"'`:,;)\]]+)"          # not the /12/27 inside a date


@rule(r"permission denied|\(13:|EACCES|operation not permitted")
def _r_permission(look, m, line):
    # "cat: /srv/x: Permission denied": the path just before the words, else the first one after.
    before = [p for p in re.findall(PATH_RE, line[:m.start()]) if p.count("/") > 1]
    after = [p for p in re.findall(PATH_RE, line[m.end():]) if p.count("/") > 1]
    path = before[-1] if before else after[0] if after else None
    who = look.user
    if not path:
        return Finding("permission", f"{who} isn't allowed to do this. "
                       + ("If you typed it yourself, put sudo in front to run it as an admin."
                          if not look.service else "The log doesn't say which file it is about."), seen=line)
    if look.service is None and who != "root":
        st = look.stat(path)
        owner = f"It belongs to {st[1]}. " if st else ""
        return Finding("permission", f"You ({who}) aren't allowed to use {path}. {owner}"
                       f"Put sudo in front of the command to run it as an admin.", seen=line)
    if who == "root":
        return Finding("permission", f"Even the admin isn't allowed to use {path}, so a protection rule of the "
                       f"service itself (or AppArmor) blocks it.", seen=line)
    if SECRET_PATH.search(path):
        return Finding("permission", f"{who} isn't allowed to read {path}. That is on purpose: it holds secrets, so "
                       f"I won't open it up. The settings probably point to the wrong file.", seen=line)
    return _permission_fix(look, path, who, line)


def _rights(st, who, groups):
    mode, owner, group = st
    return (mode >> 6 if owner == who else mode >> 3 if group in groups else mode) & 7


def _permission_fix(look, path, who, line):
    code, out = look.run("id", "-Gn", who)
    groups = set(out.split()) if code == 0 else set()
    cmds, undo, steps = [], [], path.strip("/").split("/")
    for n in range(1, len(steps)):
        folder = "/" + "/".join(steps[:n])
        st = look.stat(folder)
        if st and not _rights(st, who, groups) & 1:
            if folder == "/root":
                break
            cmds.append(f"chmod o+x {q(folder)}")
            undo.append(f"chmod {st[0]:o} {q(folder)}")
    st = look.stat(path)
    parent = None
    if st is None:                       # it wanted to make a new file here
        parent = os.path.dirname(path)
        st = look.stat(parent)
        if st is None:
            return Finding("permission", f"{who} isn't allowed to use {path}.", seen=line)
    target = parent or path
    code, _ = look.run("test", "-d", target, root=True)
    is_dir = code == 0
    need = 5 if is_dir else 4
    data = target.startswith(("/var/lib/", "/var/log/", "/var/cache/", "/run/", "/var/spool/"))
    if _rights(st, who, groups) & need != need and not data and not parent:
        cmds.append(f"chmod o+{'rx' if is_dir else 'r'} {q(target)}")
        undo.append(f"chmod {st[0]:o} {q(target)}")
    elif (data or not cmds) and st[1] != who:      # it can read, so it wants to write
        if os.path.normpath(target) in guard.SYSTEM_DIRS:
            return Finding("permission", f"{who} wants to write in {target}, which belongs to the system. The "
                           f"settings probably point to the wrong place.", seen=line)
        cmds.append(f"chown {q(who)} {q(target)}")
        undo.append(f"chown {q(st[1])}:{q(st[2])} {q(target)}")
    if not cmds:
        return Finding("permission", f"{who} was refused {path}, but it is allowed to use it now.", seen=line,
                       fixes=[Fix(f"Restart {look.service}", again(look))])
    return Finding("permission", f"{look.service} works as the user {who}, and {who} isn't allowed to use {path}.",
                   seen=line, fixes=[Fix(f"Let {who} use it", cmds + again(look), undo[::-1],
                                         "Put the old rights back", desc="Changes only what is needed")])


@rule(r"address family not supported by protocol")
def _r_ipv6(look, m, line):
    if "[::]" not in line and look.service != "nginx":
        return None
    files = {}
    if look.service == "nginx":
        for path in _enabled_nginx_files():
            text = look.read(path) or ""
            new = re.sub(r"^(\s*)(listen\s+\[::\]\S*[^;]*;)", r"\1# IPv6 is off here: \2", text, flags=re.M)
            if new != text:
                files[path] = new
    return Finding("ipv6", f"{look.service or 'The program'} is set to use IPv6 as well, but IPv6 is switched off on "
                   f"this server. The normal (IPv4) address is enough.", seen=line,
                   fixes=[Fix("Turn off the IPv6 lines", again(look), files=files,
                              desc=", ".join(os.path.basename(f) for f in files))] if files else [])


def _enabled_nginx_files():
    found = {os.path.realpath(p) for pattern in ("sites-enabled/*", "conf.d/*.conf", "nginx.conf")
             for p in glob.glob("/etc/nginx/" + pattern)}
    return sorted(p for p in found if os.path.isfile(p))


@rule(r"cannot load certificate|certificate has expired|can't load .*certificate|certificate verify failed"
      r"|certificate is not yet valid")
def _r_cert(look, m, line):
    if "not yet valid" in line:
        return Finding("cert", "The certificate only counts from a later time. Mostly that means the clock of one of "
                       "the two servers is wrong.", seen=line, fixes=[f for x in check_clock(look) for f in x.fixes])
    path = next(iter(re.findall(PATH_RE, line)), None)
    if "cannot load" in line.lower() and path:
        sites = [s for s in system.nginx_sites() if s[1] and path in (look.read(s[2]) or "")]
        return Finding("cert", f"The certificate file {path} isn't there, so the web server refuses to start.",
                       seen=line, fixes=[_site_off(look, s[0]) for s in sites])
    return Finding("cert", "An HTTPS certificate has expired, so browsers and programs refuse the connection.",
                   seen=line, fixes=[_renew()])


def _renew():
    if not system.have("certbot"):
        return None
    return Fix("Renew certificates", ["certbot renew"], terminal=True, desc="Asks Let's Encrypt for new ones")


def _site_off(look, name):
    link = f"/etc/nginx/sites-enabled/{name}"
    return Fix(f"Turn off the site {name} for now", [f"rm {q(link)}"] + again(look),
               [f"ln -s {q('/etc/nginx/sites-available/' + name)} {q(link)}"], f"Turn {name} on again",
               desc="The other sites work again; its files stay")


@rule(r"status=217/USER|failed to determine user credentials|getpwnam\(\"([\w-]+)\"\) failed")
def _r_user(look, m, line):
    name = m.group(1) or look.unit.get("User")
    if not name:
        return None
    return Finding("user", f"{look.service or 'The service'} should work as the Linux user {name}, but there is no "
                   f"such user.", seen=line,
                   fixes=[Fix(f"Create the user {name}",
                              [f"adduser --system --group --no-create-home {q(name)}"] + again(look),
                              [f"deluser --system {q(name)}"], f"Remove the user {name}",
                              desc="A user only for this service; nobody can log in with it")])


@rule(r"status=200/CHDIR|changing to the requested working directory failed")
def _r_workdir(look, m, line):
    folder = (look.unit.get("WorkingDirectory") or "").lstrip("!-")
    if not folder.startswith("/"):
        return None
    if look.stat(folder):
        return _permission_fix(look, folder, look.user, line)
    return Finding("workdir", f"{look.service} works from the folder {folder}, but that folder doesn't exist.",
                   seen=line, fixes=[Fix(f"Create {folder}",
                                         [f"mkdir -p {q(folder)}", f"chown {q(look.user)} {q(folder)}"] + again(look),
                                         [f"rmdir {q(folder)}"], f"Remove the folder {folder}")])


@rule(r"status=203/EXEC|failed to locate executable (\S+)|unable to locate executable '([^']+)'"
      r"|failed at step EXEC")
def _r_exec(look, m, line):
    path = next((g.rstrip(":") for g in m.groups() if g), None)
    if not path:
        found = re.search(r"path=(\S+)", look.unit.get("ExecStart", ""))
        path = found.group(1) if found else None
    if not path:
        return None
    st = look.stat(path)
    if st and not st[0] & 0o111:
        return Finding("exec", f"{path} is there, but it isn't marked as a program, so Linux won't run it.", seen=line,
                       fixes=[Fix("Mark it as a program", [f"chmod +x {q(path)}"] + again(look),
                                  [f"chmod {st[0]:o} {q(path)}"], "Take the mark off again")])
    if st:
        head = (look.read(path) or "")[:200].split("\n")[0]
        if head.startswith("#!"):
            runner = head[2:].split()[0] if head[2:].split() else ""
            if runner and not look.stat(runner):
                return Finding("exec", f"{path} needs {runner} to run, and that isn't installed.", seen=line)
            if head.endswith("\r"):
                return Finding("exec", f"{path} was saved on Windows, and its line ends confuse Linux.", seen=line,
                               fixes=[Fix("Fix the line ends", again(look),
                                          files={path: (look.read(path) or "").replace("\r\n", "\n")})])
        if any("step EXEC" in ln and "Permission denied" in ln for ln in look.said):
            if look.user != "root":
                return _permission_fix(look, path, look.user, line)
            return Finding("exec", f"{path} is on a disk or in a folder where programs may not be started (noexec), or a protection rule blocks it. "
                           "A place like /usr/local/bin or /opt is better.", seen=line)
        return Finding("exec", f"Linux can't run {path}. It may be made for another kind of processor.", seen=line)
    return Finding("exec", f"The program {path} doesn't exist, so {look.service or 'the service'} has nothing to "
                   f"start.", seen=line, fixes=[_reinstall(look, look.unit.get("FragmentPath"))])


def _reinstall(look, path):
    """Offer to install the package a file belongs to again."""
    if not path:
        return None
    code, out = look.run("dpkg", "-S", path)
    package = out.split(":")[0].split(",")[0] if code == 0 else ""
    if not re.fullmatch(r"[a-z0-9][a-z0-9+.\-]+", package):
        return None
    return Fix(f"Install {package} again", [f"apt-get install --reinstall -y -o Dpkg::Options::=--force-confmiss "
                                            f"{q(package)}"] + again(look),
               terminal=True, desc="Puts missing files back; your settings stay")


@rule(r"no such file or directory|\(2:|ENOENT")
def _r_missing(look, m, line):
    if ", client:" in line:              # a visitor asked for a page that isn't there: normal
        return None
    paths = [p for p in re.findall(PATH_RE, line) if p.count("/") > 1]
    path = next((p for p in paths if not look.stat(p)), None)
    if not path:
        return None
    parent = os.path.dirname(path)
    if not look.stat(parent):
        top = parent
        while os.path.dirname(top) != "/" and not look.stat(os.path.dirname(top)):
            top = os.path.dirname(top)
        who = look.user if look.service else "root"
        return Finding("missing", f"{look.service or 'A program'} needs the folder {parent}, but it doesn't exist.",
                       seen=line, fixes=[Fix(f"Create {parent}",
                                             [f"mkdir -p {q(parent)}", f"chown {q(who)} {q(parent)}"] + again(look),
                                             [f"mv {q(top)} {q('/tmp/jpp-removed-' + os.path.basename(top))}"],
                                             f"Move the folder {top} away")])
    return Finding("missing", f"{look.service or 'A program'} needs the file {path}, but it doesn't exist.", seen=line,
                   fixes=[_restore_missing(look, path), _reinstall(look, path)])


def _restore_missing(look, path):
    saved = configs.copy_path(path)
    if not os.path.isfile(saved):
        return None
    with open(saved, errors="replace") as f:
        return Fix("Put back the last working copy", again(look), files={path: f.read()},
                   desc=f"Saved {_age(saved)}")


@rule(r"too many open files")
def _r_files(look, m, line):
    if not look.service:
        return Finding("open_files", "A program has more files and connections open than Linux allows it.", seen=line)
    folder = f"/etc/systemd/system/{look.service}.service.d"
    path = f"{folder}/jpp-open-files.conf"
    return Finding("open_files", f"{look.service} has more files and connections open than Linux allows it. That "
                   f"happens when it gets busy.", seen=line,
                   fixes=[Fix("Allow it more open files",
                              ["systemctl daemon-reload"] + again(look), ["systemctl daemon-reload"],
                              "Go back to the old limit", files={path: "[Service]\nLimitNOFILE=65536\n"})])


@rule(r"can't connect to (?:local )?(?:mysql|mariadb|server)|connection to server .* failed"
      r"|(?:connection refused|ECONNREFUSED).*\b(3306|5432|6379)\b|\b(3306|5432|6379)\b.*(?:connection refused|refused)")
def _r_database(look, m, line):
    port = next((g for g in m.groups() if g), None) or \
        ("5432" if "5432" in line or "postgres" in line.lower() or "connection to server" in line.lower() else "3306")
    names = {"3306": ("mariadb", "mysql"), "5432": ("postgresql",), "6379": ("redis-server",)}[port]
    unit = next((n for n in names if system.unit_exists(n)), None)
    if not unit:
        return Finding("database", f"{look.service or 'A program'} wants to use the database on port {port}, but "
                       f"{names[0]} isn't installed here. The database address in its settings may be wrong.",
                       seen=line, fixes=[_install(names[0].replace("mariadb", "mariadb-server"))])
    if system.is_active(unit) == "active":
        return Finding("database", f"{look.service or 'A program'} couldn't reach the database when this happened. "
                       f"{unit} runs now, so trying again should work.", seen=line,
                       fixes=[Fix(f"Restart {look.service}", again(look))] if look.service else [])
    return Finding("database", f"{look.service or 'A program'} needs the database, but {unit} is stopped.", seen=line,
                   fixes=[Fix(f"Start {unit}", restart(unit) + again(look), [f"systemctl stop {unit}"],
                              f"Stop {unit}"),
                          Fix(f"What's wrong with {unit}?", do=lambda ui: whats_wrong(ui, unit))])


@rule(r"while connecting to upstream|bad gateway|no live upstreams|host not found in upstream \"([^\"]+)\"")
def _r_upstream(look, m, line):
    if m.group(1):
        return Finding("upstream", f"The site sends visitors on to {m.group(1)}, but that name can't be looked up. "
                       f"Check the name in the site's settings.", seen=line)
    where = re.search(r'upstream: "([^"]+)"', line)
    where = where.group(1) if where else ""
    sock = re.search(r"unix:([^:\"]+\.sock)", where + " " + line)
    if sock and "php" in sock.group(1):
        units = [os.path.basename(p)[:-8] for p in glob.glob("/lib/systemd/system/php*-fpm.service")]
        if not units:
            return Finding("upstream", "The site needs PHP, but PHP isn't installed.", seen=line,
                           fixes=[_install("php-fpm")])
        named = re.search(r"php[\d.]+", sock.group(1))
        unit = next((u for u in units if named and named.group(0) in u), None)
        if not unit:
            return Finding("upstream", f"The site asks for {named.group(0) if named else 'another PHP'}, but this "
                           f"server has {units[0]}. Change the version in the site's settings.", seen=line)
        return Finding("upstream", f"The site needs PHP, but {unit} is stopped.", seen=line,
                       fixes=[Fix(f"Start {unit}", restart(unit), [f"systemctl stop {unit}"], f"Stop {unit}")])
    port = re.search(r":(\d+)", where)
    if port and port_users(look, int(port.group(1))):
        return None
    failed = system.failed_services()
    cause = "The web server works, but the app behind the site doesn't answer"
    return Finding("upstream", cause + (f" (nothing listens on port {port.group(1)})" if port else "") +
                   (f". These services have stopped: {', '.join(failed)}." if failed else
                    ". Start the app that belongs to this site."), seen=line,
                   fixes=[Fix(f"What's wrong with {n}?", do=lambda ui, n=n: whats_wrong(ui, n)) for n in failed[:3]])


@rule(r"read-only file system")
def _r_readonly(look, m, line):
    found = check_readonly(look)
    if found:
        return found[0]
    path = next((p for p in re.findall(PATH_RE, line) if p.count("/") > 1), None)
    if not look.service or not path:
        return Finding("readonly", "The program tried to write to a place where nothing can be changed.", seen=line)
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    conf = f"/etc/systemd/system/{look.service}.service.d/jpp-write.conf"
    return Finding("readonly", f"{look.service} is only allowed to write in its own folders, and {folder} isn't one "
                   f"of them. The disk itself is fine.", seen=line, title=f"{look.service} may not write there",
                   fixes=[Fix(f"Let it write in {folder}", ["systemctl daemon-reload"] + again(look),
                              ["systemctl daemon-reload"], "Take that right away again",
                              files={conf: f"[Service]\nReadWritePaths={folder}\n"})])


@rule(r"could not get lock|is held by process (\d+)|dpkg frontend lock")
def _r_locked(look, m, line):
    pid = re.search(r"process (\d+)(?: \(([^)]+)\))?", line)
    name = pid.group(2) if pid and pid.group(2) else "another installation"
    if pid and not os.path.exists(f"/proc/{pid.group(1)}"):
        return Finding("apt_locked", "Another installation was running when this happened. It has finished, so you "
                       "can try again now.", seen=line)
    return Finding("apt_locked", f"Only one installation can run at a time, and {name} is busy. Wait a few minutes "
                   f"and try again. Stopping it halfway can damage the installed software.", seen=line)


@rule(r"dpkg was interrupted")
def _r_interrupted(look, m, line):
    return _interrupted(line)


@rule(r"unmet dependencies|fix-broken install|held broken packages")
def _r_broken(look, m, line):
    return _broken(line)


@rule(r"temporary failure in name resolution|could not resolve|name or service not known|EAI_AGAIN")
def _r_dns(look, m, line):
    found = check_network(look)
    return found[0] if found else Finding(
        "dns", "A name couldn't be looked up when this happened. Looking up names works now, so either it was short, "
        "or that one name doesn't exist.", seen=line, fixes=[Fix(f"Restart {look.service}", again(look))]
        if look.service else [])


@rule(r"out of memory|oom-kill|cannot allocate memory|killed process")
def _r_oom(look, m, line):
    found = check_oom(look)
    return found[0] if found else _oom(look, look.service or "a program", line)


@rule(r"Create(Profile|Device) failed: org\.freedesktop\.DBus\.Error\.(NoReply|TimedOut)|Failed to activate service .?'org\.freedesktop\.ColorManager")
def _r_colours(look, m, line):
    # Debian can set the helper up after the system bus has read its rules: the bus doesn't know the account colord then
    return Finding("colours", "For each printer, CUPS waits 25 seconds for its colour helper (colord). The helper is turned away, "
                   "because its account was made after the rules were read.", seen=line,
                   fixes=[Fix("Read the rules again", ["systemctl reload dbus"] + again(look), why="Nothing else is stopped by this.")])


@rule(r"start operation timed out|result 'timeout'")
def _r_timeout(look, m, line):
    if not look.service:
        return None
    path = f"/etc/systemd/system/{look.service}.service.d/jpp-timeout.conf"
    return Finding("timeout", f"{look.service} didn't get ready in time, so Linux gave up on it.", seen=line,
                   fixes=[Fix("Give it 5 minutes to start", ["systemctl daemon-reload"] + again(look),
                              ["systemctl daemon-reload"], "Go back to the old time",
                              files={path: "[Service]\nTimeoutStartSec=300\n"})])


@rule(r"start request repeated too quickly|start-limit-hit")
def _r_too_often(look, m, line):
    if not look.service:
        return None
    return Finding("too_often", f"{look.service} failed several times in a row, so Linux stopped trying. The first "
                   f"error in its logs tells why.", seen=line, fixes=[Fix(f"Try {look.service} again", again(look))])


# ---------- settings files ----------

LOCATIONS = [
    (r"in (/[^\s:\"]+):(\d+)", 1, 2),                             # nginx
    (r"parsing \[(/[^\]:]+):(\d+)\]", 1, 2),                      # haproxy
    (r"(/[^\s:\"]+):? line (\d+)", 1, 2),                         # ssh
    (r"line (\d+) of (/[^\s:\"]+)", 2, 1),                        # apache
    (r"file \"(/[^\"]+)\" line (\d+)", 1, 2),                     # postgresql
    (r"(/(?:etc|usr/lib|lib)/systemd/[^\s:]+):(\d+):", 1, 2),     # systemd
]

MEANINGS = [
    (r'unknown directive "([^"]+)"', 'the word "{0}" means nothing to it (a typo?)'),
    (r'directive "([^"]+)" is not terminated by ";"', 'a ; is missing at the end of the "{0}" line'),
    (r'unexpected end of file, expecting "\}"', "a closing }} is missing somewhere above"),
    (r'unexpected "\}"', "there is a }} too many, or a ; is missing just above it"),
    (r'invalid number of arguments in "([^"]+)"', '"{0}" has too many or too few values, or a ; is missing'),
    (r'duplicate default server for (\S+)', "two sites both want to be the main site for {0}"),
    (r'"([^"]+)" directive is duplicate', '"{0}" is there twice'),
    (r'"([^"]+)" directive is not allowed here', '"{0}" is in the wrong place'),
    (r"Bad configuration option: (\S+)", 'the option "{0}" doesn\'t exist (a typo?)'),
    (r"Invalid command '([^']+)'", 'the word "{0}" means nothing to it (a typo, or a module that is off)'),
    (r"unknown variable '([^'=]+)", 'the option "{0}" doesn\'t exist (a typo?)'),
    (r"unrecognized configuration parameter \"([^\"]+)\"", 'the option "{0}" doesn\'t exist (a typo?)'),
    (r"Unresolved Configuration[\s\S]*?>>> '(\S+)", 'the option "{0}" doesn\'t exist (a typo?)'),
    (r"Bad directive or wrong number of arguments", "the option doesn't exist, or it has the wrong number of values"),
    (r"Unknown (?:key|lvalue|section) (?:name )?'([^']+)'", 'the option "{0}" doesn\'t exist (a typo?)'),
    (r"Missing '='", "an = is missing"),
]


def meaning(message):
    for pattern, text in MEANINGS:
        m = re.search(pattern, message, re.I)
        if m:
            return text.format(*m.groups())
    return None


def locate(message):
    """(file, line number) that an error message points to, or None."""
    for pattern, f, n in LOCATIONS:
        m = re.search(pattern, message)
        if m:
            return m.group(f), int(m.group(n))
    return None


def _config_place(look, text):
    """Find the faulty file and line in an error text. Returns (path, line number, message) or None."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    for ln in lines:
        at = locate(ln)
        if at:
            return at[0], at[1], ln
    if look.service and configs.known_name(look.service) == "redis-server":
        m = re.search(r"at line (\d+)", text)
        if m:
            shown = re.search(r">>> '(.*)'", text)
            after = next((ln for ln in lines if "Bad directive" in ln or "argument" in ln), lines[-1])
            m2 = re.search(r"(/\S+\.conf)", look.unit.get("ExecStart", ""))
            return (m2.group(1) if m2 else "/etc/redis/redis.conf"), int(m.group(1)), \
                after + (f" ({shown.group(1)})" if shown else "")
        shown = re.findall(r"Unresolved Configuration[\s\S]*?>>> '(.*)'", text)        # Redis 8 and a word it doesn't know: only the line itself
        for path in configs.files_of("redis-server") if shown else []:
            for n, ln in enumerate((look.read(path) or "").splitlines(), 1):
                if ln.split() == shown[-1].split():
                    return path, n, f">>> '{shown[-1]}'"
    m = re.search(r"unknown (?:variable|option) '-*([\w-]+)", text)
    if m and look.service:
        for path in configs.files_of(look.service):
            for n, ln in enumerate((look.read(path) or "").splitlines(), 1):
                if re.match(rf"\s*{re.escape(m.group(1)).replace('_', '[-_]')}\b", ln):
                    return path, n, m.group(0) + "'"
    return None


def show_lines(text, number, around=2):
    """The faulty line with its neighbours, marked, like a small map."""
    lines = text.splitlines()
    out = []
    for n in range(max(1, number - around), min(len(lines), number + around) + 1):
        out.append(f"{'>' if n == number else ' '} {n:>4}  {lines[n - 1]}")
    return out


def _age(path):
    mins = (time.time() - os.stat(path).st_mtime) / 60
    if mins < 90:
        return f"{max(1, round(mins))} minutes ago"
    return f"{round(mins / 60)} hours ago" if mins < 60 * 36 else f"{round(mins / 1440)} days ago"


def bad_config(look, output):
    """A finding for a settings mistake, from what the program's own check said."""
    place = _config_place(look, output)
    if not place:
        return None
    path, number, message = place
    text = look.read(path)
    if text is None:
        return None
    short = os.path.basename(path)
    says = meaning(output) or re.sub(r"^.*?\[(?:emerg|error|alert)\]\s*(?:\d+#\d+:\s*)?", "", message).strip()
    cause = f"There is a mistake in {path} on line {number}: {says}."
    service, fixes = look.service, []
    saved = configs.last_working(path)
    if saved:
        with open(saved, errors="replace") as f:
            old = f.read()
        diff = list(difflib.unified_diff(text.splitlines(), old.splitlines(), "now", "last working copy", lineterm=""))
        fixes.append(Fix("Put back the last working copy", again(look), files={path: old},
                         desc=f"Saved {_age(saved)}. Shows what changes first", preview=diff))

    def edit(ui):
        from . import actions
        actions.edit_settings(ui, path, short, service, number)
    fixes.append(Fix(f"Open {short} at line {number}", do=edit, desc="Fix it yourself; checked before it is saved"))
    if re.match(r"/etc/nginx/sites-(available|enabled)/", path):
        fixes.append(_site_off(look, short))
    said = output.strip().splitlines()
    if len(said) > 12:                      # a whole log: only the part that tells it
        at = max((n for n, ln in enumerate(said) if ln.strip() == message.strip() or re.search(rf"\bline {number}\b", ln)), default=len(said) - 1)
        said = said[max(0, at - 1):at + 3]
    return Finding("config", cause, seen="\n".join(said), fixes=fixes, show=show_lines(text, number))


# ---------- checks: the machine itself ----------

def check_disk(look, limit=95):
    found = []
    code, out = look.run("df", "-P", "-x", "tmpfs", "-x", "devtmpfs", "-x", "squashfs", "-x", "overlay")
    rows = [ln.split(None, 5) for ln in out.splitlines()[1:]]
    if not any(len(r) == 6 and r[5] == "/" for r in rows):       # in a container / is an overlay
        code, out = look.run("df", "-P", "/")
        rows += [ln.split(None, 5) for ln in out.splitlines()[1:]]
    for r in rows:
        if len(r) < 6 or not r[4].rstrip("%").isdigit() or int(r[4].rstrip("%")) < limit:
            continue
        where = r[5]
        fixes = []
        if where in ("/", "/var"):
            fixes.append(Fix("Make some room", ["apt-get clean", "journalctl --vacuum-size=100M"],
                             desc="Clears downloaded installers and old logs. Your files stay",
                             why="Old log lines are gone after this; everything else stays."))
        fixes.append(Fix("Show the biggest folders", do=lambda ui, w=where: _action(ui, "disks.biggest", w),
                         desc="So you can delete what you don't need"))
        fixes.append(Fix("Remove software nothing uses", ["apt-get autoremove"], terminal=True,
                         desc="apt shows the list and asks once more"))
        found.append(Finding("disk_full", f"The disk for {where} is {r[4]} full ({system.gigabytes(int(r[3]) * 1024)} "
                             f"left). Programs stop working when they can't save anything.", seen=out, fixes=fixes))
    return found


def _action(ui, action_id, target=None):
    from . import actions
    actions.ACTIONS[action_id](ui, target)


def check_inodes(look, limit=95):
    code, out = look.run("df", "-Pi", "/")
    r = (out.splitlines() or [""])[-1].split(None, 5)
    if len(r) < 6 or not r[4].rstrip("%").isdigit() or int(r[4].rstrip("%")) < limit:
        return []

    def most(ui):
        ui.say("Counting files, this can take a moment...")
        _, listed = ui.capture(["du", "--inodes", "-xS", "/"], root=True, timeout=300)
        rows = sorted((ln for ln in listed.splitlines() if ln.split("\t")[0].isdigit()),
                      key=lambda ln: -int(ln.split("\t")[0]))
        ui.page("Folders with the most files", "\n".join(rows[:40]), command="sudo du --inodes -xS /")
    return [Finding("inodes", "The disk has room left, but it can't hold more files: there are too many small ones. "
                    "Often a program leaves thousands of session or cache files behind.", seen=out,
                    fixes=[Fix("Show folders with the most files", do=most)])]


def check_memory(look):
    pct = system.memory_percent()
    if pct is None or pct < 90:
        return []
    code, out = look.run("ps", "-eo", "%mem,rss,comm", "--sort=-rss")
    top = [ln.split(None, 2) for ln in out.splitlines()[1:4]]
    names = ", ".join(f"{p[2]} ({system.gigabytes(int(p[1]) * 1024)})" for p in top if len(p) == 3)
    return [Finding("memory", f"Memory is {pct}% full. The biggest users are {names}.", seen=out,
                    fixes=[_swap(look), Fix("Top by memory", do=lambda ui: _action(ui, "proc.mem"))])]


def _swap(look):
    """Offer 1 GB of swap when there is none and the disk has room."""
    code, out = look.run("swapon", "--show", "--noheadings")
    try:
        free = os.statvfs("/")
    except OSError:
        return None
    if out.strip() or os.path.exists("/swapfile") or free.f_bavail * free.f_frsize < 4e9:
        return None
    return Fix("Add 1 GB of swap", ["fallocate -l 1G /swapfile", "chmod 600 /swapfile", "mkswap /swapfile",
                                    "swapon /swapfile", "echo '/swapfile none swap sw 0 0' >> /etc/fstab"],
               ["swapoff /swapfile", "sed -i '\\|^/swapfile none swap|d' /etc/fstab", "rm /swapfile"],
               "Remove the swap again", desc="Disk space that helps out when memory is full")


def _oom(look, victim, seen):
    return Finding("oom", f"The memory was full, so Linux closed {victim} to keep the server running.", seen=seen,
                   fixes=[Fix(f"Start {look.service} again", again(look)) if look.service else None, _swap(look),
                          Fix("Top by memory", do=lambda ui: _action(ui, "proc.mem"))])


def check_oom(look):
    code, out = look.run("journalctl", "-k", "--since=-1day", "-g", "Out of memory: Killed process|oom-kill", "-o",
                         "short", "-n", "20", "--no-pager", "-q", root=True)
    lines = [ln for ln in out.splitlines() if "Killed process" in ln] if code == 0 else []
    if not lines:
        return []
    m = re.search(r"Killed process \d+ \(([^)]+)\)", lines[-1])
    return [_oom(look, m.group(1) if m else "a program", "\n".join(lines))]


@system.aside
def _reaches(host, port, timeout=2):
    try:
        socket.create_connection((host, port), timeout=timeout).close()
        return True
    except OSError:
        return False


def check_network(look):
    code, routes = look.run("ip", "route", "show", "default")
    code6, routes6 = look.run("ip", "-6", "route", "show", "default")
    manager = next((m for m in ("NetworkManager", "systemd-networkd", "networking") if system.unit_exists(m)
                    and system.is_enabled(m) in ("enabled", "enabled-runtime")), None)
    redo = Fix("Restart the network", [f"systemctl restart {manager}"],
               why="If you're connected from another computer, the connection can drop for a moment.") if manager else None
    if not routes.strip() and not routes6.strip():
        code, links = look.run("ip", "-br", "link")
        down = [ln.split()[0] for ln in links.splitlines() if " DOWN " in ln and not ln.startswith("lo")]
        return [Finding("network", "This server has no way out to the network. " +
                        (f"The network card {down[0]} is off or has no cable." if down else
                         "It got no address from the router."), seen=links, fixes=[redo])]
    code, _ = look.run("getent", "ahosts", "deb.debian.org", timeout=6)
    if code == 0:
        return []
    if not any(_reaches(h, p) for h, p in (("9.9.9.9", 53), ("1.1.1.1", 443), ("8.8.8.8", 53))):
        return [Finding("network", "This server is connected, but it can't reach the internet. Mostly that is the "
                        "router or the provider, not this server.", seen=routes, fixes=[redo])]
    path = "/etc/resolv.conf"
    text = look.read(path) or ""
    if "systemd/resolve" in os.path.realpath(path):
        fix = Fix("Restart the name lookup", ["systemctl restart systemd-resolved"])
    else:
        keep = [ln for ln in text.splitlines() if not re.match(r"\s*nameserver\b", ln)]
        fix = Fix("Use Quad9 and Cloudflare for names",
                  files={path: "\n".join(keep + ["nameserver 9.9.9.9", "nameserver 1.1.1.1"]) + "\n"},
                  why="Your network program may put its own servers back at the next start.",
                  after=lambda: (system.run(["getent", "ahosts", "deb.debian.org"], timeout=8)[0] == 0,
                                 "Names can be looked up again."))
    servers = ", ".join(re.findall(r"^\s*nameserver\s+(\S+)", text, re.M)) or "none"
    return [Finding("dns", f"The internet works, but names like debian.org can't be turned into addresses. The name "
                    f"servers in use ({servers}) don't answer.", seen=text, fixes=[fix])]


def check_clock(look):
    code, out = look.run("timedatectl", "show", "-p", "NTP", "-p", "CanNTP", "-p", "NTPSynchronized")
    p = dict(ln.split("=", 1) for ln in out.splitlines() if "=" in ln)
    if code != 0 or p.get("NTP") != "no" or p.get("NTPSynchronized") == "yes":
        return []
    if p.get("CanNTP") == "yes":
        fix = Fix("Keep the clock right by itself", ["timedatectl set-ntp true"], ["timedatectl set-ntp false"],
                  "Stop setting the clock by itself")
    else:
        fix = _install("systemd-timesyncd", "Keep the clock right by itself")
    return [Finding("clock", f"Nothing keeps this server's clock right. It says {time.strftime('%A %H:%M, %d %B %Y')}. "
                    f"With a wrong clock, HTTPS and updates stop working.", seen=out, fixes=[fix])]


def _install(package, label=None):
    return Fix(label or f"Install {package}", [f"apt-get install -y {q(package)}"],
               [f"apt-get remove -y {q(package)}"], f"Remove {package}", terminal=True)


def _interrupted(seen):
    return Finding("apt_interrupted", "Installing or updating software was cut off halfway. Until that is finished, "
                   "nothing else can be installed.", seen=seen,
                   fixes=[Fix("Finish the installation", ["dpkg --configure -a"], terminal=True)])


def _broken(seen):
    return Finding("apt_broken", "Some installed software needs other software that isn't there.", seen=seen,
                   fixes=[Fix("Install what is missing", ["apt-get --fix-broken install"], terminal=True,
                              desc="apt shows the list and asks once more")])


def check_packages(look):
    half = [n for n in glob.glob("/var/lib/dpkg/updates/*") if os.path.basename(n).isdigit()]
    code, audit = look.run("dpkg", "--audit")
    if half or "half" in audit or "not yet been configured" in audit or "only half" in audit:
        return [_interrupted(audit or "\n".join(half))]
    code, out = look.run("apt-get", "check", "-o", "Debug::NoLocking=true", root=True, timeout=30)
    if code != 0 and re.search(r"unmet dependencies|fix-broken", out, re.I):
        return [_broken(out)]
    return []


def check_readonly(look):
    try:
        with open("/proc/mounts") as f:
            rows = [ln.split() for ln in f]
    except OSError:
        return []
    root = [r for r in rows if r[1] == "/"]
    if not root or "ro" not in root[-1][3].split(",") or root[-1][2] in ("squashfs", "overlay"):
        return []
    return [Finding("readonly", "Linux made the disk read-only, so nothing can be saved. It does that to protect your "
                    "data when it finds a disk error, so make a backup soon.", seen=" ".join(root[-1]),
                    fixes=[Fix("Allow writing again", ["mount -o remount,rw /"],
                               why="If the disk is really damaged, Linux makes it read-only again.")])]


def check_fstab(look):
    code, out = look.run("findmnt", "--verify")
    text = look.read("/etc/fstab") or ""
    found, target = [], None
    for ln in out.splitlines():
        if ln and not ln.startswith(" "):
            target = ln.strip()
        elif "[E]" in ln and "unreachable" in ln and target:
            new = []
            for row in text.splitlines():
                p = row.split()
                if len(p) >= 4 and not row.lstrip().startswith("#") and p[1] == target and "nofail" not in p[3]:
                    row = row.replace(p[3], p[3] + ",nofail", 1) if p[3] not in p[0] + p[1] else \
                        "\t".join(p[:3] + [p[3] + ",nofail"] + p[4:])
                new.append(row)
            new = "\n".join(new) + "\n"
            if new.strip() == text.strip():
                continue
            found.append(Finding(
                "fstab", f"This server connects a disk to {target} when it starts, but that disk isn't there. The "
                f"next start can hang because of it.", seen=out,
                fixes=[Fix("Start without waiting for it", ["systemctl daemon-reload"], ["systemctl daemon-reload"],
                           "Wait for the disk again", files={"/etc/fstab": new},
                           desc="The disk still connects when it is there")]))
    return found


def check_certs(look):
    if not system.have("openssl"):
        return []
    found, seen = [], set()
    for name, on, path in system.nginx_sites():
        for cert in system.site_values(path, "ssl_certificate") if on else []:
            if cert in seen:
                continue
            seen.add(cert)
            code, out = look.run("openssl", "x509", "-enddate", "-noout", "-checkend", "259200", "-in", cert, root=True)
            if "notAfter" in out and code != 0:
                code, _ = look.run("openssl", "x509", "-noout", "-checkend", "0", "-in", cert, root=True)
                word = "has expired" if code else "expires within 3 days"
                found.append(Finding("cert", f"The HTTPS certificate of the site {name} {word}. Browsers warn "
                                     f"visitors when it is too old.", seen=out, fixes=[_renew()]))
    return found


def check_busy(look):
    try:
        load, cpus = os.getloadavg()[1], os.cpu_count() or 1
    except OSError:
        return []
    if load < cpus * 2:
        return []
    code, out = look.run("ps", "-eo", "%cpu,comm", "--sort=-%cpu")
    top = [ln.split(None, 1)[1].strip() for ln in out.splitlines()[1:4] if len(ln.split(None, 1)) == 2]
    return [Finding("busy", f"There is about {load / cpus:.0f} times more work than the processor can handle. The "
                    f"busiest programs are {', '.join(top)}.", seen=out,
                    fixes=[Fix("Top by CPU", do=lambda ui: _action(ui, "proc.cpu")),
                           Fix("Close a process", do=lambda ui: _action(ui, "proc.close"))])]


def check_reboot(look):
    if not os.path.exists("/run/reboot-required"):
        return []
    return [Finding("reboot", "An update only takes effect after the server has restarted.",
                    fixes=[Fix("Restart the server", do=lambda ui: _action(ui, "sys.reboot"))])]


def check_logins(look):
    if system.installed("fail2ban"):
        return []
    code, out = look.run("journalctl", "-u", "ssh", "-u", "sshd", "--since=-1day", "-g",
                         "Failed password|Invalid user", "-o", "cat", "-n", "5000", "--no-pager", "-q", root=True)
    n = len(out.splitlines()) if code == 0 else 0
    if n < 100:
        return []
    return [Finding("logins", f"Strangers tried {n} wrong passwords over SSH in the last day. That is common on the "
                    f"internet, but it is better to block them.", seen="\n".join(out.splitlines()[-30:]),
                    fixes=[Fix("Block them by themselves", do=lambda ui: _action(ui, "ban.install"))])]


CHECKS = [check_disk, check_inodes, check_readonly, check_oom, check_memory, check_network, check_packages,
          check_clock, check_fstab, check_certs, check_busy, check_logins, check_reboot]


# ---------- putting it together ----------

STAMP = re.compile(r"\b\d{4}[-/]\d\d[-/]\d\d[ T]?|\b\d\d:\d\d:\d\d(?:[.,]\d+)?Z?\b")


def from_text(look, lines):
    """Findings for error messages, one per kind of problem. The newest message counts."""
    lines = [STAMP.sub("", ln) for ln in lines if not harmless(ln)]          # so 08:49:12 is never read as port 49
    found = {}
    for pattern, fn in RULES:
        for line in reversed(lines):
            m = pattern.search(line)
            f = fn(look, m, line.strip()) if m else None
            if f:
                found.setdefault(f.key, f)
                break
    return list(found.values())


def _tidy(findings):
    """Most telling first; weak ones only when there is nothing better."""
    order = list(PROBLEMS)
    strong = [f for f in findings if f.key not in WEAK]
    if any(f.key in ("exec", "user", "workdir", "cert") for f in strong):      # these say it better
        strong = [f for f in strong if f.key != "missing" and not (f.key == "permission" and "step EXEC" in f.seen)]
    found, seen = [], set()
    for f in sorted(strong or findings, key=lambda f: order.index(f.key)):
        if (f.key, f.cause) not in seen:
            seen.add((f.key, f.cause))
            found.append(f)
    return found


def check_service(name, root):
    """Everything wrong with one service."""
    look = Look(name, root)
    state, load = look.unit.get("ActiveState"), look.unit.get("LoadState")
    if load == "not-found":
        package = {"ssh": "openssh-server", "mariadb": "mariadb-server", "docker": "docker.io"}.get(name, name)
        code, out = look.run("apt-cache", "policy", package)
        there = re.search(r"Candidate: (?!\(none\))\S+", out)
        return look, [Finding("not_installed", f"There is no service called {name} on this server.",
                              fixes=[_install(package)] if there else [])]
    if load == "masked":
        return look, [Finding("masked", f"Somebody blocked {name}, so it can't be started in any way.",
                              fixes=[Fix("Unblock and start it", [f"systemctl unmask {q(name)}"] + again(look),
                                         [f"systemctl stop {q(name)}", f"systemctl mask {q(name)}"],
                                         f"Block {name} again")])]
    lines = look.logs()
    found = []
    ok, out = None, ""
    if root or os.geteuid() == 0:
        ok, out = configs.check(name, lambda cmd: look.run(*cmd, root=True))
    if ok is False:
        found = [f for f in from_text(look, out.splitlines()) if f.fixes]
        found = found or [f for f in [bad_config(look, out)] if f] or from_text(look, out.splitlines())
    elif load in ("bad-setting", "error"):
        code, out = look.run("systemd-analyze", "verify", f"{name}.service", root=True)
        found = [f for f in [bad_config(look, out)] if f]
    if not found:
        found = from_text(look, lines)
        text = "\n".join(lines)
        if ok is None and state != "active" and all(f.key in WEAK for f in found):
            found = [f for f in [bad_config(look, text)] if f] or found
    if not found and state == "inactive":
        found = [Finding("stopped", f"{name} is switched off. Nothing seems broken.",
                         fixes=[Fix(f"Start {name}", again(look), [f"systemctl stop {q(name)}"], f"Stop {name}")])]
    return look, _tidy(found)


TOPICS = [
    (r"\b(internet|network|dns|online|connect\w*|resolv\w*|reach\w*)\b", ("network", "dns"), "the network and DNS"),
    (r"\b(disk|space|full|room)\b", ("disk_full", "inodes", "readonly"), "the disk"),
    (r"\b(slow|memory|ram|hang\w*|stuck)\b", ("memory", "oom", "busy", "disk_full"), "memory and processor"),
    (r"\b(clock|time)\b", ("clock",), "the clock"),
    (r"\b(updat\w*|install\w*|apt|package\w*)\b", ("apt_interrupted", "apt_broken", "apt_locked", "network", "dns",
                                                 "disk_full"), "installed software"),
]
KINDS = {"site": "web", "sites": "web", "website": "web", "websites": "web", "webserver": "web",
         "database": "db", "databases": "db", "login": "ssh", "mysql": "db"}
NOT_NAMES = {"it", "this", "that", "server", "computer", "machine", "something", "everything", "nothing", "internet",
             "network", "disk", "memory", "clock", "update", "updates", "error", "bash", "sudo", "e", "w", "sh",
             "connection", "command", "there", "i", "we", "dns", "wifi", "time", "app", "screen"}

# Words a sentence about trouble can start with, without naming anything.
NOT_THE_START = {"what", "what's", "whats", "why", "who", "how", "when", "where", "which", "wrong", "broken", "problem",
                 "problems", "help", "everything", "nothing", "something", "anything", "things", "stuff", "all", "still",
                 "not", "now", "please", "hi", "hello", "today", "suddenly", "they", "you", "he", "she", "site", "page"}


def name_in(line):
    """The service a sentence is about, or None."""
    names = [w.strip(":").lower() for w in match._names(line)]
    for w in names:
        name = configs.known_name(w.removesuffix(".service"))
        if re.fullmatch(r"[\w@.\-]+", name) and name not in NOT_NAMES and name not in KINDS and \
                system.unit_exists(name):
            return name
    for w in names:
        kind = KINDS.get(w)
        if kind == "web" and system.web_server():
            return system.web_server()
        if kind == "ssh":
            return system.ssh_service()
        if kind == "db":
            here = [n for n in ("mariadb", "mysql", "postgresql") if system.unit_exists(n)]
            if here:
                return here[0]
    m = re.match(r"^(?:what(?:'s|s| is) wrong with|why (?:is|does|won't|can't|doesn't|isn't)|my|the)?\s*([\w@\-]+)\s*"
                 r"(?:\s(?:won't|isn't|is|doesn't|can't|not|keeps|has|crashed|failed|stopped)\b|$)",
                 line.replace("\u2019", "'").strip().lower())
    if m and m.group(1) not in NOT_NAMES and m.group(1) not in match.STOP_WORDS and m.group(1) not in KINDS and \
            m.group(1) not in NOT_THE_START:
        return configs.known_name(m.group(1))
    return None


def is_message(line):
    """Pasted error text, rather than somebody's own words?"""
    return bool(match._ERROR_TEXT.search(line)) and (len(line.split()) > 5 or bool(re.search(r"[:\[(]", line)))


def whats_wrong(ui, target=None, line=""):
    """The whole flow: look, then show what was found with its fixes."""
    ui.say("Looking for the cause...")
    root = os.geteuid() == 0 or (ui.can_admin() and ui.ensure_root("to read the logs"))
    service = configs.known_name(target.removesuffix(".service")) if target else (name_in(line) if line else None)
    ui.say("Looking for the cause...")
    found, checked, look = [], "", Look(None, root)
    if line and is_message(line):
        if service:
            look = Look(service, root)
        found = from_text(look, [line]) or [f for f in [bad_config(look, line)] if f]
        checked = "that message"
    if not found and service:
        look, found = check_service(service, root)
        checked = f"{service}, its settings and its logs"
        if look.unit.get("ActiveState") == "active" and not found and service in ("nginx", "apache2"):
            found = check_certs(look)
    if not found and not service:
        found, checked = check_everything(root, line)
    ui.msg = ""
    if not found:
        nothing_found(ui, service, checked, line, root)
    elif len(found) == 1:
        show_finding(ui, found[0], service, line, len(ui.stack))
    else:
        depth = len(ui.stack)
        items = [Item(n + 1, f.title, f.cause, "call",
                      lambda f=f: show_finding(ui, f, getattr(f, "service", None) or service, line, depth))
                 for n, f in enumerate(found[:9])]
        ui.show(Screen(["j++", "What's wrong?"], "The first one is the most likely cause. Open one for the fix.", items,
                       status=[(f"I found {len(found)} problems", "bad")]))


def check_everything(root, line=""):
    look = Look(None, root)
    found = []
    for name in [p["name"] for p in system.health()[1] if p["kind"] == "service"][:5]:
        sub, more = check_service(name, root)
        for f in more or [Finding("too_often", f"{name} has stopped, but its logs don't show a cause I know.",
                                  title=f"{name} has stopped",
                                  fixes=[Fix(f"Start {name} again", again(sub)),
                                         Fix("Service logs", do=lambda ui, n=name: _action(ui, "services.logs", n))])]:
            f.service = name
            if name not in f.title:
                f.title = f"{name}: {f.title if f.title[1:2].isupper() else f.title[0].lower() + f.title[1:]}"
            found.append(f)
    for check in CHECKS:
        found += check(look)
    topic = next(((keys, what) for pattern, keys, what in TOPICS if line and re.search(pattern, line, re.I)), None)
    if topic:
        found.sort(key=lambda f: f.key not in topic[0])
        if not any(f.key in topic[0] for f in found):
            return found, f"{topic[1]} first, then the rest"
    return found, "services, disk, memory, network, clock and installed software"


def nothing_found(ui, service, checked, line, root=True):
    from . import report
    items = [Item(1, "Create a report", "One file with the logs an expert needs", "call",
                  lambda: report.create(ui, service, line))]
    if service:
        items.append(Item(2, f"Logs of {service}", "", "action", ("services.logs", service)))
        items.append(Item(3, f"Restart {service}", "Often enough by itself", "action", ("services.restart", service)))
    else:
        items.append(Item(2, "Recent errors", "From all programs, today", "action", ("logs.errors", None)))
    state = f" {service} is {system.is_active(service)}." if service else ""
    said = f"I looked at {checked} and found nothing I know.{state} A report helps somebody else find it."
    if not root:
        said = f"Without admin rights I can't read all settings and logs, and in the rest I found nothing I know.{state} Ask again and give the admin password, or ask an admin of this server."
    ui.show(Screen(["j++", "What's wrong?"], "None of the problems I know fits.", items, status=[(said, "plain")]))


def show_finding(ui, finding, service, line, depth):
    """One problem: the cause in the status box, the fixes as numbered boxes."""
    from . import report
    items = [Item(n + 1, f.label, f.desc, "call",
                  lambda f=f: apply(ui, finding, f, service, depth)) for n, f in enumerate(finding.fixes[:6])]
    if finding.seen:
        items.append(Item(len(items) + 1, "What I saw", "The message behind this", "call",
                          lambda: ui.page("What I saw", finding.seen)))
    items.append(Item(len(items) + 1, "Create a report", "One file with the logs an expert needs", "call",
                      lambda: report.create(ui, service, line or finding.cause)))
    screen = Screen(["j++", "What's wrong?", finding.title],
                    "Pick a fix. Nothing changes before you say yes." if finding.fixes else
                    "I can explain this one, but not fix it by myself.", items,
                    status=[(finding.title, "bad"), (finding.cause, "plain")])
    screen.show = finding.show
    ui.show(screen)


def apply(ui, finding, fix, service, depth):
    """Run a fix after a yes, remember how to undo it, and say whether it helped."""
    if fix.do:
        fix.do(ui)
        return
    lines = [finding.cause, ""] + ([fix.why, ""] if fix.why else [])
    if fix.preview:
        lines += ["What changes (- goes, + comes back):", ""] + fix.preview + [""]
    lines.append("This runs:")
    lines += [f"    sudo tee {p}   (new text)" for p in fix.files]
    lines += [f"    sudo {c}" for c in fix.cmds]
    if fix.files and not fix.preview:
        for path, text in fix.files.items():
            lines += ["", f"New in {path}:"] + _new_lines(path, text)
    can_undo = bool(fix.undo or fix.files)
    lines += ["", "You can undo it with: undo" if can_undo else "This one can't be undone with undo."]
    if not ui.confirm(f"{fix.label}?", lines, 1):
        return
    undo, done, out = list(fix.undo), [], ""
    code = 0
    for path, text in fix.files.items():
        code, out, back = write_file(ui, path, text)
        if code != 0:
            break
        undo = back + undo
        done.append(f"tee {path}")
    if code == 0 and fix.terminal:
        done += fix.cmds
        code = ui.interactive(" && ".join(fix.cmds), root=True)
    elif code == 0:
        ui.say(f"{fix.label}...")
        for c in fix.cmds:
            code, out = ui.capture(["sh", "-c", c], root=True, timeout=300)
            if c.startswith(FORGET):
                code = 0                    # nothing to forget is fine too
                continue
            done.append(c)
            if code != 0:
                break
    if done:
        history.add(f"Fix: {fix.label}", "; ".join(f"sudo {c}" for c in done), undo=undo or None,
                    undo_what=fix.undo_what or "Put the old files back", root=True)
    if code != 0:
        ui.fail(f"{fix.label} didn't work", out or "the command gave no reason", done[-1] if done else None)
        if undo and done:
            ui.msg += " Type undo to put things back."
        return
    ok, text = fix.after() if fix.after else (True, "")
    if ok and service:
        system.rest(1)                       # a service that crashes does so right away
        ok = system.is_active(service) == "active"
        text = f"{service} is running." if ok else ""
        if ok:
            configs.keep_working(service)
    ui.health_cache = None
    del ui.stack[depth:]
    if ok:
        ui.say(f"Fixed. {text}".strip())
    else:
        again_hint = f"what's wrong with {service}" if service else "what's wrong"
        ui.say(f"That is done, but it isn't solved yet, so there is a second cause. Type: {again_hint}", bad=True)


def _new_lines(path, text):
    try:
        with open(path, errors="replace") as f:
            old = f.read()
    except OSError:
        old = ""
    return [ln for ln in difflib.unified_diff(old.splitlines(), text.splitlines(), "now", "new", lineterm="", n=1)][2:]


def write_file(ui, path, text, root=True, mode=None):
    """Write a system file, keeping the old one. Returns (code, output, undo commands)."""
    there, _ = ui.capture(["test", "-e", path], root=root)
    if there != 0:
        folder, made = os.path.dirname(path), []
        while folder and not os.path.isdir(folder) and ui.capture(["test", "-d", folder], root=root, look=True)[0]:
            made, folder = [*made, folder], os.path.dirname(folder)
        if made:
            code, out = ui.capture(["mkdir", "-p", made[0]], root=root)
            if code != 0:
                return code, out, []
        back = [f"rm -f {q(path)}"] + ([f"rmdir --ignore-fail-on-non-empty {' '.join(map(q, made))} 2>/dev/null; true"] if made else [])
        if mode:                            # closed before anything secret goes in
            ui.capture(["install", "-m", mode, "/dev/null", path], root=root)
    else:
        backup = os.path.join(history.backup_dir(), os.path.basename(path))
        code, out = ui.capture(["cp", "-p", "--", path, backup], root=root)
        if code != 0:
            return code, out, []
        back = [f"cp -p {q(backup)} {q(path)}"]
        if mode:
            ui.capture(["chmod", mode, path], root=root)
    # Linux refuses "tee" on somebody else's file in a shared folder, like a crontab, also as root
    write = ["dd", f"of={path}", "conv=nocreat", "status=none"] if os.path.lexists(path) else ["tee", path]
    code, out = ui.capture(write, root=root, input_text=text)
    if code != 0:
        for c in back:
            ui.capture(["sh", "-c", c], root=root)
        out = "\n".join(ln for ln in out.splitlines() if ln.startswith("tee: ")) or out         # tee shows the whole text, too
    return code, out if code else "", back if code == 0 else []
