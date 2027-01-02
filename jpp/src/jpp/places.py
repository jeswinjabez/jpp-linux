"""What the folder view can show: a folder, the files that a search found, the biggest things in a folder, the Trash, what is
inside a packed file, and all places with logs. folders.py draws them and has the keys."""
import os
import re
import stat
import tarfile
import time
import zipfile

from . import files, system
from .folders import Source, Tile, sizes
from .steps import look
from .theme import S
from .things import Thing
from .trail import quote

TEXT = re.compile(r"(?i)\.(txt|log|md|conf|cfg|cnf|ini|json|xml|ya?ml|toml|html?|css|m?js|ts|jsx|tsx|vue|py|sh|bash|zsh|php|pl|rb|go|rs|c|h|cpp|java|lua|sql|csv|tsv|service|timer|socket|mount|target|rules|env|list|sources|"
                  r"pem|crt|cer|csr|key|pub|asc|diff|patch|properties|desktop|htaccess|gitignore|template|j2|tf|lock|rst|tex|ovpn|network|link|netdev|zone|bak|old|orig|save|dist|sample|example)(\.\d+)?$")
OTHER = re.compile(r"(?i)\.(png|jpe?g|gif|webp|ico|bmp|svgz|mp[34]|mkv|avi|mov|flac|wav|ogg|pdf|docx?|xlsx?|pptx?|odt|iso|img|qcow2|vmdk|deb|rpm|so|a|o|pyc|bin|dat|db|sqlite3?|ibd|frm|myd|myi|woff2?|ttf|otf|eot|jar|pcap(ng)?|swp|mo)(\.\d+)*$")


def kind_of(path):
    """Which picture a file gets: by its name, and else by how it starts."""
    if files.PACKED.search(path) or re.search(r"(?i)\.(gz|xz|bz2|zst)$", path):
        return "packed"
    if TEXT.search(path):
        return "text"
    if OTHER.search(path):
        return "other"
    try:
        st = os.stat(path)
        if not stat.S_ISREG(st.st_mode):
            return "other"
        with open(path, "rb") as f:
            start = f.read(600)
    except OSError:
        return "text" if path.startswith(("/etc/", "/var/log/")) else "other"
    if start[:4] == b"\x7fELF" or start[:2] == b"#!" and st.st_mode & 0o111:
        return "program"
    return "other" if b"\0" in start else "text"


def tile_for(path, is_folder=None, size=None, when=None, name=None, **more):
    """The box of a real file or folder."""
    if is_folder is None or size is None and when is None:
        try:
            st = os.stat(path)
            is_folder, size, when = stat.S_ISDIR(st.st_mode), st.st_size, st.st_mtime
        except OSError:
            is_folder = bool(is_folder)
    return Tile(name or os.path.basename(path) or path, "folder" if is_folder else lambda: kind_of(path), (lambda: sizes.of(path)) if is_folder else size, when, path, thing=files.file_thing(path, is_folder), **more)


def enter(ui, path):
    """What opening does: a folder or a packed file is gone into, a text opens in the text window."""
    if os.path.isdir(path):
        return Folder(path)
    if files.PACKED.search(path):
        inside = Packed(path)
        if inside.look(ui):
            return inside
        return None
    files.view(ui, path)
    return None


class Folder(Source):
    title, can = "Browse files", frozenset({"copy", "new", "paste", "rename", "trash", "several", "sort"})

    def __init__(self, path, picks=None):
        self.path = self.where = path
        self.name, self.picks = os.path.basename(path) or "/", picks
        if picks:
            self.can = frozenset()

    def line(self):
        return f"cd {quote(self.path)}"

    def crumbs(self, ui):
        return ["j++", "Files and storage", "Browse files", self.name]

    def tiles(self, ui):
        rows = files.listing(ui, self.path)
        sizes.only(self.path)
        found = [Tile("Use this folder", "use", note=self.path)] if self.picks in ("folder", "any") else []
        if self.path != "/":
            found.append(Tile("Up", "back", note=f"to {os.path.dirname(self.path)}"))
        return found + [tile_for(os.path.join(self.path, name), is_folder, size, when) for name, is_folder, size, when in rows]

    def up(self):
        return Folder(os.path.dirname(self.path), self.picks) if self.path != "/" else None

    def open(self, ui, tile):
        return Folder(tile.path, self.picks) if tile.kind == "folder" else enter(ui, tile.path)

    def thing(self, tile, many=()):
        return Thing("files", self.path, title=f"{len(many)} things", paths=[t.path for t in many]) if many else tile.thing

    def here(self, ui, many):
        return Thing("here", self.path, title=self.name, chosen=many)

    def delete(self, ui, tiles):
        files.trash(ui, tiles[0].path) if len(tiles) == 1 else files.trash_many(ui, [t.path for t in tiles])

    def says(self, tiles):
        return f"{system.many(len(tiles), 'thing')} in {self.path}"


class Found(Source):
    """Files from many folders: what a search found. notes: {path: words for the line under the name}. find: open them at this text."""

    can, note = frozenset({"copy", "trash", "several"}), "Nothing is left of what was found."

    def __init__(self, title, paths, notes=None, find="", said="", group=None):
        self.title, self.paths, self.notes, self.find, self.said, self.group = title, list(dict.fromkeys(paths)), notes or {}, find, said, group

    def tiles(self, ui):
        self.paths = [p for p in self.paths if os.path.lexists(p) or not os.access(os.path.dirname(p), os.X_OK)]
        found = []
        for p in self.paths:
            t = tile_for(p, more=os.path.dirname(p), note=self.notes.get(p, ""))
            t.thing.more["found"] = True
            found.append(t)
        return found

    def open(self, ui, tile):
        if self.find and not os.path.isdir(tile.path) and not files.PACKED.search(tile.path):
            files.view(ui, tile.path, self.find)
            return None
        return enter(ui, tile.path)

    thing, delete = Folder.thing, Folder.delete
    path = None

    def here(self, ui, many):
        return Thing("foundhere", self.title, title=self.title, chosen=many)

    def says(self, tiles):
        return self.said or f"{system.many(len(tiles), 'file')} found"


class Sizes(Source):
    """Folder size: what takes the most room, one level at a time."""

    title, can, wide, note = "Folder size", frozenset({"copy", "trash", "several"}), 34, "It is empty, or you may not look inside."

    def __init__(self, path):
        self.path = self.where = path
        self.name = os.path.basename(path) or "/"
        self.whole = 0

    def line(self):
        return f"{'' if os.access(self.path, os.R_OK | os.X_OK) else 'sudo '}du -xh --max-depth=1 {quote(self.path)} | sort -h"

    def crumbs(self, ui):
        return ["j++", "Files and storage", "Folder size", self.name]

    def tiles(self, ui):
        ui.say(f"Measuring {self.path}. This can take a minute...")
        ok, out = look(ui, "du", "-axB1", "--max-depth=1", self.path, root=True, timeout=600)
        ui.msg = ""
        rows = sorted(((int(s), p) for s, p in (ln.split("\t", 1) for ln in out.splitlines() if re.match(r"\d+\t/", ln))), reverse=True)
        self.whole = next((s for s, p in rows if p == self.path), 0) or 1
        found = [Tile("Up", "back", note=f"to {os.path.dirname(self.path)}")] if self.path != "/" else []
        for s, p in rows[:300]:
            if p == self.path or s <= 4096:
                continue
            share = round(12 * s / self.whole)
            t = tile_for(p, os.path.isdir(p), s, 0, note=f"{system.gigabytes(s):<8}{S['full_dot'] * max(1, share)}{S['empty'] * (12 - max(1, share))}")
            t.size, t.thing.more["found"] = s, True
            sizes.known[p] = s, time.monotonic()
            found.append(t)
        return found

    def up(self):
        return Sizes(os.path.dirname(self.path)) if self.path != "/" else None

    def at(self, path):
        return Sizes(path)

    def open(self, ui, tile):
        return Sizes(tile.path) if tile.kind == "folder" else enter(ui, tile.path)

    thing, here, delete = Folder.thing, Folder.here, Folder.delete

    def says(self, tiles):
        return f"{self.path} takes {system.gigabytes(self.whole)}"


class Trash(Source):
    """What was deleted, newest first."""

    title, can, note = "Trash", frozenset({"trash", "several"}), "The Trash is empty."
    where = ""

    def line(self):
        return f"ls -la {quote(files.TRASH)}"

    def crumbs(self, ui):
        return ["j++", "Files and storage", "Trash"]

    def tiles(self, ui):
        found = []
        for row in files.in_trash():
            place, was, when = row
            t = tile_for(place)
            t.when, t.more, t.data = when, f"from {os.path.dirname(was) or was}" if was.startswith("/") else "was replaced", row
            t.thing = Thing("trashed", t.name, row=row, title=t.name)
            found.append(t)
        return found

    def open(self, ui, tile):
        return InTrash(tile.path) if os.path.isdir(tile.path) else enter(ui, tile.path)

    def thing(self, tile, many=()):
        return Thing("trashes", "Trash", title=f"{len(many)} things", rows=[t.data for t in many]) if many else tile.thing

    def here(self, ui, many):
        return Thing("trashhere", "Trash", title="Trash", chosen=many)

    def delete(self, ui, tiles):
        if len(tiles) == 1:
            files.delete_for_good(ui, tiles[0].path)
        else:
            files.delete_many(ui, [t.data for t in tiles])

    tool = (("Put back", lambda ui, tiles: files.put_many_back(ui, [t.data for t in tiles])), ("Empty the Trash", lambda ui, tiles: files.trash_empty(ui)))

    def says(self, tiles):
        return f"{system.many(len(tiles), 'thing')} in the Trash"


class InTrash(Folder):
    """A folder that is in the Trash: only to look at."""

    can = frozenset()

    def __init__(self, path, picks=None):
        super().__init__(path)
        self.can, self.where = frozenset(), ""

    def crumbs(self, ui):
        return ["j++", "Files and storage", "Trash", self.name]

    @property
    def short(self):
        """Its place in the Trash, without the folder that the Trash itself is in."""
        return os.path.relpath(self.path, files.TRASH).split("/", 1)[-1]

    def tiles(self, ui):
        found = super().tiles(ui)
        for t in found:
            if t.kind == "back":
                t.note = "to the Trash" if isinstance(self.up(), Trash) else f"to {os.path.dirname(self.short)}"
        return found

    def says(self, tiles):
        return f"{system.many(len(tiles), 'thing')} in {self.short}, in the Trash"

    def up(self):
        return InTrash(os.path.dirname(self.path)) if not os.path.dirname(os.path.dirname(self.path)) == files.TRASH else Trash()

    def open(self, ui, tile):
        return InTrash(tile.path) if tile.kind == "folder" else enter(ui, tile.path)

    def here(self, ui, many):
        return None

    def thing(self, tile, many=()):
        return None


class Packed(Source):
    """What is inside a zip or tar file, as if it were a folder."""

    note = "It is empty."

    def __init__(self, path, inner="", rows=None):
        self.file, self.inner, self.rows = path, inner, rows
        self.title = self.name = os.path.basename(inner.rstrip("/")) or os.path.basename(path)
        self.where = path + ("  " + S["sep"] + "  " + inner if inner else "")
        self.path = None

    def line(self):
        name = quote(self.file)
        return f"unzip -l {name}" if self.file.lower().endswith(".zip") else f"tar -tvf {name}" if ".t" in self.file.lower() else f"7z l {name}"

    def crumbs(self, ui):
        return ["j++", "Files and storage", "Compress", self.name]

    def look(self, ui):
        """Read the list. False when that can't be done, after saying why."""
        kind = files.packed(self.file)
        try:
            if kind == "zip":
                with zipfile.ZipFile(self.file) as z:
                    self.rows = [(i.filename, i.file_size, i.is_dir(), time.mktime(i.date_time + (0, 0, -1))) for i in z.infolist()]
            elif kind == "tar":
                with tarfile.open(self.file) as t:
                    self.rows = [(m.name + "/" * m.isdir(), m.size, m.isdir(), m.mtime) for m in t]
            else:
                ui.say(f"j++ can't look inside a .{kind or os.path.splitext(self.file)[1].strip('.')} file. Type: extract {self.file}")
                return False
        except PermissionError:
            ok, out = look(ui, "tar", "-tvf", self.file, root=True, timeout=60)
            if not ok:
                ui.fail(f"Couldn't open {self.file}", out)
                return False
            found = [re.match(r"(\S)\S* \S+ +(\d+) \S+ \S+ (.*)", ln) for ln in out.splitlines()]
            self.rows = [(m.group(3).split(" -> ")[0], int(m.group(2)), m.group(1) == "d", 0) for m in found if m]
        except (OSError, zipfile.BadZipFile, tarfile.TarError, EOFError, ValueError) as e:
            ui.say(f"{os.path.basename(self.file)} can't be read: {e}", bad=True)
            return False
        self.rows = [(re.sub(r"^(\./|/)+", "", n), s, d, w) for n, s, d, w in self.rows]
        return True

    def tiles(self, ui):
        if self.rows is None and not self.look(ui):
            return []
        found = {}
        for name, size, is_folder, when in self.rows:
            if not name.startswith(self.inner) or name == self.inner:
                continue
            first, deeper, _ = name[len(self.inner):].partition("/")
            if not first:
                continue
            if deeper:
                t = found.setdefault(first, Tile(first, "folder", 0, when, data=self.inner + first + "/"))
                t.size = (t.size or 0) + (0 if is_folder else size)
            else:
                found[first] = Tile(first, "text" if TEXT.search(first) or "." not in first else "packed" if files.PACKED.search(first) else "other", size, when, data=name)
        back = [Tile("Up", "back", note=f"to {os.path.basename(self.inner.rstrip('/').rpartition('/')[0]) or os.path.basename(self.file)}")] if self.inner else []
        return back + sorted(found.values(), key=lambda t: (t.kind != "folder", t.name.lower()))

    def up(self):
        inner = self.inner.rstrip("/").rpartition("/")[0]
        return Packed(self.file, inner + "/" if inner else "", self.rows) if self.inner else None

    def open(self, ui, tile):
        if tile.kind == "folder":
            return Packed(self.file, tile.data, self.rows)
        return self.read(ui, tile)

    def read(self, ui, tile):
        """One file out of it, only to read."""
        from . import notepad
        if (tile.size or 0) > notepad.BIG:
            ui.say(f"{tile.name} is {system.gigabytes(tile.size)}. Extract the file first, then it opens.")
            return
        try:
            if files.packed(self.file) == "zip":
                with zipfile.ZipFile(self.file) as z:
                    data = z.read(tile.data)
            else:
                with tarfile.open(self.file) as t:
                    member = next((m for m in t if re.sub(r"^(\./|/)+", "", m.name) == tile.data), None)
                    f = t.extractfile(member) if member else None
                    data = f.read() if f else b""
        except (OSError, RuntimeError, KeyError, zipfile.BadZipFile, tarfile.TarError, EOFError, NotImplementedError) as e:
            ui.say(f"{tile.name} can't be read: {e}", bad=True)
            return
        if b"\0" in data[:8000]:
            ui.say(f"{tile.name} isn't text ({system.gigabytes(tile.size or 0)}). Extract the file to use it.")
            return
        notepad.show_text(ui, tile.name, data.decode("utf-8", "replace"))

    def thing(self, tile, many=()):
        return None

    def here(self, ui, many):
        return files.file_thing(self.file, False)

    @property
    def tool(self):
        return (("Extract here", lambda ui, tiles: files.extract(ui, self.file)), ("Extract to another folder", lambda ui, tiles: files.extract_to(ui, self.file)))

    def says(self, tiles):
        return f"{system.many(len(self.rows or []), 'thing')} inside {os.path.basename(self.file)}"


# ---------- things that j++ saved: backups, discs, recordings ----------

class Saved(Source):
    """Saved files that j++ knows more about than their name. rows(ui) gives the boxes, and what each of them is about says what
    can be done with it. A double click does what it does on a line of a list."""

    def __init__(self, title, rows, note, crumbs=(), tool=(), says=None, gone=None, where="", wide=0):
        self.title, self.rows, self.note, self.above, self.tool, self.said, self.gone, self.where = title, rows, note, crumbs, tool, says, gone, where
        self.can = frozenset({"several", "trash"}) if gone else frozenset()
        self.wide = wide

    def crumbs(self, ui):
        return ["j++", *self.above, self.title] if self.above else super().crumbs(ui)

    def tiles(self, ui):
        return self.rows(ui)

    def open(self, ui, tile):
        if callable(tile.data):
            return tile.data(ui)
        ui.open_thing(tile.thing)
        return None

    def delete(self, ui, tiles):
        self.gone(ui, tiles)

    def says(self, tiles):
        return self.said(tiles) if self.said else super().says(tiles)


class Inside(Folder):
    """A folder in a backup: look, and copy things out of it."""

    can = frozenset({"copy", "several"})

    def __init__(self, path, top, crumbs):
        super().__init__(path)
        self.can, self.top, self.above = Inside.can, top, crumbs

    def crumbs(self, ui):
        return ["j++", *self.above] + ([self.name] if self.path != self.top else [])

    def tiles(self, ui):
        return [t for t in super().tiles(ui) if t.kind != "back" or self.path != self.top]

    def up(self):
        return Inside(os.path.dirname(self.path), self.top, self.above) if self.path != self.top else None

    def at(self, path):
        return Inside(path, self.top, self.above) if path == self.top or path.startswith(self.top + "/") else Folder(path)

    def open(self, ui, tile):
        return Inside(tile.path, self.top, self.above) if tile.kind == "folder" else enter(ui, tile.path)

    def here(self, ui, many):
        return None


# ---------- where logs are ----------

REPORTS = "~/jpp-reports"
LOGS = [("/var/log", "The whole server"), ("/var/log/nginx", "Websites (nginx)"), ("/var/log/apache2", "Websites (Apache)"), ("/var/log/mysql", "MariaDB"), ("/var/log/postgresql", "PostgreSQL"), ("/var/log/redis", "Redis"),
        ("/var/log/mongodb", "MongoDB"), ("/var/log/samba", "Shared folders"), ("/var/log/apt", "Installed and updated software"), ("/var/log/letsencrypt", "HTTPS certificates"), ("/var/log/audit", "Security record"), ("/var/log/libvirt", "Virtual machines"),
        ("/var/log/jpp", "Written by j++")]


def log_folders():
    """[(path, what is in it)] of the places with logs that are here. The reports of j++ come first."""
    home = os.path.expanduser(REPORTS)
    return [(home, "Reports made by j++")] + [(p, what) for p, what in LOGS if os.path.isdir(p)]


def open_log_folder(ui, path):
    from .folders import listed
    if path == os.path.expanduser(REPORTS) and not os.path.isdir(path):
        ui.say("There are no reports yet. Create a report makes the first one, and it is saved here.")
        return
    listed(ui, Folder(path))


class Hits(Source):
    """What a search in all logs found: the system log and the files that have the words."""

    title, can = "Search logs", frozenset()

    def __init__(self, word, lines, paths):
        self.word, self.lines, self.paths = word, lines, paths

    def tiles(self, ui):
        found = [Tile("System log", "text", note=f"{system.many(len(self.lines), 'line')}, newest first", more="What all services wrote")] if self.lines else []
        for p, n in self.paths.items():
            t = tile_for(p, False, None, 0, note=system.many(n, "line") + (" or more" if n >= 1000 else ""), more=os.path.dirname(p))
            t.thing.more["found"] = True
            found.append(t)
        return found

    def open(self, ui, tile):
        if tile.path:
            files.view(ui, tile.path, self.word)
        else:
            system_log(ui, self.word, self.lines)

    def says(self, tiles):
        return f"{system.many(len(tiles), 'log')} with {self.word}"


def system_log(ui, word, lines):
    from .upkeep import log_line
    ui.page(f"Log lines with {word}, newest first", "\n".join(lines) or f"No log line has {word} in it.", command=f"journalctl -r -g {word}", things=log_line)


def search_logs(ui, word):
    """In the log of the system, in all log files, also older packed ones, and in the reports."""
    ui.say(f"Looking for {word} in all logs...")
    ok, out = look(ui, "journalctl", "-q", "--no-pager", "-r", "-n", "300", "-g", re.escape(word), root=True, timeout=60)
    lines = [ln for ln in out.splitlines() if ln.strip()] if ok else []
    where = ["/var/log"] + [d for d in [os.path.expanduser(REPORTS)] if os.path.isdir(d)]
    ok, out = look(ui, "sh", "-c", 'w=$1; shift; grep -rIicF -m 1000 --exclude="*.gz" --exclude-dir=journal -- "$w" "$@" 2>/dev/null; '
                   'find "$@" -name "*.gz" -size -20M -print0 2>/dev/null | xargs -0 -r zgrep -HicF -- "$w" 2>/dev/null', "sh", word, *where, root=True, timeout=90)
    paths = {}
    for ln in out.splitlines():
        path, _, n = ln.rpartition(":")
        if path.startswith("/") and n.isdigit() and int(n):
            paths[path] = int(n)
    ui.msg = ""
    if not paths:
        system_log(ui, word, lines)
        return
    from .folders import listed
    listed(ui, Hits(word, lines, dict(sorted(paths.items(), key=lambda x: (".gz" in x[0], -x[1])))))
