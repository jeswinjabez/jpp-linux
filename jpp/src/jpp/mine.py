"""The settings of one person: Favorites, the theme, the mouse.

They belong to the person, not to the account that j++ happens to run in. Somebody who installs a new j++ as admin and opens
it right there, with "sudo j++" or after "sudo -i", finds the same Favorites. They are kept in the home folder, where no
update and no removal of j++ touches them, and a second time next to it, in case the file breaks.
"""
import copy
import grp
import json
import os
import pwd
import subprocess

FILE, AGAIN = ".config/jpp/settings.json", ".local/share/jpp/favorites.json"
# Writes a file with the rights of the person it belongs to: only all of it, or nothing.
WRITE = 'umask 077; mkdir -p "$(dirname "$1")" && cat > "$1.new" && { sync "$1.new" 2>/dev/null || true; } && mv "$1.new" "$1"'

_last = {}


def person():
    """(home folder, user number, group number) of whom the settings belong to. With sudo it is who typed it."""
    name = os.environ.get("SUDO_USER", "")
    if os.geteuid() == 0 and name and name != "root":
        try:
            who = pwd.getpwnam(name)
            if os.path.isdir(who.pw_dir):
                return who.pw_dir, who.pw_uid, who.pw_gid
        except KeyError:
            pass
    return os.path.expanduser("~"), os.geteuid(), os.getegid()


HOME, UID, GID = person()
PATH, SECOND = os.path.join(HOME, FILE), os.path.join(HOME, AGAIN)


def _json(path, kind=dict):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, kind) else None
    except (OSError, ValueError):
        return None


def admins_favorites():
    """For an account where nothing was ever pinned: what the admin of this computer pinned in another account. Somebody who
    was root yesterday and is anita today is the same person. People who are no admins begin with an empty box."""
    try:
        admins = set(grp.getgrnam("sudo").gr_mem)
    except KeyError:
        admins = set()
    me = pwd.getpwuid(UID).pw_name if UID else "root"
    if UID and me not in admins:
        return None
    found = []
    for home in {pwd.getpwnam(n).pw_dir for n in admins if _known(n)} | {"/root"} - {HOME}:
        data = _json(os.path.join(home, FILE))
        if home != HOME and data and data.get("favorites"):
            found.append((os.path.getmtime(os.path.join(home, FILE)), data["favorites"]))
    shared = _json("/var/lib/jpp/favorites.json", list)
    if shared:
        found.append((os.path.getmtime("/var/lib/jpp/favorites.json"), shared))
    return max(found, key=lambda f: f[0])[1] if found else None


def _known(name):
    try:
        return bool(pwd.getpwnam(name))
    except KeyError:
        return False


def read():
    data = _json(PATH) or {}
    if "favorites" not in data:
        pins = _json(SECOND, list)
        if pins is None:
            try:
                pins = admins_favorites()
            except (OSError, KeyError):
                pins = None
        if pins:
            data["favorites"] = [p for p in pins if isinstance(p, str)]
    return data


def load():
    data = read()
    _last.clear()
    _last.update(copy.deepcopy(data))
    return data


def put(path, data):
    """Write it as the person it belongs to. Root never follows a link that somebody made in their own folder."""
    text = json.dumps(data, indent=2)
    if UID != os.geteuid():
        subprocess.run(["sh", "-c", WRITE, "sh", path], input=text, text=True, timeout=20, user=UID, group=GID, extra_groups=[], check=True, cwd="/", capture_output=True)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())                        # Windows can stop a WSL without asking it
    os.replace(path + ".new", path)


def save(data):
    """Only what changed here is written. j++ can be open twice, and the other one may have saved something else."""
    now = read()
    if "favorites" in data and data["favorites"] != _last.get("favorites"):       # pinned in both of them: both stay
        before, there = _last.get("favorites") or [], now.get("favorites") or []
        if there != before:
            data["favorites"] = [p for p in there if p in data["favorites"] or p not in before] + [p for p in data["favorites"] if p not in before and p not in there]
    now.update({k: v for k, v in data.items() if v != _last.get(k)})
    for k in _last.keys() - data.keys():
        now.pop(k, None)
    put(PATH, now)
    if now.get("favorites") != _last.get("favorites") or not os.path.exists(SECOND):
        try:
            put(SECOND, now.get("favorites", []))
            if os.geteuid() == 0 and UID == 0:      # root's folder is closed for the same person's other account
                os.makedirs("/var/lib/jpp", exist_ok=True)
                with open("/var/lib/jpp/favorites.json.new", "w") as f:
                    json.dump(now.get("favorites", []), f)
                os.chmod("/var/lib/jpp/favorites.json.new", 0o644)
                os.replace("/var/lib/jpp/favorites.json.new", "/var/lib/jpp/favorites.json")
        except (OSError, subprocess.SubprocessError):
            pass
    _last.clear()
    _last.update(copy.deepcopy(data))
