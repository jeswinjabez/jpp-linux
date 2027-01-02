"""Folders shared over the network: Windows and Mac (Samba), Linux servers (NFS), and shares elsewhere."""
import os
import re

from . import rights, system
from .steps import (Put, Run, absolute, action, carry_out, guided, is_address, is_host, is_name, lines_of, look, need, new_folder, people, q, read,
                    table)
from .things import Thing

OURS = "/etc/samba/jpp-shares.conf"
MAIN = "/etc/samba/smb.conf"
NFS = "/etc/exports.d/jpp.exports"
RELOAD = Run("systemctl reload-or-restart smbd", undo="systemctl reload-or-restart smbd")
SPECIAL = {"global", "printers", "print$", "homes"}


def sections(text):
    """[(name, {setting: value})] of a Samba settings file."""
    found = []
    for line in (text or "").splitlines():
        line = line.strip()
        m = re.fullmatch(r"\[(.+)\]", line)
        if m:
            found.append((m.group(1), {}))
        elif "=" in line and not line.startswith(("#", ";")) and found:
            k, v = line.split("=", 1)
            found[-1][1][k.strip().lower()] = v.strip()
    return found


def samba_shares(ui):
    if not system.have("testparm"):
        return []
    ok, out = look(ui, "sh", "-c", "testparm -s 2>/dev/null")
    return [(n, s) for n, s in sections(out) if n.lower() not in SPECIAL]


def nfs_shares(ui):
    """[(folder, who, file it is in)]"""
    rows = []
    for path in ("/etc/exports", NFS):
        for line in (read(ui, path) or "").splitlines():
            if line.strip() and not line.strip().startswith("#"):
                folder, _, who = line.strip().partition(" ")
                rows.append((folder.strip('"'), who.strip(), path))
    return rows


def mounted(ui):
    """[(from, folder)] of shares of other computers."""
    ok, out = look(ui, "findmnt", "-rn", "-t", "cifs,smb3,nfs,nfs4", "-o", "SOURCE,TARGET")
    rows = {ln.split(" ")[1]: ln.split(" ")[0] for ln in out.splitlines() if " " in ln} if ok else {}
    for line in (read(ui, "/etc/fstab") or "").splitlines():
        p = line.split()
        if len(p) > 2 and not line.startswith("#") and p[2] in ("cifs", "nfs", "nfs4"):
            rows.setdefault(p[1], p[0])
    return [(src, to) for to, src in rows.items()]


def allowed(s):
    if s.get("guest ok", "no").lower() == "yes":
        return "everybody"
    return s.get("valid users", "everybody with a password").replace("@", "group ")


@action("shares.list")
def show(ui, target=None):
    rows = [(n, "Windows, Mac, Linux", s.get("path", "-"), allowed(s), "read" if s.get("read only", "yes").lower() == "yes" else "change")
            for n, s in samba_shares(ui)]
    rows += [(os.path.basename(f) or f, "Linux (NFS)", f, re.sub(r"\([^)]*\)", "", who), "change" if "rw" in who else "read")
             for f, who, _ in nfs_shares(ui)]
    text = table(rows, ["Share", "For", "Folder", "Who", "May"], of=lambda r: Thing("share", r[2] if "NFS" in r[1] else r[0], title=f"The share {r[0]}", folder=r[2])) if rows else "This server shares no folders yet. Type: share a folder"
    other = mounted(ui)
    if other:
        text += "\n\n## Shares of other computers used here\n" + table(other, ["From", "Folder here"], of=lambda r: Thing("mounted", r[1], title=f"{r[0]}, in {r[1]}"))
    ip = (system.run(["hostname", "-I"])[1].split() or [""])[0]
    if any(r[1].startswith("Windows") for r in rows):
        text += f"\n\nTo open one on Windows, type this in the Explorer:  \\\\{ip}\\NAME\nOn a Mac: Go, Connect to Server, smb://{ip}/NAME"
    ui.page("Shared folders", text)


def firewall_step(rule):
    if system.have("ufw"):
        return [Run(f"ufw allow {rule}", undo=f"ufw delete allow {rule}")]
    return []


def with_password(ui):
    ok, out = look(ui, "pdbedit", "-L", root=True)
    return {ln.split(":")[0] for ln in out.splitlines() if ":" in ln} if ok else set()


@action("shares.add")
@guided("Share a folder", "Which folder", "Name", "Who", "What may they do")
def add(ui, w, target=None, **said):
    path = w.path("Which folder", "Share which folder? A new one is made when it isn't there.", given=said.get("path") or target,
                  check=lambda t: f"{t} is a file." if os.path.isfile(t) else "Share a folder of your own, not a part of the system."
                  if rights.fixed(t) else None)
    taken = {n.lower() for n, _ in samba_shares(ui)}
    name = w.ask("Name", "Name that others see:", re.sub(r"[^\w.-]", "-", os.path.basename(path)), given=said.get("name"),
                 check=lambda t: is_name(t) or (f"There's already a share called {t}." if t.lower() in taken else None))
    who = w.pick("Who", [("some", "Only the people I pick   (with a name and password)"), ("all", "Everybody in the network   (no password)")])
    chosen = []
    if who == "some":
        names = [p[0] for p in people()]
        first = w.pick("Person", names, empty="There are no people on this server yet. Type: add a person")
        chosen = [first]
        if len(names) > 1:
            extra = w.ask("More people", "Others too? Names with a space between them:", optional=True,
                          check=lambda t: next((f"There's no {n} here." for n in t.split() if n not in names), None))
            chosen += [n for n in extra.split() if n != first]
    may = w.pick("What may they do", [("change", "Read and change"), ("read", "Only read")])
    word, data, made = None, [], False
    without = [n for n in chosen if n not in with_password(ui)]
    if without:
        word, made = w.password(who=" and ".join(without))
        data = [Run(["smbpasswd", "-s", "-a", n], data=f"{word}\n{word}\n", undo=f"smbpasswd -x {n}", show=f"smbpasswd -a {n}   (with the password)")
                for n in without]
    if not need(ui, "samba acl", "Samba is the program that shares folders with Windows, Mac and Linux.", "smbd"):
        return
    text = (read(ui, OURS) or "# Shared folders made with j++.\n").rstrip("\n")
    text += f"\n\n[{name}]\n   path = {path}\n   read only = {'no' if may == 'change' else 'yes'}\n"
    text += f"   valid users = {' '.join(chosen)}\n" if chosen else "   guest ok = yes\n"
    main = read(ui, MAIN) or "[global]\n"
    plan = []
    if not os.path.isdir(path):
        plan.append(Run(f"mkdir -p -- {q(path)}", undo=f"rmdir -- {q(path)}"))
    r = "rwX" if may == "change" else "rX"
    for n in chosen or ["nobody"]:
        plan.append(Run(f"setfacl -R -m u:{n}:{r} -- {q(path)} && setfacl -R -d -m u:{n}:{r} -- {q(path)}", undo=f"setfacl -R -x u:{n},d:u:{n} -- {q(path)}"))
    plan += data + [Put(OURS, text)]
    if f"include = {OURS}" not in main:
        main = main.rstrip("\n") + f"\n\n# Shares made with j++\ninclude = {OURS}\n"
        if not chosen and not re.search(r"^\s*map to guest\s*=\s*bad user", main, re.M | re.I):
            main = re.sub(r"(?m)^(\s*\[global\].*)$", r"\1\n   map to guest = bad user", main, count=1)
        plan.append(Put(MAIN, main))
    plan += [Run("testparm -s >/dev/null"), RELOAD] + firewall_step("Samba" if os.path.exists("/etc/ufw/applications.d/samba") else "445/tcp")
    if carry_out(ui, f"Share {path}?", plan, f"{path} is shared as {name}.",
                 [f"{'Everybody in the network' if not chosen else ' and '.join(chosen)} can {'read' if may == 'read' else 'read and change'} it."]):
        ip = (system.run(["hostname", "-I"])[1].split() or ["ADDRESS"])[0]
        ui.page(f"The share {name}", f"On Windows, type this in the Explorer:   \\\\{ip}\\{name}\n"
                f"On a Mac: Go, Connect to Server:         smb://{ip}/{name}\nOn Linux:                                 smb://{ip}/{name}\n"
                + (f"\nName:      {' or '.join(chosen)}\n" if chosen else "\nNo password is asked.\n")
                + (f"Password:  {word}\n\nWrite it down now. j++ doesn't keep it." if made else ""))


@action("shares.change")
@guided("Change who can use a share", "Which one", "Who", "What may they do")
def change(ui, w, target=None, **said):
    smb, nfs_ = samba_shares(ui), nfs_shares(ui)
    kind, name = one_share(w, smb, nfs_, said.get("path") or target)
    if kind == "nfs":
        path = next(p for f, _, p in nfs_ if f == name)
        where = w.ask("Who", "Address or network that may use it, like 10.0.0.5 or 10.0.0.0/24:", check=is_address)
        may = w.pick("What may they do", [("rw", "Read and change"), ("ro", "Only read")])
        line = f'"{name}" ' if " " in name else f"{name} "
        text = "".join(ln if ln.strip().partition(" ")[0].strip('"') != name else f"{line}{where}({may},sync,no_subtree_check)\n" for ln in (read(ui, path) or "").splitlines(True))
        carry_out(ui, f"Change who can use {name}?", [Put(path, text), Run("exportfs -ra", undo="exportfs -ra")], f"{where} can {'read and change' if may == 'rw' else 'read'} {name} now.",
                  ["This takes the place of who could use it before."])
        return
    old = next(s for n, s in smb if n == name)
    folder = old.get("path", "")
    who = w.pick("Who", [("some", "Only the people I pick   (with a name and password)"), ("all", "Everybody in the network   (no password)")])
    chosen = []
    if who == "some":
        names = [p[0] for p in people()]
        now = [n for n in old.get("valid users", "").replace(",", " ").split() if n in names]
        chosen = w.ask("People", "Who may use it? Names with a space between them:", " ".join(now), check=lambda t: next((f"There's no {n} here." for n in t.split() if n not in names), None)).split()
    may = w.pick("What may they do", [("change", "Read and change"), ("read", "Only read")])
    without = [n for n in chosen if n not in with_password(ui)]
    if without:
        ui.say(f"{' and '.join(without)} {'has' if len(without) == 1 else 'have'} no password for the shares yet. Type: set share password for {without[0]}", bad=True)
        return
    where = OURS if any(n == name for n, _ in sections(read(ui, OURS))) else MAIN
    text, inside = [], False
    for line in (read(ui, where) or "").splitlines():
        if re.match(r"\s*\[", line):
            inside = line.strip() == f"[{name}]"
            text.append(line)
            if inside:
                text += [f"   read only = {'no' if may == 'change' else 'yes'}", f"   valid users = {' '.join(chosen)}" if chosen else "   guest ok = yes"]
        elif not (inside and re.match(r"\s*(read only|writable|writeable|write ok|valid users|guest ok|public|guest only)\s*=", line, re.I)):
            text.append(line)
    plan = []
    if folder and system.have("setfacl") and not rights.fixed(folder):
        r = "rwX" if may == "change" else "rX"
        plan = rights.changing(ui, folder, *[f"setfacl -R -m u:{n}:{r} -- {q(folder)} && setfacl -R -d -m u:{n}:{r} -- {q(folder)}" for n in chosen or ["nobody"]], root=True)
    main = read(ui, MAIN) or ""
    if not chosen and where != MAIN and not re.search(r"^\s*map to guest\s*=\s*bad user", main, re.M | re.I):
        plan.append(Put(MAIN, re.sub(r"(?m)^(\s*\[global\].*)$", r"\1\n   map to guest = bad user", main, count=1)))
    plan += [Put(where, "\n".join(text) + "\n"), Run("testparm -s >/dev/null"), RELOAD, Run(f"smbcontrol smbd close-share {q(name)}", fine=True)]
    carry_out(ui, f"Change who can use {name}?", plan, f"{' and '.join(chosen) or 'Everybody in the network'} can {'read and change' if may == 'change' else 'read'} {name} now.",
              [f"Until now: {allowed(old)}.", "Who has it open right now has to open it again."])


def one_share(w, smb, nfs_, given):
    """Ask for a share. Returns ("smb", name) or ("nfs", folder)."""
    options = [(("smb", n), f"{n}   {s.get('path', '')}") for n, s in smb] + [(("nfs", f), f"{f}   for Linux (NFS)") for f, _, _ in nfs_]
    hit = next((v for v, t in options if given and (v[1] == given or t.split("   ")[1] == given)), None)
    return w.pick("Which one", options, given=hit, empty="This server shares no folders.")


@action("shares.stop")
@guided("Stop sharing a folder", "Which one")
def stop(ui, w, target=None, **said):
    smb, nfs = samba_shares(ui), nfs_shares(ui)
    kind, name = one_share(w, smb, nfs, said.get("path") or target)
    if kind == "nfs":
        path = next(p for f, _, p in nfs if f == name)
        text = "".join(ln for ln in (read(ui, path) or "").splitlines(True) if ln.split(" ")[0].strip('"') != name)
        plan = [Put(path, text), Run("exportfs -ra", undo="exportfs -ra")]
    else:
        where = OURS if any(n == name for n, _ in sections(read(ui, OURS))) else MAIN
        text, keep = [], True
        for line in (read(ui, where) or "").splitlines(True):
            if re.match(r"\s*\[", line):
                keep = line.strip() != f"[{name}]"
            if keep or line.startswith("#"):
                text.append(line)
        plan = [Put(where, "".join(text)), Run("testparm -s >/dev/null"), RELOAD, Run(f"smbcontrol smbd close-share {q(name)}", fine=True)]
    carry_out(ui, f"Stop sharing {name}?", plan, f"{name} isn't shared any more. Its files are still here.",
              ["Others can't open it any more. The folder and its files stay."])


@action("shares.who")
def who(ui, target=None):
    """target: the name of one share, or all of them."""
    rows = []
    if system.have("smbstatus") and not (target or "").startswith("/"):
        ok, out = look(ui, "smbstatus", "-b", root=True)
        found = [m.groups() for m in (re.match(r"\s*(\d+)\s+(\S+)\s+(\S+)\s+(\S+)", ln) for ln in out.splitlines()) if m]
        if target:
            ok, out = look(ui, "smbstatus", "-S", root=True)
            here = {m.group(1) for m in (re.match(rf"\s*{re.escape(target)}\s+(\d+)\s", ln) for ln in out.splitlines()) if m}
            found = [f for f in found if f[0] in here]
        rows = [(f[1], f[3], "Windows share") for f in found]
    if not target or target.startswith("/"):
        ok, out = look(ui, "ss", "-Htn", "state", "established", "sport = :2049")
        rows += [("-", ln.split()[-1].rsplit(":", 1)[0], "NFS") for ln in out.splitlines() if ln.split()]
    if rows:
        ui.page(f"Connected to {target}" if target else "Connected to the shares", table(sorted(set(rows)), ["Person", "From", "Kind"], of=lambda r: Thing("address", r[1])))
    else:
        ui.nothing(f"Nobody is connected to {target or 'the shares'} right now.")


@action("shares.password")
@guided("Password for the shares", "Who")
def password(ui, w, target=None, **said):
    name = w.pick("Who", [p[0] for p in people()], given=said.get("person") or target, empty="There are no people here yet. Type: add a person")
    word, made = w.password()
    if not need(ui, "samba acl", "Samba is the program that shares folders with Windows, Mac and Linux.", "smbd"):
        return
    if carry_out(ui, f"Give {name} a password for the shares?", [
            Run(["smbpasswd", "-s", "-a", name], data=f"{word}\n{word}\n", show=f"smbpasswd -a {name}   (with the password)")],
            f"{name} has a new password for the shares.", ["It is only for shared folders. The password to log in stays as it is."]) and made:
        ui.page("The new password", f"Name:      {name}\nPassword:  {word}\n\nWrite it down now. j++ doesn't keep it.")


def why_no_mount(out, host, share):
    for pattern, text in ((r"error\(13\)", "The name or the password is wrong, or this person may not open the share."), (r"error\(2\)|No such file", f"{host} has no share called {share}. To see its shares, look on that computer."),
                          (r"access denied by server", f"{host} doesn't share this with us. The address of this server has to be on its list."),
                          (r"error\((11[0-5])\)|timed out|No route|refused|not resolve|Name or service", f"{host} doesn't answer. Is it on, and is the name right?")):
        if re.search(pattern, out):
            return text
    return None


@action("shares.mount")
@guided("Connect to a share elsewhere", "Kind", "Server", "Share", "Folder here")
def mount(ui, w, target=None, **said):
    kind = w.pick("Kind", [("cifs", "Windows, Samba or most NAS boxes"), ("nfs", "Linux (NFS)")])
    host = w.ask("Server", "Name or address of the other computer:", given=said.get("host"), check=is_host)
    if kind == "cifs":
        share = w.ask("Share", "Name of the share there:", check=lambda t: "Only the name, without slashes." if re.search(r"[\\/\s]", t) else None)
        user = w.ask("Login name", "Login name there (empty when it needs none):", optional=True, check=lambda t: None if re.fullmatch(r"[^:;|=,+*?<>\"\[\]]{1,64}", t) else "A login name of Windows has no : ; , = and no quotes, and at most 64 letters.")
        word = w.ask("Password", f"Password of {user} there:", secret=True) if user else ""
    else:
        share = w.ask("Share", "Folder there, like /srv/data:", check=lambda t: None if t.startswith("/") and " " not in t else "It starts with /")
    guess = re.sub(r"[^a-zA-Z0-9_-]", "-", os.path.basename(share)) or host
    folder = w.ask("Folder here", "It shows up here in the folder:", guess and f"/mnt/{guess}",
                   check=new_folder)
    folder = absolute(folder)
    if not need(ui, "cifs-utils" if kind == "cifs" else "nfs-common", "This lets Linux open shares of other computers.",
                "mount.cifs" if kind == "cifs" else "mount.nfs"):
        return
    plan = [Run(f"mkdir -p {q(folder)}", undo=f"rmdir {q(folder)}")]
    options = "_netdev,nofail,x-systemd.device-timeout=15"
    source = f"//{host}/{share}" if kind == "cifs" else f"{host}:{share}"
    if kind == "cifs":
        me = 0 if os.geteuid() == 0 else os.getuid()
        if user:
            file = f"/etc/jpp/shares/{re.sub(r'[^a-zA-Z0-9_-]', '-', host + '-' + share)}"
            domain, _, short = user.rpartition("\\")
            plan.append(Put(file, f"username={short}\npassword={word}\n" + (f"domain={domain}\n" if domain else ""), "600", secret=True))
            options += f",credentials={file},uid={me}"
        else:
            options += f",guest,uid={me}"
        if system.run(["/sbin/modinfo", "nls_utf8"], plain=True)[0] == 0:          # small cloud kernels don't have it, and use utf8 anyway
            options += ",iocharset=utf8"
    fstab = (read(ui, "/etc/fstab") or "").rstrip("\n") + f"\n{source} {folder} {kind} {options} 0 0   # j++\n"
    plan += [Put("/etc/fstab", fstab.lstrip("\n")), Run("systemctl daemon-reload", undo="systemctl daemon-reload"),
             Run(f"mount {q(folder)}", undo=f"umount {q(folder)}", timeout=60, explain=lambda out: why_no_mount(out, host, share))]
    carry_out(ui, f"Connect to {source}?", plan, f"{source} is in {folder} now, also after a restart.")


@action("shares.unmount")
@guided("Disconnect a share", "Which one")
def unmount(ui, w, target=None, **said):
    rows = mounted(ui)
    folder = w.pick("Which one", list(zip([to for _, to in rows], lines_of([(src, to) for src, to in rows]))),
                    given=said.get("path") or target, empty="No shares of other computers are connected here.")
    fstab = read(ui, "/etc/fstab") or ""
    left = "".join(ln for ln in fstab.splitlines(True) if ln.split()[1:2] != [folder] or ln.startswith("#"))
    plan = [Run(f"umount {q(folder)}", undo=f"mount {q(folder)}")] if look(ui, "mountpoint", "-q", folder)[0] else []
    if left != fstab:
        plan += [Put("/etc/fstab", left), Run("systemctl daemon-reload", undo="systemctl daemon-reload")]
    carry_out(ui, f"Disconnect {folder}?", plan, f"{folder} is disconnected.",
              ["Its files stay on the other computer. Programs that use them here must be closed first."])


@action("shares.nfs")
@guided("Share with Linux servers", "Which folder", "Which servers", "What may they do")
def nfs(ui, w, target=None, **said):
    path = w.path("Which folder", "Share which folder?", "folder", given=said.get("path") or target)
    where = w.ask("Which servers", "Address or network that may use it, like 10.0.0.5 or 10.0.0.0/24:", check=is_address)
    may = w.pick("What may they do", [("rw", "Read and change"), ("ro", "Only read")])
    if not need(ui, "nfs-kernel-server", "This is the program that shares folders between Linux servers.", "exportfs"):
        return
    line = f"{path} {where}({may},sync,no_subtree_check)" if " " not in path else f'"{path}" {where}({may},sync,no_subtree_check)'
    text = (read(ui, NFS) or "# Folders shared with j++.\n").rstrip("\n") + f"\n{line}\n"
    ip = (system.run(["hostname", "-I"])[1].split() or ["ADDRESS"])[0]
    carry_out(ui, f"Share {path} with {where}?", [
        Put(NFS, text), Run("exportfs -ra", undo="exportfs -ra"), Run("systemctl enable --now nfs-server", undo="true")] +
        firewall_step(f"from {where} to any port 2049 proto tcp"),
        f"{path} is shared. On the other server, type: connect to a share. This server is {ip} there, and the folder {path}",
        ["People keep their number: the same person needs the same user number on both servers."])
