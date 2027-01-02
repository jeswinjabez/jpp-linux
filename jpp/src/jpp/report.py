"""Create report: everything an expert needs to help, in one text file.

Passwords, keys and tokens are taken out. Nothing is sent anywhere.
"""
import errno
import os
import re
import time

from . import __version__, configs, doctor, history, system

FOLDER = "~/jpp-reports"

_WORD = r"(?:pass(?:word|wd|phrase)?|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|credentials?|requirepass|masterauth)"
SECRETS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), "[key removed]"),
    (re.compile(r"(\b\w+://[^\s:/@]+:)[^\s@]+(@)"), r"\1[removed]\2"),
    (re.compile(r"(authorization\s*[:=]\s*)(?:(?:basic|bearer)\s+)?\S+", re.I), r"\1[removed]"),
    (re.compile(r"(\bbearer\s+)[\w.~+/=-]{8,}", re.I), r"\1[removed]"),
    (re.compile(r"(\bidentified\s+by\s+)(['\"]).*?\2", re.I), r"\1[removed]"),
    # password=x, "token": "x", --password x, DB_PASSWORD='x y'
    (re.compile(rf"([\w-]*{_WORD}[\w-]*[\"']?\s*[=:]\s*)(\"[^\"\n]*\"|'[^'\n]*'|[^\s\"',;&]+)", re.I), r"\1[removed]"),
    (re.compile(rf"(--?[\w-]*{_WORD}\s+)(\"[^\"\n]*\"|'[^'\n]*'|(?!-)\S+)", re.I), r"\1[removed]"),
    (re.compile(r"(\b(?:requirepass|masterauth)\s+)\S+", re.I), r"\1[removed]"),
    (re.compile(r"\beyJ[\w-]{8,}\.[\w-]+\.[\w-]+"), "[token removed]"),
    (re.compile(r"\b(?:gh[pousr]_\w{20,}|AKIA[0-9A-Z]{16}|sk-[\w-]{20,}|xox[abpr]-[\w-]{10,})"), "[token removed]"),
    (re.compile(r"\$(?:1|2[aby]?|5|6|y|argon2\w*)\$[^\s:]{8,}"), "[password hash removed]"),
]


def redact(text):
    for pattern, new in SECRETS:
        text = pattern.sub(new, text)
    return text


def parts(service=None):
    """(title, command, needs admin rights) for each part of the report."""
    rows = [
        ("System", ["uname", "-a"], False),
        ("Version", ["cat", "/etc/os-release"], False),
        ("Running since, and how busy", ["uptime"], False),
        ("Memory", ["free", "-h"], False),
        ("Disk space", ["df", "-h", "-x", "tmpfs", "-x", "devtmpfs"], False),
        ("Disk: number of files", ["df", "-i", "/"], False),
        ("Clock", ["timedatectl"], False),
        ("Failed services", ["systemctl", "--failed", "--no-pager"], False),
        ("Network addresses", ["ip", "-br", "addr"], False),
        ("Network routes", ["ip", "route"], False),
        ("Name servers", ["cat", "/etc/resolv.conf"], False),
        ("Open ports", ["ss", "-tulpn"], True),
    ]
    if service:
        rows += [
            (f"{service}: status", ["systemctl", "status", service, "--no-pager", "-l"], False),
            (f"{service}: how it is started", ["systemctl", "cat", service, "--no-pager"], False),
            (f"{service}: its last 300 log lines", ["journalctl", "-u", service, "-n", "300", "--no-pager"], True),
        ]
        from .doctor import OWN_LOGS
        for path in OWN_LOGS.get(configs.known_name(service), []):
            if "*" not in path:
                rows.append((f"{service}: {path}", ["tail", "-n", "150", path], True))
        check = configs.KNOWN.get(configs.known_name(service), (None, None))[1]
        if check and system.have(check[0]):
            rows.append((f"{service}: settings check", check, True))
    rows += [
        ("Errors since the last start", ["journalctl", "-b", "-p", "err", "-n", "150", "--no-pager"], True),
        ("Kernel warnings", ["journalctl", "-k", "-b", "-p", "warning", "-n", "80", "--no-pager"], True),
        ("Software changes", ["tail", "-n", "60", "/var/log/apt/history.log"], False),
    ]
    return rows


def create(ui, service=None, problem=""):
    """Collect everything, write the file, and show where it is."""
    if service is None and not problem:
        problem = ui.ask("What goes wrong, in a few words?", empty=True)
        if problem is None:                     # Esc, and not an empty answer
            return
        from .doctor import name_in
        service = name_in(problem) if problem else None
        service = service if service and system.unit_exists(service) else None
    ui.say("Collecting the logs, this can take a moment...")
    out = ["j++ report", "==========", "",
           f"Made:     {time.strftime('%Y-%m-%d %H:%M:%S %Z')} with j++ {__version__}",
           f"Problem:  {redact(problem) or 'not described'}",
           f"Service:  {service or 'none in particular'}", "",
           "Passwords, keys and tokens were taken out where j++ recognised them. Names, addresses",
           "of this server and its visitors are still in here, so read it before you share it.", ""]
    for title, cmd, root in parts(service):
        code, text = ui.capture(cmd, root=root, timeout=30)
        if cmd[0] == "journalctl":
            text = "\n".join(ln for ln in text.splitlines() if not doctor.harmless(ln))
        out += [f"## {title}", f"$ {' '.join(cmd)}", "", redact(text.rstrip()) or "(nothing)", ""]
    rows = history.load()[-30:]
    out += ["## Last things done in j++", ""]
    out += [redact(f"{r['time']}  {r['what']}  $ {r['command']}") for r in rows] or ["(nothing)"]
    try:
        path = save(out, service)
    except OSError as e:                                    # a full disk is when a report is needed most
        ui.page("Report", f"It couldn't be saved ({e.strerror}), so here it is to read and to copy.\n\n" + "\n".join(out))
        ui.say("The disk is full, so the report wasn't saved. To make room, type: what uses the most space" if e.errno == errno.ENOSPC else f"The report wasn't saved: {e.strerror}.", bad=True)
        return
    try:
        history.add("Created a report", f"write {path}")
    except OSError:
        pass
    from . import notepad
    notepad.open_file(ui, path, tell=f"Saved in {path}. To send it to somebody, type: download {path}")
    ui.say(f"Report saved: {path}")


def save(out, service):
    """Writes the lines into a new file that only this person may read, and gives its path."""
    folder = os.path.expanduser(FOLDER)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    about = "-" + re.sub(r"[^\w.-]", "_", service) if service else ""
    name = f"report-{time.strftime('%Y%m%d-%H%M%S')}{about}.txt"
    path, n = os.path.join(folder, name), 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, name[:-4] + f"-{n}.txt")
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write("\n".join(out) + "\n")
    return path
