"""Things on this server by their name: a person, a website, a database, an app... So the search on the home screen finds
"anita" and "shop" too, and not only what j++ can do. It only looks: it never asks for the admin password."""
import contextlib
import os
import re
import subprocess

from . import match, system
from .things import Thing

# What somebody made here comes first, and then what is on every server.
OWN = {"people": "Person", "sites": "Website", "databases": "Database", "containers": "App", "machines": "Server"}
REST = {"groups": "Group", "services": "Service", "packages": "Installed package"}
SMALL = {"open", "show", "find", "search", "look", "for", "up", "go", "to", "the", "my", "a", "an", "of", "about", "details", "please", "me", "called", "named", "see", "in", "with"}
SYSTEM_DATABASES = {"information_schema", "performance_schema", "mysql", "sys", "postgres", "template0", "template1"}


def asked(line):
    """("anita", {"people"}) for "show user anita", ("shop", set()) for "shop", or ("", set()): it says more than a name."""
    from .tables import SAID
    kinds, rest = set(), []
    typed = [w.strip("\"'`,;!?()").rstrip(".:") for w in line.split()]
    for w in typed:
        kind = "databases" if w.lower() in ("database", "databases", "db") else SAID[w.lower()].name if w.lower() in SAID else ""
        if len(typed) > 1 and (kind in OWN or kind in REST):
            kinds.add(kind)
        elif w.lower() not in SMALL or len(typed) == 1:
            rest.append(w)
    return (rest[0], kinds) if len(rest) == 1 and len(typed) < 6 and re.fullmatch(r"[\w@][\w.@+-]*", rest[0]) else ("", set())


@contextlib.contextmanager
def quietly(ui):
    """Only look: no question for the admin password, no message, and nothing that breaks the search."""
    before = ui.msg, ui.msg_bad, ui.details, ui.no_admin, ui.refused, ui.heard, ui.hushed
    ui.hushed = True                        # an error in here is nobody's business, so it isn't drawn either
    if os.geteuid() != 0 and system.have("sudo"):
        ui.no_admin = ui.no_admin or subprocess.run(["sudo", "-n", "-v"], capture_output=True, stdin=subprocess.DEVNULL).returncode != 0
    try:
        yield
    except Exception:                       # Docker is off, a database doesn't answer...: then its names aren't found
        pass
    finally:
        ui.msg, ui.msg_bad, ui.details, ui.no_admin, ui.refused, ui.heard, ui.hushed = before


def _databases(ui):
    from . import databases
    for db in databases.engines():
        with quietly(ui):
            if system.is_active(db.service) == "active":
                for r in databases.ask(ui, db, "SHOW DATABASES;" if db.kind == "mysql" else "SELECT datname FROM pg_database WHERE NOT datistemplate;"):
                    if r[0] not in SYSTEM_DATABASES:
                        yield {"name": r[0], "domains": ""}, Thing("database", r[0], server=db.service)


def _all(ui, name):
    from .tables import TABLES
    if name == "databases":
        return list(_databases(ui))
    found = []
    with quietly(ui):
        found = list(TABLES[name].fill(ui, None, [], {"name", "domains"}))
    return found


def things(ui, name, kinds=(), own=False):
    """([(name, what it is, Thing)], is that its whole name?). First the ones with exactly this name, or else the ones that
    have it in their name. own: only what somebody made here."""
    low, whole, part = name.lower(), [], []
    for table, what in (OWN if own else {**OWN, **REST}).items():
        if kinds and table not in kinds:
            continue
        for row, thing in _all(ui, table):
            called = str(row["name"])
            if thing is None or table == "groups" and any(t.kind == "person" and t.name == called for _, _, t in whole + part):
                continue                    # everybody has a group with their own name
            domains = str(row.get("domains") or "").lower().split() if table in ("sites", "databases") else []
            line = called, what, thing
            if low in (called.lower(), *domains):
                whole.append(line)
            elif len(low) > 2 and (low in called.lower() or any(low in d for d in domains)) and table not in ("packages", "services"):
                part.append(line)
    return (whole, True) if whole else (part[:9], False)

