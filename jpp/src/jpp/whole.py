"""A copy of the whole server that starts by itself: for when the server won't start any more, or to move it to new hardware. Relax-and-Recover (rear) makes it."""
import glob
import os
import re
import shutil
import signal
import socket
import subprocess
import time

from . import system
from .steps import Put, Run, action, carry_out, guided, is_number, look, nearest, need, q, read, table
from .things import Thing
from .units import tell, timed, untimed

CONF = "/etc/rear/local.conf"
TO = "/var/backups/whole"
STATUS = "/var/lib/jpp/whole.txt"


def folder(ui):
    return folder_in(read(ui, CONF) or "")


def folder_in(conf):
    m = re.search(r'(?m)^ISO_DIR="(.+)/\.new"$', conf)
    return m.group(1) if m else ""


def workplace(to):
    """rear packs everything in one place first, and then makes the disc file. The bigger of the two takes that."""
    kind = system.run(["findmnt", "-no", "FSTYPE", "-T", nearest(to)])[1].strip()
    if not kind.startswith(("nfs", "cifs", "fuse", "smb")) and shutil.disk_usage(nearest(to)).free > shutil.disk_usage("/var/tmp").free:
        return to
    return "/var/tmp"


def too_small(to, size):
    """A sentence when there isn't enough room, else None."""
    work, pack = workplace(to), size * 0.6
    both = os.stat(nearest(work)).st_dev == os.stat(nearest(to)).st_dev
    for where, needs in [(to, pack * (2 if both else 1) + 1e9)] + ([] if both else [(work, pack + 1e9)]):
        free = shutil.disk_usage(nearest(where)).free
        if free < needs:
            return f"{where} has {system.gigabytes(free)} free. Making the copy needs about {system.gigabytes(needs)} there" + (", and half of that when it is done." if both else ".") + " Another disk, or a folder of another server, helps."
    return None


def used():
    """How much of the disk the copy has to hold."""
    return sum(system_use(m) for m in {"/", "/usr", "/var", "/home", "/boot", "/srv", "/opt"} if os.path.ismount(m))


def system_use(m):
    u = shutil.disk_usage(m)
    return u.used


@action("whole.make")
@guided("Copy of the whole server", "Folder", "What", "Keep")
def make(ui, w, target=None, **said):
    if not os.path.isdir("/boot/grub") and not os.path.isdir("/boot/efi"):
        ui.say("This is a container: the computer it runs on starts it. A copy of the whole server only works on a whole (virtual) machine.", bad=True)
        return
    arch = system.run(["dpkg", "--print-architecture"])[1].strip()
    if arch != "amd64":
        ui.say(f"Debian has this program only for PCs (amd64), and this computer is {arch}. What works here: encrypted backup. Is it a virtual machine? Then its host can copy it as a whole.", bad=True)
        return
    old = folder(ui)
    to = w.ask("Folder", "Into which folder? Best on another disk, or a folder of another server that is connected:", old or TO, check=lambda t: None if re.fullmatch(r"/[\w./-]+", t) and t.count("/") > 1 else "A whole path, please, like /mnt/usbdisk/whole.")
    what = w.pick("What", [("all", "Everything   (system, settings, databases and files)"), ("system", "Only the system   (without /home and /srv, when those have a backup of their own)")])
    keep = w.ask("Keep", "How many copies are kept?", "2", check=is_number(1, 50))
    size = used()
    small = too_small(to, size)
    if small:
        ui.say(small, bad=True)
        return
    efi = os.path.isdir("/sys/firmware/efi")
    extra = " grub-efi-amd64-bin dosfstools" if efi else ""
    if not need(ui, "rear xorriso" + extra, "Relax-and-Recover makes a disc that starts by itself and brings the whole server back.", "rear", before="touch /etc/jpp/.no-rear-cron"):
        return
    leave = [to, "/var/backups/jpp/*", "/var/cache/apt/archives/*", "/tmp/*", "/var/tmp/*", "/var/lib/jpp/quarantine/*"] + (["/home/*", "/srv/*"] if what == "system" else [])
    conf = ("# Written by j++: the copy of the whole server.\nOUTPUT=ISO\nOUTPUT_URL=null\n" + f'ISO_DIR="{to}/.new"\nBACKUP=NETFS\nBACKUP_URL="iso:///backup/"\nBACKUP_PROG_COMPRESS_OPTIONS=( --gzip )\nISO_MAX_SIZE=\nISO_FILE_SIZE_LIMIT=0\nISO_MKISOFS_BIN=/usr/bin/xorrisofs\nISO_DEFAULT="manual"\nUSE_DHCLIENT="yes"\nTIMESYNC=""\n'
            "SSH_ROOT_PASSWORD=''\nBACKUP_PROG_EXCLUDE+=( " + " ".join(f"'{x}'" for x in leave) + " )\n" + ('UEFI_BOOTLOADER="/boot/efi/EFI/debian/grubx64.efi"\n' if efi else ""))
    plan = [Run(f"install -d -m 700 {q(to)}"), Put(CONF, conf, "600"), Run("[ ! -e /etc/cron.d/rear ] || mv /etc/cron.d/rear /etc/jpp/rear.cron", fine=True, show="turn off the nightly job that rear brings along"), Run(f"echo {keep} > /etc/jpp/whole-keep")]
    if carry_out(ui, "Make a copy of the whole server?", plan, "All is set. Now the copy is made.", [f"One file (.iso) of about {system.gigabytes(size * 0.5)}, which holds {'everything' if what == 'all' else 'the system'}. It takes 5 to 60 minutes, and the server goes on meanwhile.",
                 "On a new computer or an empty disk, start from this file, and it brings everything back: disks, system, files."], undoable=False):
        now_(ui)


SELF_LINE = "--whole-copy"


def now_(ui):
    carry_out(ui, "", [Run(f"systemd-run --wait --collect --quiet --unit=jpp-whole {self_()} {SELF_LINE}", timeout=6 * 3600, show="rear mkbackup", explain=lambda out: last(ui))], "The copy is ready. To see it: show the copies of the whole server. How it is used: bring back the whole server", ask=False, undoable=False)


def self_():
    from .steps import SELF
    return SELF


def last(ui):
    return (read(ui, STATUS) or "").strip()[-900:] or None


def background(args):
    """--whole-copy: makes the copy, gives it a name with the date, and throws the oldest away."""
    to, host = folder_in(open(CONF).read()), socket.gethostname()
    os.makedirs(to, mode=0o700, exist_ok=True)
    shutil.rmtree(f"{to}/.new", ignore_errors=True)
    small = too_small(to, used())
    code, out = (1, "ERROR: " + small) if small else pack(to, workplace(to))
    print(out[-4000:])
    made = (glob.glob(f"{to}/.new/*.iso") or [""])[0]
    if code != 0 or not made:
        shutil.rmtree(f"{to}/.new", ignore_errors=True)
        text = "\n".join(ln.removeprefix("ERROR: ") for ln in out.splitlines() if re.search(r"ERROR|rror:|No space", ln))[-800:] or out[-800:]
        with open(STATUS, "w") as f:
            f.write(text)
        tell("The copy of the whole server didn't work", text)
        raise SystemExit(1)
    os.rename(made, f"{to}/{host}-{time.strftime('%Y-%m-%d-%H%M')}.iso")
    shutil.rmtree(f"{to}/.new", ignore_errors=True)
    try:
        keep = int(open("/etc/jpp/whole-keep").read())
    except (OSError, ValueError):
        keep = 2
    for f in sorted(x for x in os.listdir(to) if re.fullmatch(re.escape(host) + r"-\d{4}-\d\d-\d\d-\d{4}\.iso", x))[:-keep]:
        os.remove(f"{to}/{f}")
    with open(STATUS, "w") as f:
        f.write("")


HOOK = "/usr/share/rear/build/Debian/980_jpp.sh"
REPAIR = r"""# Written by j++ while it makes a copy of the whole server, and removed when that is done.
# At its start, the recovery system of rear 2.7 mounts /sys once more, over the one that systemd uses already.
# With the systemd of Debian 13, no service starts then, and nobody can log in.
sed -i -E 's#^( *)(mount -t (proc|sysfs|devtmpfs|devpts) .* (/[a-z/]+))$#\1grep -q " \4 " /proc/mounts 2>/dev/null || \2#' "$ROOTFS_DIR/etc/scripts/boot"
# On a server that also has a serial line, everything went only there. The last one named here is the one to type at.
case "$KERNEL_CMDLINE" in (*console=ttyS*) KERNEL_CMDLINE="$KERNEL_CMDLINE console=tty0" ;; esac
"""


def pack(to, work):
    """Runs rear, and stops it before a disk gets full: then nothing else on this server would work any more."""
    before, log = set(glob.glob(f"{work}/rear.*")), "/var/lib/jpp/whole.log"
    full = ""
    with open(HOOK, "w") as f:
        f.write(REPAIR)
    with open(log, "w") as f:
        p = subprocess.Popen(["rear", "-v", "mkbackup"], stdin=subprocess.DEVNULL, stdout=f, stderr=f, start_new_session=True, env=dict(os.environ, TMPDIR=work, LC_ALL="C.UTF-8"))
        while p.poll() is None and not full:
            time.sleep(1)
            full = next((d for d in (work, to) if shutil.disk_usage(d).free < min(1e9, shutil.disk_usage(d).total * 0.05)), "")
        if full:
            os.killpg(p.pid, signal.SIGTERM)
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
    os.remove(HOOK)
    mounts = open("/proc/mounts").read()
    for d in set(glob.glob(f"{work}/rear.*")) - before:
        if p.returncode != 0 and f" {d}/" not in mounts:
            shutil.rmtree(d, ignore_errors=True)
    out = open(log).read()
    return (1, f"ERROR: The disk of {full} was nearly full, so I stopped and tidied up. It needs more room, or a folder on another disk.") if full else (p.returncode, out)


def isos(ui):
    """[(file, size, when)] of the copies, the newest first."""
    to = folder(ui)
    ok, out = look(ui, "sh", "-c", f"ls -1t --time-style=+%s -l {q(to)}/*.iso 2>/dev/null", root=True) if to else (False, "")
    rows = [ln.split(None, 6) for ln in out.splitlines() if len(ln.split(None, 6)) == 7]
    return [(r[6], int(r[4]), int(r[5])) for r in rows]


@action("whole.list")
def show(ui, target=None):
    rows = isos(ui)
    wrong = last(ui) if os.path.exists(STATUS) else None
    auto = system.is_active("jpp-whole.timer") == "active"
    ui.page("Copies of the whole server", (table([(os.path.basename(f), system.gigabytes(s), time.strftime("%d %b %Y %H:%M", time.localtime(t))) for f, s, t in rows], ["Copy", "Size", "Made"], of=[Thing("wholecopy", f) for f, _, _ in rows]) + f"\n\nThey are in {folder(ui)}." if rows else "No copy yet. Type: copy the whole server") +
            (f"\n\nThe last try didn't work: {wrong}" if wrong else "") + ("\n\nA new one is made by itself." if auto else ""))


@action("whole.now")
def now(ui, target=None):
    if not folder(ui) or not system.have("rear"):
        ui.say("It isn't set up yet. Type: copy the whole server")
        return
    if ui.sure("Make a new copy of the whole server now?", ["It takes 5 to 60 minutes. The server goes on meanwhile."], 1):
        now_(ui)


@action("whole.auto")
@guided("Copy the whole server by itself", "How often")
def auto(ui, w, target=None, **said):
    if not folder(ui):
        ui.say("First make one by hand: copy the whole server")
        return
    if system.is_active("jpp-whole.timer") == "active":
        carry_out(ui, "No more copies of the whole server by themselves?", untimed("jpp-whole"), "A copy is only made when you say so.")
        return
    from .jobs import ask_when
    when = ask_when(w, "week", at="04:30")
    carry_out(ui, f"Copy the whole server {when.words}?", timed("jpp-whole", "Copies the whole server", SELF_LINE, calendar=when.calendar), f"The whole server is copied {when.words}, into {folder(ui)}.")


@action("whole.help")
def how(ui, target=None):
    rows = isos(ui)
    file = os.path.basename(rows[0][0]) if rows else "the .iso file"
    ui.page("Bring back the whole server", f"For a server that won't start any more, a new disk, or new hardware.\n\n1. Get {file} to another computer. Without that, it is lost with this server.\n\n2. On a real server: write it to a USB stick (with balenaEtcher or Rufus on Windows, or here: dd if={file if rows else 'NAME.iso'} of=/dev/sdX bs=4M), "
            "and start the server from the stick.\n   In a virtual machine: give the file to it as a CD, and start from the CD.\n   If the computer refuses to start from it: turn off Secure Boot in its settings.\n\n3. In the menu, choose: Recover " + socket.gethostname().split(".")[0] + "\n   With UEFI it has another name, and you have to pick it yourself:\n   Relax-and-Recover (BIOS or UEFI without Secure Boot)\n\n4. Log in as root. There is no password.\n\n5. Type:  rear recover\n   It asks a few things about the disks. Answer 1 is nearly always right.\n\n"
            "6. When it says that it is finished:  reboot\n   Take the stick or the CD out.\n\nEverything on the disks of that computer is erased. The new disks must be at least as big as the old ones.\n\nSingle files only? They are quicker from a normal backup: restore files")


@action("whole.remove")
@guided("Delete a copy of the whole server", "Which one")
def remove(ui, w, target=None, **said):
    rows = isos(ui)
    file = w.pick("Which one", [(f, f"{os.path.basename(f)}   {system.gigabytes(s)}") for f, s, _ in rows], given=target, empty="There is no copy.")
    carry_out(ui, f"Delete {os.path.basename(file)}?", [Run(f"rm -f {q(file)}")], "It is deleted.", ["It is the only one."] if len(rows) == 1 else [], level=2, name=os.path.basename(file), undoable=False)
