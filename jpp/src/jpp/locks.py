"""Locks: what programs may touch (AppArmor), which USB devices work, and a password at the start of the server."""
import json
import os
import re

from . import system
from .steps import Put, Run, action, carry_out, guided, lines_of, look, need, q, read, table
from .things import Thing

MODES = {"enforce": "locked in", "complain": "only written down", "kill": "locked in", "unconfined": "not locked in"}


def profiles(ui):
    """{name: (mode, how many programs run with it)}, or None when AppArmor doesn't run."""
    if not system.have("aa-status"):
        return None
    ok, out = look(ui, "aa-status", "--json", root=True)
    try:
        data = json.loads(out[out.index("{"):])
    except ValueError:
        return None
    running = data.get("processes") or {}
    return {n: (m, len(running.get(n) or [])) for n, m in (data.get("profiles") or {}).items()}


def armor(ui):
    rows = profiles(ui)
    if rows is None:
        ui.say("AppArmor doesn't run here. Debian starts it by itself on a whole server, but in a container it can't run." if not os.path.isdir("/sys/kernel/security/apparmor") else "AppArmor is there, but its tools aren't. Type: install apparmor", bad=True)
    return rows


@action("armor.list")
def armor_list(ui, target=None):
    rows = armor(ui)
    if rows is None:
        return
    order = {"enforce": 0, "kill": 0, "complain": 1, "unconfined": 2}
    mine = sorted(rows.items(), key=lambda r: (-r[1][1], order.get(r[1][0], 3), r[0]))
    ui.page("Programs that are locked in (AppArmor)", "AppArmor says which files a program may touch. When somebody breaks into the program, they get no further.\n\n" +
            table([(n[:46], MODES.get(m, m), f"runs {system.many(k, 'time')}" if k else "") for n, (m, k) in mine], ["Program", "", ""], of=[Thing("armor", n, mode=m) for n, (m, k) in mine]) + "\n\nWhat was refused: what did apparmor refuse")


@action("armor.mode")
@guided("Lock a program in, or let it out", "Which program", "How")
def armor_mode(ui, w, target=None, **said):
    rows = armor(ui)
    if rows is None:
        return
    names = [n for n in sorted(rows) if "//" not in n and not n.startswith(("docker-", "lxc-"))]
    name = w.pick("Which program", list(zip(names, lines_of([(n, MODES.get(rows[n][0], rows[n][0])) for n in names]))), given=target)
    now = rows[name][0]
    how = w.pick("How", [(k, t) for k, t in (("enforce", "Locked in: it only gets what it may"), ("complain", "Only write down what it does   (to find out why something doesn't work)"), ("disable", "Not locked in at all")) if k != now])
    if not need(ui, "apparmor-utils", "apparmor-utils changes how programs are locked in.", "aa-enforce", lean=True):
        return
    ok, out = look(ui, "sh", "-c", "grep -lE '^\\s*(profile +)?[^#]*\\{' /etc/apparmor.d/* 2>/dev/null", root=True)
    file = next((f for f in out.split() if re.search(rf"(?m)^\s*(?:profile\s+)?\"?{re.escape(name)}\"?[\s{{]", read(ui, f) or "")), None)
    if not file:
        ui.say(f"I can't find the file with the rules for {name}. A program made it, like Docker.", bad=True)
        return
    back = {"enforce": "aa-enforce", "kill": "aa-enforce", "complain": "aa-complain"}.get(now, "aa-disable")
    carry_out(ui, f"{'Lock ' + name + ' in' if how == 'enforce' else 'Only write down what ' + name + ' does' if how == 'complain' else 'Let ' + name + ' out'}?", [Run(f"aa-{how} {file}", undo=f"{back} {file}")],
              {"enforce": f"{name} is locked in.", "complain": f"{name} may do everything, and what it isn't supposed to do is written down. To see it: what did apparmor refuse", "disable": f"{name} isn't locked in any more."}[how],
              [] if how == "enforce" else ["Somebody who breaks into this program can get further than before."])


@action("armor.refused")
def armor_refused(ui, target=None):
    ok, out = look(ui, "journalctl", "-k", "--since", "-7d", "--no-pager", "-o", "short-iso", "-g", "apparmor=\"(DENIED|ALLOWED)\"", root=True, timeout=60)
    seen = {}
    for ln in out.splitlines():
        get = {k: v.strip('"') for k, v in re.findall(r'(\w+)=("[^"]*"|\S+)', ln)}
        if get.get("apparmor") not in ("DENIED", "ALLOWED"):
            continue
        key = (get.get("profile", "?"), get.get("operation", ""), get.get("name") or get.get("capname") or get.get("peer") or "", get.get("requested_mask", ""), get["apparmor"])
        n, _ = seen.get(key, (0, ""))
        seen[key] = (n + 1, ln[:16].replace("T", " "))
    does = {"r": "read", "w": "write", "x": "start", "a": "add to", "m": "load", "k": "lock", "c": "make", "d": "delete", "l": "link"}
    rows = [(when, who.split("//")[0][-30:], ", ".join(does[c] for c in mask if c in does) or op, what, f"{n}x" + (" (let through)" if kind == "ALLOWED" else "")) for (who, op, what, mask, kind), (n, when) in sorted(seen.items(), key=lambda r: r[1][1], reverse=True)]
    ui.page("What AppArmor refused", table(rows[:200], ["Last", "Program", "Wanted to", "What", ""]) or "Nothing in the last 7 days.")


# ---------- USB ----------

USB = "/etc/modprobe.d/jpp-usb.conf"
KIND = {"08": "stick or disk", "03": "keyboard or mouse", "09": "hub", "0e": "camera", "07": "printer", "01": "sound", "e0": "network or Bluetooth", "02": "network or modem", "ff": "other"}


def sysfile(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def usb_devices():
    """[(place, name, kinds, allowed)]"""
    base, rows = "/sys/bus/usb/devices", []
    for d in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        if ":" in d or d.startswith("usb"):
            continue
        kinds = sorted({KIND.get(sysfile(f"{base}/{d}/{i}/bInterfaceClass"), "") for i in os.listdir(f"{base}/{d}") if i.startswith(d + ":")} - {""})
        name = f"{sysfile(f'{base}/{d}/manufacturer')} {sysfile(f'{base}/{d}/product')}".strip() or f"{sysfile(f'{base}/{d}/idVendor')}:{sysfile(f'{base}/{d}/idProduct')}"
        rows.append((d, name, ", ".join(kinds), sysfile(f"{base}/{d}/authorized") != "0"))
    return rows


def usb_state(ui):
    return "known" if system.is_active("usbguard") == "active" else "nodisks" if os.path.exists(USB) else "all"


STATES = {"all": "Every USB device works.", "nodisks": "USB sticks and disks don't work. Keyboards and the rest do.", "known": "Only the devices that were there when you turned it on work, and those you allowed."}


@action("usb.list")
def usb_list(ui, target=None):
    rows = usb_devices()
    ui.page("USB devices", STATES[usb_state(ui)] + "\n\n" + (table([(n, k, "" if ok else "BLOCKED", d) for d, n, k, ok in rows], ["Device", "Kind", "", "Place"], of=[Thing("usb", n, blocked=not ok) for d, n, k, ok in rows]) or "Nothing is plugged in."))


# When usbguard stops, the kernel goes on blocking what is plugged in later, unless it is told.
FREE = "for f in /sys/bus/usb/devices/usb*/authorized_default /sys/bus/usb/devices/*/authorized; do echo 1 > $f; done 2>/dev/null; true"
# usbguard ties a device to where it is plugged in. Here it may be put into another place, except for hubs (kind 09).
ANY_PORT = r'/with-interface (\{ )?09:/! s/ (parent-hash|via-port|with-connect-type) "[^"]*"//g'


@action("usb.block")
@guided("Which USB devices work", "Which")
def usb_block(ui, w, target=None, **said):
    now = usb_state(ui)
    how = w.pick("Which", [(k, t) for k, t in (("nodisks", "No sticks and disks   (nobody carries files away, or brings some)"), ("known", "Only the devices that are plugged in now   (a new one waits until you allow it)"), ("all", "Every device")) if k != now])
    plan, lines = [], []
    if how == "known" and not need(ui, "usbguard", "usbguard decides about each device that is plugged in.", lean=True, before="systemctl mask usbguard.service"):
        return
    if now == "nodisks":
        plan.append(Run(f"mv {USB} {USB}.off", undo=f"mv {USB}.off {USB}"))
    if now == "known":
        plan.append(Run("systemctl disable -q --now usbguard-dbus 2>/dev/null; systemctl disable -q --now usbguard", undo="systemctl enable -q --now usbguard", show="systemctl disable --now usbguard"))
        plan.append(Run(FREE, show="allow every device again"))
    if how == "nodisks":
        mounted = [b for b in system.run(["lsblk", "-rno", "TRAN,MOUNTPOINTS,NAME"])[1].splitlines() if b.startswith("usb")]
        plan += [Put(USB, "# Written by j++: USB sticks and disks don't work.\ninstall usb-storage /bin/false\ninstall uas /bin/false\n", "644"), Run("modprobe -r uas usb-storage", fine=True, show="modprobe -r uas usb-storage")]
        lines = ["One that is in use now works until it is taken out."] if mounted else []
    if how == "known":
        conf = "/etc/usbguard/rules.conf"
        plan += [Run(f"usbguard generate-policy | sed -E {q(ANY_PORT)} > /etc/usbguard/new.conf && {{ [ ! -e {conf} ] || cp -p {conf} {conf}.jpp; }} && install -m 600 /etc/usbguard/new.conf {conf} && rm -f /etc/usbguard/new.conf", show=f"usbguard generate-policy > {conf}"),
                 Run("systemctl disable -q --now usbguard-dbus", fine=True),        # it would start usbguard at every start of the server, also when that is off
                 Run("systemctl unmask -q usbguard.service"), Run("systemctl enable -q usbguard && systemctl restart usbguard", undo=f"systemctl disable -q --now usbguard; {FREE}", show="systemctl enable --now usbguard")]
        lines = ["A new keyboard doesn't work either, until you allow it over SSH: allow a usb device"]
    carry_out(ui, "Change which USB devices work?", plan, STATES[how], lines)


@action("usb.allow")
@guided("Allow a USB device", "Which device")
def usb_allow(ui, w, target=None, **said):
    if usb_state(ui) != "known":
        ui.say(STATES[usb_state(ui)] + " Type: which usb devices work")
        return
    ok, out = look(ui, "usbguard", "list-devices", "-b", root=True)
    rows = [(m.group(1), m.group(2)) for m in re.finditer(r"(?m)^(\d+): block .*?name \"([^\"]*)\"", out)]
    rules = {m.group(1): re.sub(r' (parent-hash|via-port|with-connect-type) "[^"]*"', "", m.group(2)) for m in re.finditer(r"(?m)^(\d+): block (.+)$", out)}
    ident = w.pick("Which device", rows, given=next((i for i, n in rows if target and n and n in target), None), empty="No device is waiting. Plug it in first.")
    name = dict(rows)[ident] or "The device"
    same = re.search(' hash "[^"]*"', rules[ident])                 # the device itself, whatever number it has by then
    same = same.group() if same else rules[ident]
    carry_out(ui, f"Allow {name}?", [Run(f"usbguard append-rule {q('allow ' + rules[ident])} && usbguard allow-device {ident}",
                                           undo=f"for i in $(usbguard list-rules | grep -F {q(rules[ident])} | cut -d: -f1); do usbguard remove-rule $i; done; for i in $(usbguard list-devices -a | grep -F {q(same)} | cut -d: -f1); do usbguard block-device $i; done",
                                           show=f"usbguard allow-device {ident}   (and a rule for it)")], f"{name} works from now on, also after it was taken out.")


# ---------- the start of the server ----------

GRUB = "/etc/grub.d/01_jpp"


@action("boot.password")
@guided("Password at the start of the server", "What it protects", "Password")
def boot_password(ui, w, target=None, **said):
    if not system.have("update-grub"):
        ui.say("This system doesn't start with GRUB, so there is nothing to lock here.", bad=True)
        return
    if os.path.exists(GRUB):
        carry_out(ui, "Take the password at the start away?", [Run(f"mv {GRUB} /etc/jpp/01_jpp.off", undo=f"mv /etc/jpp/01_jpp.off {GRUB}"), Run("update-grub 2>&1", undo="update-grub 2>&1", timeout=300)], "The start of the server has no password any more.")
        return
    how = w.pick("What it protects", [("change", "Changing how the server starts   (it still starts by itself)"), ("all", "Every start   (somebody must type it, also after a power cut)")])
    word, made = w.password()
    code, out = ui.capture(["sh", "-c", "grub-mkpasswd-pbkdf2 2>/dev/null"], input_text=f"{word}\n{word}\n", timeout=60)
    secret = re.search(r"grub\.pbkdf2\.\S+", out)
    if not secret:
        ui.fail("GRUB couldn't lock the password", out)
        return
    free = 'menuentry_id_option="--unrestricted --id"\nexport menuentry_id_option\n' if how == "change" else ""      # the entries of Debian use this variable: with it they start without a password
    text = f"#!/bin/sh\n# Written by j++: a password at the start of the server.\ncat <<'END'\nset superusers=\"admin\"\npassword_pbkdf2 admin {secret.group()}\nexport superusers\n{free}END\n"
    if carry_out(ui, "Lock the start of the server?", [Run("install -d -m 755 /etc/jpp"), Put(GRUB, text, "700", secret=True), Run("update-grub 2>&1", undo="update-grub 2>&1", timeout=300)],
                 "The start is locked." + (" The server still starts by itself." if how == "change" else " At each start, somebody has to type the name admin and the password."),
                 ["Without it, everybody at the screen of the server can start it as admin and change every password.", "At the start, the name is admin. The keyboard is the American one there, so letters and digits are safest."] +
                 (["Careful: the server doesn't come back by itself after a restart or a power cut."] if how == "all" else []), level=1) and made:
        ui.page("The password", f"The password at the start:\n\n    Name:      admin\n    Password:  {word}\n\nIt is shown only now. Write it down.")
