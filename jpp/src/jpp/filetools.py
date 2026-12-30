"""More for files: lock them with a password, checksums, files that are there twice, get one from the internet, and
protect one against every change."""
import collections
import hashlib
import os
import re
import urllib.parse

from . import system
from .steps import Run, absolute, action, carry_out, guided, is_url, look, need, needs_admin, q, there


def spare(path):
    """This path, or one with a number when it is taken."""
    from .files import free_name
    folder, name = os.path.split(path)
    return os.path.join(folder, free_name(folder, name))


SUMS = {32: "md5sum", 40: "sha1sum", 64: "sha256sum", 128: "sha512sum"}


@action("files.encrypt")
@guided("Lock a file with a password", "Which file", "Password", "The old file")
def encrypt(ui, w, target=None, **said):
    path = w.path("Which file", "Which file or folder?", "any", given=said.get("path") or target, check=there)
    word, made = w.password()
    old = w.yes("The old file", "Keep the open one too", "Move it to the Trash, when the locked one is ready")
    if not need(ui, "gpg", "gpg locks files with a password."):
        return
    path = absolute(path)
    folder = os.path.isdir(path)
    out = spare(path + (".tar.gz" if folder else "") + ".gpg")
    root = needs_admin(path, write=False) or needs_admin(os.path.dirname(out))
    lock = f"gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-fd 3 --symmetric --cipher-algo AES256 --no-symkey-cache -o {q(out)}"
    home = "h=$(mktemp -d); export GNUPGHOME=$h; trap 'rm -rf \"$h\"' EXIT; umask 077; "
    # the password comes in over standard input, never on the command line
    line = home + (f"set -o pipefail; read -r w; tar czf - -C {q(os.path.dirname(path))} {q(os.path.basename(path))} | {lock} 3<<<\"$w\"" if folder else f"set -o pipefail; read -r w; {lock} 3<<<\"$w\" {q(path)}")
    if not carry_out(ui, f"Lock {os.path.basename(path)} with a password?", [Run(line, undo=f"rm -f {q(out)}", data=word + "\n", root=root, show=f"gpg --symmetric -o {out} {path}", timeout=7200)],
                     f"{out} can only be opened with the password now. To open it, type: unlock file {out}", ["There is no way back without the password. Nobody can help then, also not j++."]):
        return
    if made:
        ui.page("The password", f"File:      {out}\nPassword:  {word}\n\nWrite it down now. j++ doesn't keep it.")
    if not old:
        from . import files
        files.trash_many(ui, [path])


@action("files.decrypt")
@guided("Open a locked file", "Which file", "Password")
def decrypt(ui, w, target=None, **said):
    path = w.path("Which file", "Which file? It ends in .gpg", "file", given=said.get("path") or target, check=lambda t: there(t) or (None if re.search(r"\.(gpg|pgp|asc)$", t) else "It should end in .gpg"))
    word = w.ask("Password", "Its password:", secret=True)
    if not need(ui, "gpg", "gpg opens locked files."):
        return
    path = absolute(path)
    folder = path.endswith(".tar.gz.gpg")
    out = spare(re.sub(r"(\.tar\.gz)?\.(gpg|pgp|asc)$", "", path))
    root = needs_admin(path, write=False) or needs_admin(os.path.dirname(out))
    open_ = f"gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-fd 3 --decrypt {q(path)} 3<<<\"$w\""
    home = "h=$(mktemp -d); export GNUPGHOME=$h; trap 'rm -rf \"$h\"' EXIT; umask 077; "
    t = q(out + ".part")
    if folder:
        line = home + f"set -o pipefail; read -r w; mkdir {t} && {open_} | tar xzf - -C {t} --strip-components=1 && mv {t} {q(out)} || {{ rm -rf {t}; exit 1; }}"
    else:
        line = home + f"set -o pipefail; read -r w; {open_} > {t} && mv {t} {q(out)} || {{ rm -f {t}; exit 1; }}"
    carry_out(ui, f"Open {os.path.basename(path)}?", [Run(line, undo=f"rm -rf {q(out)}", data=word + "\n", root=root, show=f"gpg --decrypt {path} > {out}", timeout=7200, explain=lambda o: "That password is wrong." if re.search(r"(?i)bad session key|decryption failed", o) else None)],
              f"The open copy is {out}. The locked one is still there.")


@action("files.checksum")
@guided("Checksum of a file", "Which file", "Compare with")
def checksum(ui, w, target=None, **said):
    path = absolute(w.path("Which file", "Which file?", "file", given=said.get("path") or target, check=there))
    want = w.ask("Compare with", "The checksum from the website, to compare. Nothing: just show it.", optional=True, check=lambda t: None if re.fullmatch(r"(?:[0-9a-fA-F]{2}){16,64}", (t.split() or [""])[0]) else "A checksum has only the digits 0 to 9 and the letters a to f.")
    want = want.split()[0].lower() if want else ""
    tools = [SUMS.get(len(want), "sha256sum")] if want else ["sha256sum", "md5sum"]
    root = needs_admin(path, write=False)
    ui.say(f"Reading {os.path.basename(path)}...")
    got = {}
    for t in tools:
        ok, out = look(ui, t, "--", path, root=root, timeout=1800)
        got[t] = out.split()[0].lstrip("\\") if ok and out.split() else "?"
    ui.say("")
    names = {"md5sum": "MD5", "sha1sum": "SHA-1", "sha256sum": "SHA-256", "sha512sum": "SHA-512"}
    if want:
        same = got[tools[0]] == want
        ui.say(f"It is the same. {os.path.basename(path)} arrived complete and unchanged." if same else f"NOT THE SAME. {os.path.basename(path)} is damaged, or not what the website meant. Don't use it.", bad=not same)
        if same:
            return
    ui.page(f"Checksum of {os.path.basename(path)}", "\n".join(f"{names[t]:<9}{v}" for t, v in got.items()) + (f"\n{'Expected':<9}{want}" if want else ""))


@action("files.same")
@guided("Files that are there twice", "Where", "What then")
def same(ui, w, target=None, **said):
    path = absolute(w.path("Where", "In which folder?", "folder", given=said.get("path") or target, check=there))
    ui.say(f"Comparing the files in {path}...")
    groups, unread = twice(ui, path)
    ui.say("")
    if not groups:
        ui.say(f"No file in {path} is there twice." + (f" I couldn't read {system.many(unread, 'file')}." if unread else ""))
        return
    room = sum(size * (len(names) - 1) for size, names in groups)
    lines = []
    for size, names in groups[:200]:
        lines += [f"## {system.gigabytes(size)}, {len(names)} times", *names, ""]
    what = w.pick("What then", [("show", "Show them"), ("trash", "Keep the oldest of each, move the others to the Trash")], hint=f"{system.many(sum(len(n) - 1 for _, n in groups), 'file')} too many, {system.gigabytes(room)} altogether.")
    if what == "show":
        ui.page("There twice or more", f"{system.gigabytes(room)} could be free.\n\n" + "\n".join(lines))
        return
    extra = [f for _, names in groups for f in names[1:]]
    if ui.sure(f"Move {system.many(len(extra), 'file')} to the Trash?", ["The oldest one of each stays where it is.", *extra[:12], *(["..."] if len(extra) > 12 else [])], 1):
        from . import files
        files.trash_many(ui, extra)


def twice(ui, path, least=1):
    """[(size, [paths, the oldest first])] of files with the same content, the biggest first; and how many couldn't be read."""
    sizes, unread = collections.defaultdict(list), 0
    for folder, names, files in os.walk(path):
        names[:] = [n for n in names if n not in (".git", "proc", "sys", ".Trash-0") and not os.path.islink(os.path.join(folder, n))]
        for n in files:
            p = os.path.join(folder, n)
            try:
                s = os.lstat(p)
            except OSError:
                unread += 1
                continue
            if (s.st_mode & 0o170000) == 0o100000 and s.st_size >= least:
                sizes[s.st_size].append((s.st_mtime, s.st_ino, p))
    out = []
    for size, rows in sizes.items():
        seen = {}
        for t, ino, p in sorted(rows):
            seen.setdefault(ino, (t, p))            # two names of one file take no extra room
        if len(seen) < 2:
            continue
        by = collections.defaultdict(list)
        for _, p in seen.values():
            try:
                by[digest(p, 65536)].append(p)
            except OSError:
                unread += 1
        for ps in by.values():
            if len(ps) < 2:
                continue
            full = collections.defaultdict(list)
            for p in ps:
                try:
                    full[digest(p) if size > 65536 else ""].append(p)
                except OSError:
                    unread += 1
            out += [(size, f) for f in full.values() if len(f) > 1]
    return sorted(out, key=lambda r: -r[0] * (len(r[1]) - 1)), unread


def digest(path, most=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        if most:
            h.update(f.read(most))
        else:
            for part in iter(lambda: f.read(1 << 20), b""):
                h.update(part)
    return h.digest()


@action("files.fetch")
@guided("Get a file from the internet", "Address", "Where to", "Checksum")
def fetch(ui, w, target=None, **said):
    url = w.ask("Address", "The web address of the file, like https://example.com/file.iso", given=said.get("url") or target, check=is_url)
    here = getattr(ui, "cwd", None) or os.getcwd()
    folder = absolute(w.path("Where to", "Into which folder?", "folder", given=said.get("to"), check=there) if said.get("to") else w.ask("Where to", "Into which folder?", here, check=lambda t: there(t) or (None if os.path.isdir(absolute(t)) else "That is no folder.")))
    want = w.ask("Checksum", "Its checksum from the website, to be sure. Nothing when there is none.", optional=True, check=lambda t: None if re.fullmatch(r"(?:[0-9a-fA-F]{2}){16,64}", t.split()[0]) and len(t.split()[0]) in SUMS else "That doesn't look like a checksum.")
    if not need(ui, "curl", "curl gets files from web addresses."):
        return
    name = os.path.basename(urllib.parse.unquote(urllib.parse.urlsplit(url).path)) or "download"
    ok, head = look(ui, "curl", "-sIL", "--max-time", "15", url, timeout=20)
    named = re.findall(r"(?im)^content-disposition:.*filename=\"?([^\";\r\n/]+)", head)
    sized = re.findall(r"(?im)^content-length: *(\d+)", head)
    out = spare(os.path.join(folder, os.path.basename(named[-1]) if named else name))
    size = int(sized[-1]) if sized else 0
    st = os.statvfs(folder)
    if size > st.f_bavail * st.f_frsize:
        ui.say(f"The file has {system.gigabytes(size)}, but only {system.gigabytes(st.f_bavail * st.f_frsize)} are free there.", bad=True)
        return
    root = needs_admin(folder)
    plan = [Run(f"curl -fL --retry 3 -sS -o {q(out + '.part')} {q(url)} && mv {q(out + '.part')} {q(out)} || {{ rm -f {q(out + '.part')}; exit 1; }}", undo=f"rm -f {q(out)}", root=root, show=f"curl -L -o {out} {url}", timeout=6 * 3600, explain=why)]
    if want:
        want = want.split()[0].lower()
        plan.append(Run(f"echo {q(want + '  ' + out)} | {SUMS[len(want)]} -c --status || {{ echo wrong; exit 1; }}", root=root, show=f"{SUMS[len(want)]} -c", explain=lambda o: "The checksum is NOT the same. The file is damaged or not what the website meant, so I deleted it."))
    carry_out(ui, f"Get {name}?", plan, f"{out} is there.", [f"It has {system.gigabytes(size)}."] if size else [])


def why(out):
    m = re.search(r"returned error: (\d+)", out)
    if m:
        return {"404": "There is no file at that address (404).", "403": "The website doesn't give that file to you (403).", "401": "The website asks for a login (401)."}.get(m.group(1), f"The website answered with the error {m.group(1)}.")
    return "There is no website with that name." if "Could not resolve" in out else "The website doesn't answer." if re.search(r"timed out|Failed to connect|refused", out) else None


@action("files.protect")
@guided("Protect a file against every change", "Which file")
def protect(ui, w, target=None, **said):
    path = absolute(w.path("Which file", "Which file or folder?", "any", given=said.get("path") or target, check=there))
    ok, out = look(ui, "lsattr", "-d", path, root=True)
    if not ok:
        ui.say("This disk can't protect single files.", bad=True)
        return
    folder = "-R " if os.path.isdir(path) else ""
    if "i" in out.split()[0]:
        carry_out(ui, f"Allow changes to {path} again?", [Run(f"chattr {folder}-i {q(path)}", undo=f"chattr {folder}+i {q(path)}")], f"{path} can be changed again.")
        return
    bad = next((d for d in ("/", "/etc", "/usr", "/var", "/home", "/root", "/boot", "/lib", "/bin", "/sbin", "/run", "/dev", "/proc", "/sys", "/tmp") if path == d), None)
    if bad:
        ui.say(f"{bad} must stay changeable, or the server doesn't work any more.", bad=True)
        return
    carry_out(ui, f"Protect {path} against every change?", [Run(f"chattr {folder}+i {q(path)}", undo=f"chattr {folder}-i {q(path)}")], f"Nobody can change, rename or delete {path} now, not even root. To allow it again, type: protect a file against every change",
              ["Programs that write into it get an error, and updates too."])


