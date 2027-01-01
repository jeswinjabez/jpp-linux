"""What j++ can't do yet. When somebody asks for it, j++ says so, instead of starting something that only sounds like it.

Each line: (what is asked for, what it is in plain words, the program that does it in Linux). When j++ learns
one of these, its line goes away. A sentence of a real job always comes first (match.understand).
"""
import re

from . import system

NOT_YET = [(re.compile(rf"\b(?:{pattern})\b", re.I), what, how) for pattern, what, how in [
    (r"se ?linux", "SELinux. Debian uses AppArmor, and j++ knows that one", "semanage and setenforce"),
    (r"ceph|gluster(?:fs)?|drbd|distributed storage|storage cluster", "one storage made of many servers", "ceph, glusterfs or drbd"),
    (r"pulumi|cloudformation|crossplane", "Pulumi and the like. j++ knows Terraform", "the program of its maker"),
    (r"vnc", "VNC. j++ sets up a desktop for Remote Desktop instead: set up a remote desktop", "tigervnc"),
    (r"asterisk|telephone system|phone system|sip server|pbx", "a telephone system", "asterisk"),
    (r"tor (?:relay|node|service)|onion (?:site|service|address)", "Tor", "the package tor"),
    (r"openstack|proxmox|vmware", "running a whole cloud of your own", "openstack or proxmox"),
    (r"flatpaks?(?: apps?)?|snap ?craft|snap (?:apps?|packages?|store)", "apps from Flatpak or Snap", "flatpak or snap"),
    (r"(?:dns )?(?:records?|entr(?:y|ies)) (?:at|on|in) (?:route ?53|godaddy|namecheap|google|azure|ovh|hetzner)", "changing names at the company where your domain is", "their website"),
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
