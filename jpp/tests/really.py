"""What the tests on a real machine have in common (areas_test.py, areas_network.py, areas_machines.py)."""
import base64
import glob
import json
import os
import pwd
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import traceback

if os.environ.get("JPP_BREAK_THIS_MACHINE") != "yes" or os.geteuid() != 0:
    sys.exit(sys.modules["__main__"].__doc__)

os.umask(0o022)

from robot import Robot  # noqa: E402  (first: it finds j++)
from jpp import backup, history, match, system  # noqa: E402

TESTS = []
SERVICE = "nginx" if shutil.which("nginx") else "sleeper"           # a service that may be restarted: see main()


def test(needs=()):
    """A test. needs: programs that must be there, or "apt:zip" when apt must be able to install zip. Else it is skipped."""
    def keep(fn):
        TESTS.append((fn, [needs] if isinstance(needs, str) else list(needs)))
        return fn
    return keep


def sh(cmd, ok=True, data=None):
    p = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, input=data)
    if ok and p.returncode:
        raise AssertionError(f"{cmd}: {p.returncode} {p.stdout}{p.stderr}")
    return (p.stdout + p.stderr).strip()


def works(cmd):
    return subprocess.run(["bash", "-c", cmd], capture_output=True).returncode == 0


def do(what, *answers, fails=False, no=False):
    """Type a sentence, or start a job by its id, and give these answers. "-" presses Esc."""
    ui = Robot("do", [None if a == "-" else a for a in answers])
    if no:
        ui.yes = False
    before = len(history.load())
    if re.fullmatch(r"[a-z]+\.[a-z]+", what):
        ui.run_action(what)
    else:
        found, _ = match.match(what)
        assert found and match.sure(found), f"{what!r}: j++ isn't sure: {[r[:2] for r in found[:3]]}"
        ui.typed = what
        target, said = match.names_in(what, found[0][1])
        ui.run_action(found[0][1], target, said)
    text = "\n".join(ui.log)
    assert not ui.crash, f"{what}: {ui.crash}\n{text}"
    ui.maybe()
    assert not ui.answers, f"{what}: not asked for {ui.answers}\n{text}"
    if not fails:
        assert not re.search(r"(?m)^(fail |say BAD )", text), f"{what}:\n{text}"
    ui.text, ui.made = text, len(history.load()) - before
    if os.environ.get("JPP_COVER"):                  # which jobs were really done, and which only opened
        with open(os.environ["JPP_COVER"], "a") as f:
            f.write(f"{what if re.fullmatch(r'[a-z]+[.][a-z]+', what) else found[0][1]} {'changed' if ui.made > 0 else 'looked'}\n")
    return ui


def undo():
    ui = do("history.undo")
    assert "Undone" in ui.text, ui.text
    return ui


def soon(cmd, seconds=30):
    """Does it work within this time? PATIENCE=4: four times as long, for an emulated machine."""
    end = time.time() + seconds * float(os.environ.get("PATIENCE", 1))
    while not works(cmd):
        if time.time() > end:
            return False
        time.sleep(0.3)
    return True


def until_works(cmd, seconds=30):
    """A slow machine needs a moment, but in the end it has to work."""
    assert soon(cmd, seconds), f"after {seconds} seconds this still didn't work: {cmd}"


def eq(a, b, note=""):
    assert a == b, f"{note} {a!r} != {b!r}"


def has(text, *parts):
    for p in parts:
        assert p in text, f"{p!r} isn't in: {text[-3000:]}"


def read_text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def write_text(path, text):
    with open(path, "w") as f:
        f.write(text)


def person(name, admin=False):
    if not works(f"id {name}"):
        sh(f"useradd -m -s /bin/bash {name} && echo '{name}:Old-Word-7' | chpasswd")
    if admin:
        sh(f"usermod -aG sudo {name}")


def gone(*names):
    for n in names:
        sh(f"pkill -KILL -u {n}; smbpasswd -x {n}; userdel -rf {n}", ok=False)


def shadow(name):
    return sh(f"getent shadow {name}").split(":")
