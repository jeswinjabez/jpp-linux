"""The live counts on the area boxes, like "2 running" and "62 GB free".

They are worked out in the background, so the screen never waits for them.
Nothing here needs admin rights, and nothing here changes the machine.
"""
import glob
import os
import re
import shutil
import threading

from . import configs, pulse, system

EVERY = 20                      # seconds between two looks
DATABASES = ("mariadb", "mysql", "postgresql", "redis-server", "mongod")
ASKED = (*DATABASES, "nginx", "apache2", "nftables", "firewalld", "ssh", "sshd", "wg-quick@vpn0", "openvpn-server@vpn0", "dnsmasq", "jpp-router", "squid", "chrony",
         "postfix", "dovecot", "rspamd", "prometheus", *configs.KNOWN)          # the services that a look asks about


class Count:
    """short goes on the box, long goes in the area's status box."""

    def __init__(self, short, long="", ok=True, card=(), tone=None):
        self.short, self.long, self.ok = short, long or short, ok
        self.card = [t[:1].upper() + t[1:] for t in list(card) + [short]]      # longest first, the card shows what fits
        self.tone = tone or ("red" if not ok else "faint" if short == "none yet" else "green")


def _plural(n, word, many=None):
    return f"{n} {word}" if n == 1 else f"{n} {many or word + 's'}"


def websites():
    ws = system.web_server()
    if not ws:
        return Count("none yet", "No web server yet \u00b7 type: install web server")
    state = system.is_active(ws)
    if ws != "nginx":
        return Count("running" if state == "active" else "stopped", f"{ws} {state}", state == "active")
    sites = system.nginx_sites()
    on = sum(1 for s in sites if s[1])
    long = f"nginx {'running' if state == 'active' else 'stopped'} \u00b7 {_plural(len(sites), 'site')}, {on} on"
    if state != "active":
        return Count("stopped", long, ok=on == 0)
    return Count(f"{on} running", long, card=[f"{_plural(on, 'site')} running"])


def databases():
    have = [n for n in DATABASES if system.unit_exists(n)]
    if "mariadb" in have and "mysql" in have:      # the same service under two names
        have.remove("mysql")
    if not have:
        return Count("none yet", "No database server yet")
    up = [n for n in have if system.is_active(n) == "active"]
    long = " \u00b7 ".join(f"{n.removesuffix('-server')} {'running' if n in up else 'stopped'}" for n in have)
    return Count(f"{len(up)} running" if up else "stopped", long, ok=bool(up),
                 card=[long] if len(have) < 3 else [])


def files():
    u = shutil.disk_usage("/")
    return Count(f"{system.gigabytes(u.free)} free",
                 f"{system.gigabytes(u.free)} free of {system.gigabytes(u.total)}", ok=(system.disk_percent() or 0) <= system.BUSY)


def people():
    n = 0
    with open("/etc/passwd") as f:
        for line in f:
            p = line.split(":")
            if len(p) > 6 and 1000 <= int(p[2]) < 60000:
                n += 1
    admins = len(system.admins())
    return Count("1 person" if n == 1 else f"{n} people",
                 f"{'1 person' if n == 1 else f'{n} people'} \u00b7 {_plural(admins, 'admin')}")


def containers():
    engine = next((e for e in ("docker", "podman") if system.have(e)), None)
    if not engine:
        return Count("none yet", "Docker and Podman aren't installed")
    code, out = system.run([engine, "ps", "-q"], timeout=8, plain=True)
    if code == 0:
        n = len(out.split())
    else:          # not allowed to ask Docker: count what systemd sees
        code, out = system.run(["systemctl", "list-units", "--type=scope", "--no-legend", "--plain",
                                "docker-*", "libpod-*"], plain=True)
        n = len(out.splitlines()) if code == 0 else 0
    return Count(f"{n} running", f"{engine} \u00b7 {_plural(n, 'container')} running")


def network():
    code, out = system.run(["ip", "-4", "route", "get", "1.1.1.1"], plain=True)
    words = out.split()
    if code == 0 and "src" in words:
        ip = words[words.index("src") + 1]
        return Count(ip, f"This server's address is {ip}")
    return Count("no network", "This server isn't connected to a network", ok=False)


def firewall_on():
    try:
        with open("/etc/ufw/ufw.conf") as f:
            if any(line.strip().lower() == "enabled=yes" for line in f):
                return True
    except OSError:
        pass
    return any(system.is_active(n) == "active" for n in ("nftables", "firewalld"))


def machines():
    """Virtual machines and small Linux systems that run now. Linux keeps a folder for each of them."""
    real = len([f for f in glob.glob("/run/libvirt/qemu/*.pid") if not f.endswith("/driver.pid")])
    small = len(glob.glob("/sys/fs/cgroup/lxc.payload.*"))
    if not (system.have("virsh") or system.have("lxc-ls")):
        return Count("none yet", "No virtual machines yet")
    long = f"{_plural(real, 'virtual machine')} running" + (f" \u00b7 {_plural(small, 'Linux system')} running" if small else "")
    return Count(f"{real + small} running", long, card=[f"{real} running \u00b7 {small} small"] if small else [])


def _text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def services():
    """What this server does for the others: VPN, addresses, names..."""
    text = _text("/etc/dnsmasq.d/jpp.conf")
    done = {"VPN": any(system.is_enabled(u) == "enabled" for u in ("wg-quick@vpn0", "openvpn-server@vpn0")), "DHCP": "dhcp-range=" in text, "DNS": bool(text) and "port=0" not in text.splitlines(),
            "router": re.search(r"(?m)^#: (share|forward) ", _text("/etc/jpp/router.sh")) is not None, "proxy": os.path.exists("/etc/squid/conf.d/jpp.conf"), "time": os.path.exists("/etc/chrony/conf.d/jpp.conf")}
    units = {"VPN": ("wg-quick@vpn0", "openvpn-server@vpn0"), "DHCP": ("dnsmasq",), "DNS": ("dnsmasq",), "router": ("jpp-router",), "proxy": ("squid",), "time": ("chrony",)}
    on = [n for n, there in done.items() if there]
    off = [n for n in on if not any(system.is_active(u) == "active" for u in units[n])]
    if not on:
        return Count("none yet", "No network services yet")
    if off:
        return Count(f"{off[0]} is off", f"{', '.join(off)} should run, but doesn't", ok=False)
    return Count(f"{len(on)} on", " \u00b7 ".join(on) + " on", card=[" \u00b7 ".join(on[:n]) + " on" for n in range(len(on), 0, -1)][:3])


def mail():
    if not os.path.exists("/etc/postfix/jpp-domains"):
        return Count("none yet", "No mail server yet")
    off = [u for u in ("postfix", "dovecot", "rspamd") if system.is_active(u) != "active"]
    if off:
        whole = len(off) == 3
        return Count("off" if whole else f"{off[0]} is off", "The mail server is off" if whole else f"{' and '.join(off)} should run, but isn't on", ok=False)
    boxes = _plural(len(_text("/etc/postfix/jpp-mailboxes").splitlines()), "mailbox", "mailboxes")
    return Count(boxes, f"{boxes} \u00b7 mail server on")


def monitoring():
    from . import monitor
    far = _text("/etc/rsyslog.d/30-jpp-receive.conf")
    if not monitor.there():
        return Count("Collects logs", "Collects the logs of other servers") if far else Count("none yet", "Nothing is measured over a long time yet")
    if system.is_active("prometheus") != "active":
        return Count("Prometheus off", "Prometheus, which keeps the numbers, is off", ok=False)
    n = sum(len(monitor.targets(f)) for f in (monitor.SERVERS, monitor.WEB)) + _text(f"{monitor.TEXT}/jpp-snmp.prom").count("\njpp_device_up")
    away = sorted({**monitor.values('up{job="servers"} == 0'), **monitor.values("probe_success == 0"), **monitor.values("jpp_device_up == 0", "device")})
    if away:
        return Count(f"{len(away)} away", f"{', '.join(away[:3])} {'doesn' if len(away) == 1 else 'don'}'t answer", ok=False)
    return Count(f"{n} watched", f"{n} watched, all of them answer" + (" \u00b7 collects logs" if far else ""))


class Live:
    """Refreshes the counts in the background. Read them from .counts."""

    AREAS = {"Websites": websites, "Databases": databases, "Containers": containers, "Mail server": mail, "Monitoring": monitoring, "Local network": services,
             "People and access": people, "Files and storage": files, "Network": network, "Machines": machines}
    TOGETHER = {"Websites": ("site", None), "Databases": ("database", None), "Containers": ("app", None), "Mail server": ("mailbox", "mailboxes")}

    def __init__(self):
        self.counts, self.version, self.pulse = {}, 0, pulse.Pulse()
        self._updates, self._updates_for = None, None
        self._wake = threading.Event()

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()
        self.pulse.start()

    def refresh(self):
        self._wake.set()
        self.pulse.refresh()

    def _set(self, name, count):
        old = self.counts.get(name)
        self.counts[name] = count
        if not old or (old.short, old.long, old.ok) != (count.short, count.long, count.ok):
            self.version += 1

    def _loop(self):
        while True:
            with system.asked_once(ASKED):
                self.look()
                for service in configs.KNOWN:
                    try:
                        configs.keep_working(service)
                    except Exception:
                        pass
            self._wake.wait(EVERY)
            self._wake.clear()

    def look(self):
        for name, fn in self.AREAS.items():
            try:
                self._set(name, fn())
            except Exception:       # a count is never worth an error on the screen
                self.counts.pop(name, None)
        self._set("Apps and websites", self._together())
        try:
            self._security_and_upkeep()
        except Exception:
            pass

    def _together(self):
        """The box Apps and websites: what runs in its topics, or the first one that should and doesn't."""
        found = {name: self.counts[name] for name in self.TOGETHER if name in self.counts}
        for name, count in found.items():
            if not count.ok:
                return Count(count.short, f"{name}: {count.long}", ok=False, card=[f"{name}: {count.short}"])
        parts, total = [], 0
        for name, count in found.items():
            n = int(count.short.split()[0]) if count.short.split()[0].isdigit() else count.short == "running"
            total += n
            parts += [_plural(int(n), *self.TOGETHER[name])] if n else []
        if not parts:
            return Count("none yet", "No websites or apps yet")
        return Count(f"{total} running", " \u00b7 ".join(parts), card=[" \u00b7 ".join(parts[:n]) for n in range(len(parts), 1, -1)])

    def _security_and_upkeep(self):
        on = firewall_on()
        total, security = self.updates()
        fw = f"Firewall {'on' if on else 'off'}"
        ssh = system.is_active(system.ssh_service()) == "active"
        self._set("Security", Count(fw.lower(), f"{fw} \u00b7 {_plural(security, 'security update')} waiting", ok=True,
                           card=[f"{fw} \u00b7 SSH open"] if ssh else [], tone="green" if on else "yellow"))
        failed = system.failed_services()
        if failed:
            self._set("Keep it running", Count(f"{len(failed)} stopped", f"{', '.join(failed)} stopped", ok=False))
        else:
            self._set("Keep it running", Count(_plural(total, "update") if total else "up to date",
                               f"{_plural(total, 'update')} waiting" if total else "Everything is up to date",
                               card=[f"{_plural(total, 'update')} waiting"] if total else []))

    def updates(self):
        """(all, security) updates waiting. Slow, so only asked again when apt changed something."""
        stamp = []
        for path in ("/var/lib/apt/lists", "/var/lib/dpkg/status"):
            try:
                stamp.append(os.stat(path).st_mtime)
            except OSError:
                stamp.append(0)
        if self._updates is None or stamp != self._updates_for:
            code, out = system.run(["apt", "list", "--upgradable"], timeout=60, plain=True)
            rows = [line for line in out.splitlines() if "/" in line and "[" in line]
            self._updates = (len(rows), sum(1 for r in rows if "-security" in r.split()[0]))
            self._updates_for = stamp
        return self._updates
