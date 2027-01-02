"""Virtual machines: whole computers inside this server, with libvirt and QEMU.

Everything goes through virsh and virt-install, so other programs that use libvirt see the same machines.
"""
import glob
import os
import platform
import re
import shutil

from . import folders, history, places, servers, system
from .steps import Run, action, carry_out, guided, is_name, is_number, is_person, is_url, lines_of, look, need, q, table
from .things import Thing

ROOM = "/var/lib/libvirt/images"            # disks and installation discs
VIRSH = "virsh -c qemu:///system"
STATES = {"1": "running", "2": "running", "3": "paused", "4": "stopping", "5": "off", "6": "crashed", "7": "asleep"}
CLOUD = "https://cloud.debian.org/images/cloud/trixie/latest"


def arm():
    return platform.machine() in ("aarch64", "arm64")


def packages():
    return "virtinst libvirt-daemon-system libvirt-clients " + ("qemu-system-arm qemu-efi-aarch64" if arm() else "qemu-system-x86 ovmf") + " qemu-utils"


def ready(ui):
    """Is there what runs virtual machines? Offers to install it."""
    return need(ui, packages(), "Virtual machines need a few programs from Debian (libvirt and QEMU). They are about 200 MB.", "virt-install", lean=True)


def virsh(ui, *args, timeout=30):
    ok, out = look(ui, "virsh", "-c", "qemu:///system", *args, root=True, timeout=timeout)
    return out.strip("\n") if ok else ""


def machines(ui):
    """[{name, state, memory (MB), cpus, disks: [(name in the machine, file)], auto}], sorted by name."""
    if not system.have("virsh"):
        return []
    found = []
    for part in re.split(r"(?m)^Domain: ", virsh(ui, "domstats", "--state", "--balloon", "--vcpu", "--block"))[1:]:
        name = part.splitlines()[0].strip("'")
        said = dict(ln.strip().split("=", 1) for ln in part.splitlines()[1:] if "=" in ln)
        found.append({"name": name, "state": STATES.get(said.get("state.state"), "unknown"), "memory": int(said.get("balloon.maximum") or 0) // 1024,
                      "cpus": int(said.get("vcpu.current") or said.get("vcpu.maximum") or 1),
                      "disks": [(said.get(f"block.{n}.name", ""), said[f"block.{n}.path"]) for n in range(int(said.get("block.count") or 0)) if f"block.{n}.path" in said]})
    auto = virsh(ui, "list", "--all", "--autostart", "--name").split()
    return sorted((dict(m, auto=m["name"] in auto) for m in found), key=lambda m: m["name"])


def in_mb(mb):
    return f"{mb / 1024:.3g} GB" if mb >= 1024 else f"{mb} MB"


def addresses(ui, name):
    """The addresses of a machine that is on: from the list of addresses given out, or from who was seen in the network."""
    found = re.findall(r"(?:ipv4|ipv6)\s+([\da-fA-F.:]+)/\d+", virsh(ui, "domifaddr", name) or "")
    if not found:
        found = re.findall(r"(?:ipv4)\s+([\d.]+)/\d+", virsh(ui, "domifaddr", name, "--source", "arp") or "")
    return found


def thing(m):
    return Thing("vm", m["name"], on=m["state"] == "running", state=m["state"])


@action("vm.list")
def show(ui, target=None):
    rows = [(m["name"], m["state"], in_mb(m["memory"]), system.many(m["cpus"], "processor"), " ".join(addresses(ui, m["name"])[:1]) if m["state"] == "running" else "",
             "with the server" if m["auto"] else "") for m in machines(ui)]
    if not rows:
        ui.say("There are no virtual machines yet. Type: new virtual machine")
        return
    states = {m["name"]: m for m in machines(ui)}
    ui.page("Virtual machines", table(rows, ["Name", "", "Memory", "", "Address", "Starts"], of=lambda r: thing(states[r[0]])))


def pick(ui, w, given=None, only=None, name="Which virtual machine", empty="There are no virtual machines yet. Type: new virtual machine"):
    """One machine. only: "running" or "off"."""
    rows = [m for m in machines(ui) if not only or (m["state"] == "off") == (only == "off")]
    chosen = w.pick(name, list(zip([m["name"] for m in rows], lines_of([(m["name"], m["state"], in_mb(m["memory"])) for m in rows]))), given=given, empty=empty)
    return next(m for m in rows if m["name"] == chosen)


def by_name(ui, name):
    return next((m for m in machines(ui) if m["name"] == name), None)


# ---------- can this server do it? ----------

def kvm():
    return os.path.exists("/dev/kvm")


def free_memory():
    """MB of memory that programs can still get."""
    try:
        with open("/proc/meminfo") as f:
            return int(re.search(r"MemAvailable:\s+(\d+)", f.read()).group(1)) // 1024
    except (OSError, AttributeError):
        return 0


def room():
    """GB free where the disks go."""
    folder = ROOM
    while not os.path.isdir(folder):
        folder = os.path.dirname(folder)
    return shutil.disk_usage(folder).free / 1e9


@action("vm.check")
def check(ui, target=None):
    out = []
    if kvm():
        out.append("Speed: good. The processor helps with virtual machines (KVM).")
    else:
        ok, virt = look(ui, "systemd-detect-virt", "--vm")
        out.append("Speed: slow. The processor doesn't help here, so a virtual machine runs about ten times slower than this server. Small systems work, big ones are no fun.")
        if virt.strip() not in ("", "none"):
            out.append(f"  Why: this server is a virtual machine itself ({virt.strip()}). If you can change its settings, turn on \"nested virtualization\" there and restart it.")
        else:
            out.append("  Why: usually it is only turned off. Look in the BIOS or UEFI of this computer for \"Intel VT-x\", \"AMD-V\" or \"SVM\" and turn it on.")
        out.append("  Without it, the small Linux systems (LXC) on this screen are a good choice: they run at full speed.")
    out += ["", f"Memory: {in_mb(free_memory())} is free now. A small Linux needs 1 GB, Windows 4 GB or more.",
            f"Processors: {os.cpu_count()}", f"Room for disks: {room():.0f} GB free on the disk with {ROOM}",
            "", "Installed: " + ("yes" if system.have("virt-install") else "not yet. j++ offers it when you make the first one.")]
    ui.page("Can this server run virtual machines?", "\n".join(out))


# ---------- making one ----------

def discs(ui):
    """Installation discs on this server. Only an admin may list the folder with the disks."""
    found = [f for d in ("/srv/iso", "/root", os.path.expanduser("~"), "/home/*") for f in glob.glob(f"{d}/*.iso") + glob.glob(f"{d}/*.ISO")]
    ok, out = look(ui, "find", ROOM, "-maxdepth", "1", "-iname", "*.iso", root=True) if os.path.isdir(ROOM) else (False, "")
    return sorted(set(map(os.path.realpath, found + (out.splitlines() if ok else []))))


def networks(ui):
    """[(what virt-install wants, words)]"""
    from . import network
    out = [("network=default", "Behind this server: it reaches the internet, others can't reach it")]
    for c in network.cards(ui, True):
        name = c["ifname"]
        bridge = c.get("linkinfo", {}).get("info_kind") == "bridge"
        if bridge and not network.INNER.match(name):
            out.append((f"bridge={name}", f"In your own network, through {name}"))
        elif not network.INNER.match(name) and name != "lo" and not c.get("linkinfo", {}).get("info_kind") and not name.startswith(("wl", "wg")) and network.card_state(c)[0] in ("works", "waiting") and not c.get("master"):
            out.append((f"type=direct,source={name},source_mode=bridge", f"In your own network, through {name} (only this server itself can't reach it)"))
    return out


def new_name(ui):
    names = {m["name"] for m in machines(ui)}
    return lambda t: is_name(t) or (f"There's a virtual machine {t} already." if t in names else f"{ROOM}/{t}.qcow2 is there already. Choose another name." if os.path.exists(f"{ROOM}/{t}.qcow2") else None)


def first_start(person, word, name, key=""):
    """What the Debian image reads when it starts for the first time (cloud-init)."""
    import subprocess
    code = subprocess.run(["openssl", "passwd", "-6", "-stdin"], input=word, capture_output=True, text=True).stdout.strip()
    return (f"#cloud-config\nhostname: {name}\nssh_pwauth: true\nusers:\n  - name: {person}\n    groups: [sudo]\n    shell: /bin/bash\n"
            f"    lock_passwd: false\n    passwd: \"{code}\"\n    sudo: \"ALL=(ALL) ALL\"\n" + (f"    ssh_authorized_keys:\n      - \"{key}\"\n" if key else ""))


LINUX = r"debian|ubuntu|mint|fedora|rocky|alma|centos|rhel|alpine|arch|suse|kali|proxmox|nixos|cirros"


def install_line(name, memory, cpus, net, *more, runs=""):
    """runs: the file it starts from. Without a hint, virt-install gives a system that it doesn't know a disk and a network
    card from the year 2000. The small Debian for virtual machines has no driver for those, and has no network then."""
    known = "detect=on,name=linux2022" if re.search(LINUX, os.path.basename(runs), re.I) else "detect=on,require=off"
    parts = ["virt-install", "--connect", "qemu:///system", "--name", name, "--memory", str(memory), "--vcpus", str(cpus), "--network", net,
             "--osinfo", known, "--graphics", "vnc,listen=127.0.0.1", "--noautoconsole", "--virt-type", "kvm" if kvm() else "qemu"]
    if not kvm():
        parts += ["--cpu", "mode=maximum"]
    return " ".join(p if re.fullmatch(r"[\w./:=,+-]+", p) else q(p) for p in [*parts, *more])


NET = ["virsh -c qemu:///system net-autostart default >/dev/null && { virsh -c qemu:///system net-list --name | grep -qx default || virsh -c qemu:///system net-start default; }"]


def error_line(out):
    """What virt-install says is wrong, without its advice around it."""
    found = re.search(r"(?m)^ERROR\s+(.+)", out)
    return why_not(out) or (found.group(1) if found else None)


def need_net(ui, net):
    """The network behind this server is off after the installation of libvirt."""
    from . import router
    return [*router.beside(ui), Run(NET[0], show="virsh net-start default"), *router.let_inside(ui, "virbr0")] if net == "network=default" else []


@action("vm.new")
@guided("Make a virtual machine", "Name", "What runs on it", "Memory", "Processors", "Disk", "Network")
def new(ui, w, target=None, **said):
    name = w.ask("Name", "A name for the virtual machine, like web2.", check=new_name(ui), given=said.get("vm") or target)
    how = w.pick("What runs on it", [("debian", "Debian 13, ready to use in a few minutes"), ("disc", "Something else, from an installation disc (.iso)"), ("disk", "A disk image that you have (.qcow2, .img)")])
    person = word = made = source = None
    if how == "debian":
        person = w.ask("Person", "Who may log in on it? This person becomes an admin there.", default=system.me() if system.me() != "root" else "admin", check=is_person)
        word, made = w.password("Password", who=person)
    elif how == "disc":
        found = discs(ui)
        source = w.pick("Disc", [(f, os.path.basename(f)) for f in found] + [("", "Another file")]) if found else ""
        source = source or w.path("Disc file", "Which .iso file? To get one first, type: download an installation disc", "file")
    else:
        source = w.path("Disk image", "Which file is it? It is copied, so your file stays as it is.", "file")
    most = max(512, free_memory())
    memory = w.ask("Memory", f"How much memory, in GB? {in_mb(most)} is free now.", default="2" if most > 3000 else "1", check=lambda t: None if re.fullmatch(r"\d+([.,]\d+)?", t) and 0.1 <= float(t.replace(",", ".")) <= 4096 else "Type a number of GB, like 2.")
    memory = int(float(memory.replace(",", ".")) * 1024)
    cpus = w.ask("Processors", f"How many processors? This server has {os.cpu_count()}.", default="2" if (os.cpu_count() or 1) > 1 else "1", check=is_number(1, os.cpu_count() or 1))
    size = w.ask("Disk", f"How big may its disk get, in GB? {room():.0f} GB is free. It only takes what is really used.", default="20", check=is_number(1, 64000))
    net = w.pick("Network", networks(ui))
    auto = w.yes("Start with the server", "Yes, start it when this server starts", "No")
    if not ready(ui):
        return
    ui.acted()
    disk, plan, notes = f"{ROOM}/{name}.qcow2", need_net(ui, net), []
    if memory > most:
        notes.append(f"Only {in_mb(most)} of memory is free now, so this server can get slow.")
    if not kvm():
        notes.append("This server has no help from its processor for this, so the machine will be slow. To see why, type: can this server run virtual machines")
    after = [Run(f"{VIRSH} autostart {q(name)}")] if auto else []
    if how == "debian":
        image = debian_image(ui)
        if not image:
            return
        start = f"/run/jpp-{name}.yaml"
        key = servers.own_key(ui)
        notes.append("Your login key is put in it, so you can log in from here without a password, and the home screen can show how it is doing.")
        plan += [Run(f"cp --reflink=auto {q(image)} {q(disk)} && qemu-img resize -q {q(disk)} {size}G", undo=f"rm -f {q(disk)}"),
                 Run(f"umask 077; cat > {q(start)}", data=first_start(person, word, name, key), show=f"write {start}   (with the password in it, only until the machine is made)", undo=f"rm -f {q(start)}"),
                 Run(install_line(name, memory, cpus, net, "--import", "--disk", f"path={disk}", "--metadata", f"description=Made with j++. {servers.LOGIN}{person}", "--cloud-init", f"user-data={start},disable=on", runs=image) + f"; code=$?; rm -f {q(start)}; exit $code", undo=remove_line(name), explain=error_line)]
        text = f"{name} is on. The first start takes a minute or two. Then log in as {person}. Type: open vm {name}"
    elif how == "disc":
        plan += [Run(install_line(name, memory, cpus, net, "--cdrom", source, "--disk", f"path={disk},size={size},format=qcow2", runs=source) + " --wait 0", undo=[f"rm -f {q(disk)}", remove_line(name)], explain=error_line)]
        text = f"{name} is on and starts from the disc. Now install it on its screen. Type: graphical screen of vm {name}"
    else:
        plan += [Run(f"qemu-img convert -O qcow2 {q(source)} {q(disk)}", undo=f"rm -f {q(disk)}", timeout=7200),
                 Run(f"[ $(qemu-img info --output=json {q(disk)} | grep -m1 virtual-size | tr -dc 0-9) -ge {int(size) * 1024 ** 3} ] || qemu-img resize -q {q(disk)} {size}G"),
                 Run(install_line(name, memory, cpus, net, "--import", "--disk", f"path={disk}", runs=source), undo=remove_line(name), explain=error_line)]
        text = f"{name} is on. To see its screen, type: open vm {name}"
    if carry_out(ui, f"Make the virtual machine {name}?", plan + after, text, notes, undo_what=f"Delete the virtual machine {name}", log=f"Made the virtual machine {name}") and made:
        ui.page(f"{name} is on", f"Log in as: {person}\nPassword:  {word}\n\nThis is the only time the password is shown.\nThe first start takes a minute or two. Then type: open vm {name}")


def remove_line(name):
    """Turn a machine off and forget it, without its disks."""
    return f"{VIRSH} destroy {q(name)} >/dev/null 2>&1; {VIRSH} undefine {q(name)} --nvram --snapshots-metadata --managed-save >/dev/null 2>&1 || {VIRSH} undefine {q(name)} --snapshots-metadata"


def debian_image(ui):
    """The disk with Debian that every new machine starts from. Downloaded once, and checked."""
    kind = f"debian-13-genericcloud-{'arm64' if arm() else 'amd64'}.qcow2"
    path = f"{ROOM}/jpp-{kind}"
    if os.path.exists(path):
        return path
    if not need(ui, "curl", "curl downloads files."):
        return None
    if not ui.sure("Download Debian for virtual machines?", ["About 350 MB, from Debian itself. This is only needed once.", "", f"From: {CLOUD}/{kind}"], 1):
        return None
    part = f"{path}.part"
    ui.interactive(f"curl -fL --retry 3 --progress-bar -o {part} {CLOUD}/{kind} && echo Checking it... && "
                   f"curl -fsSL {CLOUD}/SHA512SUMS | grep ' {kind}$' | sed 's| .*|  {part}|' | sha512sum -c --status && mv {part} {path} || {{ rm -f {part}; echo 'That did not work.'; }}", root=True, wait=False)
    if os.path.exists(path):
        history.add("Downloaded Debian for virtual machines", f"curl {CLOUD}/{kind}", undo=[f"rm -f {path}"], undo_what="Delete that download", root=True)
        return path
    ui.fail("Couldn't download Debian", "The file didn't arrive in one piece. Is the internet reachable? Type: check my network")
    return None


# ---------- on and off ----------

@action("vm.start")
@guided("Start a virtual machine", "Which virtual machine")
def start(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target, None if said.get("vm") or target else "off", empty="Every virtual machine is running already.")
    if m["state"] == "running":
        ui.say(f"{m['name']} is running already.")
        return
    verb = "resume" if m["state"] == "paused" else "start"
    carry_out(ui, f"Start {m['name']}?", start_net(ui, m["name"]) + [Run(f"{VIRSH} {verb} {q(m['name'])}", undo=f"{VIRSH} {'suspend' if verb == 'resume' else 'destroy'} {q(m['name'])}", explain=why_not)],
              f"{m['name']} is on. To see its screen, type: open vm {m['name']}", undo_what=f"Turn {m['name']} off again")


def start_net(ui, name):
    return [Run(NET[0], show="virsh net-start default")] if re.search(r"(?m)^\s*\S+\s+network\s+default\s", virsh(ui, "domiflist", name)) else []


def why_not(out):
    if "Cannot access storage file" in out or "No such file" in out:
        return "One of its disks or discs isn't there any more. To see them, type: details of a virtual machine"
    if "cannot set up guest memory" in out or "Cannot allocate memory" in out:
        return "There isn't enough free memory for it. Stop something else first, or give it less memory."
    return None


OFF = "{v} shutdown {n} >/dev/null && for i in $(seq {t}); do [ \"$({v} domstate {n})\" = 'shut off' ] && exit 0; sleep 1; [ $((i % 20)) = 0 ] && {v} shutdown {n} >/dev/null 2>&1; done; echo 'It did not turn itself off.'; exit 1"


def off_line(name, wait=90):
    return OFF.format(v=VIRSH, n=q(name), t=wait)


@action("vm.stop")
@guided("Stop a virtual machine", "Which virtual machine", "How")
def stop(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target, None if said.get("vm") or target else "running", empty="No virtual machine is running.")
    name = m["name"]
    if m["state"] == "off":
        ui.say(f"{name} is off already.")
        return
    proper = w.pick("How", [(True, "Shut it down properly, like with its own menu"), (False, "Pull the plug: at once, but what isn't saved is lost")])
    cmd = Run(off_line(name), show=f"{VIRSH} shutdown {name}, and wait until it is off", timeout=150, undo=f"{VIRSH} start {q(name)}",
              explain=lambda out: f"{name} didn't listen. It may still be starting, or its system doesn't know how to turn itself off. You can pull the plug instead.") if proper else \
        Run(f"{VIRSH} destroy {q(name)}", undo=f"{VIRSH} start {q(name)}")
    carry_out(ui, f"Stop {name}?", [cmd], f"{name} is off.", undo_what=f"Start {name} again")


@action("vm.restart")
@guided("Restart a virtual machine", "Which virtual machine", "How")
def restart(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target, None if said.get("vm") or target else "running", empty="No virtual machine is running.")
    name = m["name"]
    if m["state"] == "off":
        ui.say(f"{name} is off. To turn it on, type: start vm {name}")
        return
    proper = w.pick("How", [(True, "Properly: it shuts down and starts again"), (False, "At once, like the reset button")])
    cmd = Run(f"({off_line(name)}) && {VIRSH} start {q(name)}", show=f"{VIRSH} shutdown {name}, wait until it is off, {VIRSH} start {name}", timeout=180,
              explain=lambda out: f"{name} didn't turn itself off. Try it the other way: at once.") if proper else Run(f"{VIRSH} reset {q(name)}")
    carry_out(ui, f"Restart {name}?", [cmd], f"{name} is starting again.")


@action("vm.pause")
@guided("Pause a virtual machine, or let it go on", "Which virtual machine")
def pause(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target, "running", empty="No virtual machine is running.")
    name, on = m["name"], m["state"] == "running"
    carry_out(ui, f"Pause {name}?" if on else f"Let {name} go on?", [Run(f"{VIRSH} {'suspend' if on else 'resume'} {q(name)}", undo=f"{VIRSH} {'resume' if on else 'suspend'} {q(name)}")],
              f"{name} is paused. It keeps its memory, but does nothing." if on else f"{name} goes on.")


@action("vm.boot")
@guided("Start a virtual machine with the server", "Which virtual machine")
def boot(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target)
    name, on = m["name"], m["auto"]
    carry_out(ui, f"{'Stop starting' if on else 'Start'} {name} with the server?", [Run(f"{VIRSH} autostart {q(name)}{' --disable' if on else ''}", undo=f"{VIRSH} autostart {q(name)}{'' if on else ' --disable'}")],
              f"{name} {'stays off' if on else 'starts'} when this server starts.")


# ---------- its screens ----------

@action("vm.console")
@guided("The text screen of a virtual machine", "Which virtual machine")
def console(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target, None if said.get("vm") or target else "running", empty="No virtual machine is running. Type: start a virtual machine")
    if m["state"] == "off":
        ui.say(f"{m['name']} is off. To turn it on, type: start vm {m['name']}", bad=True)
        return
    ui.interactive(f"{VIRSH} console {q(m['name'])} --force", root=True, wait=False,
                   note=f"This is {m['name']}. Press Enter if nothing shows. To come back to j++, hold Ctrl and press ]\n"
                        "If it stays empty, this system has no text screen. Then use its graphical screen.\n")


@action("vm.vnc")
@guided("The graphical screen of a virtual machine", "Which virtual machine")
def vnc(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target, None if said.get("vm") or target else "running", empty="No virtual machine is running. Type: start a virtual machine")
    name = m["name"]
    if m["state"] == "off":
        ui.say(f"{name} is off. To turn it on, type: start vm {name}", bad=True)
        return
    place = re.search(r":(\d+)\s*$", virsh(ui, "vncdisplay", name))
    if not place:
        ui.say(f"{name} has no graphical screen. Type: open vm {name}")
        return
    port = 5900 + int(place.group(1))
    here = (os.environ.get("SSH_CONNECTION", "").split() + [""] * 4)[2] or "the address of this server"
    ui.page(f"The graphical screen of {name}", "\n".join([
        "You see it on your own computer, with a program like TightVNC, TigerVNC or RealVNC Viewer.", "It goes through your login on this server, so nobody else can see it.", "",
        "With PuTTY:", "  1. In PuTTY, right-click the title bar and choose Change Settings.", "  2. Open Connection, SSH, Tunnels.",
        f"  3. Source port: {port}   Destination: localhost:{port}   then click Add, and Apply.", f"  4. Open your VNC program and connect to: localhost:{port}", "",
        "From a Mac or Linux computer, type this there, and leave it open:", f"  ssh -L {port}:localhost:{port} {system.me()}@{here}", f"Then connect your VNC program to: localhost:{port}", "",
        f"This stays the same until {name} is turned off."]))


@action("vm.details")
@guided("Details of a virtual machine", "Which virtual machine")
def details(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target)
    name = m["name"]
    ui.ready()
    rows = [("State", m["state"]), ("Memory", in_mb(m["memory"])), ("Processors", str(m["cpus"]))]
    if m["state"] == "running":
        rows.append(("Address", " ".join(addresses(ui, name)) or "not known yet"))
        up = virsh(ui, "domtime", name)
        if up and re.search(r"\d", up):
            rows.append(("Its clock", re.sub(r"^Time:\s*", "", up.splitlines()[0])))
    for kind, dev, inside, source in disks(ui, name):
        if source != "-":
            rows.append(("Disc" if dev == "cdrom" else f"Disk {inside}", source + ("" if dev == "cdrom" else f"   {disk_size(ui, name, source)}")))
        elif dev == "cdrom":
            rows.append(("Disc", "empty"))
    for ln in virsh(ui, "domiflist", name).splitlines()[2:]:
        part = ln.split()
        if len(part) >= 5:
            rows.append(("Network", ("behind this server" if part[2] == "default" else f"through {part[2]}") + f"   hardware address {part[4]}"))
    rows += [("Starts with the server", "yes" if m["auto"] else "no"), ("Snapshots", str(len(snapshots(ui, name))))]
    ui.page(name, table(rows), things=thing(m))


def disks(ui, name):
    """[(kind, "disk" or "cdrom", name inside, file)]"""
    return [tuple(ln.split(None, 3)) for ln in virsh(ui, "domblklist", name, "--details").splitlines()[2:] if len(ln.split(None, 3)) == 4]


def disk_size(ui, name, source):
    said = dict(re.findall(r"(\w+):\s+(\d+)", virsh(ui, "domblkinfo", name, source)))
    if "Capacity" not in said:
        return ""
    return f"{system.gigabytes(int(said['Capacity']))}, {system.gigabytes(int(said.get('Allocation', 0)))} used on this server"


# ---------- changing it ----------

def must_be_off(ui, m, what):
    if m["state"] == "off":
        return True
    ui.say(f"{m['name']} is {m['state']}. {what} works when it is off. Type: stop vm {m['name']}", bad=True)
    return False


@action("vm.copy")
@guided("Copy a virtual machine", "Which virtual machine", "New name")
def copy(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target)
    if not must_be_off(ui, m, "Copying"):
        return
    name = w.ask("New name", "A name for the copy.", check=new_name(ui), given=said.get("name"))
    files = []
    for n, (_, dev, _, source) in enumerate(d for d in disks(ui, m["name"]) if d[1] == "disk"):
        files.append(f"{ROOM}/{name}{'-' + str(n + 1) if n else ''}.qcow2")
    line = f"virt-clone --connect qemu:///system --original {q(m['name'])} --name {q(name)} " + (" ".join(f"--file {q(f)}" for f in files) or "--auto-clone")
    carry_out(ui, f"Copy {m['name']} to {name}?", [Run(line, undo=["rm -f " + " ".join(map(q, files))] * bool(files) + [remove_line(name)], timeout=7200)], f"{name} is ready. To turn it on, type: start vm {name}",
              ["Inside, the copy still has the same server name and passwords. If both run at once, change the name in the copy: open it and type hostnamectl set-hostname " + name], undo_what=f"Delete the copy {name}")


@action("vm.rename")
@guided("Rename a virtual machine", "Which virtual machine", "New name")
def rename(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target)
    if not must_be_off(ui, m, "Renaming"):
        return
    names = {x["name"] for x in machines(ui)}
    name = w.ask("New name", f"The new name for {m['name']}.", check=lambda t: is_name(t) or (f"There's a virtual machine {t} already." if t in names else None), given=said.get("name"))
    carry_out(ui, f"Rename {m['name']} to {name}?", [Run(f"{VIRSH} domrename {q(m['name'])} {q(name)}", undo=f"{VIRSH} domrename {q(name)} {q(m['name'])}")], f"{m['name']} is called {name} now.",
              ["The files of its disks keep their names."])


@action("vm.remove")
@guided("Delete a virtual machine", "Which virtual machine", "Its disks")
def remove(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target)
    name = m["name"]
    mine = [f for kind, dev, _, f in disks(ui, name) if kind == "file" and dev == "disk" and f != "-"]
    shared = {f for other in machines(ui) if other["name"] != name for _, f in other["disks"]}
    files = [f for f in mine if f not in shared]
    away = w.pick("Its disks", [(True, "Delete them too: everything on them is lost"), (False, "Keep the files")]) if files else False
    plan = [Run(remove_line(name), show=f"{VIRSH} destroy {name}; {VIRSH} undefine {name}")] + ([Run("rm -f " + " ".join(map(q, files)))] if away else [])
    lines = ["This can't be undone."] + ([f"Everything on its disks is lost: {', '.join(files)}"] if away else [f"The files stay: {', '.join(files)}"] if files else [])
    carry_out(ui, f"Delete the virtual machine {name}?", plan, f"{name} is deleted." + (f" Its disk is still there: {files[0]}" if files and not away else ""), lines, level=2, name=name)


def next_start(m):
    return " It counts from the next start." if m["state"] != "off" else ""


def resize(v, mb, cpus):
    """The most memory can't go under what is used now, so both are set twice."""
    setmem, most = f"{v.format('setmem')} {mb}M --config", f"{v.format('setmaxmem')} {mb}M --config"
    return f"{{ {setmem} 2>/dev/null; {most} && {setmem}; }} && {v.format('setvcpus')} 1 --config && {v.format('setvcpus')} {cpus} --config --maximum && {v.format('setvcpus')} {cpus} --config"


@action("vm.size")
@guided("Memory and processors", "Which virtual machine", "Memory", "Processors")
def size(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target)
    name = m["name"]
    memory = w.ask("Memory", f"How much memory, in GB? {name} has {in_mb(m['memory'])} now.", default=f"{m['memory'] / 1024:.3g}", check=lambda t: None if re.fullmatch(r"\d+([.,]\d+)?", t) and 0.1 <= float(t.replace(",", ".")) <= 4096 else "Type a number of GB, like 2.")
    mb = int(float(memory.replace(",", ".")) * 1024)
    cpus = w.ask("Processors", f"How many processors? This server has {os.cpu_count()}.", default=str(m["cpus"]), check=is_number(1, max(os.cpu_count() or 1, m["cpus"])))
    if (mb, int(cpus)) == (m["memory"], m["cpus"]):
        ui.say(f"{name} has that already.")
        return
    v = f"{VIRSH} {{}} {q(name)}"
    carry_out(ui, f"Change the size of {name}?", [Run(resize(v, mb, cpus), undo=resize(v, m["memory"], m["cpus"]))],
              f"{name} has {in_mb(mb)} of memory and {system.many(int(cpus), 'processor')} now." + next_start(m))


def pick_disk(ui, w, m):
    rows = [(f, inside) for kind, dev, inside, f in disks(ui, m["name"]) if dev == "disk" and f != "-"]
    return w.pick("Which disk", [(f, f"{inside}   {os.path.basename(f)}   {disk_size(ui, m['name'], f)}") for f, inside in rows], empty=f"{m['name']} has no disk.")


@action("vm.grow")
@guided("Make a disk bigger", "Which virtual machine", "Which disk", "New size")
def grow(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target)
    disk = pick_disk(ui, w, m)
    now = re.search(r"Capacity:\s+(\d+)", virsh(ui, "domblkinfo", m["name"], disk))
    gb = int(now.group(1)) / 1024 ** 3 if now else 0
    new_size = w.ask("New size", f"How big may it get, in GB? It is {gb:.3g} GB now.", check=lambda t: is_number(1, 64000)(t) or (f"Give more than {gb:.3g} GB. A disk can only get bigger." if int(t) <= gb else None))
    cmd = f"qemu-img resize {q(disk)} {new_size}G" if m["state"] == "off" else f"{VIRSH} blockresize {q(m['name'])} {q(disk)} {new_size}G"
    carry_out(ui, f"Make the disk of {m['name']} bigger?", [Run(cmd, explain=lambda out: "This disk has snapshots, and then it can't grow. Delete them first, type: delete a snapshot of a virtual machine" if "snapshot" in out else None)],
              f"The disk may get {new_size} GB now.", ["This can't be undone: a disk can't get smaller again.", "Inside the machine, its own part of the disk must grow too. Debian made by j++ does that by itself at the next start."])


@action("vm.disk")
@guided("Add a disk", "Which virtual machine", "Size")
def add_disk(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target)
    name = m["name"]
    gb = w.ask("Size", f"How big may it get, in GB? {room():.0f} GB is free.", default="10", check=is_number(1, 64000))
    n = next(n for n in range(2, 99) if not os.path.exists(f"{ROOM}/{name}-{n}.qcow2"))
    path = f"{ROOM}/{name}-{n}.qcow2"
    used = {inside for _, _, inside, _ in disks(ui, name)}
    kind = "sd" if m["state"] == "off" and any(u.startswith("sd") for u in used) and not any(u.startswith("vd") for u in used) else "vd"
    inside = next(f"{kind}{c}" for c in "bcdefghijklmnop" if f"{kind}{c}" not in used)
    how = "--config" + (" --live" if m["state"] != "off" else "")
    carry_out(ui, f"Add a disk of {gb} GB to {name}?", [Run(f"qemu-img create -q -f qcow2 {q(path)} {gb}G", undo=f"rm -f {q(path)}"),
              Run(f"{VIRSH} attach-disk {q(name)} {q(path)} {inside} --driver qemu --subdriver qcow2 {how}", undo=f"{VIRSH} detach-disk {q(name)} {inside} {how}")],
              f"{name} has a new, empty disk of {gb} GB.", ["Inside the machine it still has to be prepared, like any new disk. With j++ there: Files and storage, Disks and swap, Add a disk."], undo_what=f"Delete the new disk of {name}, with all that is on it by then")


@action("vm.cd")
@guided("Put in or take out a disc", "Which virtual machine", "Disc")
def disc(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target)
    name = m["name"]
    drive = next(((inside, f) for _, dev, inside, f in disks(ui, name) if dev == "cdrom"), None)
    choices = [("take", f"Take out {os.path.basename(drive[1])}")] if drive and drive[1] != "-" else []
    choices += [(f, f"Put in {os.path.basename(f)}") for f in discs(ui) if not drive or f != drive[1]] + [("other", "Put in another file")]
    what = w.pick("Disc", choices)
    if what == "other":
        what = w.path("Disc file", "Which .iso file?", "file")
    how = "--config" + (" --live" if m["state"] != "off" else "")
    if what == "take":
        carry_out(ui, f"Take the disc out of {name}?", [Run(f"{VIRSH} change-media {q(name)} {drive[0]} --eject --force {how}", undo=f"{VIRSH} change-media {q(name)} {drive[0]} {q(drive[1])} --insert {how}")], f"The disc is out of {name}.")
        return
    if drive:
        verb = "--update" if drive[1] != "-" else "--insert"
        plan = [Run(f"{VIRSH} change-media {q(name)} {drive[0]} {q(what)} {verb} --force {how}", undo=f"{VIRSH} change-media {q(name)} {drive[0]} " + (f"{q(drive[1])} --update {how}" if drive[1] != "-" else f"--eject {how}"))]
    else:
        if not must_be_off(ui, m, "Building in a disc drive"):
            return
        plan = [Run(f"virt-xml --connect qemu:///system {q(name)} --add-device --disk device=cdrom,path={q(what)},readonly=on --define", undo=f"virt-xml --connect qemu:///system {q(name)} --remove-device --disk device=cdrom --define")]
    carry_out(ui, f"Put {os.path.basename(what)} in {name}?", plan, f"{os.path.basename(what)} is in {name}.")


@action("vm.net")
@guided("Which network it uses", "Which virtual machine", "Network")
def net(ui, w, target=None, **said):
    m = pick(ui, w, said.get("vm") or target)
    name = m["name"]
    choice = w.pick("Network", networks(ui))
    now = next((ln.split() for ln in virsh(ui, "domiflist", name, "--inactive").splitlines()[2:] if len(ln.split()) >= 5), None)
    if not now:
        carry_out(ui, f"Give {name} a network?", need_net(ui, choice) + [Run(f"virt-xml --connect qemu:///system {q(name)} --add-device --network {q(choice)} --define")], f"{name} has a network now." + next_start(m))
        return
    old = {"network": f"network={now[2]}", "bridge": f"bridge={now[2]}", "direct": f"type=direct,source={now[2]},source_mode=bridge"}.get(now[1])
    if old == choice:
        ui.say(f"{name} uses that already.")
        return

    def line(net_):
        """The new network card, with the same hardware address."""
        return f"virt-xml --connect qemu:///system {q(name)} --remove-device --network 1 --define && virt-xml --connect qemu:///system {q(name)} --add-device --network {q(net_ + ',mac=' + now[4])} --define"
    carry_out(ui, f"Change the network of {name}?", need_net(ui, choice) + [Run(line(choice), undo=line(old) if old else None)], f"{name} uses the other network." + next_start(m),
              ["It gets another address there."])


# ---------- snapshots ----------

def snapshots(ui, name):
    """[(name, when, state then, words)], the newest last."""
    out = []
    for ln in virsh(ui, "snapshot-list", name).splitlines()[2:]:
        f = re.match(r"\s*(\S+)\s+(\d{4}-\d\d-\d\d \d\d:\d\d):\d\d \S+\s+(.*?)\s*$", ln)
        if f:
            out.append((f.group(1), f.group(2), f.group(3)))
    return out


@action("vmsnap.list")
def snap_list(ui, target=None, **said):
    rows, kinds = [], []
    for m in machines(ui):
        if (said.get("vm") or target) in (None, m["name"]):
            for name, when, state in snapshots(ui, m["name"]):
                rows.append((m["name"], name, when, "while it was running" if state == "running" else "while it was off"))
                kinds.append(Thing("vmsnap", name, vm=m["name"]))
    if not rows:
        ui.say("There are no snapshots of virtual machines. Type: make a snapshot of a virtual machine")
        return
    ui.page("Snapshots of virtual machines", table(rows, ["Machine", "Snapshot", "Made", ""], of=kinds))


@action("vmsnap.make")
@guided("Make a snapshot", "Which virtual machine", "Name")
def snap_make(ui, w, target=None, **said):
    import time
    m = pick(ui, w, said.get("vm") or target)
    have = {s[0] for s in snapshots(ui, m["name"])}
    name = w.ask("Name", "A name for the snapshot, like before-update.", default=time.strftime("%Y-%m-%d-%H%M"), check=lambda t: is_name(t) or (f"{t} is there already." if t in have else None))
    carry_out(ui, f"Make a snapshot of {m['name']}?", [Run(f"{VIRSH} snapshot-create-as {q(m['name'])} {q(name)}", undo=f"{VIRSH} snapshot-delete {q(m['name'])} {q(name)}", timeout=3600, explain=snap_why)],
              f"Made the snapshot {name} of {m['name']}.", (["It stands still for a moment while its memory is saved."] if m["state"] != "off" else []) + ["A snapshot is on the same disk, so it is no backup."])


def snap_why(out):
    if "pflash" in out or "nvram" in out.lower():
        return "This machine starts with UEFI, and then Linux can only make a snapshot while it is off. Stop it first."
    if "raw" in out or "unsupported" in out:
        return "One of its disks is of a kind without snapshots (raw). Copy the machine instead: the copy can do it."
    return None


def pick_snap(ui, w, given=None, target=None):
    m = pick(ui, w, given)
    rows = snapshots(ui, m["name"])[::-1]
    name = w.pick("Which snapshot", list(zip([r[0] for r in rows], lines_of(rows))), given=target, empty=f"{m['name']} has no snapshots.")
    return m, name


@action("vmsnap.back")
@guided("Go back to a snapshot", "Which virtual machine", "Which snapshot")
def snap_back(ui, w, target=None, **said):
    m, name = pick_snap(ui, w, said.get("vm"), target if target != said.get("vm") else None)
    keep = w.yes("The way it is now", "Make a snapshot of it first, so I can come back", "Forget it")
    import time
    now = f"before-{time.strftime('%Y%m%d-%H%M%S')}"
    plan = [Run(f"{VIRSH} snapshot-create-as {q(m['name'])} {now}", timeout=3600, explain=snap_why)] if keep else []
    plan.append(Run(f"{VIRSH} snapshot-revert {q(m['name'])} {q(name)}", undo=f"{VIRSH} snapshot-revert {q(m['name'])} {now}" if keep else None, timeout=3600))
    carry_out(ui, f"Put {m['name']} back to {name}?", plan, f"{m['name']} is as it was at {name}.",
              ["Everything that changed in it since then goes away." + (f" What it is now stays in the snapshot {now}." if keep else " This can't be undone.")])


@action("vmsnap.remove")
@guided("Delete a snapshot", "Which virtual machine", "Which snapshot")
def snap_remove(ui, w, target=None, **said):
    m, name = pick_snap(ui, w, said.get("vm"), target if target != said.get("vm") else None)
    carry_out(ui, f"Delete the snapshot {name} of {m['name']}?", [Run(f"{VIRSH} snapshot-delete {q(m['name'])} {q(name)}", timeout=3600)], f"The snapshot {name} is deleted.",
              [f"{m['name']} itself stays as it is. This can't be undone."])


# ---------- installation discs ----------

@action("iso.list")
def iso_list(ui, target=None):
    def rows(ui):
        found = [places.tile_for(f, False, more=os.path.dirname(f)) for f in discs(ui)]
        for t in found:
            t.thing = Thing("iso", t.name, path=t.path)
        return found
    if not discs(ui):
        ui.say("There are no installation discs (.iso files) here. Type: download an installation disc")
        return
    folders.listed(ui, places.Saved("Installation discs", rows, "There are no installation discs any more.", ("Machines",)))


DEBIAN_ISO = "https://cdimage.debian.org/debian-cd/current/{0}/iso-cd/"


@action("iso.get")
@guided("Download an installation disc", "Which disc", "Web address", "File name")
def iso_get(ui, w, target=None, **said):
    kind = "arm64" if arm() else "amd64"
    given = said.get("url")
    which = "own" if given else w.pick("Which disc", [("debian", f"Debian, the newest ({kind}, small: it gets the rest from the internet)"), ("own", "Another one, from its web address")])
    if which == "own":
        url = w.ask("Web address", "The web address of the .iso file. Copy it from the download page of the system.", check=lambda t: is_url(t) or (None if re.search(r"\.iso(\?|$)", t, re.I) else "That isn't the address of an .iso file."), given=given)
    else:
        url = debian_disc(ui, kind)
        if not url:
            ui.say("I couldn't ask Debian for its newest disc. Is the internet reachable? Type: check my network", bad=True)
            return
    name = w.ask("File name", "How should the file be called here?", default=os.path.basename(url.split("?")[0]), check=lambda t: is_name(t) or (None if t.lower().endswith(".iso") else "The name has to end with .iso") or (f"{t} is there already." if os.path.exists(f"{ROOM}/{t}") else None))
    if not need(ui, "curl", "curl downloads files.") or not ui.sure(f"Download {name}?", [f"From: {url}", f"To:   {ROOM}/{name}", f"Free there: {room():.0f} GB", "", "This can take some minutes. Ctrl+C stops it."], 1):
        return
    path = f"{ROOM}/{name}"
    ui.acted()
    ui.interactive(f"mkdir -p {ROOM} && curl -fL --retry 3 --progress-bar -o {q(path + '.part')} {q(url)} && mv {q(path + '.part')} {q(path)} || {{ rm -f {q(path + '.part')}; false; }}", root=True, wait=False)
    if not os.path.exists(path):
        ui.fail(f"Couldn't download {name}", "The file didn't arrive. Is the web address still right?")
        return
    if which == "debian":
        ok, sums = look(ui, "curl", "-fsSL", url.rsplit("/", 1)[0] + "/SHA256SUMS", timeout=30)
        ok2, mine = look(ui, "sha256sum", path, root=True, timeout=600)
        if mine[:64] not in sums:
            ui.capture(["rm", "-f", path], root=True)
            ui.fail(f"Couldn't download {name}", "The file isn't the same as the one from Debian, so I deleted it. Please try again.")
            return
    history.add(f"Downloaded {name}", f"curl {url}", undo=[f"rm -f {q(path)}"], undo_what=f"Delete {name}", root=True)
    ui.say(f"{name} is here. Type: new virtual machine")


@system.aside
def debian_disc(ui, kind):
    import urllib.request
    where = DEBIAN_ISO.format(kind)
    try:
        with urllib.request.urlopen(where, timeout=10) as r:
            names = re.findall(r'href="(debian-[\d.]+-\w+-netinst\.iso)"', r.read().decode(errors="replace"))
    except (OSError, ValueError):
        return None
    return where + names[0] if names else None


@action("iso.remove")
@guided("Delete an installation disc", "Which disc")
def iso_remove(ui, w, target=None, **said):
    found = discs(ui)
    path = w.pick("Which disc", [(f, f) for f in found], given=next((f for f in found if target in (f, os.path.basename(f))), None), empty="There are no installation discs here.")
    users = [m["name"] for m in machines(ui) if any(f == path for *_, f in disks(ui, m["name"]))]
    if users:
        ui.say(f"{os.path.basename(path)} is still in {users[0]}. Take it out first. Type: take the disc out of virtual machine {users[0]}", bad=True)
        return
    carry_out(ui, f"Delete {os.path.basename(path)}?", [Run(f"rm -f {q(path)}")], f"{os.path.basename(path)} is deleted.", ["This can't be undone, but you can download it again."])
