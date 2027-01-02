"""Keep it running, and disks: services, processes, disks, software, logs and the server itself. Services that already
worked in the first versions are in actions.py; jobs, backups and alerts have files of their own."""
import collections
import glob
import http.client
import json
import os
import re
import shlex
import shutil
import socket
import time
import urllib.request
import uuid

from . import configs, daytime, doctor, files, system
from . import people as folk
from .actions import _pick_service, edit_settings
from .steps import (ACTIONS, Put, Run, absolute, action, carry_out, guided, is_name, is_number, is_url, lines_of, look, matches, menu, need, new_folder, q,
                    read, table, there)
from .theme import S
from .things import Thing

RELOAD = Run("systemctl daemon-reload", undo="systemctl daemon-reload")


def clean_log(text):
    """A log without the host name in every line, and without j++'s own questions."""
    host = re.escape(socket.gethostname().split(".")[0])
    return "\n".join(re.sub(rf"^(\w{{3}} [ \d]\d \d\d:\d\d:\d\d) {host}\S* ", r"\1  ", ln) for ln in text.splitlines() if not doctor.harmless(ln))


LOG_LINE = re.compile(r"(\w{3} [ \d]\d \d\d:\d\d:\d\d) +(?:\S+ )?([\w@.:/-]+?)(?:\[\d+\])?: (.*)")


def log_line(text):
    """What a line of the system log is about."""
    m = LOG_LINE.match(text.strip())
    return Thing("logline", text.strip(), title=f"{m.group(2)}, {m.group(1)}", when=m.group(1), who=m.group(2), said=m.group(3)) if m else None


def service_thing(name, state=None):
    return Thing("service", name, state=state)


# ---------- services ----------

@action("services.status")
def service_status(ui, target=None, **said):
    name = _pick_service(ui, "Status of which service?", said.get("service") or target)
    if not name:
        return
    p = system.show_unit(name, "ActiveState", "SubState", "Result", "Description", "MainPID", "MemoryCurrent", "TasksCurrent", "NRestarts", "ActiveEnterTimestamp", "InactiveEnterTimestamp", "UnitFileState", "ExecMainStatus", "LoadState")
    if p.get("LoadState") == "not-found":
        ui.say(f"There's no service called {name} here.", bad=True)
        return
    from .actions import DOING
    state, sub_ = p.get("ActiveState", "?"), p.get("SubState", "")
    on = state in ("active", "reloading")
    word = "FAILED" if state == "failed" else "done, it only runs once" if on and sub_ == "exited" else DOING.get(state, state)
    since = " ".join((p.get("ActiveEnterTimestamp" if on else "InactiveEnterTimestamp") or "-").split()[1:3])
    memory = p.get("MemoryCurrent", "")
    rows = [("State", word), ("Since", since or "-"), ("What it is", p.get("Description", "-")),
            ("Starts with the server", {"enabled": "yes", "disabled": "no", "masked": "no, it is blocked", "static": "when another service needs it"}.get(p.get("UnitFileState", ""), p.get("UnitFileState") or "no"))]
    if on and p.get("MainPID", "0") != "0":
        rows += [("Program number", p["MainPID"]), ("Memory", system.gigabytes(int(memory)) if memory.isdigit() and int(memory) < 1 << 60 else "-"), ("Threads", p.get("TasksCurrent", "-") if p.get("TasksCurrent", "").isdigit() and len(p["TasksCurrent"]) < 9 else "-")]
    if p.get("NRestarts", "0") not in ("0", ""):
        rows.append(("Crashed and came back", f"{p['NRestarts']} times"))
    if state == "failed":
        rows.append(("Why", {"exit-code": f"it ended with an error (code {p.get('ExecMainStatus', '?')})", "signal": "it crashed", "timeout": "it took too long", "oom-kill": "the memory was full", "start-limit-hit": "it crashed too often"}.get(p.get("Result", ""), p.get("Result", "?"))))
    ok, out = look(ui, "journalctl", "-q", "--no-pager", "-n", "15", "-u", name, root=True)
    ui.page(f"Status of {name}", table(rows) + "\n\n## The last lines of its log\n" + (clean_log(out).strip() or "Nothing.") + (f"\n\nFor the cause and a fix, type: what's wrong with {name}" if state == "failed" else ""),
            things=service_thing(name, state), status=[(f"{name} is {word.split(',')[0]}" if state != "failed" else f"{name} has failed", "ok" if on else "bad" if state == "failed" else "warn")])


@action("services.clear")
def service_clear(ui, target=None, **said):
    """Forget that a service failed."""
    names = system.failed_services()
    name = said.get("service") or target
    if not name:
        if not names:
            ui.say("No services have failed.")
            return
        i = 0 if len(names) == 1 else ui.choose("Clear the failed mark of which service?", names, things=[service_thing(n, "failed") for n in names])
        if i is None:
            return
        name = names[i]
    if name not in names:
        ui.say(f"{name} has no failed mark.")
        return
    carry_out(ui, f"Clear the failed mark of {name}", [Run(f"systemctl reset-failed {q(name)}")], f"The failed mark of {name} is gone. It isn't started by this.", ask=False)


def can_check(name):
    """Does this service have a way to test its settings?"""
    return bool(configs.KNOWN.get(configs.known_name(name), (0, None))[1])


@action("services.check")
def service_check(ui, target=None, **said):
    name = said.get("service") or target
    if not name:
        names = [n for n, _, _ in system.list_services() if can_check(n)]
        if not names:
            ui.say("No service here has settings that can be tested.")
            return
        i = 0 if len(names) == 1 else ui.choose("Test the settings of which service?", names, things=[service_thing(n) for n in names])
        if i is None:
            return
        name = names[i]
    else:
        name = _pick_service(ui, "", name)
        if not name:
            return
    ok, out = configs.check(name, lambda cmd: ui.capture(cmd, root=True, look=True))
    if ok is None:
        ui.say(f"{name} has no way to test its settings. To see if it runs, type: status of {name}")
    elif ok:
        ui.say(f"The settings of {name} have no mistakes.")
    else:
        ui.fail(f"The settings of {name} have a mistake", out)


@action("services.logs")
def service_logs(ui, target=None, **said):
    name = _pick_service(ui, "Logs of which service?", said.get("service") or target)
    if name:
        ok, out = look(ui, "journalctl", "-q", "--no-pager", "-n", "500", "-u", name, root=True)
        ui.page(f"Log of {name} (newest last)", clean_log(out).strip() or f"{name} wrote nothing to the log.", things=log_line)


@action("services.reload")
def service_reload(ui, target=None, **said):
    name = _pick_service(ui, "Which service should read its settings again?", said.get("service") or target)
    if not name:
        return
    p = system.show_unit(name, "CanReload", "ActiveState", "LoadState")
    if p.get("LoadState") == "not-found":
        ui.say(f"There's no service called {name} here.", bad=True)
        return
    if p.get("ActiveState") != "active":
        ui.say(f"{name} isn't running. Type: start {name}", bad=True)
        return
    ok, out = configs.check(name, lambda cmd: ui.capture(cmd, root=True, look=True))
    if ok is False:
        ui.fail(f"The settings of {name} have a mistake, so I didn't use them", out)
        return
    if p.get("CanReload") == "yes":
        carry_out(ui, f"Reload {name}", [f"systemctl reload {q(name)}"], f"{name} uses its settings from now on. It didn't stop.", ask=False)
    else:
        carry_out(ui, f"Restart {name}?", [f"systemctl restart {q(name)}"], f"{name} is restarted and uses its settings.", [f"{name} can't read its settings while it runs, so it must restart."])


MADE = "# Made with j++."


def full_command(text):
    """A command with the whole path of its program, or None when there's no such program."""
    try:
        words = shlex.split(text)
    except ValueError:
        return None
    if not words:
        return None
    if re.search(r"[|&;<>$`*]", text) or words[0] in ("cd", "export"):
        return f"/bin/sh -c {q(text)}"
    program = os.path.expanduser(words[0])
    program = program if program.startswith("/") else shutil.which(program) or (os.path.abspath(program) if "/" in program else None)
    return shlex.join([program] + words[1:]) if program and os.path.exists(program) else None


def is_program(text):
    return None if full_command(text) else "I can't find that program. Give the whole path, like: /usr/bin/python3 /srv/app/main.py"


def for_unit(command):
    """systemd gives % and $ a meaning of its own."""
    return command.replace("%", "%%").replace("$", "$$")


@action("services.make")
@guided("Make a service", "Program", "Name", "Runs as", "Folder")
def make(ui, w, target=None, **said):
    line = w.ask("Program", "Which program, with its options? Like /srv/app/start.sh:", given=said.get("text"), check=is_program)
    command = full_command(line)
    parts = shlex.split(line) or [""]
    real = next((x for x in parts if "/" in x and os.path.isfile(os.path.expanduser(x))), parts[0])
    guess = re.sub(r"[^A-Za-z0-9_-]", "-", os.path.splitext(os.path.basename(real))[0]).strip("-") or "app"
    name = w.ask("Name", "Name for the service:", guess if not system.unit_exists(guess) else "", check=lambda t: is_name(t) or (f"There's already a service called {t}." if system.unit_exists(t) else None))
    who = w.pick("Runs as", [p[0] for p in folk.people()] + ["www-data", "root"], hint="Better not root, unless it needs admin rights")
    folder = w.ask("Folder", "It starts in the folder:", os.path.dirname(absolute(real)) if "/" in real and not real.startswith(("/usr", "/bin")) else "/", check=there)
    first = shlex.split(command)[0]
    if first != "/bin/sh" and not os.access(first, os.X_OK) and os.access(os.path.dirname(first), os.X_OK):
        ui.say(f"{first} may not be started as a program. Type: change permissions of {first}, and make it a program", bad=True)
        return
    text = (f"{MADE}\n[Unit]\nDescription={name}\nAfter=network-online.target\nWants=network-online.target\n\n[Service]\nExecStart={for_unit(command)}\nUser={who}\n"
            f"WorkingDirectory={absolute(folder)}\nRestart=on-failure\nRestartSec=5\n\n[Install]\nWantedBy=multi-user.target\n")
    unit = f"/etc/systemd/system/{name}.service"
    if carry_out(ui, f"Make the service {name}?", [Put(unit, text, "644"), RELOAD, Run(f"systemctl enable --now {name}", undo=f"systemctl disable --now {name}")],
                 f"{name} is running.", ["It starts now, again after a crash, and with the server."]):
        system.rest(2)
        if system.is_active(name) not in ("active", "activating") or system.show_unit(name, "NRestarts").get("NRestarts", "0") != "0":
            ui.say(f"{name} doesn't keep running. For the reason, type: what's wrong with {name}", bad=True)


def dropin(ui, name, **values):
    """Settings on top of a service's own, in a small file. None takes a setting out."""
    path = f"/etc/systemd/system/{name}.service.d/jpp.conf"
    old = dict(re.findall(r"(?m)^(\w+)=(.*)$", read(ui, path) or ""))
    new = {k: v for k, v in {**old, **values}.items() if v is not None}
    return Put(path, "# Written by j++.\n[Service]\n" + "".join(f"{k}={v}\n" for k, v in new.items()), "644")


@action("services.settings")
def service_settings(ui, target=None, **said):
    name = _pick_service(ui, "Which service?", said.get("service") or target)
    if not name:
        return
    p = system.show_unit(name, "Restart", "MemoryMax", "FragmentPath", "LoadState", "MemoryCurrent", "User")
    if p.get("LoadState") != "loaded":
        ui.say(f"There's no service called {name} here.", bad=True)
        return
    again = p.get("Restart", "no") not in ("no", "")
    limit = p.get("MemoryMax", "infinity")
    use = p.get("MemoryCurrent", "")

    def see():
        ok, out = look(ui, "systemctl", "cat", "--no-pager", f"{name}.service")
        ui.page(f"The service {name}", out)

    def restart_self():
        carry_out(ui, f"Start {name} again after a crash: {'off' if again else 'on'}?", [dropin(ui, name, Restart="no" if again else "on-failure", RestartSec=None if again else "5"), RELOAD],
                  f"After a crash, {name} {'stays off' if again else 'starts again by itself'}.")

    def memory():
        text = ui.ask(f"The most memory for {name}, in MB (0 for no limit):", "" if limit == "infinity" else str(int(limit) // 1048576))
        if not text:
            return
        if is_number(0, 10 ** 7)(text):
            ui.say("Type a number, like 500.", bad=True)
            return
        carry_out(ui, f"Limit the memory of {name}?", [dropin(ui, name, MemoryMax=f"{text}M" if text != "0" else "infinity"), RELOAD],
                  f"{name} {f'gets at most {text} MB' if text != '0' else 'has no memory limit'}.", ["When it wants more, Linux closes it, and the rest of the server goes on."] if text != "0" else [])
    choices = [("See how it is set up", see)]
    for f in list(configs.files_of(name))[:12]:
        choices.append((f"Edit {f}", lambda f=f: edit_settings(ui, f, f"the settings of {name}", name)))
    choices += [(f"Start again after a crash: {'on' if again else 'off'}", restart_self),
                (f"Memory limit: {'none' if limit == 'infinity' else system.gigabytes(int(limit))}" + (f" (uses {system.gigabytes(int(use))} now)" if use.isdigit() and int(use) < 1 << 60 else ""), memory)]
    if p.get("FragmentPath", "").startswith("/etc/systemd/system/"):
        choices.append((f"Edit {p['FragmentPath']}", lambda: unit_edit(ui, p["FragmentPath"], name)))
    menu(ui, f"The service {name}", choices, about=service_thing(name))


def unit_edit(ui, path, name):
    old = read(ui, path)
    edit_settings(ui, path, f"the service {name}")
    if read(ui, path) != old:
        ui.capture(["systemctl", "daemon-reload"], root=True)
        ui.say(f"Saved. To use it, type: restart {name}")


@action("services.slowboot")
def slowboot(ui, target=None):
    ok, out = look(ui, "systemd-analyze", "time")
    m = re.search(r"= *(.*)", out)
    if not m:
        ui.say("The server is still starting, or it can't tell how long it took.")
        return
    ok, blame = look(ui, "systemd-analyze", "blame", "--no-pager")
    rows = [(t.strip(), n.replace(".service", "")) for t, _, n in (ln.strip().rpartition(" ") for ln in blame.splitlines()[:25])]
    ui.page("What makes starting slow", f"The last start took {m.group(1).splitlines()[0]}.\n\n" + table(rows, ["Took", "Part"]) +
            "\n\nMany parts start at the same time, so these don't add up. To stop one from starting: do not start NAME at boot")


@action("services.unmake")
def unmake(ui, target=None, **said):
    name = said.get("service") or target
    own = {os.path.basename(p)[:-8]: (read(ui, p) or "").startswith(MADE) for p in sorted(glob.glob("/etc/systemd/system/*.service")) if not os.path.islink(p)}
    if not name:
        if not own:
            ui.say("There's no service that was made by hand here.")
            return
        names = sorted(own, key=lambda n: not own[n])
        with system.asked_once(names):
            states = [system.is_active(n) for n in names]
        i = ui.choose("Remove which service?", lines_of([(n, "made with j++" if own[n] else "made by hand", s) for n, s in zip(names, states)]), things=[service_thing(n) for n in names])
        if i is None:
            return
        name = names[i]
    if name not in own:
        ui.say(f"{name} belongs to installed software. To remove that, type: uninstall {name}" if system.unit_exists(name) else f"There's no service called {name}.", bad=True)
        return
    path = f"/etc/systemd/system/{name}.service"
    carry_out(ui, f"Remove the service {name}?", [Run(f"systemctl disable --now {name}", undo=f"systemctl enable --now {name}"), Run(f"mv {path} {path}.removed", undo=f"mv {path}.removed {path}"), RELOAD,
                                                  Run(f"systemctl reset-failed {name}", fine=True)], f"The service {name} is removed.", ["It stops, and doesn't start any more. The program itself and its files stay."])


# ---------- processes ----------

def measure(seconds=1.0):
    """[(cpu percent, memory bytes, pid, person, name, command, service)] of every program."""
    def ticks():
        found = {}
        for p in glob.glob("/proc/[0-9]*/stat"):
            try:
                with open(p) as f:
                    d = f.read()
                rest = d.rsplit(")", 1)[1].split()
                found[int(p.split("/")[2])] = (int(rest[11]) + int(rest[12]), int(rest[21]), d[d.index("(") + 1:d.rindex(")")])
            except (OSError, ValueError, IndexError):
                pass
        return found
    a, start = ticks(), time.monotonic()
    system.rest(seconds)
    b, took = ticks(), time.monotonic() - start
    hz, page, rows = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE"), []
    import pwd
    from .network import unit_of
    for pid, (t, pages, name) in b.items():
        if pages == 0 or pid == os.getpid():
            continue
        try:
            uid = os.stat(f"/proc/{pid}").st_uid
            with open(f"/proc/{pid}/cmdline") as f:
                command = f.read().replace("\0", " ").strip()
        except OSError:
            continue
        try:
            who = pwd.getpwuid(uid).pw_name
        except KeyError:
            who = str(uid)
        unit = unit_of(pid) or ""
        rows.append((100 * (t - a.get(pid, (t,))[0]) / hz / took, pages * page, pid, who, name, command or name, "" if unit.startswith(("user@", "session")) else unit))
    return rows


def programs(ui, title, rows, note=""):
    """A list of programs; picking one shows what can be done with it."""
    if not rows:
        ui.say("No program matches.")
        return
    shown = rows[:200]
    i = ui.choose(title, lines_of([(name, f"{cpu:.0f}%", system.gigabytes(mem), who, unit or "-", command[:60]) for cpu, mem, _, who, name, command, unit in shown]), hint=note or "Name, CPU, memory, person, service",
                  status="health", things=[Thing("process", str(pid), title=f"{name} (number {pid})", program=name, unit=unit) for _, _, pid, _, name, _, unit in shown])
    if i is None:
        return
    cpu, mem, pid, who, name, command, unit = shown[i]
    acts = [("Details", lambda: details(ui, pid, name)), ("Files it has open", lambda: ACTIONS["proc.files"](ui, str(pid))), ("Give it less priority", lambda: ACTIONS["proc.nice"](ui, str(pid)))]
    if unit:
        acts += [(f"Restart its service, {unit}", lambda: ACTIONS["services.restart"](ui, unit)), (f"Stop its service, {unit}", lambda: ACTIONS["services.stop"](ui, unit))]
    acts += [("Close it", lambda: close(ui, pid, name, "TERM")), ("Force close", lambda: close(ui, pid, name, "KILL"))]
    menu(ui, f"{name} (number {pid})", acts, about=Thing("process", str(pid), title=f"{name} (number {pid})", program=name, unit=unit))


def details(ui, pid, name):
    code, out = system.run(["ps", "-o", "ppid=,user=,stat=,nlwp=,etime=,args=", "-p", str(pid)])
    p = out.split(None, 5)
    if code != 0 or len(p) < 6:
        ui.say(f"{name} has ended.")
        return
    code, parent = system.run(["ps", "-o", "comm=", "-p", p[0]])
    ui.inner("proc.about", str(pid))
    ui.page(f"The program {name}", table([("Number", str(pid)), ("Person", p[1]), ("Started by", f"{parent.strip()} (number {p[0]})"), ("Running for", p[4]), ("Threads", p[3]), ("Command", p[5].strip())]))


def close(ui, pid, name, sig):
    lines = ["Unsaved work in it is lost."] if sig == "KILL" else [f"{name} is asked to close, and can save its work first."]
    carry_out(ui, f"{'Force close' if sig == 'KILL' else 'Close'} {name}?", [Run(f"kill -{sig} {pid}", root=os.stat(f"/proc/{pid}").st_uid != os.geteuid() if os.path.exists(f"/proc/{pid}") else True)], f"{name} was {'closed' if sig == 'KILL' else 'asked to close'}.", lines)


@action("proc.cpu")
def top_cpu(ui, target=None):
    ui.say("Measuring for a second...")
    rows = sorted(measure(), key=lambda r: (-round(r[0]), -r[1]))
    ui.msg = ""
    programs(ui, "Top by CPU", rows)


@action("proc.mem")
def top_mem(ui, target=None):
    ui.say("Measuring for a second...")
    rows = sorted(measure(), key=lambda r: -r[1])
    ui.msg = ""
    programs(ui, "Top by memory", rows)


@action("proc.person")
@guided("Programs of one person", "Who")
def of_person(ui, w, target=None, **said):
    rows = measure()
    names = collections.Counter(r[3] for r in rows)
    name = w.pick("Who", list(zip(list(names), lines_of([(n, system.many(c, "program")) for n, c in names.items()]))), given=said.get("person") or target)
    programs(ui, f"Programs of {name}", sorted((r for r in rows if r[3] == name), key=lambda r: -r[1]))


def program(ui, w, given, name="Which program"):
    """Pick a running program. Returns its number."""
    rows = sorted(measure(0.3), key=lambda r: (-round(r[0]), -r[1]))
    if given and not str(given).isdigit():
        rows = [r for r in rows if str(given).lower() in r[5].lower() or str(given).lower() in r[4].lower()] or rows
        given = None if len(rows) != 1 else rows[0][2]
    return w.pick(name, list(zip([str(r[2]) for r in rows], lines_of([(r[4], f"{r[0]:.0f}%", system.gigabytes(r[1]), r[3], r[5][:70]) for r in rows]))), given=str(given) if given else None)


@action("proc.nice")
@guided("Give a program less priority", "Which program")
def nice(ui, w, target=None, **said):
    pid = program(ui, w, said.get("name") or target)
    code, out = system.run(["ps", "-o", "ni=,comm=", "-p", pid])
    old, name = (out.split(None, 1) + ["0", "?"])[:2]
    carry_out(ui, f"Give {name.strip()} less priority?", [Run(f"renice -n 15 -p {pid}; ionice -c 2 -n 7 -p {pid}", undo=f"renice -n {old} -p {pid}; ionice -c 2 -n 4 -p {pid}")], f"{name.strip()} waits for the others now.",
              ["It goes on working, but other programs go first. It counts until the program ends."])


@action("proc.about")
@guided("Details of a program", "Which program")
def about_program(ui, w, target=None, **said):
    pid = program(ui, w, said.get("name") or target)
    details(ui, pid, system.run(["ps", "-o", "comm=", "-p", pid])[1].strip() or "?")


@action("proc.files")
@guided("Files a program has open", "Which program")
def open_files(ui, w, target=None, **said):
    path = said.get("path") or (target if target and str(target).startswith(("/", "~")) else None)
    if path:
        real = os.path.realpath(absolute(path))
        ok, out = look(ui, "sh", "-c", "find /proc/[0-9]*/fd /proc/[0-9]*/cwd /proc/[0-9]*/exe -maxdepth 1 -type l -printf '%p\\t%l\\n' 2>/dev/null", root=True, timeout=60)
        hits = collections.OrderedDict()
        for ln in out.splitlines():
            a, _, b = ln.partition("\t")
            if b == real or b.startswith(real.rstrip("/") + "/"):
                hits.setdefault(a.split("/")[2], b)
        rows = []
        for pid, file in hits.items():
            code, text = system.run(["ps", "-o", "user=,comm=", "-p", pid])
            if code == 0:
                rows.append((*text.split(None, 1), pid, file))
        ui.page(f"Who uses {path}?", table([(b.strip(), a, n, f) for a, b, n, f in rows], ["Program", "Person", "Number", "File"], of=lambda r: Thing("process", r[2], title=f"{r[0]} (number {r[2]})", program=r[0])) or "No program uses it right now.")
        return
    pid = program(ui, w, said.get("name") or target)
    ok, out = look(ui, "sh", "-c", f"readlink /proc/{pid}/fd/* | sort -u", root=True)
    rows = [ln for ln in out.splitlines() if ln.startswith("/") and not ln.startswith(("/dev/", "/proc/"))]
    others = sum(1 for ln in out.splitlines() if ln.startswith("socket:"))
    ui.page("Files it has open", ("\n".join(rows) or "No files.") + (f"\n\nAnd {others} network connections or other sockets." if others else ""))


@action("proc.tree")
def tree(ui, target=None):
    ok, out = look(ui, "ps", "axfo", "pid,user:12,args")
    rows = [ln for ln in out.splitlines()[1:] if not re.search(r"\[.*\]$", ln)]          # without the kernel's own
    ui.page("Which program started which", "\n".join(rows), status="health")


# ---------- disks ----------

NOT_REAL = ("tmpfs", "devtmpfs", "squashfs", "efivarfs", "ramfs", "iso9660")


def filesystems():
    """[(device, type, size, used, free, percent, folder)] of the real disks."""
    code, out = system.run(["df", "-PTB1"], plain=True)
    rows, seen = [], set()
    for ln in out.splitlines()[1:]:
        p = ln.split(None, 6)
        if len(p) == 7 and p[1] not in NOT_REAL and p[2].isdigit() and int(p[2]) > 0 and (p[0].startswith("/dev/") or p[6] == "/" or ":" in p[0] or p[0].startswith("//")) and p[0] not in seen \
                and not p[6].startswith(("/etc/", "/var/lib/docker", "/var/lib/containers")):
            seen.add(p[0])
            rows.append((p[0], p[1], int(p[2]), int(p[3]), int(p[4]), int(p[5].rstrip("%") or 0), p[6]))
    return rows


def bar(percent, size=20):
    full = min(size, round(size * percent / 100))
    return S["full"] * full + S["rest"] * (size - full)


@action("disks.free")
def free(ui, target=None):
    rows = filesystems()
    full = [r for r in rows if r[5] >= 90]
    flat = {b["mountpoint"]: b for b in blocks() if b.get("mountpoint")}
    i = ui.choose("Free space", lines_of([(r[6], bar(r[5]), f"{r[5]}% full", f"{system.gigabytes(r[4])} free of {system.gigabytes(r[2])}") for r in rows]),
                  things=[Thing("disk", r[6], title=f"The disk {r[6]}", dev=flat.get(r[6], {}).get("name"), folder=r[6], fs=r[1]) for r in rows],
                  status=[(f"{full[0][6]} is almost full" if full else "There is enough room", "bad" if full else "ok")])
    if i is not None:
        ACTIONS["disks.biggest"](ui, rows[i][6])


@action("disks.clean")
def clean(ui, target=None):
    while True:
        ui.say("Looking what can go...")
        choices = []

        def size_of(cmd):
            ok, out = look(ui, "sh", "-c", cmd, root=True, timeout=120)
            m = re.search(r"\d+", out)
            return int(m.group()) if m else 0
        n = size_of("du -sB1 /var/cache/apt/archives 2>/dev/null | cut -f1")
        if n > 5e6:
            choices.append((n, "Downloaded packages that are installed already", [Run("apt-get clean")]))
        ok, out = look(ui, "sh", "-c", "LC_ALL=C apt-get -s autoremove 2>/dev/null")
        old = re.findall(r"(?m)^Remv (\S+)", out)
        if old:
            code, sizes = system.run(["dpkg-query", "-W", "-f", "${Installed-Size}\n"] + old, plain=True)
            choices.append((sum(int(x) for x in sizes.split() if x.isdigit()) * 1024, f"Packages that nothing needs any more ({len(old)}), like {', '.join(old[:3])}", [Run("DEBIAN_FRONTEND=noninteractive apt-get -y autoremove --purge")]))
        n = size_of("du -sB1 /var/log/journal 2>/dev/null | cut -f1")
        if n > 3e8:
            choices.append((n - int(2e8), "Old lines of the system log (200 MB stay)", [Run("journalctl --rotate --vacuum-size=200M")]))
        n = size_of("find /var/log -type f \\( -name '*.gz' -o -name '*.1' -o -name '*.old' \\) -mtime +7 -printf '%s\\n' 2>/dev/null | awk '{s+=$1} END {print s+0}'")
        if n > 5e6:
            choices.append((n, "Old log files, older than a week", [Run("find /var/log -type f \\( -name '*.gz' -o -name '*.1' -o -name '*.old' \\) -mtime +7 -delete")]))
        n = size_of("find /tmp /var/tmp -xdev -type f -mtime +10 -atime +10 -printf '%s\\n' 2>/dev/null | awk '{s+=$1} END {print s+0}'")
        if n > 5e6:
            choices.append((n, "Temporary files that nobody used for 10 days", [Run("find /tmp /var/tmp -xdev -type f -mtime +10 -atime +10 -delete")]))
        n = size_of("du -sB1 /var/lib/systemd/coredump /var/crash 2>/dev/null | awk '{s+=$1} END {print s+0}'")
        if n > 5e6:
            choices.append((n, "Copies of crashed programs", [Run("find /var/lib/systemd/coredump /var/crash -type f -delete 2>/dev/null; true")]))
        n = sum(os.lstat(os.path.join(a, f)).st_size for a, _, fs in os.walk(files.TRASH) for f in fs if os.path.lexists(os.path.join(a, f)))
        if n > 1e6:
            choices.append((n, "Your trash", [Run(f"rm -rf {q(files.TRASH)}", root=False)]))
        if system.have("docker") and system.is_active("docker") == "active":
            choices.append((0, "Images that no app uses", None))
        choices.sort(key=lambda c: -c[0])
        ui.msg = ""
        if not choices:
            ui.say("There's nothing left to clean up. To see what takes the room, type: biggest folders")
            return
        total = sum(c[0] for c in choices)
        texts = lines_of([("Everything below", system.gigabytes(total))] + [(t, system.gigabytes(n) if n else "?") for n, t, _ in choices])
        disk = system.disk_percent("/")
        i = ui.choose("Make room on the disk", texts, hint="Your own files are never touched", status=[(f"The disk is {disk}% full", "bad" if disk and disk >= 90 else "ok")])
        if i is None:
            return
        if i and choices[i - 1][2] is None:
            ACTIONS["images.clean"](ui)
            return
        plan = [r for c in ([choices[i - 1]] if i else choices) for r in c[2] or []]
        before = os.statvfs("/")
        if carry_out(ui, f"Remove {'all of this' if i == 0 else choices[i - 1][1][0].lower() + choices[i - 1][1][1:]}?", plan, "Cleaned up.", ["Gone is gone: this can't be undone."], log="Made room on the disk"):
            after = os.statvfs("/")
            ui.say(f"{system.gigabytes(max(0, (after.f_bavail - before.f_bavail) * after.f_frsize))} came free.")
        if ui.pending:
            return


def blocks():
    """Every disk and partition: a flat list of dicts, with "disk" for the disk a partition is on."""
    code, out = system.run(["lsblk", "-Jbpo", "NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT,MODEL,LABEL,UUID,RO,ROTA,PARTN,RM"], plain=True)
    if code != 0:
        code, out = system.run(["lsblk", "-Jbpo", "NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT,MODEL,LABEL,UUID,RO,ROTA,RM"], plain=True)
    flat = []

    def walk(items, disk, depth, parent):
        for b in items:
            b = dict(b, disk=disk or b["name"], depth=depth, parent=parent, size=int(b.get("size") or 0), kids=b.get("children") or [])
            if b["type"] not in ("loop", "rom") or b["type"] == "loop" and b["kids"] or b.get("mountpoint") and b["type"] == "loop" and "/snap" not in b["mountpoint"] or os.environ.get("JPP_LOOP"):
                flat.append(b)
                walk(b["kids"], disk or b["name"], depth + 1, b["name"])
    try:
        walk(json.loads(out)["blockdevices"], None, 0, None)
    except (ValueError, KeyError):
        pass
    return flat


USED_FOR = {"swap": "swap", "LVM2_member": "part of a volume group (LVM)", "linux_raid_member": "part of a RAID", "crypto_LUKS": "encrypted", "BitLocker": "encrypted by Windows"}


def used_for(b):
    if b.get("mountpoint"):
        return "swap" if b["mountpoint"] == "[SWAP]" else f"in {b['mountpoint']}"
    if b["fstype"] in USED_FOR:
        return USED_FOR[b["fstype"]]
    if b["type"] == "disk":
        return "" if b["kids"] else "EMPTY, not used yet" if not b["fstype"] else "not connected"
    return "not connected" if b["fstype"] else "-"


def disk_thing(b):
    folder = b.get("mountpoint") or ""
    if folder == "[SWAP]" or b["fstype"] == "swap":
        return Thing("swap", b["name"], on=folder == "[SWAP]")
    return Thing("disk", b["name"], title=os.path.basename(b["name"]) + (f" ({folder})" if folder else ""), dev=b["name"], folder=folder or None, fs=b["fstype"], whole=b["type"] == "disk", kids=bool(b["kids"]))


@action("disks.list")
def disk_list(ui, target=None):
    flat = [b for b in blocks() if b["size"]]
    rows = [("  " * b["depth"] + os.path.basename(b["name"]), system.gigabytes(b["size"]), {"disk": "disk", "part": "partition", "lvm": "volume", "crypt": "encrypted"}.get(b["type"], b["type"]), b["fstype"] or "",
             used_for(b), (b.get("model") or b.get("label") or "").strip()) for b in flat]
    ui.page("Disks and partitions", table(rows, ["Name", "Size", "Kind", "Filled with", "Used for", ""], of=[disk_thing(b) for b in flat]) or "I can't see the disks of this server. In a container that is normal.")


def part(disk, n=1):
    return f"{disk}{'p' if disk[-1].isdigit() else ''}{n}"


def in_use(b, flat):
    return bool(b.get("mountpoint") or any(k["disk"] == b["name"] and (k.get("mountpoint") or k["fstype"] in USED_FOR and k["fstype"] != "BitLocker") for k in flat if k is not b) or b["fstype"] in ("LVM2_member", "linux_raid_member"))


@action("disks.add")
@guided("Add a new disk", "Which disk", "Folder")
def disk_add(ui, w, target=None, **said):
    flat = blocks()
    free_ = [b for b in flat if b["type"] in ("disk", "loop") and b["size"] > 1e7 and not in_use(b, flat) and not str(b.get("ro")) in ("1", "True")]
    free_.sort(key=lambda b: bool(b["kids"] or b["fstype"]))
    texts = lines_of([(b["name"], system.gigabytes(b["size"]), "EMPTY" if not b["kids"] and not b["fstype"] else "has something on it: " + ", ".join(sorted({k["fstype"] or "?" for k in b["kids"]} | ({b["fstype"]} if b["fstype"] else set()))),
                       (b.get("model") or "").strip()) for b in free_])
    disk = w.pick("Which disk", list(zip([b["name"] for b in free_], texts)), given=target, hint="Disks that are in use aren't in the list",
                  empty="There's no free disk. In a virtual machine, add one there first; it shows up here after a moment.")
    folder = w.ask("Folder", "It shows up in which folder?", "/data" if not os.path.exists("/data") else f"/data{sum(os.path.exists(f'/data{n}') for n in range(2, 9)) + 2}", check=new_folder)
    b = next(x for x in free_ if x["name"] == disk)
    ident, dev, fstab = str(uuid.uuid4()), part(disk), (read(ui, "/etc/fstab") or "").rstrip("\n")
    label = re.sub(r"[^\w-]", "", os.path.basename(folder.rstrip("/")))[:16]
    now = texts[free_.index(b)]
    if not b["kids"] and not b["fstype"]:                    # lsblk only repeats what udev noticed, which can be old: look at the disk itself
        ok, out = look(ui, "blkid", "-p", "-o", "export", disk, root=True)
        m = re.search(r"(?m)^(?:TYPE|PTTYPE)=(.+)$", out)
        now = f"{disk}   {system.gigabytes(b['size'])}   {m.group(1) if m else out.strip().splitlines()[-1]}" if m or out.strip() else ""     # an empty disk gives no output at all
    carry_out(ui, f"Erase {disk} and use it?", [
        Run(f"wipefs -a -q {disk}"), Run(f"echo 'type=linux' | sfdisk -q --label gpt {disk}"), Run(f"udevadm settle 2>/dev/null; for n in 1 2 3 4 5; do [ -b {dev} ] && exit 0; partprobe {disk} 2>/dev/null; sleep 1; done; [ -b {dev} ]", show=f"udevadm settle   (wait for {dev})"),
        Run(f"mkfs.ext4 -q -F -U {ident} -L {q(label)} {dev}", timeout=3600), Run(NOTICED.format(disk), fine=True), Run(f"mkdir -p {q(folder)}"), Put("/etc/fstab", f"{fstab}\nUUID={ident} {folder} ext4 defaults,nofail 0 2   # j++\n"), RELOAD, Run(f"mount {q(folder)}")],
        f"The disk is ready, in {folder}. It has {system.gigabytes(b['size'])}, and is there after every restart.",
        [f"Everything on {disk} ({system.gigabytes(b['size'])}{', ' + b['model'].strip() if b.get('model') else ''}) is erased for good."] + ([f"There is something on it now: {now}"] if now else ["It is empty now."]),
        level=2, name=os.path.basename(disk))


NOTICED = "udevadm trigger --settle {0}"        # right after an erase, Linux can miss that a disk is formatted, and then lists it as empty
SYSTEM_DIRS = ("/", "/boot", "/boot/efi", "/usr", "/var", "/home", "/tmp", "[SWAP]", "/var/log", "/var/tmp", "/srv", "/opt")


@action("disks.mount")
@guided("Connect or disconnect a disk", "Which one", "Folder", "Each time")
def disk_mount(ui, w, target=None, **said):
    flat, words = blocks(), getattr(ui, "typed", "").lower()
    off = bool(re.search(r"\b(disconnect|unmount|umount|remove|eject)\b", words))
    on = bool(re.search(r"\b(connect|mount)\b", words)) and not off
    new = [] if off else [b for b in flat if b["fstype"] and b["fstype"] not in USED_FOR and not b.get("mountpoint") and not b["kids"]]
    old = [] if on else [b for b in flat if b.get("mountpoint") and b["mountpoint"] not in SYSTEM_DIRS and not b["mountpoint"].startswith(("/snap", "/var/lib", "/etc"))]
    rows = [("Connect", os.path.basename(b["name"]), system.gigabytes(b["size"]), b["fstype"], b.get("label") or "") for b in new] + [("Disconnect", os.path.basename(b["name"]), system.gigabytes(b["size"]), b["fstype"] or "", b["mountpoint"]) for b in old]
    dev = w.pick("Which one", list(zip([b["name"] for b in new + old], lines_of(rows))), given=target,
                 empty="No other disk is connected." if off else "There's no disk to connect. A new, empty one? Type: add a new disk")
    b = next(x for x in new + old if x["name"] == dev)
    fstab = read(ui, "/etc/fstab") or ""
    if b in old:
        folder = b["mountpoint"]
        left = "".join(ln for ln in fstab.splitlines(True) if ln.split()[1:2] != [folder] or ln.startswith("#"))
        ok, busy = look(ui, "sh", "-c", f"find /proc/[0-9]*/fd /proc/[0-9]*/cwd -maxdepth 1 -lname '{folder}*' 2>/dev/null | cut -d/ -f3 | sort -u", root=True)
        names = sorted({system.run(["ps", "-o", "comm=", "-p", p])[1].strip() for p in busy.split() if p.isdigit()} - {""})
        if names:
            ui.say(f"{', '.join(names)} still uses {folder}. Close that first, and then try again.", bad=True)
            return
        carry_out(ui, f"Disconnect {folder}?", [Run(f"sync; umount {q(folder)}", undo=f"mount {dev} {q(folder)}")] + ([Put("/etc/fstab", left), RELOAD] if left != fstab else []), f"{folder} is disconnected. You can take the disk out now.",
                  ["Its files stay on the disk."])
        return
    label = re.sub(r"[^\w-]", "-", b.get("label") or os.path.basename(dev)).lower()
    folder = w.ask("Folder", "It shows up in which folder?", f"/mnt/{label}", check=new_folder)
    always = w.pick("Each time", [(True, "Connect it at every start"), (False, "Only now")])
    windows = b["fstype"] in ("vfat", "exfat", "ntfs")
    me = f",uid={os.getuid()},gid={os.getgid()}" if windows and os.geteuid() else ""
    kind = "ntfs3" if b["fstype"] == "ntfs" else b["fstype"]
    options = f"defaults,nofail{me}"
    plan = [Run(f"mkdir -p {q(folder)}", undo=f"rmdir {q(folder)}")]
    if always and b.get("uuid"):
        plan += [Put("/etc/fstab", fstab.rstrip("\n") + f"\nUUID={b['uuid']} {folder} {kind} {options} 0 {'0' if windows else '2'}   # j++\n"), RELOAD, Run(f"mount {q(folder)}", undo=f"umount {q(folder)}")]
    else:
        plan.append(Run(f"mount -t {kind} -o {options.replace(',nofail', '')} {dev} {q(folder)}", undo=f"umount {q(folder)}"))
    carry_out(ui, f"Connect {os.path.basename(dev)}?", plan, f"The disk is in {folder}.")


def not_used(ui, b, what):
    """Say why a disk can't be checked or erased now, or return False."""
    folder, flat = b.get("mountpoint") or "", blocks()
    if folder in SYSTEM_DIRS or any((k.get("mountpoint") or "") in SYSTEM_DIRS for k in flat if k["disk"] == b["name"] and k is not b):
        ui.say(f"The server itself runs from {os.path.basename(b['name'])}, so it can't be {what} now.", bad=True)
    elif b["fstype"] in USED_FOR and b["fstype"] != "BitLocker":
        ui.say(f"{os.path.basename(b['name'])} is {USED_FOR[b['fstype']]}, so it can't be {what} here.", bad=True)
    elif any(k.get("mountpoint") or k["fstype"] in USED_FOR for k in flat if k["disk"] == b["name"] and k["name"] != b["name"]) and b["type"] == "disk":
        ui.say(f"A part of {os.path.basename(b['name'])} is in use. First disconnect it: disconnect a disk", bad=True)
    else:
        return False
    return True


CHECKS = {"ext4": "e2fsck -f -p", "ext3": "e2fsck -f -p", "ext2": "e2fsck -f -p", "xfs": "xfs_repair", "vfat": "fsck.vfat -a", "exfat": "fsck.exfat -y", "btrfs": "btrfs check --readonly"}


@action("disks.fsck")
@guided("Check a disk for errors", "Which one")
def check_disk(ui, w, target=None, **said):
    """Check and repair the file system. It must be disconnected for that, so j++ does so and connects it again."""
    flat = [b for b in blocks() if b["fstype"] in CHECKS]
    dev = w.pick("Which one", list(zip([b["name"] for b in flat], lines_of([(os.path.basename(b["name"]), system.gigabytes(b["size"]), b["fstype"], used_for(b)) for b in flat]))), given=target, empty="I found no disk that can be checked.")
    b = next(x for x in flat if x["name"] == dev)
    folder = b.get("mountpoint") or ""
    if folder == "/":
        ok, out = look(ui, "sh", "-c", f"dumpe2fs -h {dev} 2>/dev/null | grep -E '^(Filesystem state|Last checked|Mount count|FS Error count)'" if b["fstype"].startswith("ext") else "true", root=True)
        p = dict(re.split(r":\s+", ln, maxsplit=1) for ln in out.splitlines() if ": " in ln)
        clean_ = p.get("Filesystem state", "clean") == "clean" and "FS Error count" not in p
        ui.page("Check of the main disk", table([("Disk", dev), ("Linux says", "no errors" if clean_ else "THERE ARE ERRORS"), ("Last full check", p.get("Last checked", "at the last start"))]) +
                "\n\nThe server runs from this disk, so a full check only works while it starts. It checks a little at every start by itself." +
                ("" if clean_ else "\nTo force a full check at the next start: put fsck.mode=force behind the linux line in the start menu (press e there), or ask an expert. Make a backup first."),
                status=[("No errors" if clean_ else "The disk has errors", "ok" if clean_ else "bad")])
        return
    if not_used(ui, b, "checked"):
        return
    tool = CHECKS[b["fstype"]].split()[0]
    if not shutil.which(tool, path="/usr/sbin:/sbin:/usr/bin:/bin") and not need(ui, {"xfs_repair": "xfsprogs", "fsck.vfat": "dosfstools", "fsck.exfat": "exfatprogs", "btrfs": "btrfs-progs"}.get(tool, "e2fsprogs"), "This checks the disk.", tool):
        return
    cmd = f"{CHECKS[b['fstype']]} {dev}; code=$?; [ $code -lt 4 ]" if "fsck" in tool else f"{CHECKS[b['fstype']]} {dev}"
    plan = ([Run(f"umount {q(folder)}", undo=f"mount {dev} {q(folder)}")] if folder else []) + [Run(cmd, show=f"{CHECKS[b['fstype']]} {dev}", timeout=None)] + ([Run(f"mount {dev} {q(folder)}")] if folder else [])
    lines = [f"{folder} is gone while it is checked. Programs that use it must be closed first."] if folder else ["It isn't connected now, so nobody notices."]
    if carry_out(ui, f"Check {os.path.basename(dev)} for errors?", plan, f"{os.path.basename(dev)} is checked. It has no errors now.", lines + ["Small errors are repaired. A big disk can take long."], undoable=False):
        out = "\n".join(ln for ln in ui.last_output.splitlines() if ln.strip())
        if re.search(r"FIXED|CORRECTED|REPAIRED|MODIFIED|fixed|repaired", out):
            ui.page("Check of the disk", out + "\n\nThere were errors, and they are repaired.")


@action("disks.format")
@guided("Erase a disk", "Which one", "Filled with")
def format_disk(ui, w, target=None, **said):
    """Make a partition or disk empty again."""
    flat = blocks()
    free_ = [b for b in flat if b["size"] > 1e7 and b["type"] in ("disk", "part", "loop", "lvm") and str(b.get("ro")) not in ("1", "True") and not in_use(b, flat)]
    if target and target not in [b["name"] for b in free_]:
        b = next((x for x in flat if x["name"] == target), None)
        if not b:
            ui.say(f"There's no disk called {target} here. To see all, type: show the disks", bad=True)
        elif not not_used(ui, b, "erased"):
            ui.say(f"{os.path.basename(target)} is in use{' in ' + b['mountpoint'] if b.get('mountpoint') else ''}. First disconnect it, then erase it.", bad=True)
        return
    dev = w.pick("Which one", list(zip([b["name"] for b in free_], lines_of([(b["name"], system.gigabytes(b["size"]), b["fstype"] or "empty", (b.get("label") or b.get("model") or "").strip()) for b in free_]))), given=target,
                 empty="There's no disk that is free to be erased. The ones in use aren't offered.")
    kind = w.pick("Filled with", [("ext4", "For this server   (ext4)"), ("exfat", "Also for Windows and Mac   (exFAT)"), ("vfat", "For very old machines   (FAT32)")])
    b = next(x for x in flat if x["name"] == dev)
    tool = {"ext4": "mkfs.ext4", "exfat": "mkfs.exfat", "vfat": "mkfs.vfat"}[kind]
    if kind != "ext4" and not shutil.which(tool, path="/usr/sbin:/sbin:/usr/bin:/bin") and not need(ui, {"exfat": "exfatprogs", "vfat": "dosfstools"}[kind], "This makes disks for Windows and Mac.", tool):
        return
    fstab, gone = read(ui, "/etc/fstab") or "", {x["uuid"] for x in flat if x.get("uuid") and (x["name"] == dev or x["disk"] == dev)}
    left = "".join(ln for ln in fstab.splitlines(True) if ln.startswith("#") or not any(u in ln for u in gone))
    cmd = {"ext4": f"mkfs.ext4 -q -F {dev}", "exfat": f"mkfs.exfat {dev}", "vfat": f"mkfs.vfat -F 32 {'-I ' if b['type'] == 'disk' else ''}{dev}"}[kind]
    if carry_out(ui, f"Erase {dev}?", [Run(f"wipefs -a -q {dev}"), Run(cmd, timeout=3600), Run(NOTICED.format(dev), fine=True)] + ([Put("/etc/fstab", left), RELOAD] if left != fstab else []), f"{os.path.basename(dev)} is empty now.",
                 [f"Everything on {dev} ({system.gigabytes(b['size'])}{', ' + b['label'] if b.get('label') else ''}) is erased for good."] + (["Its parts are gone too."] if b["kids"] else []), level=2, name=os.path.basename(dev)):
        ui.say(f"{os.path.basename(dev)} is empty now. To use it, type: connect a disk")


@action("disks.grow")
@guided("Use a bigger disk fully", "Which one")
def grow(ui, w, target=None, **said):
    flat = blocks()
    by = {b["name"]: b for b in flat}
    options = [b for b in flat if b.get("mountpoint", "") and b["mountpoint"].startswith("/") and b["fstype"] in ("ext4", "ext3", "xfs", "btrfs") and "/boot" not in b["mountpoint"] and not b["mountpoint"].startswith(("/etc", "/var/lib/"))]
    dev = w.pick("Which one", list(zip([b["name"] for b in options], lines_of([(b["mountpoint"], system.gigabytes(b["size"]), f"on {os.path.basename(b['disk'])}, which has {system.gigabytes(by[b['disk']]['size'])}") for b in options]))),
                 given=options[0]["name"] if len(options) == 1 else None, empty="I found no disk that can grow.")
    b = by[dev]
    disk, plan = by[b["disk"]], []
    if not need(ui, "cloud-guest-utils", "growpart makes a partition use the whole disk.", "growpart"):
        return
    look(ui, "sh", "-c", f"echo 1 > /sys/class/block/{os.path.basename(disk['name'])}/device/rescan", root=True)
    p = b if b["type"] == "part" else next((x for x in flat if x["type"] == "part" and x["disk"] == disk["name"] and x["fstype"] == "LVM2_member"), None)
    end = {"xfs": f"xfs_growfs {q(b['mountpoint'])}", "btrfs": f"btrfs filesystem resize max {q(b['mountpoint'])}"}.get(b["fstype"], f"resize2fs {dev}")
    blocked = None
    if p:
        n = str(p.get("partn") or re.search(r"(\d+)$", p["name"]).group(1))
        ok, out = look(ui, "growpart", "-N", disk["name"], n, root=True)
        if ok:
            plan.append(Run(f"growpart {disk['name']} {n}"))
        else:
            others = [x for x in flat if x["disk"] == disk["name"] and x["type"] == "part" and x is not p and int(x.get("partn") or 0) > int(n)]
            blocked = others if others and disk["size"] > sum(x["size"] for x in flat if x["disk"] == disk["name"] and x["type"] == "part") + 5e8 else None
    if blocked:
        swap = [x for x in blocked if x["fstype"] == "swap"]
        rest = [x for x in blocked if x not in swap and x["size"] > 2048]
        if not swap or rest:
            ui.say(f"The free room isn't right behind {os.path.basename(p['name'])}: {', '.join(os.path.basename(x['name']) for x in rest)} is in between. That needs an expert.", bad=True)
            return
        size = max(1, round(sum(x["size"] for x in swap) / 1e9))
        fstab = read(ui, "/etc/fstab") or ""
        uuids = [x["uuid"] for x in swap if x.get("uuid")] + [x["name"] for x in swap]
        new = "".join("# j++: " + ln if ln.split()[2:3] == ["swap"] and any(u in ln for u in uuids) else ln for ln in fstab.splitlines(True)).rstrip("\n") + "\n/swapfile none swap sw 0 0   # j++\n"
        numbers = sorted((int(x.get("partn") or re.search(r"(\d+)$", x["name"]).group(1)) for x in blocked), reverse=True)
        table_ = f"/var/backups/jpp/partitions-{os.path.basename(disk['name'])}-{time.strftime('%Y%m%d-%H%M%S')}"
        plan = [Run(f"mkdir -p /var/backups/jpp && sfdisk --dump {disk['name']} > {table_}"), Run("swapoff " + " ".join(x["name"] for x in swap if x.get("mountpoint")) if any(x.get("mountpoint") for x in swap) else "true"),
                Run(f"sfdisk --no-reread --force --delete {disk['name']} {' '.join(map(str, numbers))} && partx -u {disk['name']}"), Run(f"growpart {disk['name']} {n}")]
        tail = [Run(f"fallocate -l {size}G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile"), Put("/etc/fstab", new), Run("systemctl daemon-reload")]
        if os.path.isdir("/etc/initramfs-tools/conf.d"):
            tail += [Put("/etc/initramfs-tools/conf.d/resume", "RESUME=none\n"), Run("update-initramfs -u", timeout=600)]
        lines = [f"The swap partition is in the way. It is removed, and a swap file of {size} GB takes its place.", f"The old partition table is saved in {table_}."]
    else:
        tail, lines = [], ["You can go on working while this runs."]
    if b["type"] == "lvm":
        plan += ([Run(f"pvresize {p['name']}")] if p else []) + [Run(f"lvextend -l +100%FREE {dev}", fine=True)]
    ok, now = look(ui, "df", "-B1", "--output=size", b["mountpoint"])
    small = int((re.findall(r"\d+", now) or ["0"])[-1])
    if not plan and small > b["size"] * 0.93:
        ui.say(f"{b['mountpoint']} already uses its whole disk ({system.gigabytes(b['size'])}). First make the disk bigger where the virtual machine runs.")
        return
    if carry_out(ui, f"Make {b['mountpoint']} as big as the disk?", plan + [Run(end)] + tail, f"{b['mountpoint']} uses the whole disk now.", lines + ["This can't be undone. A backup first is wise."], level=2 if tail else 1, name=os.path.basename(disk["name"])):
        ok, now = look(ui, "df", "-B1", "--output=size", b["mountpoint"])
        big = int((re.findall(r"\d+", now) or ["0"])[-1])
        ui.say(f"{b['mountpoint']} has {system.gigabytes(big)} now, it was {system.gigabytes(small)}." if big > small * 1.01 else f"{b['mountpoint']} already used the whole disk: {system.gigabytes(big)}.")


@action("disks.health")
def health(ui, target=None):
    disks = [b for b in blocks() if b["type"] == "disk" and b["size"]]
    ok, kernel = look(ui, "journalctl", "-k", "-q", "--no-pager", "-o", "cat", "--since=-30day", "-g", r"I/O error|EXT4-fs error|critical medium error|Buffer I/O|remounting filesystem read-only", root=True)
    errors = [ln for ln in kernel.splitlines() if ln.strip()]
    code, virt = system.run(["systemd-detect-virt"])
    rows, virtual = [], code == 0 and virt.strip() not in ("none", "")
    if not virtual or system.have("smartctl"):
        if not need(ui, "smartmontools", "This reads the health that disks keep about themselves (SMART).", "smartctl"):
            return
    for b in disks:
        name, text, state = os.path.basename(b["name"]), "", "good"
        if system.have("smartctl"):
            ok, out = look(ui, "smartctl", "-H", "-A", "-i", b["name"], root=True)
            m = re.search(r"overall-health.*?:\s*(\S+)|SMART Health Status:\s*(\S+)", out)
            if m:
                fine = (m.group(1) or m.group(2)) in ("PASSED", "OK")
                state = "good" if fine else "problem"
                notes = []
                for label, pattern in (("degrees", r"Temperature(?:_Celsius)?\D*?.*?(\d+)(?: \(| Celsius|$)"), ("hours on", r"Power_On_Hours.*?(\d[\d,]*)$|Power On Hours:\s*([\d,]+)"), ("bad places", r"Reallocated_Sector_Ct.*?(\d+)$"),
                                       ("% worn", r"Percentage Used:\s*(\d+)")):
                    v = re.search(pattern, out, re.M)
                    if v:
                        value = next(g for g in v.groups() if g)
                        notes.append(f"{value} {label}")
                        if label == "bad places" and value != "0" or label == "% worn" and int(value) > 90:
                            state = "problem"
                text = ", ".join(notes) or "says it is fine"
            else:
                text, state = "doesn't tell about its health", "not known"
        else:
            text, state = "a virtual disk", "not known"
        rows.append((name, system.gigabytes(b["size"]), state, text, (b.get("model") or "").strip()))
    out = table(rows, ["Disk", "Size", "", "", "Model"], of=lambda r: Thing("disk", "/dev/" + os.path.basename(r[0]), title=r[0], dev="/dev/" + os.path.basename(r[0]), whole=True))
    if virtual:
        out += "\n\nThis is a virtual machine. The health of the real disks can only be seen where it runs."
    out += "\n\n## Errors of the last 30 days\n" + ("\n".join(errors[-40:]) or "None. Linux could read and write everything.")
    bad = bool(errors) or any(r[2] == "problem" for r in rows)
    ui.page("Disk health", out + ("\n\nPlease make a backup now. Type: back up now" if bad else ""), status=[("A disk has problems" if bad else "The disks look fine", "bad" if bad else "ok")])


def swaps():
    code, out = system.run(["swapon", "--show=NAME,TYPE,SIZE,USED", "--bytes", "--noheadings"], plain=True)
    return [(p[0], p[1], int(p[2]), int(p[3])) for p in (ln.split() for ln in out.splitlines()) if len(p) == 4]


@action("disks.swap")
def swap(ui, target=None):
    rows, users = swaps(), []
    for p in glob.glob("/proc/[0-9]*/status"):
        try:
            with open(p) as f:
                d = dict(ln.split(":", 1) for ln in f if ":" in ln)
            n = int(d.get("VmSwap", "0").split()[0]) * 1024
            if n > 1e6:
                users.append((n, d["Name"].strip()))
        except (OSError, ValueError):
            pass
    users.sort(reverse=True)
    text = table([(n, "a file" if k == "file" else "a partition", system.gigabytes(s), f"{system.gigabytes(u)} used") for n, k, s, u in rows], ["Swap", "", "Size", ""], of=lambda r: Thing("swap", r[0], on=True)) if rows else "There is no swap in use."
    ui.page("Swap", text + "\n\nSwap is disk space that helps out when memory is full. It is slow, so a lot of use means: this server needs more memory.\nTo change it, type: increase swap" +
            ("\n\n## Who uses it\n" + table([(b, system.gigabytes(a)) for a, b in users[:20]]) if users else ""))


@action("disks.swaptoggle")
@guided("Swap on or off", "Which one")
def swap_toggle(ui, w, target=None, **said):
    """Until the next restart, or on again. For good is "Add or resize swap"."""
    on = {r[0]: r for r in swaps()}
    known = [ln.split()[0] for ln in (read(ui, "/etc/fstab") or "").splitlines() if ln.split()[2:3] == ["swap"] and not ln.startswith("#")]
    known = [next((b["name"] for b in blocks() if b.get("uuid") and k == f"UUID={b['uuid']}"), k) for k in known]
    known += [b["name"] for b in blocks() if b["fstype"] == "swap"]
    names = list(dict.fromkeys(list(on) + [k for k in known if os.path.exists(k)]))
    name = w.pick("Which one", list(zip(names, lines_of([(n, f"on, {system.gigabytes(on[n][3])} of {system.gigabytes(on[n][2])} used" if n in on else "off") for n in names]))), given=target, empty="There is no swap. To make some, type: add swap")
    if name in on:
        with open("/proc/meminfo") as f:
            free_ = int(re.search(r"MemAvailable:\s+(\d+)", f.read()).group(1)) * 1024
        if on[name][3] > free_ * 0.9:
            ui.say(f"{system.gigabytes(on[name][3])} is in this swap, and only {system.gigabytes(free_)} of memory is free. Turning it off would crash programs.", bad=True)
            return
        carry_out(ui, f"Turn the swap {name} off?", [Run(f"swapoff {q(name)}", undo=f"swapon {q(name)}", timeout=1800)], f"The swap {name} is off until the next restart.",
                  [f"What is in it goes back to memory: {system.gigabytes(on[name][3])}.", "To remove it for good, type: resize swap, and give 0."])
    else:
        carry_out(ui, f"Turn the swap {name} on?", [Run(f"swapon {q(name)}", undo=f"swapoff {q(name)}")], f"The swap {name} is on.")


@action("disks.setswap")
@guided("Swap", "How much")
def set_swap(ui, w, target=None, **said):
    if system.run(["systemd-detect-virt", "--container"])[0] == 0 and not os.environ.get("JPP_LOOP"):
        ui.say("This server is a container. Its swap is set where it runs.", bad=True)
        return
    now = swaps()
    have = sum(r[2] for r in now)
    memory = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    room = os.statvfs("/")
    left = room.f_bavail * room.f_frsize
    size = w.ask("How much", f"How many GB of swap? (now {system.gigabytes(have) if have else 'none'}, 0 for none)", str(max(1, min(8, round(memory / 1e9)))), given=said.get("n"),
                 check=lambda t: is_number(0, 256)(t) or (f"There is only {system.gigabytes(left)} free." if int(t) * 1.074e9 > left * 0.9 else None))
    ours = [r for r in now if r[1] == "file"]
    new = next(p for p in ("/swapfile", "/swapfile2", "/swapfile3") if p not in [r[0] for r in now] and not os.path.exists(p)) if size != "0" else None
    fstab = read(ui, "/etc/fstab") or ""
    names = {r[0] for r in ours} if size != "0" else {r[0] for r in now}
    text = "".join(("# j++: " + ln if size == "0" and "# j++" not in ln else "") if ln.split()[2:3] == ["swap"] and not ln.startswith("#") and (ln.split()[0] in names or size == "0") else ln for ln in fstab.splitlines(True))
    plan = []
    if new:
        plan.append(Run(f"fallocate -l {size}G {new} && chmod 600 {new} && mkswap -q {new} && swapon {new}".replace("mkswap -q", "mkswap"), undo=f"swapoff {new}; rm -f {new}", timeout=600))
        text = text.rstrip("\n") + f"\n{new} none swap sw 0 0   # j++\n"
    for name, kind, s, _ in (ours if new else now):
        plan.append(Run(f"swapoff {name}", undo=f"swapon {name}", timeout=1800))
        if kind == "file":
            plan.append(Run(f"rm -f {name}", undo=f"fallocate -l {s + 4096} {name} && chmod 600 {name} && mkswap {name}"))
    if not plan:
        ui.say("There is no swap, so nothing changes.")
        return
    carry_out(ui, f"Use {size} GB of swap?" if new else "Turn swap off?", plan + [Put("/etc/fstab", text), RELOAD], f"There are {size} GB of swap now." if new else "There's no swap any more.",
              [f"The partition {r[0]} is swap too, and stays." for r in now if new and r[1] != "file"])


def disk_numbers():
    found = {}
    with open("/proc/diskstats") as f:
        for ln in f:
            p = ln.split()
            if os.path.exists(f"/sys/block/{p[2].replace('/', '!')}") and not re.match(r"loop|ram|sr|zram|dm-", p[2]):
                found[p[2]] = (int(p[5]) * 512, int(p[9]) * 512, int(p[12]))
    return found


@action("disks.busy")
def busy(ui, target=None):
    ui.say("Measuring for 3 seconds...")
    script = "grep -H -e ^read_bytes -e ^write_bytes /proc/[0-9]*/io 2>/dev/null"

    def programs_():
        ok, out = look(ui, "sh", "-c", script, root=True)
        found = collections.defaultdict(int)
        for ln in out.splitlines():
            m = re.match(r"/proc/(\d+)/io:\w+: (\d+)", ln)
            if m:
                found[m.group(1)] += int(m.group(2))
        return found
    a, pa, start = disk_numbers(), programs_(), time.monotonic()
    system.rest(3)
    b, pb, took = disk_numbers(), programs_(), time.monotonic() - start
    ui.msg = ""
    rows = [(d, f"{(b[d][0] - a[d][0]) / took / 1e6:.1f} MB/s", f"{(b[d][1] - a[d][1]) / took / 1e6:.1f} MB/s", f"{min(100, (b[d][2] - a[d][2]) / took / 10):.0f}%") for d in b if d in a]
    who = []
    for pid, n in sorted(pb.items(), key=lambda r: pa.get(r[0], r[1]) - r[1])[:12]:
        if n - pa.get(pid, n) > 50000:
            code, name = system.run(["ps", "-o", "comm=,user=", "-p", pid])
            who.append((*(name.split() + ["?", "?"])[:2], f"{(n - pa[pid]) / took / 1e6:.1f} MB/s"))
    ui.page("How busy the disks are", table(rows, ["Disk", "Reads", "Writes", "Busy"]) + "\n\nBusy near 100% for a long time means that the disk is what makes the server slow.\n\n## Who reads and writes\n" + (table(who) or "Nobody, right now."))


@action("disks.inodes")
def inodes(ui, target=None):
    code, out = system.run(["df", "-PiT"], plain=True)
    rows = []
    for ln in out.splitlines()[1:]:
        p = ln.split(None, 6)
        if len(p) == 7 and p[1] not in NOT_REAL and p[5].rstrip("%").isdigit() and (p[0].startswith("/dev") or p[6] == "/") and not p[6].startswith("/etc/"):
            rows.append((p[6], p[3], p[4], p[5]))
    text = table(rows, ["Disk", "Files now", "Room for", "Full"]) + "\n\nA disk can hold only so many files. When this is full, nothing new can be saved, even if there is space left."
    if any(int(r[3].rstrip("%")) > 50 for r in rows):
        ui.say("Counting files. This can take a minute...")
        ok, out = look(ui, "sh", "-c", "du --inodes -x -d4 / 2>/dev/null | sort -nr | head -25", root=True, timeout=600)
        ui.msg = ""
        text += "\n\n## Folders with the most files\n" + out
    ui.page("Room for more files", text)


# ---------- software ----------

is_package = matches(r"[a-z0-9][a-z0-9+.-]*", "A package name has small letters, numbers, dots and dashes. Like: nginx")


def package(ui, w, given=None, name="Which package", ready=None):
    """Type or pick a package."""
    def check(t):
        return is_package(t) or (None if not ready or t in ready else f"{t} isn't installed.")
    return w.ask(name, "Which package?", given=given, check=check)


def all_installed():
    code, out = system.run(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}\t${Package}\t${Version}\t${Installed-Size}\t${binary:Summary}\n"], plain=True)
    return {p[1]: p[2:] for p in (ln.split("\t") for ln in out.splitlines()) if len(p) == 5 and p[0].startswith(("ii", "hi"))}


@action("updates.installed")
def installed(ui, target=None, **said):
    have, name = all_installed(), said.get("package") or target
    if name:
        if name in have:
            ui.say(f"{name} is installed, version {have[name][0]}.")
        else:
            near = [p for p in have if name in p]
            ui.say(f"{name} isn't installed." + (f" But {', '.join(near[:4])} {'is' if len(near) == 1 else 'are'}." if near else f" To install it, type: install {name}"))
        return
    code, out = system.run(["apt-mark", "showmanual"], plain=True)
    chosen = [p for p in out.split() if p in have]
    names = chosen + sorted(set(have) - set(chosen))
    rows = lines_of([(p, have[p][0][:24], system.gigabytes(int(have[p][1] or 0) * 1024), have[p][2][:70]) for p in names])
    i = ui.choose("What's installed", rows, heads={0: f"Chosen by somebody ({len(chosen)})", len(chosen): f"Came along with others ({len(names) - len(chosen)})"}, things=[Thing("package", p) for p in names],
                  status=[(system.many(len(names), "package"), "ok")])
    if i is not None:
        p = names[i]
        menu(ui, p, [("About it", lambda: ACTIONS["updates.about"](ui, p)), ("Keep this version", lambda: ACTIONS["updates.hold"](ui, p)), ("Remove it", lambda: ACTIONS["updates.remove"](ui, p))])


def sources(ui):
    """[(file, number, on, address, suite, parts, deb822)] of every software source."""
    rows = []
    for path in ["/etc/apt/sources.list"] + sorted(glob.glob("/etc/apt/sources.list.d/*")):
        text = read(ui, path) or ""
        if path.endswith(".sources"):
            for n, block in enumerate(re.split(r"\n\s*\n", text)):
                p = {k.lower(): v.strip() for k, v in re.findall(r"(?m)^([A-Za-z-]+):\s*(.*(?:\n[ \t].*)*)", block)}
                if p.get("uris"):
                    rows.append((path, n, p.get("enabled", "yes").lower() not in ("no", "false"), p["uris"].split()[0], p.get("suites", ""), p.get("components", ""), True))
        elif path.endswith(".list"):
            for n, ln in enumerate(text.splitlines()):
                m = re.match(r"\s*(#\s*(?:j\+\+:\s*)?)?deb\s+(?:\[.*?\]\s+)?(\S+)\s+(\S+)\s*([\w. /-]*)", ln)
                if m and "://" in m.group(2):
                    rows.append((path, n, not m.group(1), m.group(2), m.group(3), m.group(4), False))
    return rows


@action("updates.sources")
def source_list(ui, target=None):
    rows = [("on" if on else "off", a, s, c, os.path.basename(f)) for f, _, on, a, s, c, _ in sources(ui)]
    ui.page("Software sources", table(rows, ["", "Address", "Version", "Parts", "File"], of=[Thing("source", str(n), title=f"{r[1]} {r[2]}", on=r[0] == "on") for n, r in enumerate(rows)]) + "\n\nSoftware and updates come from here.")


def a_source(ui, w, given=None):
    rows = sources(ui)
    i = w.pick("Which one", list(zip([str(n) for n in range(len(rows))], lines_of([("on" if r[2] else "off", r[3], r[4], r[5]) for r in rows]))), given=given, empty="There are no software sources.")
    return int(i), rows[int(i)]


@action("updates.testsource")
@guided("Test a software source", "Which one")
def test_source(ui, w, target=None, **said):
    i, (_, _, on, url, suite, _, _) = a_source(ui, w, target)
    first = f"{url.rstrip('/')}/{suite.rstrip('/')}" if suite.endswith("/") else f"{url.rstrip('/')}/dists/{suite.split()[0]}" if suite else url.rstrip("/")
    ui.say(f"Asking {url}...")
    start, why = time.monotonic(), ""
    for name in ("InRelease", "Release"):
        try:
            data = fetch(f"{first}/{name}").decode(errors="replace")
            break
        except (OSError, ValueError, http.client.HTTPException) as e:
            why, data = system.no_answer(e), ""
    took = round(1000 * (time.monotonic() - start))
    if not data:
        ui.say(f"{url} {suite} doesn't work: {why}", bad=True)
        return
    p = dict(re.findall(r"(?m)^(Origin|Label|Suite|Codename|Date|Valid-Until|Version): (.*)$", data))
    ui.page("Test of a software source", table([("Address", url), ("It answers", f"yes, in {took} ms"), ("From", p.get("Origin") or p.get("Label", "-")), ("Version", " ".join(x for x in (p.get("Codename") or p.get("Suite"), p.get("Version")) if x) or "-"),
                                                 ("Last changed", p.get("Date", "-")), ("Turned on here", "yes" if on else "no")]), things=Thing("source", str(i), title=f"{url} {suite}", on=on), status=[("The source works", "ok")])


@action("updates.removesource")
@guided("Remove a software source", "Which one")
def remove_source(ui, w, target=None, **said):
    _, (path, n, on, url, suite, _, deb822) = a_source(ui, w, target)
    if re.search(r"(deb|security)\.debian\.org|ubuntu\.com", url) and sum(1 for r in sources(ui) if r[2] and re.search(r"debian\.org|ubuntu\.com", r[3])) <= 1 and on:
        ui.say("That is the system's only own source. Without it there are no updates, so I leave it.", bad=True)
        return
    text = read(ui, path) or ""
    if deb822:
        parts = re.split(r"\n\s*\n", text.strip("\n"))
        left = "\n\n".join(p for i, p in enumerate(re.split(r"\n\s*\n", text)) if i != n).strip("\n")
        left = left + "\n" if parts else ""
    else:
        lines = text.splitlines(True)
        del lines[n]
        left = "".join(lines)
    nothing = not re.sub(r"(?m)^\s*#.*$", "", left).strip() and path.startswith("/etc/apt/sources.list.d/")
    kept = f"/var/lib/jpp/sources/{os.path.basename(path)}"
    plan = [Run(f"mkdir -p {os.path.dirname(kept)} && mv {q(path)} {q(kept)}", undo=f"mv {q(kept)} {q(path)}")] if nothing else [Put(path, left)]
    carry_out(ui, f"Remove the source {url} {suite}?", plan + [Run("apt-get update -q", fine=True, timeout=300)], f"{url} {suite} is removed.", ["What was installed from it stays, but gets no updates.", "To only pause it, turn it off instead."])


@action("updates.files")
@guided("Files of a package", "Which package")
def package_files(ui, w, target=None, **said):
    name = package(ui, w, said.get("package") or target, ready=all_installed())
    code, out = system.run(["dpkg-query", "-L", name], plain=True)
    every = [f for f in out.splitlines() if f.startswith("/") and not os.path.isdir(f)]
    groups = [("Programs", [f for f in every if re.match(r"(/usr)?/(s?bin|games)/", f)]), ("Settings", [f for f in every if f.startswith("/etc/")])]
    rest = [f for f in every if not any(f in g for _, g in groups)]
    text = "\n\n".join(f"## {t}\n" + "\n".join(g) for t, g in groups + [("Everything else", rest)] if g)
    ui.page(f"Files of {name}", text or f"{name} has no files of its own.", things=lambda ln: files.file_thing(ln.strip(), False) if ln.startswith("/") else None, status=[(system.many(len(every), "file"), "plain")])


def services_of(name):
    """The services that a package brings."""
    code, out = system.run(["dpkg-query", "-L", name], plain=True)
    return sorted({os.path.basename(f)[:-8] for f in out.splitlines() if re.search(r"/systemd/system/[^/]+\.service$", f) and "@." not in f})


@action("updates.service")
@guided("Service of a package", "Which package")
def package_service(ui, w, target=None, **said):
    name = package(ui, w, said.get("package") or target, ready=all_installed())
    names = [n for n in services_of(name) if system.unit_exists(n)]
    if not names:
        ui.say(f"{name} has no service of its own.")
    elif len(names) == 1:
        ACTIONS["services.status"](ui, names[0])
    else:
        rows = [(n, system.is_active(n), system.is_enabled(n)) for n in names]
        i = ui.choose(f"Services of {name}", lines_of(rows), things=[service_thing(n, a) for n, a, _ in rows])
        if i is not None:
            ACTIONS["services.status"](ui, names[i])


@system.aside
def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
        return r.read(1 << 20)


@action("updates.addsource")
@guided("Add a software source", "The source", "Name", "Its key")
def add_source(ui, w, target=None, **said):
    line_ = r"deb\s+(\[.*?\]\s+)?(https?://\S+)\s+(\S+)\s*(.*)"
    line = w.ask("The source", "Its line, like: deb https://example.com/debian trixie main", check=lambda t: None if re.fullmatch(line_, t) else "It starts with deb, then the address, the version and the parts.")
    m = re.fullmatch(line_, line)
    _, url, suite, parts = m.groups() if m else [""] * 4
    if not parts and not suite.endswith("/"):
        parts = "main"
    host = re.sub(r"^(www|download|apt|deb|repo|packages)\.", "", re.sub(r"https?://([^/:]+).*", r"\1", url))
    name = w.ask("Name", "Name for it:", host.split(".")[0], check=lambda t: is_name(t) or ("That name is taken." if os.path.exists(f"/etc/apt/sources.list.d/{t}.sources") else None))
    ready = re.search(r"signed-by=(\S+?)[\],]", line)
    key = "" if ready and os.path.exists(ready.group(1)) else w.ask("Its key", "Web address of its signing key (often ends in .gpg or .asc):", check=lambda t: is_url(t) or (None if t.startswith("https://") else "Use an address that starts with https://"))
    plan, file = [], ready.group(1) if ready else f"/etc/apt/keyrings/{name}.asc"
    if key:
        ui.say("Getting the key...")
        try:
            data = fetch(key)
        except (OSError, ValueError, http.client.HTTPException) as e:
            ui.say(f"I couldn't get the key: {system.no_answer(e)}", bad=True)
            return
        if b"BEGIN PGP PUBLIC KEY" in data:
            file = f"/etc/apt/keyrings/{name}.asc"
            plan = [Run("install -d -m 755 /etc/apt/keyrings"), Put(file, data.decode(errors="replace"), "644")]
        elif data[:1] in (b"\x98", b"\x99", b"\xc6"):
            import base64
            file = f"/etc/apt/keyrings/{name}.gpg"
            plan = [Run(f"install -d -m 755 /etc/apt/keyrings && base64 -d > {file} && chmod 644 {file}", undo=f"rm -f {file}", data=base64.b64encode(data).decode(), show=f"save the key in {file}")]
        else:
            ui.say("That address doesn't give a key.", bad=True)
            return
    path = f"/etc/apt/sources.list.d/{name}.sources"
    text = f"# Added with j++.\nTypes: deb\nURIs: {url}\nSuites: {suite}\n" + (f"Components: {parts}\n" if parts else "") + f"Signed-By: {file}\n"
    carry_out(ui, f"Add {name}?", plan + [Put(path, text, "644"), Run(f"apt-get update -q -o Dir::Etc::sourcelist={path} -o Dir::Etc::sourceparts=- -o APT::Get::List-Cleanup=0 -o APT::Update::Error-Mode=any", show="apt-get update", timeout=300)],
              f"{name} is added. Its software can be installed now.", ["Only add sources that you trust: their software runs with admin rights."])


@action("updates.dropsource")
@guided("Turn a source on or off", "Which one")
def drop_source(ui, w, target=None, **said):
    rows = sources(ui)
    i = w.pick("Which one", list(zip([str(n) for n in range(len(rows))], lines_of([("on" if r[2] else "off", r[3], r[4], r[5]) for r in rows]))), given=target)
    path, n, on, url, suite, _, deb822 = rows[int(i)]
    text = read(ui, path) or ""
    if deb822:
        blocks_ = re.split(r"(\n\s*\n)", text)
        b = re.sub(r"(?im)^enabled:.*\n?", "", blocks_[2 * n])
        blocks_[2 * n] = re.sub(r"(?im)^(types:.*)$", r"\1\nEnabled: no" if on else r"\1", b, count=1)
        text = "".join(blocks_)
    else:
        lines = text.splitlines(True)
        lines[n] = "# j++: " + lines[n] if on else re.sub(r"^\s*#\s*(j\+\+:\s*)?", "", lines[n])
        text = "".join(lines)
    main = re.search(r"debian\.org|ubuntu\.com", url) is not None and on
    carry_out(ui, f"Turn {url} {suite} {'off' if on else 'on'}?", [Put(path, text), Run("apt-get update -q", fine=True, timeout=300)], f"{url} {suite} is {'off' if on else 'on'}.",
              (["Careful: this is the system's own source. Without it there are no updates."] if main else []) + (["What was installed from it stays, but gets no updates."] if on else []))


def versions():
    """What is installed: {package: (the source it was built from, is it kept at its version?)}. All packages of one source,
    like mariadb-server and mariadb-server-core, have the same version."""
    code, out = system.run(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}\t${Package}\t${source:Package}\n"], plain=True)
    return {p[1]: (p[2], p[0].startswith("h")) for p in (ln.split("\t") for ln in out.splitlines()) if len(p) == 3 and p[0][1:2] == "i"}


def meant(name, have):
    """The package that somebody means with "mariadb", "postgresql" or "redis": that is what the program is called."""
    if name == "postgresql" or name not in have:
        real = sorted((p for p in have if re.fullmatch(rf"{re.escape(name)}(-server|\d*|-\d+(\.\d+)?|-ce)", p) and p != name), reverse=True)
        return real[0] if real else name
    return name


@action("updates.hold")
@guided("Keep one version", "Which package")
def hold(ui, w, target=None, **said):
    have = versions()
    held = sorted(p for p, (_, kept) in have.items() if kept)
    if held and not (said.get("package") or target):
        name = w.pick("Which package", [(p, f"{p}   (kept now: let it update again)") for p in held] + [("", "Another package")])
    else:
        name = ""

    def check(t):
        near = [p for p in have if t in p]
        return is_package(t) or (None if meant(t, have) in have else f"{t} isn't installed." + (f" But {', '.join(near[:4])} {'is' if len(near) == 1 else 'are'}." if near else ""))
    name = meant(name or w.ask("Name", "Which package?", given=said.get("package") or target, check=check), have)
    keep = name not in held
    source = have.get(name, ("", False))[0]
    others = sorted(p for p, (s, kept) in have.items() if s == source and p != name and kept != keep)       # one alone would pull the others along, or stand in their way
    every = " ".join([name, *others])
    a, b = f"apt-mark hold {every}", f"apt-mark unhold {every}"
    carry_out(ui, f"{'Keep this version of' if keep else 'Let'} {name}{'' if keep else ' update again'}?", [Run(a if keep else b, undo=b if keep else a)], f"{name} {'stays at its version' if keep else 'gets updates again'}.",
              ([f"What belongs to it goes along: {', '.join(others)}."] if others else []) + (["It gets no updates any more, also no security updates."] if keep else []))


@action("updates.about")
@guided("About a package", "Which package")
def about(ui, w, target=None, **said):
    name = package(ui, w, said.get("package") or target)
    code, out = system.run(["apt-cache", "show", "--no-all-versions", name], plain=True)
    if code != 0 or not out.strip():
        ui.say(f"There's no package called {name}. Type: find software for {name}", bad=True)
        return
    p = {k: v for k, v in re.findall(r"(?m)^([A-Z][\w-]+): (.*)$", out)}
    text = re.search(r"(?ms)^Description(?:-en)?: (.*?)^(?=\S)", out + "\nX")
    have = all_installed().get(name)
    code, need_ = system.run(["apt-cache", "rdepends", "--installed", name], plain=True)
    users = sorted({ln.strip().lstrip("|") for ln in need_.splitlines()[2:]} - {name})
    ui.page(f"About {name}", table([("Installed", have[0] if have else "no"), ("Newest here", p.get("Version", "?")), ("Size", system.gigabytes(int(p.get("Installed-Size", "0")) * 1024)), ("Website", p.get("Homepage", "-")),
                                   ("Needed by", ", ".join(users[:15]) or "nothing that is installed")]) + "\n\n" + re.sub(r"(?m)^ \.?", "", text.group(1) if text else ""))


@action("updates.owner")
@guided("Which package is a file from", "File")
def owner(ui, w, target=None, **said):
    given = said.get("path") or target
    path = w.ask("File", "Which file or program?", given=given if not given or "/" in given else shutil.which(given) or given, check=lambda t: None if t.startswith(("/", "~")) or shutil.which(t) else "Give the whole path, like /usr/bin/vim")
    path = absolute(path) if path.startswith(("/", "~")) else shutil.which(path)
    for p in dict.fromkeys([path, os.path.realpath(path), path.removeprefix("/usr"), os.path.realpath(path).removeprefix("/usr")]):
        code, out = system.run(["dpkg-query", "-S", p], plain=True)
        if code == 0:
            ui.say(f"{path} is from the package {out.split(':')[0]}.")
            return
    ui.say(f"{path} isn't from a package. Somebody made it, or a program did.")


@action("updates.repair")
def repair(ui, target=None):
    code, audit_ = system.run(["dpkg", "--audit"], plain=True)
    code, check = system.run(["apt-get", "check", "-q"], plain=True)
    if not audit_.strip() and code == 0 and not [n for n in glob.glob("/var/lib/dpkg/updates/*") if os.path.basename(n).isdigit()]:
        ui.say("All packages are fine. There's nothing to repair.")
        return
    if not ui.confirm("Repair the packages?", ["Half finished installations are finished, and what is missing is installed.", "", "This runs: sudo dpkg --configure -a", "           sudo apt-get --fix-broken install", "apt asks once more before it removes something."], 1):
        return
    code = ui.interactive("dpkg --configure -a; apt-get --fix-broken install", root=True)
    from . import history
    history.add("Repaired packages", "dpkg --configure -a; apt-get --fix-broken install", root=True)
    ui.say("The packages are repaired." if code == 0 else "That didn't work completely. Type: create a report", bad=code != 0)


# ---------- logs ----------

@action("logs.errors")
def errors(ui, target=None):
    words = getattr(ui, "typed", "").lower()
    since = ["--since=yesterday", "--until=today"] if "yesterday" in words else ["--since=today"] if "today" in words else ["--since=-24h"]
    ok, out = look(ui, "journalctl", "-q", "--no-pager", "-p", "3", "-o", "short", *since, "-n", "5000", root=True, timeout=60)
    if not ok and ui.refused:
        ui.say(ui.refused, bad=True)
        return
    count = collections.OrderedDict()
    for ln in out.splitlines():
        if doctor.harmless(ln) or ln.startswith(("--", "Hint:")):
            continue
        m = re.match(r"(\w{3} [ \d]\d \d\d:\d\d):\d\d \S+ ([^:\[]+)(?:\[\d+\])?: (.*)", ln)
        when, who, what = m.groups() if m else ("", "", ln)
        key = (who, re.sub(r"\d+", "0", what))
        n = count.pop(key, (0, "", ""))[0]
        count[key] = (n + 1, when, what)
    rows = [(when, who, f"{n} times" if n > 1 else "", what) for (who, _), (n, when, what) in reversed(count.items())]
    if not rows:
        (ui.say if system.reads_logs() else ui.nothing)("No errors" + (" yesterday." if "yesterday" in words else " today." if "today" in words else " in the last 24 hours."))
        return
    i = ui.choose("Recent errors (newest first)", lines_of([(a, b, c, d[:200]) for a, b, c, d in rows]), status=[(f"{system.many(len(rows), 'different error')}", "warn")],
                  things=[Thing("logline", f"{a} {b}: {d}", title=f"{b}, {a}" if a else b or "This line", when=a + ":00" if a else None, who=b, said=d) for a, b, c, d in rows])
    if i is not None:
        line = rows[i][3]
        doctor.whats_wrong(ui, rows[i][1] if system.unit_exists(rows[i][1]) else None, line)


@action("logs.time")
@guided("Logs around a time", "When", "How much")
def around(ui, w, target=None, **said):
    def seconds(text):
        text = text.strip().lower().replace("yesterday", time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))).replace("today", time.strftime("%Y-%m-%d")).replace(" at ", " ")
        for form in ("%Y-%m-%d %H:%M", "%d-%m-%Y %H:%M", "%d/%m/%Y %H:%M", "%H:%M"):
            try:
                t = time.strptime(text, form)
            except ValueError:
                continue
            if form == "%H:%M":
                day_ = time.localtime()
                s = time.mktime((day_.tm_year, day_.tm_mon, day_.tm_mday, t.tm_hour, t.tm_min, 0, 0, 0, -1))
                return s if s < time.time() + 60 else s - 86400
            return time.mktime(t[:8] + (-1,))
        return None
    when = w.ask("When", "What time? Like 14:30, yesterday 14:30 or 2026-12-24 14:30:", given=said.get("time") or target, check=lambda t: None if seconds(t) else "Write it like 14:30, or 2026-12-24 14:30.")
    span = int(w.pick("How much", [("5", "5 minutes before and after"), ("15", "15 minutes before and after"), ("60", "An hour before and after")]))
    t = seconds(when)

    def stamp(s):
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(s))
    ok, out = look(ui, "journalctl", "-q", "--no-pager", f"--since={stamp(t - 60 * span)}", f"--until={stamp(t + 60 * span)}", "-n", "5000", root=True, timeout=60)
    ui.page(f"Around {time.strftime('%d %b %H:%M', time.localtime(t))}", clean_log(out).strip() or "Nothing was written to the log then.", things=log_line)


@action("logs.around")
def around_line(ui, target=None, **said):
    """The log one minute before and after a moment, like Dec 29 14:30:05."""
    when = target or ui.ask("Around which moment? Like Dec 29 14:30:05:")
    if not when:
        return
    now = time.localtime()
    try:
        t = time.mktime(time.strptime(f"{now.tm_year} {' '.join(when.split())}", "%Y %b %d %H:%M:%S")[:8] + (-1,))
    except (ValueError, OverflowError):
        ui.say("Write it like Dec 29 14:30:05.", bad=True)
        return
    if t > time.time() + 3600:                  # from last year
        t = time.mktime((now.tm_year - 1,) + time.localtime(t)[1:8] + (-1,))

    def stamp(s):
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(s))
    ok, out = look(ui, "journalctl", "-q", "--no-pager", f"--since={stamp(t - 60)}", f"--until={stamp(t + 61)}", "-n", "2000", root=True, timeout=60)
    ui.page(f"Around {when}", clean_log(out).strip() or "Nothing was written to the log then.", things=log_line)


@action("logs.size")
def log_size(ui, target=None):
    file = "/etc/systemd/journald.conf.d/jpp.conf"
    ok, out = look(ui, "du", "-xsB1", "/var/log/journal", "/var/log", root=True)
    sizes = {p: int(s) for s, p in (ln.split("\t") for ln in out.splitlines() if re.match(r"\d+\t", ln))}
    ok, first = look(ui, "sh", "-c", "journalctl -q --no-pager -o short-iso | head -1", root=True, timeout=60)
    keep = dict(re.findall(r"(?m)^(\w+)=(.*)$", read(ui, file) or ""))
    journal = sizes.get("/var/log/journal", 0)

    def limit():
        text = ui.ask("The most room for the system log, in MB:", re.sub(r"\D", "", keep.get("SystemMaxUse", "500")) or "500")
        if text and not is_number(50, 10 ** 6)(text):
            save(dict(keep, SystemMaxUse=f"{text}M"), f"The system log takes at most {text} MB.")

    def days():
        text = ui.ask("Keep the log for how many days?", re.sub(r"\D", "", keep.get("MaxRetentionSec", "90")) or "90")
        if text and not is_number(1, 5000)(text):
            save(dict(keep, MaxRetentionSec=f"{text}day"), f"The system log is kept for {text} days.")

    def save(new, done):
        refresh = "systemctl restart systemd-journald"
        carry_out(ui, "Change how long logs are kept?", [Put(file, "# Written by j++.\n[Journal]\n" + "".join(f"{k}={v}\n" for k, v in new.items()), "644"), Run(refresh, undo=refresh)], done, ["Older lines go by themselves."])

    def now():
        text = ui.ask("Delete lines older than how many days?", "30")
        if text and not is_number(1, 5000)(text):
            carry_out(ui, f"Delete log lines older than {text} days?", [Run(f"journalctl --rotate --vacuum-time={text}d")], f"Log lines older than {text} days are gone.", ["This can't be undone."])
    menu(ui, "Room used by logs", [("Limit the room for the system log" + (f"   (now {keep['SystemMaxUse']})" if "SystemMaxUse" in keep else ""), limit),
                                  ("Choose how long it is kept" + (f"   (now {keep['MaxRetentionSec']})" if "MaxRetentionSec" in keep else ""), days), ("Delete old lines now", now),
                                  ("See the biggest log files", lambda: ACTIONS["disks.biggest"](ui, "/var/log"))],
         status=[(f"System log {system.gigabytes(journal)}, all logs {system.gigabytes(sizes.get('/var/log', 0) or journal)}, since {first[:10]}", "ok")])


# ---------- the server itself ----------

@action("sys.time")
def now_(ui, target=None):
    p = dict(ln.split("=", 1) for ln in system.run(["timedatectl", "show"])[1].splitlines() if "=" in ln)
    sync = p.get("NTPSynchronized") == "yes"
    daytime.follow()
    ui.say(f"It is {time.strftime('%A %d %B %Y, %H:%M:%S', time.localtime(daytime.now()))}, time zone {p.get('Timezone') or time.tzname[0]}. " + ("The clock is set by itself." if sync else "The clock isn't checked against the internet. Type: sync the clock"))


WSL_CONF = "/etc/wsl.conf"
# Linux moves its clock by the whole distance of the zone when a program sets one for the first time after the start. systemd prevents
# that, but not in a container, and not everywhere in a Linux inside Windows. So: did the clock jump meanwhile? Then it goes back.
STEADY = ('a=$(date +%s); u=$(cut -d. -f1 /proc/uptime); {}; r=$?; b=$(( $(date +%s) - a - $(cut -d. -f1 /proc/uptime) + u )); '
          'if [ $b -gt 60 ] || [ $b -lt -60 ]; then date -s "@$(( $(date +%s) - b ))" > /dev/null; fi; exit $r')


@action("sys.zone")
@guided("Time zone", "Place")
def zone(ui, w, target=None, **said):
    code, out = system.run(["timedatectl", "list-timezones"])
    zones = out.split() if code == 0 else []
    if not zones:
        base = "/usr/share/zoneinfo"
        zones = sorted(os.path.relpath(os.path.join(a, f), base) for a, _, fs in os.walk(base) for f in fs if re.match(r"[A-Z][a-z]+/", os.path.relpath(os.path.join(a, f), base)))
    if "UTC" not in zones:
        zones.append("UTC")
    given = (said.get("zone") or target or "").strip().lower().replace(" ", "_")
    old = daytime.chosen() or "UTC"
    hits = [z for z in zones if z.lower() == given] or [z for z in zones if given and given in z.lower().split("/")[-1]] or [z for z in zones if given and given in z.lower()]
    words = {"india": "Asia/Kolkata", "ist": "Asia/Kolkata", "germany": "Europe/Berlin", "uk": "Europe/London", "england": "Europe/London", "gmt": "UTC", "france": "Europe/Paris", "dubai": "Asia/Dubai", "uae": "Asia/Dubai", "netherlands": "Europe/Amsterdam"}
    pick = words.get(given) or (hits[0] if len(hits) == 1 else None)
    name = w.pick("Place", hits if hits and not pick else zones, given=pick, hint=f"Type a city, like Kolkata. Now: {old}")
    plan, lines = [], ["Programs that run already may show the old time until they restart."]
    if name != old:
        by_hand = "ln -sfn /usr/share/zoneinfo/{0} /etc/localtime && echo {0} > /etc/timezone"      # without systemd, or when the old one is a name that Debian doesn't know
        known = code == 0 and old in zones
        plan = [Run(STEADY.format(f"timedatectl set-timezone {name}"), undo=STEADY.format(f"timedatectl set-timezone {old}"), show=f"timedatectl set-timezone {name}") if known else Run(by_hand.format(name), undo=by_hand.format(old))]
    conf = read(ui, WSL_CONF) or ""
    if daytime.in_windows() and not re.search(r"(?mi)^\s*useWindowsTimezone\s*=\s*false", conf):
        rest = re.sub(r"(?mi)^\s*useWindowsTimezone\s*=.*\n?", "", conf)
        line = "useWindowsTimezone = false\n"
        plan.append(Put(WSL_CONF, re.sub(r"(?mi)^(\[time\]\s*?\n)", lambda m: m.group(1) + line, rest, count=1) if re.search(r"(?mi)^\[time\]\s*$", rest) else f"{rest.rstrip()}\n\n[time]\n{line}".lstrip(), "644"))
        lines.append("Windows sets its own time zone again every time this Linux starts. That is turned off, so yours stays.")
    if not plan:
        ui.say(f"The time zone is {name} already.")
        return
    if carry_out(ui, f"Use the time of {name}?", plan, f"The server uses the time of {name} now.", lines):
        daytime.set_again()


@action("sys.sync")
def sync(ui, target=None):
    p = dict(ln.split("=", 1) for ln in system.run(["timedatectl", "show"])[1].splitlines() if "=" in ln)
    on = p.get("NTP") == "yes"
    if on:
        state = "right" if p.get("NTPSynchronized") == "yes" else "being checked"
        if ui.choose("Set the clock by itself", ["Leave it on", "Turn it off"], status=[(f"It is on, and the clock is {state}", "ok")]) == 1:
            carry_out(ui, "Turn it off?", [Run("timedatectl set-ntp false", undo="timedatectl set-ntp true")], "The clock isn't set by itself any more.", ["Logins and certificates need the right time, so on is better."])
        return
    if p.get("CanNTP") == "no" and not need(ui, "systemd-timesyncd", "This keeps the clock right, with the time from the internet.", "/usr/lib/systemd/systemd-timesyncd"):
        return
    carry_out(ui, "Set the clock by itself?", [Run("timedatectl set-ntp true", undo="timedatectl set-ntp false")], "The clock is kept right by itself now.", ["The server asks the internet for the time, a few times a day."])


@action("sys.syncnow")
def sync_now(ui, target=None):
    if daytime.in_windows():                                # its clock stands still while the computer sleeps, and Windows has the right one
        found = daytime.ask_windows()
        if found and abs(found[0]) < 2:
            daytime.behind = 0.0
            ui.say(f"The clock is right: {daytime.text()}, the same as in Windows.")
            return
        if found and carry_out(ui, "Set the clock to the one of Windows", [Run(f'date -s "@$(($(date +%s) + {round(found[0])}))"')], "The clock is the same as in Windows now.", undoable=False, ask=False):
            daytime.behind = 0.0
        if found:
            return
    unit = next((u for u in ("systemd-timesyncd", "chrony", "chronyd", "ntpsec", "ntp") if system.is_active(u) == "active"), None)
    if not unit:
        ui.say("Nothing keeps the clock right here. Type: sync the clock", bad=True)
        return
    cmd = "chronyc makestep" if unit.startswith("chrony") else f"systemctl restart {unit}"
    before = time.time() - time.monotonic()
    if not carry_out(ui, "Set the clock right now", [Run(cmd)], "The clock is asked to be right.", ask=False):
        return
    for _ in range(16):
        ui.say("Asking the time servers...")
        system.rest(0.5)
        if unit != "systemd-timesyncd" or "NTPSynchronized=yes" in system.run(["timedatectl", "show"])[1]:
            moved = time.time() - time.monotonic() - before
            ui.say(f"The clock is right: {time.strftime('%H:%M:%S')}." + (f" It was {abs(moved):.1f} seconds {'behind' if moved > 0 else 'ahead'}." if abs(moved) > 0.5 else " It was right already."))
            return
    ui.say("The time servers don't answer. Is the internet reachable? Type: check my network", bad=True)


@action("sys.timeservers")
def time_servers(ui, target=None):
    if system.is_active("chrony") == "active" or system.is_active("chronyd") == "active":
        ok, out = look(ui, "chronyc", "-n", "sources")
        ui.page("Time servers used", out.strip() or "None.", things=Thing("service", "chrony"))
        return
    on = system.is_active("systemd-timesyncd") == "active"         # asking a sleeping one takes very long
    p = on and dict(ln.split("=", 1) for ln in system.run(["timedatectl", "show-timesync"])[1].splitlines() if "=" in ln)
    if not p:
        ui.say("Nothing keeps the clock right here. Type: sync the clock", bad=True)
        return
    used = p.get("ServerName") or "none yet"
    rows = [("In use now", used + (f" ({p['ServerAddress']})" if p.get("ServerAddress") and p["ServerAddress"] != used else "")), ("Chosen here", p.get("SystemNTPServers") or "-"), ("From the network", p.get("LinkNTPServers") or "-"),
            ("When nothing else is set", p.get("FallbackNTPServers") or "-")]
    ui.page("Time servers used", table(rows) + "\n\nThe server compares its clock with these, a few times a day. Other ones go into /etc/systemd/timesyncd.conf.", things=Thing("service", "systemd-timesyncd", state=system.is_active("systemd-timesyncd")))


def planned():
    """When a restart or shutdown is planned: (seconds, kind) or None."""
    try:
        with open("/run/systemd/shutdown/scheduled") as f:
            p = dict(ln.strip().split("=", 1) for ln in f if "=" in ln)
        return int(p["USEC"]) / 1e6, p.get("MODE", "reboot")
    except (OSError, KeyError, ValueError):
        return None


@action("sys.reboot")
@guided("Restart the server", "When", "Time")
def reboot(ui, w, target=None, **said):
    from .jobs import clock, is_clock
    words, at = getattr(ui, "typed", "").lower(), said.get("time")
    others = [s for s in folk.sessions(ui) if s[0] != system.me()]
    now = w.pick("When", [("now", "Now"), ("at", "Later, at a time that I choose")], given="at" if at or "tonight" in words else None)
    lines = [f"Logged in now: {', '.join(sorted({s[0] for s in others}))}. They get a message first."] if others else []
    lines.append("Everything stops, and starts again by itself. That often takes a minute or two.")
    if now == "now":
        if system.client_ip():
            lines.append("Your connection ends. Connect again after a moment.")
        carry_out(ui, "Restart the server now?", [Run("systemctl reboot")], "The server restarts now.", lines)
        return
    at = clock(w.ask("Time", "At what time? Like 03:00:", "03:00", given=at, check=is_clock))
    carry_out(ui, f"Restart the server at {at}?", [Run(f"shutdown -r {at} 'This server restarts at {at}.'", undo="shutdown -c")], f"The server restarts at {at}. To stop that, type: cancel restart", lines)


@action("sys.cancel")
def cancel(ui, target=None):
    p = planned()
    if not p:
        ui.say("No restart is planned.")
        return
    at = time.strftime("%H:%M", time.localtime(p[0]))
    flag = "-r" if p[1] == "reboot" else "-P"
    carry_out(ui, "Cancel it", [Run("shutdown -c", undo=f"shutdown {flag} {at}")], f"The {'restart' if flag == '-r' else 'shutdown'} at {at} is cancelled.", ask=False)


@action("sys.hardware")
def hardware(ui, target=None):
    cpu = dict((k.strip(), v.strip()) for k, v in (ln.split(":", 1) for ln in system.run(["lscpu"])[1].splitlines() if ":" in ln))
    memory = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")

    def dmi(name):
        return (read(ui, f"/sys/class/dmi/id/{name}") or "").strip() if os.path.exists(f"/sys/class/dmi/id/{name}") else ""
    code, virt = system.run(["systemd-detect-virt"])
    kind = {"kvm": "a virtual machine (KVM)", "vmware": "a virtual machine (VMware)", "oracle": "a virtual machine (VirtualBox)", "microsoft": "a virtual machine (Hyper-V)", "docker": "a container (Docker)", "lxc": "a container (LXC)",
            "apple": "a virtual machine (Apple)", "qemu": "a virtual machine (QEMU)", "parallels": "a virtual machine (Parallels)", "none": "a real machine"}.get(virt.strip(), virt.strip() or "?")
    model = " ".join(x for x in (dmi("sys_vendor"), dmi("product_name")) if x) or (read(ui, "/proc/device-tree/model") or "").strip("\0\n") if os.path.exists("/proc/device-tree/model") or dmi("product_name") else ""
    rows = [("Machine", kind + (f", {model}" if model else "")), ("Processor", f"{cpu.get('Model name', cpu.get('Vendor ID', '?'))}, {os.cpu_count()} cores, {cpu.get('Architecture', '')}"),
            ("Memory", f"{system.gigabytes(memory)}, {system.memory_percent()}% used")]
    rows += [("Disk" if n == 0 else "", f"{os.path.basename(b['name'])}  {system.gigabytes(b['size'])}  {(b.get('model') or '').strip()}") for n, b in enumerate(b for b in blocks() if b["type"] == "disk" and b["size"])]
    from .network import card_state, cards
    rows += [("Network" if n == 0 else "", f"{c['ifname']}  {card_state(c)[1]}  {c.get('address', '')}") for n, c in enumerate(cards(ui))]
    if system.have("lspci"):
        rows += [("Graphics", ln.split(": ", 1)[-1]) for ln in system.run(["lspci"])[1].splitlines() if re.search(r"VGA|3D controller", ln)]
    ui.page("Hardware", table(rows))


@action("sys.kernel")
def version(ui, target=None):
    p = dict(re.findall(r'(?m)^(\w+)="?(.*?)"?$', read(ui, "/etc/os-release") or ""))
    until = ""
    for path in ("/usr/share/distro-info/debian.csv", "/usr/share/distro-info/ubuntu.csv"):
        for ln in (read(ui, path) or "").splitlines() if p.get("ID", "") in path else []:
            c = ln.split(",")
            if len(c) > 5 and c[2] == p.get("VERSION_CODENAME"):
                until = next((x for x in c[6:7] + c[5:6] if x), "")
    full = (read(ui, "/etc/debian_version") or "").strip()
    rows = [("System", p.get("PRETTY_NAME", "?") + (f", release {full}" if p.get("ID") == "debian" else "")), ("Kernel", os.uname().release), ("Machine", os.uname().machine), ("Running for", system.uptime())]
    if until:
        rows.append(("Security updates until", until))
    ui.page("System version", table(rows))


@action("sys.uptime")
def uptime(ui, target=None):
    since = time.time() - float((read(ui, "/proc/uptime") or "0").split()[0])
    one, five, quarter = os.getloadavg()
    ui.page("Uptime", table([("Running for", system.uptime()), ("Started", time.strftime("%A %d %B %Y, %H:%M", time.localtime(since))), ("Processors", str(os.cpu_count())),
                             ("Busy now", f"{one:.2f} programs at once. In the last 5 minutes {five:.2f}, in the last 15 minutes {quarter:.2f}.")]) + "\n\nTo see when it restarted before, type: when did the server restart")


@action("sys.language")
@guided("Language of the server", "Language")
def language(ui, w, target=None, **said):
    if not need(ui, "locales", "This has all the languages.", "locale-gen"):
        return
    names = {"en_US": "English (US)", "en_GB": "English (UK)", "en_IN": "English (India)", "de_DE": "German", "fr_FR": "French", "es_ES": "Spanish", "it_IT": "Italian", "nl_NL": "Dutch", "pt_BR": "Portuguese (Brazil)", "pt_PT": "Portuguese",
             "pl_PL": "Polish", "hi_IN": "Hindi", "ta_IN": "Tamil", "te_IN": "Telugu", "ml_IN": "Malayalam", "kn_IN": "Kannada", "ru_RU": "Russian", "uk_UA": "Ukrainian", "tr_TR": "Turkish", "ja_JP": "Japanese", "zh_CN": "Chinese (simple)", "ko_KR": "Korean",
             "ar_SA": "Arabic", "sv_SE": "Swedish", "da_DK": "Danish", "nb_NO": "Norwegian", "fi_FI": "Finnish", "cs_CZ": "Czech"}
    every = [ln.split()[0] for ln in (read(ui, "/usr/share/i18n/SUPPORTED") or "").splitlines() if ln.strip().endswith("UTF-8")]
    every = [e if "." in e else e + ".UTF-8" for e in every if "@" not in e]
    first = [n + ".UTF-8" for n in names if n + ".UTF-8" in every] + ["C.UTF-8"]
    now = os.environ.get("LANG", "")
    found = re.search(r'(?m)^LANG="?([^"\n]*)', read(ui, "/etc/default/locale") or read(ui, "/etc/locale.conf") or "")
    now = found.group(1) if found else now
    options = [(e, f"{names.get(e[:-6], 'No language, plain computer English' if e.startswith('C.') else e[:-6])}   {e}") for e in first + [e for e in every if e not in first]]
    lang = w.pick("Language", options, given=target, hint=f"Now: {now or 'none'}")
    gen = read(ui, "/etc/locale.gen") or ""
    plan = []
    if not lang.startswith("C."):
        line = f"{lang} UTF-8"
        text = re.sub(rf"(?m)^#\s*{re.escape(line)}\s*$", line, gen)
        plan = [Put("/etc/locale.gen", text if re.search(rf"(?m)^{re.escape(line)}\s*$", text) else text.rstrip("\n") + f"\n{line}\n"), Run("locale-gen", timeout=300)]
    carry_out(ui, f"Use {lang}?", plan + [Run(f"update-locale LANG={lang}", undo=f"update-locale LANG={now}" if now else "update-locale LANG")], "New logins use this language.", ["Messages, dates and sorting follow it. j++ itself speaks English."])


@action("sys.message")
@guided("Message at login", "When", "Message")
def message(ui, w, target=None, **said):
    when = w.pick("When", [("/etc/motd", "After login   (for everybody who got in)"), ("/etc/issue.net", "Before login   (a warning for everybody who connects)"), ("edit", "Longer: write it in the editor")])
    if when == "edit":
        if read(ui, "/etc/motd") is None:
            ui.capture(["touch", "/etc/motd"], root=True)
        edit_settings(ui, "/etc/motd", "the message at login")
        return
    old = (read(ui, when) or "").strip()
    text = w.ask("Message", "The message (- for none):", old.splitlines()[0] if when == "/etc/motd" and old and len(old.splitlines()) == 1 else "")
    plan = Put(when, "" if text == "-" else f"\n{text}\n\n", "644")
    if when == "/etc/motd":
        carry_out(ui, "Change the message at login?", [plan], "Who logs in reads it now." if text != "-" else "There's no message any more.")
    else:
        from . import security
        security.need_ssh(ui)
        security.ssh_change(ui, "Change the message before login?", {"Banner": "none" if text == "-" else when}, "Who connects reads it now." if text != "-" else "There's no message any more.", extra=[plan])

