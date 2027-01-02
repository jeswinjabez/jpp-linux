"""The time of day on the screen: always the time zone that is set now, and on Windows the clock of Windows.

Linux reads the time zone once for every program, so a program that runs already would show the old time for ever. And in a
Linux inside Windows (WSL) two things go wrong by themselves. Windows calls some time zones by an old name, like
Asia/Calcutta, which Debian doesn't have any more, and then everything is shown in London time. And while the computer
sleeps, the clock of the Linux in it stands still.
"""
import datetime
import os
import platform
import re
import shutil
import subprocess
import threading
import time

LOCAL, ZONES = "/etc/localtime", "/usr/share/zoneinfo"
SHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
EVERY = 600                     # seconds between two looks at the clock of Windows
# The old names that Windows still uses, in case Debian's own list of them isn't there.
OLD = {"Asia/Calcutta": "Asia/Kolkata", "Asia/Katmandu": "Asia/Kathmandu", "Asia/Rangoon": "Asia/Yangon", "Asia/Saigon": "Asia/Ho_Chi_Minh", "Asia/Dacca": "Asia/Dhaka",
       "America/Buenos_Aires": "America/Argentina/Buenos_Aires", "America/Indianapolis": "America/Indiana/Indianapolis", "America/Godthab": "America/Nuuk", "Europe/Kiev": "Europe/Kyiv",
       "Atlantic/Reykjavik": "Africa/Abidjan", "America/Catamarca": "America/Argentina/Catamarca", "America/Louisville": "America/Kentucky/Louisville", "Atlantic/Faeroe": "Atlantic/Faroe"}

behind = 0.0                    # how many seconds the clock of this Linux is behind the one of Windows
windows = None                  # how many seconds Windows is ahead of London, once it has answered
_seen, _own = None, os.environ.get("TZ")


def in_windows():
    return "microsoft" in platform.release().lower()


def chosen():
    """The name of the time zone that is set, like Asia/Kolkata, also when it is set by an old name. "" when none is."""
    try:
        where = os.readlink(LOCAL)
    except OSError:
        return ""
    return where.partition("zoneinfo/")[2]


def today(name):
    """The name that Debian has for a time zone now."""
    if not name or os.path.exists(os.path.join(ZONES, name)):
        return name
    try:
        with open(os.path.join(ZONES, "tzdata.zi")) as f:
            found = re.search(rf"(?m)^L (\S+) {re.escape(name)}$", f.read())
    except OSError:
        found = None
    new = found.group(1) if found else OLD.get(name, "")
    return new if new and os.path.exists(os.path.join(ZONES, new)) else ""


def _set(zone):
    os.environ["TZ"] = "UTC0"                               # two different ones after each other, or Linux keeps what it knows
    time.tzset()
    if zone:
        os.environ["TZ"] = zone
    else:
        os.environ.pop("TZ", None)
    time.tzset()


def follow():
    """Is the time zone another one since the last look? Called every time the screen is drawn."""
    global _seen
    if _own:                                                # somebody started j++ with a time zone of their own
        return
    try:
        now = os.lstat(LOCAL).st_mtime_ns, chosen(), windows
    except OSError:
        now = 0, "", windows
    if now == _seen:
        return
    _seen = now
    name = chosen()
    if windows and today(name) in ("", "UTC", "Etc/UTC"):
        _set(f"<{'+' if windows > 0 else '-'}{abs(windows) // 3600:02}{abs(windows) % 3600 // 60:02}>{'-' if windows > 0 else '+'}{abs(windows) // 3600}:{abs(windows) % 3600 // 60:02}")
    elif name and not os.path.exists(LOCAL):
        _set(today(name))
    else:
        _set("")


def set_again():
    """After a job set another time zone."""
    global _seen, _own, windows
    _seen = _own = windows = None
    follow()


def now():
    return time.time() + behind


def text():
    follow()
    return time.strftime("%H:%M:%S", time.localtime(now()))


# ---------- the clock of Windows ----------

def ask_windows():
    """(seconds behind, seconds ahead of London) or None"""
    shell = SHELL if os.path.exists(SHELL) else shutil.which("powershell.exe")
    if not shell:
        return None
    try:
        began = time.time()
        out = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", "[DateTimeOffset]::Now.ToString('yyyy-MM-ddTHH:mm:ss.fffzzz')"], capture_output=True, text=True, timeout=30,
                             stdin=subprocess.DEVNULL, start_new_session=True, cwd="/").stdout.strip()
        took = time.time() - began
        said = datetime.datetime.fromisoformat(out)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    late = said.timestamp() - time.time()                   # it was read at the end, just before the answer came
    return 0.0 if abs(late) <= max(2.0, took) else late, int(said.utcoffset().total_seconds())


def _listen():
    global behind, windows
    while True:
        found = ask_windows()
        if found is None:
            return
        behind, windows = found
        before, wall = time.monotonic(), time.time()
        while time.monotonic() - before < EVERY and abs((time.time() - wall) - (time.monotonic() - before)) < 5:       # somebody set the clock
            time.sleep(5)


def start():
    if in_windows():
        threading.Thread(target=_listen, daemon=True).start()
