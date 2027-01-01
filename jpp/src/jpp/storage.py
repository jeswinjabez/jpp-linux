"""Files and storage: several disks as one. RAID (mdadm), volume groups (LVM), ZFS and Btrfs."""
import glob
import json
import os
import re

from . import system
from .steps import Put, Run, action, carry_out, guided, lines_of, look, need, new_folder, q, read, table
from .things import Thing
from .upkeep import RELOAD, blocks, in_use

is_short = r"[a-z][a-z0-9_-]{0,20}"


def free_disks():
    """Disks that nothing uses, the empty ones first."""
    flat = blocks()
    rows = [b for b in flat if b["type"] in ("disk", "loop") and b["size"] > 1e7 and not in_use(b, flat) and str(b.get("ro")) not in ("1", "True")]
    return sorted(rows, key=lambda b: bool(b["kids"] or b["fstype"]))


def disk_texts(rows):
    return lines_of([(os.path.basename(b["name"]), system.gigabytes(b["size"]), "EMPTY" if not b["kids"] and not b["fstype"] else "has something on it", (b.get("model") or "").strip()) for b in rows])


def pick_disks(ui, w, least, hint=""):
    """More than one disk, typed with spaces between them."""
    rows = free_disks()
    short = [os.path.basename(b["name"]) for b in rows]
    if len(rows) < least:
        ui.say(f"This needs {least} free disk{'s' * (least > 1)}. " + (f"There is only {', '.join(short)}." if short else "There is none. In a virtual machine, add them there first."), bad=True)
        return None
    listed = ", ".join(f"{n} ({system.gigabytes(b['size'])}{'' if not b['kids'] and not b['fstype'] else ', has something on it'})" for n, b in zip(short, rows))
    text = w.ask("Which disks", f"Which disks? With spaces between them. Free: {listed}. {hint}".strip(), " ".join(short) if len(short) == least else "",
                 check=lambda t: f"At least {least}, please." if len(set(t.split())) < least else next((f"{x} isn't in the list." for x in t.replace("/dev/", "").split() if x not in short), None))
    names = list(dict.fromkeys(text.replace("/dev/", "").split()))
    return [next(b for b in rows if os.path.basename(b["name"]) == n) for n in names]


def erased(disks):
    full = [os.path.basename(b["name"]) for b in disks if b["kids"] or b["fstype"]]
    return [f"Everything on {', '.join(os.path.basename(b['name']) for b in disks)} is erased for good."] + ([f"Careful: there is something on {', '.join(full)} now."] if full else ["They are empty." if len(disks) > 1 else "It is empty."])


def wipe(disks):
    names = " ".join(b["name"] for b in disks)
    return Run(f"for d in {names}; do wipefs -a -q ${{d}}* 2>/dev/null; wipefs -a -q $d || exit 1; done; udevadm settle --timeout=10; true", show=f"wipefs -a {names}")


def in_fstab(ui, dev, folder, kind="ext4"):
    old = (read(ui, "/etc/fstab") or "").rstrip("\n")
    return [Run(f"mkdir -p {q(folder)}"), Put("/etc/fstab", f"{old}\n{dev} {folder} {kind} defaults,nofail 0 2\n"), RELOAD, Run(f"mount {q(folder)}", undo=f"umount {q(folder)}")]


def out_of_fstab(ui, folder):
    text = read(ui, "/etc/fstab") or ""
    left = "".join(ln for ln in text.splitlines(True) if ln.split()[1:2] != [folder] or ln.startswith("#"))
    return [Put("/etc/fstab", left), RELOAD] if left != text else []


def fresh_folder():
    return "/data" if not os.path.exists("/data") else next(f"/data{n}" for n in range(2, 99) if not os.path.exists(f"/data{n}"))


# ---------- RAID ----------

LEVELS = {"1": (2, "Mirror (RAID 1)   every disk has everything. One may break"), "5": (3, "RAID 5   the room of all but one. One may break"), "6": (4, "RAID 6   the room of all but two. Two may break"),
          "10": (4, "RAID 10   half the room, fast. One of each pair may break"), "0": (2, "RAID 0   all the room, fast. One breaks and EVERYTHING is gone")}


def raids(ui):
    """[{name, level, size, state, disks: [(disk, ok)], folder, progress}]"""
    out, text = [], read(ui, "/proc/mdstat") or ""
    flat = blocks()
    for m in re.finditer(r"(?m)^(md\S+) : (\S+)(?: \([\w-]+\))? (?:(raid\d+|linear) )?(.*)\n((?:\s+.*\n)*)", text):
        name, state, level, disks, rest = m.groups()
        members = [(d, "(F)" not in flags) for d, flags in re.findall(r"(\w+)\[\d+\]((?:\(\w\))*)", disks)]
        want = re.search(r"\[(\d+)/(\d+)\]", rest)
        step = re.search(r"(recovery|resync|reshape|check)\s*=\s*([\d.]+)%.*?finish=([\d.]+)min", rest)
        b = next((b for b in flat if b["name"] == f"/dev/{name}"), {})
        out.append({"name": name, "level": (level or "").removeprefix("raid"), "size": b.get("size", 0), "folder": b.get("mountpoint") or "", "disks": members, "active": state == "active",
                    "missing": int(want.group(1)) - int(want.group(2)) if want else 0, "step": (step.group(1), float(step.group(2)), float(step.group(3))) if step else None})
    return out


def raid_state(r):
    if not r["active"]:
        return "NOT RUNNING"
    if r["step"]:
        what = {"recovery": "copying to the new disk", "resync": "first copy", "reshape": "growing", "check": "checking"}[r["step"][0]]
        left = r["step"][2]
        return f"{what}, {r['step'][1]:.0f}%, about {left / 60:.0f} hours left" if left > 90 else f"{what}, {r['step'][1]:.0f}%, about {left:.0f} minutes left"
    return f"{r['missing']} DISK{'S' * (r['missing'] > 1)} MISSING" if r["missing"] else "fine"


@action("raid.list")
def raid_list(ui, target=None):
    rows = raids(ui)
    ui.page("RAID", table([(r["name"], f"RAID {r['level']}", system.gigabytes(r["size"]), raid_state(r), r["folder"], " ".join(d + ("" if ok else " (BROKEN)") for d, ok in r["disks"])) for r in rows], ["Name", "", "Size", "State", "Folder", "Disks"],
                          of=lambda r: Thing("raid", r[0])) or "No RAID yet. With one, a broken disk doesn't stop the server. Type: join disks to a raid")


@action("raid.new")
@guided("Join disks to a RAID", "How", "Which disks", "Folder")
def raid_new(ui, w, target=None, **said):
    given = next(iter(re.findall(r"raid ?(10|0|1|5|6)\b", getattr(ui, "typed", "").lower())), None)
    level = w.pick("How", [(k, v[1]) for k, v in LEVELS.items()], given=given)
    disks = pick_disks(ui, w, LEVELS[level][0], "They should have the same size.")
    if not disks:
        return
    if level == "10" and len(disks) % 2:
        ui.say("RAID 10 needs an even number of disks.", bad=True)
        return
    folder = w.ask("Folder", "It shows up in which folder?", fresh_folder(), check=new_folder)
    if not need(ui, "mdadm", "mdadm makes and watches RAIDs.", lean=True):
        return
    n, small = len(disks), min(b["size"] for b in disks)
    room = small * {"0": n, "1": 1, "5": n - 1, "6": n - 2, "10": n // 2}[level]
    name = next(f"md{i}" for i in range(20) if not os.path.exists(f"/dev/md{i}"))
    dev, names = f"/dev/{name}", " ".join(b["name"] for b in disks)
    conf = "/etc/mdadm/mdadm.conf"
    plan = [wipe(disks), Run(f"mdadm --create {dev} --run --quiet --level={level} --raid-devices={n} --metadata=1.2 --bitmap={'none' if level == '0' else 'internal'} --homehost=any {names}", undo=f"mdadm --stop {dev}; mdadm --zero-superblock {names}"),
            Run(f"mkfs.ext4 -q -F {dev}", timeout=3600), Run(f"cp -p {conf} {conf}.jpp && mdadm --detail --brief {dev} >> {conf}", undo=f"mv {conf}.jpp {conf}"),
            Run("update-initramfs -u >/dev/null 2>&1", fine=True, show="update-initramfs -u", timeout=900), Run("systemctl enable -q --now mdmonitor", fine=True)]
    plan.append(Run(f"u=$(blkid -s UUID -o value {dev}) && mkdir -p {q(folder)} && cp -p /etc/fstab /etc/fstab.jpp && echo \"UUID=$u {folder} ext4 defaults,nofail 0 2\" >> /etc/fstab && systemctl daemon-reload && mount {q(folder)}",
                    undo=f"umount {q(folder)}; mv /etc/fstab.jpp /etc/fstab; systemctl daemon-reload", show=f"connect it to {folder}, also after a restart"))
    if carry_out(ui, f"Make a RAID {level} of {n} disks?", plan, f"The RAID is ready, in {folder}. It has {system.gigabytes(room)}. The first copy goes on in the background: show the raid", erased(disks) + ["RAID is no backup: what you delete is deleted on all disks."],
                 level=2, name=name, undoable=False):
        ui.say(f"The RAID is ready, in {folder}. When a disk breaks, the alerts tell you (when they are set up).")


def pick_raid(ui, w, given=None):
    rows = raids(ui)
    name = w.pick("Which RAID", list(zip([r["name"] for r in rows], lines_of([(r["name"], f"RAID {r['level']}", system.gigabytes(r["size"]), raid_state(r), r["folder"]) for r in rows]))), given=given, empty="There is no RAID yet.")
    return next(r for r in rows if r["name"] == name)


@action("raid.replace")
@guided("Replace a disk of a RAID", "Which RAID", "Old disk", "New disk")
def raid_replace(ui, w, target=None, **said):
    r = pick_raid(ui, w, target)
    if r["level"] == "0":
        ui.say("In a RAID 0, no disk can be replaced: each has a part that no other has. Copy the files away while it still works.", bad=True)
        return
    broken = [d for d, ok in r["disks"] if not ok]
    old = w.pick("Old disk", [(d, f"{d}   {'fine' if ok else 'BROKEN'}") for d, ok in r["disks"]] + ([("", "None, one is missing already")] if r["missing"] and not broken else []), given=broken[0] if broken else None)
    rows = [b for b in free_disks()]
    new = w.pick("New disk", list(zip([b["name"] for b in rows], disk_texts(rows))), empty="There is no free disk for it. Put the new one in first.")
    b = next(x for x in rows if x["name"] == new)
    members = [x for x in blocks() if os.path.basename(x["name"]) in [d for d, _ in r["disks"]]]
    if members and b["size"] < min(x["size"] for x in members):
        ui.say(f"That disk is too small. It needs at least {system.gigabytes(min(x['size'] for x in members))}.", bad=True)
        return
    dev = f"/dev/{r['name']}"
    good = old and old not in broken and not r["missing"]
    plan = [wipe([b]), Run(f"mdadm {dev} --add {new}")]
    if good:                                                # it copies first, and only then lets go of the old one
        plan.append(Run(f"mdadm {dev} --replace /dev/{old} --with {new}"))
        plan.append(Run(f"systemd-run --collect --quiet --unit=jpp-let-go-{old} sh -c 'mdadm --wait {dev}; mdadm {dev} --remove /dev/{old} && mdadm --zero-superblock /dev/{old}'", fine=True, show=f"let go of {old} when the copy is done"))
    elif old:
        plan.insert(0, Run(f"mdadm {dev} --fail /dev/{old} 2>/dev/null; mdadm {dev} --remove /dev/{old} && timeout 30 mdadm --zero-superblock /dev/{old}", fine=True))
    carry_out(ui, f"Put {os.path.basename(new)} into {r['name']}{f' instead of {old}' if old else ''}?", plan, f"{os.path.basename(new)} gets its copy now. That takes hours with big disks, and everything goes on meanwhile. To see it: show the raid",
              erased([b]) + ([f"{old} stays in use until the copy is done. Then the RAID lets go of it, and you can take it out."] if good else []), level=2, name=os.path.basename(new), undoable=False)


@action("raid.check")
@guided("Check a RAID", "Which RAID")
def raid_check(ui, w, target=None, **said):
    r = pick_raid(ui, w, target)
    if r["step"]:
        ui.say(f"{r['name']} is busy: {raid_state(r)}.")
        return
    bad = system_text(f"/sys/block/{r['name']}/md/mismatch_cnt").strip()
    carry_out(ui, f"Check {r['name']}?", [Run(f"echo check > /sys/block/{r['name']}/md/sync_action", undo=f"echo idle > /sys/block/{r['name']}/md/sync_action")], "The check runs in the background: show the raid",
              ["It reads all disks and compares them. That takes hours with big disks, and the server is a bit slower.", f"The last check found {bad} differences." if bad and bad != "0" else ""])


def system_text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


@action("raid.remove")
@guided("Take a RAID apart", "Which RAID")
def raid_remove(ui, w, target=None, **said):
    r = pick_raid(ui, w, target)
    dev, disks = f"/dev/{r['name']}", " ".join(f"/dev/{d}" for d, _ in r["disks"])
    if any(b["parent"] == dev for b in blocks()):
        ui.say(f"There are volumes on {r['name']}. Remove those first.", bad=True)
        return
    if r["folder"] in ("/", "/boot", "/usr", "/var", "/home"):
        ui.say("The server itself runs on it.", bad=True)
        return
    conf = "/etc/mdadm/mdadm.conf"
    plan = ([Run(f"umount {q(r['folder'])}")] + out_of_fstab(ui, r["folder"]) if r["folder"] else []) + [
        Run(f"u=$(mdadm --detail --export {dev} | sed -n 's/^MD_UUID=//p'); mdadm --stop {dev} && mdadm --zero-superblock {disks}; [ -z \"$u\" ] || sed -i \"/$u/d\" {conf}", show=f"mdadm --stop {dev}; mdadm --zero-superblock {disks}"),
        Run("update-initramfs -u >/dev/null 2>&1", fine=True, show="update-initramfs -u", timeout=900)]
    carry_out(ui, f"Take {r['name']} apart?", plan, f"{r['name']} is gone, and its disks are free.", [f"Everything on it{' (' + r['folder'] + ')' if r['folder'] else ''} is lost for good."], level=2, name=r["name"], undoable=False)


# ---------- LVM ----------

def megs(gigabytes):
    """LVM only takes whole pieces."""
    return max(4, int(float(gigabytes) * 1e9 / 2**20))


def lvm(ui, what, fields):
    ok, out = look(ui, what, "--reportformat", "json", "--units", "b", "--nosuffix", "-o", fields, root=True)
    try:
        rows = json.loads(out[out.index("{"):])["report"][0]
        return next(iter(rows.values()))
    except (ValueError, LookupError, StopIteration):
        return []


def volumes(ui):
    if not system.have("lvs"):
        return []
    flat = {b["name"]: b for b in blocks()}
    rows = []
    for r in lvm(ui, "lvs", "vg_name,lv_name,lv_size,lv_dm_path,lv_attr,origin"):
        b = flat.get(r["lv_dm_path"], {})
        rows.append({"group": r["vg_name"], "name": r["lv_name"], "size": int(r["lv_size"]), "dev": r["lv_dm_path"], "folder": b.get("mountpoint") or "", "kind": b.get("fstype") or "", "snap": r.get("origin") or ""})
    return rows


def groups(ui):
    return lvm(ui, "vgs", "vg_name,vg_size,vg_free,pv_count") if system.have("vgs") else []


@action("lvm.list")
def lvm_list(ui, target=None):
    gs, vs = groups(ui), volumes(ui)
    text = table([(g["vg_name"], system.gigabytes(int(g["vg_size"])), f"{system.gigabytes(int(g['vg_free']))} free", f"{g['pv_count']} disk{'s' * (int(g['pv_count']) != 1)}") for g in gs], ["Group", "Size", "", ""], of="volgroup")
    if vs:
        text += "\n\n## Volumes\n\n" + table([(v["name"], v["group"], system.gigabytes(v["size"]), v["folder"] or ("a snapshot of " + v["snap"] if v["snap"] else "not connected"), v["kind"]) for v in vs], ["Volume", "Group", "Size", "Folder", ""],
                                             of=[Thing("lvolume", f"{v['group']}/{v['name']}", folder=v["folder"]) for v in vs])
    ui.page("Volume groups (LVM)", text or "No volume group yet. It puts disks together, and you cut volumes out of it that can grow later. Type: make a volume group")


@action("lvm.new")
@guided("Make a volume group", "Which disks", "Name")
def lvm_new(ui, w, target=None, **said):
    disks = pick_disks(ui, w, 1)
    if not disks:
        return
    have = [g["vg_name"] for g in groups(ui)]
    name = w.ask("Name", "A name for the group:", "data" if "data" not in have else "", check=lambda t: (None if re.fullmatch(is_short, t) else "Small letters, digits, - and _ only.") or (f"There is a group {t} already." if t in have else None))
    if not need(ui, "lvm2", "lvm2 makes volume groups.", "vgcreate", lean=True):
        return
    names = " ".join(b["name"] for b in disks)
    if carry_out(ui, f"Make the volume group {name}?", [wipe(disks), Run(f"pvcreate -q -y {names}"), Run(f"vgcreate -q {name} {names}")], f"The group {name} is there. Next: make a volume in {name}",
                 erased(disks) + ["When one of these disks breaks, the volumes on it are lost. Against that, make a RAID first." if len(disks) > 1 else ""], level=2, name=name, undoable=False):
        return


@action("lvm.volume")
@guided("Make a volume", "Which group", "Name", "Size", "Folder")
def lvm_volume(ui, w, target=None, **said):
    gs = [g for g in groups(ui) if int(g["vg_free"]) > 5e6]
    group = w.pick("Which group", [(g["vg_name"], f"{g['vg_name']}   {system.gigabytes(int(g['vg_free']))} free") for g in gs], given=said.get("name") or target, empty="There is no volume group with free room. Type: make a volume group")
    have = [v["name"] for v in volumes(ui) if v["group"] == group]
    name = w.ask("Name", "A name for the volume, like backups:", check=lambda t: (None if re.fullmatch(is_short, t) else "Small letters, digits, - and _ only.") or (f"There is a volume {t} already." if t in have else None))
    free = int(next(g["vg_free"] for g in gs if g["vg_name"] == group))
    size = w.ask("Size", f"How big, in GB? {free / 1e9:.1f} are free. \"all\" takes everything:", "all" if free < 2e9 else f"{max(1, int(free / 2e9))}",
                 check=lambda t: None if t == "all" or re.fullmatch(r"\d+(\.\d+)?", t) and 0.01 <= float(t) <= free / 1e9 else f"A number up to {free / 1e9:.1f}, or all.")
    folder = w.ask("Folder", "It shows up in which folder?", f"/{name}" if not os.path.exists(f"/{name}") else fresh_folder(), check=new_folder)
    dev = f"/dev/{group}/{name}"
    plan = [Run(f"lvcreate -q -y -W y {'-l 100%FREE' if size == 'all' else f'-L {megs(size)}m'} -n {name} {group}", undo=f"lvremove -q -f {group}/{name}"), Run(f"mkfs.ext4 -q -F {dev}", timeout=3600),
            *in_fstab(ui, dev, folder)]
    carry_out(ui, f"Make the volume {name}?", plan, f"The volume {name} is ready, in {folder}. It can grow later: make a volume bigger", [f"{'All the free room' if size == 'all' else size + ' GB'} of the group {group}."])


def pick_volume(ui, w, given=None, snaps=False):
    rows = [v for v in volumes(ui) if snaps or not v["snap"]]
    keys = [f"{v['group']}/{v['name']}" for v in rows]
    given = given if given in keys else next((k for k in keys if k.split("/")[1] == given), None)
    key = w.pick("Which volume", list(zip(keys, lines_of([(v["name"], v["group"], system.gigabytes(v["size"]), v["folder"] or "not connected") for v in rows]))), given=given, empty="There is no volume yet. Type: make a volume")
    return next(v for v in rows if f"{v['group']}/{v['name']}" == key)


@action("lvm.grow")
@guided("Make a volume bigger", "Which volume", "How much")
def lvm_grow(ui, w, target=None, **said):
    v = pick_volume(ui, w, target)
    free = int(next(g["vg_free"] for g in groups(ui) if g["vg_name"] == v["group"]))
    if free < 5e6:
        ui.say(f"The group {v['group']} has no free room. Give it another disk first: add a disk to a volume group", bad=True)
        return
    size = w.ask("How much", f"How many GB more? {free / 1e9:.1f} are free. \"all\" takes everything:", "all", check=lambda t: None if t == "all" or re.fullmatch(r"\d+(\.\d+)?", t) and 0.01 <= float(t) <= free / 1e9 else f"A number up to {free / 1e9:.1f}, or all.")
    carry_out(ui, f"Make {v['name']} bigger?", [Run(f"lvextend -q -r {'-l +100%FREE' if size == 'all' else f'-L +{megs(size)}m'} {v['group']}/{v['name']}", timeout=1800)], f"{v['name']} is bigger now.",
              ["Its files stay, and it can be used meanwhile. Making it smaller again takes longer: nobody may use it then."], undoable=False)


def smallest(out):
    """How many blocks the files need, as resize2fs -P says, or None."""
    m = re.search(r"(?m)^[^:\n]+:\s+(\d+)\s*$", out)
    return int(m.group(1)) if m else None


@action("lvm.shrink")
@guided("Make a volume smaller", "Which volume", "New size")
def lvm_shrink(ui, w, target=None, **said):
    v = pick_volume(ui, w, target)
    key, dev, folder = f"{v['group']}/{v['name']}", v["dev"], v["folder"]
    if v["snap"]:
        ui.say(f"{v['name']} is a snapshot. Remove it instead.", bad=True)
        return
    if not v["kind"]:                       # what udev knows can be old: look at the volume itself
        v["kind"] = look(ui, "blkid", "-p", "-s", "TYPE", "-o", "value", dev, root=True)[1].strip()
    if v["kind"] not in ("ext2", "ext3", "ext4"):
        ui.say(f"A volume with {v['kind'] or 'nothing j++ knows on it'} can't be made smaller. Only ext4 can. Make a smaller new one, and copy the files there.", bad=True)
        return
    if folder in ("/", "/usr", "/var", "/boot", "/home", "[SWAP]"):
        ui.say(f"The server itself runs on {folder}. That can only be made smaller when the server is started from a CD or a stick.", bad=True)
        return
    ok, out = look(ui, "resize2fs", "-P", dev, root=True, timeout=120)
    block = re.search(r"Block size:\s+(\d+)", look(ui, "dumpe2fs", "-h", dev, root=True)[1])
    least = smallest(out)
    if not ok or not least or not block:
        ui.fail(f"I can't find out how small {v['name']} may get", out)
        return
    least = least * int(block.group(1)) * 1.1 / 1e9 + 0.05           # a bit of room, so that it works
    now = v["size"] / 1e9
    if least >= now * 0.98:
        ui.say(f"{v['name']} is as small as it can get: its files need {least:.1f} of {now:.1f} GB.")
        return
    size = w.ask("New size", f"How many GB in all? It has {now:.1f}, and its files need at least {least:.1f}:", given=said.get("size"), check=lambda t: None if re.fullmatch(r"\d+(\.\d+)?", t) and least <= float(t) < now else f"A number from {least:.1f} to {now:.1f}, please.")
    busy = " ".join(look(ui, "fuser", "-m", dev, root=True)[1].split(":")[-1].split()) if folder else ""
    users = look(ui, "ps", "-o", "comm=", "-p", ",".join(re.findall(r"\d+", busy)))[1].split() if re.findall(r"\d+", busy) else []
    plan = [Run(f"umount {q(folder)}", undo=f"mount {q(folder)}", explain=lambda out: "A program still uses it." if "busy" in out else None) if folder else None, Run(f"e2fsck -f -y {q(dev)}; [ $? -le 2 ]", show=f"e2fsck -f -y {dev}", timeout=7200),
            Run(f"resize2fs {q(dev)} {int((float(size) * 1e9 - 20e6) / 1024)}K && lvreduce -q -y -f -L {int(float(size) * 1e9 / 1024)}K {q(key)} && resize2fs {q(dev)}", show=f"resize2fs {dev} {size}G; lvreduce -L {size}G {key}", timeout=7200),
            Run(f"mount {q(folder)}") if folder else None]
    carry_out(ui, f"Make {v['name']} smaller?", plan, f"{v['name']} has {size} GB now. Its group {v['group']} has the rest", [f"From {now:.1f} to {size} GB. Its files stay. But when the power fails meanwhile, they can be lost: make a backup first."]
              + ([f"Nobody can use {folder} until it is done."] if folder else []) + ([f"These programs use it now, so it may not work: {', '.join(dict.fromkeys(users))}"] if users else []), level=2, name=v["name"], undoable=False)


@action("lvm.adddisk")
@guided("Add a disk to a volume group", "Which group", "Which disks")
def lvm_adddisk(ui, w, target=None, **said):
    gs = groups(ui)
    group = w.pick("Which group", [(g["vg_name"], f"{g['vg_name']}   {system.gigabytes(int(g['vg_size']))}, {system.gigabytes(int(g['vg_free']))} free") for g in gs], given=target, empty="There is no volume group yet.")
    disks = pick_disks(ui, w, 1)
    if not disks:
        return
    names = " ".join(b["name"] for b in disks)
    carry_out(ui, f"Give the group {group} {'these disks' if len(disks) > 1 else 'this disk'}?", [wipe(disks), Run(f"pvcreate -q -y {names}"), Run(f"vgextend -q {group} {names}")],
              f"{group} has more room now. Next: make a volume bigger", erased(disks), level=2, name=os.path.basename(disks[0]["name"]), undoable=False)


@action("lvm.remove")
@guided("Remove a volume or a group", "Which one")
def lvm_remove(ui, w, target=None, **said):
    vs, gs = volumes(ui), groups(ui)
    rows = [(f"{v['group']}/{v['name']}", f"The volume {v['name']} of {v['group']}   {system.gigabytes(v['size'])}   {v['folder']}") for v in vs if v["folder"] not in ("/", "/usr", "/var", "/home", "/boot", "/tmp", "[SWAP]")]
    rows += [(g["vg_name"], f"The empty group {g['vg_name']}") for g in gs if not any(v["group"] == g["vg_name"] for v in vs)]
    key = w.pick("Which one", rows, given=target, empty="There is none that can be removed. What the server itself runs on isn't in the list.")
    if "/" not in key:
        carry_out(ui, f"Remove the group {key}?", [Run(f"d=$(pvs --noheadings -o pv_name -S vg_name={key}); vgremove -q -f {key} && pvremove -q $d", show=f"vgremove {key}")], f"The group {key} is gone, and its disks are free.", level=2, name=key, undoable=False)
        return
    v = next(v for v in vs if f"{v['group']}/{v['name']}" == key)
    plan = ([Run(f"umount {q(v['folder'])}")] + out_of_fstab(ui, v["folder"]) if v["folder"] else []) + [Run(f"lvremove -q -f {key}")]
    carry_out(ui, f"Remove the volume {v['name']}?", plan, f"The volume {v['name']} is gone.", [f"Everything in it{' (' + v['folder'] + ')' if v['folder'] else ''} is lost for good."], level=2, name=v["name"], undoable=False)


# ---------- ZFS and Btrfs ----------

def pools(ui):
    """[(name, "zfs" or "btrfs", size, free, state, folder)]"""
    rows = []
    if system.have("zpool"):
        ok, out = look(ui, "zpool", "list", "-H", "-p", "-o", "name,size,free,health,altroot", root=True)
        for ln in out.splitlines() if ok else []:
            c = ln.split("\t")
            if len(c) >= 4:
                rows.append((c[0], "zfs", int(c[1]), int(c[2]), "fine" if c[3] == "ONLINE" else c[3], look(ui, "zfs", "get", "-H", "-o", "value", "mountpoint", c[0], root=True)[1].strip()))
    seen = set()
    for b in blocks():
        if b["fstype"] == "btrfs" and b.get("mountpoint") and b.get("uuid") not in seen:
            seen.add(b.get("uuid"))
            st = os.statvfs(b["mountpoint"])
            ok, out = look(ui, "btrfs", "device", "stats", b["mountpoint"], root=True)
            bad = sum(int(x) for x in re.findall(r"\s(\d+)$", out, re.M))
            rows.append((b.get("label") or os.path.basename(b["mountpoint"]) or "/", "btrfs", st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize, "fine" if not bad else f"{bad} ERRORS", b["mountpoint"]))
    return rows


@action("pool.list")
def pool_list(ui, target=None):
    ui.page("ZFS and Btrfs", table([(n, k, system.gigabytes(size), f"{system.gigabytes(free)} free", state, folder) for n, k, size, free, state, folder in pools(ui)], ["Name", "", "Size", "", "State", "Folder"], of=lambda r: Thing("pool", r[0], fs=r[1], folder=r[5])) or
            "None yet. Both find broken data by themselves, and take snapshots in a second. Type: make a zfs pool, or: make a btrfs disk")


@action("pool.new")
@guided("ZFS or Btrfs", "Which one", "Which disks", "How", "Folder")
def pool_new(ui, w, target=None, **said):
    typed = getattr(ui, "typed", "").lower()
    kind = w.pick("Which one", [("btrfs", "Btrfs   (part of Linux, little to install)"), ("zfs", "ZFS   (for big disks and much memory. Debian builds it here, which takes 10 minutes or more)")], given="zfs" if "zfs" in typed else "btrfs" if "btrfs" in typed else None)
    disks = pick_disks(ui, w, 1)
    if not disks:
        return
    n = len(disks)
    ways = [("", "No spare   all the room, and one broken disk loses everything")] if n > 1 else [("", "One disk, without a spare")]
    if n > 1:
        ways.insert(0, ("mirror", "Mirror   every file is there twice. One disk may break"))
    if n > 2 and kind == "zfs":
        ways.insert(1, ("raidz", "RAID-Z   the room of all but one. One disk may break"))
    if n > 3 and kind == "zfs":
        ways.insert(2, ("raidz2", "RAID-Z2   the room of all but two. Two disks may break"))
    way = w.pick("How", ways, given=ways[0][0] if n == 1 else None) if n > 1 else ""
    folder = w.ask("Folder", "It shows up in which folder?", fresh_folder(), check=new_folder)
    name = re.sub(r"[^a-z0-9_-]", "", os.path.basename(folder).lower()) or "data"
    names = " ".join(b["name"] for b in disks)
    if kind == "btrfs":
        if not need(ui, "btrfs-progs", "btrfs-progs makes and checks Btrfs disks.", "mkfs.btrfs", lean=True):
            return
        copies = "-m raid1 -d raid1" if way else "-m raid1 -d single" if n > 1 else "-m dup -d single"
        plan = [wipe(disks), Run(f"mkfs.btrfs -q -f -L {name} {copies} {names}"), Run("btrfs device scan >/dev/null; udevadm settle --timeout=10", fine=True),
                Run(f"u=$(blkid -s UUID -o value {disks[0]['name']}) && mkdir -p {q(folder)} && cp -p /etc/fstab /etc/fstab.jpp && echo \"UUID=$u {folder} btrfs defaults,nofail,compress=zstd:1 0 0\" >> /etc/fstab && systemctl daemon-reload && mount {q(folder)}",
                    undo=f"umount {q(folder)}; mv /etc/fstab.jpp /etc/fstab; systemctl daemon-reload", show=f"connect it to {folder}, also after a restart")]
    else:
        if name in ("mirror", "raidz", "spare", "log", "cache"):
            name = "pool-" + name
        if not zfs_here(ui):
            return
        plan = [wipe(disks), Run(f"zpool create -f -o ashift=12 -O compression=lz4 -O atime=off -O xattr=sa -O acltype=posixacl -m {q(folder)} {name} {way} {names}", undo=f"zpool destroy {name}", explain=lambda out: "ZFS isn't in the kernel yet. After a restart it is." if "module" in out else None)]
    carry_out(ui, f"Make {'a ZFS pool' if kind == 'zfs' else 'a Btrfs disk'} of {n} disk{'s' * (n > 1)}?", plan, f"It is ready, in {folder}. Take a snapshot any time: snapshot of a pool", erased(disks) + ["Files are packed by themselves, which saves room."], level=2, name=name, undoable=False)


def zfs_here(ui):
    """Is ZFS in the kernel? Debian builds it on the server itself, for every kernel whose headers are there. So it needs those of
    the kernel that runs, and the package that brings them for each new one: without it the pool would be gone after the next
    update of the kernel."""
    if system.have("zpool") and os.path.isdir("/sys/module/zfs"):
        return True
    release = look(ui, "uname", "-r")[1].strip()
    newer = [k for k in zfs_kernels() if numbers(k) > numbers(release) and os.path.exists(f"/boot/vmlinuz-{k}")]
    if system.have("zpool") and release not in zfs_kernels() and newer:
        ui.say(f"ZFS is ready for the Linux kernel {newer[-1]}, but {release} is still running. Restart the server, then try again.", bad=True)
        return False

    def known(package):
        return bool(re.search(r"Candidate: \d", look(ui, "apt-cache", "policy", package)[1]))
    headers, kind = f"linux-headers-{release}", re.sub(r"^[\d.]+(\+\w+)?(-\d+)?-", "", release)
    always = [f"linux-headers-{kind}"] if re.fullmatch(r"((cloud|rt)-)?(amd64|arm64)|686(-pae)?", kind) else []
    if always and known(always[0]) and not known(headers) and not system.installed(headers):
        ui.say(f"Debian has no building files any more for the Linux kernel that runs here ({release}). Install all updates, restart the server, and then try again.", bad=True)
        return False
    sources = "".join(read(ui, f) or "" for f in ["/etc/apt/sources.list"] + [os.path.join(a, f) for a, _, fs in os.walk("/etc/apt/sources.list.d") for f in fs])
    first, why = "", "ZFS isn't part of Linux, because of its licence. Debian builds it here for your kernel. That takes 10 minutes or more."
    if not re.search(r"\bcontrib\b", sources):
        from . import kernel
        code = kernel.release()[1]
        lines = ["# Written by j++, for ZFS.", "Types: deb", f"URIs: {kernel.mirror(ui)}", f"Suites: {code} {code}-updates", "Components: contrib", "Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg"]
        first = f"printf '%s\\n' {' '.join(q(x) for x in lines)} > /etc/apt/sources.list.d/jpp-contrib.sources"
        why += " It is in a part of Debian that is off here (contrib). This turns it on."
    if not need(ui, " ".join(["zfsutils-linux", "zfs-dkms", headers, *always]), why, "zpool", before=first):
        return False
    ok, out = look(ui, "modprobe", "zfs", root=True)
    if not ok and re.search("[Kk]ey was rejected|[Rr]equired key", out):
        ui.say("Secure Boot is on here, and it lets nothing into the kernel that was built on the server itself. Turn it off in the settings of the computer (UEFI), then try again.", bad=True)
    elif not ok:
        ui.say("ZFS couldn't be added to the kernel: " + " ".join(out.split())[-120:], bad=True)
    return ok


def zfs_kernels():
    """The kernels that ZFS was built for, the newest last."""
    return sorted({f.split("/")[3] for f in glob.glob("/lib/modules/*/updates/dkms/zfs.ko*")}, key=numbers)


def numbers(kernel):
    return [int(n) for n in re.findall(r"\d+", kernel)]


def pick_pool(ui, w, given=None):
    rows = pools(ui)
    name = w.pick("Which pool", list(zip([r[0] for r in rows], lines_of([(r[0], r[1], system.gigabytes(r[2]), r[5]) for r in rows]))), given=given, empty="There is no ZFS pool or Btrfs disk yet.")
    return next(r for r in rows if r[0] == name)


@action("pool.snap")
@guided("Snapshot of a pool", "Which pool", "Name")
def pool_snap(ui, w, target=None, **said):
    import time
    name, kind, _, _, _, folder = pick_pool(ui, w, target)
    label = w.ask("Name", "A name for the snapshot:", time.strftime("%Y-%m-%d-%H%M"), check=lambda t: None if re.fullmatch(r"[\w.-]{1,40}", t) else "Letters, digits, dots and dashes only.")
    if kind == "zfs":
        plan = [Run(f"zfs snapshot -r {name}@{label}", undo=f"zfs destroy -r {name}@{label}")]
    else:
        plan = [Run(f"mkdir -p {q(folder)}/.snapshots"), Run(f"btrfs subvolume snapshot -r {q(folder)} {q(f'{folder}/.snapshots/{label}')}", undo=f"btrfs subvolume delete {q(f'{folder}/.snapshots/{label}')}")]
    where = f"{folder}/.zfs/snapshot/{label}" if kind == "zfs" else f"{folder}/.snapshots/{label}"
    carry_out(ui, f"Take a snapshot of {name}?", plan, f"It is there. Its files are in {where}", ["It takes a second and hardly any room. It is on the same disks, so it is no backup."])


def snaps(ui, pool):
    name, kind, folder = pool[0], pool[1], pool[5]
    if kind == "zfs":
        ok, out = look(ui, "zfs", "list", "-H", "-t", "snapshot", "-d", "1", "-o", "name", "-S", "creation", name, root=True)
        return [ln.split("@")[1] for ln in out.splitlines() if "@" in ln] if ok else []
    ok, out = look(ui, "ls", "-1t", f"{folder}/.snapshots", root=True)
    return out.split() if ok else []


@action("pool.back")
@guided("Bring files back from a snapshot", "Which pool", "Which snapshot", "What")
def pool_back(ui, w, target=None, **said):
    pool = pick_pool(ui, w, target)
    name, kind, folder = pool[0], pool[1], pool[5]
    label = w.pick("Which snapshot", snaps(ui, pool), empty=f"{name} has no snapshot. Type: snapshot of a pool")
    base = f"{folder}/.zfs/snapshot/{label}" if kind == "zfs" else f"{folder}/.snapshots/{label}"
    inside = w.ask("What", f"Which file or folder? As it is called in {folder}, like docs/letter.txt. \".\" is everything:", ".",
                   check=lambda t: None if ".." not in t.split("/") and look(ui, "test", "-e", f"{base}/{t}", root=True)[0] else f"There is no {t} in that snapshot.").strip("/")
    keep = f"{folder}/before-{label}"
    if inside in (".", ""):
        plan = [Run(f"rsync -a --delete --exclude=/.snapshots --exclude=/.zfs {q(base)}/ {q(folder)}/", timeout=7200)]
        if not need(ui, "rsync", "rsync copies files.", lean=True):
            return
        carry_out(ui, f"Bring everything in {folder} back to {label}?", plan, f"{folder} is as it was at {label}.", ["Everything that was changed or made since then is lost. Take a new snapshot first if you aren't sure."], level=2, name=name, undoable=False)
        return
    to = f"{folder}/{inside}"
    plan = ([Run(f"mkdir -p {q(os.path.dirname(f'{keep}/{inside}'))} && mv {q(to)} {q(f'{keep}/{inside}')}", undo=f"mv {q(f'{keep}/{inside}')} {q(to)}")] if look(ui, "test", "-e", to, root=True)[0] else []) + [
        Run(f"mkdir -p {q(os.path.dirname(to))} && cp -a {q(f'{base}/{inside}')} {q(to)}", undo=f"rm -rf {q(to)}", timeout=3600)]
    carry_out(ui, f"Bring {inside} back from {label}?", plan, f"{inside} is as it was at {label}.", [f"What is there now is kept in {keep}." if len(plan) > 1 else ""])


@action("pool.check")
@guided("Check a pool for broken data", "Which pool")
def pool_check(ui, w, target=None, **said):
    name, kind, _, _, _, folder = pick_pool(ui, w, target)
    ok, out = look(ui, *(["zpool", "status", name] if kind == "zfs" else ["btrfs", "scrub", "status", folder]), root=True)
    if "in progress" in out or re.search(r"Status:\s+running", out):
        ui.page(f"The check of {name}", out)
        return
    last = re.search(r"scan: (scrub .*)", out) if kind == "zfs" else re.search(r"Error summary:\s*(.*)", out)
    carry_out(ui, f"Check {name}?", [Run(f"zpool scrub {name}" if kind == "zfs" else f"btrfs scrub start {q(folder)}")], "The check runs in the background. To see how far it is, start it again: check a pool",
              ["It reads everything, finds broken data and repairs it when there is a second copy.", f"The last one: {last.group(1)}" if last else "It was never checked."], undoable=False)


@action("pool.auto")
@guided("Snapshots by themselves", "Which pool", "How often", "Keep")
def pool_auto(ui, w, target=None, **said):
    from .jobs import ask_when
    from .steps import is_number
    from .units import timed, untimed
    name, kind, _, _, _, folder = pick_pool(ui, w, target)
    unit = f"jpp-snap-{name}"
    if system.is_active(f"{unit}.timer") == "active":
        carry_out(ui, f"No more snapshots of {name} by themselves?", untimed(unit), f"{name} only gets snapshots when you say so. The ones that are there stay.")
        return
    when = ask_when(w)
    keep = w.ask("Keep", "How many are kept? Older ones are deleted:", "14", check=is_number(1, 500))
    if kind == "zfs":
        line = f"zfs snapshot -r {name}@auto-$(date +%%Y-%%m-%%d-%%H%%M); zfs list -H -t snapshot -d 1 -o name -S creation {name} | grep @auto- | tail -n +{int(keep) + 1} | xargs -r -n 1 zfs destroy -r"
    else:
        line = f"mkdir -p {folder}/.snapshots; btrfs subvolume snapshot -r {folder} {folder}/.snapshots/auto-$(date +%%Y-%%m-%%d-%%H%%M); ls -1dt {folder}/.snapshots/auto-* | tail -n +{int(keep) + 1} | xargs -r btrfs subvolume delete"
    carry_out(ui, f"Take snapshots of {name} {when.words}?", timed(unit, f"Snapshots of {name}", f"/bin/sh -c '{line}'", calendar=when.calendar, start=True), f"{name} gets a snapshot {when.words}, and {keep} are kept.")


@action("pool.remove")
@guided("Remove a pool", "Which pool")
def pool_remove(ui, w, target=None, **said):
    name, kind, _, _, _, folder = pick_pool(ui, w, target)
    if folder in ("/", "/home", "/var", "/usr", "/boot"):
        ui.say("The server itself runs on it.", bad=True)
        return
    unit = f"jpp-snap-{name}"
    from .units import untimed
    plan = untimed(unit) if system.is_active(f"{unit}.timer") == "active" else []
    if kind == "zfs":
        plan.append(Run(f"zpool destroy {name}"))
    else:
        disks = " ".join(b["name"] for b in blocks() if b["fstype"] == "btrfs" and b.get("uuid") == next((x.get("uuid") for x in blocks() if x.get("mountpoint") == folder), None))
        plan += [Run(f"umount {q(folder)}"), *out_of_fstab(ui, folder), Run(f"wipefs -a -q {disks}"), Run(f"udevadm trigger --settle {disks}", fine=True)]
    carry_out(ui, f"Remove {name}?", plan, f"{name} is gone, and its disks are free.", [f"Everything in {folder}, and all its snapshots, are lost for good."], level=2, name=name, undoable=False)
