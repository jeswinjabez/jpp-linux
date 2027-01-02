"""Disks over the network (iSCSI): use one of a NAS or another server here, and give one to others."""
import glob
import json
import os
import re

from . import router, system
from .form import strong_password
from .steps import is_login, Put, Run, action, carry_out, guided, is_address, is_host, is_name, lines_of, look, need, q, read, table
from .things import Thing

NODES = ("/var/lib/iscsi/nodes", "/etc/iscsi/nodes")          # Debian 13, and older ones
GIVEN, ROOM = "/etc/tgt/conf.d", "/srv/iscsi"


# ---------- disks of others, used here ----------

def sessions(ui):
    """[{name, at, disk, size, used}]"""
    if not system.have("iscsiadm"):
        return []
    ok, out = look(ui, "iscsiadm", "-m", "session", "-P", "3", root=True)
    ok, sizes = look(ui, "lsblk", "-bPo", "NAME,SIZE,MOUNTPOINT,FSTYPE,PKNAME")
    info = [dict(re.findall(r'(\w+)="([^"]*)"', ln)) for ln in sizes.splitlines()]
    rows = []
    for part in re.split(r"(?m)^Target: ", out)[1:]:
        name = part.split()[0]
        at = (re.findall(r"Current Portal: ([^,\s]+)", part) or ["?"])[0]
        disks = re.findall(r"Attached scsi disk (\w+)\s+State: (\w+)", part)
        for disk, state in disks or [("", "")]:
            mine = [r for r in info if disk and (r["NAME"] == disk or r["PKNAME"] == disk)]
            rows.append({"name": name, "at": at, "disk": disk, "size": int(mine[0]["SIZE"]) if mine else 0, "used": next((r["MOUNTPOINT"] for r in mine if r["MOUNTPOINT"]), ""), "kind": next((r["FSTYPE"] for r in mine if r["FSTYPE"]), "")})
    return rows


@action("iscsi.list")
def show(ui, target=None):
    rows = sessions(ui)
    off = known_off(ui, rows)
    given = targets(ui)
    text = ""
    if rows or off:
        text = "## Disks of others, used here\n\n" + table([(f"/dev/{r['disk']}" if r["disk"] else "no disk", system.gigabytes(r["size"]) if r["size"] else "", r["at"], r["used"] or ("empty" if r["disk"] and not r["kind"] else "not in use"), r["name"]) for r in rows] + [("OFF", "", a, "", n) for n, a in off], ["Disk", "", "From", "Folder", "Name"],
                                                           of=[Thing("iscsi", r["name"], disk=r["disk"]) for r in rows] + [Thing("iscsi", n, off=True) for n, _ in off])
    if given:
        text += ("\n\n" if text else "") + "## Disks that this server gives\n\n" + table([(t["short"], system.gigabytes(t["size"]) if t["size"] else "", t["file"], t["who"], f"used by {', '.join(t['users'])}" if t["users"] else "nobody uses it") for t in given], ["Name", "", "File or disk", "For", ""], of=[Thing("iscsigiven", t["short"]) for t in given])
    ui.page("Network disks (iSCSI)", text or "None yet. To use a disk of a NAS, type: connect a network disk. To give one to others, type: give a disk over the network")


@action("iscsi.connect")
@guided("Use a disk of another server or a NAS", "Address", "Login", "Which disk")
def connect(ui, w, target=None, **said):
    host = w.ask("Address", "The address of the NAS or server:", given=said.get("ip") or said.get("host") or target, check=is_host)
    chap = w.pick("Login", [(False, "It asks for no login"), (True, "It asks for a name and a password (CHAP)")])
    user = w.ask("Name", "Login name there:", check=is_login) if chap else ""
    word = w.ask("Password", "The password there (12 characters or more):", secret=True) if chap else ""
    if not need(ui, "open-iscsi", "open-iscsi uses disks of other servers over the network.", "iscsiadm", lean=True):
        return
    ok, me = look(ui, "cat", "/etc/iscsi/initiatorname.iscsi", root=True)
    mine = (re.findall(r"(?m)^InitiatorName=(\S+)", me) or ["?"])[0]
    ok, out = look(ui, "sh", "-c", f"systemctl start iscsid 2>/dev/null; iscsiadm -m discovery -t sendtargets -p {q(host)}", root=True, timeout=40)
    rows = [ln.split() for ln in out.splitlines() if " iqn." in ln or " eui." in ln]
    if not rows:
        ui.page("No disk found", f"{host} gives no disk to this server.\n\n" + ("It doesn't answer at port 3260." if not ok else "On the NAS, allow this server by its name:") + f"\n\n{mine}")
        return
    on = [s["name"] for s in sessions(ui)]
    free = [(p.split(",")[0], n) for p, n in rows if n not in on]
    seen, pairs = set(), []
    for p, n in free:
        if n not in seen:
            seen.add(n)
            pairs.append(((p, n), f"{n}   at {p}"))
    at, name = w.pick("Which disk", pairs, empty="All disks of that server are connected already.")
    node = f"iscsiadm -m node -T {q(name)} -p {q(at)}"
    plan = [Run(f"{node} -o update -n node.startup -v automatic")]
    if chap:
        # the password goes into the settings file of the disk, not on a command line
        plan.append(Run(f"read -r w; {node} -o update -n node.session.auth.authmethod -v CHAP && {node} -o update -n node.session.auth.username -v {q(user)} && f=$(ls -d {' '.join(f'{n}/{q(name)}/*/default {n}/{q(name)}/*' for n in NODES)} 2>/dev/null | while read -r x; do [ -f \"$x\" ] && echo \"$x\"; done | head -1) && [ -n \"$f\" ] && "
                        "{ grep -v '^node.session.auth.password = ' \"$f\"; } > \"$f.new\" && awk -v l=\"node.session.auth.password = $w\" '{print} /^node.session.auth.username/{print l}' \"$f.new\" > \"$f\" && rm -f \"$f.new\"", data=word + "\n", show="save the name and the password for this disk"))
    plan += [Run(f"{node} --login", undo=f"{node} --logout", timeout=60, explain=why), Run("systemctl enable -q iscsid open-iscsi; udevadm settle --timeout=15", fine=True)]
    before = {s["disk"] for s in sessions(ui)}
    if carry_out(ui, f"Use the disk {name.split(':')[-1]} of {host}?", plan, f"The disk of {host} is connected, also after a restart.", ["Only one server may use such a disk at a time, or its files break."]):
        new = next((s for s in sessions(ui) if s["disk"] and s["disk"] not in before), None)
        if new:
            ui.say(f"It is /dev/{new['disk']}, {system.gigabytes(new['size'])}. Next: " + (f"use disk /dev/{new['disk']}" if not new["kind"] else f"mount disk /dev/{new['disk']}"))


def why(out):
    if re.search(r"24 - |authorization|authentication", out, re.I):
        return "It doesn't accept that login."
    if re.search(r"kernel module|iscsi_tcp|Could not (load|create) .*(transport|session)", out, re.I):
        return "The kernel of this server has no iSCSI. In a container that isn't possible."
    return "It doesn't answer." if re.search(r"timed out|cannot make connection|refused", out, re.I) else None


def known_off(ui, rows):
    """Disks that were connected once: [(name, address)]"""
    known = re.findall(r"(?m)^(\S+?),\S* (\S+)$", look(ui, "iscsiadm", "-m", "node", root=True)[1]) if system.have("iscsiadm") else []
    return [(n, a) for a, n in known if n not in [r["name"] for r in rows]]


@action("iscsi.disconnect")
@guided("Disconnect a network disk", "Which disk")
def disconnect(ui, w, target=None, **said):
    rows = sessions(ui)
    off = known_off(ui, rows)
    name = w.pick("Which disk", list(zip([r["name"] for r in rows] + [n for n, _ in off], lines_of([(f"/dev/{r['disk']}", r["at"], r["used"], r["name"]) for r in rows] + [("OFF, forget it", a, "", n) for n, a in off]))), given=target, empty="No network disk is connected.")
    if name in dict(off):
        carry_out(ui, "Forget this disk?", [Run(f"iscsiadm -m node -T {q(name)} -o delete")], "It is forgotten. To use it again, type: connect a network disk", undoable=False)
        return
    r = next(r for r in rows if r["name"] == name)
    if r["used"]:
        ui.say(f"It is still in use at {r['used']}. First type: disconnect a disk", bad=True)
        return
    node = f"iscsiadm -m node -T {q(name)}"
    carry_out(ui, f"Disconnect the disk of {r['at']}?", [Run(f"{node} --logout", undo=f"{node} --login", timeout=60), Run(f"{node} -o update -n node.startup -v manual", undo=f"{node} -o update -n node.startup -v automatic")], "It is disconnected. Its files stay there.")


# ---------- disks for others, from here ----------

def targets(ui):
    out = []
    ok, live = look(ui, "tgtadm", "--lld", "iscsi", "--mode", "target", "--op", "show", root=True) if system.have("tgtadm") else (False, "")
    for f in sorted(glob.glob(f"{GIVEN}/jpp-*.conf")):
        text = read(ui, f) or ""
        name = (re.findall(r"<target (\S+)>", text) or ["?"])[0]
        file = (re.findall(r"(?:backing|direct)-store (\S+)", text) or ["?"])[0]
        now = next((p for p in re.split(r"(?m)^Target \d+: ", live)[1:] if p.startswith(name + "\n")), "")
        try:
            size = os.path.getsize(file) if os.path.isfile(file) else 0
        except OSError:
            size = 0
        out.append({"short": os.path.basename(f)[4:-5], "name": name, "file": file, "size": size, "who": ", ".join(re.findall(r"initiator-address (\S+)", text)), "users": re.findall(r"IP Address: (\S+)", now), "path": f, "on": bool(now)})
    return out


@action("iscsi.give")
@guided("Give a disk over the network", "Name", "How big", "Who may use it", "Password")
def give(ui, w, target=None, **said):
    have = [t["short"] for t in targets(ui)]
    name = w.ask("Name", "A name for it, like backup:", given=said.get("name") or target, check=lambda t: is_name(t) or (f"There is one called {t} already." if t in have else None))
    ok, out = look(ui, "lsblk", "-Jbo", "NAME,SIZE,TYPE,MOUNTPOINT,FSTYPE")
    try:
        disks = [d for d in json.loads(out)["blockdevices"] if d["type"] == "disk" and d["size"] and not d.get("children") and not d["mountpoint"] and not d["fstype"] and not d["name"].startswith(("loop", "zram", "sr"))]
    except (ValueError, KeyError):
        disks = []
    kind = w.pick("What", [("file", f"A part of this server's disk, as a file in {ROOM}")] + [(d["name"], f"The whole empty disk /dev/{d['name']}   {system.gigabytes(d['size'])}") for d in disks])
    st = os.statvfs("/srv" if os.path.isdir("/srv") else "/")
    free = st.f_bavail * st.f_frsize
    gb = w.ask("How big", f"How many GB? {system.gigabytes(free)} are free.", "20", check=lambda t: "A number of GB, please." if not re.fullmatch(r"[1-9]\d*", t) else f"Only {system.gigabytes(free)} are free." if int(t) * 1e9 > free * 0.95 else None) if kind == "file" else ""
    who = w.ask("Who may use it", "The address of the server that may use it:", given=said.get("ip"), check=is_address)
    word, made = w.password(who=name)
    if made:
        word = strong_password(12)          # the usual ones are too long for Windows
    if len(word) < 12 or len(word) > 16 or not re.fullmatch(r"[A-Za-z0-9._+=-]+", word):
        ui.say("For iSCSI, a password has 12 to 16 letters and digits. Windows insists on that.", bad=True)
        return
    if not need(ui, "tgt", "tgt gives disks to other servers over the network.", "tgtadm", lean=True):
        return
    iqn = f"iqn.{'2026-01'}.jpp.{re.sub(r'[^a-z0-9-]', '-', (system.run(['hostname'])[1].strip() or 'server').lower())}:{name}"
    store = f"{ROOM}/{name}.img" if kind == "file" else f"/dev/{kind}"
    text = f"# Written by j++\n<target {iqn}>\n    backing-store {store}\n    initiator-address {who}\n    incominguser {name} {word}\n</target>\n"
    path = f"{GIVEN}/jpp-{name}.conf"
    plan = [Run(f"install -d -m 700 {ROOM} && fallocate -l {gb}G {store}", undo=f"rm -f {store}")] if kind == "file" else []
    plan += [Put(path, text, "600", secret=True), Run("systemctl enable -q --now tgt"),
             Run(f"tgtadm --lld iscsi --mode account --op delete --user {name}", fine=True, show="forget an old password of that name"), Run(f"tgt-admin --update {iqn} && tgtadm --lld iscsi --mode target --op show | grep -qF {iqn}", undo=f"tgt-admin --force --delete {iqn}", show=f"tgt-admin --update {iqn}"),
             *router.allow(ui, f"allow from {who} to any port 3260 proto tcp")]
    if carry_out(ui, f"Give a disk to {who}?", plan, f"{who} can use the disk {name} now.", ["Only one server may use such a disk at a time, or its files break."]):
        from .dbserver import address
        ui.page("On the other server", f"Type there in j++: connect a network disk\n\nAddress    {address(ui)}\nName       {name}\nPassword   {word if made else '(the one you chose)'}\n\nThe full name of the disk is {iqn}")


@action("iscsi.take")
@guided("Stop giving a disk", "Which disk", "The file")
def take(ui, w, target=None, **said):
    rows = targets(ui)
    short = w.pick("Which disk", list(zip([t["short"] for t in rows], lines_of([(t["short"], t["file"], t["who"]) for t in rows]))), given=target, empty="This server gives no disk to others.")
    t = next(t for t in rows if t["short"] == short)
    if t["users"]:
        ui.say(f"{', '.join(t['users'])} uses it right now. Disconnect it there first.", bad=True)
        return
    file = t["file"].startswith(ROOM + "/")
    keep = w.yes("The file", "Keep it, with everything in it", "Delete it for good") if file else True
    port = [] if len(rows) > 1 and any(x["who"] == t["who"] for x in rows if x is not t) else router.close(ui, f"allow from {t['who']} to any port 3260 proto tcp")
    plan = [Run(f"tgt-admin --force --delete {t['name']}", fine=True), Run(f"tgtadm --lld iscsi --mode account --op delete --user {q(short)}", fine=True), Run(f"rm -f {t['path']}"), *port] + ([] if keep else [Run(f"rm -f {q(t['file'])}")])
    carry_out(ui, f"Stop giving the disk {short}?", plan, f"The disk {short} is not given any more.", [] if keep else ["Everything on that disk is deleted for good."], level=1 if keep else 2, name=None if keep else short, undoable=False)
