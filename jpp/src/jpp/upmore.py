"""Smaller things to keep it running: how logs are cut, limits for a service, and jobs that start when a file changes."""
import glob
import os
import re

from . import people as folk
from . import system
from .jobs import HOME, UNITS
from .steps import Put, Run, action, carry_out, guided, is_number, lines_of, look, q, read, table
from .things import Thing
from .upkeep import RELOAD

CONF = "/etc/logrotate.d"
OFTEN = {"daily": "every day", "weekly": "every week", "monthly": "every month", "yearly": "every year"}


def rules(ui):
    """[{name, file, paths, often, keep, size, mine}] of what cuts the logs."""
    top = read(ui, "/etc/logrotate.conf") or ""
    base = {"often": next((k for k in OFTEN if re.search(rf"(?m)^{k}\b", top)), "weekly"), "keep": (re.search(r"(?m)^rotate (\d+)", top) or re.match(r"(4)?", "4")).group(1) or "4"}
    out = []
    for f in sorted(glob.glob(f"{CONF}/*")):
        text = read(ui, f) or ""
        for m in re.finditer(r"(?m)^([^\n#{}]*(?:\n[^\n#{}]+)*?)\s*\{([^}]*)\}", text):
            paths, body = m.group(1).split(), m.group(2)
            if not paths:
                continue
            often = next((k for k in OFTEN if re.search(rf"(?m)^\s*{k}\b", body)), base["often"])
            size = re.search(r"(?m)^\s*(?:max|min)?size[ =]*(\w+)", body)
            keep = re.search(r"(?m)^\s*rotate\s+(\d+)", body)
            out.append({"name": os.path.basename(f), "file": f, "paths": [p.strip('"') for p in paths], "often": often, "keep": keep.group(1) if keep else base["keep"], "size": size.group(1) if size else "", "mine": "Written by j++" in text})
    return out


def rule_text(path, often, keep, size):
    return (f"# Written by j++.\n{path} {{\n    {often}\n    rotate {keep}\n" + (f"    maxsize {size}\n" if size else "") + "    compress\n    delaycompress\n    missingok\n    notifempty\n    copytruncate\n    su root root\n}\n")


@action("logrot.list")
def rot_list(ui, target=None):
    rows = rules(ui)
    ui.page("How logs are cut", "So that logs don't fill the disk, Debian cuts them every night, keeps the last ones, and throws the oldest away.\n\n" +
            table([(r["name"], " ".join(r["paths"])[:38], OFTEN[r["often"]] + (f" or at {r['size']}" if r["size"] else ""), f"keeps {r['keep']}") for r in rows], ["Name", "Logs", "Cut", ""], of=[Thing("logrule", r["name"], mine=r["mine"]) for r in rows]))


def how_often(w, now="weekly"):
    often = w.pick("How often", [(k, t[0].upper() + t[1:]) for k, t in sorted(OFTEN.items(), key=lambda o: o[0] != now)])
    keep = w.ask("Keep", "How many old ones are kept?", {"daily": "14", "weekly": "8", "monthly": "12", "yearly": "5"}[often], check=is_number(1, 1000))
    size = w.ask("Size", "Also cut it as soon as it is this big (in MB). Leave it empty for no limit:", optional=True, blank="no limit", check=lambda t: None if not t or t.isdigit() and 0 < int(t) <= 99999999 else "A number, please.")
    return often, keep, f"{size}M" if size else ""


@action("logrot.add")
@guided("Cut a log that grows", "Which log", "How often", "Keep", "Size")
def rot_add(ui, w, target=None, **said):
    known = [p for r in rules(ui) for p in r["paths"]]
    path = w.ask("Which log", "Which file? Or several, like /srv/app/logs/*.log:", given=said.get("path") or target, check=lambda t: (None if re.fullmatch(r"/[\w./*@+-]+", t) else "The whole path, please, without spaces.") or (f"{t} is cut already. Type: change how a log is cut" if t in known else None) or
                 (None if glob.glob(t) or look(ui, "sh", "-c", f"ls {t}", root=True)[0] else f"There is no {t}."))
    often, keep, size = how_often(w)
    name = "jpp-" + (re.sub(r"[^a-z0-9]+", "-", re.sub(r"\.log$|\*", "", path).lower()).strip("-")[-40:] or "log")
    file = f"{CONF}/{name}"
    carry_out(ui, f"Cut {path} {OFTEN[often]}?", [Put(file, rule_text(path, often, keep, size), "644"), Run(f"logrotate -d {file} 2>&1 | tail -20", show=f"logrotate -d {file}   (only a test)")], f"{path} is cut {OFTEN[often]}. {keep} old ones are kept, packed.",
              ["The program goes on writing in the same file, so it needs no restart."])


def pick(ui, w, given=None, mine=False):
    rows = [r for r in rules(ui) if r["mine"] or not mine]
    names = list(dict.fromkeys(r["name"] for r in rows))
    name = w.pick("Which one", list(zip(names, lines_of([(n, " ".join(next(r for r in rows if r["name"] == n)["paths"])[:40]) for n in names]))), given=given, empty="There is none that was made in j++." if mine else "No log is cut by itself.")
    return next(r for r in rows if r["name"] == name)


@action("logrot.change")
@guided("Change how a log is cut", "Which one", "How often", "Keep", "Size")
def rot_change(ui, w, target=None, **said):
    r = pick(ui, w, target)
    often, keep, size = how_often(w, r["often"])
    text = read(ui, r["file"]) or ""

    def body(m):
        lines = [ln for ln in m.group(2).split("\n") if not re.match(r"\s*(?:daily|weekly|monthly|yearly|hourly|rotate\s|maxsize\b|size\b)", ln)]
        return f"{m.group(1)}{{\n    {often}\n    rotate {keep}" + (f"\n    maxsize {size}" if size else "") + "\n".join(["", *[ln for ln in lines if ln.strip()], ""]) + "}"
    fresh = re.sub(r"(?m)^([^\n#{}]*(?:\n[^\n#{}]+)*?\s*)\{([^}]*)\}", body, text)
    carry_out(ui, f"Change how {r['name']} is cut?", [Put(r["file"], fresh, "644"), Run(f"logrotate -d {r['file']} 2>&1 | tail -20", show=f"logrotate -d {r['file']}   (only a test)")], f"{r['name']} is cut {OFTEN[often]}. {keep} old ones are kept.",
              [] if r["mine"] else ["This file came with a program. At an update, Debian may ask which version to keep: yours."])


@action("logrot.now")
@guided("Cut a log now", "Which one")
def rot_now(ui, w, target=None, **said):
    r = pick(ui, w, target)
    carry_out(ui, f"Cut {' '.join(r['paths'])[:60]} now?", [Run(f"logrotate -f {r['file']} 2>&1", timeout=900)], "Done. The old part is next to it, with a number at the end.", undoable=False)


@action("logrot.remove")
@guided("No longer cut a log", "Which one")
def rot_remove(ui, w, target=None, **said):
    r = pick(ui, w, target, mine=True)
    carry_out(ui, f"No longer cut {r['paths'][0]}?", [Run(f"mv {r['file']} /etc/jpp/{r['name']}.off", undo=f"mv /etc/jpp/{r['name']}.off {r['file']}")], f"{r['paths'][0]} isn't cut any more. It can grow without an end.")


# ---------- limits of a service ----------

def limits(name):
    p = system.show_unit(name, "MemoryMax", "CPUQuotaPerSecUSec", "TasksMax", "MemoryCurrent")
    mem = "" if p.get("MemoryMax") in ("infinity", "", None) else str(round(int(p["MemoryMax"]) / 1e6))
    cpu = p.get("CPUQuotaPerSecUSec", "infinity")
    n = 0.0
    for a, b in re.findall(r"([\d.]+)(ms|us|min|s)", cpu):
        n += float(a) * {"us": 1e-6, "ms": 1e-3, "s": 1, "min": 60}[b]
    return mem, "" if cpu in ("infinity", "") else str(round(n * 100)), p.get("MemoryCurrent", "")


@action("services.limit")
@guided("Limits for a service", "Which service", "Memory", "Processor")
def service_limit(ui, w, target=None, **said):
    given = said.get("service") or target
    running = [ln.split()[0][:-8] for ln in system.run(["systemctl", "list-units", "--type=service", "--state=running", "--no-legend", "--plain"])[1].splitlines() if ln.strip()]
    name = given or w.pick("Which service", [n for n in running if not n.startswith(("user@", "systemd-", "getty", "serial-getty", "dbus"))])
    if not system.unit_exists(name):
        ui.say(f"There's no service called {name}.", bad=True)
        return
    mem, cpu, now = limits(name)
    cores = os.cpu_count() or 1
    uses = f" It uses {system.gigabytes(int(now))} now." if now.isdigit() else ""
    m = w.ask("Memory", f"The most memory it may take, in MB.{uses} Leave it empty for no limit:", mem, optional=True, blank="no limit", check=lambda t: None if not t or t.isdigit() and 10 <= int(t) <= 99999999 else "A number of at least 10, please.")
    c = w.ask("Processor", f"The most of the processor, in percent of one core (this server has {cores}, so {cores * 100} is everything). Empty for no limit:", cpu, optional=True, blank="no limit", check=lambda t: None if not t or t.rstrip("%").isdigit() and 1 <= int(t.rstrip("%")) <= cores * 100 else f"From 1 to {cores * 100}.").rstrip("%")
    if (m, c) == (mem, cpu):
        ui.say("Nothing to change.")
        return

    def line(memory, percent):
        return f"systemctl set-property {name}.service MemoryMax={memory + 'M' if memory else 'infinity'} CPUQuota={percent + '%' if percent else ''}"
    tight = [f"It uses more than that right now, so Linux stops it at once: {system.gigabytes(int(now))}."] if m and now.isdigit() and int(now) > int(m) * 1e6 else []
    carry_out(ui, f"Set the limits of {name}?", [Run(line(m, c), undo=line(mem, cpu))], f"{name} may take {m + ' MB of memory' if m else 'as much memory as it wants'} and {c + '% of one core' if c else 'the whole processor'}.",
              [f"Memory: {mem + ' MB' if mem else 'no limit'} becomes {m + ' MB' if m else 'no limit'}. Processor: {cpu + '%' if cpu else 'no limit'} becomes {c + '%' if c else 'no limit'}.", *tight, "It counts at once and stays after a restart. When it needs more memory than that, Linux stops it." if m else "It counts at once and stays after a restart."])


# ---------- a job when a file changes ----------

KINDS = [("PathChanged", "When it changes   (a file is written, or something comes into a folder)"), ("DirectoryNotEmpty", "When something is in a folder   (as long as there is something)"), ("PathExists", "When it appears")]


def watched(ui):
    """[(name, path, kind, command)]"""
    rows = []
    for f in sorted(glob.glob(f"{UNITS}/jpp-onfile-*.path")):
        text, name = read(ui, f) or "", os.path.basename(f)[11:-5]
        m = re.search(r"(?m)^(PathChanged|DirectoryNotEmpty|PathExists)=(.*)$", text)
        body = read(ui, f"{HOME}/onfile-{name}.sh") or ""
        rows.append((name, m.group(2) if m else "?", m.group(1) if m else "", " ".join(body.split("\n")[2:]).strip()[:60]))
    return rows


@action("onfile.add")
@guided("Run a job when a file changes", "File or folder", "When", "Command", "Name", "Runs as")
def onfile_add(ui, w, target=None, **said):
    path = w.path("File or folder", "Which file or folder is watched?", given=said.get("path") or target).rstrip("/") or "/"
    kinds = [k for k in KINDS if os.path.isdir(path) or k[0] != "DirectoryNotEmpty"]
    kind = w.pick("When", kinds)
    command = w.ask("Command", "Which command or script? \"$1\" in it stands for the file or folder:")
    guess = re.sub(r"[^a-zA-Z0-9_-]", "-", os.path.basename(path)).strip("-") or "file"
    name = w.ask("Name", "Name for the job:", guess if not os.path.exists(f"{UNITS}/jpp-onfile-{guess}.path") else "", check=lambda t: (None if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", t) else "Letters, digits, - and _ only.") or (f"There's already one called {t}." if os.path.exists(f"{UNITS}/jpp-onfile-{t}.path") else None))
    me = os.environ.get("SUDO_USER") or system.me()
    names = [me] + [p[0] for p in folk.people() if p[0] != me] + ["root"] * (me != "root")
    who = w.pick("Runs as", list(zip(names, [n + ("   (admin: may do everything)" if n == "root" else "   (you)" if n == me else "") for n in names])))
    unit, script = f"jpp-onfile-{name}", f"{HOME}/onfile-{name}.sh"
    esc = path.replace("%", "%%")
    service = f"# Made with j++.\n[Unit]\nDescription=Job {name}, when a file changes (j++)\nStartLimitIntervalSec=10\nStartLimitBurst=20\n\n[Service]\nType=oneshot\nUser={who}\nExecStart=/bin/bash {script} \"{esc}\"\n"
    watch = f"# Made with j++.\n[Unit]\nDescription=Watches {esc} for the job {name}\n\n[Path]\n{kind}={esc}\n\n[Install]\nWantedBy=multi-user.target\n"
    carry_out(ui, f"Run {name} {dict(KINDS)[kind].split('   ')[0].lower()}?", [Run(f"install -d -m 755 {HOME}"), Put(script, f"#!/bin/bash\n# The job {name}, made with j++.\n{command}\n", "640"), Run(f"chown root:$(id -gn {q(who)}) {script}"),
              Put(f"{UNITS}/{unit}.service", service, "644"), Put(f"{UNITS}/{unit}.path", watch, "644"), RELOAD, Run(f"systemctl enable -q --now {unit}.path", undo=f"systemctl disable -q --now {unit}.path")],
              f"{name} is ready. It runs {dict(KINDS)[kind].split('   ')[0].lower()}: {path}", [command] + (["The command must take the files away again, or it starts over and over."] if kind == "DirectoryNotEmpty" else []))


@action("onfile.list")
def onfile_list(ui, target=None):
    rows = watched(ui)
    words = {"PathChanged": "changes", "DirectoryNotEmpty": "has something in it", "PathExists": "appears"}
    full = []
    for name, path, kind, command in rows:
        p = system.show_unit(f"jpp-onfile-{name}", "Result", "ExecMainExitTimestamp")
        ran = " ".join(p.get("ExecMainExitTimestamp", "").split()[1:3])
        full.append((name, f"{path} {words.get(kind, '')}", command[:30], ("worked" if p.get("Result") == "success" else "FAILED") + f", {ran}" if ran else "never ran"))
    ui.page("Jobs that start when a file changes", table(full, ["Name", "When", "Does", "Last"], of=lambda r: Thing("onfile", r[0])) or "None yet. Type: run a job when a file changes")


@action("onfile.remove")
@guided("Remove a job that waits for a file", "Which job")
def onfile_remove(ui, w, target=None, **said):
    rows = watched(ui)
    name = w.pick("Which job", [(r[0], f"{r[0]}   {r[1]}") for r in rows], given=target, empty="There is no such job.")
    unit, keep = f"jpp-onfile-{name}", "/var/lib/jpp/units"
    files = [f"{UNITS}/{unit}.path", f"{UNITS}/{unit}.service", f"{HOME}/onfile-{name}.sh"]
    carry_out(ui, f"Remove {name}?", [Run(f"systemctl disable -q --now {unit}.path", undo=f"systemctl enable -q --now {unit}.path"), Run(f"install -d -m 755 {keep}"), *(Run(f"mv {q(f)} {keep}/", undo=f"mv {keep}/{os.path.basename(f)} {q(f)}") for f in files), RELOAD], f"{name} is removed.")
