"""Permissions of files and folders, in plain words: who can read, who can change.

Before anything changes, the rights of everything inside are saved to a file, so undo puts
back exactly what was there, also for a folder with thousands of files.
"""
import base64
import grp
import json
import os
import pwd

from . import history, system
from .steps import (SELF, Run, absolute, action, carry_out, guided, look, need, needs_admin, people, q, table)

ACL = ("system.posix_acl_access", "system.posix_acl_default")


# ---------- saving and putting back (j++ --rights-save PATH FILE, j++ --rights-restore FILE) ----------

def _walk(path):
    yield path
    if os.path.isdir(path) and not os.path.islink(path):
        for folder, folders, files in os.walk(path):
            for n in folders + files:
                yield os.path.join(folder, n)


def save(args):
    path, to = args
    with open(os.open(to, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        for p in _walk(path):
            try:
                st, extra = os.lstat(p), {}
                if not os.path.islink(p):
                    for name in ACL:
                        try:
                            extra[name] = base64.b64encode(os.getxattr(p, name)).decode()
                        except OSError:
                            pass
                f.write(json.dumps([os.fsencode(p).hex(), st.st_mode & 0o7777, st.st_uid, st.st_gid, extra]) + "\n")
            except FileNotFoundError:
                pass
    return 0


def restore(args):
    with open(args[0]) as f:
        for line in f:
            name, mode, uid, gid, extra = json.loads(line)
            p = os.fsdecode(bytes.fromhex(name))
            try:
                st = os.lstat(p)
                if (st.st_uid, st.st_gid) != (uid, gid):
                    os.lchown(p, uid, gid)
                if os.path.islink(p):
                    continue
                for a in ACL:
                    if a in extra:
                        os.setxattr(p, a, base64.b64decode(extra[a]))
                    else:
                        try:
                            os.removexattr(p, a)
                        except OSError:
                            pass
                os.chmod(p, mode)
            except FileNotFoundError:
                pass
    return 0


def changing(ui, path, *cmds, root=None):
    """The steps for a change of rights: save them first, so all of it can be put back."""
    ui.ready()
    root = needs_owner(path) if root is None else root
    old = os.path.join(history.backup_dir(), "rights")
    steps = [Run(f"{SELF} --rights-save {q(path)} {q(old)}", undo=f"{SELF} --rights-restore {q(old)}", root=root, timeout=None,
                 show=f"(remember the rights of {path})")]
    return steps + [Run(c, root=root, timeout=None) for c in cmds]


def needs_owner(path):
    """Only the owner or an admin can change rights."""
    if os.geteuid() == 0:
        return False
    try:
        return os.lstat(path).st_uid != os.geteuid() or needs_admin(path, write=False)
    except OSError:
        return True


# ---------- who can do what ----------

def access(ui, path, names):
    """{name: (can read or open it, can change it)}, tried out as each person."""
    if not names:
        return {}
    script = "for u in " + " ".join(map(q, names)) + "; do r=no; w=no; " \
             f"runuser -u \"$u\" -- test -r {q(path)} -a ! -d {q(path)} -o -x {q(path)} -a -r {q(path)} 2>/dev/null && r=yes; " \
             f"runuser -u \"$u\" -- test -w {q(path)} 2>/dev/null && w=yes; echo \"$u $r $w\"; done"
    ok, out = look(ui, "sh", "-c", script, root=True, timeout=60)
    rows = [ln.split() for ln in out.splitlines()]
    return {r[0]: (r[1] == "yes", r[2] == "yes") for r in rows if len(r) == 3}


def closed_above(ui, path, who):
    """Folders above path that who can't go through."""
    found, folder = [], os.path.dirname(path)
    parents = []
    while folder not in ("/", ""):
        parents.append(folder)
        folder = os.path.dirname(folder)
    for p in reversed(parents):
        if not look(ui, "runuser", "-u", who, "--", "test", "-x", p, root=True)[0]:
            found.append(p)
            break                                   # what is behind it can't be seen yet
    return found


@action("perm.show")
@guided("Who can open it", "What")
def show(ui, w, target=None, **said):
    path = w.path("What", "Which file or folder?", given=said.get("path") or target)
    ok, out = look(ui, "stat", "-c", "%U|%G|%a|%F", path, root=needs_admin(path, write=False))
    if not ok:
        ui.fail(f"Couldn't look at {path}", out)
        return
    owner, group, mode, kind = out.strip().split("|")
    names = [p[0] for p in people()][:40]
    can = access(ui, path, names)
    services = access(ui, path, [n for n in ("www-data",) if _exists(n)])
    rows = [(n, "yes" if r else "no", "yes" if c else "no") for n, (r, c) in can.items()]
    rows += [(f"{n} (the web server)", "yes" if r else "no", "yes" if c else "no") for n, (r, c) in services.items()]
    extra = ""
    if system.have("getfacl"):
        ok, acl = look(ui, "getfacl", "-cp", path, root=needs_admin(path, write=False))
        more = [ln for ln in acl.splitlines() if ln.startswith(("user:", "group:")) and not ln.startswith(("user::", "group::"))]
        extra = "\n\nExtra rights:\n" + "\n".join("    " + ln for ln in more) if more else ""
    ui.page(f"Who can open {os.path.basename(path) or path}",
            f"Owner: {owner}     Group: {group}     In Linux: {mode}\n\n" +
            table(rows, ["Person", "Can read", "Can change"]) + "\n\nAn admin can always open and change everything." + extra)


def _exists(name):
    try:
        pwd.getpwnam(name)
        return True
    except KeyError:
        return False


def who_steps(ui, w, given, title="Who"):
    """Ask for a person or a group. Returns ("u" or "g", name)."""
    names = [p[0] for p in people()]
    groups = [g.gr_name for g in grp.getgrall() if 1000 <= g.gr_gid < 60000 and g.gr_name not in names]
    options = [(("u", n), n) for n in names] + [(("g", g), f"{g}   (the whole group)") for g in groups]
    options += [(("u", "www-data"), "www-data   (the web server)")] if _exists("www-data") else []
    if given:
        hit = next((v for v, _ in options if v[1] == given), None)
        if hit:
            return w.pick(title, [(hit, hit[1])], given=hit)
        if _exists(given):
            return w.pick(title, [(("u", given), given)], given=("u", given))
    return w.pick(title, options, given=given, empty="There are no other people here yet. Type: add a person")


@action("perm.give")
@guided("Let someone in", "What", "Who", "What may they do")
def give(ui, w, target=None, **said):
    path = w.path("What", "Which file or folder?", given=said.get("path") or (target if target and "/" in target else None))
    kind, name = who_steps(ui, w, said.get("person") or said.get("group"))
    words = getattr(ui, "typed", "").lower()
    given = "read" if "read" in words else "change" if any(x in words for x in ("edit", "change", "write")) else None
    what = w.pick("What may they do", [("read", "Only read"), ("change", "Read and change")], given=given)
    if not need(ui, "acl", "This lets j++ give rights to one person without changing them for others.", "setfacl"):
        return
    rights = "rX" if what == "read" else "rwX"
    folder = os.path.isdir(path)
    cmds = [f"setfacl -R -m {kind}:{q(name)}:{rights} -- {q(path)}"]
    if folder:                                      # new files in it get the same
        cmds.append(f"find {q(path)} -type d -exec setfacl -m d:{kind}:{q(name)}:{rights} {{}} +")
    above = []
    if kind == "u":
        above = closed_above(ui, path, name)
    steps = changing(ui, path, *cmds)
    lines = [f"{name} can {'read' if what == 'read' else 'read and change'} {path}" + (" and everything in it." if folder else ".")]
    for p in above:
        steps.append(Run(f"setfacl -m {kind}:{q(name)}:x -- {q(p)}", undo=f"setfacl -x {kind}:{q(name)} -- {q(p)}", root=needs_owner(p)))
        lines.append(f"To get there, {name} may also pass through {p}, without seeing what else is in it.")
    if carry_out(ui, f"Let {name} in?", steps, f"{name} can {what} {path} now.", lines) and kind == "u":
        for _ in range(6):                          # more closed folders can lie behind the first
            above = closed_above(ui, path, name)
            if not above:
                break
            ui.capture(["setfacl", "-m", f"u:{name}:x", "--", above[0]], root=True)


@action("perm.take")
@guided("Take access away", "What", "Who")
def take(ui, w, target=None, **said):
    path = w.path("What", "Which file or folder?", given=said.get("path") or (target if target and "/" in target else None))
    kind, name = who_steps(ui, w, said.get("person") or said.get("group"))
    cmds = []
    if system.have("setfacl"):
        cmds.append(f"setfacl -R -x {kind}:{q(name)},d:{kind}:{q(name)} -- {q(path)}")
    st = os.stat(path) if os.path.exists(path) else None
    if kind == "u" and st and _exists(name) and st.st_uid == pwd.getpwnam(name).pw_uid:
        ui.say(f"{name} is the owner of {path}. First give it another owner: change owner of {path}", bad=True)
        return
    can = access(ui, path, [name]) if kind == "u" else {}
    lines = [f"{name} can't use {path} any more, unless a rule for everybody lets them in."]
    if not cmds and not any(can.get(name, ())):
        ui.say(f"{name} can't open {path} anyway.")
        return
    if not cmds:
        cmds.append(f"chmod -R o-rwx -- {q(path)}")
        lines = ["Everybody except the owner and the group loses access, because that is how they got in."]
    if carry_out(ui, f"Take {path} away from {name}?", changing(ui, path, *cmds), f"{name} lost the access to {path}.", lines) and kind == "u":
        left = access(ui, path, [name]).get(name, (False, False))
        if left[0]:
            ui.say(f"{name} can still read {path}, because everybody can. To close it: make {path} private", bad=True)


@action("perm.owner")
@guided("Change the owner", "What", "New owner")
def owner(ui, w, target=None, **said):
    path = w.path("What", "Which file or folder?", given=said.get("path") or (target if target and "/" in target else None))
    names = [p[0] for p in people()] + ["root"] + [n for n in ("www-data", "postgres", "mysql", "redis", "mongodb") if _exists(n)]
    named_ = said.get("person") or said.get("to")
    if named_ and named_ not in names and _exists(named_):          # what a service runs as
        names.append(named_)
    name = w.pick("New owner", names, given=named_)
    group = grp.getgrgid(pwd.getpwnam(name).pw_gid).gr_name
    if fixed(absolute(path)):
        ui.say(f"{path} belongs to the system. Another owner would break the server.", bad=True)
        return
    carry_out(ui, f"Make {name} the owner?", changing(ui, path, f"chown -R {name}:{q(group)} -- {q(path)}", root=os.geteuid() != 0),
              f"{path} belongs to {name} now.", [f"{path} and everything in it gets {name} as its owner, and {group} as its group."])


def fixed(path):
    """Do its rights have to stay as they are? For people's home folders they don't."""
    from .guard import core
    return core(path) or not path.startswith("/home/") and system.needed(path) is not None


def _simple(ui, w, target, said, title, change, done, line):
    path = w.path("What", "Which file or folder?", given=said.get("path") or target)
    if fixed(path):
        ui.say(f"{path} belongs to the system. Other rights could break the server.", bad=True)
        return
    carry_out(ui, title.format(path), changing(ui, path, change.format(q(path))), done.format(path), [line])


@action("perm.private")
@guided("Make it private", "What")
def private(ui, w, target=None, **said):
    clear = "setfacl -R -b -- {0}; " if system.have("setfacl") else ""
    _simple(ui, w, target, said, "Make {} private?", clear + "chmod -R go-rwx -- {0}", "Only the owner can open {} now.",
            "Only its owner can read and change it, and admins of course.")


@action("perm.readonly")
@guided("Only reading for others", "What")
def readonly(ui, w, target=None, **said):
    _simple(ui, w, target, said, "Make {} read only for others?", "chmod -R u+rwX,go+rX,go-w -- {0}", "Others can read {} but not change it.",
            "Everybody on this server can read it. Only its owner can change it.")


@action("perm.run")
@guided("Let a script run", "Which file")
def run(ui, w, target=None, **said):
    path = w.path("Which file", "Which script or program?", "file", given=said.get("path") or target)
    ok, head = look(ui, "head", "-c", "4", path, root=needs_admin(path, write=False))
    lines = [f"You can start it with: {path}"]
    if ok and not head.startswith(("#!", "\x7fEL")):
        lines.append("Its first line doesn't say what should run it. For a shell script, that line must be: #!/bin/bash")
    carry_out(ui, f"Let {os.path.basename(path)} run?", changing(ui, path, f"chmod +x -- {q(path)}"), f"{path} can run now.", lines)


@action("perm.web")
@guided("Right settings for a website", "Which folder", "May the site change its own files")
def web(ui, w, target=None, **said):
    roots = sorted({r for _, _, p in system.nginx_sites() for r in system.site_values(p, "root")})
    given = said.get("path") or target
    if not given and roots:
        given = w.pick("Which folder", [(r, r) for r in roots] + [("", "Another folder")]) or None
    path = given if given in roots else w.path("Which folder", "Folder of the website?", "folder", given=given)
    if fixed(path):
        ui.say(f"{path} belongs to the system, so I leave it alone.", bad=True)
        return
    write = w.yes("May the site change its own files", "Yes, for uploads and updates from the site itself", "No, only reading. This is safer")
    if not _exists("www-data"):
        ui.say("There's no web server here yet. Type: install web server", bad=True)
        return
    mode = "u+rwX,g+rwX,o-rwx" if write else "u+rwX,g+rX,g-w,o-rwx"
    if not carry_out(ui, f"Fix the rights of {path}?", changing(
            ui, path, f"chgrp -R www-data -- {q(path)}", f"chmod -R {mode} -- {q(path)}", f"find {q(path)} -type d -exec chmod g+s {{}} +",
            root=os.geteuid() != 0), f"The web server can {'read and change' if write else 'read'} {path}.",
            [f"The owner stays the same. The web server gets {'reading and changing' if write else 'reading'} rights, others get nothing."]):
        return
    above = closed_above(ui, path, "www-data")
    if above:
        ui.say(f"The web server still can't get in, because {above[0]} is closed for it. "
               f"Type: let www-data read {above[0]}", bad=True)


