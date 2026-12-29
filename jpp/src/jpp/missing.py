"""What j++ can't do yet. When somebody asks for it, j++ says so, instead of starting something that only sounds like it.

Each line: (what is asked for, what it is in plain words, the program that does it in Linux). When j++ learns
one of these, its line goes away. A sentence of a real job always comes first (match.understand).
"""
import re

from . import system

NOT_YET = [(re.compile(rf"\b(?:{pattern})\b", re.I), what, how) for pattern, what, how in [
    (r"registry|registries", "private registries for app images", "docker login"),
    (r"(?:limit\w*|less|more|most) .*(?:memory|cpu|processors?).* (?:of|for|to|an?) .*(?:app|container)s?|(?:app|container)s? .*(?:memory|cpu) limit|give (?:an?|the) (?:app|container) more .*", "memory and processor limits for apps", "docker update"),
    (r"(?:change|add|other) (?:the )?(?:ports?|folders?|settings?) (?:of|to|for) (?:an? |the |my )?(?:app|container)s?", "changing the ports or folders of an app that is there", "docker compose, or starting it again with other settings"),
    (r"health ?checks? (?:of|for) .*(?:app|container)s?", "health checks for apps", "the healthcheck setting of docker compose"),
    (r"scan (?:an?|the|my|all)? ?(?:app|container|docker)? ?images?.*", "scanning images for security holes", "trivy"),
    (r"watchtower|(?:automatic\w*|auto) .*updates? .*(?:app|container)s?|update (?:apps|containers) automatic\w*", "updating apps by themselves", "watchtower"),
    (r"wi-?fi|wireless|wlan", "Wi-Fi", "nmcli or wpa_supplicant"),
    (r"vlans?", "VLANs, several networks over one cable", "ip link add ... type vlan"),
    (r"bond(?:ing|s)?|team(?:ing)? (?:two|network)|join (?:two|the) (?:network )?cards?|(?:network )?bridges?", "joining network cards (bonds and bridges)", "ifenslave and bridge-utils"),
    (r"ip ?v6", "IPv6 addresses", "the file /etc/network/interfaces"),
    (r"second (?:ip )?address|another (?:ip )?address on", "a second address on a card", "ip addr add"),
    (r"static routes?|add (?:a )?routes?|route to", "own routes to other networks", "ip route add"),
    (r"capture|tcpdump|wireshark|sniff\w*|packets?", "recording network traffic", "tcpdump"),
    (r"(?:which|what) (?:program|app|process)\w* us\w+ (?:the )?(?:network|internet|bandwidth|traffic).*|traffic (?:per|by|of) (?:program|app|process)\w*|nethogs", "traffic per program", "nethogs"),
    (r"speed between.*|iperf\d?", "measuring the speed between two servers", "iperf3"),
    (r"dyn(?:amic)? ?dns|ddns", "dynamic DNS", "ddclient"),
    (r"wake (?:a|the|my|another) \w+(?: up)?|wake.?on.?lan|wol", "waking up another computer", "wakeonlan"),
    (r"(?:limit|throttle)(?: the)? (?:bandwidth|internet speed|network speed|speed of)", "limiting the network speed", "tc"),
    (r"encrypt(?:ed)? (?:a |the |my |this |new )?(?:disks?|drives?|partitions?|server)|luks", "encrypting a disk", "cryptsetup"),
    (r"virus(?:es)?|root ?kits?|malware|clam ?av|anti.?virus|trojans?", "looking for viruses and rootkits", "clamav and rkhunter"),
    (r"(?:watch|alarm|alert|warn|tell).*(?:files?|folders?) (?:for changes|changes?|is changed|was changed)|aide|tripwire|file integrity", "an alarm when important files change", "aide"),
    (r"out ?going (?:traffic|connections?|ports?)|block (?:the )?(?:way out|internet)", "firewall rules for outgoing traffic", "ufw deny out"),
    (r"(?:block|allow|ban) (?:a |the |all of |only )?(?:country|countries|china|russia)|geo ?ip", "blocking a whole country", "ipset with a list of its addresses"),
    (r"app ?armor|se ?linux", "changing AppArmor rules", "aa-status and aa-complain"),
    (r"certificate authority|own ca|internal ca|root certificate", "an own certificate authority", "easy-rsa"),
    (r"password (?:manager|vault|safe)|(?:safe place|vault) .*|store (?:my |the )?(?:passwords?|secrets?).*", "a safe place for passwords and keys", "pass"),
    (r"block (?:the )?usb.*|usb ?guard|(?:no|forbid|disable) usb.*", "blocking USB devices", "usbguard"),
    (r"(?:boot|grub|bios) password|password (?:for|at) (?:the )?(?:boot|start)\w*", "a password at the start of the server", "grub-mkpasswd-pbkdf2"),
    (r"(?:upgrade|update|move|go) (?:debian )?to (?:a |the )?(?:new|next|newer|latest)?(?: major)? ?(?:version of )?(?:debian|release)\b.*|upgrade debian.*|dist-?upgrade|new debian version|debian \d+", "moving to a new version of Debian", "the release notes of Debian, then apt full-upgrade"),
    (r"kernels?|sysctl|modprobe", "choosing kernels, and their settings and modules", "sysctl, modprobe and apt"),
    (r"raids?|mdadm", "RAID, several disks that work as one", "mdadm"),
    (r"volume groups?|lvm|logical volumes?", "making LVM volume groups", "vgcreate and lvcreate"),
    (r"zfs|btrfs", "ZFS and Btrfs", "their own programs"),
    (r"temperatures?|how (?:hot|warm)|fan speed|sensors?", "the temperature of the server", "sensors, from lm-sensors"),
    (r"ups|battery|power (?:cut|failure|outage)", "a UPS, the battery for power cuts", "apcupsd or nut"),
    (r"encrypt\w* .*backups?|backups? .*encrypt\w*", "encrypted backups", "restic or borgbackup"),
    (r"(?:bring back|restore|recover|clone|copy|image of|rescue) (?:the |this |a )?(?:whole |entire |complete |full )server|bare.?metal.*|clone this server", "bringing back or copying a whole server", "a rescue system and rsync"),
    (r"log ?rotat\w*|rotate .*logs?", "changing when logs are cut and thrown away", "logrotate"),
    (r"nvidia|graphics? (?:card|driver)s?|gpu|video drivers?", "drivers for graphics cards", "the package nvidia-driver"),
    (r"keyboard(?: layout)?|key ?map", "the keyboard layout", "dpkg-reconfigure keyboard-configuration"),
    (r"(?:limit|less|most) .*(?:cpu|processors?|memory).* (?:of|for) .*services?|services? .*(?:cpu|memory) limit", "processor and memory limits for services", "systemctl set-property"),
    (r"(?:run|start|do) .*when (?:a|the|some) (?:file|folder) (?:changes|appears|arrives|is).*", "starting a job when a file changes", "a path unit of systemd"),
]]


def about(text):
    """(what it is, how Linux does it, the words that say so) when this asks for something j++ can't do yet, else None."""
    text = " ".join(text.replace("\u2019", "'").split())
    for pattern, what, how in NOT_YET:
        found = pattern.search(text)
        if found:
            return what, how, found.group().lower()
    return None


def asked_for(text):
    """The same for a whole request. A job that fits it comes first, but "start kubernetes" isn't about a service that is
    called like that, when there is none."""
    from . import match
    if match.named(text):
        return None
    away, real = about(text), match.understand(text)
    if not away or not real:
        return away
    _, action, names = real[0]
    if not any(str(v).lower() in away[2] for v in names.values()):
        return None
    name = str(next(iter(names.values())))
    if action == "updates.add" and name != "wordpress":
        code, out = system.run(["apt-cache", "policy", "--", name])
        return None if "Candidate: " in out and "Candidate: (none)" not in out else away
    if action.startswith("services."):
        return None if system.unit_exists(name) else away
    return None if action == "updates.remove" else away
