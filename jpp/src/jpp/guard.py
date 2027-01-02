"""What a command would do, worked out before it runs.

Three questions, all answered by reading the command, never by running it:

  danger(line)          does it delete data for good? (j++ asks for a typed yes)
  lockout(line, facts)  would it lock everybody out? (j++ refuses)
  read_only(line)       does it only look? (allowed in look-only mode)

danger() lists what is known to be bad. read_only() works the other way round:
it lists what is known to be safe, and anything it doesn't know counts as a change.
"""
import ipaddress
import os
import re

SEPARATORS = {";", ";;", "&", "&&", "|", "||", "|&", "(", ")", "\n"}
REDIRECTS = {">", ">>", ">|", "&>", "&>>", ">&", "<", "<<", "<<<", "<&", "<>"}
OPERATORS = sorted(SEPARATORS | REDIRECTS, key=len, reverse=True)
KEYWORDS = {"{", "}", "if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "time"}
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")
DISK = re.compile(r"/dev/(sd|vd|nvme|hd|mmcblk|xvd|mapper/|md|dm-|disk/)")
SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}


class Command:
    """One simple command: its words, the files it writes to with > and >>, and
    whether it came from xargs or find -exec (so it runs on many files)."""

    def __init__(self, argv, writes=(), many=False, env=(), hidden=False):
        self.argv, self.writes, self.many = list(argv), list(writes), many
        self.env, self.hidden = list(env), hidden
        self.root = False                 # typed with sudo in front

    @property
    def name(self):
        return os.path.basename(self.argv[0]) if self.argv else ""

    @property
    def args(self):
        return self.argv[1:]


# ---------- reading a shell line ----------

def _closing(text, i):
    """Index of the ) that closes a $( whose inside starts at i."""
    depth = 1
    while i < len(text):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unclosed $(")


def _tokens(line):
    """Yield ("word", text), ("op", text) and ("sub", text) for $(...) and `...`."""
    i, n, word, started = 0, len(line), [], False
    out = []

    def flush():
        nonlocal word, started
        if started:
            out.append(("word", "".join(word)))
        word, started = [], False

    def substitution(i):
        """Handle $( and ` at i. Returns the new index, or None if there is none."""
        if line.startswith("$(", i) and not line.startswith("$((", i):
            j = _closing(line, i + 2)
            out.append(("sub", line[i + 2:j]))
            word.append(line[i:j + 1])
            return j + 1
        if line[i] == "`":
            j = line.find("`", i + 1)
            if j < 0:
                raise ValueError("unclosed `")
            out.append(("sub", line[i + 1:j]))
            word.append(line[i:j + 1])
            return j + 1
        return None

    while i < n:
        ch = line[i]
        if ch == "\\" and i + 1 < n:
            word.append(line[i + 1])
            started = True
            i += 2
        elif ch == "'":
            j = line.find("'", i + 1)
            if j < 0:
                raise ValueError("unclosed '")
            word.append(line[i + 1:j])
            started = True
            i = j + 1
        elif ch == '"':
            started = True
            i += 1
            while True:
                if i >= n:
                    raise ValueError('unclosed "')
                if line[i] == '"':
                    i += 1
                    break
                if line[i] == "\\" and i + 1 < n and line[i + 1] in '"\\$`':
                    word.append(line[i + 1])
                    i += 2
                    continue
                j = substitution(i)
                if j is not None:
                    i = j
                    continue
                word.append(line[i])
                i += 1
        elif ch in " \t":
            flush()
            i += 1
        elif ch == "#" and not started:
            break
        else:
            started_before = started
            started = True
            j = substitution(i)
            if j is not None:
                i = j
                continue
            started = started_before
            op = next((o for o in OPERATORS if line.startswith(o, i)), None)
            if op:
                if op in REDIRECTS and word and "".join(word).isdigit():
                    word, started = [], False      # the 2 in 2>file
                flush()
                out.append(("op", op))
                i += len(op)
            else:
                word.append(ch)
                started = True
                i += 1
    flush()
    return out


def parse(line):
    """Every simple command in a shell line, with sudo, env, sh -c, xargs and
    find -exec unwrapped. Raises ValueError when a quote isn't closed."""
    commands, argv, writes, want = [], [], [], None
    hidden = False

    def finish():
        nonlocal argv, writes, want, hidden
        if argv or writes:
            commands.extend(expand(argv, writes, hidden=hidden))
        argv, writes, want, hidden = [], [], None, False

    for kind, text in _tokens(line):
        if kind == "sub":
            commands.extend(parse(text))
            hidden = True
        elif kind == "op":
            if text in SEPARATORS:
                finish()
            else:
                want = text
        elif want:
            is_fd = want in (">&", "<&") and (text.isdigit() or text == "-")
            if ">" in want and not is_fd:
                writes.append(text)
            want = None
        elif not argv and text in KEYWORDS:
            continue
        else:
            argv.append(text)
    finish()
    return commands


def _skip_options(args, with_value):
    """Drop leading options. with_value are the ones that take the next word."""
    i = 0
    while i < len(args) and args[i].startswith("-") and args[i] != "-":
        if args[i] == "--":
            return args[i + 1:]
        i += 2 if args[i] in with_value else 1
    return args[i:]


WRAPPERS = {
    "sudo": {"-u", "-g", "-p", "-h", "-C", "-T", "-U", "-D", "-R", "-r", "-t", "--user", "--group"},
    "doas": {"-u", "-C"}, "nohup": set(), "setsid": set(), "command": set(), "exec": {"-a"},
    "builtin": set(), "nice": {"-n"}, "ionice": {"-c", "-n", "-p"}, "stdbuf": {"-i", "-o", "-e"},
    "time": {"-o", "-f"}, "watch": {"-n", "-d", "--interval"}, "timeout": {"-s", "-k"},
    "xargs": {"-I", "-n", "-P", "-L", "-d", "-a", "-s", "-E"}, "env": {"-u", "-C", "-S"}, "busybox": set(),
}


def expand(argv, writes=(), many=False, hidden=False, depth=0):
    """The real command(s) behind a list of words."""
    argv, env = list(argv), []
    while argv and ASSIGN.match(argv[0]):
        env.append(argv.pop(0))
    if not argv or depth > 8:
        return [Command(argv, writes, many, env, hidden=hidden or depth > 8)]
    name, args = os.path.basename(argv[0]), argv[1:]
    if name in WRAPPERS:
        if name == "sudo" and any(a in ("-e", "--edit") for a in args[:3]):
            return [Command(["sudoedit"] + args, writes, many, env, hidden)]
        if name == "command" and args[:1] in (["-v"], ["-V"]):
            return [Command(argv, writes, many, env, hidden)]
        rest = _skip_options(args, WRAPPERS[name])
        if name == "env":
            while rest and ASSIGN.match(rest[0]):
                env.append(rest.pop(0))
        if name == "timeout" and rest:
            rest = rest[1:]
        if not rest:
            if name in ("sudo", "doas") and any(a in ("-i", "-s", "--login", "--shell") for a in args):
                return [Command(["bash"], writes, many, env, hidden)]
            return [Command(argv, writes, many, env, hidden)]
        inner = expand(rest, writes, many or name == "xargs", hidden, depth + 1)
        for c in inner:
            c.env = env + c.env
            c.root = c.root or name in ("sudo", "doas")
        return inner
    script = None
    if name in SHELLS:
        for i, a in enumerate(args):
            if re.fullmatch(r"-[a-z]*c[a-z]*", a) and i + 1 < len(args):
                script = args[i + 1]
                break
    elif name == "su":
        for i, a in enumerate(args):
            if a in ("-c", "--command") and i + 1 < len(args):
                script = args[i + 1]
    elif name == "eval":
        script = " ".join(args)
    if script is not None:
        try:
            inner = parse(script)
        except ValueError:
            inner = [Command(argv, hidden=True)]
        return inner + ([Command([], writes)] if writes else [])
    out = [Command(argv, writes, many, env, hidden)]
    if name == "find":
        for i, a in enumerate(args):
            if a in ("-exec", "-execdir", "-ok", "-okdir"):
                end = next((j for j in range(i + 1, len(args)) if args[j] in (";", "+")), len(args))
                out.extend(expand(args[i + 1:end], many=True, depth=depth + 1))
    return out


def commands_of(command):
    """Accepts a shell line or a ready list of words."""
    return parse(command) if isinstance(command, str) else expand(command)


def _short(args, letters):
    """Is one of these one-letter options there, also when joined, like -rf?"""
    return any(re.fullmatch(r"-[A-Za-z0-9]+", a) and any(ch in a[1:] for ch in letters) for a in args)


def _plain(args):
    return [a for a in args if not a.startswith("-")]


# ---------- does it delete data for good? ----------

SYSTEM_DIRS = {"/", "/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib64", "/proc", "/root", "/run",
               "/sbin", "/srv", "/sys", "/usr", "/var", "/opt"}

# Without these the server doesn't start, or nobody can log in.
_CORE = {f"/etc/{n}" for n in """passwd group shadow gshadow subuid subgid fstab crypttab sudoers sudoers.d ssh pam.d security nsswitch.conf hosts hostname resolv.conf login.defs shells
         profile environment ld.so.conf ld.so.conf.d ld.so.cache machine-id systemd apt dpkg default init.d udev netplan network NetworkManager ssl alternatives ssh/sshd_config
         ssh/sshd_config.d apt/sources.list apt/sources.list.d debian_version os-release cron.d cron.daily""".split()} | \
    {f"/var/{n}" for n in "lib log cache spool run lock tmp mail backups".split()} | {"/usr/local", "/usr/local/bin", "/usr/local/lib", "/usr/local/sbin", "/usr/local/share"}
_CORE_BELOW = ("/boot", "/dev", "/proc", "/sys", "/bin", "/sbin", "/lib", "/lib64", "/usr", "/var/lib")
FINE_BELOW = ("/usr/local", "/usr/src", "/var/lib/jpp")


def core(path):
    """Is this a file or folder that Linux itself needs, where it is?"""
    path = os.path.normpath(os.path.expanduser(path))
    below = any(path.startswith(d + "/") for d in _CORE_BELOW) and not any(path.startswith(d + "/") for d in FINE_BELOW)
    return path in SYSTEM_DIRS or path in _CORE or below


def _danger(c):
    n, a = c.name, c.args
    low = [x.lower() for x in a]
    for target in c.writes:
        if DISK.match(target):
            return f"It writes straight over the disk {target}."
    if n == "rm":
        if _short(a, "rR") or "--recursive" in a:
            return "It deletes a folder and everything in it."
        if c.many:
            return "It deletes every file it finds."
    if n in ("rm", "unlink", "mv"):
        gone = next((x for x in (_plain(a)[:-1] if n == "mv" else _plain(a)) if x.startswith(("/", "~")) and core(x) and not x.startswith("/dev/shm/")), None)
        if gone:
            return f"The server or one of its programs needs {gone}."
    if n == "find" and "-delete" in a:
        return "It deletes every file it finds."
    if n.startswith("mkfs") or n in ("wipefs", "blkdiscard", "mke2fs"):
        return "It erases a whole disk or partition."
    if n == "shred":
        return "It overwrites files so that nobody can get them back."
    if n == "dd" and any(x.startswith("of=/dev/") and x not in ("of=/dev/null", "of=/dev/stdout") for x in a):
        return "It writes straight over a disk."
    if n in ("tee", "cp", "mv", "install") and _plain(a) and \
            any(DISK.match(x) for x in (_plain(a) if n == "tee" else _plain(a)[-1:])):
        return "It writes straight over a disk."
    if n == "truncate":
        i = next((i for i, x in enumerate(a) if x in ("-s", "--size")), None)
        size = a[i + 1] if i is not None and i + 1 < len(a) else \
            next((x.split("=", 1)[-1].removeprefix("-s") for x in a if x.startswith(("-s", "--size="))), "0")
        files = [x for x in _plain(a) if x != size]
        if not size.startswith("+") and any(os.path.exists(os.path.expanduser(f)) for f in files):
            return "It cuts off or empties a file."
    if n == "userdel" and (_short(a, "r") or "--remove" in a):
        return "It deletes the person's home folder too."
    if n == "deluser" and any(x in ("--remove-home", "--remove-all-files") for x in a):
        return "It deletes the person's files too."
    if n in ("lvremove", "vgremove", "pvremove", "dropdb"):
        return "It deletes everything stored there."
    if n in ("zpool", "zfs") and "destroy" in low:
        return "It deletes everything stored there."
    if n == "btrfs" and "delete" in low:
        return "It deletes a whole part of the disk."
    if n == "sgdisk" and (_short(a, "Zzod") or any(x.startswith(("--zap", "--clear", "--delete")) for x in a)):
        return "It removes partitions from a disk."
    if n == "sfdisk" and not any(x in ("-l", "--list", "-d", "--dump", "-J", "--json") for x in a):
        return "It rewrites the partitions of a disk."
    if n == "parted" and any(x in ("rm", "mklabel", "mktable") for x in low):
        return "It removes partitions from a disk."
    if n in ("docker", "podman"):
        words = _plain(low)
        if words[:1] == ["volume"] and words[1:2] and words[1] in ("rm", "remove", "prune"):
            return "It deletes the data containers have stored."
        if words[:2] == ["system", "prune"]:
            return "It deletes stopped containers and unused images."
    if n in ("mysql", "mariadb", "psql", "sqlite3") and \
            re.search(r"\b(drop|truncate)\s+(database|table|schema|user)?", " ".join(low)):
        return "It deletes data from the database."
    if n == "mysqladmin" and "drop" in low:
        return "It deletes a whole database."
    if n == "redis-cli" and any(x in ("flushall", "flushdb") for x in low):
        return "It empties the database."
    if n == "crontab" and _short(a, "r"):
        return "It deletes all your scheduled jobs."
    if n == "rsync" and any(x.startswith("--delete") for x in a) and "--dry-run" not in a and not _short(a, "n"):
        return "It deletes files at the destination that aren't in the source."
    if n in ("chmod", "chown", "chgrp") and (_short(a, "R") or "--recursive" in a) and \
            any(os.path.normpath(x) in SYSTEM_DIRS for x in _plain(a)[1:]):
        return "It changes the rights of the whole system, which can stop it from starting."
    return None


def danger(line):
    """Plain-words reason why this deletes data for good, or None."""
    try:
        found = commands_of(line)
    except ValueError:
        return None        # the shell can't read it either, so nothing would run
    return next((r for r in map(_danger, found) if r), None)


# ---------- would it lock everybody out? ----------

REFUSE, ASK = "refuse", "ask"
SSH_UNITS = {"ssh", "sshd", "ssh.service", "sshd.service", "ssh.socket", "sshd.socket"}
NET_UNITS = {"networking", "NetworkManager", "systemd-networkd"}
ADMIN_GROUPS = ("sudo", "admin", "wheel")
NO_LOGIN = ("nologin", "false")


class Facts:
    """What lockout() needs to know. app.py fills it from the real machine."""

    ssh_ports = frozenset({22})
    client_ip = None              # where this person is connected from, if over SSH

    def client_card(self):        # the network card they come in through; None if unknown
        return None
    ssh_installed = True

    def admins(self):             # only people who can really log in and use sudo
        return set()

    def ufw_rules(self):          # lines like "ufw allow 22/tcp"; None if unknown
        return None

    def ufw_off(self):            # turned off: then no rule of it does anything
        return False

    def ufw_numbered(self, number):
        return ""

    def iptables_input(self):     # lines of iptables -S INPUT; None if unknown
        return None


def port_hit(spec, ports):
    """Does "22", "22/tcp", "20:25", "22,80" or "ssh" cover one of these ports?"""
    spec = spec.lower().strip("{}").split("/")[0]
    for part in re.split(r"[,\s]+", spec):
        if part in ("ssh", "openssh", "any"):
            return True
        nums = re.split(r"[:\-]", part)
        if all(x.isdigit() for x in nums) and nums[0]:
            low, high = int(nums[0]), int(nums[-1])
            if any(low <= p <= high for p in ports):
                return True
    return False


def _covers(source, ip):
    """Is ip inside source, like 10.0.0.0/8?"""
    if source in ("any", "0.0.0.0/0", "::/0", "anywhere"):
        return True
    try:
        return bool(ip) and ipaddress.ip_address(ip) in ipaddress.ip_network(source, strict=False)
    except ValueError:
        return False


def _after(args, *names):
    for i, a in enumerate(args):
        if a in names and i + 1 < len(args):
            return args[i + 1]
        for n in names:
            if n.startswith("--") and a.startswith(n + "="):
                return a.split("=", 1)[1]
    return None


def _ufw_targets_ssh(words, facts):
    """Words of a ufw rule after allow/deny. True if it covers remote login."""
    words = [w for w in words if w not in ("in", "log", "log-all")]
    if words[:1] == ["out"]:
        return False
    if "on" in words[:1]:
        # a rule for one card is about them only when they come in through it
        card, used = "".join(words[1:2]), facts.client_card()
        if used and used != card or not facts.client_ip and re.match(r"(vpn|wg|tun|virbr|lxcbr|docker|br-)", card):
            return False
        words = words[2:]
    if words and "from" not in words and "to" not in words:
        return port_hit(words[0], facts.ssh_ports)
    source = _after(words, "from") or "any"
    if source != "any" and not _covers(source, facts.client_ip):
        return False
    if _after(words, "proto") == "udp":
        return False
    to = words[words.index("to"):] if "to" in words else []
    port = _after(to, "port", "app")
    return port_hit(port, facts.ssh_ports) if port else True


def ufw_allows_ssh(rules, ports):
    for rule in rules or []:
        w = rule.lower().split()
        w = w[1:] if w[:1] == ["ufw"] else w
        if w[:1] and w[0] in ("allow", "limit") and "out" not in w[1:2]:
            plain = [x for x in w[1:] if x != "in"]
            port = _after(plain, "port", "app") if ("to" in plain or "from" in plain) else (plain or [""])[0]
            if port is None or port_hit(port, ports):
                return True
    return False


BLOCK_TEXT = ("I won't do that: it would block remote login (SSH, port {port}), and you couldn't get back in to "
              "undo it.")


def _firewall(c, facts):
    n, a = c.name, c.args
    port = min(facts.ssh_ports)
    refuse = (REFUSE, BLOCK_TEXT.format(port=port))
    if n == "ufw":
        w = [x.lower() for x in a if x not in ("--force",)]
        if "--dry-run" in w or not w:
            return None
        first_allow = (REFUSE, f"I won't do that yet: the firewall has no rule that lets remote login (SSH) in, so "
                               f"it would lock you out. First type: open port {port}")
        if w[0] == "insert":
            w = w[2:]
        elif w[0] == "prepend":
            w = w[1:]
        if not w:
            return None
        if w[0] == "enable" or (w[0] == "default" and w[1:2] and w[1] in ("deny", "reject")
                                and (w[2:3] or ["incoming"])[0] == "incoming"):
            if facts.ssh_installed and not ufw_allows_ssh(facts.ufw_rules(), facts.ssh_ports):
                return first_allow
            return None
        if w[0] in ("deny", "reject") and _ufw_targets_ssh(w[1:], facts):
            return refuse
        if w[0] == "delete" and w[1:] and not facts.ufw_off():
            rest = w[1:]
            if rest[0].isdigit():
                row = facts.ufw_numbered(int(rest[0])).lower()
                m = re.search(r"\]\s*(\S+).*\b(allow|limit)\b", row)
                if m and port_hit(m.group(1), facts.ssh_ports):
                    return refuse
            elif rest[0] in ("allow", "limit") and _ufw_targets_ssh(rest[1:], facts):
                return refuse
        return None
    if n in ("iptables", "ip6tables", "iptables-nft", "iptables-legacy", "ip6tables-nft", "ip6tables-legacy"):
        if (_after(a, "-t", "--table") or "filter") != "filter":
            return None
        rules = None

        def accepts_ssh():
            nonlocal rules
            rules = facts.iptables_input() if rules is None else rules
            return any("ACCEPT" in r and "-A" in r and "--dport" in r and
                       port_hit(_after(r.split(), "--dport", "--dports") or "", facts.ssh_ports)
                       for r in rules or [])
        if _after(a, "-P", "--policy") == "INPUT" and a[-1] in ("DROP", "REJECT"):
            return None if accepts_ssh() else refuse
        dport = _after(a, "--dport", "--dports", "--destination-port", "--destination-ports")
        jump = _after(a, "-j", "--jump")
        source = _after(a, "-s", "--source", "--src")
        if _after(a, "-A", "-I", "--append", "--insert") == "INPUT" and jump in ("DROP", "REJECT"):
            if source and not _covers(source, facts.client_ip):
                return None
            if dport:
                return refuse if port_hit(dport, facts.ssh_ports) else None
            narrowed = _after(a, "-p", "--protocol") in ("udp", "icmp") or _after(a, "-i") == "lo" or \
                "INVALID" in a or "-m" in a
            return None if narrowed or (accepts_ssh() and "-A" in a) else refuse
        if _after(a, "-D", "--delete") == "INPUT" and jump == "ACCEPT" and dport and \
                port_hit(dport, facts.ssh_ports):
            return refuse
        if any(x in ("-F", "--flush") for x in a):
            rows = facts.iptables_input() or []
            if any(r.startswith("-P INPUT DROP") for r in rows):
                return refuse
        return None
    if n == "nft":
        text = " ".join(a).lower()
        if re.search(r"\b(add|insert|replace)\s+rule\b", text) and re.search(r"\b(drop|reject)\b", text):
            m = re.search(r"dport\s+(\{[^}]*\}|\S+)", text)
            if m and port_hit(m.group(1), facts.ssh_ports):
                return refuse
        if "hook input" in text and "policy drop" in text:
            return refuse
        return None
    if n == "firewall-cmd":
        for x in a:
            if x == "--panic-on" or x == "--remove-service=ssh" or \
                    (x.startswith("--remove-port=") and port_hit(x.split("=", 1)[1], facts.ssh_ports)):
                return refuse
    return None


def _remote_login(c, facts):
    """Stopping SSH itself, or the network, from under yourself."""
    n, a = c.name, c.args
    over = facts.client_ip is not None
    stops_ssh = stops_net = False
    if n == "systemctl":
        words = _plain(a)
        if words and words[0] in ("stop", "restart", "try-restart", "kill") and any(w.removesuffix(".service") in ("dbus", "dbus-broker") for w in words[1:]):
            return ASK, ("dbus is how the parts of Linux talk to each other. Without a restart of the whole server, logins and "
                         "other things break after this. Better: restart the server.")
        if words and words[0] in ("stop", "disable", "mask", "kill"):
            stops_ssh = any(w in SSH_UNITS for w in words[1:])
            stops_net = words[0] == "stop" and any(w.removesuffix(".service") in NET_UNITS for w in words[1:])
    elif n == "service" and a[1:2] == ["stop"]:
        stops_ssh, stops_net = a[0] in SSH_UNITS, a[0] in NET_UNITS
    elif n in ("pkill", "killall"):
        stops_ssh = "sshd" in a
    elif n in ("apt", "apt-get", "aptitude") and any(x in ("remove", "purge", "autoremove") for x in a):
        stops_ssh = any(x in ("openssh-server", "ssh") for x in a)
    elif n == "ip" and "link" in a and "down" in a:
        stops_net = "lo" not in a
    elif n == "ifdown":
        stops_net = "lo" not in a
    if stops_ssh and over:
        return REFUSE, ("I won't do that: you're connected through remote login (SSH), and this turns it off, "
                        "so you couldn't get back in.")
    if stops_ssh:
        return ASK, "This turns off remote login (SSH). You can only log in at the machine itself after this."
    if stops_net and over:
        return ASK, "You're connected through the network, and this turns it off. Your connection will drop."
    return None


def _admins_removed(c, admins):
    """Which admins would lose their rights (or their login) through this command."""
    n, a = c.name, c.args
    words = _plain(a)
    if n in ("deluser", "delgroup", "groupdel"):
        if n == "deluser" and "--group" not in a:
            if len(words) == 1 or (len(words) > 1 and words[1] in ADMIN_GROUPS):
                return set(words[:1])
            return set()
        return set(admins) if any(w in ADMIN_GROUPS for w in words) else set()
    if n == "userdel":
        return set(words)
    if n == "gpasswd":
        group = words[-1] if words else ""
        if group in ADMIN_GROUPS:
            gone = _after(a, "-d", "--delete")
            if gone:
                return {gone}
            members = _after(a, "-M", "--members")
            if members is not None:
                return set(admins) - set(members.split(","))
        return set()
    if n == "usermod" and words:
        who = {a[-1]}
        groups = _after(a, "-G", "--groups")
        for x in a:                                   # joined, like -aG or -rG
            if re.fullmatch(r"-[a-zA-Z]*G", x) and x != "-G":
                groups = _after(a, x)
        adding = _short(a, "a") or "--append" in a
        taking = _short(a, "r") or "--remove" in a
        if groups is not None and not adding:
            named = set(groups.split(",")) & set(ADMIN_GROUPS)
            if (taking and named) or (not taking and not named):
                return who
        if _short(a, "L") or "--lock" in a:
            return who
        if (_after(a, "-s", "--shell") or "").endswith(NO_LOGIN):
            return who
        if _after(a, "-e", "--expiredate") not in (None, "", "-1"):       # today or later: the last admin must stay
            return who
    if n == "passwd" and words and (_short(a, "l") or "--lock" in a):
        return {words[0]}
    if n == "chage" and words and _after(a, "-E", "--expiredate") not in (None, "", "-1"):
        return {a[-1]}
    return set()


def lockout(line, facts):
    """(REFUSE or ASK, plain-words reason) if this could lock people out, else None."""
    try:
        found = commands_of(line)
    except ValueError:
        return None
    ask, gone, admins = None, set(), None
    for c in found:
        if not c.argv:
            continue
        for check in (_firewall, _remote_login):
            verdict = check(c, facts)
            if verdict and verdict[0] == REFUSE:
                return verdict
            ask = ask or verdict
        if c.name in ("deluser", "delgroup", "groupdel", "userdel", "gpasswd", "usermod", "passwd", "chage"):
            admins = facts.admins() if admins is None else admins
            gone |= _admins_removed(c, admins)
            keep = admins or {"root"}
            if gone & keep and not keep - gone:
                name = sorted(gone & keep)[0]
                return REFUSE, (f"I won't do that: {name} is the last admin. Without an admin nobody could manage "
                                f"this server. Make someone else an admin first: make NAME an admin")
    return ask


# ---------- does it only look? ----------

# Programs that can't change anything, whatever their options are.
LOOKERS = {
    "ls", "cat", "head", "tail", "wc", "cut", "tr", "grep", "egrep", "fgrep", "zcat", "zgrep", "stat", "du", "df",
    "free", "uptime", "uname", "whoami", "id", "groups", "who", "w", "last", "lastb", "lastlog", "ps", "pstree",
    "pgrep", "lsblk", "lscpu", "lsusb", "lspci", "lsmod", "lsof", "lsns", "netstat", "ping", "traceroute",
    "tracepath", "getent", "host", "nslookup", "dpkg-query", "apt-cache", "echo", "printf", "pwd", "cd", "true",
    "false", "type", "which", "whereis", "printenv", "cal", "sha256sum", "md5sum", "cmp", "diff", "findmnt",
    "vmstat", "iostat", "mpstat", "nproc", "arch", "locale", "getfacl", "readlink", "realpath", "basename",
    "dirname", "test", "[", "seq", "sleep", "clear", "tac", "nl", "rev", "column", "strings", "zless", "history",
}
SAFE_DIRS = ("/bin", "/sbin", "/usr/bin", "/usr/sbin", "/usr/local/bin", "/usr/local/sbin")

SYSTEMCTL_LOOK = {"status", "is-active", "is-enabled", "is-failed", "show", "cat", "get-default", "list-units",
                  "list-unit-files", "list-timers", "list-sockets", "list-dependencies", "list-jobs", "help",
                  "is-system-running"}
SUBCOMMANDS = {
    "apt": {"list", "search", "show", "policy", "depends", "rdepends"},
    "timedatectl": {"status", "show", "timesync-status", "list-timezones"},
    "hostnamectl": {"status"},
    "loginctl": {"list-sessions", "list-users", "session-status", "user-status", "show-session"},
    "resolvectl": {"status", "dns", "query", "domain", "statistics"},
    "docker": {"ps", "images", "logs", "inspect", "stats", "version", "info", "top", "port", "diff"},
    "podman": {"ps", "images", "logs", "inspect", "stats", "version", "info", "top", "port", "diff"},
    "certbot": {"certificates"},
    "ufw": {"status", "show", "version"},
    "nmcli": {"general", "device"},
    "networkctl": {"list", "status"},
    "env": set(),
}
MAY_BE_BARE = {"timedatectl", "hostnamectl", "loginctl", "resolvectl", "networkctl", "env"}


def _looks(c):
    n, a = c.name, c.args
    if not c.argv:
        return not c.writes and not c.env
    if c.env or c.hidden and n in SHELLS:
        return False
    if any(w != "/dev/null" for w in c.writes):
        return False
    if "/" in c.argv[0] and os.path.dirname(c.argv[0]) not in SAFE_DIRS:
        return False
    if c.root and n in ("less", "zless", "man"):
        return False                      # these can open a shell, and with sudo a root one
    if n in LOOKERS:
        return True
    words = _plain(a)
    if n == "find":
        return not any(x in ("-delete", "-exec", "-execdir", "-ok", "-okdir") or x.startswith(("-fprint", "-fls"))
                       for x in a)
    if n == "sort":
        return not (_short(a, "o") or any(x.startswith(("--output", "--compress")) for x in a))
    if n == "uniq":
        return len(words) <= 1
    if n == "tree":
        return not (_short(a, "o"))
    if n == "file":
        return not (_short(a, "C") or "--compile" in a)
    if n == "less":
        return not (_short(a, "oOk") or any(x.startswith(("--log", "--LOG", "--lesskey")) or x.startswith("+")
                                            for x in a))
    if n == "man":
        return not (_short(a, "PHC") or any(x.startswith(("--pager", "--html", "--config")) for x in a))
    if n == "date":
        return not words or all(x.startswith("+") for x in words) and not _short(a, "s")
    if n == "hostname":
        return not words and not _short(a, "Fb")
    if n == "command":
        return a[:1] in (["-v"], ["-V"])
    if n == "journalctl":
        return not any(x.startswith(("--vacuum", "--rotate", "--flush", "--sync", "--relinquish", "--smart",
                                     "--setup", "--update", "--cursor-file")) for x in a)
    if n == "systemctl":
        return "--failed" in a and not words or bool(words) and words[0] in SYSTEMCTL_LOOK or not a
    if n == "service":
        return a[1:2] == ["status"] or a == ["--status-all"]
    if n == "dpkg":
        return bool(a) and a[0] in ("-l", "-s", "-L", "-S", "-p", "--list", "--status", "--listfiles", "--search",
                                    "--audit", "-C", "--print-architecture")
    if n == "apt-get":
        return "check" in words or "-s" in a or "--simulate" in a
    if n in ("nginx", "sshd"):
        return bool(a) and all(x in ("-t", "-T", "-v", "-V", "-q") for x in a)
    if n == "haproxy":
        return "-c" in a                                    # only reads the settings and says whether they are right
    if n in ("apache2ctl", "apachectl"):
        return a in (["configtest"], ["-t"], ["-S"], ["-v"])
    if n == "visudo":
        return a == ["-c"]
    if n == "passwd":
        return a[:1] in (["-S"], ["--status"])
    if n == "sudo":                       # only what is left when there is no command behind it
        return "-l" in a
    if n == "systemd-analyze":
        return words[:1] != ["set-log-level"]
    if n == "crontab":
        return a == ["-l"] or len(a) == 3 and "-l" in a and "-u" in a
    if n == "ss":
        return not (_short(a, "KD") or any(x.startswith(("--kill", "--diag")) for x in a))
    if n == "ip":
        rest = []
        skip = False
        for x in a:
            if skip:
                skip = False
            elif x in ("-f", "-family", "-n", "-netns"):
                skip = True
            elif x in ("-b", "-batch", "-force"):
                return False
            elif not x.startswith("-"):
                rest.append(x)
        return bool(rest) and rest[0] != "netns" and (len(rest) == 1 or rest[1] in ("show", "list", "ls", "get", "s"))
    if n == "dig":
        return True
    if n == "dmesg":
        return not (_short(a, "CcDEn") or any(x.startswith(("--clear", "--read-clear", "--console")) for x in a))
    if n == "top":
        return _short(a, "sb")
    if n == "htop":
        return "--readonly" in a
    if n == "smartctl":
        return bool(a) and all(x in ("-a", "-H", "-i", "-x", "-A") or x.startswith("/dev/") for x in a)
    if n == "openssl":
        return a[:1] == ["x509"] and "-out" not in a and "-signkey" not in a
    if n == "blkid":
        return not _short(a, "cgw")
    if n == "swapon":
        return not words and all(x.startswith(("--show", "-s", "--noheadings", "--raw", "--bytes")) for x in a)
    if n == "mount":
        return not a or a == ["-l"]
    if n in ("docker", "podman") and words[:1] == ["inspect"]:
        return True
    if n in SUBCOMMANDS:
        if not words:
            return n in MAY_BE_BARE and not any(x.startswith(("--remove", "--set")) for x in a)
        if n in ("resolvectl",) and words[0] in ("dns", "domain"):
            return len(words) <= 2
        if n == "nmcli":
            return words[1:2] in ([], ["status"], ["show"])
        return words[0] in SUBCOMMANDS[n]
    return False


def read_only(command):
    """True only when every part of the command is known to change nothing."""
    try:
        found = commands_of(command)
    except ValueError:
        return False
    return bool(found) and all(_looks(c) for c in found)
