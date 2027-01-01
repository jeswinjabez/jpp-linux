"""Settings: what people look for in the settings of a computer, all in one place, with how it is set now on every card.

The screens are put together in spec.py, from jobs that also have a place of their own. Here are the values on the cards
(worked out in the background, without admin rights), the page about this server, and the few settings that no other part
of j++ has: the power button, a closed laptop, sleep, text or desktop, the start menu, usual programs, a proxy, IPv6 and
the way dates and numbers are written.
"""
import glob
import os
import re
import socket
import threading
import time

from . import kernel, live, system
from .theme import asc
from .steps import Put, Run, action, carry_out, guided, is_number, need, q, read, table

NAME = "Settings"


def text_of(path):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def said(*cmd, timeout=8):
    code, out = system.run(list(cmd), timeout=timeout, plain=True)
    return out.strip() if code == 0 else ""


def on_off(yes):
    return ("On", "green") if yes else ("Off", "faint")


# ---------- how it is set now ----------

def debian():
    p = dict(re.findall(r'(?m)^(\w+)="?([^"\n]*)', text_of("/etc/os-release")))
    full = text_of("/etc/debian_version").strip()
    return f"Debian {full}" if p.get("ID") == "debian" and re.match(r"\d", full) else p.get("PRETTY_NAME", "Linux")


def memory():
    try:
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError):
        return 0


def size():
    return f"{system.many(os.cpu_count() or 1, 'core')}, {system.gigabytes(memory())}"


def warmth():
    found = []
    for f in glob.glob("/sys/class/hwmon/hwmon*/temp*_input") + glob.glob("/sys/class/thermal/thermal_zone*/temp"):
        t = text_of(f).strip()
        if re.fullmatch(r"\d{4,6}", t) and 5000 < int(t) < 130000:
            found.append(int(t) / 1000)
    return (f"{max(found):.0f} °C", "red" if max(found) > 85 else "") if found else "No sensor here"


def usb():
    """[(number, name)] of what is plugged in, without the hubs."""
    out = []
    for d in sorted(glob.glob("/sys/bus/usb/devices/*")):
        kind, name = text_of(d + "/bDeviceClass").strip(), " ".join(t for t in (text_of(d + "/manufacturer").strip(), text_of(d + "/product").strip()) if t)
        if kind and kind != "09" and text_of(d + "/idVendor"):
            out.append((f"{text_of(d + '/idVendor').strip()}:{text_of(d + '/idProduct').strip()}", name or "USB device"))
    return out


def disks():
    return [d for d in sorted(os.listdir("/sys/block")) if not re.match(r"loop|ram|zram|dm-|md|sr|fd|nbd", d) and text_of(f"/sys/block/{d}/size").strip() not in ("", "0")] if os.path.isdir("/sys/block") else []


def net_cards():
    try:
        return [c for c in sorted(os.listdir("/sys/class/net")) if c != "lo" and not re.match(r"(docker|br-|veth|virbr|podman|cni|flannel|cali|vnet|bonding_masters)", c)]
    except OSError:
        return []


def wifi_cards():
    return [c for c in net_cards() if os.path.isdir(f"/sys/class/net/{c}/wireless") or os.path.isdir(f"/sys/class/net/{c}/phy80211")]


def names_known():
    return sum(1 for ln in text_of("/etc/hosts").splitlines() if re.match(r"\s*[\da-fA-F.:]+\s+\S", ln) and not re.match(r"\s*(127\.|::1|ff0|fe00)", ln))


def dns():
    found = re.findall(r"(?m)^\s*nameserver\s+(\S+)", text_of("/run/systemd/resolve/resolv.conf") or text_of("/etc/resolv.conf"))
    return ", ".join(found[:2]) or ("None", "red")


def fixed():
    """Is the address of the card that goes to the internet fixed, or given by the router?"""
    out = said("ip", "-4", "-o", "addr", "show", "scope", "global")
    here = live.network().short
    line = next((ln for ln in out.splitlines() if f" {here}/" in ln), "")
    return ("Automatic" if " dynamic " in line or "dynamic" in line.split() else "Fixed") if line else None


ENV = "/etc/environment"


def proxy():
    from .nettools import SHELL
    m = re.search(r"(?mi)^\s*(?:export\s+)?https?_proxy=[\"']?([^\"'\n]+)", text_of(SHELL) or text_of(ENV))
    return m.group(1).strip() if m else ""


def without_password(address):
    return re.sub(r"//[^/@]*@", "//", address)


def six():
    return text_of("/proc/sys/net/ipv6/conf/all/disable_ipv6").strip() == "0"


def tunnels():
    return [c for c in net_cards() if re.match(r"(wg|tun|tap|ppp)", c)]


def locale(name="LANG"):
    m = re.search(rf'(?m)^{name}="?([^"\n]*)', text_of("/etc/default/locale") or text_of("/etc/locale.conf"))
    return m.group(1) if m else ""


LANGUAGES = {"en_US": "English (US)", "en_GB": "English (UK)", "en_IN": "English (India)", "de_DE": "German", "fr_FR": "French", "es_ES": "Spanish", "it_IT": "Italian", "nl_NL": "Dutch", "pt_BR": "Portuguese (Brazil)",
             "hi_IN": "Hindi", "ta_IN": "Tamil", "C": "Plain English"}


def language(name="LANG"):
    code = locale(name)
    return LANGUAGES.get(code.split(".")[0], code) if code else None


def zone():
    where = os.path.realpath("/etc/localtime").split("zoneinfo/")[-1]
    return where if not where.startswith("/") else "UTC"


def clock():
    p = dict(ln.split("=", 1) for ln in said("timedatectl", "show").splitlines() if "=" in ln)
    return on_off(p.get("NTP") == "yes") if p else None


def time_server():
    if system.is_active("chrony") == "active":
        return "chrony"
    if system.is_active("systemd-timesyncd") != "active":              # asking a sleeping one takes 25 seconds
        return None
    m = re.search(r"(?m)^ServerName=(.+)$", said("timedatectl", "show-timesync"))
    return m.group(1) if m else None


def keyboard():
    m = re.search(r'(?m)^XKBLAYOUT="?([\w,]+)', text_of("/etc/default/keyboard"))
    return dict(kernel.BOARDS).get(m.group(1), m.group(1)) if m else None


LOGIND = "/etc/systemd/logind.conf.d/jpp.conf"


def logind():
    """What systemd does with the power button and the lid: the files in the order that it reads them, the last one counts."""
    found = {}
    for f in ["/etc/systemd/logind.conf", *sorted(glob.glob("/etc/systemd/logind.conf.d/*.conf"))]:
        found.update(re.findall(r"(?m)^\s*(Handle\w+)\s*=\s*(\S+)", text_of(f)))
    return found


PRESSED = {"poweroff": "Shuts it down", "reboot": "Restarts it", "ignore": "Nothing", "suspend": "Sleeps", "hibernate": "Sleeps", "hybrid-sleep": "Sleeps", "lock": "Locks the screen", "halt": "Stops it"}


def has_lid():
    return bool(glob.glob("/proc/acpi/button/lid/*"))


def may_sleep():
    return os.path.realpath("/etc/systemd/system/sleep.target") != "/dev/null"


def desktop():
    """Is there a program that shows a desktop?"""
    return os.path.exists("/etc/systemd/system/display-manager.service") or any(system.unit_exists(n) for n in ("gdm3", "gdm", "lightdm", "sddm", "xdm"))


def starts_with():
    return "A desktop" if said("systemctl", "get-default").startswith("graphical") and desktop() else "Text only"


WAIT = "/etc/default/grub.d/jpp-wait.cfg"


def menu_wait():
    """How many seconds the start menu waits, or None without GRUB."""
    if not system.have("update-grub"):
        return None
    found = None
    for f in ["/etc/default/grub", *sorted(glob.glob("/etc/default/grub.d/*.cfg"))]:
        found = (re.findall(r"(?m)^\s*GRUB_TIMEOUT=\"?(-?\d+)", text_of(f)) or [found])[-1]
    return int(found) if found is not None else 5


def planned():
    from .upkeep import planned as when
    p = when()
    return (f"{'Restart' if p[1] == 'reboot' else 'Off'} at {time.strftime('%d %b %H:%M', time.localtime(p[0]))}", "yellow") if p else "None planned"


def by_themselves():
    """How many services start with the server."""
    names = {os.path.basename(f) for d in ("wants", "requires") for f in glob.glob(f"/etc/systemd/system/*.{d}/*.service")}
    return system.many(len(names), "service") if names else None


def swap():
    total = sum(int(ln.split()[2]) for ln in text_of("/proc/swaps").splitlines()[1:] if len(ln.split()) > 3)
    return system.gigabytes(total * 1024) if total else "None"


def log_room():
    m = re.search(r"take up ([\d.]+)\s*([KMGT])", said("journalctl", "--disk-usage"))
    return f"{m.group(1)} {m.group(2)}B" if m else None


def backups():
    n = len(glob.glob("/etc/systemd/system/jpp-backup-*.timer"))
    return (system.many(n, "backup"), "green") if n else ("None yet", "faint")


def installed():
    return f"{text_of('/var/lib/dpkg/status').count('Status: install ok installed')} packages"


def sources():
    n = sum(len(re.findall(r"(?m)^\s*deb\s", text_of(f))) for f in ["/etc/apt/sources.list", *glob.glob("/etc/apt/sources.list.d/*.list")])
    n += sum(len(re.findall(r"(?m)^Types:.*\bdeb\b", text_of(f))) for f in glob.glob("/etc/apt/sources.list.d/*.sources"))
    return system.many(n, "source")


def held():
    n = len(said("apt-mark", "showhold").split())
    return f"{n} kept" if n else "None"


def editor():
    return os.path.basename(os.path.realpath("/etc/alternatives/editor")) if os.path.exists("/etc/alternatives/editor") else None


def auto_updates():
    from .security import AUTO, AUTO_MORE
    on = re.search(r'Unattended-Upgrade\s+"?1', text_of(AUTO)) and system.installed("unattended-upgrades")
    return ("All of them" if '"origin=*"' in text_of(AUTO_MORE) else "Security updates", "green") if on else ("Off", "yellow")


def last_update():
    try:
        return time.strftime("%d %b %Y", time.localtime(os.path.getmtime("/var/log/apt/history.log"))) if os.path.getsize("/var/log/apt/history.log") else None
    except OSError:
        return None


def warned():
    return on_off(system.is_active("jpp-watch.timer") == "active")


def pause_of_alerts():
    from .watch import paused
    until = paused()
    return (f"Until {time.strftime('%H:%M', time.localtime(until))}", "yellow") if until else "Not paused"


def ssh(name, usual):
    """What remote login is set to, from its files: the first one that says something counts."""
    texts = [text_of(f) for f in sorted(glob.glob("/etc/ssh/sshd_config.d/*.conf"))] + [text_of("/etc/ssh/sshd_config")]
    for text in texts:
        m = re.search(rf"(?mi)^\s*{name}\s+(\S+)", re.split(r"(?mi)^\s*Match\s", text)[0])
        if m:
            return m.group(1).lower()
    return usual if system.have("sshd") or os.path.exists("/usr/sbin/sshd") else None


def root_login():
    how = ssh("PermitRootLogin", "prohibit-password")
    return {"no": ("Nobody", "green"), "yes": ("Also with a password", "yellow"), "prohibit-password": "Only with a key", "without-password": "Only with a key"}.get(how, how)


def password_login():
    how = ssh("PasswordAuthentication", "yes")
    return None if how is None else ("On", "yellow") if how == "yes" else ("Off, only keys", "green")


def shortest():
    from .people import QUALITY
    m = re.search(r"(?m)^\s*minlen\s*=\s*(\d+)", text_of(QUALITY) or text_of("/etc/security/pwquality.conf"))
    return f"At least {m.group(1)} letters" if m else "The usual ones"


def tries():
    from .people import FAIL
    if "pam_faillock" not in text_of("/etc/pam.d/common-auth"):
        return "Off", "faint"
    m = re.search(r"(?m)^\s*deny\s*=\s*(\d+)", text_of(FAIL))
    return f"After {m.group(1) if m else 3}", "green"


def admins():
    who = sorted(system.admins() - {"root"})
    return ", ".join(who[:3]) + (f" +{len(who) - 3}" if len(who) > 3 else "") if who else ("Only root", "yellow")


def cpu_name():
    text = text_of("/proc/cpuinfo")
    m = re.search(r"(?m)^(?:model name|Model|Hardware)\s*:\s*(.+)$", text)
    return re.sub(r"\s+", " ", re.sub(r"\((?:R|TM|tm|r)\)|\bCPU\b|\bProcessor\b", "", m.group(1))).strip() if m else ""


def variables():
    n = len(re.findall(r"(?m)^\s*(?:export\s+)?[A-Za-z_]\w*=", text_of(ENV)))
    return system.many(n, "variable") if n else "None"


def firewall():
    on = live.firewall_on()
    return ("On", "green") if on else ("Off", "yellow")


def printers():
    n = len(said("lpstat", "-e").splitlines()) if system.have("lpstat") else 0
    return system.many(n, "printer") if n else "None"


def count(n, word, words=""):
    return system.many(n, word, words) if n else "None"


VALUES = {
    "set.about": debian, "sys.hardware": size, "sys.kernel": lambda: os.uname().release, "net.rename": socket.gethostname, "sys.uptime": system.uptime, "temp.show": warmth, "debian.upgrade": debian,
    "sys.message": lambda: next((ln.strip() for ln in text_of("/etc/motd").splitlines() if ln.strip()), "None"),
    "set.devices": lambda: count(len(usb()) + len(glob.glob("/sys/bus/pci/devices/*")), "device"), "usb.list": lambda: count(len(usb()), "device"), "disks.list": lambda: count(len(disks()), "disk"),
    "net.links": lambda: count(len(net_cards()), "card"), "printer.list": printers, "modules.list": lambda: count(len(text_of("/proc/modules").splitlines()), "driver"),
    "net.ip": lambda: live.network().short, "net.fixed": fixed, "net.setdns": dns, "wifi.connect": lambda: None if wifi_cards() else "No Wi-Fi here", "proxy.use": lambda: without_password(proxy()) or ("Off", "faint"),
    "net.ipv6": lambda: on_off(six()), "vpn.join": lambda: (", ".join(tunnels()), "green") if tunnels() else "None", "hosts.list": lambda: count(names_known(), "name"),
    "users.list": lambda: live.people().short, "admin.list": admins, "pass.rules": shortest, "pass.tries": tries, "ssh.password": password_login,
    "sys.time": lambda: time.strftime("%H:%M, %d %b %Y"), "sys.zone": zone, "sys.sync": clock, "sys.timeservers": time_server, "sys.language": language, "sys.formats": lambda: language("LC_TIME") or "Like the language", "sys.keyboard": keyboard,
    "sys.reboot": lambda: ("An update needs it", "yellow") if os.path.exists("/run/reboot-required") else "Not needed", "sys.cancel": planned, "power.button": lambda: PRESSED.get(logind().get("HandlePowerKey", "poweroff"), None),
    "power.lid": lambda: PRESSED.get(logind().get("HandleLidSwitch", "suspend")) if has_lid() else "It has no lid", "power.sleep": lambda: "Allowed" if may_sleep() else ("Never", "green"), "services.boot": by_themselves,
    "boot.target": starts_with, "boot.wait": lambda: None if menu_wait() is None else system.many(menu_wait(), "second") if menu_wait() >= 0 else "Until somebody picks", "ups.show": lambda: None if system.have("upsc") else "None",
    "kernel.choose": lambda: os.uname().release, "disks.free": lambda: live.files().short, "disks.setswap": swap, "logs.size": log_room, "backup.new": backups,
    "updates.installed": installed, "updates.sources": sources, "updates.hold": held, "default.programs": editor, "updates.auto": auto_updates, "updates.history": last_update,
    "updates.reboot": lambda: ("Yes", "yellow") if os.path.exists("/run/reboot-required") else "No",
    "alerts.setup": warned, "alerts.pause": pause_of_alerts, "report.daily": lambda: on_off(os.path.exists("/etc/systemd/system/jpp-job-report.timer")),
    "fw.toggle": firewall, "sec.ssh": lambda: ("On", "green") if system.is_active(system.ssh_service()) == "active" else ("Off", "faint"), "ssh.root": root_login, "ssh.port": lambda: ssh("Port", "22"),
    "ban.status": lambda: on_off(system.is_active("fail2ban") == "active"), "env.list": variables, "shell.umask": lambda: None,
    # the first screen: one line for a whole group
    "System": lambda: [f"{debian()}, {size()}", debian()], "Devices": lambda: [f"{count(len(disks()), 'disk')}, {count(len(net_cards()), 'network card')}", count(len(disks()), "disk")], "Network and internet": lambda: live.network().short, "People and login": lambda: live.people().short,
    "Time and language": lambda: f"{time.strftime('%H:%M')}, {zone()}", "Power and start": lambda: f"Running for {system.uptime()}", "Storage": lambda: live.files().short, "Programs": installed,
    "Updates": lambda: f"By themselves: {auto_updates()[0].lower()}", "Notifications": lambda: [f"Alerts by mail or chat: {warned()[0].lower()}", f"Alerts: {warned()[0].lower()}"], "Protection": lambda: f"Firewall {firewall()[0].lower()}",
}


class Now:
    """The values, looked up in the background, so that the screen never waits for them."""
    KEEP = 15                       # seconds

    def __init__(self):
        self.known, self.when, self.wanted, self.at_work = {}, {}, [], False
        self.lock = threading.Lock()

    def get(self, key):
        """([texts, the longest first], tone), or None when there is nothing to say, or nothing yet."""
        if key not in VALUES:
            return None
        with self.lock:
            if time.monotonic() - self.when.get(key, -99) > self.KEEP and key not in self.wanted:
                self.wanted.append(key)
                if not self.at_work:
                    self.at_work = True
                    threading.Thread(target=self.look, daemon=True).start()
        return self.known.get(key, ([asc("\u2026")], ""))

    def look(self):
        while True:
            with self.lock:
                if not self.wanted:
                    self.at_work = False
                    return
                key = self.wanted[0]
            self.known[key] = worked_out(key)
            with self.lock:
                self.when[key] = time.monotonic()
                self.wanted.remove(key)

    def forget(self):
        """Something was changed: look again. The old values stay until then."""
        with self.lock:
            self.when.clear()


def worked_out(key):
    try:
        found = VALUES[key]()
    except Exception:               # a value is never worth an error on the screen
        return None
    text, tone = found if isinstance(found, tuple) else (found, "")
    texts = [str(t) for t in (text if isinstance(text, list) else [text]) if t]
    return (texts, tone) if texts else None


# ---------- about this server ----------

def dmi(name):
    text = text_of(f"/sys/class/dmi/id/{name}").strip()
    return "" if re.fullmatch(r"(?i)|none|to be filled.*|default string|not (specified|applicable)|unknown|0+", text) else text


KIND = {"kvm": "Virtual machine (KVM)", "vmware": "Virtual machine (VMware)", "oracle": "Virtual machine (VirtualBox)", "microsoft": "Virtual machine (Hyper-V)", "docker": "Docker container", "podman": "Podman container", "lxc": "Linux system (LXC)",
        "wsl": "Windows Subsystem for Linux", "apple": "Virtual machine (Apple)", "qemu": "Virtual machine (QEMU)", "parallels": "Virtual machine (Parallels)", "xen": "Virtual machine (Xen)", "amazon": "Virtual machine (Amazon)", "none": "Real machine"}


def parts_about(ui):
    """[(heading, [(name, value)])] with all that can be read about this server."""
    from .kernel import release
    virt = system.run(["systemd-detect-virt"], plain=True)[1].strip()
    cpu = dict((k.strip(), v.strip()) for k, v in (ln.split(":", 1) for ln in said("lscpu").splitlines() if ":" in ln))
    mem = dict(re.findall(r"(?m)^(\w+):\s+(\d+)", text_of("/proc/meminfo")))

    def kb(name):
        return system.gigabytes(int(mem.get(name, 0)) * 1024)
    made = text_of("/proc/device-tree/model").strip("\0\n ")
    machine = [("Name", socket.gethostname()), ("Kind", KIND.get(virt, virt or "?")), ("Maker", dmi("sys_vendor")), ("Model", " ".join(x for x in (dmi("product_name") or made, dmi("product_version")) if x)),
               ("Main board", " ".join(x for x in (dmi("board_vendor"), dmi("board_name")) if x)), ("Serial number", "" if os.geteuid() else dmi("product_serial")),
               ("Firmware", " ".join(x for x in (dmi("bios_vendor"), dmi("bios_version"), dmi("bios_date")) if x)), ("Starts with", "" if virt in ("docker", "podman", "lxc", "wsl") else "UEFI" if os.path.isdir("/sys/firmware/efi") else "BIOS")]
    fast, slow = cpu.get("CPU max MHz", ""), cpu.get("CPU min MHz", "")
    speeds = [float(x) for x in re.findall(r"(?m)^cpu MHz\s*:\s*([\d.]+)", text_of("/proc/cpuinfo"))]
    one, five, quarter = os.getloadavg()
    warm = worked_out("temp.show")
    processor = [("Processor", cpu_name() or cpu.get("Model name", cpu.get("Vendor ID", "?"))), ("Maker", {"GenuineIntel": "Intel", "AuthenticAMD": "AMD"}.get(cpu.get("Vendor ID", ""), cpu.get("Vendor ID", ""))),
                 ("Cores", f"{os.cpu_count()}" + (f" ({cpu['Socket(s)']} x {cpu['Core(s) per socket']} with {cpu['Thread(s) per core']} at once)" if cpu.get("Core(s) per socket") and cpu.get("Socket(s)", "-") != "-" else "")),
                 ("Speed", (f"{max(speeds) / 1000:.2f} GHz now" if speeds else "") + (f", up to {float(fast) / 1000:.2f} GHz" if re.fullmatch(r"[\d.]+", fast) else "")), ("Slowest", f"{float(slow) / 1000:.2f} GHz" if re.fullmatch(r"[\d.]+", slow) else ""),
                 ("Kind", f"{cpu.get('Architecture', os.uname().machine)}, {cpu.get('CPU op-mode(s)', '')}".strip(", ")), ("Fast memory in it", ", ".join(f"{n.split()[0]} {cpu[n].split(' (')[0]}" for n in ("L1d cache", "L1i cache", "L2 cache", "L3 cache") if n in cpu)),
                 ("Can run virtual machines", "yes" if cpu.get("Virtualization") or os.path.exists("/dev/kvm") else "no"), ("Temperature", warm[0][0] if warm and warm[0][0][0].isdigit() else ""), ("Busy now", f"{one:.2f} programs at once, {five:.2f} in the last 5 minutes, {quarter:.2f} in the last 15")]
    room = [("Memory", f"{kb('MemTotal')}, {kb('MemAvailable')} free"), ("Swap", f"{kb('SwapTotal')}, {kb('SwapFree')} free" if int(mem.get("SwapTotal", 0)) else "none")]
    if os.geteuid() == 0 and system.have("dmidecode"):
        for block in said("dmidecode", "-t", "17").split("\n\n"):
            p = dict(ln.strip().split(": ", 1) for ln in block.splitlines() if ": " in ln)
            if re.match(r"\d", p.get("Size", "")):
                room.append(("Module", " ".join(x for x in (p["Size"], p.get("Type", ""), p.get("Speed", ""), p.get("Manufacturer", "")) if x and x != "Unknown")))
    drives = []
    for d in disks():
        spins, model = text_of(f"/sys/block/{d}/queue/rotational").strip(), " ".join(x for x in (text_of(f"/sys/block/{d}/device/vendor").strip(), text_of(f"/sys/block/{d}/device/model").strip()) if x and x != "ATA")
        kind = "SSD (NVMe)" if d.startswith("nvme") else "virtual disk" if d.startswith(("vd", "xvd")) else "hard disk" if spins == "1" else "SSD"
        drives.append((d, f"{system.gigabytes(int(text_of(f'/sys/block/{d}/size') or 0) * 512)}, {kind}" + (f", {model}" if model else "")))
    try:
        import shutil
        u = shutil.disk_usage("/")
        drives.append(("System disk", f"{system.gigabytes(u.total)}, {system.gigabytes(u.free)} free, {system.disk_percent('/')}% used"))
    except OSError:
        pass
    screens = [("Graphics" if n == 0 else "", ln.split(": ", 1)[-1]) for n, ln in enumerate(ln for ln in (said("lspci") if system.have("lspci") else "").splitlines() if re.search(r"VGA|3D controller|Display controller", ln))]
    nets = []
    addresses = {}
    for ln in said("ip", "-o", "addr", "show", "scope", "global").splitlines():
        c = ln.split()
        addresses.setdefault(c[1], []).append(c[3].split("/")[0])
    for c in net_cards():
        speed = text_of(f"/sys/class/net/{c}/speed").strip()
        nets.append((c, ", ".join(x for x in (" ".join(addresses.get(c, [])) or "no address", {"up": "on", "down": "off"}.get(text_of(f"/sys/class/net/{c}/operstate").strip(), ""), f"{speed} Mbit per second" if speed.isdigit() and int(speed) > 0 else "",
                                              "hardware address " + text_of(f"/sys/class/net/{c}/address").strip() if text_of(f"/sys/class/net/{c}/address").strip() else "") if x)))
    first = said("stat", "-c", "%W", "/")
    until, name = "", release()[1]
    for ln in text_of("/usr/share/distro-info/debian.csv").splitlines():
        c = ln.split(",")
        if len(c) > 5 and c[2] == name:
            until = next((x for x in c[6:7] + c[5:6] if x), "")
    started = time.time() - float((text_of("/proc/uptime") or "0").split()[0])
    software = [("System", f"{debian()}" + (f" ({name})" if name else "")), ("Kernel", os.uname().release), ("Security updates until", until), ("Installed on", time.strftime("%d %b %Y", time.localtime(int(first))) if first.isdigit() and int(first) > 0 else ""),
                ("Running for", f"{system.uptime()}, since {time.strftime('%A %d %B %Y, %H:%M', time.localtime(started))}"), ("Starts with", starts_with()), ("Software", installed()), ("Time zone", zone()), ("Language", language() or "not set")]
    return [(head, [(a, b) for a, b in rows if b]) for head, rows in (("This server", machine), ("Processor", processor), ("Memory", room), ("Disks", drives), ("Graphics", screens), ("Network cards", nets), ("Debian", software)) if any(b for _, b in rows)]


@action("set.about")
def about(ui, target=None):
    ui.say("Looking...")
    parts = parts_about(ui)
    wide = max(len(a) for _, rows in parts for a, _ in rows)
    ui.msg = ""
    ui.page("About this server", "\n\n".join("## " + head + "\n\n" + "\n".join(f"{a:<{wide}}  {b}" for a, b in rows) for head, rows in parts))


@action("set.devices")
def devices(ui, target=None):
    """What is in this server and what is plugged in, like the device manager of Windows."""
    groups = []
    if system.have("lspci"):
        kinds = {}
        for ln in said("lspci").splitlines():
            m = re.match(r"\S+ ([^:]+): (.*)", ln)
            if m:
                kinds.setdefault(m.group(1), []).append(re.sub(r" \(rev \w+\)$", "", m.group(2)))
        for kind, found in sorted(kinds.items(), key=lambda r: "bridge" in r[0].lower()):
            groups.append((kind, [(x,) for x in found]))
    plugged = usb()
    groups.append(("Plugged in with USB", [(name, number) for number, name in plugged] or [("nothing",)]))
    groups.append(("Disks", [(d, system.gigabytes(int(text_of(f"/sys/block/{d}/size") or 0) * 512), text_of(f"/sys/block/{d}/device/model").strip()) for d in disks()] or [("none",)]))
    groups.append(("Network cards", [(c, os.path.basename(os.path.realpath(f"/sys/class/net/{c}/device/driver")) if os.path.exists(f"/sys/class/net/{c}/device/driver") else "made by software") for c in net_cards()] or [("none",)]))
    text = "\n\n".join(f"## {head}\n\n" + str(table(rows)) for head, rows in groups)
    if not system.have("lspci") and glob.glob("/sys/bus/pci/devices/*"):
        text += f"\n\nThere are {len(glob.glob('/sys/bus/pci/devices/*'))} more devices inside. To see their names, type: install pciutils"
    ui.page("All devices", text)


# ---------- power and start ----------

AGAIN = "systemctl kill -s HUP systemd-logind"          # it reads its files again, and everybody stays logged in


def logind_plan(ui, changes):
    old = dict(re.findall(r"(?m)^\s*(\w+)\s*=\s*(\S+)", read(ui, LOGIND) or ""))
    text = "# Written by j++: the power button and the lid.\n[Login]\n" + "".join(f"{k}={v}\n" for k, v in {**old, **changes}.items())
    return [Put(LOGIND, text, "644"), Run(AGAIN, undo=AGAIN)]


@action("power.button")
@guided("What the power button does", "When it is pressed")
def power_button(ui, w, target=None, **said_):
    now, words = logind().get("HandlePowerKey", "poweroff"), getattr(ui, "typed", "").lower()
    choices = [("poweroff", "Shut the server down"), ("reboot", "Restart it"), ("ignore", "Nothing   (nobody can switch it off by accident)")]
    how = w.pick("When it is pressed", [(k, t + ("   (now)" if k == now else "")) for k, t in choices], given="ignore" if re.search(r"\b(ignore|nothing|disable)\b", words) else None)
    if how == now:
        ui.say(f"That's how it is already: {dict(choices)[how].split('   ')[0].lower()}.")
        return
    carry_out(ui, "Change what the power button does?", logind_plan(ui, {"HandlePowerKey": how}), {"poweroff": "The power button shuts the server down.", "reboot": "The power button restarts the server.", "ignore": "The power button does nothing now."}[how],
              ["Holding it for some seconds always switches the machine off. That is in the hardware."])


@action("power.lid")
@guided("When a laptop is closed", "When it is closed")
def lid(ui, w, target=None, **said_):
    now, words = logind().get("HandleLidSwitch", "suspend"), getattr(ui, "typed", "").lower()
    choices = [("ignore", "Go on running   (right for a server)"), ("suspend", "Sleep"), ("poweroff", "Shut down")]
    how = w.pick("When it is closed", [(k, t + ("   (now)" if k == now else "")) for k, t in choices], given="ignore" if re.search(r"\b(ignore|nothing|keep|on running|go on|awake)\b", words) else None)
    if how == now:
        ui.say(f"That's how it is already: {dict(choices)[how].split('   ')[0].lower()}.")
        return
    carry_out(ui, "Change what happens when it is closed?", logind_plan(ui, {"HandleLidSwitch": how, "HandleLidSwitchExternalPower": how, "HandleLidSwitchDocked": how}),
              {"ignore": "It goes on running when it is closed.", "suspend": "It sleeps when it is closed.", "poweroff": "It shuts down when it is closed."}[how], [] if has_lid() else ["This machine has no lid that I can see. The setting counts as soon as there is one."])


@action("power.sleep")
@guided("Let the server sleep", "May it sleep")
def sleep(ui, w, target=None, **said_):
    now, words = may_sleep(), getattr(ui, "typed", "").lower()
    want = w.pick("May it sleep", [(False, "Never   (right for a server)" + ("" if now else "   (now)")), (True, "Yes, when a program or the lid asks for it" + ("   (now)" if now else ""))], given=False if re.search(r"\b(never|don'?t|no|not|stop|prevent|off)\b", words) else None)
    if want == now:
        ui.say("That's how it is already: " + ("it may sleep." if now else "it never sleeps."))
        return
    units = "sleep.target suspend.target hibernate.target hybrid-sleep.target"
    a, b = f"systemctl mask {units}", f"systemctl unmask {units}"
    carry_out(ui, "Let it sleep?" if want else "Never let it sleep?", [Run(b if want else a, undo=a if want else b)], "It may sleep again." if want else "This server never sleeps now.",
              ["A server that sleeps can't be reached. Somebody has to wake it at its power button."] if want else ["While it sleeps, a server can't be reached."])


@action("boot.target")
@guided("Text or desktop", "The server starts with")
def target_(ui, w, target=None, **said_):
    if not desktop():
        ui.say("There is no desktop on this server, so it starts with text. That is normal, and it saves memory.")
        return
    now, words = said("systemctl", "get-default"), getattr(ui, "typed", "").lower()
    choices = [("multi-user.target", "Text only   (saves memory)"), ("graphical.target", "The desktop")]
    want = w.pick("The server starts with", [(k, t + ("   (now)" if k == now else "")) for k, t in choices], given="multi-user.target" if re.search(r"\b(text|without)\b", words) else None)
    if want == now:
        ui.say("That's how it is already.")
        return
    carry_out(ui, "Change how the server starts?", [Run(f"systemctl set-default {want}", undo=f"systemctl set-default {now}")], "From the next restart on, it starts with " + ("text only." if want.startswith("multi") else "the desktop."))


@action("boot.wait")
@guided("How long the start menu waits", "Seconds")
def wait(ui, w, target=None, **said_):
    now = menu_wait()
    if now is None:
        ui.say("This system doesn't start with GRUB, so it has no start menu.", bad=True)
        return
    n = w.ask("Seconds", "How many seconds may somebody choose at the start? (0: it starts at once)", str(max(0, now)), given=said_.get("n"), check=is_number(0, 300))
    if int(n) == now:
        ui.say(f"It waits {system.many(now, 'second')} already.")
        return
    carry_out(ui, "Change how long the start menu waits?", [Put(WAIT, f"# Written by j++: how long the start menu waits.\nGRUB_TIMEOUT={n}\n", "644"), Run("update-grub 2>&1", undo="update-grub 2>&1", timeout=300)],
              f"The start menu waits {system.many(int(n), 'second')}.", ["With 0, nobody can choose an older kernel at the start."] if n == "0" else [])


# ---------- programs, network and formats ----------

USUAL = {"editor": "Text editor", "vi": "The command vi", "pager": "Shows long texts", "www-browser": "Web browser in the terminal", "x-www-browser": "Web browser", "gnome-www-browser": "Web browser of GNOME", "x-terminal-emulator": "Terminal window",
         "x-session-manager": "Desktop", "x-window-manager": "Windows on the desktop", "java": "Java", "javac": "Java compiler", "php": "PHP", "awk": "The command awk", "iptables": "Way the firewall works", "ip6tables": "Way the firewall works (IPv6)",
         "nc": "The command nc", "infobrowser": "Shows info pages", "x-cursor-theme": "Mouse pointer", "default.plymouth": "Picture at the start", "ebtables": "The command ebtables", "arptables": "The command arptables"}


def choices_for(name):
    return said("update-alternatives", "--list", name).split()


@action("default.programs")
@guided("Usual programs", "What for", "Which program")
def programs(ui, w, target=None, **said_):
    rows = {}
    for ln in said("update-alternatives", "--get-selections").splitlines():
        c = ln.split()
        if len(c) == 3:
            rows[c[0]] = c[1:]
    many_ = {n: found for n in rows if n in USUAL or n == target for found in [choices_for(n)] if len(found) > 1}
    words = getattr(ui, "typed", "").lower()
    names = sorted(many_, key=lambda n: (list(USUAL).index(n) if n in USUAL else 99))
    if not names:
        ui.say("For every task there is only one program here. After you install a second one, like another text editor, you can choose here.")
        return
    name = w.pick("What for", [(n, f"{USUAL.get(n, n)}   {os.path.basename(rows[n][1])}") for n in names], given=target if target in names else next((n for n in names if re.search(rf"\b{re.escape(n)}\b", words)), None))
    way, old = rows[name]
    pick = w.pick("Which program", [(p, f"{os.path.basename(p)}   {p}" + ("   (now)" if p == old else "")) for p in many_[name]] + ([("auto", "Let Debian choose")] if way == "manual" else []))
    if pick == old:
        ui.say(f"{os.path.basename(old)} is used already.")
        return
    back = f"update-alternatives --set {name} {q(old)}" if way == "manual" else f"update-alternatives --auto {name}"
    carry_out(ui, f"Use {os.path.basename(pick) if pick != 'auto' else 'what Debian chooses'}?", [Run(f"update-alternatives --auto {name}" if pick == "auto" else f"update-alternatives --set {name} {q(pick)}", undo=back)],
              f"{USUAL.get(name, name)}: {'Debian chooses' if pick == 'auto' else os.path.basename(pick)} from now on.", ["It counts for everybody who didn't choose one of their own."])


@action("net.ipv6")
def ipv6(ui, target=None):
    on = six()
    if on and ":" in (system.client_ip() or ""):
        ui.say("You're connected with IPv6 right now, so turning it off would lock you out.", bad=True)
        return
    mine = kernel.own_settings(ui)
    names = ["net.ipv6.conf.all.disable_ipv6", "net.ipv6.conf.default.disable_ipv6"]
    new = "1" if on else "0"
    text = "# Written by j++: settings of the kernel.\n" + "".join(f"{k} = {v}\n" for k, v in {**mine, **{n: new for n in names}}.items())
    plan = [Run(" ".join(["sysctl", "-w"] + [f"{n}={new}" for n in names]), undo=" ".join(["sysctl", "-w"] + [f"{n}={'0' if on else '1'}" for n in names])), Put(kernel.SYSCTL, text, "644")]
    carry_out(ui, f"Turn IPv6 {'off' if on else 'on'}?", plan, f"IPv6 is {'off' if on else 'on'}, also after a restart.", ["IPv6 is the newer kind of internet address, the long one with colons. Some networks need it, many don't."] if on else [])


FORMATS = [("en_GB.UTF-8", "31/12/2026  14:05  1,234.50  A4   (United Kingdom)"), ("en_US.UTF-8", "12/31/2026  02:05 PM  1,234.50  Letter   (United States)"), ("en_IN.UTF-8", "31/12/26  02:05 PM  1,234.50  A4   (India)"), ("de_DE.UTF-8", "31.12.2026  14:05  1.234,50  A4   (Germany)"),
           ("fr_FR.UTF-8", "31/12/2026  14:05  1 234,50  A4   (France)"), ("en_DK.UTF-8", "2026-12-31  14:05  1.234,50  A4   (international dates)"), ("sv_SE.UTF-8", "2026-12-31  14:05  1 234,50  A4   (Sweden)")]
PARTS = ("LC_TIME", "LC_NUMERIC", "LC_MONETARY", "LC_PAPER", "LC_MEASUREMENT")


@action("sys.formats")
@guided("Dates and numbers", "Written like")
def formats(ui, w, target=None, **said_):
    if not need(ui, "locales", "This has the ways to write dates and numbers of every country.", "locale-gen"):
        return
    now = locale("LC_TIME")
    want = w.pick("Written like", [(k, t + ("   (now)" if k == now else "")) for k, t in FORMATS] + [("", "Like the language of the server" + ("" if now else "   (now)"))])
    if want == now:
        ui.say("That's how it is already.")
        return
    old = " ".join(f"{p}={locale(p)}" if locale(p) else p for p in PARTS)
    plan = []
    if want:
        line, gen = f"{want} UTF-8", read(ui, "/etc/locale.gen") or ""
        text = re.sub(rf"(?m)^#\s*{re.escape(line)}\s*$", line, gen)
        plan = [Put("/etc/locale.gen", text if re.search(rf"(?m)^{re.escape(line)}\s*$", text) else text.rstrip("\n") + f"\n{line}\n"), Run("locale-gen", timeout=300)]
    plan.append(Run("update-locale " + " ".join(f"{p}={want}" if want else p for p in PARTS), undo=f"update-locale {old}"))
    carry_out(ui, "Change how dates and numbers are written?", plan, "New logins write dates and numbers that way.", ["The language of the server stays as it is."])

