"""New firmware for the hardware (fwupd), the small program of the processor (microcode), and the settings of the BIOS."""
import json
import os
import re

from . import system
from .steps import Run, Stop, action, carry_out, guided, lines_of, look, need, q, table


def ask(ui, *args, timeout=120):
    """fwupdmgr as Python data. Nothing when it has nothing to say."""
    ok, out = look(ui, "fwupdmgr", *args, "--json", root=True, timeout=timeout)
    try:
        return json.loads(out[out.index("{"):])
    except ValueError:
        return {}


def ready(ui):
    if not need(ui, "fwupd", "fwupd knows the firmware of the hardware, and where its maker has a newer one."):
        raise Stop


def devices(ui):
    return [d for d in ask(ui, "get-devices").get("Devices", []) if d.get("Name") and ("updatable" in d.get("Flags", []) or d.get("Version"))]


def fresh(ui):
    """[(device, newest release)] that wait."""
    return [(d, d["Releases"][0]) for d in ask(ui, "get-updates").get("Devices", []) if d.get("Releases")]


def cpu_package():
    """The package with the program of this processor, or None for a virtual machine and others."""
    with open("/proc/cpuinfo") as f:
        text = f.read()
    return None if re.search(r"(?m)^flags\s*:.*\bhypervisor\b", text) else "intel-microcode" if "GenuineIntel" in text else "amd64-microcode" if "AuthenticAMD" in text else None


@action("firmware.show")
def show(ui, target=None):
    ready(ui)
    ui.say("Asking the hardware...")
    rows = devices(ui)
    look(ui, "fwupdmgr", "refresh", "--no-unreported-check", root=True, timeout=120)
    new = {d["DeviceId"]: r["Version"] for d, r in fresh(ui)}
    text = str(table([(d["Name"], d.get("Vendor", ""), d.get("Version", ""), f"new: {new[d['DeviceId']]}" if d["DeviceId"] in new else "" if "updatable" in d.get("Flags", []) else "can't be updated here") for d in rows], ["Device", "Maker", "Firmware", ""]))
    cpu = cpu_package()
    more = [("BIOS", " ".join(x for x in (bios("bios_vendor"), bios("bios_version"), bios("bios_date")) if x) or "a virtual machine has none of its own"), ("Microcode", "comes with " + cpu if cpu and system.installed(cpu) else f"old. Type: install {cpu}" if cpu else "the computer around this one looks after it")]
    ui.page("Firmware: the programs inside the hardware", (text or "No device tells its firmware here. That is usual for a virtual machine.") + "\n\n" + str(table(more)) + ("\n\nTo install the new ones, type: update the firmware" if new else ""))


def bios(name):
    try:
        with open("/sys/class/dmi/id/" + name) as f:
            return f.read().strip()
    except OSError:
        return ""


@action("firmware.update")
@guided("New firmware", "Which one")
def update(ui, w, target=None, **said):
    ready(ui)
    look(ui, "fwupdmgr", "refresh", "--no-unreported-check", root=True, timeout=120)
    rows = fresh(ui)
    if not rows:
        ui.say("No device here has newer firmware." if devices(ui) else "No device here tells its firmware. That is usual for a virtual machine.")
        return
    which = w.pick("Which one", ([("", f"All {len(rows)}")] if len(rows) > 1 else []) + list(zip([d["DeviceId"] for d, _ in rows], lines_of([(d["Name"], f"{d.get('Version', '?')} to {r['Version']}") for d, r in rows]))), given=target)
    chosen = [(d, r) for d, r in rows if which in ("", d["DeviceId"])]
    lines = [f"{d['Name']}: {d.get('Version', '?')} to {r['Version']}. {re.sub('<[^>]+>', ' ', r.get('Summary') or r.get('Description') or '').strip()[:100]}" for d, r in chosen]
    restart = any("needs-reboot" in d.get("Flags", []) for d, _ in chosen)
    if carry_out(ui, "Install the new firmware?", [Run(f"fwupdmgr update {q(d['DeviceId'])} -y --no-reboot-check --no-unreported-check", timeout=1800) for d, _ in chosen], "The firmware is new" + (". It starts working after a restart: type restart the server" if restart else ""),
                 [*lines, "Don't turn the computer off while it runs: a device with half a firmware can stop working for good."] + (["Is it a laptop? Then plug it in first."] if os.path.isdir("/sys/class/power_supply") and any(n.startswith("BAT") for n in os.listdir("/sys/class/power_supply")) else []), level=2, undoable=False):
        ui.live.refresh()


@action("firmware.cpu")
def cpu(ui, target=None):
    package = cpu_package()
    if not package:
        ui.say("This server is a virtual machine, or its processor doesn't need it. The computer around it looks after that.")
        return
    if system.installed(package):
        ui.say(f"{package} is installed. It is loaded at every start, and the usual updates bring a newer one.")
        return
    ok, out = look(ui, "apt-cache", "policy", package)
    if not re.search(r"Candidate: \d", out):
        ui.say(f"Debian has {package} in the part non-free-firmware. First add that to the software sources. Type: change software sources", bad=True)
        return
    if need(ui, package, "The maker of the processor mends mistakes in it with this small program. It is loaded at every start."):
        ui.say(f"{package} is installed. It starts working after a restart.")


@action("firmware.setup")
def setup(ui, target=None):
    if not os.path.isdir("/sys/firmware/efi"):
        ui.say("This computer starts in the old way (BIOS), so Linux can't open its settings. Restart it, and press Del, F2, F10 or Esc right away on its own keyboard.", bad=True)
        return
    ok, out = look(ui, "systemctl", "reboot", "--firmware-setup", "--dry-run", root=True)
    carry_out(ui, "Restart into the settings of the computer (BIOS)?", [Run("systemctl reboot --firmware-setup")], "The server restarts into its settings", ["The server stays there until somebody at its own screen and keyboard leaves the settings. Over the network you can't reach it until then."], level=2, undoable=False)
