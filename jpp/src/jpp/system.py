"""Reading the state of the machine: health, services, web server."""
import os
import shutil
import subprocess


def run(cmd, timeout=15, input_text=None):
    """Run a command without root and return (code, output)."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           input=input_text)
        out = (p.stdout or "") + (p.stderr or "")
        return p.returncode, out
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not installed"
    except subprocess.TimeoutExpired:
        return 124, "It took too long, so I stopped waiting."


def have(program):
    return shutil.which(program) is not None


def memory_percent():
    try:
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.split()[0])
        total = info["MemTotal"]
        avail = info.get("MemAvailable", info.get("MemFree", 0))
        return round(100 * (total - avail) / total)
    except Exception:
        return None


def disk_percent(path="/"):
    try:
        u = shutil.disk_usage(path)
        return round(100 * u.used / u.total)
    except Exception:
        return None


def failed_services():
    if not have("systemctl"):
        return []
    code, out = run(["systemctl", "--failed", "--no-legend", "--plain", "--type=service"])
    names = []
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0].endswith(".service"):
            names.append(parts[0][:-8])
    return names


def unit_exists(name):
    if not have("systemctl"):
        return False
    code, out = run(["systemctl", "list-unit-files", "--no-legend", f"{name}.service"])
    return name in out


ACTIVE_STATES = {"active", "inactive", "failed", "activating", "deactivating", "reloading"}
ENABLED_STATES = {"enabled", "disabled", "static", "masked", "indirect", "generated",
                  "enabled-runtime", "alias", "linked"}


def is_active(name):
    code, out = run(["systemctl", "is-active", name])
    word = out.strip().split("\n")[0].strip()
    return word if word in ACTIVE_STATES else "unknown"


def is_enabled(name):
    code, out = run(["systemctl", "is-enabled", name])
    word = out.strip().split("\n")[0].strip()
    return word if word in ENABLED_STATES else "unknown"


def web_server():
    """Return 'nginx', 'apache2' or None."""
    if have("nginx") or os.path.isdir("/etc/nginx"):
        return "nginx"
    if have("apache2") or os.path.isdir("/etc/apache2"):
        return "apache2"
    return None


def health():
    """Return (ok, problems, disk, mem). problems is a list of dicts."""
    problems = []
    disk = disk_percent("/")
    mem = memory_percent()
    for name in failed_services():
        problems.append({"kind": "service", "name": name,
                         "text": f"{name} stopped"})
    ws = web_server()
    if ws and unit_exists(ws) and is_enabled(ws) == "enabled" and is_active(ws) in ("inactive", "failed"):
        if not any(p["name"] == ws for p in problems):
            problems.append({"kind": "service", "name": ws, "text": f"{ws} stopped"})
    if disk is not None and disk >= 90:
        problems.append({"kind": "disk", "name": "/", "text": f"Disk almost full ({disk}%)"})
    if mem is not None and mem >= 90:
        problems.append({"kind": "memory", "name": "", "text": f"Memory almost full ({mem}%)"})
    return (not problems), problems, disk, mem


def list_services():
    """Return a list of (name, active, description)."""
    code, out = run(["systemctl", "list-units", "--type=service", "--all",
                     "--no-legend", "--plain", "--no-pager"])
    rows = []
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 4 and parts[0].endswith(".service"):
            desc = parts[4] if len(parts) > 4 else ""
            rows.append((parts[0][:-8], parts[3], desc))
    return rows


def nginx_sites():
    """Return list of (name, on, path)."""
    avail = "/etc/nginx/sites-available"
    enabled = "/etc/nginx/sites-enabled"
    rows = []
    if not os.path.isdir(avail):
        return rows
    on = set(os.listdir(enabled)) if os.path.isdir(enabled) else set()
    for name in sorted(os.listdir(avail)):
        path = os.path.join(avail, name)
        if os.path.isfile(path):
            rows.append((name, name in on, path))
    return rows


def site_values(path, key):
    """Read values like server_name or root out of an nginx site file."""
    vals = []
    try:
        with open(path) as f:
            for line in f:
                s = line.strip()
                if s.startswith("#"):
                    continue
                if s.startswith(key + " ") or s.startswith(key + "\t"):
                    v = s[len(key):].strip().rstrip(";").split()
                    vals.extend(v)
    except OSError:
        pass
    return vals
