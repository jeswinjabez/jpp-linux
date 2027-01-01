"""Small Linux systems next to this one (LXC): they feel like a server of their own, but share the kernel of this
one. So they start in a second and need little memory. For Windows or another kernel, see machines.py."""
import platform
import re

from . import system
from .steps import Run, action, carry_out, guided, is_name, lines_of, look, need, q, read, table
from .things import Thing

HOME = "/var/lib/lxc"
IMAGES = "https://images.linuxcontainers.org/meta/1.0/index-system"
NEWEST = "newest"               # these versions live for about a year only, so j++ asks which one there is
KINDS = {                       # name: (words, what lxc-create gets)
    "debian13": ("Debian 13", ["-t", "debian", "--", "-r", "trixie"]),
    "debian12": ("Debian 12", ["-t", "debian", "--", "-r", "bookworm"]),
    "ubuntu24": ("Ubuntu 24.04", ["-t", "download", "--", "-d", "ubuntu", "-r", "noble"]),
    "alpine": ("Alpine, very small", ["-t", "download", "--", "-d", "alpine", "-r", NEWEST]),
    "fedora": ("Fedora, the newest", ["-t", "download", "--", "-d", "fedora", "-r", NEWEST]),
    "rocky9": ("Rocky Linux 9", ["-t", "download", "--", "-d", "rockylinux", "-r", "9"]),
}


def ready(ui):
    return need(ui, "lxc lxc-templates debootstrap", "Small Linux systems need LXC, a program from Debian.", "lxc-create")


def systems(ui):
    """[{name, state, address, memory, auto}], sorted by name."""
    if not system.have("lxc-ls"):
        return []
    ok, out = look(ui, "lxc-ls", "-f", "-F", "NAME,STATE,AUTOSTART,IPV4,RAM", root=True)
    found = []
    for ln in out.splitlines()[1:] if ok else []:
        part = re.split(r"\s{1,}", ln.strip().replace(", ", ","))
        if len(part) >= 4:
            found.append({"name": part[0], "state": {"RUNNING": "running", "STOPPED": "off", "FROZEN": "paused"}.get(part[1], part[1].lower()), "auto": part[2] == "1",
                          "address": part[3].split(",")[0].strip("-"), "memory": part[4].strip("-") if len(part) > 4 else ""})
    return sorted(found, key=lambda s: s["name"])


def words_of(ui, name):
    """What runs in it, like "Debian 13"."""
    said = read(ui, f"{HOME}/{name}/rootfs/etc/os-release") or ""
    found = re.search(r'(?m)^PRETTY_NAME="?([^"\n]+)', said)
    return re.sub(r" GNU/Linux| \([\w ]+\)", "", found.group(1)) if found else ""


def thing(s):
    return Thing("lxc", s["name"], on=s["state"] == "running")


@action("lxc.list")
def show(ui, target=None):
    found = {s["name"]: s for s in systems(ui)}
    if not found:
        ui.say("There are no small Linux systems yet. Type: make a linux system")
        return
    ui.page("Linux systems", table([(s["name"], s["state"], words_of(ui, s["name"]), s["address"], s["memory"], "with the server" if s["auto"] else "") for s in found.values()],
                                   ["Name", "", "", "Address", "Memory", "Starts"], of=lambda r: thing(found[r[0]])))


def pick(ui, w, given=None, only=None, empty="There are no small Linux systems yet. Type: make a linux system"):
    rows = [s for s in systems(ui) if not only or (s["state"] == "off") == (only == "off")]
    chosen = w.pick("Which system", list(zip([s["name"] for s in rows], lines_of([(s["name"], s["state"], s["address"]) for s in rows]))), given=given, empty=empty)
    return next(s for s in rows if s["name"] == chosen)


def new_name(ui):
    names = {s["name"] for s in systems(ui)}
    return lambda t: is_name(t) or (f"There's a system {t} already." if t in names else None)


@action("lxc.new")
@guided("Make a Linux system", "Name", "What runs in it", "Start with the server")
def new(ui, w, target=None, **said):
    name = w.ask("Name", "A name for the new system, like test1.", check=new_name(ui), given=said.get("lxc") or target)
    kind = w.pick("What runs in it", [(k, words) for k, (words, _) in KINDS.items()])
    auto = w.yes("Start with the server", "Yes, start it when this server starts", "No")
    if not ready(ui):
        return
    ui.acted()
    words, how = KINDS[kind]
    if how[1] == "download":
        arch = "arm64" if platform.machine() == "aarch64" else "amd64"
        if how[-1] == NEWEST:
            version = newest(how[4], arch)
            if not version:
                ui.say(f"I couldn't ask which version of {words.split(',')[0]} is the newest. Is the internet reachable? Type: check my network", bad=True)
                return
            words, how = f"{words.split(',')[0]} {version}", [*how[:-1], version]
        how = [*how, "-a", arch]
    from . import router
    plan = [*router.beside(ui), Run("systemctl enable -q --now lxc-net", fine=True), *router.let_inside(ui, "lxcbr0"), Run(["lxc-create", "-n", name, *how], undo=f"lxc-destroy -f -n {q(name)}", timeout=3600, explain=no_download),
            Run(set_line(name, "lxc.start.auto", "1" if auto else "0")), Run(f"lxc-start -n {q(name)}", undo=f"lxc-stop -n {q(name)}", explain=lambda out: reason(ui, name))]
    ui.say(f"Getting {words} ready. This takes a few minutes the first time...")
    carry_out(ui, f"Make the Linux system {name}?", plan, f"{name} is on. To go inside, type: go inside linux system {name}", [f"It gets {words}, straight from the internet. This takes a few minutes."],
              undo_what=f"Delete {name}, with everything in it", log=f"Made the Linux system {name}")


@system.aside
def newest(system_name, arch):
    """The newest version of a system that the image server has now, or None."""
    import urllib.request
    try:
        with urllib.request.urlopen(IMAGES, timeout=10) as r:
            rows = [ln.split(";") for ln in r.read().decode(errors="replace").splitlines()]
    except (OSError, ValueError):
        return None
    there = [c[1] for c in rows if len(c) > 3 and c[0] == system_name and c[2] == arch and c[3] == "default" and re.fullmatch(r"\d+(\.\d+)*", c[1])]
    return max(there, key=lambda v: [int(n) for n in v.split(".")], default=None)


def no_download(out):
    if re.search(r"failed to (download|fetch)|Failed getting|Couldn't (find|download)|wget|Unable to fetch", out, re.I):
        return "The download didn't work. Is the internet reachable? Type: check my network"
    return None


def reason(ui, name):
    """Why it didn't start: the last lines of its own log."""
    ok, out = look(ui, "lxc-start", "-n", name, "--logpriority=ERROR", "-F", root=True, timeout=15)
    return next((ln.split(" - ")[-1] for ln in out.splitlines() if "ERROR" in ln), None)


def set_line(name, key, value):
    """Shell line that sets one setting of a system. An empty value takes it away."""
    path = q(f"{HOME}/{name}/config")
    return f"sed -i '/^{re.escape(key)} *=/d' {path}" + (f" && echo '{key} = {value}' >> {path}" if value else "")


def setting(ui, name, key):
    found = re.search(rf"(?m)^{re.escape(key)} *= *(.*)$", read(ui, f"{HOME}/{name}/config") or "")
    return found.group(1).strip() if found else ""


@action("lxc.start")
@guided("Start a Linux system", "Which system")
def start(ui, w, target=None, **said):
    given = said.get("lxc") or target
    s = pick(ui, w, given, None if given else "off", empty="Every system is running already.")
    if s["state"] == "running":
        ui.say(f"{s['name']} is running already.")
        return
    verb, back = ("lxc-unfreeze", "lxc-freeze") if s["state"] == "paused" else ("lxc-start", "lxc-stop")
    carry_out(ui, f"Start {s['name']}?", [Run(f"{verb} -n {q(s['name'])}", undo=f"{back} -n {q(s['name'])}", explain=lambda out: reason(ui, s["name"]))], f"{s['name']} is on. To go inside, type: go inside linux system {s['name']}")


@action("lxc.stop")
@guided("Stop a Linux system", "Which system")
def stop(ui, w, target=None, **said):
    given = said.get("lxc") or target
    s = pick(ui, w, given, None if given else "running", empty="No small Linux system is running.")
    if s["state"] == "off":
        ui.say(f"{s['name']} is off already.")
        return
    carry_out(ui, f"Stop {s['name']}?", [Run(f"lxc-stop -n {q(s['name'])} -t 30", undo=f"lxc-start -n {q(s['name'])}")], f"{s['name']} is off.")


@action("lxc.shell")
@guided("Go inside a Linux system", "Which system")
def inside(ui, w, target=None, **said):
    given = said.get("lxc") or target
    s = pick(ui, w, given, None if given else "running", empty="No small Linux system is running. Type: start a linux system")
    if s["state"] != "running":
        ui.say(f"{s['name']} is off. To turn it on, type: start linux system {s['name']}", bad=True)
        return
    ui.interactive(f"lxc-attach -n {q(s['name'])} --clear-env -v TERM=\"$TERM\" -v HOME=/root -- /bin/sh -c 'cd; if command -v bash >/dev/null; then exec bash -l; else exec sh -l; fi'", root=True, wait=False,
                   note=f"You are admin inside {s['name']} now. Type exit to come back to j++.\n")


@action("lxc.details")
@guided("Details of a Linux system", "Which system")
def details(ui, w, target=None, **said):
    s = pick(ui, w, said.get("lxc") or target)
    ui.ready()
    name = s["name"]
    ok, info = look(ui, "lxc-info", "-n", name, root=True)
    said_ = {k.strip(): v.strip() for k, v in (ln.split(":", 1) for ln in info.splitlines() if ":" in ln)}
    ok, size = look(ui, "du", "-s", "--block-size=1", f"{HOME}/{name}", root=True, timeout=60)
    rows = [("State", s["state"]), ("What runs in it", words_of(ui, name) or "?"), ("Address", s["address"] or ("not known yet" if s["state"] == "running" else "-")),
            ("Memory", said_.get("Memory use") or "-"), ("Most memory", setting(ui, name, "lxc.cgroup2.memory.max") or "no limit"),
            ("Room on the disk", system.gigabytes(int(size.split()[0])) if size.split() and size.split()[0].isdigit() else "?"),
            ("Starts with the server", "yes" if s["auto"] else "no"), ("Folder", f"{HOME}/{name}/rootfs")]
    ui.page(name, table(rows), things=thing(s))


@action("lxc.copy")
@guided("Copy a Linux system", "Which system", "New name")
def copy(ui, w, target=None, **said):
    s = pick(ui, w, said.get("lxc") or target)
    if s["state"] != "off":
        ui.say(f"{s['name']} is running. Copying works when it is off. Type: stop linux system {s['name']}", bad=True)
        return
    name = w.ask("New name", "A name for the copy.", check=new_name(ui), given=said.get("name"))
    carry_out(ui, f"Copy {s['name']} to {name}?", [Run(f"lxc-copy -n {q(s['name'])} -N {q(name)}", undo=f"lxc-destroy -f -n {q(name)}", timeout=3600)], f"{name} is ready. To turn it on, type: start linux system {name}",
              undo_what=f"Delete {name}, with everything in it")


@action("lxc.remove")
@guided("Delete a Linux system", "Which system")
def remove(ui, w, target=None, **said):
    s = pick(ui, w, said.get("lxc") or target)
    carry_out(ui, f"Delete the Linux system {s['name']}?", [Run(f"lxc-destroy -f -n {q(s['name'])}")], f"{s['name']} is deleted.", ["Everything in it is lost. This can't be undone."], level=2, name=s["name"])


@action("lxc.boot")
@guided("Start a Linux system with the server", "Which system")
def boot(ui, w, target=None, **said):
    s = pick(ui, w, said.get("lxc") or target)
    on = s["auto"]
    carry_out(ui, f"{'Stop starting' if on else 'Start'} {s['name']} with the server?", [Run(set_line(s["name"], "lxc.start.auto", "0" if on else "1"), undo=set_line(s["name"], "lxc.start.auto", "1" if on else "0"))],
              f"{s['name']} {'stays off' if on else 'starts'} when this server starts.")


@action("lxc.limit")
@guided("Most memory a Linux system may use", "Which system", "Most memory")
def limit(ui, w, target=None, **said):
    s = pick(ui, w, said.get("lxc") or target)
    name, key = s["name"], "lxc.cgroup2.memory.max"
    old = setting(ui, name, key)
    most = w.ask("Most memory", f"How much memory may {name} use? Like 512M or 2G." + (f" It is {old} now." if old else " There is no limit now."), optional=True, blank="no limit",
                 check=lambda t: None if re.fullmatch(r"[1-9]\d*[MG]", t.upper()) else "Type a size like 512M or 2G, or leave it empty for no limit.").upper()
    plan = [Run(set_line(name, key, most), undo=set_line(name, key, old))]
    if s["state"] == "running":
        plan.append(Run(f"lxc-cgroup -n {q(name)} memory.max {most or 'max'}", undo=f"lxc-cgroup -n {q(name)} memory.max {old or 'max'}", fine=True))
    carry_out(ui, f"Change the memory of {name}?", plan, f"{name} may use {'at most ' + most if most else 'as much memory as it wants'}.")
