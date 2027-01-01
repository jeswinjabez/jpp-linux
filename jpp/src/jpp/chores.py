"""Things an admin needs now and then. What a service depends on, deleted files that still use room, what a program does, crashes,
a stress test, the history of /etc, a word to everybody, start options of the kernel, names of disks, a stick from an ISO, and more."""
import json
import os
import re
import shlex
import socket
import time

from . import servers, system
from .network import pick_card, unit_of
from .power import warmth
from .steps import ACTIONS, Put, Run, absolute, action, carry_out, guided, is_number, lines_of, look, need, needs_admin, people, q, read, table, there
from .things import Thing
from .units import AGAIN, UNITS
from .upkeep import RELOAD, blocks, in_use, program


# ---------- services and programs ----------

BORING = re.compile(r"^(-|sysinit|basic|shutdown|multi-user|graphical|umount|local-fs|system|init)\b|\.(slice|scope)$")


@action("services.needs")
@guided("What a service depends on", "Which service")
def needs(ui, w, target=None, **said):
    given = said.get("service") or target
    names = [n for n, *_ in system.list_services()]
    name = given if given and system.unit_exists(given) else w.pick("Which service", names, given=given)
    p = system.show_unit(name, "Requires", "Requisite", "BindsTo", "Wants", "RequiredBy", "BoundBy", "WantedBy", "TriggeredBy")

    def group(*keys):
        return list(dict.fromkeys(u for k in keys for u in p.get(k, "").split() if not BORING.search(u)))
    parts = [("It can't run without", group("Requires", "Requisite", "BindsTo")), ("It also starts", group("Wants")), ("These can't run without it", group("RequiredBy", "BoundBy")),
             ("These also start it", group("WantedBy", "TriggeredBy"))]
    every = [u for _, units in parts for u in units]
    states = dict(zip(every, system.show_units(every, "ActiveState", "Description")))
    rows, things = [], []
    for head, units in parts:
        for n, u in enumerate(units):
            state = states.get(u, {}).get("ActiveState", "")
            rows.append((head if n == 0 else "", u.removesuffix(".service"), {"active": "running", "failed": "FAILED", "inactive": "stopped"}.get(state, state), states.get(u, {}).get("Description", "")[:44]))
            things.append(Thing("service", u.removesuffix(".service")) if u.endswith(".service") else None)
    ui.page(f"What {name} depends on", table(rows, ["", "Name", "Now", "What it is"], of=things) or f"{name} needs nothing special, and nothing needs it.")


DELETED = r"""find /proc/[0-9]*/fd -maxdepth 1 -type l -lname '/* (deleted)' -printf '%p\t%l\n' 2>/dev/null | while IFS='	' read -r p l; do
case $l in /memfd:*|/dev/*|/proc/*|/SYSV*|/i915*) continue;; esac; s=$(stat -L -c '%b %d:%i' "$p" 2>/dev/null) && echo "$s	$p	$l"; done"""


def deleted(ui):
    """[(bytes, pid, program, service or None, file)] of files that are deleted but still open, the biggest first."""
    _, out = look(ui, "sh", "-c", DELETED, root=True, timeout=60)
    seen, rows = set(), []
    for ln in out.splitlines():
        a, _, rest = ln.partition("\t")
        p, _, file = rest.partition("\t")
        size, _, one = a.partition(" ")
        if not size.isdigit() or one in seen or int(size) == 0:
            continue
        seen.add(one)
        pid = p.split("/")[2]
        code, name = system.run(["ps", "-o", "comm=", "-p", pid])
        if code == 0:
            rows.append((int(size) * 512, pid, name.strip(), unit_of(pid), file.removesuffix(" (deleted)")))
    return sorted(rows, reverse=True)


@action("disks.deleted")
def show_deleted(ui, target=None):
    ui.say("Looking for deleted files that are still open...")
    rows = deleted(ui)
    ui.say("")
    if not rows:
        ui.say("No deleted file uses room any more.")
        return
    total = system.gigabytes(sum(r[0] for r in rows))
    i = ui.choose(f"Deleted, but they still use {total}. Pick one to get its room back", lines_of([(system.gigabytes(s), n, u or "", f) for s, _, n, u, f in rows]), things=[Thing("process", p, title=f"{n} (number {p})", program=n) for _, p, n, _, _ in rows])
    if i is None:
        return
    size, pid, name, unit, file = rows[i]
    if unit and system.unit_exists(unit) and not unit.startswith(("user@", "ssh")):
        carry_out(ui, f"Restart {unit}?", [Run(f"systemctl restart {q(unit)}")], f"{unit} is restarted, and {system.gigabytes(size)} are free again.", [f"{name} still has {file} open. It was deleted, but its room only gets free when {name} lets go of it."], undoable=False)
    else:
        from .upkeep import close
        ui.say(f"{name} has it open. When it ends, the room is free again.")
        close(ui, int(pid), name, "TERM")


SECONDS = 10
OF_LINUX = re.compile(r"/(usr/)?lib(64)?/|/etc/ld\.so|/usr/share/locale")        # what every program opens when it starts


@action("proc.watch")
@guided("Watch what a program does", "Which program", "What")
def watch_program(ui, w, target=None, **said):
    pid = program(ui, w, said.get("name") or target)
    what = w.pick("What", [("files", "Which files it opens"), ("net", "With whom it talks"), ("slow", "What it waits for"), ("all", "Everything   (for people who know Linux well)")])
    if not need(ui, "strace", "This shows every wish that a program has to Linux."):
        return
    name = system.run(["ps", "-o", "comm=", "-p", pid])[1].strip() or "The program"
    file = f"/run/jpp-watch-{pid}-{int(time.time())}"             # only root can put something there
    more = {"files": "-e trace=%file -y", "net": "-e trace=%network -yy", "slow": "-c -w", "all": "-y"}[what]
    ui.say(f"Watching {name} for {SECONDS} seconds. It is a little slower meanwhile...")
    ui.capture(["sh", "-c", f"umask 077; timeout -s INT {SECONDS} strace -f -qq -s 60 {more} -o {file} -p {pid}; true"], root=True, timeout=SECONDS + 20)
    _, out = look(ui, "sh", "-c", f"head -c 400000 {file}", root=True)
    ui.capture(["rm", "-f", file], root=True)
    ui.say("")
    lines = [re.sub(r"^\d+ +", "", ln) for ln in out.splitlines()]
    if what == "files":
        seen = {}
        for ln in lines:
            m = re.search(r'"((?:/|[\w.])[^"]*)"', ln)
            if m:
                bad = "no such file" if "ENOENT" in ln else "not allowed" if re.search("EACCES|EPERM", ln) else ""
                n, _ = seen.get((m.group(1), bad), (0, 0))
                seen[(m.group(1), bad)] = (n + 1, 0)
        rows = [(f, system.many(n, "time"), bad) for (f, bad), (n, _) in sorted(seen.items(), key=lambda r: (bool(OF_LINUX.match(r[0][0])), -r[1][0]))]
        text = table(rows, ["File", "", ""], of=[Thing("file", r[0]) if r[0].startswith("/") and os.path.exists(r[0]) else None for r in rows])
    elif what == "net":
        seen = {}
        for ln in lines:
            for a in re.findall(r"(?:TCP|UDP|TCPv6|UDPv6):\[([^\]]+)\]", ln) + re.findall(r'sin_port=htons\((\d+)\), sin_addr=inet_addr\("([\d.]+)"\)', ln):
                a = a if isinstance(a, str) else f"{a[1]}:{a[0]}"
                a = a.split("->")[-1]
                seen[a] = seen.get(a, 0) + 1
        text = table([(a, system.many(n, "time")) for a, n in sorted(seen.items(), key=lambda r: -r[1])], ["Address and port", ""])
    elif what == "slow":
        rows = [ln.split() for ln in lines if re.match(r"^\s*\d+\.\d+ ", ln) and not ln.rstrip().endswith("total")]
        text = table([(WAITS.get(r[-1], r[-1]), f"{r[0]}%", f"{r[1]} s", system.many(int(r[3]), "time")) for r in rows[:15] if len(r) > 3 and r[3].isdigit()], ["What", "Of the time", "", ""])
    else:
        text = "\n".join(lines[-400:])
    ui.page(f"What {name} did in {SECONDS} seconds", text or "Nothing at all. It is asleep, or it only calculates.")


WAITS = {"futex": "for another part of itself", "epoll_wait": "for something to happen", "poll": "for something to happen", "ppoll": "for something to happen", "select": "for something to happen", "pselect6": "for something to happen", "clock_nanosleep": "it sleeps",
         "nanosleep": "it sleeps", "read": "reading", "pread64": "reading", "write": "writing", "pwrite64": "writing", "fsync": "for the disk", "fdatasync": "for the disk", "wait4": "for a program it started", "recvfrom": "for the network", "recvmsg": "for the network",
         "sendto": "sending", "sendmsg": "sending", "connect": "connecting", "openat": "opening files", "accept4": "for a visitor", "accept": "for a visitor"}


@action("proc.crashes")
def crashes(ui, target=None):
    if not need(ui, "systemd-coredump", "Nothing keeps what a program was doing when it crashed. This does, from now on.", "coredumpctl"):
        return
    ok, out = look(ui, "coredumpctl", "list", "--no-pager", "--json=short", root=True)
    try:
        rows = json.loads(out) if ok else []
    except ValueError:
        rows = []
    if not rows:
        ui.say("No program crashed since this is kept.")
        return
    rows = rows[::-1][:200]
    signals = {4: "impossible command", 6: "it gave up itself", 7: "broken memory", 8: "impossible sum", 11: "wrong place in the memory"}
    i = ui.choose("Programs that crashed, newest first", lines_of([(time.strftime("%d %b %H:%M", time.localtime(r.get("time", 0) / 1e6)), os.path.basename(str(r.get("exe") or "?")), signals.get(r.get("sig"), f"signal {r.get('sig')}"), folk_name(r.get("uid"))) for r in rows]))
    if i is None:
        return
    r = rows[i]
    ok, out = look(ui, "coredumpctl", "info", "--no-pager", str(r.get("pid")), root=True)
    ui.page(f"The crash of {os.path.basename(str(r.get('exe') or 'the program'))}", re.sub(r"(?m)^ {4,}", "    ", out) + "\n\nSend this to the people who make the program. For them, the lines after \"Stack trace\" say where it happened.")


def folk_name(uid):
    import pwd
    try:
        return pwd.getpwuid(int(uid)).pw_name
    except (KeyError, TypeError, ValueError):
        return ""


@action("sys.stress")
@guided("Stress test", "What", "Seconds")
def stress(ui, w, target=None, **said):
    typed = getattr(ui, "typed", "").lower()
    what = w.pick("What", [("cpu", "The processor"), ("memory", "The memory   (uses most of what is free)"), ("both", "Both at once")], given="memory" if re.search(r"\b(memory|ram)\b", typed) else "cpu" if re.search(r"\b(cpu|processor)\b", typed) else None)
    n = int(w.ask("Seconds", "For how many seconds?", "60", given=said.get("n"), check=is_number(5, 3600)))
    if not need(ui, "stress-ng", "This makes work for the processor and the memory, and measures it."):
        return
    before = warmth()[0]
    line = {"cpu": "--cpu 0 --cpu-method matrixprod", "memory": "--vm 1 --vm-bytes 70% --verify", "both": "--cpu 0 --vm 1 --vm-bytes 60% --verify"}[what]
    if not carry_out(ui, "Stress test?", [Run(f"cd /tmp && stress-ng {line} --timeout {n}s --metrics-brief 2>&1", timeout=n + 120, root=False)], "The stress test is done.", ["The server is slow for everybody meanwhile."], undoable=False):
        return
    out = ui.last_output
    rows = [(m.group(1), f"{float(m.group(2)):,.0f} per second") for m in re.finditer(r"(?m)^.*\] +(cpu|vm|matrix) +\d+ +[\d.]+ +[\d.]+ +[\d.]+ +([\d.]+)", out)]
    names = {"cpu": "Processor", "vm": "Memory"}
    warm = [f"{a[0]}: {a[1]:.0f} degrees before, {b[1]:.0f} at the end." for a, b in zip(before[:1], warmth()[0][:1])]
    bad = re.search(r"(?i)\bfailed: [1-9]|\bfail(?:ed|ure)\b(?!: 0)|error detected", out)
    ui.page("Stress test", table([(names.get(a, a), b) for a, b in rows], ["", "Work done"]) + "\n\n" + "\n".join(warm + ["Something went wrong: see below.\n\n" + out if bad else f"It ran for {system.many(n, 'second')} without a mistake.", "Write the numbers down: after a change, run it again and compare."]),
            status=[("Something failed", "bad")] if bad else [("No mistakes", "ok")])


# ---------- people ----------

@action("users.message")
@guided("A message to everybody who is logged in", "Message")
def message(ui, w, target=None, **said):
    code, out = system.run(["who"])
    names = sorted({ln.split()[0] for ln in out.splitlines() if ln.split()})
    text = w.ask("Message", "What shall they read?", given=said.get("text"), check=lambda t: None if len(t) <= 500 else "At most 500 letters, please.")
    if not names:
        ui.say("Nobody is logged in on a terminal right now, so nobody can read it.", bad=True)
        return
    carry_out(ui, "Send it?", [Run(["wall"], data=text + "\n", show=f"wall {shlex.quote(text[:60])}")], f"{', '.join(names)} can read it now.", ["It appears in their terminal, also in the middle of their work."], undoable=False)


@action("users.skel")
def skel(ui, target=None):
    ui.say("Every new person gets a copy of what is in this folder. People who are here already don't change.")
    ACTIONS["files.open"](ui, "/etc/skel")


# ---------- network ----------

def fits(ui, card, address, size):
    """Does a packet of this size arrive in one piece?"""
    return system.run(["ping", "-I", card, "-M", "do", "-c", "2", "-i", "0.2", "-W", "1", "-s", str(size - 28), address], timeout=6)[0] == 0


@action("net.mtu")
@guided("Size of the packets (MTU)", "Which card", "Test with", "Size")
def mtu(ui, w, target=None, **said):
    if not need(ui, "iputils-ping", "This sends packets of different sizes.", "ping"):
        return
    card = pick_card(ui, w, given=said.get("name") or target)
    now = int(read(ui, f"/sys/class/net/{card}/mtu") or 1500)
    _, way = system.run(["ip", "route", "show", "default", "dev", card])
    gate = re.search(r"via (\S+)", way)
    to = w.ask("Test with", "Which address shall answer? One far away finds a small place on the way:", gate.group(1) if gate else "1.1.1.1", check=lambda t: None if re.fullmatch(r"[\w.:-]+", t) else "An address or name, please.")
    ui.say(f"Sending packets of different sizes to {to}...")
    if not fits(ui, card, to, 576):
        ui.say(f"{to} doesn't answer to ping over {card}, so I can't measure it. Take another address.", bad=True)
        return
    low, high = 576, now
    if fits(ui, card, to, high):
        low = high
    while high - low > 1:
        mid = (low + high) // 2
        low, high = (mid, high) if fits(ui, card, to, mid) else (low, mid)
    ui.say("")
    if low >= now:
        ui.say(f"{now} is right for {card}: packets of that size arrive at {to} in one piece.")
    else:
        ui.say(f"Only packets up to {low} arrive at {to}. {card} sends {now}.")
    size = int(w.ask("Size", f"Biggest packet for {card}? It is {now} now:", str(low), check=is_number(576, 9216)))
    unit = f"jpp-mtu-{card}"
    if size == now and not os.path.exists(f"{UNITS}/{unit}.service"):
        ui.say(f"{card} keeps {now}.")
        return
    text = (f"# Made with j++.\n[Unit]\nDescription=Size of the packets of {card} (j++)\nAfter=network-online.target\nWants=network-online.target\n\n[Service]\nType=oneshot\nRemainAfterExit=yes\n"
            f"ExecStart=/usr/sbin/ip link set dev {card} mtu {size}\n\n[Install]\nWantedBy=multi-user.target\n")
    carry_out(ui, f"Packets of at most {size} for {card}?", [Put(f"{UNITS}/{unit}.service", text, "644"), Run(AGAIN, undo=AGAIN), Run(f"systemctl enable -q {unit}", undo=f"systemctl disable -q {unit}"),
                                                              Run(f"ip link set dev {card} mtu {size}", undo=f"ip link set dev {card} mtu {now}")], f"{card} sends packets of at most {size}.", ["Too big: pages hang for ever. Too small: a little slower."])


# ---------- /etc with a memory ----------

ETC = ["git", "-C", "/etc", "--no-pager"]


def remembered(ui):
    return need(ui, "etckeeper", "It keeps every change in /etc, the settings of the server, with the day, so you can look back.") if not os.path.isdir("/etc/.git") else True


@action("etc.history")
def etc_history(ui, target=None):
    if not remembered(ui):
        return
    ok, out = look(ui, *ETC, "log", "-200", "--date=format:%d %b %Y %H:%M", "--format=%h%x09%ad%x09%s", root=True)
    _, now = look(ui, *ETC, "status", "--short", root=True)
    rows = [ln.split("\t") for ln in out.splitlines() if ln.count("\t") >= 2] if ok else []
    waiting = [ln[3:] for ln in now.splitlines()]
    lines = ([f"Not written down yet: {system.many(len(waiting), 'file')}"] if waiting else []) + lines_of([(r[1], r[2][:90]) for r in rows])
    if not lines:
        ui.say("Nothing is written down yet. Type: write down the changes in etc")
        return
    i = ui.choose("Changes in /etc, newest first", lines)
    if i is None:
        return
    if waiting and i == 0:
        _, text = look(ui, *ETC, "diff", "HEAD", "--stat", "--patch", root=True)
        ui.page("Changed since the last note", "\n".join(ln for ln in now.splitlines()) + "\n\n" + hide(text) + "\n\nTo keep it, type: write down the changes in etc")
        return
    r = rows[i - bool(waiting)]
    _, text = look(ui, *ETC, "show", "--stat", "--patch", "--format=", r[0], root=True)
    ui.page(f"{r[1]}: {r[2][:60]}", (hide(text)[:200000] or "Nothing changed.") + f"\n\nTo bring one of these files back as it was before, type: bring back a file in etc from {r[0]}")


def hide(text):
    """Nobody has to see passwords in a list of changes."""
    return re.sub(r"(?im)^([-+ ].*?(?:pass(?:word|wd)?|secret|token|key)\S*\s*[=:]\s*)\S.*$", r"\1(hidden)", re.sub(r"(?m)^([-+ ][\w.-]+:)[$!*]\S*?(:.*)$", r"\1(hidden)\2", text))


@action("etc.keep")
@guided("Write down the changes in /etc", "What changed")
def etc_keep(ui, w, target=None, **said):
    if not remembered(ui):
        return
    _, now = look(ui, *ETC, "status", "--short", root=True)
    if not now.strip():
        ui.say("Everything in /etc is written down already.")
        return
    text = w.ask("What changed", "In a few words, what did you change?", check=lambda t: None if len(t) < 200 else "Shorter, please.")
    carry_out(ui, "Write it down?", [Run(["etckeeper", "commit", text])], f"Written down: {text}", [ln[3:] for ln in now.splitlines()[:12]], undoable=False)


@action("etc.back")
@guided("Bring back a file in /etc", "Which change", "Which file")
def etc_back(ui, w, target=None, **said):
    if not os.path.isdir("/etc/.git"):
        ui.say("Nobody keeps the changes in /etc yet. Type: history of etc", bad=True)
        return
    _, out = look(ui, *ETC, "log", "-200", "--date=format:%d %b %Y %H:%M", "--format=%h%x09%ad%x09%s", root=True)
    rows = [ln.split("\t") for ln in out.splitlines() if ln.count("\t") >= 2]
    typed = re.search(r"\b[0-9a-f]{7,12}\b", getattr(ui, "typed", ""))
    one = w.pick("Which change", list(zip([r[0] for r in rows[:-1]], lines_of([(r[1], r[2][:70]) for r in rows[:-1]]))), given=typed.group(0) if typed else None, hint="The file comes back as it was before that change", empty="There is no change yet that can be taken back.")
    _, out = look(ui, *ETC, "show", "--name-status", "--format=", one, root=True)
    files = [ln.split("\t")[-1] for ln in out.splitlines() if ln[:1] in "MD"]
    file = w.pick("Which file", [(f, f"/etc/{f}") for f in files], empty="That change only added new files.")
    ok, text = look(ui, *ETC, "show", f"{one}~:{file}", root=True)
    if not ok:
        ui.say(f"I can't read the old /etc/{file}.", bad=True)
        return
    _, mode = look(ui, "stat", "-c", "%a", f"/etc/{file}", root=True)
    carry_out(ui, f"Bring back /etc/{file}?", [Put(f"/etc/{file}", text, mode.strip() if re.fullmatch(r"[0-7]{3,4}", mode.strip()) else None, secret=bool(re.search("shadow|key|secret", file)))], f"/etc/{file} is as it was before.", ["A service that uses it needs a restart, or a reload of its settings."])


# ---------- start of the server ----------

OPTIONS = "/etc/default/grub.d/jpp-options.cfg"


@action("boot.option")
@guided("Start options of the kernel", "What now", "Option")
def option(ui, w, target=None, **said):
    if not (os.path.exists("/etc/default/grub") and (system.have("update-grub") or os.path.exists("/usr/sbin/update-grub"))):
        ui.say("This system doesn't start with GRUB, so it has no start options here.", bad=True)
        return
    old = read(ui, OPTIONS)
    m = re.search(r'(?m)^GRUB_CMDLINE_LINUX="\$GRUB_CMDLINE_LINUX (.*)"$', old or "")
    mine = m.group(1).split() if m else []
    running = (read(ui, "/proc/cmdline") or "").split()
    typed = re.search(r"\b([a-z][\w.-]*=[\w.,:/-]+)\s*$", getattr(ui, "typed", ""))
    what = w.pick("What now", [("see", "See what is used now"), ("add", "Add one"), *[(o, f"Take {o} out again") for o in mine]], given="add" if typed else None) if mine or not typed else "add"
    if what == "see":
        ui.page("Start options", "The server was started with:\n\n" + "\n".join(f"    {o}" for o in running) + ("\n\nAdded with j++:\n\n" + "\n".join(f"    {o}" for o in mine) if mine else ""))
        return
    if what == "add":
        new = w.ask("Option", "Which one? Like quiet, or mitigations=auto:", given=typed.group(1) if typed else None, check=lambda t: None if re.fullmatch(r"[A-Za-z][\w.-]*(=[\w.,:/@+-]+)?", t) else "One option without spaces, like nomodeset or console=ttyS0,115200")
        now = [o for o in mine if o.split("=")[0] != new.split("=")[0]] + [new]
        title, done = f"Start with {new}?", f"The next start uses {new}."
    else:
        now = [o for o in mine if o != what]
        title, done = f"Start without {what}?", f"The next start doesn't use {what} any more."
    text = "# Written by j++: options for the start of the kernel.\n" + (f'GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX {" ".join(now)}"\n' if now else "")
    carry_out(ui, title, [Put(OPTIONS, text, "644"), Run("update-grub 2>&1", undo="update-grub 2>&1", timeout=300)], done + " Next type: restart the server",
              ["A wrong option can stop the server from starting. Then choose the line with \"recovery mode\" in the start menu, and take it out again here."], level=2)


# ---------- disks ----------

LABEL = {"ext4": ("e2label {dev} {new}", 16, "e2fsprogs"), "ext3": ("e2label {dev} {new}", 16, "e2fsprogs"), "ext2": ("e2label {dev} {new}", 16, "e2fsprogs"), "xfs": ("xfs_admin -L {new} {dev}", 12, "xfsprogs"), "vfat": ("fatlabel {dev} {new}", 11, "dosfstools"),
         "exfat": ("exfatlabel {dev} {new}", 11, "exfatprogs"), "btrfs": ("btrfs filesystem label {where} {new}", 100, "btrfs-progs"), "swap": ("swaplabel -L {new} {dev}", 15, "util-linux")}


@action("disks.label")
@guided("Change the name of a disk", "Which one", "Name")
def label(ui, w, target=None, **said):
    flat = [b for b in blocks() if b["fstype"] in LABEL and str(b.get("ro")) not in ("1", "True")]
    dev = w.pick("Which one", list(zip([b["name"] for b in flat], lines_of([(b["name"], system.gigabytes(b["size"]), b["fstype"], b.get("label") or "no name yet", b.get("mountpoint") or "") for b in flat]))), given=target, empty="There is no disk here that can have a name.")
    b = next(x for x in flat if x["name"] == dev)
    line, most, package = LABEL[b["fstype"]]
    old = b.get("label") or ""
    new = w.ask("Name", "The new name, without spaces:", old, given=said.get("name"), check=lambda t: None if re.fullmatch(r"[\w.-]+", t) and len(t) <= most else f"Letters, digits, dots and dashes, at most {most}.")
    if new == old:
        ui.say(f"It is called {new} already.")
        return
    if b["fstype"] == "xfs" and b.get("mountpoint"):
        ui.say(f"{dev} must be disconnected for that. Type: disconnect a disk", bad=True)
        return
    if not need(ui, package, "This writes the name on the disk.", line.split()[0]):
        return
    where = q(b.get("mountpoint") or dev)
    make = line.format(dev=dev, new=q(new), where=where)
    back = line.format(dev=dev, new=q(old) if old else ("--" if b["fstype"] == "xfs" else "''"), where=where)
    plan = [Run(make, undo=back)]
    fstab = read(ui, "/etc/fstab") or ""
    if old and re.search(rf"(?m)^LABEL=\"?{re.escape(old)}\"?\s", fstab):
        plan += [Put("/etc/fstab", re.sub(rf"(?m)^LABEL=\"?{re.escape(old)}\"?(?=\s)", f"LABEL={new}", fstab)), RELOAD]
    carry_out(ui, f"Call {dev} {new}?", plan, f"{dev} is called {new} now.", ["What is on it stays as it is."])


@action("usb.write")
@guided("Write an ISO to a USB stick", "Which file", "Which stick")
def usb_write(ui, w, target=None, **said):
    path = absolute(w.path("Which file", "Which .iso or .img file?", "file", given=said.get("path") or target, check=lambda t: there(t) or (None if t.lower().endswith((".iso", ".img", ".raw")) else "It should end in .iso or .img")))
    size = os.path.getsize(path)
    flat = blocks()
    free = [b for b in flat if b["type"] in ("disk", "loop") and str(b.get("ro")) not in ("1", "True") and not in_use(b, flat) and b["size"] >= size]
    sticks = [b for b in free if str(b.get("rm")) in ("1", "True", "true")] or free
    dev = w.pick("Which stick", list(zip([b["name"] for b in sticks], lines_of([(b["name"], system.gigabytes(b["size"]), (b.get("model") or "").strip(), ", ".join(sorted({k.get("label") or k["fstype"] for k in b["kids"] or [b] if k.get("fstype")})) or "empty") for b in sticks]))),
                 empty=f"There is no free stick with room for {system.gigabytes(size)}. Put one in, wait a moment, and try again. Disks in use aren't offered.")
    big = next(b for b in sticks if b["name"] == dev)
    n = os.path.basename(dev)
    carry_out(ui, f"Write {os.path.basename(path)} to {dev}?", [Run(f"wipefs -a -q {dev}"), Run(f"dd if={q(path)} of={dev} bs=4M conv=fsync status=none", timeout=7200), Run(f"cmp -n {size} {q(path)} {dev}", show="compare every byte", timeout=7200)],
              f"{n} is ready, and every byte is right. A computer can start from it.", [f"Everything on {dev} ({system.gigabytes(big['size'])}, {(big.get('model') or 'no name').strip()}) is erased for good."], level=2, name=n, undoable=False)


# ---------- files ----------

WAYS = [("replace", "Replace a part of the name"), ("front", "Put something in front"), ("end", "Put something at the end, before the .ending"), ("number", "Give them numbers   (photo-001, photo-002...)"), ("small", "Only small letters, and no spaces"), ("ending", "Another ending   (.jpeg to .jpg)")]


def renamed(names, way, a="", b=""):
    """The new name of each file."""
    out = []
    for n, name in enumerate(names):
        stem, dot, ending = name.rpartition(".") if "." in name.lstrip(".") else (name, "", "")
        out.append({"replace": lambda: name.replace(a, b), "front": lambda: a + name, "end": lambda: stem + a + dot + ending, "number": lambda: f"{a}-{n + 1:0{max(3, len(str(len(names))))}d}{dot}{ending}",
                    "small": lambda: re.sub(r"\s+", "-", name.lower()), "ending": lambda: stem + "." + b.lstrip(".") if ending.lower() == a.lstrip(".").lower() else name}[way]())
    return out


@action("files.many")
@guided("Rename many files at once", "Which folder", "How", "What", "New")
def many(ui, w, target=None, **said):
    folder = absolute(w.path("Which folder", "In which folder?", "folder", given=said.get("path") or target))
    ok, out = look(ui, "find", folder, "-maxdepth", "1", "-type", "f", "-not", "-name", ".*", "-printf", "%f\\0", root=needs_admin(folder, write=False))
    names = sorted(n for n in out.split("\0") if n.strip())
    if not names:
        ui.say(f"There are no files in {folder}.", bad=True)
        return
    way = w.pick("How", WAYS)
    good = lambda t: "Without / please." if "/" in t else None             # noqa: E731
    a = b = ""
    if way == "replace":
        a = w.ask("What", "Which part of the name?", check=lambda t: good(t) or (None if any(t in n for n in names) else f"No file here has {t} in its name."))
        b = w.ask("New", "What instead? Leave it empty to take it out:", optional=True, blank="nothing", check=good)
    elif way == "ending":
        ends = sorted({n.rsplit(".", 1)[1] for n in names if "." in n})
        a = w.pick("What", ends, empty="No file here has an ending.")
        b = w.ask("New", "The new ending, like jpg:", check=lambda t: None if re.fullmatch(r"\.?\w+", t) else "Only letters and digits, please.")
    elif way != "small":
        a = w.ask("What", {"front": "What goes in front?", "end": "What goes at the end?", "number": "The name before the number, like photo:"}[way], check=good)
    pairs = [(x, y) for x, y in zip(names, renamed(names, way, a, b)) if x != y]
    new = [y for _, y in pairs]
    if not pairs:
        ui.say("No name would change.")
        return
    stays = set(names) - {x for x, _ in pairs}
    twice = next((y for y in new if new.count(y) > 1 or y in stays or not y.strip(". ")), None)
    if twice:
        ui.say(f"Two files would be called {twice}. Nothing was changed.", bad=True)
        return

    def moves(rows):
        """Over names in between, so that a and b can change places."""
        return "\n".join([f"mv -nT -- {q(x)} {q('.jpp-' + str(n))}" for n, (x, _) in enumerate(rows)] + [f"mv -nT -- {q('.jpp-' + str(n))} {q(y)}" for n, (_, y) in enumerate(rows)])
    root = needs_admin(folder)
    run = Run(["sh", "-c", f"cd {q(folder)} || exit 1\nset -e\n{moves(pairs)}"], undo=f"cd {q(folder)} || exit 1\nset -e\n{moves([(y, x) for x, y in pairs])}", show=f"rename {system.many(len(pairs), 'file')} in {folder}", root=root)
    text = lines_of([(x, f"-> {y}") for x, y in pairs[:12]]) + ([f"and {len(pairs) - 12} more"] if len(pairs) > 12 else [])
    carry_out(ui, f"Rename {system.many(len(pairs), 'file')}?", [run], f"{system.many(len(pairs), 'file')} renamed.", text)


@action("files.split")
@guided("Split a big file", "Which file", "How big")
def split(ui, w, target=None, **said):
    path = absolute(w.path("Which file", "Split which file?", "file", given=said.get("path") or target))
    size = os.path.getsize(path)
    mb = int(w.ask("How big", "How big may a part be, in MB?", str(max(1, min(1000, size // 4000000 or 1))), check=is_number(1, 100000)))
    if size <= mb * 1000000:
        ui.say(f"{os.path.basename(path)} is smaller than that ({system.gigabytes(size)}).")
        return
    n = -(-size // (mb * 1000000))
    if n > 999:
        ui.say(f"That would be {n} parts. Take bigger ones.", bad=True)
        return
    part = f"{path}.part-"
    carry_out(ui, f"Split {os.path.basename(path)} into {n} parts?", [Run(f"split -d -a 3 -b {mb}MB -- {q(path)} {q(part)}", undo=f"rm -f -- {q(part)}[0-9][0-9][0-9]", timeout=3600, root=needs_admin(path))],
              f"{n} parts are next to it: {os.path.basename(part)}000 to {n - 1:03d}.", ["The file itself stays.", "To make one file of them again, type: join the parts of a file"])


@action("files.join")
@guided("Join the parts of a file", "First part")
def join(ui, w, target=None, **said):
    first = absolute(w.path("First part", "Which part? Any of them, like film.mkv.part-000:", "file", given=said.get("path") or target, check=lambda t: there(t) or (None if re.search(r"\d{2,3}$", t) else "That doesn't look like a part: it should end in 000 or 001.")))
    stem = re.sub(r"\d{2,3}$", "", first)
    import glob
    parts = sorted(glob.glob(glob.escape(stem) + "[0-9][0-9]*"))
    to = re.sub(r"[.-]?part[.-]?$|\.$", "", stem)
    if os.path.exists(to):
        ui.say(f"{to} is there already. Give it another name first.", bad=True)
        return
    carry_out(ui, f"Join {system.many(len(parts), 'part')}?", [Run(f"cat -- {' '.join(q(p) for p in parts)} > {q(to)}", undo=f"rm -f -- {q(to)}", timeout=3600, root=needs_admin(to))], f"{to} is whole again.", [f"{os.path.basename(parts[0])} to {os.path.basename(parts[-1])}", "The parts stay."])


# ---------- for people who write programs ----------

@action("git.me")
@guided("Your name and mail for Git", "Name", "Mail")
def git_me(ui, w, target=None, **said):
    if not need(ui, "git", "Git keeps every version of your files."):
        return
    _, name = system.run(["git", "config", "--global", "user.name"])
    _, mail = system.run(["git", "config", "--global", "user.email"])
    new = w.ask("Name", "Your name, as others see it in Git:", name.strip(), check=lambda t: None if len(t) < 80 else "Shorter, please.")
    to = w.ask("Mail", "Your mail address there:", mail.strip(), given=said.get("email"), check=lambda t: None if re.fullmatch(r"[^@\s]+@[^@\s]+", t) else "Like anita@example.com")

    def put(key, value, was):
        return Run(["git", "config", "--global", key, value], undo=f"git config --global {key} {q(was)}" if was else f"git config --global --unset {key}", root=False)
    carry_out(ui, "Use this name in Git?", [put("user.name", new, name.strip()), put("user.email", to, mail.strip())], f"Git calls you {new} now.")


@action("python.env")
@guided("A Python environment for a project", "Which folder", "Packages")
def python_env(ui, w, target=None, **said):
    folder = absolute(w.path("Which folder", "For the project in which folder?", "folder", given=said.get("path") or target))
    if os.path.exists(f"{folder}/.venv/bin/python"):
        ui.say(f"{folder} has one already. To use it: source {folder}/.venv/bin/activate")
        return
    listed = os.path.exists(f"{folder}/requirements.txt")
    names = w.ask("Packages", "Which packages go in? Like flask requests. Leave it empty for " + ("the ones in requirements.txt:" if listed else "none:"), optional=True, blank="requirements.txt" if listed else "none", check=lambda t: None if re.fullmatch(r"[\w\[\]=<>!~., -]*", t) else "Names of packages, with spaces between.")
    if not need(ui, "python3-venv", "Debian wants packages of a project in a folder of their own, so that they don't mix with those of the system.", "python3-venv"):
        return
    root = needs_admin(folder)
    here = q(folder)
    plan = [Run(f"python3 -m venv {here}/.venv", undo=f"rm -rf -- {here}/.venv", root=root, timeout=300)]
    if names or listed:
        plan.append(Run(f"{here}/.venv/bin/pip install -q --disable-pip-version-check {' '.join(q(n) for n in names.split()) if names else f'-r {here}/requirements.txt'} 2>&1", root=root, timeout=1800, explain=lambda out: "One of the names doesn't exist." if "No matching distribution" in out else None))
    if carry_out(ui, f"Make a Python environment in {folder}?", plan, f"{folder}/.venv is ready."):
        ui.page("Your Python environment", f"To use it in a terminal:\n\n    cd {folder}\n    source .venv/bin/activate\n\nThen python and pip mean the ones of this project. The word deactivate leaves it.\n\nFor a service, give the whole path: {folder}/.venv/bin/python")


# ---------- another server like this one ----------

@action("servers.like")
@guided("Make a server like this one", "Which server", "What goes along")
def like(ui, w, target=None, **said):
    s = servers.pick(ui, w, said.get("server") or target, name="Which server", one=True)
    what = w.pick("What goes along", [("programs", "Only the programs"), ("all", "Programs, people with their login keys, time zone, language and firewall")])
    code, there_ = servers.on(s, "cat /etc/debian_version; apt-mark showmanual", False, 60)
    if code != 0:
        ui.say(f"{s['name']} doesn't answer. Type: check my servers", bad=True)
        return
    _, mine = system.run(["apt-mark", "showmanual"])
    _, installed = servers.on(s, "dpkg-query -W -f '${Package}\\n'", False, 60)
    skip = re.compile(r"^(linux-|grub|firmware-|shim|efibootmgr|os-prober|initramfs|intel-|amd64-|jpp$)")
    _, known = system.run(["sh", "-c", "apt-cache pkgnames"])
    _, origin = system.run(["sh", "-c", "dpkg-query -W -f '${Package}\\n' $(apt-mark showmanual) 2>/dev/null"], timeout=60)
    wanted = sorted(set(mine.split()) & set(origin.split()) & set(known.split()) - set(installed.split()))
    wanted = [p.split(":")[0] for p in wanted if not skip.search(p)]
    script = ["set -e", "export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1"]
    if wanted:
        script += ["apt-get update -q >/dev/null", f"for p in {' '.join(wanted)}; do if apt-cache show $p >/dev/null 2>&1; then echo $p; fi; done | xargs -r apt-get install -y -q >/dev/null"]
    lines = [f"Programs that are new there: {len(wanted)}" + (f" ({', '.join(wanted[:8])}{'...' if len(wanted) > 8 else ''})" if wanted else "")]
    if what == "all":
        names = []
        for name, _, home, shell in people():
            groups = [g for g in system.run(["id", "-nG", name])[1].split() if g != name]
            names.append(name)
            script += [*[f"getent group {g} >/dev/null || groupadd {g}" for g in groups], f"id {name} >/dev/null 2>&1 || useradd -m -s {q(shell)} {name}"] + ([f"usermod -aG {','.join(groups)} {name}"] if groups else [])
            ok, keys = look(ui, "cat", f"{home}/.ssh/authorized_keys", root=True)
            if ok and keys.strip():
                script += [f"h=$(getent passwd {name} | cut -d: -f6)", f"install -d -m 700 -o {name} -g $(id -gn {name}) $h/.ssh", f"touch $h/.ssh/authorized_keys; printf %s {q(keys.rstrip() + chr(10))} | while IFS= read -r k; do grep -qxF -- \"$k\" $h/.ssh/authorized_keys || printf '%s\\n' \"$k\" >> $h/.ssh/authorized_keys; done",
                           f"chown {name}: $h/.ssh/authorized_keys; chmod 600 $h/.ssh/authorized_keys"]
        zone = os.path.realpath("/etc/localtime").partition("zoneinfo/")[2]
        if zone:
            script.append(f"[ ! -e /usr/share/zoneinfo/{zone} ] || {{ ln -sf /usr/share/zoneinfo/{zone} /etc/localtime; echo {zone} > /etc/timezone; }}")
        rules = []
        if system.have("ufw"):
            ok, out = look(ui, "ufw", "show", "added", root=True)
            rules = [ln for ln in out.splitlines() if re.fullmatch(r"ufw [\w ./:'-]+", ln)]
            _, state = look(ui, "ufw", "status", root=True)
            script += ["command -v ufw >/dev/null || apt-get install -y -q ufw >/dev/null", f"ufw allow {s['port']}/tcp >/dev/null"] + [f"{r} >/dev/null" for r in rules] + (["ufw --force enable >/dev/null"] if "Status: active" in state else [])
        lines += [f"People: {', '.join(names) or 'none'}. They have no password there yet, only their login keys.", f"Time zone: {zone or 'stays'}", f"Firewall rules: {len(rules)}. Your way in stays open.", "The settings of the programs and their data stay here. For those: keep two folders the same, or move a database"]
    script.append("echo done")
    carry_out(ui, f"Make {s['name']} like {socket.gethostname()}?", [Run(servers.far(s, "\n".join(script)), show=f"(on {s['name']}) install what is missing" + (", add the people and the rules" if what == "all" else ""), root=os.geteuid() == 0, timeout=3600)], f"{s['name']} is ready.",
              lines + ["Nothing is taken away there."], undoable=False)


# ---------- an older version ----------

PAST = "/etc/apt/sources.list.d/jpp-past.list"
OLD = "[check-valid-until=no] https://snapshot.debian.org/archive"


@action("updates.older")
@guided("An older version of a package", "Which package", "Which version", "Which day")
def older(ui, w, target=None, **said):
    """Debian offers one or two versions. Its archive (snapshot.debian.org) has every one there ever was."""
    name = w.ask("Which package", "Which package?", given=said.get("package") or target, check=lambda t: None if system.installed(t) else f"{t} isn't installed here.")
    now = system.run(["dpkg-query", "-W", "-f=${Version}", name], plain=True)[1].strip()
    found = [ln.split("|")[1].strip() for ln in look(ui, "apt-cache", "madison", name)[1].splitlines() if ln.count("|") >= 2]
    found = [v for v in dict.fromkeys(found) if system.run(["dpkg", "--compare-versions", v, "lt", now])[0] == 0]
    choice = w.pick("Which version", [(v, v) for v in found] + [("past", "The one of an earlier day   (from Debian's archive)")], hint=f"Now it is {now}")
    apt = f"DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 apt-get install -y -q --allow-downgrades --allow-change-held-packages {name}"
    lines, plan, after = ["What uses it starts again.", "It stays at that version, also when there are updates, until you type: let it update again"], [], []
    if choice == "past":
        day = w.ask("Which day", "The one of which day? Like 2026-05-01:", check=lambda t: None if re.fullmatch(r"20\d\d-[01]\d-[0-3]\d", t) and t < time.strftime("%Y-%m-%d") else "A day in the past, like 2026-05-01")
        code, when = re.search(r"(?m)^VERSION_CODENAME=(\w+)", read(ui, "/etc/os-release") or ""), day.replace("-", "") + "T000000Z"
        code = code.group(1) if code else "stable"
        plan = [Put(PAST, f"# Made with j++, only for a moment.\ndeb {OLD}/debian/{when} {code} main\ndeb {OLD}/debian-security/{when} {code}-security main\n", "644"), Run("apt-get update -q", timeout=900)]
        version = f"$(apt-cache madison {name} | awk -F'|' '/snapshot.debian.org/ {{gsub(/ /, \"\", $2); print $2; exit}}')"
        after = [Run(f"mv {PAST} /var/lib/jpp/past.list; apt-get update -q", timeout=900)]
        lines.append("Debian's archive is slow: this can take a few minutes.")
    else:
        version = q(choice)
    if carry_out(ui, f"Take an older {name}?", [Run("install -d -m 755 /var/lib/jpp"), *plan, Run(f"{apt}={version}", timeout=1800, undo=f"{apt}={q(now)}", show=f"apt-get install --allow-downgrades {name}={choice if choice != 'past' else '(the version of that day)'}"),
                                                Run(f"apt-mark hold {name}", undo=f"apt-mark unhold {name}"), *after], f"{name} is an older version now, and stays there.", lines, level=1):
        ui.say(f"{name} is {system.run(['dpkg-query', '-W', '-f=${Version}', name], plain=True)[1].strip()} now, and stays there.")
