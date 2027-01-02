"""The menus of the right mouse button: what can be done with the thing under the mouse.

Each kind of thing (things.py) has a function here that gives its jobs, the ones used most first, and
only those that work for it right now. The jobs themselves live in the files of the areas. The
last line of every menu is "More jobs...", which opens the same list as A.
"""
import os
import pwd
import re

from . import favorites, guard, spec, system

MENUS, OPENS = {}, {}           # {kind: function that gives the jobs}, {kind: what a double click does in a page}
AREA = {}                       # {kind: (area, screen)}: where "More jobs..." starts
PLACE = {}                      # {job: (area, screen)}
for _area, _screen, _job in spec.every():
    PLACE.setdefault(_job["action"], (_area["name"], _screen))


class Entry:
    """One line of a menu. does: a job, or a function that gets ui. mark: 1 asks first, 2 can't be undone.
    ask: this job usually starts straight away, but from the menu it asks first."""

    def __init__(self, label, does, target=None, mark=None, ask=False, said=None):
        self.label, self.does, self.target, self.ask, self.said = label, does, target, ask, said
        self.mark = mark if mark is not None else 1 if ask else spec.JOBS[does]["level"] if does in spec.JOBS else 0

    def start(self, ui, thing=None):
        ui.must_ask = bool(self.ask)
        try:
            if callable(self.does):
                self.does(ui)
            else:
                ui.run_action(self.does, self.target, self.said)
        finally:
            ui.must_ask = False


def menu(kind, area, screen="", opens=None):
    """Make a function the menu of a kind of thing. It gets (ui, thing) and gives Entry's; None is left out."""
    def keep(fn):
        assert kind not in MENUS, kind
        MENUS[kind], AREA[kind] = fn, (area, screen)
        if opens:
            OPENS[kind] = opens
        return fn
    return keep


def jobs_for(ui, thing):
    return [e for e in MENUS[thing.kind](ui, thing) if e]


def head(thing):
    return thing.title or str(thing.name)


# ---------- nothing under the mouse: the jobs of the screen ----------

def of(*jobs):
    """Jobs as they are, or (label, job) for another name."""
    return [Entry(j[0], j[1]) if isinstance(j, tuple) else Entry(spec.JOBS[j]["label"], j) for j in jobs]


EMPTY = {
    "": [("Health now", lambda ui: ui.show_health()), ("What's wrong?", "services.wrong"), "updates.check", "backup.now", "logs.errors", "updates.add"],
    "Keep it running": [("Health now", lambda ui: ui.show_health()), "logs.errors", ("What's wrong?", "services.wrong"), "updates.check", "updates.add"],
    "People and access": ["users.add", ("Add a group", "groups.add"), "users.who", "pass.rules"],
    "Apps and websites": ["sites.add", "db.create", "apps.new", "mailbox.add", ("Web server status", "web.status")],
    "Websites": ["sites.add", "sites.test", ("Web server status", "web.status")],
    "Databases": ["db.create", ("Back up all now", "db.backupall"), "db.connected", "db.slow"],
    "Containers": ["apps.new", "images.pull", ("Clean up unused", "images.clean")],
    "Mail server": ["mailbox.add", ("All mailboxes", "mailbox.list"), "mailname.add", "mailflow.search", ("Status of the mail server", "mailserver.status")],
    "Monitoring": ["graph.show", ("All servers", "graph.all"), "monitored.server", "monitored.web", ("How often reachable", "monitored.uptime"), "loghost.search"],
    "Files and storage": ["files.open", "files.find", "files.new", ("What's in the Trash", "trash.list"), "disks.free", "disks.biggest", "backup.now"],
    "Network": ["net.ping", "sites.test", "net.lookup", "net.ports", "vpn.add", ("VPN: who's connected", "vpn.status")],
    "Local network": [("Who has which address", "dhcp.status"), "forward.add", "names.add", "printer.add"],
    "Security": ["fw.open", "fw.block", ("Who logged in", "sec.last"), ("Run security checks", "check.all")],
    "Settings": ["set.about", "sys.zone", "net.rename", "updates.auto", "alerts.setup"],
    "Machines": ["vm.new", ("All virtual machines", "vm.list"), "lxc.new", ("All small Linux systems", "lxc.list"), "iso.get", ("My other servers", "servers.list")],
}


# Lists and pages that say how it is at this moment. Only these can be made again with Refresh.
LIVE = {"alerts.current", "services.all", "services.failed", "services.status", "services.logs", "services.wrong", "logs.errors", "logs.boot", "logs.kernel", "logs.search", "disks.free", "disks.busy", "users.who", "sys.uptime",
        "proc.top", "proc.cpu", "proc.mem", "proc.tree", "proc.person", "proc.files", "net.ports", "net.connected", "net.use", "db.connected", "db.running", "db.busy", "db.memory", "db.logs", "redis.clients", "apps.list", "apps.use", "apps.logs",
        "apps.healthy", "compose.logs", "shares.who", "vpn.status", "sec.last", "sec.failed", "sites.logs", "sitelogs.access", "sitelogs.today", "web.errorlog", "web.status", "mailflow.log"}


ALONE = {                       # lists with something of their own to do
    "trash.list": [("Empty the Trash", "trash.empty"), "trash.old", "trash.restore"],
    "servers.list": ["servers.add", "servers.check", "servers.run", "servers.update"],
    "jobs.list": ["jobs.add", "jobs.failed"],
    "backup.list": ["backup.new", "backup.now", "snap.make", "backup.old"],
    "fw.show": ["fw.open", "fw.close", "fw.block", ("Turn the firewall on or off", "fw.toggle")],
    "ban.list": ["fw.block", "ban.status", "ban.rules", "ban.trust"],
    "alerts.past": ["alerts.rules", "alerts.test", "alerts.pause"],
    "updates.sources": ["updates.addsource", "updates.check"],
    "roles.list": ["roles.give", "roles.about"],
    "disks.list": ["disks.free", "disks.add", "disks.health"],
}


def screen_jobs(ui):
    """(title, jobs, area, screen) for a click where there is nothing."""
    if ui.running in PLACE:                             # a list or page of a job is open
        area, screen = PLACE[ui.running]
        if ui.running in ALONE:
            return screen, of(*ALONE[ui.running]), area, screen
        return area, of(*EMPTY[area]), area, screen
    area, screen = ui.window()
    if not area:
        return (favorites.NAME, favorites.jobs(ui), "", "") if favorites.is_open(ui) else ("j++", of(*EMPTY[""]), "", "")
    options = next((s["options"] for s in spec.BY_NAME[area]["subs"] if s["name"] == screen), None)
    if options is None:
        return area, of(*EMPTY[area]), area, ""
    return screen, of(*(o["action"] for o in options[:8])), area, screen


# ---------- the cards ----------

@menu("card", "")
def card(ui, t):
    """A card: its own jobs, opening it, and Favorites."""
    it, pin = t.item, favorites.id_of(t.item)
    more = [favorites.entry(ui, pin)] if pin else []
    if it.kind == "area":
        return [Entry(f"Open {it.title}", lambda ui: ui.open_item(t.at))] + of(*it.data["top"]) + more
    if it.kind == "sub":
        return [Entry(f"Open {it.title}", lambda ui: ui.open_item(t.at))] + of(*(o["action"] for o in it.data[1]["options"][:7])) + more
    if it.kind == "option":
        return [Entry(it.title, it.data["action"])] + more
    if it.kind == "favorites":
        return [Entry(f"Open {it.title}", lambda ui: ui.open_item(t.at))] + favorites.jobs(ui)
    return [Entry(f"Open {it.title}" if it.kind == "pin" else "Open it", lambda ui: ui.open_item(t.at))] + more


@menu("pinned", "")
def pinned(ui, t):
    """A favorite in its box on the home screen."""
    return [Entry(f"Open {t.title}" if t.name.startswith("go:") else t.title, lambda ui: ui.run_action(t.name)), favorites.entry(ui, t.name), Entry("Open Favorites", lambda ui: ui.handle_text("favorites"))]


@menu("farserver", "Machines", "Many servers")
def farserver(ui, t):
    """A server in the box Machines on the home screen. t.name is empty for this server itself."""
    from . import servers
    pulse = ui.live.pulse
    m = pulse.find(t.name)
    show = Entry("Show it on the home screen", lambda ui: setattr(pulse, "view", t.name or None)) if pulse.viewed.name != t.title else None
    if not m:
        return [show, Entry("My servers", "servers.list"), Entry("Add a server", "servers.add")]
    return [show, Entry("Work on it", lambda ui: servers.work_there(ui, m)) if m.state == "on" else None, Entry("Log in", "servers.login", t.name), Entry("How it is doing", "servers.check", t.name),
            Entry("Log in without a password", "servers.key", t.name) if m.state == "away" else None, Entry("Groups", "servers.groups", t.name), Entry("Add a server", "servers.add"), Entry("Remove it from the list", "servers.remove", t.name)]


@menu("job", "")
def one_job(ui, t):
    return [Entry(t.title or spec.JOBS[t.name]["label"], t.name), favorites.entry(ui, t.name)]


# ---------- websites ----------

@menu("site", "Websites", "Sites", opens="sites.all")
def site(ui, t):
    on = next((o for n, o, _ in system.nginx_sites() if n == t.name), None)
    return [Entry("Test that it loads", "sites.test", t.name), Entry("Turn it off or on" if on is None else "Turn it off" if on else "Turn it on", "sites.toggle", t.name), Entry("Edit settings", "sites.settings", t.name, mark=0),
            Entry("Open its folder", "sites.folder", t.name), Entry("Site logs", "sites.logs", t.name), Entry("Errors today", "sitelogs.today", t.name),
            Entry("Get or renew HTTPS", "sites.https", t.name), Entry("How many visitors it takes", "sites.load"), Entry("Remove the site", "sites.remove", t.name)]


def first_five(ui, name, own=()):
    """What every service gets, and then its own jobs."""
    p = system.show_unit(name, "ActiveState", "CanReload")
    on, boot = p.get("ActiveState") in ("active", "reloading", "activating"), system.is_enabled(name)
    return [Entry("Restart", "services.restart", name) if on or p.get("ActiveState") == "failed" else None, Entry("Stop", "services.stop", name) if on else Entry("Start", "services.start", name),
            Entry("Reload settings", "services.reload", name) if on and p.get("CanReload") == "yes" else None, Entry("Status", "services.status", name), Entry("Logs", "services.logs", name), *own,
            at_boot(name, boot) if len([o for o in own if o]) < 4 else None]


def at_boot(name, now=None):
    now = now or system.is_enabled(name)
    return Entry(f"Start at boot: turn {'off' if now == 'enabled' else 'on'}", "services.boot", name) if now in ("enabled", "disabled") else None


def test_settings(name):
    from .upkeep import can_check
    return Entry("Check settings for mistakes", "services.check", name) if can_check(name) else None


@menu("web", "Websites", "Web server", opens="web.status")
def web(ui, t):
    name, state = t.name, system.is_active(t.name)
    return [Entry("Restart", "web.restart" if name == "nginx" else "services.restart", None if name == "nginx" else name), Entry("Reload settings", "services.reload", name) if state == "active" else None,
            test_settings(name), Entry("Stop", "services.stop", name) if state == "active" else Entry("Start", "services.start", name),
            Entry("Error log", "web.errorlog") if name == "nginx" else Entry("Log", "services.logs", name), at_boot(name), Entry("Status", "services.status", name)]


@menu("cert", "Websites", "HTTPS certificates", opens="https.one")
def cert(ui, t):
    ours = "/" not in str(t.name)
    return [Entry("When it expires", "https.one", t.name), Entry("Renew now", "https.renewone", t.name) if ours else None, Entry("Test the renewal", "https.test", t.name) if ours else None,
            Entry("Sites that use it", "https.sites", t.name), Entry("Revoke it", "https.revoke", t.name) if ours else None]


@menu("domain", "Websites", "Domains", opens="domains.check")
def domain(ui, t):
    return [Entry("Does it point here?", "domains.check", t.name), Entry("Which site uses it", "domains.site", t.name), Entry("www or no www", "domains.www", t.site) if t.site else None,
            Entry("Send it elsewhere", "domains.redirect", t.name), Entry("Remove it from its site", "domains.remove", t.name)]


def block(ip, label="Block this address"):
    """Nobody blocks the address they come from themselves."""
    return Entry(label, "fw.block", ip) if ip and ip != system.client_ip() and not re.match(r"127\.|::1$|fe80:", ip) else None


def copy_line(text):
    return Entry("Copy the line", lambda ui: ui.copy_out(text)) if text else None


@menu("visit", "Websites", "Site logs")
def visit(ui, t):
    return [copy_line(t.line), Entry("Show more from this visitor", "sitelogs.visitor", t.name) if t.name else None, Entry("Who owns this address", "net.owner", t.name) if t.name else None, block(t.name)]


# ---------- databases ----------

@menu("dbserver", "Databases", "Databases", opens="services.status")
def dbserver(ui, t):
    name = t.name
    on = system.is_active(name) == "active"
    power = Entry("Stop", "services.stop", name) if on else Entry("Start", "services.start", name)
    if "redis" in name or "valkey" in name:
        return [Entry("Restart", "services.restart", name), Entry("Status and memory use", "redis.status") if on else None, power, Entry("Save to disk now", "redis.save") if on else None,
                Entry("Clients connected", "redis.clients") if on else None, Entry("Log", "services.logs", name), Entry("Open Redis", "redis.open") if on else None]
    return [Entry("Restart", "services.restart", name), Entry("Status", "services.status", name), power, Entry("Slow queries", "db.slow", name) if on else None, Entry("Who's connected", "db.connected", name) if on else None,
            Entry("Error log", "db.logs", name), Entry("Back up all now", "db.backupall", name) if on else None, at_boot(name)]


def told(t, **more):
    """What a job about a database must know."""
    return {k: v for k, v in {"server": t.server, "database": t.database, **more}.items() if v}


@menu("database", "Databases", "Databases", opens="db.tables")
def database(ui, t):
    s = told(t, database=t.name)
    return [Entry("Back up now", "db.backup", said=s), Entry("Restore from a backup", "db.restore", said=s), Entry("Size and tables", "db.tables", said=s), Entry("Open query console", "db.console", said=s),
            Entry("Export", "db.export", said=s), Entry("Import", "db.import", said=s), Entry("Drop the database", "db.drop", said=s)]


def in_line(ui, t):
    """A double click on a table writes how its rows are shown into the line. Enter asks for them."""
    ui.prefill = f"SELECT * FROM {t.sql or t.name} LIMIT 20;"


@menu("table", "Databases", "Databases", opens=in_line)
def table(ui, t):
    s = told(t, table=t.name)
    return [Entry("Check and repair", "dbtable.check", said=s), Entry("Export", "dbtable.export", said=s),
            Entry("Export as CSV or Excel", "dbtable.sheet", said=s)]


@menu("dbfiles", "Databases", "Backups", opens="dbfiles.restore")
def dbfiles(ui, t):
    return [Entry("Bring it back", "dbfiles.restore", t.name), Entry("Delete it", "dbfiles.remove", t.name)]


@menu("dbquestion", "Databases", "Moving and importing", opens="dbquery.run")
def dbquestion(ui, t):
    return [Entry("Open it in its database", "dbquery.run", t.name), Entry("Get the answer by mail", "dbquery.mail", t.name), Entry("Forget it", "dbquery.remove", t.name)]


@menu("dbuser", "Databases", "Access", opens="db.running")
def dbuser(ui, t):
    s = told(t, dbuser=t.name)
    return [Entry("What they do right now", "db.running", said=s), Entry("From where they are connected", "db.connected", said=s), Entry("End their connections", "db.endconn", said=s), Entry("Copy the name", lambda ui: ui.copy_out(t.name))]


@menu("dbbackup", "Databases", "Backups", opens="dbbackup.check")
def dbbackup(ui, t):
    return [Entry("Restore", "db.restore", said={"path": t.name}), Entry("Take one table out", "dbbackup.table", t.name), Entry("Check that it opens", "dbbackup.check", t.name), Entry("Size and date", "files.details", t.name),
            Entry("Copy its path, to download it", lambda ui: ui.copy_out(t.name)), Entry("Delete it", "dbbackup.remove", t.name)]


# ---------- files ----------

def wish(t, what):
    """Something that the folder screen itself does."""
    return lambda ui: t.wish.append(what)


def keep(mode, paths):
    from .files import take
    return Entry("Copy" if mode == "copy" else "Cut", lambda ui: take(ui, mode, paths))


def stays(ui, path):
    """The server can't do without it where it is, or it is somebody's home: no Cut, Rename or Trash for it."""
    return guard.core(path) or any(p.pw_dir == path for p in pwd.getpwall())


def opened(ui, t):
    from .files import open_
    open_(ui, t.name)


@menu("file", "Files and storage", "Browse files", opens=opened)
def file(ui, t):
    p, fixed = t.name, stays(ui, t.name)
    return [Entry("Open", wish(t, "open") if t.wish is not None else lambda ui: opened(ui, t)), its_folder(t), keep("copy", [p]), *([] if fixed else [keep("cut", [p]), Entry("Rename", "files.rename", p, mark=0), Entry("Move to the Trash", "files.trash", p, ask=True)]),
            Entry("Who can read and change it", "perm.show", p), Entry("Write it to a USB stick", "usb.write", p) if p.lower().endswith(".iso") else Entry("Compress", "zip.make", p), Entry("Size and details", "files.details", p)]


def its_folder(t):
    """For something that a search found: where it is."""
    from .files import open_folder
    return Entry("Open its folder", lambda ui: open_folder(ui, os.path.dirname(t.name))) if t.found else None


def views(ui, t, order=True):
    """How the folder looks: small boxes or one line for each thing, and what comes first."""
    if t.wish is None:
        return []
    now, classic = ui.settings.get("folder order", "name"), ui.settings.get("folders") == "classic"
    orders = [Entry(text, wish(t, key)) for key, text in (("size", "Biggest first"), ("date", "Newest first"), ("name", "Sort by name")) if key != now] if order else []
    return orders + [Entry("Small boxes view", wish(t, "boxes")) if classic else Entry("Classic view, one line for each", wish(t, "classic"))]


def go_in(ui, t):
    from .files import open_folder
    open_folder(ui, t.name)


@menu("folder", "Files and storage", "Browse files", opens=go_in)
def folder(ui, t):
    p, fixed = t.name, stays(ui, t.name)
    return [Entry("Open", wish(t, "open") if t.wish is not None else lambda ui: go_in(ui, t)), its_folder(t), keep("copy", [p]), *([] if fixed else [keep("cut", [p]), Entry("Rename", "files.rename", p, mark=0), Entry("Move to the Trash", "files.trash", p, ask=True)]),
            Entry("Folder size", "disks.biggest", p), Entry("Who can read and change it", "perm.show", p), Entry("Rename many files in it", "files.many", p), Entry("Share on the network", "shares.add", p)]


@menu("packed", "Files and storage", "Compress", opens="zip.look")
def packed(ui, t):
    p = t.name
    return [Entry("Extract here", "zip.extract", p), Entry("Extract to another folder", "zip.into", p), Entry("See what's inside", wish(t, "open") if t.wish is not None else "zip.look", p), its_folder(t), keep("copy", [p]), keep("cut", [p]), Entry("Rename", "files.rename", p, mark=0),
            Entry("Move to the Trash", "files.trash", p, ask=True), Entry("Size and details", "files.details", p)]


@menu("files", "Files and storage", "Browse files")
def several(ui, t):
    from .files import pack_many, trash_many
    return [keep("copy", t.paths), keep("cut", t.paths), Entry("Move to the Trash", lambda ui: trash_many(ui, t.paths), ask=True), Entry("Compress into one zip", lambda ui: pack_many(ui, t.paths)), Entry("Choose nothing", wish(t, "none"))]


@menu("here", "Files and storage", "Browse files")
def here(ui, t):
    from .files import paste_many
    n = len(ui.clip[1]) if ui.clip else 0
    what = "" if not n else f" {os.path.basename(ui.clip[1][0])}" if n == 1 else f" {n} things"
    return [Entry(f"Paste{what}"[:40], lambda ui: paste_many(ui, *ui.clip, t.name)) if n else None, Entry("New text file", lambda ui: new_in(ui, t.name, "text")), Entry("New folder", lambda ui: new_in(ui, t.name, "folder")),
            Entry("Select all", wish(t, "all")), Entry("Choose nothing", wish(t, "none")) if t.chosen else None, Entry("Find a file here", "files.find"), Entry("Folder size", "disks.biggest", t.name), *views(ui, t),
            Entry("Who can read and change it", "perm.show", t.name)]


@menu("foundhere", "Files and storage", "Browse files")
def found_here(ui, t):
    return [Entry("Select all", wish(t, "all")), Entry("Choose nothing", wish(t, "none")) if t.chosen else None, *views(ui, t, order=False), Entry("Find a file", "files.find")]


def new_in(ui, folder, kind):
    from .files import new
    new(ui, folder=folder, kind=kind)


@menu("trashed", "Files and storage", "Trash")
def trashed(ui, t):
    from .files import delete_for_good, put_back
    return [Entry("Put it back", lambda ui: put_back(ui, t.row)), Entry("Look at it", wish(t, "open") if t.wish is not None else lambda ui: opened(ui, type(t)("file", t.row[0]))), Entry("Delete for good", lambda ui: delete_for_good(ui, t.row[0]), mark=2)]


@menu("trashes", "Files and storage", "Trash")
def several_trashed(ui, t):
    from .files import delete_many, put_many_back
    return [Entry("Put them back", lambda ui: put_many_back(ui, t.rows)), Entry("Delete them for good", lambda ui: delete_many(ui, t.rows), mark=2), Entry("Choose nothing", wish(t, "none"))]


@menu("trashhere", "Files and storage", "Trash")
def trash_itself(ui, t):
    return [Entry("Select all", wish(t, "all")), Entry("Choose nothing", wish(t, "none")) if t.chosen else None, Entry("Delete what is older than 30 days", "trash.old"), Entry("Empty the Trash", "trash.empty"), *views(ui, t, order=False)]


@menu("share", "Files and storage", "Network shares", opens="shares.who")
def share(ui, t):
    return [Entry("Who's connected", "shares.who", t.name), Entry("Change who can use it", "shares.change", t.name), Entry("Open its folder", lambda ui: go_in(ui, type(t)("folder", t.folder))) if t.folder else None,
            Entry("Stop sharing", "shares.stop", t.name)]


@menu("mounted", "Files and storage", "Network shares", opens=go_in)
def mounted(ui, t):
    return [Entry("Open the folder", lambda ui: go_in(ui, t)), Entry("Disconnect it", "shares.unmount", t.name)]


# ---------- users ----------

def locked(ui, t):
    """Is this person locked? None when that isn't known without asking for the admin password."""
    if t.locked is not None:
        return t.locked
    if os.geteuid() and not system.run(["sudo", "-n", "true"])[0] == 0:
        return None
    from .people import locked as is_locked, shadow
    state = shadow(ui).get(t.name)
    return is_locked(state) if state else None


@menu("person", "People and access", "People", opens="users.details")
def person(ui, t):
    from .people import sessions
    name, shut = t.name, locked(ui, t)
    first = {"twostep": [Entry("Two-step login", "twostep.on", name)], "hours": [Entry("Login hours", "hours.set", name)], "limits": [Entry("Limit memory and processor", "limits.set", name)],
             "quota": [Entry("Limit the disk room", "quota.set", name)], "sftp": [Entry("Allow normal login again", "sftp.free", name)]}.get(t.about)
    if first:                                               # from a list that is about one thing
        return [*first, Entry("Details of this person", "users.details", name), Entry("Reset password", "pass.reset", name), Entry("Lock or unlock" if shut is None else "Unlock" if shut else "Lock", "users.lock", name), Entry("Remove the person", "users.remove", name)]
    return [Entry("Reset password", "pass.reset", name), Entry("Lock or unlock" if shut is None else "Unlock" if shut else "Lock", "users.lock", name), Entry("Add to a group", "groups.join", name),
            Entry("Take admin away", "admin.take", name) if name in system.admins() else Entry("Make admin", "admin.give", name), Entry("Add a login key", "keys.add", name), Entry("Last logins", "sec.person", name),
            Entry("Log them out", "users.logout", name) if any(r[0] == name for r in sessions(ui)) else None, Entry("Remove the person", "users.remove", name)]


@menu("admin", "People and access", "Admin rights", opens="admin.can")
def admin(ui, t):
    return [Entry("What they can do", "admin.can", t.name), Entry("Last admin actions", "admin.log", t.name), Entry("Last logins", "sec.person", t.name), Entry("Take admin away", "admin.take", t.name) if t.name in system.admins() else None]


@menu("group", "People and access", "Groups", opens="groups.show")
def group(ui, t):
    from .people import SYSTEM_GROUPS
    s, own = {"group": t.name}, t.name not in SYSTEM_GROUPS
    return [Entry("Who's in it", "groups.show", t.name), Entry("Add a person", "groups.join", said=s), Entry("Take a person out", "groups.leave", said=s), Entry("Folders it can reach", "groups.folders", t.name),
            Entry("Rename", "groups.rename", t.name) if own else None, Entry("Remove the group", "groups.remove", t.name) if own else None]


@menu("key", "People and access", "Login keys", opens="keys.whose")
def key(ui, t):
    s = {"person": t.name, "key": t.key}
    return [Entry("Who it's for", "keys.whose", said=s), Entry("Key fingerprint", "keys.finger", said=s), Entry("Remove the key", "keys.remove", said=s)]


@menu("role", "People and access", "Roles", opens="roles.who")
def role(ui, t):
    r = t.role or t.name
    return [Entry("Who has this role", "roles.who", r), Entry("What it allows", "roles.about"), Entry("Give it to a person or group", "roles.give", said={"role": r}), Entry(f"Take it from {t.name}", "roles.take", t.name) if t.role else None]


# ---------- containers ----------

@menu("app", "Containers", "Running apps", opens="apps.details")
def app(ui, t):
    n = t.name
    on = t.running
    if on is None:
        from .containers import apps
        on = any(r[0] == n and r[2] == "running" for r in apps(ui))
    if not on:
        return [Entry("Start", "apps.start", n), Entry("Logs", "apps.logs", n), Entry("Why it stopped", "apps.why", n), Entry("Details", "apps.details", n), Entry("Remove the app", "apps.remove", n)]
    return [Entry("Restart", "apps.restart", n), Entry("Stop", "apps.stop", n), Entry("Logs", "apps.logs", n), Entry("Live logs", "apps.live", n), Entry("Open a shell inside", "apps.shell", n), Entry("CPU and memory", "apps.use", n),
            Entry("Ports it uses", "apps.ports", n), Entry("Update to a new image", "apps.update", n), Entry("Remove the app", "apps.remove", n)]


@menu("image", "Containers", "Images", opens="images.apps")
def image(ui, t):
    return [Entry("Start an app from it", "apps.new", said={"image": t.name}) if t.named else None, Entry("Update it (pull)", "images.pull", t.name) if t.named else None, Entry("Apps using it", "images.apps", t.name),
            Entry("Size", "images.size", t.name), Entry("Remove the image", "images.remove", t.name)]


@menu("group_of_apps", "Containers", "App groups", opens="compose.logs")
def group_of_apps(ui, t):
    f = t.name
    return [Entry("Start all", "compose.up", f) if not t.running else Entry("Restart all", "compose.restart", f), Entry("Stop all", "compose.down", f) if t.running else None, Entry("Update all", "compose.update", f),
            Entry("Logs", "compose.logs", f) if t.running else None, Entry("Edit settings", "compose.edit", f, mark=0)]


@menu("volume", "Containers", "App data", opens="volumes.apps")
def volume(ui, t):
    return [Entry("Size", "volumes.size", t.name), Entry("Apps using it", "volumes.apps", t.name), Entry("Back it up", "volumes.backup", t.name, ask=bool(t.used)), Entry("Put a backup back", "volumes.restore", t.name), Entry("Remove it", "volumes.remove", t.name)]


# ---------- networking ----------

@menu("netcard", "Network", "IP address", opens="net.cardip")
def netcard(ui, t):
    n = t.name
    on = t.on if t.on is not None else True
    return [Entry("Its addresses", "net.cardip", n), Entry("Turn it off" if on else "Turn it on", "net.card", n) if n != "lo" else None, Entry("Fixed or automatic address", "net.fixed", said={"card": n}) if n != "lo" else None,
            Entry("Traffic now", "net.use", n), Entry("Speed and errors", "net.cardspeed", n) if n != "lo" else None, Entry("Size of its packets", "net.mtu", n) if n != "lo" else None]


@menu("hook", "Keep it running", "Scheduled jobs", opens="hook.show")
def hook(ui, t):
    return [Entry("Address and secret", "hook.show", t.name), Entry("Logs", "services.logs", "jpp-webhooks"), Entry("Remove it", "hook.remove", t.name)]


@menu("address", "Network", "IP address", opens="net.owner")
def address(ui, t):
    ip = t.name.split("%")[0]
    if t.mine:
        return [Entry("Copy", lambda ui: ui.copy_out(ip)), Entry("Fixed or automatic address", "net.fixed", said={"card": t.card}) if t.card and t.card != "lo" else None, Entry("Who owns it", "net.owner", ip),
                Entry("How the internet sees this server", "net.public")]
    return [Entry("Copy", lambda ui: ui.copy_out(ip)), Entry("Ping it", "net.ping", ip), Entry("Who owns it", "net.owner", ip), Entry("Its logins", "sec.address", ip), block(ip, "Block it")]


@menu("port", "Network", "Ports", opens="net.port")
def port(ui, t):
    from .system import ssh_ports
    n = t.name
    return [Entry("Which app uses it", "net.port", n), Entry("Close it in the firewall", "fw.close", n) if not (n.isdigit() and int(n) in ssh_ports()) else None, Entry("Test it from here", "net.porthere", n),
            Entry(f"Stop {t.program}"[:40] if t.program and t.program != "?" else "Stop that app", "net.freeport", n) if not (n.isdigit() and int(n) in ssh_ports()) else None]


@menu("dnsserver", "Network", "DNS", opens="net.testdns")
def dnsserver(ui, t):
    d = t.name
    return [Entry("Test it", "net.testdns", d), Entry("Look up a name with it", "net.lookupat", d), Entry("Copy its address", lambda ui: ui.copy_out(d)), Entry("Stop using it", "net.dropdns", d) if not d.startswith("127.") else None]


@menu("server", "Machines", "Many servers", opens="servers.check")
def server(ui, t):
    return [Entry("Connect (SSH)", "servers.login", t.name), Entry("Ping", "net.ping", t.host) if t.host else None, Entry("Run a command on it", "servers.run", said={"server": t.name}), Entry("Health", "servers.check", t.name),
            Entry("Updates waiting", "servers.waiting", t.name), Entry("Make it like this server", "servers.like", t.name), Entry("Remove it from the list", "servers.remove", t.name)]


# ---------- security ----------

@menu("rule", "Security", "Firewall", opens="fw.words")
def rule(ui, t):
    s = {"rule": t.name}
    return [Entry("What it allows or blocks", "fw.words", said=s), Entry("Turn it off" if t.on else "Turn it on", "fw.pause", said=s), Entry("Change it", "fw.edit", said=s),
            Entry("Who owns the address", "net.owner", t.ip) if t.ip and "/" not in t.ip else None, Entry("Delete the rule", "fw.delete", said=s)]


@menu("blocked", "Security", "Firewall", opens="sec.address")
def blocked(ui, t):
    return [Entry("Unblock it", "fw.delete", t.name) if t.on else block(t.name, "Block it"), Entry("Look up who owns it", "net.owner", t.name) if "/" not in t.name else None,
            Entry("Its login attempts", "sec.address", t.name), Entry("Copy", lambda ui: ui.copy_out(t.name))]


@menu("banned", "Security", "Break-in protection", opens="ban.why")
def banned(ui, t):
    return [Entry("Unban it", "ban.free", t.name, ask=True), Entry("Why it was banned", "ban.why", t.name), Entry("Ban it for longer", "ban.longer", t.name), Entry("Look up who owns it", "net.owner", t.name),
            Entry("Its login attempts", "sec.address", t.name), Entry("Never ban it", "ban.trust", t.name)]


@menu("ssh", "Security", "Remote login")
def ssh(ui, t):
    return [Entry("Restart", "ssh.restart"), Entry("Who's connected", "users.who"), Entry(f"Password login: turn {'off' if t.password else 'on'}" if t.password is not None else "Password login on or off", "ssh.password"),
            Entry("Login as root on or off", "ssh.root"), Entry("Check settings", "services.check", t.name if t.name != "SSH" else "ssh"), Entry("Failed logins", "sec.failed")]


@menu("login", "Security", "Who logged in", opens="sec.person")
def login(ui, t):
    import pwd
    here = t.name in {u.pw_name for u in pwd.getpwall()}
    return [Entry(f"Logins of {t.name}"[:40], "sec.person", t.name) if here else None, Entry("Logins from this address", "sec.address", t.ip) if t.ip else None, Entry("Who owns this address", "net.owner", t.ip) if t.ip else None,
            block(t.ip), copy_line(t.line)]


@menu("update", "Security", "Security updates", opens="updates.what")
def update(ui, t):
    return [Entry("What it fixes" if t.security else "What changes", "updates.what", t.name), Entry("Install it now", "updates.one", t.name), Entry("Hold it back", "updates.hold", t.name), Entry("About the package", "updates.about", t.name)]


def the_command(ui, t):
    ui.page("The real command", "This ran:\n    " + (t.command or "-").replace("; ", "\n    "))


def who_did_it(ui, t):
    ui.say(f"{t.who or 'Nobody knows who'} did this on {t.when}" + (f", from {t.ip}." if t.ip and t.ip != "here" else "."))


def undo_one(ui, t):
    from . import history
    from .actions import undo_entry
    rows = history.load()
    n = next((n for n in range(len(rows) - 1, -1, -1) if rows[n] == t.entry), None)
    if n is None:
        ui.say("That change isn't in the list any more.", bad=True)
    else:
        undo_entry(ui, n, rows[n])


@menu("change", "Security", "History", opens=the_command)
def change(ui, t):
    return [Entry("Undo it", lambda ui: undo_one(ui, t), mark=1) if t.undo else None, Entry("Show the real command", lambda ui: the_command(ui, t)), Entry("Who did it", lambda ui: who_did_it(ui, t)),
            Entry("Copy the command", lambda ui: ui.copy_out(t.command)) if t.command else None, Entry(f"All changes by {t.who}"[:40], "audit.person", t.who) if t.who else None]


# ---------- upkeep ----------

@menu("service", "Keep it running", "Services", opens="services.status")
def service(ui, t):
    name = t.name
    if name in system.failed_services():
        return [Entry("What's wrong?", "services.wrong", name), Entry("Restart", "services.restart", name), Entry("Logs", "services.logs", name), Entry("Status", "services.status", name), Entry("Clear the failed mark", "services.clear", name),
                at_boot(name)]
    base = name.split("@")[0]
    known = {
        "ssh": lambda: [Entry("Who's connected", "users.who"), test_settings(name), Entry("Password login on or off", "ssh.password")],
        "cron": lambda: [Entry("All jobs", "jobs.list"), Entry("Add a job", "jobs.add")],
        "docker": lambda: [Entry("Running apps", "apps.list"), Entry("Disk used by Docker", "apps.space"), Entry("Clean up unused", "images.clean"), Entry("Settings of Docker", "docker.settings")],
        "postfix": lambda: [Entry("Mail waiting to go out", "mail.queue"), Entry("Send a test mail", "mail.test"), Entry("Retry waiting mail", "mail.retry"), Entry("Clear waiting mail", "mail.clear")],
        "systemd-timesyncd": lambda: [Entry("Is the clock right?", "sys.time"), Entry("Sync now", "sys.syncnow"), Entry("Time servers used", "sys.timeservers")],
        "fail2ban": lambda: [Entry("Banned addresses", "ban.list"), Entry("Unban an address", "ban.free", ask=True)],
        "nginx": lambda: [test_settings(name), Entry("Error log", "web.errorlog"), Entry("All sites", "sites.all")],
        "smbd": lambda: [Entry("Shared folders", "shares.list"), Entry("Who's connected", "shares.who")],
        "redis-server": lambda: [Entry("Memory use", "redis.status"), Entry("Clients connected", "redis.clients")],
        "mariadb": lambda: [Entry("Who's connected", "db.connected", name), Entry("Slow queries", "db.slow", name), Entry("Back up all now", "db.backupall", name)],
        "ufw": lambda: [Entry("Show the firewall", "fw.show"), Entry("Open a port", "fw.open")],
    }
    known.update({"sshd": known["ssh"], "chrony": known["systemd-timesyncd"], "mysql": known["mariadb"], "postgresql": known["mariadb"], "nmbd": known["smbd"], "podman": known["docker"]})
    return first_five(ui, name, known[base]() if base in known else [Entry("What's wrong?", "services.wrong", name), test_settings(name), Entry("Edit settings", "services.settings", name)])


@menu("process", "Keep it running", "Processes", opens="proc.about")
def process(ui, t):
    from .upkeep import close
    pid, name = t.name, t.program or "it"
    return [Entry("Close it", lambda ui: close(ui, int(pid), name, "TERM"), mark=1), Entry("Force close", lambda ui: close(ui, int(pid), name, "KILL"), mark=1), Entry("Details", "proc.about", pid),
            Entry("Files it has open", "proc.files", pid), Entry("Watch what it does", "proc.watch", pid), Entry("Give it less priority", "proc.nice", pid), Entry(f"Its service, {t.unit}"[:40], "services.status", t.unit) if t.unit else None]


@menu("disk", "Files and storage", "Disks and swap", opens="disks.free")
def disk(ui, t):
    from .upkeep import CHECKS, SYSTEM_DIRS
    own = t.folder in SYSTEM_DIRS or (t.folder or "").startswith(("/boot", "/etc", "/var/lib"))
    return [Entry("Free space", "disks.free"), Entry("Biggest folders", "disks.biggest", t.folder) if t.folder and os.path.isdir(t.folder) else None, Entry("Health", "disks.health"),
            (Entry("Disconnect it", "disks.mount", t.dev) if t.folder else Entry("Connect it", "disks.mount", t.dev)) if t.dev and t.fs and not own and not t.kids and t.fs not in ("LVM2_member", "linux_raid_member", "crypto_LUKS") else None,
            Entry("Check for errors", "disks.fsck", t.dev) if t.dev and t.fs in CHECKS else None, Entry("Change its name", "disks.label", t.dev) if t.dev and t.fs and not own else None, Entry("Format it", "disks.format", t.dev) if t.dev and not own and not t.folder else None]


@menu("swap", "Files and storage", "Disks and swap", opens="disks.swap")
def swap(ui, t):
    return [Entry("Size and use", "disks.swap"), Entry("Resize it", "disks.setswap"), Entry("Turn it off" if t.on else "Turn it on", "disks.swaptoggle", t.name)]


@menu("package", "Keep it running", "Updates and sources", opens="updates.about")
def package(ui, t):
    from .upkeep import services_of
    n = t.name
    if not system.installed(n):
        return [Entry("What it is", "updates.about", n), Entry("Install it", "updates.add", n)]
    held = n in system.run(["apt-mark", "showhold"], plain=True)[1].split()
    services = [x for x in services_of(n) if system.unit_exists(x)]
    return [Entry("What it is", "updates.about", n), Entry("Update it", "updates.one", n), Entry("Files it installed", "updates.files", n), Entry("Its service", "updates.service", n) if services else None,
            Entry("Let it update again" if held else "Hold it at this version", "updates.hold", n), Entry("Take an older version", "updates.older", n), Entry("Remove it", "updates.remove", n)]


@menu("source", "Keep it running", "Updates and sources", opens="updates.testsource")
def source(ui, t):
    return [Entry("Test it", "updates.testsource", t.name), Entry("Turn it off" if t.on else "Turn it on", "updates.dropsource", t.name), Entry("Remove it", "updates.removesource", t.name)]


@menu("task", "Keep it running", "Scheduled jobs", opens=lambda ui, t: job_do(ui, t, "result_of"))
def task(ui, t):
    j = t.job
    return [Entry("Run it now", lambda ui: job_do(ui, t, "run_job")), Entry("Last run and result", lambda ui: job_do(ui, t, "result_of")), Entry("Edit the time", lambda ui: job_do(ui, t, "edit")) if j.kind != "timer" else None,
            Entry("Pause it" if j.on else "Resume it", lambda ui: job_do(ui, t, "toggle_job"), mark=1), Entry("Delete the job", lambda ui: job_do(ui, t, "remove_job"), mark=1) if j.kind != "timer" else None]


def job_do(ui, t, what):
    from . import jobs
    if what == "edit":
        jobs.edit(ui, None, chosen=t.job)
    else:
        getattr(jobs, what)(ui, t.job)


@menu("backup", "Files and storage", "Backups and snapshots", opens="backup.copies")
def backup(ui, t):
    n = t.name
    return [Entry("Restore", "backup.restore", n), Entry("Check it", "backup.check", n), Entry("Kept copies, with size and date", "backup.copies", n), Entry("Back up now", "backup.now", said={"backup": n}),
            Entry("Copy it to another server", "backup.away", n), Entry("Stop this backup", "backup.remove", n)]


@menu("snapshots", "Files and storage", "Backups and snapshots", opens="backup.copies")
def snapshots(ui, t):
    return [Entry("All snapshots", "backup.copies", "snapshots"), Entry("Take a snapshot", "snap.make"), Entry("Go back to one", "snap.back"), Entry("Delete old ones", "backup.old")]


@menu("copy", "Files and storage", "Backups and snapshots", opens="backup.size")
def one_copy(ui, t):
    back = Entry("Go back to it", "snap.back", t.name) if t.of == "snapshots" else Entry("Restore", "backup.restore", t.of, said={"copy": t.name})
    return [back, Entry("Check it", "backup.check", t.of, said={"copy": t.name}), Entry("Size and date", "backup.size", t.name), Entry("Copy it elsewhere", "backup.export", t.name), Entry("Delete it", "backup.delete", t.name)]


@menu("saved", "Files and storage", "Backups and snapshots", opens="backup.size")
def saved(ui, t):
    return [Entry("Restore", "backup.unfile", t.name), Entry("Size and date", "backup.size", t.name), Entry("Copy it elsewhere", "backup.export", t.name), Entry("Copy its path, to download it", lambda ui: ui.copy_out(t.name)),
            Entry("Delete it", "backup.delete", t.name)]


@menu("logline", "Keep it running", "Logs")
def logline(ui, t):
    unit = next((u for u in dict.fromkeys([t.who, {"sshd": "ssh", "sshd-session": "ssh", "CRON": "cron"}.get(t.who), f"{t.who}".split("/")[0]]) if u and system.unit_exists(u)), None)
    words = re.sub(r"\s+", " ", t.said or "").strip()
    return [copy_line(t.name), Entry("Show the lines around it", "logs.around", t.when) if t.when else None, Entry(f"Only {unit}"[:40], "services.logs", unit) if unit else None,
            Entry("Search for this error", "logs.search", max(re.split(r"\d+|[\"'<>()\[\]]", words), key=len).strip()[:60]) if words else None]


# Where a kind of alert belongs.
ALERT_AT = {"service": "Keep it running/Services", "disk": "Files and storage/Disks and swap", "memory": "Keep it running/Processes", "cpu": "Keep it running/Processes", "backup": "Files and storage/Backups and snapshots",
            "certificate": "Websites/HTTPS certificates", "website": "Websites/Sites", "logins": "Security/Who logged in", "restart": "Keep it running/Server basics", "clock": "Keep it running/Server basics", "watched": "Monitoring/Servers and websites",
            "farfull": "Monitoring/Servers and websites", "rule": "Monitoring/Graphs", "heat": "Monitoring/Heat and power", "power": "Monitoring/Heat and power", "battery": "Monitoring/Heat and power", "raid": "Files and storage/RAID and volumes",
            **{f"db{k}": "Databases/Speed" for k in ("connections", "query", "answer", "limit")}, "dbcopy": "Databases/Copy on a second server"}


@menu("alert", "Keep it running", "Alerts")
def alert(ui, t):
    """What can be done about something that is wrong: its fix, more about it, the place where it belongs, and not now."""
    from . import doctor, watch
    key, name = watch.key_of({"kind": t.what, "name": t.name}), t.name

    def cause(line):
        return Entry("Fix it", lambda ui: doctor.whats_wrong(ui, line=line))
    fixes = {
        "service": lambda: [Entry("Fix it", "services.wrong", name), Entry("Restart it", "services.restart", name), Entry("Its logs", "services.logs", name)],
        "disk": lambda: [cause("the disk is full"), Entry("What takes the most room", "disks.biggest", name), Entry("Clean up", "disks.clean")],
        "memory": lambda: [cause("the memory is full"), Entry("Which programs use it", "proc.top", "memory")],
        "cpu": lambda: [Entry("Which programs use it", "proc.top", "cpu")],
        "backup": lambda: [Entry("Back up now", "backup.now", name), Entry("All backups", "backup.list")],
        "certificate": lambda: [Entry("Renew it", "https.renew"), Entry("All certificates", "https.list")],
        "website": lambda: [Entry("Test it", "sites.test", name)],
        "logins": lambda: [Entry("Who tries to break in", "sec.attackers"), Entry("Failed logins", "sec.failed"), Entry("Protect against break-ins", "ban.install")],
        "restart": lambda: [Entry("Restart the server", "sys.reboot")],
        "clock": lambda: [Entry("Set the clock", "sys.syncnow")],
    }.get(t.what, lambda: [Entry("What's wrong?", "services.wrong")])()
    place = ALERT_AT.get(t.what, "Keep it running/Alerts")
    return [*fixes, Entry("Go to the problem", lambda ui: ui.run_action(f"go:{place}")),
            *([Entry("Count it again", lambda ui: watch.count_again(ui, key))] if t.quiet else [Entry("Snooze for 1 hour", "alerts.mute", key), Entry("Mark as seen", "alerts.seen", key)])]


# ---------- virtual machines ----------

@menu("vm", "Machines", "Virtual machines", opens="vm.details")
def vm(ui, t):
    on = t.state != "off" if t.state else t.on
    return [Entry("Its text screen", "vm.console", t.name) if on else Entry("Start it", "vm.start", t.name), Entry("Its graphical screen", "vm.vnc", t.name) if on else None, Entry("Stop it", "vm.stop", t.name) if on else None,
            Entry("Restart it", "vm.restart", t.name) if on else None, Entry("Details", "vm.details", t.name), Entry("Make a snapshot", "vmsnap.make", t.name), Entry("Memory and processors", "vm.size", t.name),
            None if on else Entry("Copy it", "vm.copy", t.name), None if on else Entry("Rename it", "vm.rename", t.name), Entry("Delete it", "vm.remove", t.name)]


@menu("vmsnap", "Machines", "Snapshots", opens="vmsnap.back")
def vmsnap(ui, t):
    said = {"vm": t.vm}
    return [Entry("Go back to it", "vmsnap.back", t.name, said=said), Entry(f"Make a new one of {t.vm}", "vmsnap.make", t.vm), Entry("Delete it", "vmsnap.remove", t.name, said=said)]


@menu("iso", "Machines", "Installation discs")
def iso(ui, t):
    return [Entry("Make a virtual machine", "vm.new"), Entry("Delete it", "iso.remove", t.path)]


@menu("lxc", "Machines", "Linux systems", opens="lxc.details")
def lxc(ui, t):
    return [Entry("Go inside", "lxc.shell", t.name) if t.on else Entry("Start it", "lxc.start", t.name), Entry("Stop it", "lxc.stop", t.name) if t.on else None, Entry("Details", "lxc.details", t.name),
            Entry("Start with the server on or off", "lxc.boot", t.name), Entry("Limit its memory", "lxc.limit", t.name), None if t.on else Entry("Copy it", "lxc.copy", t.name), Entry("Delete it", "lxc.remove", t.name)]


# ---------- local network ----------

@menu("vpndevice", "Network", "VPN", opens="vpn.show")
def vpndevice(ui, t):
    return [Entry("Show its settings", "vpn.show", t.name), Entry("Remove it", "vpn.drop", t.name), Entry("Add another device", "vpn.add")]


@menu("lease", "Local network", "Addresses (DHCP)")
def lease(ui, t):
    return [Entry("Stop its fixed address", "dhcp.unfix", t.name) if t.on else Entry("Always give it this address", "dhcp.fixed", t.name, said={"ip": t.ip}), Entry("Test the connection", "net.ping", t.ip),
            Entry("Block it in the firewall", "fw.block", t.ip), Entry("Add a name for it", "names.add", said={"ip": t.ip})]


@menu("dnsname", "Local network", "Names (DNS)")
def dnsname(ui, t):
    return [Entry("Look it up", "net.lookup", t.name), Entry("Remove it", "names.drop", t.name), Entry("Add another name", "names.add")]


@menu("blockedsite", "Local network", "Names (DNS)")
def blockedsite(ui, t):
    return [Entry("Allow it again", "names.unblock", t.name), Entry("Block another website", "names.block")]


@menu("share_net", "Local network", "Internet sharing")
def share_net(ui, t):
    return [Entry("Stop sharing", "router.stop", t.name)]


@menu("forward", "Local network", "Internet sharing")
def forward(ui, t):
    return [Entry("Test the other computer", "net.ping", t.ip), Entry("Stop sending it on", "forward.remove", t.name), Entry("Send another port on", "forward.add")]


@menu("proxysite", "Local network", "Web proxy")
def proxysite(ui, t):
    from .netserver import proxy_blocked
    off = any(t.name == b or t.name.endswith("." + b) for b in proxy_blocked(ui))
    return [Entry("Allow it again", "proxy.unblock", next((b for b in proxy_blocked(ui) if t.name == b or t.name.endswith("." + b)), t.name)) if off else Entry("Block it", "proxy.block", t.name)]


# ---------- mail server ----------

@menu("mailbox", "Mail server", "Mailboxes", opens="mailbox.size")
def mailbox(ui, t):
    return [Entry("New password", "mailbox.password", t.name), Entry("Away message", "mailbox.away", t.name), Entry("How big it may get", "mailbox.size", t.name), Entry("Another address for it", "mailname.add"),
            Entry("Its last mails", "mailflow.search", t.name), Entry("Settings for its phone", "mailserver.program", t.name), Entry("Lock it" if t.on is not False else "Unlock it", "mailbox.lock", t.name), Entry("Remove it", "mailbox.remove", t.name)]


@menu("mailname", "Mail server", "More addresses")
def mailname(ui, t):
    rest = t.name.startswith("@")
    return [Entry("Change where it goes", "mailname.rest", t.name[1:]) if rest else Entry("Change where it goes", "mailname.add", t.name), None if rest else Entry("Its last mails", "mailflow.search", t.name),
            Entry("Remove it", "mailname.remove", t.name)]


@menu("mailsender", "Mail server", "Spam")
def mailsender(ui, t):
    return [Entry("Take it off the list", "spam.forget", t.name), Entry("Block another sender", "spam.block")]


@menu("mail", "Mail server", "In and out", opens="mailflow.search")
def mail(ui, t):
    real = "@" in t.name
    return [Entry("What happened to it", "mailflow.search", t.name) if real else None, Entry("Block this sender", "spam.block", t.name) if real else None, Entry("Never treat it as spam", "spam.allow", t.name) if real else None,
            Entry("Refused and returned mail", "mailflow.refused")]


# ---------- monitoring ----------

@menu("watched", "Monitoring", "Servers and websites", opens="graph.show")
def watched(ui, t):
    from . import monitor, servers
    here = t.name == monitor.here()
    known = any(s["name"] == t.name for s in servers.load())
    return [Entry("Show its graphs", "graph.show", t.name), Entry("How often it could be reached", "monitored.uptime"), Entry("Log in there", "servers.login", t.name) if known else None, Entry("Its logs", "loghost.show", t.name) if known else None,
            None if here else Entry("Stop watching it", "monitored.remove", t.name)]


@menu("watchedweb", "Monitoring", "Servers and websites", opens="monitored.speed")
def watchedweb(ui, t):
    return [Entry("How fast it answered", "monitored.speed", t.name), Entry("How often it could be reached", "monitored.uptime"), Entry("How much downtime is left", "monitored.budget"), Entry("Test it now", "sites.test", t.name.split("/")[0]), Entry("Stop watching it", "monitored.remove", t.name)]


@menu("watcheddevice", "Monitoring", "Routers and switches", opens="monitored.ports")
def watcheddevice(ui, t):
    return [Entry("Its traffic", "monitored.ports", t.name), Entry("How often it could be reached", "monitored.uptime"), Entry("Stop watching it", "monitored.remove", t.name)]


@menu("farlog", "Monitoring", "Logs of other servers", opens="loghost.show")
def farlog(ui, t):
    return [Entry("Read its logs", "loghost.show", t.name), Entry("Search in all logs", "loghost.search"), Entry("Take no logs from it any more", "loghost.stop", t.name)]


# ---------- printers, load balancing, takeover ----------

@menu("printer", "Local network", "Printers", opens="printer.why")
def printer(ui, t):
    return [Entry("Print a test page", "printer.test", t.name), Entry("What's waiting", "printer.queue"), Entry("Pause it" if t.on is not False else "Let it go on", "printer.toggle", t.name), Entry("Why doesn't it print?", "printer.why", t.name),
            Entry("Paper and two sides", "printer.options", t.name), Entry("For the whole network, or not", "printer.share", t.name), Entry("Make it the usual printer", "printer.default", t.name), Entry("Remove it", "printer.remove", t.name)]


@menu("printjob", "Local network", "Printers")
def printjob(ui, t):
    return [Entry("Delete it", "printer.cancel", t.name), Entry("Why doesn't it print?", "printer.why", t.printer) if t.printer else None]


@menu("balanced", "Local network", "Load balancing")
def balanced(ui, t):
    here = {"group": t.group}
    return [Entry("Take it out for now" if t.on is not False else "Put it back", "balance.pause", t.name, said=here), Entry("Add another server", "balance.server", t.group), Entry("Remove it from the sharing", "balance.unserver", t.name, said=here)]


@menu("standby", "Local network", "Load balancing")
def standby(ui, t):
    from . import servers
    known = any(s["name"] == t.name for s in servers.load())
    return [Entry("Move the shared address", "standby.move"), Entry("Log in there", "servers.login", t.name) if known else None, Entry("What must work", "standby.watch"), Entry("Stop taking over", "standby.remove")]


# ---------- Kubernetes and swarm ----------

@menu("node", "Apps and websites", "Kubernetes", opens="kube.events")
def node(ui, t):
    return [Entry("Let apps run here again" if t.paused else "Pause it, its apps move away", "kube.pause", t.name), Entry("What's wrong in Kubernetes", "kube.events"), Entry("Add another server", "kube.invite"), Entry("Take it out", "kube.drop", t.name)]


@menu("kubeapp", "Apps and websites", "Kubernetes", opens="kube.logs")
def kubeapp(ui, t):
    return [Entry("Its log", "kube.logs", t.name), Entry("More or fewer copies", "kube.scale", t.name) if t.app != "DaemonSet" else None, Entry("New version", "kube.update", t.name), Entry("Restart it", "kube.restart", t.name, ask=True),
            Entry("Go back to the version before", "kube.back", t.name), Entry("Go inside", "kube.shell", t.name), Entry("Name or port it is reached at", "kube.open", t.name) if t.app != "DaemonSet" else None,
            Entry("Open a port to it", "kube.port", t.name), Entry("Copies that follow the work", "kube.auto", t.name) if t.app != "DaemonSet" else None, Entry("Keep a folder of it", "kube.disk", t.name) if t.app == "Deployment" else None, Entry("Remove it", "kube.remove", t.name)]


@menu("kubespace", "Apps and websites", "Kubernetes")
def kubespace(ui, t):
    return [Entry("Make another namespace", "kube.space"), None if t.own else Entry("Remove it", "kube.unspace", t.name)]


@menu("kubesetting", "Apps and websites", "Kubernetes", opens="kube.value")
def kubesetting(ui, t):
    return [Entry("Show its values", "kube.value", t.name), Entry("Change its values", "kube.setting", t.name), Entry("Give it to an app", "kube.give", t.name), Entry("Remove it", "kube.unsetting", t.name)]


@menu("kubecron", "Apps and websites", "Kubernetes", opens="kube.cronlog")
def kubecron(ui, t):
    return [Entry("Log of the last run", "kube.cronlog", t.name), Entry("Run it now", "kube.cronnow", t.name), Entry("Let it run again" if t.off else "Pause it", "kube.cronpause", t.name), Entry("Remove it", "kube.uncron", t.name)]


@menu("kubedisk", "Apps and websites", "Kubernetes")
def kubedisk(ui, t):
    return [Entry("Delete it", "kube.undisk", t.name)]


@menu("kubechart", "Apps and websites", "Kubernetes")
def kubechart(ui, t):
    return [Entry("New version or other settings", "kube.chartup", t.name), Entry("Go back to an older state", "kube.chartback", t.name), Entry("Remove it", "kube.unchart", t.name)]


@menu("swarmnode", "Containers", "Swarm")
def swarmnode(ui, t):
    return [Entry("Let apps run here again" if t.paused else "Pause it, its apps move away", "swarm.pause", t.name), Entry("Add another server", "swarm.invite"), Entry("Take it out", "swarm.drop", t.name)]


@menu("swarmapp", "Containers", "Swarm", opens="swarm.logs")
def swarmapp(ui, t):
    return [Entry("Its log", "swarm.logs", t.name), Entry("More or fewer copies", "swarm.scale", t.name), Entry("New version", "swarm.update", t.name), Entry("Restart it", "swarm.restart", t.name, ask=True), Entry("Remove it", "swarm.remove", t.name)]


# ---------- runners, names at Cloudflare, own alert rules ----------

@menu("runner", "Keep it running", "Scheduled jobs")
def runner(ui, t):
    return [Entry("Its log", "services.logs", t.unit), Entry("Restart it", "services.restart", t.unit, ask=True), Entry("Remove it", "runner.remove", t.name)]


@menu("cloudname", "Websites", "Domains")
def cloudname(ui, t):
    return [Entry("Change it", "cloud.name", t.name, said={"domain": t.domain}), Entry("Remove it", "cloud.unname", t.name, said={"domain": t.domain})]


@menu("alertrule", "Monitoring", "Graphs")
def alertrule(ui, t):
    return [Entry("Remove it", "rule.remove", t.name), Entry("Add another one", "rule.add")]


# ---------- the Wi-Fi network of this server, the remote desktop, the Windows domain ----------

@menu("hotspot", "Network", "Wi-Fi", opens="wifi.guests")
def hotspot(ui, t):
    return [Entry("Who is in it", "wifi.guests"), Entry("Copy its name", lambda ui: ui.copy_out(t.name)), Entry("Turn it off", "wifi.unshare")]


@menu("desk", "Keep it running", "Server basics")
def desk(ui, t):
    return [Entry("End this desktop", "desk.end", t.name), Entry("Who may use the remote desktop", "desk.people"), Entry("About this person", "users.details", t.name)]


@menu("dcperson", "Machines", "Many servers")
def dcperson(ui, t):
    return [Entry("New password", "dc.password", t.name), Entry("Let this person log in again" if t.off else "Turn this person off", "dc.pause", t.name), Entry("Add to a group", "dc.group", said={"person": t.name}), Entry("Delete this person", "dc.unperson", t.name)]


@menu("dcgroup", "Machines", "Many servers")
def dcgroup(ui, t):
    return [None if t.own and t.name != "Domain Admins" else Entry("Who is in it", "dc.group", t.name), Entry("Make another group", "dc.group")]


# ---------- ready-made sites, sites from Git and on Apache ----------

@menu("webapp", "Websites", "Ready-made sites")
def webapp(ui, t):
    n = t.name
    return [Entry("Copy its address", lambda ui: ui.copy_out(t.url)) if t.url else None, Entry("New password", "webapp.password", n) if t.app == "wordpress" else None, Entry("PHP settings", "php.settings"),
            *([Entry("Get a free certificate", "sites.https", n), Entry("Keep copies of pages", "sitefast.cache", n), Entry("Limit visits per second", "sitefast.limit", n)] if system.web_server() == "nginx" else []), Entry("Remove it", "webapp.remove", n)]


@menu("gitsite", "Websites", "Ready-made sites", opens="gitsite.back")
def gitsite(ui, t):
    n = t.name
    return [Entry("Get the newest version now", "gitsite.update", n), Entry("Show an older version", "gitsite.back", n), Entry("How often it follows Git", "gitsite.auto", n), Entry("Key for the repository", "gitsite.key", n),
            Entry("Get a free certificate", "sites.https", n), Entry("Take it offline", "gitsite.remove", n)]


@menu("apachesite", "Websites", "Apache", opens="apache.logs")
def apachesite(ui, t):
    n = t.name
    return [Entry("Turn it on" if t.on is False else "Turn it off", "apache.toggle", n), Entry("Get a free certificate", "apache.https", n), Entry("Domains", "apache.domain", n), Entry("Ask for a password", "apache.protect", n),
            Entry("Send it to an app", "apache.proxy", n), Entry("Edit settings", "apache.edit", n), Entry("Logs", "apache.logs", n), Entry("Remove it", "apache.remove", n)]


# ---------- other databases ----------

@menu("otherdb", "Databases", "More databases", opens="apps.logs")
def otherdb(ui, t):
    n = t.name
    on = t.running
    return [Entry("Ask it yourself", "otherdb.console", n) if on else None, Entry("Restart", "apps.restart", n) if on else Entry("Start", "apps.start", n), Entry("Stop", "apps.stop", n) if on else None, Entry("Back it up", "otherdb.backup", n) if on else None,
            Entry("Bring a backup back", "otherdb.restore", n) if on else None, Entry("Logs", "apps.logs", n), Entry("CPU and memory", "apps.use", n) if on else None, Entry("Remove it", "otherdb.remove", n)]


# ---------- synced folders, the cloud, network disks ----------

@menu("sync", "Files and storage", "Sync and cloud")
def synced(ui, t):
    return [Entry("Make them the same now", "sync.now", t.name), Entry("Open the first folder", lambda ui: go_in(ui, type(t)("folder", t.folder))) if t.folder else None, Entry("Stop keeping them the same", "sync.remove", t.name)]


@menu("cloud", "Files and storage", "Sync and cloud", opens="cloud.files")
def cloud(ui, t):
    n = t.name
    return [Entry("What is in it", "cloud.files", n), Entry("Bring something back", "cloud.get", n), Entry("Copy something there", "cloud.send"), Entry("Folder here: on or off", "cloud.mount", n), Entry("Disconnect it", "cloud.remove", n)]


@menu("iscsi", "Files and storage", "Network disks")
def iscsi(ui, t):
    return [Entry("Use it as a folder", "disks.mount", t.disk) if t.disk else None, Entry("Copy its name", lambda ui: ui.copy_out(t.name)), Entry("Forget it" if t.off else "Disconnect it", "iscsi.disconnect", t.name)]


@menu("iscsigiven", "Files and storage", "Network disks")
def iscsigiven(ui, t):
    return [Entry("Stop giving it", "iscsi.take", t.name)]


# ---------- the directory, recordings, variables ----------

@menu("ldapperson", "People and access", "Company login")
def ldapperson(ui, t):
    n = t.name
    return [Entry("New password", "ldapserver.password", n), Entry("Put in a group, or take out", "ldapserver.member", n), Entry("Remove this person", "ldapserver.remove", n)]


@menu("ldapgroup", "People and access", "Company login")
def ldapgroup(ui, t):
    return [Entry("Put somebody in, or take out", "ldapserver.member", said={"group": t.name})]


@menu("recording", "People and access", "Limits and sessions", opens="record.play")
def recording(ui, t):
    return [Entry("Play it", "record.play", t.name), Entry(f"Stop recording {t.person}"[:40], "record.off", t.person) if t.person else None]


@menu("envvar", "People and access", "Limits and sessions")
def envvar(ui, t):
    s = {"name": t.name, **({"service": t.whose} if t.whose and t.whose != "everybody" else {"everybody": True})}
    return [Entry("Change it", "env.set", said=s), Entry("Remove it", "env.remove", said=s)]


# ---------- registries, ready-made apps ----------

@menu("registry", "Containers", "Registry and scan")
def registry(ui, t):
    from . import registry as r
    own = t.name == r.own(ui)
    return [Entry("Images in it", "registry.images", said={"host": t.name}), Entry("Send an image to it", "registry.push", said={"host": t.name}), Entry("Who may use it", "registry.person") if own else None, Entry("Log out", "registry.logout", t.name)]


@menu("stored", "Containers", "Registry and scan")
def stored(ui, t):
    return [Entry("Start an app from it", "apps.new", said={"image": t.image}), Entry("Delete it from the registry", "registry.drop", t.name)]


@menu("shopapp", "Containers", "Ready-made apps", opens="shop.new")
def shopapp(ui, t):
    if not t.here:
        return [Entry("Start it", "shop.new", t.name)]
    return [Entry("Details", "apps.details", t.here), Entry("Update to a new image", "apps.update", t.here), Entry("Change its ports or settings", "apps.change", t.here), Entry("Logs", "apps.logs", t.here), Entry("Remove the app", "apps.remove", t.here)]


# ---------- more networks ----------

@menu("netextra", "Network", "Cards and routes")
def netextra(ui, t):
    return [Entry("Remove it", "net.dropextra", t.name)]


@menu("wifi", "Network", "Wi-Fi", opens="wifi.connect")
def wifi(ui, t):
    if t.on:
        return [Entry("Is it working?", "net.all"), Entry("Forget it", "wifi.forget", t.name)]
    return [Entry("Connect", "wifi.connect", t.name)]


@menu("capture", "Network", "Traffic", opens="cap.list")
def capture(ui, t):
    return [Entry("Look at it", "cap.list", t.name), Entry("Delete it", "cap.remove", t.name)]


@menu("dynname", "Network", "DNS")
def dynname(ui, t):
    return [Entry("Send the address now", "dyndns.now"), Entry("Look it up", "net.lookup", t.name), Entry("Stop following", "dyndns.remove", t.name)]


@menu("sleeper", "Network", "", opens="wake.up")
def sleeper(ui, t):
    return [Entry("Wake it", "wake.up", t.name), Entry("Forget it", "wake.forget", t.name)]


# ---------- what goes out, countries, locks ----------

@menu("outrule", "Security", "Firewall")
def outrule(ui, t):
    return [Entry("Remove the rule", "fwout.remove", t.name)]


@menu("country", "Security", "Firewall")
def country(ui, t):
    return [Entry("Take it off the list" if t.only else "Let it in again", "fwland.free", t.name), Entry("Add another country", "fwland.block")]


@menu("locked", "Security", "Encrypted disks", opens="crypt.open")
def encrypted(ui, t):
    n = t.name
    if t.fresh:
        return [Entry("Erase it and make it free", "crypt.remove", n)]
    return [Entry("Open it", "crypt.open", n) if not t.open else Entry("Lock it", "crypt.close", n) if not t.own else None, Entry("Change its password", "crypt.password", n), Entry("Only open it by hand" if t.auto else "Open it at every start", "crypt.auto", n) if not t.own else None,
            Entry("Save its start", "crypt.header", n), Entry("Erase it", "crypt.remove", n) if not t.own else None]


@menu("virusfile", "Security", "Viruses and changes")
def virusfile(ui, t):
    return [Entry("Lock it away", "virus.lock", t.name), Entry("Copy its path", lambda ui: ui.copy_out(t.name))]


@menu("changedfile", "Security", "Viruses and changes")
def changedfile(ui, t):
    return [Entry("Copy its path", lambda ui: ui.copy_out(t.name)), Entry("The changes are right", "alarm.ok"), Entry("Who changed what in j++", "audit.show")]


@menu("owncert", "Security", "Own certificates")
def owncert(ui, t):
    n = t.name
    return [Entry("Use it for a site", "ca.use", n), Entry("Get it as a file", "ca.get", n), Entry("Make a new one with this name", "ca.new", n) if t.days is not None and t.days < 60 else None, Entry("Delete it", "ca.remove", n)]


@menu("secret", "Security", "Passwords and keys", opens="safe.get")
def secret(ui, t):
    return [Entry("Show or copy it", "safe.get", t.name), Entry("Change it", "safe.add", t.name), Entry("Throw it out", "safe.remove", t.name)]


@menu("armor", "Security", "Locks")
def armor(ui, t):
    return [Entry("Lock it in, or let it out", "armor.mode", t.name), Entry("What was refused", "armor.refused", t.name)]


@menu("usb", "Security", "Locks")
def usb(ui, t):
    return [Entry("Allow it", "usb.allow", t.name) if t.blocked else None, Entry("Which USB devices work", "usb.block")]


# ---------- kernels, RAID, volumes, backups, logs ----------

@menu("kernel", "Keep it running", "Kernel and Debian")
def kernel(ui, t):
    return [Entry("Start with it next time", "kernel.choose", t.name) if not t.next else Entry("It starts next time: restart now", "sys.reboot") if not t.running else None, Entry("Remove it", "kernel.remove", t.name) if not t.running and not t.next else None,
            Entry("Copy its name", lambda ui: ui.copy_out(t.name))]


@menu("tunable", "Keep it running", "Kernel and Debian", opens="kernel.set")
def tunable(ui, t):
    return [Entry("Change it", "kernel.set", t.name), Entry("Take it back", "kernel.unset", t.name) if t.own else None]


@menu("module", "Keep it running", "Kernel and Debian")
def module(ui, t):
    return [Entry("Unload it", "modules.unload", t.name) if not t.busy else None, Entry("Never load it", "modules.block", t.name)]


@menu("raid", "Files and storage", "RAID and volumes")
def raid(ui, t):
    return [Entry("Replace or add a disk", "raid.replace", t.name), Entry("Check it", "raid.check", t.name), Entry("Take it apart", "raid.remove", t.name)]


@menu("volgroup", "Files and storage", "RAID and volumes", opens="lvm.volume")
def volgroup(ui, t):
    return [Entry("Make a volume in it", "lvm.volume", t.name), Entry("Add a disk to it", "lvm.adddisk", t.name), Entry("Remove it", "lvm.remove", t.name)]


@menu("lvolume", "Files and storage", "RAID and volumes")
def lvolume(ui, t):
    return [Entry("Open its folder", lambda ui: go_in(ui, type(t)("folder", t.folder))) if t.folder and t.folder.startswith("/") and t.folder != "/" else None, Entry("Make it bigger", "lvm.grow", t.name), Entry("Make it smaller", "lvm.shrink", t.name), Entry("Remove it", "lvm.remove", t.name)]


@menu("pool", "Files and storage", "RAID and volumes")
def pool(ui, t):
    return [Entry("Take a snapshot", "pool.snap", t.name), Entry("Bring files back", "pool.back", t.name), Entry("Snapshots by themselves", "pool.auto", t.name), Entry("Look for broken data", "pool.check", t.name), Entry("Remove it", "pool.remove", t.name)]


@menu("vault", "Files and storage", "Encrypted backups", opens="vault.copies")
def vault(ui, t):
    return [Entry("Run it now", "vault.now", t.name), Entry("What is saved", "vault.copies", t.name), Entry("Bring files back", "vault.back", t.name), Entry("Check it", "vault.check", t.name), Entry("Its password", "vault.password", t.name), Entry("Stop it", "vault.remove", t.name)]


@menu("wholecopy", "Files and storage", "Encrypted backups")
def wholecopy(ui, t):
    return [Entry("How to bring the server back", "whole.help"), Entry("Copy its path", lambda ui: ui.copy_out(t.name)), Entry("Delete it", "whole.remove", t.name)]


@menu("logrule", "Keep it running", "Logs", opens="logrot.change")
def logrule(ui, t):
    return [Entry("Change it", "logrot.change", t.name), Entry("Cut it now", "logrot.now", t.name), Entry("No longer cut it", "logrot.remove", t.name) if t.mine else None]


@menu("onfile", "Keep it running", "Scheduled jobs")
def onfile(ui, t):
    return [Entry("Remove it", "onfile.remove", t.name)]
