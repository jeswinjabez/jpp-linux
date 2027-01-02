"""How much disk room a person may use (quota), and people who may only copy files (SFTP), who see nothing else of the server."""
import os
import re

from . import system
from .steps import group_gone, no_more, Put, Run, absolute, action, carry_out, guided, is_name, look, need, q, read, table
from .things import Thing

FSTAB = "/etc/fstab"
KINDS = ("ext4", "ext3", "ext2", "xfs")


# ---------- disk room for each person ----------

def disk_of(ui, path):
    """(mount point, kind, options) of the disk where this is."""
    ok, out = look(ui, "findmnt", "-n", "-o", "TARGET,FSTYPE,OPTIONS", "--target", path)
    return (out.split() + ["", "", ""])[:3]


def homes(ui):
    """The disk with the homes, when it can have limits. Says why not otherwise."""
    at, kind, options = disk_of(ui, "/home")
    if kind not in KINDS:
        ui.say(f"The homes are on a disk of the kind {kind or '?'}. Limits need ext4 or xfs.", bad=True)
        return None
    return at, kind, options


def is_on(ui, at):
    ok, out = look(ui, "quotaon", "-p", "-u", at, root=True)
    return bool(re.search(r"user quota on .* is on", out))


def used(ui, at):
    """[(person, used KB, limit KB or 0, since when over it)]"""
    ok, out = look(ui, "repquota", "-u", "-O", "csv", at, root=True, timeout=60)
    rows = []
    for ln in out.splitlines()[1:]:
        c = ln.split(",")
        if len(c) >= 6 and c[3].isdigit():
            rows.append((c[0], int(c[3]), int(c[5]) if c[5].isdigit() else 0, c[6] if len(c) > 6 else ""))
    return rows


def kb(n):
    return system.gigabytes(n * 1024)


@action("quota.list")
def show(ui, target=None):
    d = homes(ui)
    if not d:
        return
    if not system.have("repquota") or not is_on(ui, d[0]):
        ui.say("Nobody has a limit yet. Type: limit disk space of a person")
        return
    rows = [r for r in used(ui, d[0]) if r[0] in people() or r[2]]
    ui.page("Disk room of each person", table([(n, kb(u), f"of {kb(most)}" if most else "no limit", "FULL" if most and u >= most else f"{100 * u // most}%" if most else "") for n, u, most, _ in sorted(rows, key=lambda r: -r[1])], ["Person", "Uses", "", ""],
                                              of=[Thing("person", r[0], about="quota") for r in sorted(rows, key=lambda r: -r[1])]) or "Nobody has files there yet.")


def people():
    import pwd
    return [p.pw_name for p in pwd.getpwall() if 1000 <= p.pw_uid < 60000]


@action("quota.set")
@guided("Limit the disk room of a person", "Who", "How much")
def limit(ui, w, target=None, **said):
    d = homes(ui)
    if not d:
        return
    at, kind, options = d
    who = w.pick("Who", [(p, p) for p in people()] + [("", "Everybody, also people who come later")], given=said.get("person") or target)
    now = {r[0]: r for r in used(ui, at)} if system.have("repquota") and is_on(ui, at) else {}
    hint = f"{who} uses {kb(now[who][1])} now." if who in now else ""
    size = w.ask("How much", "How much room? Like 5G or 500M. 0 means no limit. " + hint, "5G", given=said.get("size"), check=is_size)
    plan, lines = turn_on(ui, at, kind, options)
    if plan is None:
        return
    amount = in_kb(size)
    whom = [who] if who else people()
    full = [p for p in whom if amount and p in now and now[p][1] > amount]
    # a little room past the soft limit, for a week, so that nothing breaks in the middle of saving
    plan += [Run(f"setquota -u {q(p)} {amount} {amount + amount // 20} 0 0 {q(at)}", undo=f"setquota -u {q(p)} {now[p][2] if p in now else 0} {(now[p][2] if p in now else 0) * 21 // 20} 0 0 {q(at)}") for p in whom]
    if not who:
        text = read(ui, "/etc/adduser.conf") or ""
        if whom and amount:
            new = re.sub(r'(?m)^#?\s*QUOTAUSER=.*$', f'QUOTAUSER="{whom[0]}"', text)
            plan.append(Put("/etc/adduser.conf", new if "QUOTAUSER=" in new else new + f'\nQUOTAUSER="{whom[0]}"\n'))
            lines.append("New people get the same limit.")
    if full:
        lines.append(f"{' and '.join(full)} already {'have' if len(full) > 1 else 'has'} more than that, and can save nothing new until files are deleted.")
    carry_out(ui, f"Allow {who or 'everybody'} {size} of disk room?" if amount else f"Take the limit of {who or 'everybody'} away?", plan, f"{who or 'Everybody'} may use {size} on the disk of the homes." if amount else f"{who or 'Everybody'} has no limit any more.", lines)


def is_size(text):
    return None if re.fullmatch(r"0|\d+(?:[.,]\d+)?\s*[MmGgTt][Bb]?", text) else "A size like 5G or 500M, or 0 for no limit"


def in_kb(text):
    m = re.match(r"(\d+(?:[.,]\d+)?)\s*([MGT]?)", text.upper())
    return int(float(m.group(1).replace(",", ".")) * {"": 0, "M": 1024, "G": 1024 ** 2, "T": 1024 ** 3}[m.group(2)])


def turn_on(ui, at, kind, options):
    """(steps so that the disk counts, lines about it). (None, ..) when it can't be done."""
    if system.have("setquota") and is_on(ui, at):
        return [], []
    if not need(ui, "quota", "The program quota counts how much room each person uses.", "setquota", lean=True):
        return None, []
    text = read(ui, FSTAB) or ""
    new, found = [], False
    for ln in text.splitlines():
        c = ln.split()
        if len(c) >= 4 and not ln.startswith("#") and c[1] == at:
            found = True
            if not re.search(r"\b(usrquota|uquota|usrjquota)", c[3]):
                ln = ln.replace(c[3], c[3] + ",usrquota", 1)
        new.append(ln)
    if kind == "xfs" and "usrquota" not in options and "uquota" not in options:
        if at == "/":
            ui.say("The homes are on the first disk, and that is xfs. Limits there must be turned on before the start of the server. Give the homes their own disk first.", bad=True)
            return None, []
        ui.say(f"{at} is xfs. It must be taken off and put back for limits, and that doesn't work while somebody uses it. Add usrquota to its line in {FSTAB} and restart the server.", bad=True)
        return None, []
    steps = [Put(FSTAB, "\n".join(new) + "\n", "644")] if found and "\n".join(new) + "\n" != text else []
    if kind != "xfs" and "usrquota" not in options:
        steps += [Run(f"mount -o remount,usrquota {q(at)}", undo=f"mount -o remount {q(at)}"), Run(f"quotacheck -cum {q(at)}", timeout=3600, show=f"quotacheck -cum {at}   (counts all files once)")]
    steps += [Run(f"quotaon -u {q(at)}", undo=f"quotaoff -u {q(at)}", fine=False, explain=lambda out: "The kernel of this server can't count disk room (its quota module is missing). On cloud servers, install linux-image-amd64." if re.search(r"No such process|not supported|quota_v2|Invalid argument", out) else None)]
    if system.unit_exists("quotaon"):
        steps.append(Run("systemctl enable -q quotaon 2>/dev/null; true"))
    return steps, ["The first time, j++ counts all files on that disk. That can take some minutes."]


# ---------- people who may only copy files ----------

GROUP, CONF, ROOT = "sftponly", "/etc/ssh/sshd_config.d/50-jpp-sftp.conf", "/srv/sftp"
MATCH = f"""# Written by j++: people of the group {GROUP} may only copy files, and see nothing but their own folder
Match Group {GROUP}
    ChrootDirectory {ROOT}/%u
    ForceCommand internal-sftp -u 0027
    AllowTcpForwarding no
    AllowAgentForwarding no
    PermitTunnel no
    X11Forwarding no
    PasswordAuthentication yes
Match all
"""


def members(ui=None):
    import grp
    try:
        return sorted(grp.getgrnam(GROUP).gr_mem)
    except KeyError:
        return []


@action("sftp.list")
def sftp_list(ui, target=None):
    rows = []
    for p in members():
        ok, out = look(ui, "findmnt", "-rn", "-o", "TARGET,SOURCE", root=True)
        extra = [ln.split()[0].split("/")[-1] for ln in out.splitlines() if ln.startswith(f"{ROOT}/{p}/")]
        rows.append((p, f"{ROOT}/{p}/files", ", ".join(extra)))
    ui.page("People who may only copy files", table(rows, ["Name", "Folder", "Also sees"], of=[Thing("person", r[0], about="sftp") for r in rows]) or "Nobody yet. Type: add an sftp account")


@action("sftp.add")
@guided("Somebody who may only copy files", "Name", "Password", "Which folder")
def sftp_add(ui, w, target=None, **said):
    import pwd
    known = {p.pw_name for p in pwd.getpwall()}
    name = w.ask("Name", "Login name:", given=said.get("person") or said.get("name") or target, check=lambda t: is_name(t) or (f"{t} is there already. Take a new name." if t in known else None))
    word, made = w.password(who=name)
    way = w.pick("Which folder", [("", f"A folder of their own ({ROOT}/{name}/files)"), ("other", "A folder that is there already, like the files of a website")])
    other = absolute(w.path("Folder", "Which folder may they change?", "folder")) if way else ""
    if not system.unit_exists("ssh"):
        ui.say("Remote login (SSH) isn't installed. Type: install openssh-server", bad=True)
        return
    base = f"{ROOT}/{name}"
    plan = [] if group_there() else [Run(f"groupadd --system {GROUP}", undo=group_gone(GROUP))]
    plan += [Run(f"useradd --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin --groups {GROUP} {name}", undo=f"userdel {name}"), Run("chpasswd", data=f"{name}:{word}\n", show=f"chpasswd   (the password of {name})"),
             # the outer folder must belong to root, or SSH doesn't lock somebody in
             Run(f"install -d -m 755 -o root {ROOT} {base} && install -d -m 750 -o {name} -g {name} {base}/files", undo=no_more(f"{base}/files", base, ROOT))]
    if other:
        inside = f"{base}/{os.path.basename(other)}" if os.path.basename(other) != "files" else f"{base}/files-of-{os.path.basename(os.path.dirname(other))}"
        fstab = read(ui, FSTAB) or ""
        if not need(ui, "acl", "It lets a second person change a folder.", "setfacl"):
            return
        plan += [Run(f"install -d -m 755 {q(inside)} && mount --bind {q(other)} {q(inside)}", undo=f"umount {q(inside)} && rmdir {q(inside)}"),
                 Put(FSTAB, fstab.rstrip("\n") + f"\n{other.replace(' ', chr(92) + '040')} {inside.replace(' ', chr(92) + '040')} none bind,nofail 0 0   # j++ sftp {name}\n", "644"),
                 Run(f"setfacl -R -m u:{name}:rwX -m d:u:{name}:rwX {q(other)}", undo=f"setfacl -R -x u:{name} -x d:u:{name} {q(other)}")]
    if read(ui, CONF) != MATCH:
        plan += [Put(CONF, MATCH, "644"), Run("sshd -t"), Run("systemctl reload ssh", undo="systemctl reload ssh")]
    if carry_out(ui, f"Let {name} copy files, and nothing else?", plan, f"{name} can copy files now, with a program like FileZilla or WinSCP (SFTP, port 22).", ["No commands, no other folders. They see only their own folder."] + ([f"They may change everything in {other}."] if other else [])):
        ui.page("For the person", f"Program    FileZilla or WinSCP, with SFTP\nServer     {address(ui)}\nPort       {port()}\nName       {name}\n" + (f"Password   {word}\n" if made else "") + f"\nThe files are in {'the folder ' + os.path.basename(inside) if other else 'the folder files'}.")


def group_there():
    import grp
    try:
        return bool(grp.getgrnam(GROUP))
    except KeyError:
        return False


def port():
    m = re.search(r"(?mi)^\s*Port\s+(\d+)", "\n".join(open(f).read() for f in ("/etc/ssh/sshd_config",) if os.path.exists(f)))
    return m.group(1) if m else "22"


def address(ui):
    from .dbserver import address as a
    return a(ui)


@action("sftp.make")
@guided("Let a person only copy files", "Who")
def sftp_make(ui, w, target=None, **said):
    done, me = set(members()), system.me()
    here = [p for p in people() if p not in done and p != me]
    name = w.pick("Who", [(p, p) for p in here], given=said.get("person") or target, empty="There is nobody else.")
    base = f"{ROOT}/{name}"
    import pwd
    home = pwd.getpwnam(name).pw_dir
    fstab = read(ui, FSTAB) or ""
    plan = [] if group_there() else [Run(f"groupadd --system {GROUP}", undo=group_gone(GROUP))]
    plan += [Run(f"install -d -m 755 {ROOT} {base} {base}/files && mount --bind {q(home)} {base}/files", undo=f"umount {base}/files && " + no_more(f"{base}/files", base, ROOT)), Put(FSTAB, fstab.rstrip("\n") + f"\n{home} {base}/files none bind,nofail 0 0   # j++ sftp {name}\n", "644"),
             Run(f"usermod -aG {GROUP} {name}", undo=f"gpasswd -d {name} {GROUP}")]
    if read(ui, CONF) != MATCH:
        plan += [Put(CONF, MATCH, "644"), Run("sshd -t"), Run("systemctl reload ssh", undo="systemctl reload ssh")]
    carry_out(ui, f"Let {name} only copy files from now on?", plan, f"{name} can only copy files now. Their home is the folder files.", ["They can't type commands on this server any more."])


@action("sftp.free")
@guided("Allow normal login again", "Who")
def sftp_free(ui, w, target=None, **said):
    name = w.pick("Who", [(p, p) for p in members()], given=said.get("person") or target, empty="Nobody is limited to copying files.")
    fstab = read(ui, FSTAB) or ""
    mine = [ln for ln in fstab.splitlines() if ln.endswith(f"# j++ sftp {name}")]
    import pwd
    p = pwd.getpwnam(name)
    plan = [Run(f"gpasswd -d {name} {GROUP}", undo=f"usermod -aG {GROUP} {name}")]
    if p.pw_shell.endswith("nologin"):
        home = f"/home/{name}"
        plan += [Run(f"loginctl terminate-user {name} 2>/dev/null; pkill -KILL -u {name}; for i in 1 2 3 4 5 6 7 8 9; do pgrep -u {name} >/dev/null || break; sleep 0.5; done; true", show=f"end what {name} has open now"),
                 Run(f"install -d -m 750 -o {name} -g {name} {home} && usermod -s /bin/bash -d {home} {name}", undo=f"usermod -s /usr/sbin/nologin -d /nonexistent {name}")]
    for ln in mine:
        there = ln.split()[1].replace("\\040", " ")
        plan.append(Run(f"umount {q(there)}", undo=f"mount --bind {q(ln.split()[0])} {q(there)}", fine=True))
    if mine:
        plan.append(Put(FSTAB, "\n".join(x for x in fstab.splitlines() if x not in mine) + "\n", "644"))
    carry_out(ui, f"Let {name} log in normally again?", plan, f"{name} can log in normally again.")


