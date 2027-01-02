"""Security: firewall, remote login, logins, break-in protection, security updates, history and checks."""
import collections
import csv
import glob
import gzip
import io
import json
import os
import pwd
import re
import time

from . import history, lookonly, people as folk, system
from .actions import undo_entry
from .files import free_name
from .steps import (ACTIONS, Put, Run, Stop, action, carry_out, guided, is_address, is_host, is_number, is_person, is_port, lines_of, look,
                    menu, need, q, read, table)
from .things import Thing

SSH = "/etc/ssh/sshd_config.d/00-jpp.conf"
BAN = "/etc/fail2ban/jail.d/jpp.local"
AUTO = "/etc/apt/apt.conf.d/20auto-upgrades"
AUTO_MORE = "/etc/apt/apt.conf.d/52jpp-automatic-updates"
FW_OFF = "/etc/jpp/firewall-off.txt"        # rules that are turned off, so they can come back


# ---------- firewall ----------

def firewall(ui, change=True):
    """ufw is what j++ works with. Stops when the server uses something else."""
    if system.have("ufw"):
        return True
    other = next((n for n in ("firewalld", "nftables") if system.is_active(n) == "active"), None)
    if other:
        ui.say(f"This server uses {other} for its firewall. j++ only works with ufw, so it doesn't touch it.", bad=True)
        raise Stop
    if change and not need(ui, "ufw", "ufw is the firewall that j++ works with. It stays off until you turn it on.", "ufw"):
        raise Stop
    return False


def fw_on(ui):
    from .live import firewall_on
    return system.have("ufw") and bool(firewall_on())


def is_out(rule):
    """Is this rule about what goes out? Those have a list of their own (fwmore.py)."""
    return bool(re.match(r"(?:allow|deny|reject|limit) out\b", rule))


def fw_rules(ui, out=False):
    """The rules somebody added, like "allow 443/tcp". out: those for what goes out, instead of those for what comes in."""
    ok, text = look(ui, "ufw", "show", "added", root=True)
    return [r for r in (ln[4:].strip() for ln in text.splitlines() if ln.startswith("ufw ")) if is_out(r) == out] if ok else []


def fw_off(ui):
    """The rules that are turned off."""
    return [ln.strip() for ln in (read(ui, FW_OFF) or "").splitlines() if ln.strip() and not ln.startswith("#")]


def rule_thing(rule, on=True):
    who = re.search(r"\bfrom (\S+)", rule)
    return Thing("rule", rule, title=f"This rule {in_words(rule)}", on=on, ip=who.group(1) if who and who.group(1) != "any" else None)


def fw_commands(rule):
    """(ufw command that adds a rule, ufw command that takes it away). What blocks comes before what allows."""
    route = rule.startswith("route ")
    short = rule[6:] if route else rule
    return f"ufw {'route ' if route else 'prepend ' if short.startswith(('deny', 'reject')) else ''}{short}", f"ufw {'route ' if route else ''}delete {short}"


SERVICES = {"website": ("80,443", "tcp"), "websites": ("80,443", "tcp"), "web": ("80,443", "tcp"), "http": ("80", "tcp"), "https": ("443", "tcp"), "ssh": ("22", "tcp"),
            "dns": ("53", ""), "mail": ("25,465,587", "tcp"), "mysql": ("3306", "tcp"), "mariadb": ("3306", "tcp"), "postgres": ("5432", "tcp"), "postgresql": ("5432", "tcp"),
            "nfs": ("2049", "tcp"), "samba": ("445", "tcp"), "windows share": ("445", "tcp"), "redis": ("6379", "tcp"), "cockpit": ("9090", "tcp")}


def is_door(text):
    if text.lower() in SERVICES or re.fullmatch(r"\d+(:\d+)?(/(tcp|udp))?", text) and all(0 < int(x) < 65536 for x in re.findall(r"\d+", text)):
        return None
    return "Type a number from 1 to 65535, a range like 6000:6010, or a name like website, mail or postgres."


def in_words(rule):
    """A ufw rule in plain words."""
    w = [x for x in rule.split(" comment ")[0].split() if x not in ("in", "log", "proto", "tcp", "udp") or x in ("tcp", "udp")]
    verb = {"allow": "lets in", "limit": "lets in, but not too often", "deny": "blocks", "reject": "blocks"}.get(w[0], w[0])
    if "from" not in w and "to" not in w:
        return f"{verb} everybody on port {' '.join(w[1:])}"
    who = w[w.index("from") + 1] if "from" in w else "any"
    port = f" on port {w[w.index('port') + 1]}" if "port" in w else ""
    return f"{verb} {'everybody' if who == 'any' else who}{port}"


@action("fw.show")
def fw_show(ui, target=None):
    if not firewall(ui, False):
        ui.say("There's no firewall on this server yet. Type: turn on the firewall", bad=True)
        return
    ok, out = look(ui, "ufw", "status", "verbose", root=True)
    if not ok:
        ui.fail("Couldn't ask the firewall", out)
        return
    on, rules, off = "Status: active" in out, fw_rules(ui), fw_off(ui)
    goes_out = len(fw_rules(ui, out=True))
    m = re.search(r"Default: (\w+) \(incoming\)", out)
    rest = "blocked" if not m or m.group(1) in ("deny", "reject") else "let in"
    names = {p: n for n, (ps, _) in SERVICES.items() for p in ps.split(",")}
    rows = [("  " + in_words(r) + ("   (turned off)" if r in off else ""), names.get((re.search(r"\b(\d+)", r.split(" from ")[0] if " port " not in r else r.split(" port ")[1]) or re.match(r"()", "")).group(1), ""),
             (re.search(r"comment '(.*)'", r) or re.match(r"()", "")).group(1)) for r in rules + off]
    text = f"The firewall is {'on' if on else 'off, so everything is let in'}.\n\n"
    text += (f"{'It' if on else 'When it is on, it'}\n" + table(rows, of=[rule_thing(r, r not in off) for r in rules + off]) + "\n" if rows else "There are no rules yet.\n")
    limited = "deny (outgoing)" in out or "reject (outgoing)" in out
    ui.page("Firewall", text + f"\nEverything else that comes in is {rest}. " + ("Only some things may go out: what may go out" if limited else "What this server sends out itself is let through" + (f", except {system.many(goes_out, 'rule')}: what may go out" if goes_out else ".")),
            status=[("The firewall is on" if on else "The firewall is off", "ok" if on else "warn")])


def note_off(ui):
    return [] if fw_on(ui) else ["The firewall is off now. This counts as soon as you turn it on."]


@action("fw.open")
@guided("Open a port", "Port", "For whom")
def fw_open(ui, w, target=None, **said):
    words = getattr(ui, "typed", "").lower()
    guess = said.get("port") or target or next((n for n in SERVICES if re.search(rf"\b{n}\b", words)), None)
    firewall(ui)
    text = w.ask("Port", "Which port? A number, or a name like website or mail:", given=guess, check=is_door).lower()
    port, kind = SERVICES.get(text) or (text.split("/")[0], text.split("/")[1] if "/" in text else "tcp")
    source = said.get("ip")
    if not source:
        source = w.pick("For whom", [("any", "Everybody"), ("one", "Only one address or network")])
        if source == "one":
            source = w.ask("Address", "Which address or network? Like 10.0.0.5 or 10.0.0.0/24:", system.client_ip() or "", check=is_address)
    else:
        source = w.ask("Address", "Which address or network?", given=source, check=is_address)
    rule = f"allow {port}{'/' + kind if kind else ''}" if source == "any" else f"allow from {source} to any port {port}{' proto ' + kind if kind else ''}"
    if rule in fw_rules(ui):
        ui.say(f"Port {port} is open {'for ' + source if source != 'any' else 'for everybody'} already." + (" But the firewall is off." if not fw_on(ui) else ""))
        return
    who = "everybody" if source == "any" else source
    carry_out(ui, f"Open port {port} for {who}?", [Run(f"ufw {rule}", undo=f"ufw delete {rule}")], f"The firewall lets {who} in on port {port}.", note_off(ui))


@action("fw.close")
@guided("Close a port", "Port")
def fw_close(ui, w, target=None, **said):
    firewall(ui)
    rules = [r for r in fw_rules(ui) if r.startswith(("allow", "limit")) and re.search(r"\d", r)]
    doors = list(dict.fromkeys(x for r in rules for x in [(re.search(r"port (\S+)", r) or re.match(r"\w+ (?:in )?(\S+)", r)).group(1).split("/")[0]] if re.match(r"\d", x)))
    given = said.get("port") or target
    if given or not doors:
        port = w.ask("Port", "Close which port?", given=given, check=is_door).lower()
        port = SERVICES.get(port, (port.split("/")[0], ""))[0]
    else:
        port = w.pick("Port", doors)
    hits = [r for r in rules if re.search(rf"(^\w+ (in )?|port ){re.escape(port)}(/|\s|$)", r)]
    from .network import listening
    docker = any(p == int(port) and prog == "docker-proxy" for p, _, prog, _, _ in listening(ui)) if port.isdigit() else False
    note = [f"Careful: a container uses port {port}, and Docker opens its ports past the firewall. To really close it, remove the app and start it only for this server."] if docker else []
    if hits:
        carry_out(ui, f"Close port {port}?", [Run(f"ufw delete {r}", undo=f"ufw {r}") for r in hits], f"The firewall doesn't let anybody in on port {port} any more.", note + note_off(ui))
    else:
        rule = f"deny {port}"
        carry_out(ui, f"Block port {port}?", [Run(f"ufw prepend {rule}", undo=f"ufw delete {rule}")], f"Port {port} is blocked.",
                  note + ["No rule opened this port, so it is closed already when the firewall is on. This makes it certain."] + note_off(ui))


def mine(ui, address):
    """Is this the address (or network) that this person is connected from?"""
    import ipaddress
    here = system.client_ip()
    try:
        return bool(here) and ipaddress.ip_address(here) in ipaddress.ip_network(address, strict=False)
    except ValueError:
        return False


@action("fw.block")
@guided("Block an address", "Which address")
def fw_block(ui, w, target=None, **said):
    firewall(ui)
    ip = w.ask("Which address", "Block which address or network?", given=said.get("ip") or target,
               check=lambda t: is_address(t) or ("That's your own address. You would lock yourself out." if mine(ui, t) else None))
    rule = f"deny from {ip}"
    if rule in fw_rules(ui):
        ui.say(f"{ip} is blocked already." + ("" if fw_on(ui) else " But the firewall is off."))
        return
    carry_out(ui, f"Block {ip}?", [Run(f"ufw prepend {rule}", undo=f"ufw delete {rule}")], f"{ip} is blocked.", [f"{ip} can't reach anything on this server any more."] + note_off(ui))


@action("fw.allow")
@guided("Always allow an address", "Which address")
def fw_allow(ui, w, target=None, **said):
    firewall(ui)
    ip = w.ask("Which address", "Allow which address or network?", given=said.get("ip") or target, check=is_address)
    rule = f"allow from {ip}"
    if rule in fw_rules(ui):
        ui.say(f"{ip} is allowed already.")
        return
    carry_out(ui, f"Always let {ip} in?", [Run(f"ufw prepend {rule}", undo=f"ufw delete {rule}")], f"{ip} may reach every port now.", ["This comes before all other rules, so use it for addresses that you trust."] + note_off(ui))


@action("fw.delete")
@guided("Delete a rule", "Which rule")
def fw_delete(ui, w, target=None, **said):
    firewall(ui)
    rules, ip = fw_rules(ui), said.get("ip") or target
    if said.get("rule"):
        rules, ip = [said["rule"]], None
    if ip:
        hits = [r for r in rules if re.search(rf"\bfrom {re.escape(ip)}(\s|$)", r)]
        if not hits and system.have("fail2ban-client") and any(ip in ips for ips in banned(ui).values()):
            ACTIONS["ban.free"](ui, ip)
            return
        if not hits:
            ui.say(f"There's no rule for {ip}.")
            return
        rules = hits
    rule = w.pick("Which rule", list(zip(rules, lines_of([(in_words(r), r) for r in rules]))), given=rules[0] if (ip or said.get("rule")) and len(rules) == 1 else None, empty="There are no rules yet.")
    add, drop = fw_commands(rule)
    plan = [off_file(ui, drop=rule)] if rule in fw_off(ui) else [Run(drop, undo=add)]
    carry_out(ui, "Delete this rule?", plan, f"The rule is gone: {in_words(rule)}.", [f"This rule {in_words(rule)}."] + note_off(ui))


def off_file(ui, add=None, drop=None):
    rules = [r for r in fw_off(ui) if r not in (add, drop)] + ([add] if add else [])
    return Put(FW_OFF, "# Written by j++: firewall rules that are turned off.\n" + "".join(r + "\n" for r in rules), "644")


def which_rule(ui, w, given=None, off=True):
    firewall(ui)
    rules, gone = fw_rules(ui), fw_off(ui) if off else []
    every = rules + [r for r in gone if r not in rules]
    if given and given not in every:
        ui.say("That rule isn't there any more.", bad=True)
        raise Stop
    return w.pick("Which rule", list(zip(every, lines_of([(in_words(r), "turned off" if r in gone else "") for r in every]))), given=given, empty="There are no rules yet.")


@action("fw.words")
@guided("What a rule does", "Which rule")
def fw_words(ui, w, target=None, **said):
    rule = which_rule(ui, w, said.get("rule") or target)
    from .network import KNOWN, listening
    ports = [int(x) for x in re.findall(r"\d+", (re.search(r"port (\S+)", rule) or re.match(r"\w+ (?:in )?([\d,:]+)?", rule)).group(1) or "")]
    on, off = fw_on(ui), rule in fw_off(ui)
    using = {r[0]: r[2] for r in listening(ui) if r[0] in ports}
    rows = [("What it does", f"It {in_words(rule)}"), ("Counts now", "no, the rule is turned off" if off else "yes" if on else "no, the firewall is off")]
    rows += [(f"Port {p}", KNOWN.get(p, "no usual use") + (f". {using[p]} listens on it now" if p in using else ". Nothing listens on it now")) for p in ports[:8]]
    ui.page("What this rule does", table(rows) + f"\n\nThe real command:\n    sudo ufw {rule}", things=rule_thing(rule, not off))


@action("fw.pause")
@guided("Turn a rule on or off", "Which rule")
def fw_pause(ui, w, target=None, **said):
    rule = which_rule(ui, w, said.get("rule") or target)
    add, drop = fw_commands(rule)
    if rule in fw_off(ui):
        carry_out(ui, "Turn this rule on again?", [Run(add, undo=drop), off_file(ui, drop=rule)], f"The rule counts again: it {in_words(rule)}.", [f"This rule {in_words(rule)}."] + note_off(ui))
        return
    others = [r for r in fw_rules(ui) if r != rule]
    from .guard import ufw_allows_ssh
    ssh = system.ssh_ports()
    if system.client_ip() and fw_on(ui) and ufw_allows_ssh(["ufw " + rule], ssh) and not ufw_allows_ssh(["ufw " + r for r in others], ssh):
        ui.say("This rule lets you in. Without it you would lock yourself out.", bad=True)
        return
    carry_out(ui, "Turn this rule off?", [Run(drop, undo=add), off_file(ui, add=rule)], f"The rule doesn't count any more: it {in_words(rule)}.", [f"This rule {in_words(rule)}.", "It stays in the list, so you can turn it on again."] + note_off(ui))


@action("fw.edit")
@guided("Change a rule", "Which rule", "What it does", "Port", "For whom")
def fw_edit(ui, w, target=None, **said):
    rule = which_rule(ui, w, said.get("rule") or target)
    m = re.fullmatch(r"(allow|deny|reject|limit)(?: from (\S+)(?: to any)?(?: port (\S+))?(?: proto (tcp|udp))?| ([\d:,]+)(?:/(tcp|udp))?)", rule.split(" comment ")[0].strip())
    if not m:
        ui.say("This rule is too special to change here. Delete it, and make a new one: open a port", bad=True)
        return
    verb, source, door, kind = m.group(1), m.group(2) or "any", m.group(3) or m.group(5) or "", m.group(4) or m.group(6) or ""
    what = w.pick("What it does", sorted([("allow", "Lets in"), ("limit", "Lets in, but not too often"), ("deny", "Blocks")], key=lambda o: o[0] != verb.replace("reject", "deny")), hint=f"Now it {in_words(rule)}")
    port = w.ask("Port", "Which port? A number or a name (- for every port):", door or "-", check=lambda t: None if t == "-" else is_door(t) if "," not in t else None).lower()
    who = w.ask("For whom", "For which address? (everybody, or like 10.0.0.5)", "everybody" if source == "any" else source, check=lambda t: None if t.lower() in ("everybody", "any") else is_address(t))
    who = "any" if who.lower() in ("everybody", "any") else who
    if port in SERVICES:
        port, kind = SERVICES[port]
    elif "/" in port:
        port, kind = port.split("/")
    elif port != door:
        kind = "tcp"
    if port == "-" and who == "any":
        ui.say("That would be a rule for everybody and every port. To let everything in, turn the firewall off instead.", bad=True)
        return
    if what == "deny" and mine(ui, who):
        ui.say("That's your own address. You would lock yourself out.", bad=True)
        return
    new = f"{what} from {who}" + (f" to any port {port}{' proto ' + kind if kind else ''}" if port != "-" else "") if who != "any" else f"{what} {port}{'/' + kind if kind else ''}"
    if new == rule or new in fw_rules(ui):
        ui.say("That's how it is already." if new == rule else "There's a rule like that already.")
        return
    (add, drop), (old, gone) = fw_commands(new), fw_commands(rule)
    if rule in fw_off(ui):
        carry_out(ui, "Change this rule?", [Put(FW_OFF, (read(ui, FW_OFF) or "").replace(rule + "\n", new + "\n"), "644")], f"The rule is changed. It {in_words(new)}, as soon as you turn it on.", [f"Now: it {in_words(rule)}.", f"After: it {in_words(new)}."])
        return
    from .guard import ufw_allows_ssh
    left, ssh = ["ufw " + r for r in fw_rules(ui) if r != rule] + ["ufw " + new], system.ssh_ports()
    if system.client_ip() and fw_on(ui) and ufw_allows_ssh(["ufw " + rule], ssh) and not ufw_allows_ssh(left, ssh):
        ui.say("This rule lets you in. Changed like that, it would lock you out.", bad=True)
        return
    carry_out(ui, "Change this rule?", [Run(add, undo=drop), Run(gone, undo=old)], f"The rule is changed. It {in_words(new)}.", [f"Now: it {in_words(rule)}.", f"After: it {in_words(new)}."] + note_off(ui))


@action("fw.toggle")
@guided("Firewall on or off", "On or off", "What stays open")
def fw_toggle(ui, w, target=None, **said):
    firewall(ui)
    on, words = fw_on(ui), getattr(ui, "typed", "").lower()
    want = False if re.search(r"\b(off|disable|stop)\b", words) and "or off" not in words else True if re.search(r"\b(on|enable|start)\b", words) and "or off" not in words else not on
    w.pick("On or off", [(want, "Turn it on" if want else "Turn it off")], given=want)
    if want == on:
        ui.say(f"The firewall is {'on' if on else 'off'} already.")
        return
    if not want:
        carry_out(ui, "Turn the firewall off?", [Run("ufw disable", undo="ufw --force enable")], "The firewall is off.", ["Then every program that listens can be reached from outside. The rules are kept."])
        return
    from .network import KNOWN, listening
    rules, plan, ssh = fw_rules(ui), [], sorted(p for p in system.ssh_ports() if system.have("sshd"))
    used = [r for r in listening(ui) if r[2] in ("sshd", "systemd") and r[0] in ssh]
    ssh = sorted({r[0] for r in used}) or ssh[:1]
    from .guard import ufw_allows_ssh
    for p in ssh:
        if not ufw_allows_ssh(["ufw " + r for r in rules], {p}):
            plan.append(Run(f"ufw allow {p}/tcp", undo=f"ufw delete allow {p}/tcp"))
    others = {(r[0], r[1]): r[2] for r in listening(ui) if r[4] and r[0] not in ssh and r[0] < 32768 and r[2] not in ("dhclient", "dhcpcd", "systemd-networkd", "systemd-network", "NetworkManager", "docker-proxy")
              and not any(re.search(rf"\b{r[0]}\b", x) for x in rules if x.startswith("allow"))}
    if others:
        text = ", ".join(f"{p} ({KNOWN.get(p, prog)})" for (p, _), prog in sorted(others.items()))
        if w.pick("What stays open", [("all", f"Also what others can reach now   {text}"), ("ssh", "Only remote login, and what I opened myself")]) == "all":
            plan += [Run(f"ufw allow {p}/{k}", undo=f"ufw delete allow {p}/{k}") for p, k in sorted(others)]
    carry_out(ui, "Turn the firewall on?", plan + [Run("ufw --force enable", undo="ufw disable")], "The firewall is on.",
              [f"Remote login (port {', '.join(map(str, ssh))}) stays open, so you can't lock yourself out." if ssh else "", "Everything that has no rule is blocked. To open more later: open a port"])


@action("fw.log")
def fw_log(ui, target=None):
    ok, out = look(ui, "journalctl", "-k", "-q", "--no-pager", "-o", "short-unix", "-n", "3000", "-g", r"UFW BLOCK", root=True, timeout=60)
    found = {}
    for ln in out.splitlines() if ok else []:
        p = dict(x.split("=", 1) for x in ln.split() if "=" in x)
        key = (p.get("SRC", "?"), p.get("DPT", "-"), p.get("PROTO", "").lower())
        n, _ = found.get(key, (0, 0))
        found[key] = (n + 1, float(ln.split()[0]) if re.match(r"[\d.]+ ", ln) else 0)
    from .network import KNOWN
    fw_rules_now = fw_rules(ui)
    rows = [(folk.day(when), ip, port, KNOWN.get(int(port), kind) if port.isdigit() else kind, str(n)) for (ip, port, kind), (n, when) in sorted(found.items(), key=lambda r: -r[1][1])[:300]]
    ui.page("Blocked by the firewall", table(rows, ["Last time", "Address", "Port", "Usually", "Times"], of=lambda r: Thing("blocked", r[1], on="deny from " + r[1] in fw_rules_now)) or ("Nothing was blocked lately." if fw_on(ui) else "The firewall is off, so it blocks nothing."))


# ---------- remote login (SSH) ----------

def ssh_settings(ui):
    """Every setting that remote login uses, as {name in small letters: [values]}."""
    ok, out = look(ui, "sh", "-c", "mkdir -p /run/sshd 2>/dev/null; PATH=$PATH:/usr/sbin; sshd -T 2>/dev/null || sshd -G", root=True)
    if not ok:
        parts = [read(ui, p) or "" for p in sorted(glob.glob("/etc/ssh/sshd_config.d/*.conf")) + ["/etc/ssh/sshd_config"]]
        out = "\n".join(ln for t in parts for ln in t.split("\nMatch")[0].splitlines() if not ln.strip().startswith("#"))
    found = {}
    for ln in out.splitlines():
        name, _, value = ln.strip().partition(" ")
        if name:
            found.setdefault(name.lower(), []).append(value.strip())
    return found


def setting(ui, name, default=""):
    return ssh_settings(ui).get(name, [default])[0]


def need_ssh(ui):
    if not system.have("sshd") and not system.installed("openssh-server"):
        if not need(ui, "openssh-server", "This lets people log in to this server from elsewhere.", "sshd"):
            raise Stop


def ssh_again(verb):
    """Restart or reload remote login. systemd refuses a service that starts 5 times in 10 seconds, and then
    nobody can log in any more. So its count is set back first."""
    unit = system.ssh_service()
    if "reload" in verb and system.is_active("ssh.socket") == "active":     # systemd holds the port: after a reload sshd can't find it any more, and stops
        verb = "try-restart"
    cmd = f"systemctl {verb} {unit}"
    return f"systemctl reset-failed {unit}.service ssh.socket 2>/dev/null; {cmd}", cmd


def answers(ports):
    """The last step: is remote login really there? If not, everything goes back."""
    test = " && ".join(f"ss -Hltn 'sport = :{p}' | grep -q ." for p in ports)
    return Run(f"for i in 1 2 3 4 5 6; do {{ {test}; }} && exit 0; sleep 1; done; echo 'Remote login did not come back.'; exit 1",
               show=f"ss -ltn 'sport = :{ports[0]}'" + (" (and the other ports)" if ports[1:] else ""))


def ssh_change(ui, title, changes, done, lines=(), first=(), after=(), check=True, extra=()):
    """Change remote login: a small file of j++'s own that comes first, tested before it is used."""
    text = read(ui, SSH) or "# Written by j++: settings for remote login. They come before the ones in sshd_config.\n"
    for name, values in changes.items():
        text = re.sub(rf"(?im)^{name}\s.*\n?", "", text).rstrip("\n") + "\n" + "".join(f"{name} {v}\n" for v in ([values] if isinstance(values, str) else values or []))
    plan = list(first)
    main = read(ui, "/etc/ssh/sshd_config") or ""
    if not re.search(r"(?im)^\s*include\s+\S*sshd_config\.d/\*\.conf", main):
        plan.append(Put("/etc/ssh/sshd_config", "Include /etc/ssh/sshd_config.d/*.conf\n\n" + main))
    plan += [*extra, Put(SSH, text, "644"), Run("mkdir -p /run/sshd && sshd -t", show="sshd -t")]
    if check:
        plan += [Run(f"sshd -T | grep -qixF -- {q(f'{n} {v}')} || {{ echo 'Another settings file says something else about {n}.'; exit 1; }}", show=f"sshd -T | grep {n}")
                 for n, vs in changes.items() for v in ([vs] if isinstance(vs, str) else vs or [])]
    reload, short = ssh_again("try-reload-or-restart")
    return carry_out(ui, title, plan + [Run(reload, undo=reload, show=short)] + list(after), done, lines)


def with_key(ui):
    """The admins who have a login key."""
    return [n for n in sorted(system.admins() | {"root"}) if n in {u.pw_name for u in pwd.getpwall()} and folk.keys_of(ui, n)]


@action("sec.ssh")
def ssh_status(ui, target=None):
    if not system.have("sshd") and not system.installed("openssh-server"):
        ui.say("Remote login (SSH) isn't installed here.")
        return
    s = ssh_settings(ui)

    def one(name, default=""):
        return s.get(name, [default])[0]
    password, root = one("passwordauthentication", "yes") == "yes", one("permitrootlogin", "prohibit-password")
    who = s.get("allowusers", []) + [f"group {g}" for g in s.get("allowgroups", [])]
    unit = system.ssh_service()
    running = "active" in (system.is_active(unit), system.is_active("ssh.socket"))
    rows = [("Remote login", "on" if running else "off", ""),
            ("Port", ", ".join(s.get("port", ["22"])), ""),
            ("Login with a password", "yes" if password else "no", "Only login keys is safer. Type: turn off password login" if password else ""),
            ("Login with a key", one("pubkeyauthentication", "yes"), ""),
            ("Login as root", {"no": "no", "yes": "yes, also with a password"}.get(root, "only with a key"), "Type: turn off root login" if root == "yes" else ""),
            ("Who may log in", ", ".join(who) or "everybody with an account", ""),
            ("Wrong passwords blocked", "yes" if system.is_active("fail2ban") == "active" else "no", "" if system.is_active("fail2ban") == "active" or not password else "Type: protect against break-ins")]
    ui.page("Remote login (SSH)", table(rows), things=Thing("ssh", unit, title="Remote login (SSH)", password=password, root=root != "no"), status=[("Remote login is on" if running else "Remote login is off", "ok" if running else "bad")])


@action("ssh.password")
@guided("Password login on or off", "On or off")
def ssh_password(ui, w, target=None, **said):
    need_ssh(ui)
    on, words = setting(ui, "passwordauthentication", "yes") == "yes", getattr(ui, "typed", "").lower()
    want = False if re.search(r"\b(off|disable|no)\b", words) and "or off" not in words else True if re.search(r"\b(on|enable)\b", words) and "or off" not in words else not on
    w.pick("On or off", [(want, "Turn it on" if want else "Turn it off   (only login keys)")], given=want)
    if want == on:
        ui.say(f"Login with a password is {'on' if on else 'off'} already.")
        return
    if want:
        ssh_change(ui, "Let people log in with a password?", {"PasswordAuthentication": "yes"}, "People can log in with a password again.",
                   ["On the internet, strangers will try passwords all day. Then also type: protect against break-ins"])
        return
    keys = with_key(ui)
    if not [k for k in keys if k != "root" or setting(ui, "permitrootlogin") != "no"]:
        ui.say("No admin has a login key yet, so nobody could get back in. First type: add a login key", bad=True)
        return
    without = [p[0] for p in folk.people() if not folk.keys_of(ui, p[0]) and folk.password_state(folk.shadow(ui).get(p[0])) == "set"]
    lines = [f"Admins with a key: {', '.join(keys)}.", "Keep this window open, and test the login in a second window."]
    if without:
        lines.insert(1, f"No key yet, so these can't log in from elsewhere any more: {', '.join(without)}.")
    ssh_change(ui, "Only let people in with a login key?", {"PasswordAuthentication": "no", "KbdInteractiveAuthentication": "no"}, "Only login keys work now.", lines)


@action("ssh.root")
@guided("Login as root", "How")
def ssh_root(ui, w, target=None, **said):
    need_ssh(ui)
    now, words = setting(ui, "permitrootlogin", "prohibit-password").replace("without-password", "prohibit-password"), getattr(ui, "typed", "").lower()
    options = {"no": "Nobody logs in as root   (safest)", "prohibit-password": "Only with a login key", "yes": "Also with a password"}
    how = w.pick("How", [(k, t + ("   (now)" if k == now else "")) for k, t in options.items()], given="no" if re.search(r"\b(off|disable)\b", words) and "or off" not in words else None)
    if how == now:
        ui.say(f"That's how it is already: {options[now].split('   ')[0].lower()}.")
        return
    if how == "no" and not (system.admins() - {"root"}):
        ui.say("There's no other admin yet, so nobody could manage this server from elsewhere. First type: add a person", bad=True)
        return
    ssh_change(ui, "Change login as root?", {"PermitRootLogin": how}, f"Login as root: {options[how].split('   ')[0].lower()}.",
               [f"Admins log in with their own name, and use sudo: {', '.join(sorted(system.admins() - {'root'}))}."] if how == "no" else [])


@action("ssh.who")
@guided("Who may log in from elsewhere", "Who", "Names")
def ssh_who(ui, w, target=None, **said):
    need_ssh(ui)
    s, me = ssh_settings(ui), os.environ.get("SUDO_USER") or system.me()
    kind = w.pick("Who", [("all", "Everybody with an account"), ("users", "Only some people"), ("groups", "Only people in some groups")], given="users" if said.get("person") else None)
    if kind == "all":
        ssh_change(ui, "Let everybody with an account log in?", {"AllowUsers": None, "AllowGroups": None}, "Everybody with an account may log in from elsewhere.", check=False)
        return
    known = {p[0] for p in folk.people()} | {"root"} if kind == "users" else set(folk.groups())
    old = " ".join(s.get("allowusers" if kind == "users" else "allowgroups", [])) or (f"{said['person']} {me}" if said.get("person") and said["person"] != me else said.get("person") or (me if kind == "users" else "sudo"))

    def check(t):
        names = re.split(r"[\s,]+", t)
        wrong = [n for n in names if n not in known and not is_person(n) is None or n not in known]
        if wrong:
            return f"There's no {'person' if kind == 'users' else 'group'} called {wrong[0]}."
        inside = set(names) if kind == "users" else {u for u in system.admins() | {me} if set(folk.groups_of(u)) & set(names)}
        if me not in inside and system.client_ip():
            return f"You are {me}, and you would lock yourself out. Add yourself too."
        return None if inside & (system.admins() | {"root"}) else "No admin would be left. Add an admin too."
    names = re.split(r"[\s,]+", w.ask("Names", "Which " + ("people" if kind == "users" else "groups") + "? With a space between them:", old, check=check))
    ssh_change(ui, "Limit who may log in?", {"AllowUsers": names if kind == "users" else None, "AllowGroups": names if kind == "groups" else None},
               f"Only {' and '.join(names)} may log in from elsewhere.", ["Everybody else is refused, also with the right password.", "Keep this window open, and test the login in a second window."], check=False)


@action("ssh.port")
@guided("Change the port of remote login", "New port")
def ssh_port(ui, w, target=None, **said):
    need_ssh(ui)
    ports = ssh_settings(ui).get("port", ["22"])
    if len(ports) > 1 and not (said.get("port") or target):
        keep = w.pick("Which port stays", [(p, f"Only port {p}") for p in ports] + [("", "Keep both")])
        if keep:
            finish(ui, keep, [p for p in ports if p != keep])
        return
    from .network import listening
    busy = {str(r[0]) for r in listening(ui)}
    new = w.ask("New port", f"New port (it is {', '.join(ports)} now):", given=said.get("port") or target,
                check=lambda t: is_port(t) or ("That's the port already." if t in ports else f"Another program uses port {t}." if t in busy else None))
    first = [Run(f"ufw allow {new}/tcp", undo=f"ufw delete allow {new}/tcp")] if system.have("ufw") else []
    ip = (system.run(["hostname", "-I"])[1].split() or ["SERVER"])[0]
    if not ports_plan(ui, "Change the port of remote login?", ports + [new], f"Remote login works on port {' and '.join(ports + [new])} now.",
                      [f"First both ports work: {', '.join(ports)} and {new}. Then you test the new one, and only then the old one goes."], first):
        return
    i = ui.choose("Test the new port now", ["It works: turn the old port off", "Keep both for now", "It doesn't work: take it back"],
                  hint=f"In PuTTY, open a second window with port {new}. Or: ssh -p {new} {system.me()}@{ip}")
    if i == 0:
        finish(ui, new, ports)
    elif i == 2:
        n, last = history.last_undoable()
        undo_entry(ui, n, last)


def ports_plan(ui, title, ports, done, lines, first=(), after=()):
    main = read(ui, "/etc/ssh/sshd_config") or ""
    extra = []
    if re.search(r"(?im)^\s*port\s+\d+", main):
        extra.append(Put("/etc/ssh/sshd_config", re.sub(r"(?im)^(\s*port\s+\d+)", r"#\1   # j++: see sshd_config.d/00-jpp.conf", main)))
    if system.is_active("ssh.socket") == "active":            # here systemd itself listens on the port
        cmd = "systemctl daemon-reload; systemctl reset-failed ssh.service ssh.socket 2>/dev/null; systemctl restart ssh.socket"
        after = [*after, Run(cmd, undo=cmd, show="systemctl daemon-reload; systemctl restart ssh.socket")]
    if "active" in (system.is_active("ssh.socket"), system.is_active(system.ssh_service())):
        after = [*after, answers(ports)]
    return ssh_change(ui, title, {"Port": ports}, done, lines, first, after, extra=extra)


def finish(ui, new, old):
    close = [Run(f"ufw delete allow {p}/tcp", undo=f"ufw allow {p}/tcp") for p in old if f"allow {p}/tcp" in fw_rules(ui)] if system.have("ufw") else []
    if system.client_ip() and os.environ.get("SSH_CONNECTION", "").split()[-1] in old:
        note = ["This window stays connected. For the next login, use the new port."]
    else:
        note = []
    ports_plan(ui, f"Turn port {', '.join(old)} off for remote login?", [new], f"Remote login only works on port {new} now.", note, after=[])
    if close and not ui.msg_bad:
        for c in close:
            ui.capture(c.argv, root=True)


@action("ssh.idle")
@guided("Log out people who do nothing", "After how long")
def ssh_idle(ui, w, target=None, **said):
    file = "/etc/profile.d/jpp-idle.sh"
    old = re.search(r"TMOUT=(\d+)", read(ui, file) or "")
    minutes = w.pick("After how long", [(m, f"After {m} minutes") for m in ("10", "15", "30", "60")] + [("0", "Never")], hint=f"Now: {int(old.group(1)) // 60} minutes" if old else "Now: never")
    if minutes == "0":
        if not old:
            ui.say("Nobody is logged out by itself now.")
            return
        carry_out(ui, "Don't log people out by themselves?", [Put(file, "# Switched off by j++.\n", "644")], "Nobody is logged out by itself any more. It counts for new logins.")
        return
    text = f"# Written by j++: log out who does nothing for {minutes} minutes.\nif [ -z \"${{TMOUT:-}}\" ]; then TMOUT={int(minutes) * 60}; readonly TMOUT; export TMOUT; fi\n"
    carry_out(ui, f"Log out who does nothing for {minutes} minutes?", [Put(file, text, "644")], f"From the next login on, {minutes} minutes without typing ends the login.",
              ["It counts at an empty prompt and in j++. A program that is running is never stopped."])


@action("ssh.restart")
def ssh_restart(ui, target=None):
    need_ssh(ui)
    again, short = ssh_again("restart")
    carry_out(ui, "Restart remote login", [Run("mkdir -p /run/sshd && sshd -t", show="sshd -t"), Run(again, show=short)], "Remote login is restarted. You stayed connected.", ask=False)


@action("ssh.finger")
def ssh_finger(ui, target=None):
    rows = []
    for f in sorted(glob.glob("/etc/ssh/ssh_host_*_key.pub")):
        code, out = system.run(["ssh-keygen", "-lf", f], plain=True)
        p = out.split()
        if code == 0 and len(p) > 2:
            rows.append((p[-1].strip("()"), p[1]))
    ui.page("Fingerprints of this server", table(rows) + "\n\nThe first time you connect, PuTTY or ssh shows one of these. If it is the same, you really are at this server." if rows else "I found no fingerprints.")


# ---------- who logged in ----------

def since(ui):
    """today or yesterday, when that was said: (from, to, word)."""
    words, midnight = getattr(ui, "typed", "").lower(), time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    if "yesterday" in words:
        return midnight - 86400, midnight, " yesterday"
    if "today" in words:
        return midnight, midnight + 90000, " today"
    if "last night" in words:
        return midnight - 6 * 3600, midnight + 8 * 3600, " last night"
    return 0, time.time() + 60, ""


def login_line(name, ip, *words):
    return Thing("login", name, title=f"{name} from {ip}", ip=ip if re.fullmatch(r"[\da-fA-F.:]+", ip) and ip != "here" else None, line="  ".join(x for x in words if x))


def folded(rows):
    """[(seconds, who, ...)], newest first: the same thing many times in a row becomes one line."""
    out = []
    for t, *rest in rows:
        if out and out[-1][1] == rest:
            out[-1][2] += 1
        else:
            out.append([t, rest, 1])
    return [(folk.day(t), *rest, f"{n} times" if n > 1 else "") for t, rest, n in out]


@action("sec.last")
def last(ui, target=None):
    a, b, word = since(ui)
    rows = folded([r for r in folk.logins(ui) if a <= r[0] < b])
    if not rows and not word:
        ui.page("Last login of everybody", table([(n, folk.day(t)) for n, t in sorted(folk.last_logins(ui).items(), key=lambda r: -r[1])], ["Person", "Last login"]) or ui.unseen("Nobody has logged in yet."))
        return
    ui.page(f"Logins{word}", table(rows, ["When", "Person", "From", "With", ""], of=lambda r: login_line(r[1], r[2], *r)) or ui.unseen(f"Nobody logged in{word}."))


@action("sec.person")
@guided("Logins of one person", "Who")
def person(ui, w, target=None, **said):
    name = folk.who(ui, w, said.get("person") or target)
    rows = folded([(t, ip, how) for t, _, ip, how in folk.logins(ui, name, 5000)])
    if rows:
        ui.page(f"Logins of {name}", table(rows, ["When", "From", "With", ""], of=lambda r: login_line(name, r[1], r[0], name, *r[1:])))
    else:
        ui.say(f"Last login of {name}: {folk.day(folk.last_logins(ui).get(name, 0))}.")


@action("sec.address")
@guided("Logins from an address", "Address")
def from_address(ui, w, target=None, **said):
    ip = w.ask("Address", "Which address?", system.client_ip() or "", given=said.get("ip") or target, check=is_address)
    good = [(t, name, "logged in", how) for t, name, where, how in folk.logins(ui, None, 5000) if where == ip]
    bad = [(t, name, "didn't get in", how) for t, name, where, how in failed_logins(ui) if where == ip]
    rows = folded(sorted(good + bad, key=lambda r: -r[0]))
    if rows:
        ui.page(f"Logins from {ip}", table(rows[:1000], ["When", "Name", "", "", ""], of=lambda r: login_line(r[1], ip, *r)), status=[(f"{len(good)} worked, {len(bad)} failed", "warn" if len(bad) > len(good) else "ok")])
    else:
        ui.nothing(f"Nobody logged in or tried to from {ip}, as far as the logs go back.")


def failed_logins(ui, most=5000, days=30):
    """[(seconds, name, address, how)] of logins that didn't work, newest first."""
    ok, out = look(ui, "journalctl", "-q", "--no-pager", "-o", "short-unix", "-n", str(most), f"--since=-{days}day", "-t", "sshd", "-t", "sshd-session", "-t", "login", "-t", "sudo", "-t", "su", "-g",
                   r"Failed (password|publickey|keyboard-interactive)|Invalid user|closed by authenticating user|FAILED LOGIN|incorrect password attempt|FAILED SU", root=True, timeout=60)
    rows, seen = [], set()
    for ln in out.splitlines() if ok else []:
        when = float(ln.split()[0]) if re.match(r"[\d.]+ ", ln) else 0
        run = (re.search(r"\[(\d+)\]", ln) or re.match(r"()", "")).group(1)
        m = re.search(r"Failed (\S+) for (?:invalid user )?(\S*) from (\S+)", ln)
        if m:
            seen.add((run, m.group(2)))
            rows.append((when, m.group(2) or "(empty)", m.group(3), "wrong password" if m.group(1) != "publickey" else "wrong key"))
            continue
        m = re.search(r"Invalid user (\S*) from (\S+)", ln)
        if m:
            rows.append((when, m.group(1) or "(empty)", m.group(2), "no such person", run))
            continue
        m = re.search(r"closed by authenticating user (\S+) (\S+) port", ln)
        if m:
            rows.append((when, m.group(1), m.group(2), "gave up", run))
            continue
        m = re.search(r"FAILED LOGIN \(\d+\) on '(\S+)' (?:from '\S+' )?FOR '([^']*)'", ln)
        if m:
            rows.append((when, m.group(2), "here", "wrong password"))
            continue
        m = re.search(r"sudo\S*:\s+(\S+) : (\d+) incorrect password", ln)
        if m:
            rows.append((when, m.group(1), "here", "wrong password for sudo"))
    return sorted((r[:4] for r in rows if len(r) == 4 or (r[4], r[1]) not in seen), reverse=True)


@action("sec.failed")
def failed(ui, target=None):
    a, b, word = since(ui)
    rows = folded([r for r in failed_logins(ui) if a <= r[0] < b])
    ui.page(f"Failed logins{word or ' (newest first)'}", table(rows[:1000], ["When", "Name", "From", "What", ""], of=lambda r: login_line(r[1], r[2], *r)) or ui.unseen(f"No failed logins{word}."))


@action("sec.attackers")
def attackers(ui, target=None):
    count, names, last_ = collections.Counter(), {}, {}
    for t, n, ip, _ in failed_logins(ui):
        if ip != "here":
            count[ip] += 1
            names.setdefault(ip, collections.Counter())[n] += 1
            last_[ip] = max(last_.get(ip, 0), t)
    if not count:
        ui.nothing("Nobody tried to break in during the last 30 days.")
        return
    blocked = {ip for ips in banned(ui).values() for ip in ips} if system.have("fail2ban-client") else set()
    rules = " ".join(fw_rules(ui)) if system.have("ufw") else ""
    top = count.most_common(300)
    rows = [(ip, system.many(n, "time"), folk.day(last_[ip]), "blocked" if ip in blocked or f"deny from {ip}" in rules else "", " ".join(x for x, _ in names[ip].most_common(4))) for ip, n in top]
    i = ui.choose("Who tries to break in", lines_of(rows), things=[Thing("banned" if r[0] in blocked else "blocked", r[0], on=bool(r[3])) for r in rows], status=[(f"{sum(count.values())} tries from {system.many(len(count), 'address')}", "warn")])
    if i is not None:
        ip = top[i][0]
        menu(ui, ip, [("Block this address", lambda: ACTIONS["fw.block"](ui, ip)), ("Block break-ins by themselves", lambda: ACTIONS["ban.install"](ui))])


# ---------- break-in protection (fail2ban) ----------

def ban_ready(ui):
    if not system.have("fail2ban-client"):
        ui.say("Break-in protection isn't installed yet. Type: protect against break-ins")
        raise Stop
    if system.is_active("fail2ban") != "active":
        ui.say("Break-in protection is installed but not running. Type: start fail2ban", bad=True)
        raise Stop


def banned(ui):
    """{what is protected: [blocked addresses]}"""
    ok, out = look(ui, "fail2ban-client", "status", root=True)
    jails = re.search(r"Jail list:\s*(.*)", out)
    found = {}
    for j in re.split(r"[,\s]+", jails.group(1).strip()) if ok and jails and jails.group(1).strip() else []:
        ok, text = look(ui, "fail2ban-client", "status", j, root=True)
        m = re.search(r"Banned IP list:\s*(.*)", text)
        found[j] = m.group(1).split() if ok and m else []
    return found


def ban_settings(ui):
    text = read(ui, BAN) or ""
    return {k: (re.search(rf"(?m)^{k}\s*=\s*(.*)$", text) or re.match(r"()", "")).group(1) for k in ("maxretry", "bantime", "ignoreip")}


def ban_text(tries, minutes, trust):
    ports = ",".join(str(p) for p in sorted(system.ssh_ports()))
    return (f"# Written by j++.\n[DEFAULT]\nmaxretry = {tries}\nfindtime = 10m\nbantime = {minutes}m\nbantime.increment = true\nbantime.maxtime = 1w\n"
            f"ignoreip = {trust}\n\n[sshd]\nenabled = true\nbackend = systemd\nport = {ports}\n")


BAN_RELOAD = "systemctl restart fail2ban"

# Every block of fail2ban follows the usual time of its list, so longer ones are lists of their own. Nothing gets in them by itself.
LONGER = "/etc/fail2ban/jail.d/jpp-longer.local"
LONG = {"jpp-day": ("1d", "One day"), "jpp-week": ("1w", "One week"), "jpp-month": ("30d", "30 days")}
LONG_TEXT = "# Written by j++: addresses that somebody blocked for longer.\n" + "".join(
    f"\n[{name}]\nenabled = true\nfilter =\nbackend = polling\nbantime = {time_}\nbantime.increment = false\nbanaction = %(banaction_allports)s\n" for name, (time_, _) in LONG.items())


@action("ban.install")
@guided("Block break-ins", "How many tries", "For how long", "Your own address")
def ban_install(ui, w, target=None, **said):
    if system.have("fail2ban-client") and system.is_active("fail2ban") == "active" and read(ui, BAN):
        ui.say("Break-in protection is on already. To change it, type: how strict is break-in protection")
        return
    tries_, minutes, trust = "5", "60", "127.0.0.1/8 ::1"
    tries_ = w.ask("How many tries", "Block an address after how many wrong passwords?", tries_, check=is_number(2, 50))
    minutes = w.ask("For how long", "Block it for how many minutes?", minutes, check=is_number(1, 100000))
    runs = system.is_active("fail2ban") == "active" or system.is_enabled("fail2ban") == "enabled"
    here = system.client_ip()
    if here and w.pick("Your own address", [(True, f"Never block {here}   (that's you)"), (False, "Treat it like all others")]):
        trust += f" {here}"
    if not need(ui, "fail2ban python3-systemd nftables", "fail2ban reads the login log and blocks addresses that try too many wrong passwords.", "fail2ban-client"):
        return
    carry_out(ui, "Turn on break-in protection?", [Put(BAN, ban_text(tries_, minutes, trust), "644"), Run("systemctl enable fail2ban", undo=None if runs else "systemctl disable --now fail2ban"), Run(BAN_RELOAD, undo=BAN_RELOAD),
                                                    Run("for n in 1 2 3 4 5 6 7 8; do fail2ban-client status sshd >/dev/null 2>&1 && exit 0; sleep 1; done; fail2ban-client status sshd", show="fail2ban-client status sshd")],
              f"After {tries_} wrong passwords, an address is blocked for {minutes} minutes.", ["Who tries again is blocked for longer each time, up to a week."])


@action("ban.status")
def ban_status(ui, target=None):
    ban_ready(ui)
    s, rows = ban_settings(ui), []
    for j, ips in banned(ui).items():
        ok, text = look(ui, "fail2ban-client", "status", j, root=True)
        total = re.search(r"Total banned:\s*(\d+)", text)
        wrong = re.search(r"Total failed:\s*(\d+)", text)
        if j in LONG and not ips:
            continue
        rows.append((LONG[j][1] + ", chosen by hand" if j in LONG else {"sshd": "remote login"}.get(j, j), wrong.group(1) if wrong else "-" if j in LONG else "?", str(len(ips)), total.group(1) if total else "?"))
    ui.page("Break-in protection", "It is on." + (f" After {s['maxretry']} wrong passwords, an address is blocked for {s['bantime'].replace('m', ' minutes')}." if s["maxretry"] else "") + "\n\n" +
            table(rows, ["Protects", "Wrong tries", "Blocked now", "Blocked since it started"]) + (f"\n\nNever blocked: {s['ignoreip']}" if s["ignoreip"] else ""), status=[("Break-in protection is on", "ok")])


@action("ban.list")
def ban_list(ui, target=None):
    rows = [(ip, "break-in protection" if j == "sshd" else f"blocked for longer: {LONG[j][1].lower()}" if j in LONG else j) for j, ips in (banned(ui) if system.have("fail2ban-client") else {}).items() for ip in ips]
    rows += [(r.split()[2], "a rule in the firewall") for r in (fw_rules(ui) if system.have("ufw") else []) if r.startswith("deny from")]
    if not rows:
        ui.nothing("No address is blocked right now." + ("" if system.have("fail2ban-client") else " To block break-ins by themselves, type: protect against break-ins"))
        return
    i = ui.choose("Blocked addresses", lines_of(rows), things=[Thing("blocked", ip, on=True) if how == "a rule in the firewall" else Thing("banned", ip) for ip, how in rows])
    if i is not None:
        ACTIONS["ban.free" if rows[i][1] != "a rule in the firewall" else "fw.delete"](ui, rows[i][0])


@action("ban.free")
@guided("Unblock an address", "Which address")
def ban_free(ui, w, target=None, **said):
    given = said.get("ip") or target
    if not system.have("fail2ban-client"):
        ACTIONS["fw.delete"](ui, given)
        return
    ban_ready(ui)
    where = [(ip, j) for j, ips in banned(ui).items() for ip in ips]
    if given and given not in [ip for ip, _ in where] and system.have("ufw") and any(f"from {given}" in r for r in fw_rules(ui)):
        ACTIONS["fw.delete"](ui, given)
        return
    ip = w.pick("Which address", list(dict.fromkeys(ip for ip, _ in where)), given=given, empty="No address is blocked right now.")
    jails = [j for i, j in where if i == ip]
    carry_out(ui, f"Unblock {ip}", [Run(f"fail2ban-client set {j} unbanip {ip}", undo=f"fail2ban-client set {j} banip {ip}") for j in jails], f"{ip} can try again.", ask=False)


@action("ban.why")
@guided("Why an address is blocked", "Which address")
def ban_why(ui, w, target=None, **said):
    ban_ready(ui)
    where = [(ip, j) for j, ips in banned(ui).items() for ip in ips]
    ip = w.pick("Which address", list(dict.fromkeys(i for i, _ in where)), given=said.get("ip") or target, empty="No address is blocked right now.")
    jail, s = next((j for i, j in where if i == ip), "sshd"), ban_settings(ui)
    ok, out = look(ui, "sh", "-c", f"zcat -f $(ls -tr /var/log/fail2ban.log*) 2>/dev/null | grep -F -- {q(ip)}", root=True)
    notes = [(m.group(1), {"Found": "a wrong try", "Ban": "blocked", "Unban": "let go again", "Restore Ban": "blocked again after a restart", "Increase Ban": "blocked for longer, because it came back"}.get(m.group(2), m.group(2)))
             for m in (re.match(rf"(\d{{4}}-\d\d-\d\d \d\d:\d\d):\d\d.*\] (Found|Ban|Unban|Restore Ban|Increase Ban) {re.escape(ip)}(\s|$)", ln) for ln in out.splitlines()) if m]
    ok, until = look(ui, "fail2ban-client", "get", jail, "banip", "--with-time", root=True)
    end = next((ln.split(" = ")[-1].strip() for ln in until.splitlines() if ln.split() and ln.split()[0] == ip and " = " in ln), "")
    tried = folded([(t, n, how) for t, n, i, how in failed_logins(ui) if i == ip])
    text = f"Somebody chose to block {ip} for longer: {LONG[jail][1].lower()}." if jail in LONG else f"Break-in protection blocked {ip}" + (f": it had {s['maxretry']} or more wrong tries within 10 minutes." if s["maxretry"] else ", because of too many wrong tries.")
    text += (f"\nIt is let go again at {end}." if end and not end.startswith("9999") else "") + "\n"
    ui.page(f"Why {ip} is blocked", text + ("\n## What it tried\n" + table(tried[:200], ["When", "Name", "", ""]) + "\n" if tried else "") + ("\n## What the protection wrote\n" + table(notes[::-1][:100]) if notes else ""), things=Thing("banned", ip))


@action("ban.longer")
@guided("Block an address for longer", "Which address", "For how long")
def ban_longer(ui, w, target=None, **said):
    ban_ready(ui)
    where = [(ip, j) for j, ips in banned(ui).items() for ip in ips]
    ip = w.pick("Which address", list(dict.fromkeys(i for i, _ in where)), given=said.get("ip") or target, empty="No address is blocked right now.")
    if mine(ui, ip):
        ui.say("That's your own address. You would lock yourself out.", bad=True)
        return
    old = [j for i, j in where if i == ip]
    long = w.pick("For how long", [(j, text) for j, (_, text) in LONG.items() if j not in old] + [("", "For good   (a rule in the firewall)")])
    if not long:
        ACTIONS["fw.block"](ui, ip)
        return
    make = [] if read(ui, LONGER) == LONG_TEXT and long in banned(ui) else [
        Run(f"printf %s {q(LONG_TEXT)} > {LONGER} && chmod 644 {LONGER}", show=f"write {LONGER}"), Run("fail2ban-client -t"), Run("fail2ban-client reload"),
        Run(f"for n in 1 2 3 4 5 6 7 8; do fail2ban-client status {long} >/dev/null 2>&1 && exit 0; sleep 1; done; exit 1", show=f"fail2ban-client status {long}")]
    carry_out(ui, f"Block {ip} for {LONG[long][1].lower()}?", make + [Run(f"fail2ban-client set {long} banip {ip}", undo=f"fail2ban-client set {long} unbanip {ip}")]
              + [Run(f"fail2ban-client set {j} unbanip {ip}", undo=f"fail2ban-client set {j} banip {ip}") for j in old],
              f"{ip} is blocked for {LONG[long][1].lower()}.", ["It is blocked everywhere on this server, not only for remote login.", "Other addresses are blocked for the usual time."])


@action("ban.rules")
@guided("How strict", "How many tries", "For how long")
def ban_rules(ui, w, target=None, **said):
    ban_ready(ui)
    s = ban_settings(ui)
    tries_ = w.ask("How many tries", "Block an address after how many wrong passwords?", s["maxretry"] or "5", check=is_number(2, 50))
    minutes = w.ask("For how long", "Block it for how many minutes?", s["bantime"].rstrip("m") or "60", check=is_number(1, 100000))
    carry_out(ui, "Change break-in protection?", [Put(BAN, ban_text(tries_, minutes, s["ignoreip"] or "127.0.0.1/8 ::1"), "644"), Run("fail2ban-client -t"), Run(BAN_RELOAD, undo=BAN_RELOAD)],
              f"After {tries_} wrong passwords, an address is blocked for {minutes} minutes.")


@action("ban.trust")
@guided("Never block an address", "Which address")
def ban_trust(ui, w, target=None, **said):
    ban_ready(ui)
    s = ban_settings(ui)
    trust = s["ignoreip"] or "127.0.0.1/8 ::1"
    ip = w.ask("Which address", "Never block which address or network?", system.client_ip() or "", given=said.get("ip") or target,
               check=lambda t: is_address(t) or ("That one is never blocked already." if t in trust.split() else None))
    carry_out(ui, f"Never block {ip}?", [Put(BAN, ban_text(s["maxretry"] or "5", s["bantime"].rstrip("m") or "60", f"{trust} {ip}"), "644"), Run("fail2ban-client -t"), Run(BAN_RELOAD, undo=BAN_RELOAD)],
              f"{ip} is never blocked.")


# ---------- security updates ----------

def waiting(ui, fresh=True):
    """[(package, new version, is it a security update, old version)]"""
    if fresh and ui.can_admin() and not ui.lock.locked:
        ui.say("Looking for new updates...")
        ui.capture(["apt-get", "update", "-q"], root=True, timeout=300, look=True)
    code, out = system.run(["apt", "list", "--upgradable"], plain=True, timeout=60)
    if fresh:
        ui.say("")                      # not before: on a slow server the list needs some seconds, too
    rows = []
    for ln in out.splitlines():
        m = re.match(r"([^/\s]+)/(\S+)\s+(\S+)\s+\S+\s+\[.*?:\s*(\S+?)\]", ln)
        if m:
            rows.append((m.group(1), m.group(3), "-security" in m.group(2), m.group(4)))
    return rows


@action("updates.secwait")
def sec_wait(ui, target=None):
    rows = waiting(ui)
    sec = [r for r in rows if r[2]]
    others = len(rows) - len(sec)
    if not sec:
        ui.say("No security updates are waiting." + (f" {others} normal ones are. Type: install updates" if others else ""))
        return
    ui.page("Security updates waiting", table([(n, old, new) for n, new, _, old in sec], ["Package", "Now", "New"], of=lambda r: Thing("update", r[0], security=True)) + "\n\nTo install them, type: install security updates", status=[(system.many(len(sec), "security update"), "warn")])


def an_update(ui, w, given=None):
    """One waiting update: (package, new version, is it for security, old version)."""
    rows = waiting(ui, fresh=not given)
    name = w.pick("Which update", list(zip([r[0] for r in rows], lines_of([(n, old, "to " + new, "security" if sec else "") for n, new, sec, old in rows]))), given=given, empty="No updates are waiting.")
    return next(r for r in rows if r[0] == name)


@action("updates.what")
@guided("What an update changes", "Which update")
def what_changes(ui, w, target=None, **said):
    name, new, sec, old = an_update(ui, w, said.get("package") or target)
    ui.say(f"Fetching what changed in {name}...")
    code, out = system.run(["apt-get", "changelog", "-qq", name], plain=True, timeout=40)
    if code != 0 or not out.strip():                    # that server is not always reachable: the package itself has the text too
        code, out = system.run(["sh", "-c", f"d=$(mktemp -d) && cd $d && apt-get download -qq {q(name)} >/dev/null 2>&1 && dpkg-deb --fsys-tarfile *.deb | "
                                f"tar -xO --wildcards './usr/share/doc/*/changelog.Debian*' 2>/dev/null | zcat -f; cd /; rm -f \"$d\"/*.deb; rmdir \"$d\""], plain=True, timeout=120)
    entries, keep = re.split(r"(?m)^(?=\S+ \([^)]+\) )", out), []
    for e in entries:
        m = re.match(r"\S+ \(([^)]+)\)", e)
        if not m:
            continue
        if m.group(1) == old or system.run(["dpkg", "--compare-versions", m.group(1), "le", old])[0] == 0:
            break
        keep.append(e.strip())
    ui.say("")
    text = table([("Now", old), ("New", new), ("For", "security" if sec else "better working")])
    fixes = list(dict.fromkeys(re.findall(r"CVE-\d+-\d+", "\n".join(keep))))
    text += f"\n\nIt closes these known holes: {', '.join(fixes)[:900]}" if fixes else ""
    ui.page(f"What changes in {name}", text + ("\n\n## What the makers wrote\n" + "\n\n".join(keep)[:20000] if keep else "\n\nI couldn't fetch the list of changes. Is the internet reachable?"), things=Thing("update", name, security=sec))


@action("updates.one")
@guided("Install one update", "Which update")
def install_one(ui, w, target=None, **said):
    name, new, sec, old = an_update(ui, w, said.get("package") or target)
    cmd = f"DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a apt-get install -y --only-upgrade -o Dpkg::Options::=--force-confold {q(name)}"
    if not ui.confirm(f"Update {name}?", [f"From {old} to {new}.", "Services that use it restart for a moment. Settings that you changed stay as they are.", "", f"This runs: sudo apt-get install --only-upgrade {name}"], 1):
        return
    if ui.interactive(cmd, root=True) == 0:
        history.add(f"Updated {name}", f"sudo apt-get install --only-upgrade {name}", root=True)
        ui.say(f"{name} is updated." + (" The server must restart once. Type: reboot" if needs_restart(ui)[0] else ""))
    else:
        ui.say(f"{name} wasn't updated. Type: repair packages", bad=True)


@action("updates.security")
def sec_install(ui, target=None):
    sec = [r[0] for r in waiting(ui) if r[2]]
    if not sec:
        ui.say("No security updates are waiting.")
        return
    if not ui.confirm(f"Install {system.many(len(sec), 'security update')}?", [", ".join(sec)[:1500], "", "Services that use them restart for a moment. Other updates wait.", "", "This runs: sudo apt-get install --only-upgrade ..."], 1):
        return
    if ui.interactive("DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a apt-get install -y --only-upgrade -o Dpkg::Options::=--force-confold " + " ".join(q(p) for p in sec), root=True) == 0:
        history.add(f"Installed {system.many(len(sec), 'security update')}", "sudo apt-get install --only-upgrade " + " ".join(sec), root=True)
        ui.say("The security updates are installed." + (" The server must restart once. Type: reboot" if needs_restart(ui)[0] else ""))
    else:
        ui.say("Some updates didn't install. Type: repair packages", bad=True)


def auto_on(ui):
    return bool(re.search(r'Unattended-Upgrade\s+"?1', read(ui, AUTO) or "")) and system.installed("unattended-upgrades")


@action("updates.auto")
@guided("Install updates by themselves", "On or off", "Which ones", "Restart")
def auto(ui, w, target=None, **said):
    on = auto_on(ui)
    words = getattr(ui, "typed", "").lower()
    want = w.pick("On or off", [(True, "Change it   (it is on now)" if on else "Turn it on"), (False, "Turn it off" if on else "Leave it off   (it is off now)")], given=False if "turn off" in words else None if on else True if "turn on" in words else None)
    if not want:
        if not on:
            ui.say("Updates don't install by themselves.")
            return
        carry_out(ui, "Stop automatic updates?", [Put(AUTO, 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "0";\n', "644")], "Updates don't install by themselves any more.",
                  ["Then please look now and then: check updates"])
        return
    which = w.pick("Which ones", [("security", "Only security updates   (recommended)"), ("all", "All updates")])
    at = w.pick("Restart", [("", "Never restart by itself"), ("04:00", "Restart at 04:00 when an update needs it")])
    if not need(ui, "unattended-upgrades", "This is Debian's own program for automatic updates.", "unattended-upgrade"):
        return
    more = "// Written by j++.\n"
    if which == "all":
        more += 'Unattended-Upgrade::Origins-Pattern { "origin=*"; };\n'
    more += f'Unattended-Upgrade::Automatic-Reboot "{"true" if at else "false"}";\n' + (f'Unattended-Upgrade::Automatic-Reboot-Time "{at}";\n' if at else "")
    carry_out(ui, "Install updates by themselves?", [Put(AUTO, 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n', "644"), Put(AUTO_MORE, more, "644"),
                                                     Run("apt-config dump >/dev/null"), Run("systemctl enable --now apt-daily.timer apt-daily-upgrade.timer")],
              f"{'Security updates' if which == 'security' else 'All updates'} install by themselves every day.", ["Settings that you changed stay as they are." + (" The server restarts at 04:00 only when it must." if at else "")])


@action("updates.history")
def update_history(ui, target=None):
    text = ""
    for path in sorted(glob.glob("/var/log/apt/history.log*"), key=lambda p: -os.path.getmtime(p))[:6]:
        try:
            with (gzip.open(path, "rt", errors="replace") if path.endswith(".gz") else open(path, errors="replace")) as f:
                text = f.read() + "\n\n" + text
        except OSError:
            pass
    rows = []
    for block in re.split(r"\n\s*\n", text):
        p = dict(ln.split(": ", 1) for ln in block.splitlines() if ": " in ln)
        who = (p.get("Requested-By") or "").split(" ")[0] or ("by itself" if "unattended" in p.get("Commandline", "") else "root")
        for kind, word in (("Install", "installed"), ("Upgrade", "updated"), ("Remove", "removed"), ("Purge", "removed")):
            names = [n.split(":")[0].strip() for n in re.split(r"\),\s*", p.get(kind, "")) if n.strip()]
            if names:
                rows.append((p.get("Start-Date", "").replace("  ", " ")[:16], who, word, f"{len(names):>3}", " ".join(names)[:300]))
    ui.page("Updates and software (newest first)", table(rows[::-1], ["When", "Who", "", "", "Packages"]) or "Nothing was installed yet.")


def needs_restart(ui):
    """(must the whole server restart, why, [services that still use an old version])"""
    why = ""
    if os.path.exists("/run/reboot-required"):
        why = "An update asked for it: " + ", ".join(sorted(set((read(ui, "/run/reboot-required.pkgs") or "").split())))[:200]
    kernels = [os.path.basename(p)[8:] for p in glob.glob("/boot/vmlinuz-*")]
    now = os.uname().release
    if now in kernels:
        newest = max(kernels, key=lambda k: [int(x) if x.isdigit() else -1 for x in re.split(r"(\d+)", k)[1::2]])
        if newest != now:
            why = why or f"Linux {newest} is installed, but {now} is still running."
    ok, out = look(ui, "sh", "-c", r"grep -lE '/(usr/)?lib[^ ]*\.so[^ ]* \(deleted\)' /proc/[0-9]*/maps 2>/dev/null", root=True)
    from .network import unit_of
    old = {unit_of(int(p.split("/")[2])) for p in out.split() if p.startswith("/proc/")}
    return bool(why), why.rstrip(": "), sorted(u for u in old if u and not u.startswith(("user@", "session-")))


@action("updates.reboot")
def reboot_needed(ui, target=None):
    must, why, old = needs_restart(ui)
    if not must and not old:
        ui.say("No restart is needed.")
        return
    choices = [("Restart the server", lambda: ACTIONS["sys.reboot"](ui))] if must else []
    fine = [u for u in old if u not in ("dbus", "systemd-logind")]
    if fine:
        choices.append((f"Restart only the services that need it: {', '.join(fine)}"[:200], lambda: carry_out(ui, "Restart these services?", [Run(f"systemctl restart {' '.join(fine)}")], f"Restarted: {', '.join(fine)}.")))
    text = why if must else "The server itself doesn't have to restart, but some services still use an old version."
    if not choices:
        ui.say(text)
        return
    menu(ui, "Is a restart needed?", choices, status=[(text, "warn")])


# ---------- history and audit ----------

@action("history.show")
def history_show(ui, target=None):
    rows = history.load()[::-1][:500]
    if not rows:
        ui.say("You haven't changed anything with j++ yet.")
        return
    i = ui.choose("What I did in j++", lines_of([(r["time"][:16], r["what"] if r["what"] != "Linux command" else r["command"][:100], "undone" if r.get("undone") else "can be undone" if r.get("undo") else "") for r in rows]),
                  things=[Thing("change", r["what"], entry=r, who=system.me(), when=r["time"][:16], undo=bool(r.get("undo") and not r.get("undone")), command=r["command"]) for r in rows])
    if i is None:
        return
    r = rows[i]
    ui.page(r["what"], f"{r['time']}\n\nThis ran:\n    " + r["command"].replace("; ", "\n    ") + ("\n\nThis takes it back:\n    " + "\n    ".join(r["undo"]) if r.get("undo") else "") +
            ("\n\nIt was undone." if r.get("undone") else "\n\nTo take it back, type: undo an older change" if r.get("undo") else ""))


@action("history.pick")
def history_pick(ui, target=None):
    rows = [(n, r) for n, r in enumerate(history.load()) if r.get("undo") and not r.get("undone")][::-1]
    if not rows:
        ui.say("There's nothing to undo.")
        return
    i = ui.choose("Undo which change?", lines_of([(r["time"][:16], r["what"]) for _, r in rows]))
    if i is None:
        return
    n, r = rows[i]
    files = {c.split()[-1] for c in r["undo"] if c.startswith(("cp -p", "rm -f"))}
    later = [x["what"] for m, x in rows if m > n and files & {c.split()[-1] for c in x["undo"]}]
    undo_entry(ui, n, r, [f"Careful: this was changed again later, and that goes too: {'; '.join(later)[:300]}", ""] if later else [])


def audit(ui, days=90):
    """[(seconds, who, from, what, command)] of everything done with j++ on this server, newest first."""
    ok, out = look(ui, "journalctl", "-q", "--no-pager", "-o", "json", "-n", "3000", f"--since=-{days}day", "-t", "jpp-audit", root=True, timeout=60)
    rows = []
    for ln in out.splitlines() if ok else []:
        try:
            e = json.loads(ln)
            note = json.loads(e["MESSAGE"])
        except (ValueError, KeyError, TypeError):
            continue
        uid = next((int(e[k]) for k in ("_AUDIT_LOGINUID", "_UID") if e.get(k, "x").isdigit() and int(e[k]) != 4294967295), 0)      # from Linux itself, so nobody can write another name
        try:
            who = pwd.getpwuid(uid).pw_name
        except KeyError:
            who = str(uid)
        if who == "root" and note.get("who"):
            who = note["who"]
        rows.append((int(e.get("__REALTIME_TIMESTAMP", 0)) / 1e6, who, note.get("from", ""), note.get("what", ""), note.get("command", "")))
    return rows[::-1]


def audit_page(ui, title, rows):
    if not rows:
        ui.say("Nothing was changed with j++ yet." if ui.can_admin() else "Only admins see what others did.")
        return
    i = ui.choose(title, lines_of([(folk.day(t), who, ip or "here", what if what != "Linux command" else cmd[:120]) for t, who, ip, what, cmd in rows]),
                  things=[Thing("change", what, who=who, ip=ip, when=folk.day(t), command=cmd) for t, who, ip, what, cmd in rows], status=[("For sudo outside j++, type: what did admins do", "plain")])
    if i is not None:
        t, who, ip, what, cmd = rows[i]
        ui.page(what, table([("When", folk.day(t)), ("Who", who), ("From", ip or "here")]) + "\n\nThis ran:\n    " + cmd.replace("; ", "\n    "))


@action("audit.show")
def audit_show(ui, target=None):
    a, b, word = since(ui)
    audit_page(ui, f"Who changed what{word}", [r for r in audit(ui) if a <= r[0] < b])


@action("audit.person")
@guided("Changes by one person", "Who")
def audit_person(ui, w, target=None, **said):
    rows = audit(ui)
    name = w.pick("Who", sorted({r[1] for r in rows} | {p[0] for p in folk.people()}), given=said.get("person") or target)
    mine_ = [r for r in rows if r[1] == name]
    if not mine_:
        ui.say(f"{name} changed nothing with j++. For sudo outside j++, type: what did admins do")
        return
    audit_page(ui, f"Changes by {name}", mine_)


@action("audit.save")
def audit_save(ui, target=None):
    rows = audit(ui, 3650)
    if not rows:
        ui.say("There's nothing in the log yet." if ui.can_admin() else "Only admins see what others did.")
        return
    folder = getattr(ui, "folder", None) or os.path.expanduser("~")
    path = os.path.join(folder, free_name(folder, f"who-changed-what-{time.strftime('%Y-%m-%d')}.csv"))
    out = io.StringIO()
    csv.writer(out).writerows([("time", "person", "from", "what", "command")] + [(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)), *[("'" + x if x[:1] in "=+-@" else x) for x in rest]) for t, *rest in rows])
    from .steps import needs_admin
    if carry_out(ui, "Save the log", [Put(path, out.getvalue(), "600", root=needs_admin(folder))], f"Saved in {path}. It opens in Excel.", ask=False):
        return


@action("audit.send")
@guided("Send logs to a log server", "Which logs", "Log server", "Port", "Kind")
def audit_send(ui, w, target=None, **said):
    file = "/etc/rsyslog.d/90-jpp-central.conf"
    now = re.search(r"@+\S+", read(ui, file) or "")
    what = w.pick("Which logs", [("*.*", "All logs"), ("auth,authpriv.*", "Only logins, sudo and changes made with j++")] + ([("off", f"Stop sending   (now to {now.group(0).lstrip('@')})")] if now else []))
    if what == "off":
        carry_out(ui, "Stop sending logs?", [Run(f"mv {file} {file}.off", undo=f"mv {file}.off {file}"), Run("systemctl restart rsyslog", undo="systemctl restart rsyslog")], "Logs aren't sent any more.")
        return
    host = w.ask("Log server", "Name or address of the log server:", given=said.get("host") or target, check=is_host)
    port = w.ask("Port", "Its port:", "514", check=is_port)
    kind = w.pick("Kind", [("@@", "TCP   (nothing gets lost)"), ("@", "UDP   (for older log servers)")])
    if not need(ui, "rsyslog", "rsyslog sends logs to another server.", "rsyslogd"):
        return
    place = f"[{host}]" if ":" in host else host
    text = f"# Written by j++.\n$ActionQueueType LinkedList\n$ActionQueueFileName jpp-central\n$ActionQueueMaxDiskSpace 1g\n$ActionQueueSaveOnShutdown on\n$ActionResumeRetryCount -1\n{what} {kind}{place}:{port}\n"
    carry_out(ui, f"Send logs to {host}?", [Put(file, text, "644"), Run("rsyslogd -N1"), Run("systemctl restart rsyslog", undo="systemctl restart rsyslog"), Run("logger -t jpp-audit -p authpriv.info 'Test from j++'", fine=True)],
              f"Logs go to {host} now. A test line is on its way.", ["When the log server can't be reached, they wait here and go later.", "They travel without encryption, so use this inside your own network or over a VPN."])


# ---------- checks ----------

@action("check.all")
def check_all(ui, target=None):
    ui.say("Checking the common weak spots...")
    rows = []

    def add(good, what, action_=None, bad="problem"):
        rows.append(("good" if good else bad, what, action_ if not good else None))
    if system.have("ufw") or system.is_active("nftables") == "active" or system.is_active("firewalld") == "active":
        from .live import firewall_on
        on = bool(firewall_on())
    else:
        on = False
    add(on, "The firewall is on" if on else "The firewall is off", "fw.toggle")
    if system.have("sshd"):
        s = ssh_settings(ui)
        password, root = s.get("passwordauthentication", ["yes"])[0] == "yes", s.get("permitrootlogin", ["prohibit-password"])[0]
        add(root != "yes", "Nobody can log in as root with a password" if root != "yes" else "Everybody can try passwords for root", "ssh.root")
        add(not password, "Remote login needs a login key" if not password else "Remote login works with a password, which can be guessed", "ssh.password", "could be better")
        if password:
            ban = system.is_active("fail2ban") == "active"
            add(ban, "Wrong passwords get an address blocked" if ban else "Nobody is blocked after wrong passwords", "ban.install")
    sec = [r for r in waiting(ui, False) if r[2]]
    add(not sec, f"{system.many(len(sec), 'security update')} waiting" if sec else "No security updates are waiting", "updates.security")
    auto_ = auto_on(ui)
    add(auto_, "Security updates install by themselves" if auto_ else "Security updates don't install by themselves", "updates.auto", "could be better")
    must = needs_restart(ui)[0]
    add(not must, "The server must restart to finish an update" if must else "No restart is needed", "sys.reboot", "could be better")
    state = folk.shadow(ui)
    empty = [n for n, f in state.items() if len(f) > 1 and f[1] == "" and not folk.locked(f)]
    if state:
        add(not empty, f"No password at all: {', '.join(empty)}" if empty else "Every account has a password or is closed", "pass.check")
    roots = [u.pw_name for u in pwd.getpwall() if u.pw_uid == 0 and u.pw_name != "root"]
    add(not roots, f"Hidden admin accounts (number 0): {', '.join(roots)}" if roots else "Only root is root", "users.list")
    from .network import listening
    open_ = [f"{r[2]} on port {r[0]}" for r in listening(ui) if r[4] and r[0] in (3306, 5432, 6379, 27017, 11211, 9200, 2375)]
    add(not open_ or on, f"{', '.join(open_)} can be reached from other machines" if open_ and not on else "No database is open to everybody", "net.ports")
    loose = [p for p in ("/etc/shadow", "/etc/sudoers", "/etc/gshadow") if os.path.exists(p) and os.stat(p).st_mode & 0o007]
    add(not loose, f"Everybody can read {', '.join(loose)}" if loose else "The password file is closed", "perm.fix")
    order = ["problem", "could be better", "good"]
    rows.sort(key=lambda r: order.index(r[0]))
    bad = sum(1 for r in rows if r[0] == "problem")
    while True:
        i = ui.choose("Security check", lines_of([(r[0], r[1]) for r in rows]),
                      status=[(f"{bad} problems found" if bad else "No big problems found", "bad" if bad else "ok")])
        if i is None or ui.pending:
            return
        if rows[i][2]:
            ui.typed = "turn off" if rows[i][2] in ("ssh.root", "ssh.password") else "turn on"
            ACTIONS[rows[i][2]](ui)
            return
        ui.say("This one is good already.")


SKIP = "( -path /proc -o -path /sys -o -path /dev -o -path /run -o -path /var/lib/docker -o -path /var/lib/containers -o -path /var/lib/containerd -o -path /snap ) -prune -o"


@action("check.open")
def check_open(ui, target=None):
    ui.say("Looking through all folders. This can take a minute...")
    ok, out = look(ui, "find", "/", *SKIP.split(), "(", "-type", "f", "-o", "-type", "d", "!", "-perm", "-1000", ")", "-perm", "-0002", "-print", root=True, timeout=600)
    files = [f for f in out.splitlines() if f.startswith("/") and "Permission denied" not in f]
    if not files:
        ui.say("Good: no file or folder can be changed by everybody.")
        return
    i = ui.choose("Files everybody can change", files[:2000], things=[Thing("folder" if os.path.isdir(f) else "file", f, title=os.path.basename(f)) for f in files[:2000]], status=[(f"{len(files)} found", "warn")])
    if i is not None:
        f = files[i]
        mode = f"{os.stat(f).st_mode & 0o7777:o}" if os.path.exists(f) else "666"
        carry_out(ui, f"Close {f}?", [Run(f"chmod o-w {q(f)}", undo=f"chmod {mode} {q(f)}")], f"Only its owner and group can change {f} now.")


@action("check.root")
def check_root(ui, target=None):
    ui.say("Looking through all programs...")
    ok, out = look(ui, "find", "/", *SKIP.split(), "-type", "f", "-perm", "-4000", "-print", root=True, timeout=600)
    rows = []
    for f in sorted(x for x in out.splitlines() if x.startswith("/") and "Permission denied" not in x):
        code, owner = system.run(["dpkg-query", "-S", f], plain=True)
        if code != 0 and f.startswith("/usr/"):
            code, owner = system.run(["dpkg-query", "-S", f[4:]], plain=True)
        rows.append((f, "from " + owner.split(":")[0] if code == 0 else "NOT FROM A PACKAGE: do you know this one?"))
    rows.sort(key=lambda r: r[1].startswith("from"))
    odd = sum(1 for r in rows if not r[1].startswith("from"))
    ui.page("Programs that run as admin", "Whoever starts these gets admin rights inside them. The ones from Debian are normal.\n\n" + table(rows), status=[(f"{odd} unknown" if odd else "All are known", "bad" if odd else "ok")])


@action("check.changed")
def check_changed(ui, target=None):
    ui.say("Comparing every file with its package. This takes a minute...")
    ok, out = look(ui, "dpkg", "--verify", root=True, timeout=900)
    files, settings_ = [], []
    for ln in out.splitlines():
        m = re.match(r"(missing|\S{9})\s+(c )?\s*(/\S.*)", ln)
        if m and not re.search(r"/usr/share/(doc|man|locale|info|lintian)/", m.group(3)):
            (settings_ if m.group(2) else files).append(("is gone" if m.group(1) == "missing" else "is different", m.group(3).split(" (")[0]))
    if not files:
        ui.say("Good: all program files are as Debian made them." + (f" {system.many(len(settings_), 'settings file')} changed, which is normal." if settings_ else ""))
        return
    text = table(files) + "\n\nTo put one back, find its package (type: which package is PATH from), then: sudo apt-get install --reinstall PACKAGE"
    ui.page("Changed program files", text, status=[(f"{system.many(len(files), 'file')} changed", "bad")])


# ---------- look-only ----------

@action("look.minutes")
@guided("How long changes stay unlocked", "How long")
def minutes_(ui, w, target=None, **said):
    now, given = lookonly.minutes(), said.get("n") or target
    n = w.pick("How long", [(m, f"{m} minutes" + ("   (now)" if m == str(now) else "")) for m in ("5", "15", "30", "60")] + [("own", "Another time")], given=given if given in ("5", "15", "30", "60") else "own" if given else None)
    if n == "own":
        n = w.ask("Minutes", "How many minutes?", given=given, check=is_number(1, 480))
    if int(n) == now:
        ui.say(f"It is {now} minutes already.")
        return
    carry_out(ui, f"Keep changes unlocked for {n} minutes?", [Put(lookonly.MINUTES, f"{n}\n", "644")], f"After the admin password, changes are allowed for {n} minutes.",
              ["It counts for look-only mode, for everybody on this server.", "" if lookonly.Lock().on else "Look-only mode is off now, so nothing is locked yet."])


