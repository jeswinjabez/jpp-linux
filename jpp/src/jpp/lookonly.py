"""Look-only mode: everybody can explore, but changes need the admin password.

It is on for the whole machine while /etc/jpp/look-only exists. The password goes
straight to sudo or su, so j++ never sees it. After it is given, changes are
allowed for a few minutes (/etc/jpp/unlock-minutes, 5 when nothing else was chosen).

This is a lock on j++, not on the account: somebody who logs in to a normal shell
still has the rights of the account they use.
"""
import os
import subprocess
import time

from . import history, system

FLAG = "/etc/jpp/look-only"
MINUTES = "/etc/jpp/unlock-minutes"


def minutes():
    """How long changes stay allowed after the password."""
    try:
        with open(MINUTES) as f:
            return min(480, max(1, int(f.read().split()[0])))
    except (OSError, ValueError, IndexError):
        return 5


class Lock:
    def __init__(self):
        self.open_until = 0.0

    @property
    def on(self):
        return os.path.exists(FLAG)

    @property
    def locked(self):
        return self.on and time.monotonic() >= self.open_until

    def minutes_left(self):
        return max(1, round((self.open_until - time.monotonic()) / 60))

    def open(self):
        self.open_until = time.monotonic() + 60 * minutes()

    def close(self):
        self.open_until = 0.0


def has_password(name):
    """True, or False when the account can't log in with a password (only a login key)."""
    code, out = system.run(["passwd", "-S", name], plain=True)
    parts = out.split()
    return code == 0 and len(parts) > 1 and parts[1] in ("P", "PS")


def password_people():
    """Whose password would do, or a plain-words reason why nobody's does."""
    me = system.me()
    if os.geteuid() == 0:
        names = [n for n in ["root"] + sorted(system.admins()) if has_password(n)]
        return names, "" if names else ("No admin here has a password yet, so there would be nothing to ask for. "
                                        "Set one first: passwd NAME")
    if me not in system.admins():
        return [], (f"You're logged in as {me}, who isn't an admin, so you can look but not change things. "
                    f"Log in as an admin for that.")
    if not has_password(me):
        return [], f"Your account has no password, only a login key. Set one first: sudo passwd {me}"
    return [me], ""


def ask_password(ui, what):
    """Ask for the admin password in the terminal. True when it was right."""
    names, reason = password_people()
    if not names:
        ui.say(reason, bad=True)
        return False
    name = names[0]
    if len(names) > 1:
        i = ui.choose("Whose password?", names)
        if i is None:
            return False
        name = names[i]
    ui.leave()
    print(f"\nLook-only mode is on. This needs the admin password: {what}")
    if os.geteuid() == 0:
        # Root is never asked for a password, so ask as somebody who is.
        cmd = ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "su", name, "-c", "true"]
    else:
        subprocess.run(["sudo", "-k"], stderr=subprocess.DEVNULL)
        asks = subprocess.run(["sudo", "-n", "true"], capture_output=True, stdin=subprocess.DEVNULL).returncode != 0
        cmd = ["sudo", "-v"] if asks else ["su", name, "-c", "true"]
    if cmd[0] != "sudo":
        print(f"Type the password of {name}.")
    try:
        ok = subprocess.run(cmd).returncode == 0
    except (OSError, KeyboardInterrupt):
        ok = False
    ui.come_back()
    if not ok:
        ui.say("That wasn't the right password, so nothing was changed.", bad=True)
    return ok


def toggle(ui, target=None):
    if ui.lock.on:
        if not ui.may_change("turn off look-only mode"):
            return
        code, out = ui.capture(["rm", "-f", FLAG], root=True)
        if code == 0:
            history.add("Turned off look-only mode", f"sudo rm {FLAG}",
                        undo=[f"touch {FLAG}"], undo_what="Turn look-only mode on again", root=True)
            ui.say("Look-only mode is off. Changes work as usual again.")
        else:
            ui.fail("Couldn't turn off look-only mode", out)
        return
    names, reason = password_people()
    if not names:
        ui.say(reason, bad=True)
        return
    if not ui.confirm("Turn on look-only mode?", [
            "Everybody who opens j++ on this server can look at everything,",
            "but nothing changes without the admin password.",
            "",
            f"Once the password is given, changes are allowed for {minutes()} minutes. Type lock to lock sooner.",
            "It locks j++, not the accounts: a normal Linux shell still works as before.",
            "",
            f"This runs: sudo mkdir -p /etc/jpp && sudo touch {FLAG}"], 1):
        return
    code, out = ui.capture(["sh", "-c", f"mkdir -p /etc/jpp && touch {FLAG}"], root=True)
    if code != 0:
        ui.fail("Couldn't turn on look-only mode", out)
        return
    history.add("Turned on look-only mode", f"sudo touch {FLAG}",
                undo=[f"rm -f {FLAG}"], undo_what="Turn look-only mode off", root=True)
    ui.lock.close()
    ui.say("Look-only mode is on. Explore freely; changes ask for the admin password.")
