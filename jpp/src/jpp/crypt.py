"""Encrypted disks (LUKS). Without the password, or the key on this server, nobody can read them."""
import os
import re
import time

from . import system
from .steps import Put, Run, action, carry_out, guided, lines_of, look, need, new_folder, q, read, table
from .storage import disk_texts, erased, free_disks, fresh_folder, wipe
from .things import Thing
from .upkeep import RELOAD, blocks

TAB = "/etc/crypttab"
KEYS = "/etc/jpp/keys"
FILES = "/srv/encrypted"          # where the files are that act as a disk


def packages():
    more = " systemd-cryptsetup" if "Candidate: 2" in system.run(["apt-cache", "policy", "systemd-cryptsetup"])[1] else ""      # a package of its own since Debian 13
    return "cryptsetup" + more


def real(source):
    return os.path.realpath(f"/dev/disk/by-uuid/{source[5:].strip(chr(34))}") if source.startswith("UUID=") else source


def locked(ui):
    """Every encrypted disk: [{name, source, dev, open, folder, auto, system, size}]"""
    rows, flat = [], blocks()
    fstab = [ln.split() for ln in (read(ui, "/etc/fstab") or "").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    for ln in (read(ui, TAB) or "").splitlines():
        c = ln.split()
        if len(c) < 2 or c[0].startswith("#") or len(c) > 3 and "swap" in c[3].split(",") or c[2:3] == ["/dev/urandom"]:
            continue
        rows.append({"name": c[0], "source": c[1], "dev": real(c[1]), "auto": len(c) > 2 and c[2] not in ("none", "-") and "noauto" not in "".join(c[3:]), "key": c[2] if len(c) > 2 and c[2].startswith("/") else ""})
    for b in flat:
        if b["fstype"] == "crypto_LUKS" and b["name"] not in [r["dev"] for r in rows]:
            opened = next((os.path.basename(k["name"]) for k in b["kids"]), "")
            rows.append({"name": opened or os.path.basename(b["name"]), "source": f"UUID={b.get('uuid')}", "dev": b["name"], "auto": False, "key": "", "new": True})
    for r in rows:
        r["open"] = os.path.exists(f"/dev/mapper/{r['name']}")
        inside = [b for b in flat if b["name"] == f"/dev/mapper/{r['name']}"]
        under = [k.get("mountpoint") or "" for b in inside for k in [b, *b["kids"], *(g for k in b["kids"] for g in k.get("children") or [])]]
        r["folder"] = next((m for m in under if m), "") or next((c[1] for c in fstab if c[0] == f"/dev/mapper/{r['name']}"), "")
        if r["open"] and not r["folder"]:
            r["folder"] = system.run(["findmnt", "-no", "TARGET", "-S", f"/dev/mapper/{r['name']}"])[1].strip().split("\n")[0]
        r["system"] = any(m in ("/", "/usr", "/var", "/home", "/boot", "[SWAP]") for m in under)
        r["size"] = next((b["size"] for b in flat if b["name"] == r["dev"]), 0) or (os.path.getsize(r["dev"]) if os.path.isfile(r["dev"]) else 0)
    return rows


def state(r):
    return "open" if r["open"] else "locked"


def pick(ui, w, rows, given=None, empty="There is no encrypted disk. Type: encrypt a disk"):
    name = w.pick("Which one", list(zip([r["name"] for r in rows], lines_of([(r["name"], state(r), system.gigabytes(r["size"]), r["folder"]) for r in rows]))), given=given, empty=empty)
    return next(r for r in rows if r["name"] == name)


@action("crypt.list")
def crypt_list(ui, target=None):
    ui.page("Encrypted disks", table([(r["name"], state(r).upper() if not r["open"] else "open", system.gigabytes(r["size"]), r["folder"], "opens by itself" if r["auto"] else "asks for the password at the start" if r["system"] else "you open it with the password")
                                      for r in locked(ui)], ["Name", "", "Size", "Folder", ""], of=[Thing("locked", r["name"], open=r["open"], own=r["system"], auto=r["auto"], fresh=r.get("new", False)) for r in locked(ui)]) or
            "No encrypted disk yet. Type: encrypt a disk\n\nThe disk that Debian itself is on can only be encrypted while Debian is installed.")


@action("crypt.new")
@guided("Encrypt a disk", "Which disk", "Size", "Folder", "Password", "Open it")
def crypt_new(ui, w, target=None, **said):
    rows = free_disks()
    disk = w.pick("Which disk", list(zip([b["name"] for b in rows], disk_texts(rows))) + [("file", "A part of this disk (one big file)")], given=target)
    size = 0
    if disk == "file":
        st = os.statvfs("/srv")
        room = st.f_bavail * st.f_frsize / 1e9
        size = w.ask("Size", f"How big, in GB? {room:.0f} are free here:", str(max(1, min(10, int(room / 4)))), check=lambda t: None if re.fullmatch(r"\d+(\.\d+)?", t) and 0.05 <= float(t) < room - 1 else f"A number up to {room - 1:.0f}.")
    folder = w.ask("Folder", "It shows up in which folder?", "/secret" if not os.path.exists("/secret") else fresh_folder(), check=new_folder)
    word, made = w.password()
    how = w.pick("Open it", [("auto", "By itself at every start   (protects when somebody takes the disk away)"), ("hand", "Only when I type the password   (protects when somebody takes the whole server)")])
    if not need(ui, packages(), "cryptsetup encrypts disks.", "cryptsetup", lean=True):
        return
    base = re.sub(r"[^a-z0-9_-]", "", os.path.basename(folder.rstrip("/")).lower()) or "secret"
    taken = [r["name"] for r in locked(ui)]
    name = next(n for n in [base] + [f"{base}{i}" for i in range(2, 99)] if n not in taken and not os.path.exists(f"/dev/mapper/{n}"))
    plan, b = [], next((x for x in rows if x["name"] == disk), None)
    if b:
        plan.append(wipe([b]))
    else:
        disk = f"{FILES}/{name}.img"
        plan += [Run(f"install -d -m 700 {FILES}"), Run(f"[ ! -e {disk} ] && fallocate -l {int(float(size) * 1e9)} {disk} && chmod 600 {disk}", undo=f"rm -f {disk}")]
    plan += [Run(f"cryptsetup luksFormat -q --type luks2 --key-file - {disk}", data=word, timeout=600), Run(f"cryptsetup open --key-file - {disk} {name}", data=word, undo=f"cryptsetup close {name}")]
    ident = f"UUID=$(cryptsetup luksUUID {disk})" if b else disk
    if how == "auto":
        plan += [Run(f"install -d -m 700 {KEYS} && (umask 077; head -c 512 /dev/urandom > {KEYS}/{name}.key)", undo=f"rm -f {KEYS}/{name}.key", show=f"make the key {KEYS}/{name}.key"),
                 Run(f"cryptsetup luksAddKey -q --key-file - {disk} {KEYS}/{name}.key", data=word, timeout=600)]
    line = f"{name} {ident} {KEYS + '/' + name + '.key luks,nofail' if how == 'auto' else 'none luks,noauto'}"
    fstab = (read(ui, "/etc/fstab") or "").rstrip("\n")
    plan += [Run(f"cp -p {TAB} {TAB}.jpp 2>/dev/null || touch {TAB}.jpp; echo \"{line}\" >> {TAB}", undo=f"mv {TAB}.jpp {TAB}", show=f"add {name} to {TAB}"),
             Run(f"mkfs.ext4 -q -F /dev/mapper/{name}", timeout=3600), Run(f"mkdir -p {q(folder)}"),
             Put("/etc/fstab", f"{fstab}\n/dev/mapper/{name} {folder} ext4 defaults,{'nofail,x-systemd.device-timeout=30' if how == 'auto' else 'noauto'} 0 2\n"), RELOAD, Run(f"mount /dev/mapper/{name} {q(folder)}", undo=f"umount {q(folder)}")]
    after = "It opens by itself at every start." if how == "auto" else "After each start it is locked. Then type: open an encrypted disk"
    if carry_out(ui, f"Encrypt {os.path.basename(disk) if b else 'a part of this disk'}?", plan, f"It is ready, in {folder}. {after}",
                 (erased([b]) if b else [f"It takes {size} GB of this disk."]) + ["Nobody can bring the files back without the password, not even j++. Write it down in a safe place."], level=2 if b else 1, name=os.path.basename(disk), undoable=False):
        if made:
            ui.page("The password", f"The password of {name}:\n\n    {word}\n\nIt is shown only now. Write it down in a safe place: without it, everything on the disk is lost when this server breaks.")


@action("crypt.open")
@guided("Open an encrypted disk", "Which one", "Password", "Folder")
def crypt_open(ui, w, target=None, **said):
    r = pick(ui, w, [r for r in locked(ui) if not r["open"]], target, "No encrypted disk is locked.")
    word = w.ask("Password", f"The password of {r['name']}:", secret=True)
    folder = r["folder"] or w.ask("Folder", "It shows up in which folder?", f"/mnt/{r['name']}", check=new_folder)
    if not need(ui, packages(), "cryptsetup opens encrypted disks.", "cryptsetup", lean=True):
        return
    plan = [Run(f"cryptsetup open --key-file - {r['dev']} {r['name']}", data=word, undo=f"cryptsetup close {r['name']}", explain=wrong), Run("udevadm settle --timeout=5", fine=True), Run(f"mkdir -p {q(folder)}")]
    plan.append(Run(f"findmnt {q(folder)} >/dev/null || mount /dev/mapper/{r['name']} {q(folder)}", show=f"mount /dev/mapper/{r['name']} {q(folder)}", explain=lambda out: "There is a volume group on it. Its volumes are in the list: volume groups" if "LVM2_member" in out else None))
    carry_out(ui, f"Open {r['name']}?", plan, f"{r['name']} is open, in {folder}.", ask=False, undo_what=f"{r['name']} is locked again")


def wrong(out):
    return "That isn't the password." if re.search(r"No key available|Keyslot .* open failed|No usable keyslot", out) else None


def busy(ui, folder):
    ok, out = look(ui, "sh", "-c", f"find /proc/[0-9]*/fd /proc/[0-9]*/cwd -maxdepth 1 -lname {q(folder + '*')} 2>/dev/null | cut -d/ -f3 | sort -u", root=True)
    return sorted({system.run(["ps", "-o", "comm=", "-p", p])[1].strip() for p in out.split() if p.isdigit()} - {""})


def closing(ui, r):
    """The steps that lock it, or None when somebody still uses it."""
    if r["system"]:
        ui.say("The server itself runs on it. It is locked when the server is off.", bad=True)
        return None
    mounted = system.run(["findmnt", "-no", "TARGET", "-S", f"/dev/mapper/{r['name']}"])[1].split()
    names = sorted({n for f in mounted for n in busy(ui, f)})
    if names:
        ui.say(f"{', '.join(names)} still uses {mounted[0]}. Close that first, and then try again.", bad=True)
        return None
    unit = f"$(systemd-escape --template=systemd-cryptsetup@.service {r['name']})"            # opened by the system at the start: it has to know, too
    return [Run(f"sync; umount {q(f)}") for f in mounted] + [Run(f"systemctl stop \"{unit}\" 2>/dev/null; [ ! -e /dev/mapper/{r['name']} ] || cryptsetup close {r['name']}", show=f"cryptsetup close {r['name']}")]


@action("crypt.close")
@guided("Lock an encrypted disk", "Which one")
def crypt_close(ui, w, target=None, **said):
    r = pick(ui, w, [r for r in locked(ui) if r["open"]], target, "No encrypted disk is open.")
    plan = closing(ui, r)
    if plan:
        carry_out(ui, f"Lock {r['name']}?", plan, f"{r['name']} is locked. Nobody can read it now. To open it again, type: open an encrypted disk", ["At the next start it opens by itself again."] if r["auto"] else [], ask=False, undoable=False)


def two_words(line):
    """A shell line that gets two passwords, one per line, and has them in the files $d/a and $d/b, which only live in memory."""
    return f"umask 077; d=$(mktemp -d /run/jpp-XXXXXX) || exit 1; IFS= read -r a; IFS= read -r b; printf %s \"$a\" > $d/a; printf %s \"$b\" > $d/b; {line}; c=$?; rm -f $d/a $d/b; rmdir $d; exit $c"


@action("crypt.password")
@guided("Change the password of an encrypted disk", "Which one", "Old password", "New password")
def crypt_password(ui, w, target=None, **said):
    r = pick(ui, w, locked(ui), target)
    old = w.ask("Old password", "The password it has now:", secret=True)
    new, made = w.password("New password")
    if carry_out(ui, f"Change the password of {r['name']}?", [Run(two_words(f"cryptsetup luksChangeKey -q --key-file $d/a {r['dev']} $d/b"), data=f"{old}\n{new}\n", show=f"cryptsetup luksChangeKey {r['dev']}", explain=wrong, timeout=600)],
                 f"{r['name']} has the new password.", ["The old one no longer works."], undoable=False) and made:
        ui.page("The password", f"The new password of {r['name']}:\n\n    {new}\n\nIt is shown only now. Write it down in a safe place.")


@action("crypt.auto")
@guided("Open it at every start", "Which one", "How", "Password")
def crypt_auto(ui, w, target=None, **said):
    r = pick(ui, w, [r for r in locked(ui) if not r["system"]], target, "There is no encrypted disk that could open by itself. The one Debian itself is on always asks at the start.")
    key, tab, fstab = f"{KEYS}/{r['name']}.key", read(ui, TAB) or "", read(ui, "/etc/fstab") or ""
    rest = "".join(ln for ln in tab.splitlines(True) if ln.split()[:1] != [r["name"]])
    if r["auto"]:
        plan = [Put(TAB, f"{rest.rstrip()}\n{r['name']} {r['source']} none luks,noauto\n".lstrip()), Put("/etc/fstab", re.sub(rf"(?m)^(/dev/mapper/{re.escape(r['name'])}\s+\S+\s+\S+\s+)\S+", r"\1defaults,noauto", fstab)), RELOAD,
                Run(f"cryptsetup luksRemoveKey -q {r['dev']} {r['key'] or key} && rm -f {r['key'] or key}")]
        carry_out(ui, f"Only open {r['name']} with the password?", plan, f"From now on, {r['name']} is locked after each start. Then type: open an encrypted disk", ["The key on this server is deleted. Do you still know the password? Without it, everything on the disk is lost."], undoable=False)
        return
    word = w.ask("Password", f"The password of {r['name']}:", secret=True)
    folder = r["folder"] or f"/mnt/{r['name']}"
    line = f"/dev/mapper/{r['name']} {folder} ext4 defaults,nofail,x-systemd.device-timeout=30 0 2\n"
    known = re.sub(rf"(?m)^(/dev/mapper/{re.escape(r['name'])}\s+\S+\s+\S+\s+)\S+", r"\1defaults,nofail,x-systemd.device-timeout=30", fstab) if f"/dev/mapper/{r['name']} " in fstab else f"{fstab.rstrip()}\n{line}"
    plan = [Run(f"install -d -m 700 {KEYS} && (umask 077; head -c 512 /dev/urandom > {key})", undo=f"rm -f {key}", show=f"make the key {key}"),
            Run(f"cryptsetup luksAddKey -q --key-file - {r['dev']} {key}", data=word, timeout=600, undo=f"cryptsetup luksRemoveKey -q {r['dev']} {key}", explain=wrong),
            Put(TAB, f"{rest.rstrip()}\n{r['name']} {r['source']} {key} luks,nofail\n".lstrip()), Run(f"mkdir -p {q(folder)}"), Put("/etc/fstab", known), RELOAD]
    carry_out(ui, f"Open {r['name']} by itself at every start?", plan, f"{r['name']} opens by itself at every start, in {folder}.", ["The key for it is kept on the disk of this server. Who takes the whole server can then read it too."])


@action("crypt.header")
@guided("Save the start of an encrypted disk", "Which one", "Folder")
def crypt_header(ui, w, target=None, **said):
    r = pick(ui, w, locked(ui), target)
    folder = w.path("Folder", "Into which folder? Best on another disk:", "folder")
    file = f"{folder.rstrip('/')}/{r['name']}-header-{time.strftime('%Y-%m-%d')}.img"
    if os.path.exists(file):
        ui.say(f"{file} is there already.", bad=True)
        return
    carry_out(ui, f"Save the start of {r['name']}?", [Run(f"cryptsetup luksHeaderBackup {r['dev']} --header-backup-file {q(file)} && chmod 600 {q(file)}", undo=f"rm -f {q(file)}")], f"It is in {file}. Copy it to another computer.",
              ["The start of the disk holds what the password opens. When it breaks, the password alone doesn't help any more.", "The old password still opens this copy, also after you changed it."])


@action("crypt.remove")
@guided("Erase an encrypted disk", "Which one")
def crypt_remove(ui, w, target=None, **said):
    r = pick(ui, w, [r for r in locked(ui) if not r["system"]], target, "There is no encrypted disk that can be erased.")
    plan = closing(ui, r) if r["open"] else []
    if plan is None:
        return
    tab, fstab = read(ui, TAB) or "", read(ui, "/etc/fstab") or ""
    plan += [Put(TAB, "".join(ln for ln in tab.splitlines(True) if ln.split()[:1] != [r["name"]])), Put("/etc/fstab", "".join(ln for ln in fstab.splitlines(True) if ln.split()[:1] != [f"/dev/mapper/{r['name']}"])), RELOAD,
             Run(f"cryptsetup erase -q {r['dev']}; {'rm -f ' + r['dev'] if os.path.isfile(r['dev']) or r['dev'].startswith(FILES) else 'wipefs -a -q ' + r['dev'] + '; udevadm trigger --settle ' + r['dev'] + ' 2>/dev/null; true'}")] + ([Run(f"rm -f {r['key']}")] if r["key"].startswith(KEYS) else [])
    carry_out(ui, f"Erase {r['name']}?", plan, f"{r['name']} is erased.", [f"Everything on it{' (' + r['folder'] + ')' if r['folder'] else ''} is lost for good, also for somebody with the password."], level=2, name=r["name"], undoable=False)
