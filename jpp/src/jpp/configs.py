"""Settings files: checking them, and keeping the last copy that worked.

A copy counts as working when the service started after the file was last
changed, or when the program's own check passed. When a settings file breaks
later, "What's wrong?" can offer that copy back.
"""
import os
import re
import shutil

from . import history, system

WORKING = os.path.join(history.DIR, "working")
SECRET = re.compile(r"(\.key|\.pem|\.crt|\.p12|htpasswd|shadow|/ssl/|/private/|ssh_host_)")
MAX_SIZE = 512 * 1024

# service: (where its settings are, the command that checks them)
KNOWN = {
    "nginx": (["/etc/nginx"], ["nginx", "-t"]),
    "ssh": (["/etc/ssh/sshd_config", "/etc/ssh/sshd_config.d"], ["sshd", "-t"]),
    "apache2": (["/etc/apache2"], ["apache2ctl", "configtest"]),
    "haproxy": (["/etc/haproxy"], ["haproxy", "-c", "-f", "/etc/haproxy/haproxy.cfg"]),
    "mariadb": (["/etc/mysql"], None),
    "mysql": (["/etc/mysql"], None),
    "redis-server": (["/etc/redis"], None),
    "postgresql": (["/etc/postgresql"], None),
    "fail2ban": (["/etc/fail2ban"], None),
}
ALIASES = {"sshd": "ssh", "redis": "redis-server", "mysqld": "mysql", "apache": "apache2", "httpd": "apache2",
           "postgres": "postgresql"}


def known_name(service):
    return ALIASES.get(service, service)


def files_of(service):
    paths, _ = KNOWN.get(known_name(service), ([], None))
    for top in paths:
        if os.path.isfile(top):
            yield os.path.realpath(top)
        for folder, _dirs, names in os.walk(top):
            for n in names:
                p = os.path.join(folder, n)
                if os.path.isfile(p) and not os.path.islink(p):
                    yield p


def copy_path(path):
    return os.path.join(WORKING, path.lstrip("/"))


def last_working(path):
    """The saved copy of a file, if there is one and it differs from the file now."""
    saved = copy_path(os.path.realpath(path))
    if not os.path.isfile(saved):
        return None
    try:
        with open(saved, errors="replace") as a, open(path, errors="replace") as b:
            return saved if a.read() != b.read() else None
    except OSError:
        return saved


def keep_working(service, checked=False):
    """Save this service's settings files as working copies.

    checked=True means the program's own check just passed. Otherwise only files
    that haven't changed since the running service started are saved."""
    since = None if checked else system.started_at(known_name(service))
    if not checked and since is None:
        return 0
    n = 0
    for path in files_of(service):
        if SECRET.search(path):
            continue
        try:
            st = os.stat(path)
            if st.st_size > MAX_SIZE or (since is not None and st.st_ctime > since):
                continue
            saved = copy_path(path)
            if os.path.exists(saved) and os.stat(saved).st_mtime >= st.st_ctime:
                continue
            with open(path, "rb") as f:
                data = f.read()
            os.makedirs(os.path.dirname(saved), mode=0o700, exist_ok=True)
            tmp = saved + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, saved)
            n += 1
        except OSError:
            continue          # not ours to read: leave it out
    return n


def check(service, run):
    """Run the program's own settings check. Returns (ok, output); ok is None
    when there is no check. run is called as run(cmd) with admin rights."""
    _, cmd = KNOWN.get(known_name(service), (None, None))
    if not cmd or not system.have(cmd[0]):
        return None, ""
    code, out = run(cmd)
    if "Missing privilege separation directory" in out and len(out.splitlines()) == 1:
        code = 0          # sshd only says this once the settings themselves are fine
    if code == 0:
        keep_working(service, checked=True)
    return code == 0, out.strip()


def free_editor():
    ed = os.environ.get("EDITOR")
    if ed and shutil.which(ed.split()[0]):
        return ed
    return "nano" if system.have("nano") else "vi"
