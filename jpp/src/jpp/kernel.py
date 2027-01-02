"""The system itself: the next version of Debian, kernels, their settings and modules, graphics drivers and the keyboard."""
import glob
import os
import re
import shutil
import urllib.request

from . import system
from .steps import Put, Run, action, carry_out, guided, look, need, q, read, table
from .things import Thing

SYSCTL = "/etc/sysctl.d/90-jpp.conf"
LOAD = "/etc/modules-load.d/jpp.conf"
BLOCK = "/etc/modprobe.d/jpp-block.conf"

# ---------- kernels ----------


def kernels():
    """[(version, package, running, starts next)] of the kernels that are installed, the newest first."""
    out = system.run(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}|${Package}|${Version}\n", "linux-image-[0-9]*"])[1]
    now, rows = os.uname().release, []
    for ln in out.splitlines():
        c = ln.split("|")
        if len(c) == 3 and c[0].startswith("ii"):
            rows.append([c[1].removeprefix("linux-image-").removesuffix("-unsigned"), c[1], c[2]])
    rows.sort(key=lambda r: [int(x) for x in re.findall(r"\d+", r[0] + " " + r[2])], reverse=True)
    chosen = saved()
    return [(v, p, v == now, v == chosen if chosen else n == 0) for n, (v, p, _) in enumerate(rows)]


def saved():
    """The kernel that somebody chose in j++, or ""."""
    try:
        with open("/etc/default/grub.d/jpp-kernel.cfg") as f:
            m = re.search(r"(?m)^# Written by j\+\+: kernel (\S+)", f.read())
        return m.group(1) if m else ""
    except OSError:
        return ""


@action("kernel.list")
def kernel_list(ui, target=None):
    rows = kernels()
    now = os.uname().release
    text = table([(v, "running now" if r else "", "starts next time" if n else "") for v, p, r, n in rows], ["Kernel", "", ""], of=[Thing("kernel", v, running=r, next=n) for v, p, r, n in rows])
    ui.page("Kernels", (text or "No kernel of Debian is installed here. That is normal in a container.") + ("" if any(r[2] for r in rows) else f"\n\nRunning now: {now}, which isn't one of these."))


KINDS = [("linux-image-{a}", "The normal one of Debian"), ("linux-image-cloud-{a}", "For virtual machines, small   (no drivers for real hardware)"), ("linux-image-rt-{a}", "For exact timing (real time), like sound or machines")]


@action("kernel.add")
@guided("Install another kernel", "Which kernel")
def kernel_add(ui, w, target=None, **said):
    arch = system.run(["dpkg", "--print-architecture"])[1].strip()
    rows = [(k.format(a=arch), t) for k, t in KINDS]
    have = {p for p, _ in rows if system.run(["dpkg-query", "-W", "-f", "${db:Status-Abbrev}", p])[1].startswith("ii")}
    codename = release()[1]
    ok, out = look(ui, "apt-cache", "policy", f"linux-image-{arch}")
    if f"{codename}-backports" in out:
        rows.append((f"-t {codename}-backports linux-image-{arch}", "The newest one, from backports"))
    which = w.pick("Which kernel", [(p, t + ("   (installed)" if p in have else "")) for p, t in rows])
    if which in have:
        ui.say("That one is installed already. To start with it: choose the kernel")
        return
    carry_out(ui, "Install this kernel?", [Run(f"DEBIAN_FRONTEND=noninteractive apt-get install -y {which}", timeout=1800, undo=f"apt-get purge -y {which.split()[-1]}" if "-t " not in which else None)], "It is installed. The next start uses the newest one. To choose: choose the kernel",
              ["The one you have now stays, so you can go back."])


@action("kernel.choose")
@guided("Choose the kernel", "Which kernel")
def kernel_choose(ui, w, target=None, **said):
    if not system.have("update-grub"):
        ui.say("This system doesn't start with GRUB, so there's nothing to choose here.", bad=True)
        return
    rows = kernels()
    if len(rows) < 2 and not saved():
        ui.say("There is only one kernel. To get another one, type: install another kernel")
        return
    v = w.pick("Which kernel", [("newest", "Always the newest one")] * bool(saved()) + [(v, f"{v}{'   running now' if r else ''}{'   starts next time' if n else ''}") for v, p, r, n in rows], given=target)
    file = "/etc/default/grub.d/jpp-kernel.cfg"
    if v == "newest":
        plan = [Run(f"mv {file} /etc/jpp/jpp-kernel.off", undo=f"mv /etc/jpp/jpp-kernel.off {file}")]
    else:
        ok, out = look(ui, "grep", "-oE", "'gnulinux-[^']+'", "/boot/grub/grub.cfg", root=True)
        ids = out.replace("'", "").split() if ok else []
        entry = next((i for i in ids if i.startswith(f"gnulinux-{v}-advanced")), None)
        top = next((i for i in ids if i.startswith("gnulinux-advanced")), None)
        if not entry or not top:
            ui.say(f"{v} isn't in the start menu yet. Type: repair packages", bad=True)
            return
        plan = [Run("install -d /etc/jpp"), Put(file, f"# Written by j++: kernel {v}\nGRUB_DEFAULT=\"{top}>{entry}\"\n", "644")]
    carry_out(ui, "Start with this kernel?" if v != "newest" else "Always start with the newest kernel?", plan + [Run("update-grub 2>&1", undo="update-grub 2>&1", timeout=300)], f"The next start uses {v if v != 'newest' else 'the newest kernel'}. Type: restart the server",
              ["Newer kernels bring fixes for security holes. This one is kept until you choose again."] if v != "newest" and v != rows[0][0] else [])


@action("kernel.remove")
@guided("Remove an old kernel", "Which kernel")
def kernel_remove(ui, w, target=None, **said):
    rows = kernels()
    free = [r for r in rows if not r[2] and not r[3]]
    v = w.pick("Which kernel", [("old", "All that aren't used, except one spare")] * (len(free) > 1) + [(r[0], r[0]) for r in free], given=target, empty="There is no kernel to remove. The one that runs, and the one for the next start, stay.")
    gone = free[1:] if v == "old" else [next(r for r in free if r[0] == v)]
    names = " ".join(r[1] for r in gone)
    carry_out(ui, f"Remove {system.many(len(gone), 'kernel')}?", [Run(f"DEBIAN_FRONTEND=noninteractive apt-get purge -y {names}", timeout=900, undo=f"DEBIAN_FRONTEND=noninteractive apt-get install -y {names}")], "Removed. There is more room in /boot now.",
              [", ".join(r[0] for r in gone)] + (["Then there is no older kernel left, for when the newest one doesn't work."] if len(rows) - len(gone) == 1 else []))


# ---------- settings and modules ----------

COMMON = [("vm.swappiness", "How early memory goes to swap: 0 late, 100 early", "10"), ("net.core.somaxconn", "How many connections may wait at a busy server", "4096"), ("fs.file-max", "How many files can be open at once", "2097152"),
          ("fs.inotify.max_user_watches", "How many files a program may watch", "524288"), ("net.ipv4.ip_forward", "Pass traffic on between networks: 1 yes, 0 no", "1"), ("vm.max_map_count", "Pieces of memory of one program (Elasticsearch wants more)", "262144"),
          ("vm.overcommit_memory", "Promise more memory than there is (Redis wants 1)", "1"), ("net.ipv4.tcp_congestion_control", "How sending speeds up: cubic or bbr", "bbr"), ("kernel.panic", "Restart by itself after a crash, after so many seconds", "10")]


def own_settings(ui):
    return dict(re.findall(r"(?m)^([\w./-]+)\s*=\s*(.*)$", read(ui, SYSCTL) or ""))


@action("kernel.settings")
def settings(ui, target=None):
    mine = own_settings(ui)
    now = {k: system.run(["sysctl", "-n", k], plain=True)[1].strip() for k in [c[0] for c in COMMON] + list(mine)}
    text = ""
    if mine:
        text = "## Set in j++\n\n" + table([(k, v, "" if " ".join(now[k].split()) == " ".join(v.split()) else f"NOW {now[k]}") for k, v in mine.items()], ["Setting", "Value", ""], of=lambda r: Thing("tunable", r[0], own=True)) + "\n\n"
    ui.page("Settings of the kernel", text + "## Often changed\n\n" + table([(k, now[k], t) for k, t, _ in COMMON if k not in mine], ["Setting", "Now", ""], of=lambda r: Thing("tunable", r[0], own=False)) + "\n\nThere are about 1000 more. All of them: sysctl -a")


@action("kernel.set")
@guided("Change a setting of the kernel", "Which setting", "Value")
def set_one(ui, w, target=None, **said):
    typed = " ".join(getattr(ui, "whole", "").lower().replace("_", " ").split())
    given = next((x for x in getattr(ui, "whole", "").split() if re.fullmatch(r"[a-z]\w+(\.[\w-]+)+", x)), None) or (target if target and "." in target else None)
    given = given or next((k for k, _, _ in COMMON if k.split(".")[-1].replace("_", " ") in typed), None)          # "set swappiness to 1"
    new = re.search(r"\b(?:to|=) ?([\w.:/-]+)$", typed)
    mine = own_settings(ui)
    key = given or w.pick("Which setting", [(k, f"{k}   {t}") for k, t, _ in COMMON] + [("other", "Another one")])
    if key == "other":
        key = w.ask("Name of it", "Its name, like net.ipv4.tcp_syncookies:", check=known)
    elif known(key):
        ui.say(known(key), bad=True)
        return
    old = " ".join(system.run(["sysctl", "-n", key], plain=True)[1].split())
    tip = next((v for k, _, v in COMMON if k == key), "")
    value = w.ask("Value", f"It is {old} now{f'. Often used: {tip}' if tip and tip != old else ''}. The new value:", given=new.group(1) if new and given else None, check=lambda t: None if re.fullmatch(r"[\w .:/-]{1,200}", t) else "Letters, digits, spaces and . : / - only.")
    fresh = {**mine, key: value}
    text = "# Written by j++: settings of the kernel.\n" + "".join(f"{k} = {v}\n" for k, v in fresh.items())
    plan = [Run("modprobe tcp_bbr", fine=True)] if value == "bbr" else []
    plan += [Run(f"sysctl -w {q(f'{key}={value}')}", undo=f"sysctl -w {q(f'{key}={old}')}", explain=lambda out: f"The kernel doesn't take {value} for {key}." if "Invalid argument" in out else None), Put(SYSCTL, text, "644")]
    if value == "bbr":
        plan.append(Run("echo tcp_bbr > /etc/modules-load.d/jpp-bbr.conf", undo="rm -f /etc/modules-load.d/jpp-bbr.conf"))
    carry_out(ui, f"Set {key} to {value}?", plan, f"{key} is {value} now, also after a restart.", [f"Before, it was {old}."])


def known(key):
    return None if re.fullmatch(r"[\w./-]+", key) and system.run(["sysctl", "-n", key], plain=True)[0] == 0 else f"The kernel has no setting called {key}."


@action("kernel.unset")
@guided("Take a kernel setting back", "Which setting")
def unset(ui, w, target=None, **said):
    mine = own_settings(ui)
    key = w.pick("Which setting", [(k, f"{k}   {v}") for k, v in mine.items()], given=target, empty="Nothing was set in j++.")
    left = {k: v for k, v in mine.items() if k != key}
    normal = system.run(["sh", "-c", f"cat /etc/sysctl.conf /etc/sysctl.d/*.conf /usr/lib/sysctl.d/*.conf 2>/dev/null | grep -v jpp | sed -n 's/^ *{re.escape(key)} *= *//p' | tail -1"])[1].strip()
    plan = [Put(SYSCTL, "# Written by j++: settings of the kernel.\n" + "".join(f"{k} = {v}\n" for k, v in left.items()), "644")] + ([Run(f"sysctl -w {q(f'{key}={normal}')}", undo=f"sysctl -w {q(f'{key}={mine[key]}')}")] if normal else [])
    carry_out(ui, f"Take {key} back?", plan, f"j++ no longer sets {key}." + ("" if normal else " The kernel's own value counts after the next restart."))


def loaded():
    code, out = system.run(["cat", "/proc/modules"])
    return [] if code else [ln.split() for ln in out.splitlines() if ln.strip()]            # a kernel without modules has no such list


def extra(ui):
    """(modules that are always loaded, modules that never are), as set in j++."""
    return [x for x in (read(ui, LOAD) or "").split("\n") if x and not x.startswith("#")], re.findall(r"(?m)^blacklist (\S+)", read(ui, BLOCK) or "")


@action("modules.list")
def modules(ui, target=None):
    always, never = extra(ui)
    rows = [(m[0], system.gigabytes(int(m[1])), f"used by {m[3].strip(',')}"[:40] if m[3] != "-" else "in use" if m[2] != "0" else "", "always loaded" if m[0] in always else "") for m in loaded()]
    top = "Never loaded: " + ", ".join(never) + "\n\n" if never else ""
    if not rows:
        top += "This kernel has nothing that it loads: all its drivers are built in.\n"
    ui.page("Drivers and modules of the kernel", top + table(rows, ["Module", "Size", "", ""], of=lambda r: Thing("module", r[0], busy=bool(r[2]))))


def is_module(name):
    return None if re.fullmatch(r"[\w-]+", name) and system.run(["modinfo", "-F", "filename", name], plain=True)[0] == 0 else f"This kernel has no module {name}."


@action("modules.load")
@guided("Load a module", "Which module", "How long")
def load(ui, w, target=None, **said):
    name = w.ask("Which module", "Name of the module, like br_netfilter:", given=target, check=is_module)
    always = w.pick("How long", [(True, "Now, and at every start"), (False, "Only now")])
    here = [m[0] for m in loaded()]
    plan = [Run(f"modprobe {name}", undo=None if name.replace("-", "_") in here else f"modprobe -r {name}")]
    old, never = extra(ui)
    if name in never:
        ui.say(f"{name} is on the list of modules that never load. Take it off first: never load a module", bad=True)
        return
    if always and name not in old:
        plan.append(Put(LOAD, "# Written by j++: loaded at every start.\n" + "\n".join(old + [name]) + "\n", "644"))
    carry_out(ui, f"Load {name}?", plan, f"{name} is loaded{', also at every start' if always else ''}.", [system.run(["modinfo", "-F", "description", name], plain=True)[1].strip().split("\n")[0]])


@action("modules.unload")
@guided("Unload a module", "Which module")
def unload(ui, w, target=None, **said):
    free = [m[0] for m in loaded() if m[2] == "0"]
    name = w.pick("Which module", free, given=target, empty="Every module is in use.")
    old, _ = extra(ui)
    plan = [Run(f"modprobe -r {name}", undo=f"modprobe {name}")] + ([Put(LOAD, "# Written by j++: loaded at every start.\n" + "\n".join(x for x in old if x != name) + "\n", "644")] if name in old else [])
    carry_out(ui, f"Unload {name}?", plan, f"{name} isn't loaded any more.", [system.run(["modinfo", "-F", "description", name], plain=True)[1].strip().split("\n")[0], "What needs it stops working. The kernel can load it again by itself. To forbid that: never load a module"])


@action("modules.block")
@guided("Never load a module", "Which module")
def block(ui, w, target=None, **said):
    _, never = extra(ui)
    name = w.ask("Which module", "Name of the module. One that is on the list already is taken off:", given=target, check=lambda t: None if t in never else is_module(t))
    left = [x for x in never if x != name] if name in never else never + [name]
    text = "# Written by j++: these modules never load.\n" + "".join(f"blacklist {x}\ninstall {x} /bin/false\n" for x in left)
    carry_out(ui, f"{'Allow' if name in never else 'Never load'} {name}?", [Put(BLOCK, text, "644"), Run("update-initramfs -u >/dev/null 2>&1", fine=True, show="update-initramfs -u", timeout=900, undo="update-initramfs -u >/dev/null 2>&1")],
              f"{name} {'may load again' if name in never else 'never loads. If it is loaded now, it goes at the next restart'}.", [] if name in never else ["Hardware that needs it no longer works. Be careful with drivers for disks and network cards."])


# ---------- a new version of Debian ----------

def release():
    """(number, codename) of this Debian."""
    t = dict(re.findall(r'(?m)^(\w+)="?([^"\n]*)', open("/etc/os-release").read()))
    return int(re.match(r"\d+", t.get("VERSION_ID", "0") or "0").group()), t.get("VERSION_CODENAME", "")


def mirror(ui):
    """The address that Debian's packages come from."""
    text = "\n".join(read(ui, f) or "" for f in ["/etc/apt/sources.list", *sorted(glob.glob("/etc/apt/sources.list.d/*"))])
    m = re.search(r"https?://\S+/debian/?(?=\s)", text)
    return (m.group().rstrip("/") if m else "http://deb.debian.org/debian")


@system.aside
def stable(base):
    """(number, codename) of the version that Debian calls stable now."""
    with urllib.request.urlopen(f"{base}/dists/stable/Release", timeout=20) as f:
        t = f.read(3000).decode("utf-8", "replace")
    return int(re.search(r"(?m)^Version: (\d+)", t).group(1)), re.search(r"(?m)^Codename: (\S+)", t).group(1)


NAMES = {11: "bullseye", 12: "bookworm", 13: "trixie", 14: "forky", 15: "duke"}


@action("debian.upgrade")
@guided("Move to a new Debian version")
def upgrade(ui, w, target=None, **said):
    now, name = release()
    ui.say("Asking Debian for its newest version…")
    try:
        top, _ = stable(mirror(ui))
    except (OSError, AttributeError, ValueError) as e:
        ui.fail("Debian's server doesn't answer", str(e))
        return
    if now >= top:
        ui.say(f"This is Debian {now} ({name}), the newest stable version. Its updates come by themselves, or type: install updates")
        return
    to, code = now + 1, NAMES.get(now + 1, "")                  # one version after the other, never two at once
    if not code or not name:
        ui.say(f"I don't know the way from Debian {now} to {now + 1} yet. A newer j++ may know it", bad=True)
        return
    files = [f for f in ["/etc/apt/sources.list", *sorted(glob.glob("/etc/apt/sources.list.d/*"))] if f.endswith((".list", ".sources")) and re.search(rf"\b{name}\b", read(ui, f) or "")]
    mine = [f for f in files if re.search(r"debian\.org|/debian(?:-security)?/?\s", read(ui, f) or "")]
    others = [f for f in files if f not in mine]
    waiting = system.run(["sh", "-c", "apt-get -s dist-upgrade 2>/dev/null | grep -c ^Inst"])[1].strip()
    held = system.run(["apt-mark", "showhold"])[1].split()
    room = shutil.disk_usage("/").free / 1e9
    broken = system.run(["dpkg", "--audit"])[1].strip()
    stop = ([f"{waiting} updates are waiting. Install them first: install updates"] if waiting not in ("", "0") else []) + ([f"There is only {room:.1f} GB free. It needs about 5. Type: make room on the disk"] if room < 5 else []) + (["Some packages are half installed. Type: repair packages"] if broken else [])
    if stop or not mine:
        ui.page(f"Not ready for Debian {to} yet", "\n".join("- " + s for s in stop or ["I can't find where Debian's packages come from in /etc/apt."]))
        return
    lines = [f"From Debian {now} ({name}) to Debian {to} ({code}). It takes 10 to 60 minutes, and services stop for a while.", "There is no undo. Make a backup of the whole server first, or a snapshot of the virtual machine.",
             "Where you changed a settings file yourself, your version stays."] + ([f"These sources aren't from Debian and are turned off: {', '.join(os.path.basename(f) for f in others)}"] if others else []) + ([f"These packages are held back: {' '.join(held)}. That can stop it."] if held else []) + ["Afterwards, restart the server."]
    plan = [Run(f"cp -p {q(f)} {q(f)}.{name}.save", undo=f"rm -f {q(f)}.{name}.save") for f in mine] + [Run(f"sed -i 's/\\b{name}\\b/{code}/g' {q(f)}", undo=f"cp -p {q(f)}.{name}.save {q(f)}") for f in mine] + [Run(f"mv {q(f)} {q(f)}.disabled", undo=f"mv {q(f)}.disabled {q(f)}") for f in others]
    plan += [Run("apt-get update", undo="apt-get update", timeout=900)]
    if not carry_out(ui, f"Move to Debian {to}?", plan, "The new packages are known. Now the move itself starts.", lines, level=2, name=code, undoable=False):
        return
    how = "DEBIAN_FRONTEND=noninteractive APT_LISTCHANGES_FRONTEND=none NEEDRESTART_MODE=a apt-get -y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold"
    line = f"{how} upgrade --without-new-pkgs && {how} full-upgrade && {how} autoremove"
    unit = "jpp-new-debian"
    code_, out = ui.capture(["systemd-run", f"--unit={unit}", "--collect", "-p", "KillMode=process", "sh", "-c", f"({line}) > /var/log/jpp-new-debian.log 2>&1; echo \"ended $?\" >> /var/log/jpp-new-debian.log"], root=True)      # on its own, so a lost connection doesn't stop it halfway
    if code_ != 0:
        ui.interactive(f"sh -c {q(line)}", root=True)
    else:
        ui.interactive("sh -c 'echo \"This goes on by itself, also when the connection breaks. Ctrl+C only stops looking.\"; tail -n +1 -f --pid=$(systemctl show -P MainPID jpp-new-debian) /var/log/jpp-new-debian.log'", root=True)
    after, _ = release()
    log = system.run(["tail", "-n", "15", "/var/log/jpp-new-debian.log"])[1]
    if after == to and ("ended 0" in log or code_ != 0):
        ui.say(f"This is Debian {to} now. Restart the server to finish: restart the server")
    elif system.is_active(unit) == "active":
        ui.say("It still goes on by itself. To see how far it is: tail -f /var/log/jpp-new-debian.log")
    else:
        ui.fail(f"The move to Debian {to} isn't complete. Type: repair packages, and then try again", log)


# ---------- graphics ----------

def cards():
    out = system.run(["lspci", "-nnk"])[1] if system.have("lspci") else ""
    return [(m.group(2).strip(), m.group(1), (re.search(r"Kernel driver in use: (\S+)", m.group(0)) or re.match(r"()", "")).group(1) or "none") for m in re.finditer(r"(?m)^\S+ (?:VGA compatible|3D|Display) controller \[\w+\]: ((.*?)(?: \[[\w:]+\])?(?: \(rev \w+\))?)\n(?:\s+.*\n?)*", out)]


@action("gpu.show")
def gpu_show(ui, target=None):
    if not need(ui, "pciutils", "pciutils lists the cards in the server.", "lspci", lean=True):
        return
    rows = cards()
    text = table([(n, f"driver: {d}") for n, _, d in rows], ["Card", ""]) or "There is no graphics card here. That is normal for a server."
    if system.have("nvidia-smi"):
        ok, out = look(ui, "nvidia-smi", "--query-gpu=name,driver_version,temperature.gpu,memory.used,memory.total,utilization.gpu", "--format=csv,noheader")
        text += f"\n\n## NVIDIA\n\n{out}"
    ui.page("Graphics cards", text)


@action("gpu.install")
@guided("Install a graphics driver", "Which")
def gpu_install(ui, w, target=None, **said):
    if not need(ui, "pciutils", "pciutils lists the cards in the server.", "lspci", lean=True):
        return
    names = " ".join(n for n, _, _ in cards())
    kind = "nvidia" if "NVIDIA" in names else "amd" if re.search(r"AMD|ATI", names) else "intel" if "Intel" in names else ""
    if not kind:
        ui.say("There is no card of NVIDIA, AMD or Intel here, so no driver is needed.")
        return
    packages, words = {"nvidia": ("nvidia-driver firmware-misc-nonfree", "The driver of NVIDIA itself. The free one of Linux stops then, and the server needs a restart."), "amd": ("firmware-amd-graphics mesa-vulkan-drivers mesa-va-drivers", "The driver is part of Linux. This adds the files it loads into the card."),
                       "intel": ("firmware-intel-graphics intel-media-va-driver-non-free", "The driver is part of Linux. This adds the files it loads into the card, and faster video.")}[kind]
    text = "\n".join(read(ui, f) or "" for f in ["/etc/apt/sources.list", *sorted(glob.glob("/etc/apt/sources.list.d/*"))])
    plan = []
    if not re.search(r"\bnon-free(?!-)\b", text):
        now, code = release()
        plan = [Put("/etc/apt/sources.list.d/jpp-nonfree.sources", f"# Written by j++, for the graphics driver.\nTypes: deb\nURIs: {mirror(ui)}\nSuites: {code} {code}-updates\nComponents: contrib non-free non-free-firmware\nSigned-By: /usr/share/keyrings/debian-archive-keyring.gpg\n", "644"), Run("apt-get update", undo="apt-get update", timeout=600)]
        words += " It is in a part of Debian that isn't free software (non-free), which is turned on for it."
    head = f"linux-headers-{system.run(['dpkg', '--print-architecture'])[1].strip()} " if kind == "nvidia" else ""
    carry_out(ui, f"Install the driver for {kind.upper() if kind == 'amd' else kind.capitalize() if kind == 'intel' else 'NVIDIA'}?", plan + [Run(f"DEBIAN_FRONTEND=noninteractive apt-get install -y {head}{packages}", timeout=3600, undo=f"DEBIAN_FRONTEND=noninteractive apt-get purge -y {packages}")],
              "The driver is installed. Restart the server to use it.", [words])


# ---------- keyboard ----------

BOARDS = [("us", "American"), ("gb", "British"), ("de", "German"), ("at", "Austrian"), ("ch", "Swiss"), ("fr", "French"), ("be", "Belgian"), ("es", "Spanish"), ("latam", "Latin American"), ("it", "Italian"), ("pt", "Portuguese"), ("br", "Brazilian"), ("nl", "Dutch"), ("dk", "Danish"),
          ("no", "Norwegian"), ("se", "Swedish"), ("fi", "Finnish"), ("pl", "Polish"), ("cz", "Czech"), ("sk", "Slovak"), ("hu", "Hungarian"), ("ro", "Romanian"), ("tr", "Turkish"), ("gr", "Greek"), ("ru", "Russian"), ("ua", "Ukrainian"), ("in", "Indian"), ("jp", "Japanese"), ("kr", "Korean"), ("il", "Hebrew"), ("ara", "Arabic")]


@action("sys.keyboard")
@guided("Keyboard layout", "Which keyboard")
def keyboard(ui, w, target=None, **said):
    old = read(ui, "/etc/default/keyboard") or 'XKBMODEL="pc105"\nXKBLAYOUT="us"\nXKBVARIANT=""\nXKBOPTIONS=""\nBACKSPACE="guess"\n'
    now = (re.search(r'(?m)^XKBLAYOUT="?([\w,]*)', old) or re.match(r"()", "")).group(1)
    words = getattr(ui, "typed", "").lower()
    code = w.pick("Which keyboard", [(k, n + ("   (now)" if k == now else "")) for k, n in BOARDS] + [("other", "Another one")], given=next((k for k, n in BOARDS if re.search(rf"\b{n.lower()}\b", words)), None))
    if code == "other":
        code = w.ask("Letters of it", "Its short name, like ca or us:", check=lambda t: None if re.fullmatch(r"[a-z]{2,6}", t) else "Two to six letters.")
    if not need(ui, "console-setup", "console-setup sets the keyboard at the screen of the server.", "setupcon", lean=True):
        return
    old = read(ui, "/etc/default/keyboard") or old
    text = re.sub(r'(?m)^XKBLAYOUT=.*$', f'XKBLAYOUT="{code}"', old)
    text = re.sub(r'(?m)^XKBVARIANT=.*$', 'XKBVARIANT=""', text)
    carry_out(ui, f"Use the {dict(BOARDS).get(code, code)} keyboard?", [Put("/etc/default/keyboard", text, "644"), Run("setupcon -k --force 2>/dev/null; setupcon --save-only 2>/dev/null; true", undo="setupcon -k --force 2>/dev/null; setupcon --save-only 2>/dev/null; true", show="setupcon"), Run("update-initramfs -u >/dev/null 2>&1", fine=True, show="update-initramfs -u", timeout=900)],
              "The keyboard is set.", ["This is for the keyboard at the server itself. In PuTTY, your own computer decides."])

