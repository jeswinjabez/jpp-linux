"""What j++ sets up to run by itself: a service of systemd with its timer. And how j++ does a job without a screen."""
import subprocess

from . import system
from .steps import SELF, Put, Run, shell

UNITS = "/etc/systemd/system"
AGAIN = "systemctl daemon-reload"


def timed(name, what, line, calendar="", every="", more="", start=False):
    """The steps that make a job run by itself. calendar: like "*-*-* 03:00". every: like "5min".
    line: what to run; a text that starts with -- is a job of j++ itself."""
    line = f"{SELF} {line}" if line.startswith("--") else line
    service = f"# Made with j++.\n[Unit]\nDescription={what} (j++)\nAfter=network-online.target\nWants=network-online.target\n\n[Service]\nType=oneshot\nNice=5\nExecStart={line}\n{more}"
    when = f"OnCalendar={calendar}\nPersistent=true" if calendar else f"OnBootSec=2min\nOnUnitActiveSec={every}"
    timer = f"# Made with j++.\n[Unit]\nDescription={what} (j++)\n\n[Timer]\n{when}\nAccuracySec=20s\n\n[Install]\nWantedBy=timers.target\n"
    plan = [Put(f"{UNITS}/{name}.service", service, "644"), Put(f"{UNITS}/{name}.timer", timer, "644"), Run(AGAIN, undo=AGAIN),
            Run(f"systemctl enable -q --now {name}.timer", undo=None if system.is_enabled(f"{name}.timer") == "enabled" else f"systemctl disable -q --now {name}.timer")]
    return plan + ([Run(f"systemctl start --no-block {name}.service")] if start else [])


def untimed(name):
    """The steps that take it away again. Undo brings it back."""
    keep = "/var/lib/jpp/units"
    files = [f"{name}.service", f"{name}.timer"]
    return [Run(f"systemctl disable -q --now {name}.timer", undo=f"systemctl enable -q --now {name}.timer", fine=True), Run(f"install -d -m 755 {keep}"),
            *(Run(f"mv {UNITS}/{f} {keep}/{f}", undo=f"mv {keep}/{f} {UNITS}/{f}", fine=True) for f in files), Run(AGAIN, undo=AGAIN)]


class Quiet:
    """Stands in for the screen when j++ works in the background, as root."""
    settings = {}

    def capture(self, cmd, root=False, timeout=60, look=False, input_text=None):
        try:
            p = subprocess.run(cmd if isinstance(cmd, list) else shell(cmd), capture_output=True, text=True, errors="replace", timeout=timeout, input=input_text)
        except subprocess.TimeoutExpired:
            return 124, "It took too long."
        except OSError as e:
            return 127, str(e)
        return p.returncode, p.stdout + p.stderr

    def say(self, text, bad=False):
        print(text, flush=True)

    def fail(self, title, text="", command=""):
        print(f"{title}\n{text}", flush=True)

    def sh(self, line, timeout=600, data=None):
        """A shell line. Returns (worked, output)."""
        code, out = self.capture(shell(line), timeout=timeout, input_text=data)
        return code == 0, out


def tell(title, text):
    """Send it where the alerts go, when they are set up. Else it is only in the log."""
    from . import watch
    print(f"{title}\n{text}", flush=True)
    s = watch.settings()
    return bool(s) and watch.send(s, title, text)[0]
