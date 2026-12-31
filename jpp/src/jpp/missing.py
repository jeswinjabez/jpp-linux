"""What j++ can't do yet. When somebody asks for it, j++ says so, instead of starting something that only sounds like it.

Each line: (what is asked for, what it is in plain words, the program that does it in Linux). When j++ learns
one of these, its line goes away. A sentence of a real job always comes first (match.understand).
"""
import re

from . import system

NOT_YET = [(re.compile(rf"\b(?:{pattern})\b", re.I), what, how) for pattern, what, how in [
    (r"se ?linux", "SELinux. Debian uses AppArmor, and j++ knows that one", "semanage and setenforce"),
    (r"(?:wi-?fi |wireless )?(?:hot ?spot|access point)", "making a Wi-Fi network of its own", "hostapd"),
    (r"bios|firmware|uefi settings?|microcode", "the BIOS, and new firmware for the hardware", "fwupd"),
    (r"remote desktop|xrdp|rdp|vnc|(?:a )?desktop environment|install a desktop|graphical desktop|gnome|kde|xfce", "a desktop with windows and icons", "tasksel"),
    (r"domain controller|active directory server|own active directory", "being the domain controller for Windows computers", "samba-ad-dc"),
    (r"ceph|gluster(?:fs)?|drbd|distributed storage|storage cluster", "one storage made of many servers", "ceph, glusterfs or drbd"),
    (r"asterisk|telephone system|phone system|sip server|pbx", "a telephone system", "asterisk"),
    (r"tor (?:relay|node|service)|onion (?:site|service|address)", "Tor", "the package tor"),
    (r"openstack|proxmox|vmware", "running a whole cloud of your own", "openstack or proxmox"),
    (r"terraform|opentofu|pulumi", "Terraform", "terraform, from the software source of its maker"),
    (r"ansible playbooks?|playbooks?", "running playbooks of Ansible", "the package ansible"),
    (r"(?:github|gitlab|ci)(?: actions?)? runners?", "a runner for GitHub or GitLab", "the program from the settings page of your project there"),
    (r"helm(?: charts?)?", "Helm charts", "helm"),
    (r"config ?maps?|(?:kubernetes|k8s|kube) (?:name ?spaces?|secrets?|cron ?jobs?|ingress(?:es)?)|persistent volumes?(?: claims?)?|volumes? of kubernetes",
     "this part of Kubernetes. It can run, scale and update apps there", "kubectl"),
    (r"ports? to (?:a |the |my )?pods?", "this part of Kubernetes. It can run, scale and update apps there", "kubectl port-forward"),
    (r"auto ?scal(?:e|er|ers|ing)|scale .{1,40} automatically|automatically scale", "more or fewer copies of an app by themselves", "kubectl autoscale"),
    (r"back(?:ing)? ?up (?:the |my |a )?(?:kubernetes|k8s|whole) cluster|(?:kubernetes|k8s|etcd) backups?", "a copy of the whole Kubernetes cluster", "etcdctl or velero"),
    (r"multi[- ]?(?:arch(?:itecture)?|platform) (?:docker )?(?:images?|builds?)", "images for several kinds of processors", "docker buildx"),
    (r"flatpaks?(?: apps?)?|snap ?craft|snap (?:apps?|packages?|store)", "apps from Flatpak or Snap", "flatpak or snap"),
    (r"(?:dns )?(?:records?|entr(?:y|ies)) (?:at|on|in) (?:cloudflare|route ?53|godaddy|namecheap|google)", "changing names at the company where your domain is", "their website"),
    (r"(?:shrink|reduce|lvreduce)\b.{0,30}\bvolumes?|volumes? smaller", "making a volume smaller. It can only grow", "lvreduce, after resize2fs"),
    (r"(?:prometheus|promql|alertmanager) (?:alert(?:ing)? )?rules?", "own rules for Prometheus. Its own alerts go to mail or chat", "a file for prometheus with rule_files"),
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
