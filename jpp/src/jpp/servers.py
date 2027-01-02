"""Many servers: one job on all of them at the same time, over SSH, with the result for each one.

The list is in /etc/jpp/servers.json. j++ logs in with your own login key and never asks for or
keeps a password. The other servers need nothing but SSH: j++ doesn't have to be installed there.
"""
import concurrent.futures
import json
import os
import re
import shlex
import time

from . import guard, history, system
from .steps import Put, Stop, action, carry_out, guided, is_host, is_name, is_person, is_port, lines_of, q, strong_password, table
from .things import Thing

FILE = "/etc/jpp/servers.json"
RUNS = os.path.join(history.DIR, "runs")
HERE = {"name": "this server", "host": "", "user": "", "port": 22, "groups": []}


def load():
    try:
        with open(FILE) as f:
            rows = json.loads(system.saw(FILE, f.read()))
        return [dict(HERE, **s) for s in rows if isinstance(s, dict) and s.get("name") and s.get("host")]
    except (OSError, ValueError, TypeError):            # also when something else than a list is in there
        return []


def store(ui, rows, title, done, lines=(), ask=True):
    text = json.dumps([{k: s[k] for k in ("name", "host", "user", "port", "groups")} for s in rows], indent=2) + "\n"
    return carry_out(ui, title, [Put(FILE, text, "644")], done, lines, ask=ask)


NOTICE = ("-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=4")          # a dead connection ends after about 20 seconds


def ssh(server, *extra):
    return ["ssh", "-p", str(server["port"]), "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ServerAliveInterval=15", *extra, f"{server['user']}@{server['host']}"]


def on(server, script, admin, timeout):
    """Run shell lines on one server. Returns (code, output)."""
    if not server["host"]:
        sudo = ["sudo", "-n"] if admin and os.geteuid() != 0 else []
        return system.run([*sudo, "sh", "-c", script], timeout=timeout)
    sudo = "sudo -n " if admin and server["user"] != "root" else ""
    code, out = system.run(ssh(server) + [f"{sudo}sh -c {q(script)}"], timeout=timeout)
    return code, "\n".join(ln for ln in out.splitlines() if not ln.startswith("Warning: Permanently added"))


def far(server, script):
    """A shell line for a plan: it runs these lines with admin rights on another server. Also when the plan itself
    runs as root, the login is the one of the person who uses j++."""
    sudo = "" if server["user"] == "root" else "sudo -n "
    line = shlex.join(ssh(server) + [f"{sudo}sh -c {q(script)}"])
    return line if os.geteuid() == 0 else f"runuser -u {q(system.me())} -- {line}"


def reason(server, code, out):
    """Why it failed, in plain words, or None when the command itself gave the reason."""
    name = server["name"]
    for pattern, text in ((r"Permission denied \(", f"no login without password yet. Type: send my key to {name}"),
                          (r"Host key verification failed|IDENTIFICATION HAS CHANGED", "its fingerprint is not the one from before. Is it a new server? Then: ssh-keygen -R "
                           + server["host"]),
                          (r"Could not resolve hostname", "this name is unknown"), (r"Connection refused", "remote login isn't running there"),
                          (r"timed out|No route to host|Network is unreachable", "it can't be reached"),
                          (r"sudo: .*(password is required|no tty)", f"{server['user']} needs a password for admin rights there. Log in once and type: "
                           f"allow one admin command, or use root")):
        if re.search(pattern, out):
            return text
    return "it took too long" if code == 124 else None


def known(ui):
    """The list, or a hint when it is empty."""
    rows = load()
    if not rows:
        ui.say("There are no servers in the list yet. Type: add a server")
        raise Stop
    return rows


def pick(ui, w, given=None, name="Which servers", one=False):
    """Choose servers: all, a group, or one."""
    rows = known(ui)
    single = list(zip([s["name"] for s in rows], lines_of([(s["name"], s["host"], " ".join(s["groups"])) for s in rows])))
    given = next((s["name"] for s in rows if given in (s["name"], s["host"])), given)
    if one:
        value = w.pick(name, single, given=given)
        return next(s for s in rows if s["name"] == value)
    groups = sorted({g for s in rows for g in s["groups"]})
    everyone = re.search(r"\b(all|every|each)\b.*\bservers?\b", getattr(ui, "typed", "").lower())
    options = [(("all",), (f"All {len(rows)} servers" if len(rows) > 1 else "The one server in the list")), (("here",), (f"All {len(rows)} servers, and this one too" if len(rows) > 1 else "That one, and this server too"))]
    options += [(("group", g), f"Group {g}   {', '.join(s['name'] for s in rows if g in s['groups'])}") for g in groups]
    options += [(("one", n), text) for n, text in single]
    value = w.pick(name, options, given=("one", given) if any(n == given for n, _ in single) else ("group", given) if given in groups else ("all",) if everyone and not given else None)
    return {"all": rows, "here": [HERE] + rows, "group": [s for s in rows if value[-1] in s["groups"]],
            "one": [s for s in rows if s["name"] == value[-1]]}[value[0]]


def everywhere(ui, title, chosen, script, admin=False, timeout=900, line=None, lines=(), level=1, ask=True, show=True):
    """Run the same thing on many servers at once and show how each one did. Returns [(server, code, output)]."""
    names = ", ".join(s["name"] for s in chosen)
    line = line or script
    if ask and not ui.confirm(title, [f"On {'' if len(chosen) == 1 else str(len(chosen)) + ' servers: '}{names}", *lines, "", f"This runs on each: {'sudo ' if admin else ''}{line}"], level,
                              str(len(chosen)) if level > 1 else None):
        return []
    if not ask and not guard.read_only(line) and not ui.may_change(title):
        return []
    if any(not s["host"] for s in chosen) and admin and not ui.ensure_root(title):
        return []
    results, start = [], time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
        jobs = {pool.submit(on, s, script, admin, timeout): s for s in chosen}
        left = set(jobs)
        while left:
            ready, left = concurrent.futures.wait(left, timeout=1)
            ui.say(f"{title.rstrip('?')}: {len(chosen) - len(left)} of {len(chosen)} ready" +
                   (f", waiting for {', '.join(jobs[j]['name'] for j in list(left)[:3])}" if left else ""))
        for job, server in jobs.items():
            results.append((server, *job.result()))
    ui.say("")
    if ask:
        good = sum(1 for _, code, _ in results if code == 0)
        os.makedirs(RUNS, mode=0o700, exist_ok=True)
        with open(os.path.join(RUNS, time.strftime("%Y%m%d-%H%M%S") + f"-{strong_password(3)}.json"), "w") as f:
            json.dump({"time": start, "title": title.rstrip("?"), "command": line, "results": [[s["name"], c, o[-20000:]] for s, c, o in results]}, f)
        history.add(f"{title.rstrip('?')} on {names[:200]} ({good} of {len(results)} worked)", line, root=admin)
    if show:
        outcome(ui, title.rstrip("?"), [(s, c, o) for s, c, o in results])
    return results


def telling(text, code):
    """The one line of an answer that says most: the last one, but after a failure the first that names it."""
    named = [ln for ln in text if re.search(r"(?i)\b(error|failed|cannot|can't|couldn't|unable|denied|not found|no such|refused|invalid|unknown)\b|^E: ", ln)] if code else []
    return (named[0] if named else text[-1]).strip()


def outcome(ui, title, results):
    rows = []
    for s, code, out in results:
        why = None if code == 0 else reason(s, code, out)
        text = [ln for ln in out.splitlines() if ln.strip()]
        rows.append((s["name"], "good" if code == 0 else "problem", why or (telling(text, code)[:140] if text else "done" if code == 0 else f"code {code}")))
    texts, on_ = lines_of(rows), [Thing("server", s["name"], host=s["host"]) if s["host"] else None for s, _, _ in results]
    bad = sum(1 for r in rows if r[1] == "problem")
    while True:
        i = ui.choose(title, texts, things=on_,
                      status=[(f"{len(rows) - bad} of {len(rows)} worked", "bad" if bad else "ok")])
        if i is None:
            return
        ui.page(f"{title}: {results[i][0]['name']}", results[i][2] or "It said nothing.")
        if ui.pending:
            return


# ---------- the list ----------

@action("servers.list")
def show(ui, target=None):
    rows = load()
    ui.page("My servers", table([(s["name"], s["host"], s["user"], str(s["port"]), " ".join(s["groups"])) for s in rows],
                                ["Name", "Address", "Login name", "Port", "Groups"], of=[Thing("server", s["name"], host=s["host"]) for s in rows]) or "There are no servers in the list yet. Type: add a server")


@action("servers.add")
@guided("Add a server", "Address", "Name", "Login name", "Port", "Group")
def add(ui, w, target=None, **said):
    rows = load()
    host = w.ask("Address", "Name or address of the server:", given=said.get("host") or target,
                 check=lambda t: is_host(t) or ("That one is in the list already." if any(s["host"] == t for s in rows) else None))
    name = w.ask("Name", "What do you call it?", said.get("name") or (host.split(".")[0] if not host.replace(".", "").isdigit() else host),
                 check=lambda t: is_name(t) or ("That name is taken." if any(s["name"] == t for s in rows) else None))
    user = w.ask("Login name", "Your login name there:", said.get("user") or system.me(), check=is_person)
    port = w.ask("Port", "Port for remote login:", "22", check=is_port)
    group = w.ask("Group", "Group, like web or test:", optional=True, check=is_name)
    new = dict(HERE, name=name, host=host, user=user, port=int(port), groups=[group] if group else [])
    if not store(ui, rows + [new], f"Add {name}?", f"{name} is in the list."):
        return
    code, out = on(new, "true", False, 15)
    if code == 0:
        ui.say(f"{name} is in the list, and logging in works. A click on its name on the home screen shows it in all boxes.")
    elif "Permission denied" in out:
        key(ui, name)
    else:
        ui.say(f"{name} is in the list, but {reason(new, code, out) or 'logging in does not work yet'}.", bad=True)


def own_key(ui):
    """Your login key, the part that may go to other servers. It is made when there is none yet."""
    path = os.path.expanduser("~/.ssh/id_ed25519")
    if not os.path.exists(path):
        code, out = ui.capture(["sh", "-c", f"mkdir -p -m 700 ~/.ssh && ssh-keygen -q -t ed25519 -N '' -f {q(path)}"])
        if code != 0:
            ui.fail("Couldn't make your login key", out)
            return None
    with open(path + ".pub") as f:
        return f.read().strip()


LOGIN = "Login name: "          # in the description of a virtual machine that j++ made


def connect_vm(ui, name):
    """A click on a virtual machine on the home screen that isn't in the list of servers yet: put it there, so all boxes can show it."""
    from . import machines
    found = [a for a in machines.addresses(ui, name) if "." in a]
    if not found:
        ui.say(f"{name} has no address yet. Right after its start it takes a minute or two. If it stays like this, look at its screen: open vm {name}", bad=True)
        return
    said = machines.virsh(ui, "desc", name) or ""
    user = said.partition(LOGIN)[2].split()[:1]
    ui.run_action("servers.add", said={"host": found[0], "name": name, **({"user": user[0]} if user else {})})
    ui.live.refresh()


@action("servers.key")
@guided("Login without password", "Which server")
def key(ui, w, target=None, **said):
    given = said.get("host") or target
    if given and not any(given in (s["name"], s["host"]) for s in load()):
        user = w.ask("Login name", f"Your login name on {given}:", system.me())
        s = dict(HERE, name=given, host=given, user=user)
    else:
        s = pick(ui, w, given, "Which server", one=True)
    path = os.path.expanduser("~/.ssh/id_ed25519")
    if not own_key(ui):
        return
    cmd = f"ssh-copy-id -i {q(path + '.pub')} -o StrictHostKeyChecking=accept-new -p {s['port']} {q(s['user'] + '@' + s['host'])}"
    if not ui.confirm(f"Log in to {s['name']} without a password?", ["Your login key is put on that server. It asks for your password there one last time.", "", f"This runs: {cmd}"], 1):
        return
    ui.interactive(cmd, wait=False)
    code, out = on(s, "true", False, 15)
    if code == 0:
        history.add(f"Set up login without password to {s['name']}", cmd)
        ui.say(f"Logging in to {s['name']} works without a password now.")
    else:
        ui.say(f"That didn't work: {reason(s, code, out) or out.strip()[:200]}", bad=True)


@action("servers.groups")
@guided("Put servers in groups", "Which server", "Groups")
def groups(ui, w, target=None, **said):
    rows, s = load(), pick(ui, w, target, "Which server", one=True)
    text = w.ask("Groups", f"Groups of {s['name']}, like: web test (- for none)", " ".join(s["groups"]) or "-",
                 check=lambda t: None if t == "-" else next((is_name(x) for x in t.split() if is_name(x)), None))
    for r in rows:
        if r["name"] == s["name"]:
            r["groups"] = [] if text == "-" else list(dict.fromkeys(text.split()))
    store(ui, rows, f"Change the groups of {s['name']}?", f"{s['name']} is in: {text if text != '-' else 'no group'}.", ask=False)


@action("servers.remove")
@guided("Remove a server from the list", "Which server")
def remove(ui, w, target=None, **said):
    s = pick(ui, w, said.get("host") or target, "Which server", one=True)
    store(ui, [r for r in load() if r["name"] != s["name"]], f"Remove {s['name']} from the list?", f"{s['name']} isn't in the list any more.",
          ["Nothing changes on that server."])


@action("servers.login")
@guided("Log in to a server", "Which server")
def login(ui, w, target=None, **said):
    given = said.get("host") or target
    if given and not any(given in (s["name"], s["host"]) for s in load()):
        ui.interactive(f"ssh {q(given)}", note="Type exit to come back to j++.", wait=False)
        return
    s = pick(ui, w, given, "Which server", one=True)
    if ui.interactive(f"ssh {' '.join(NOTICE)} -p {s['port']} {q(s['user'] + '@' + s['host'])}", note="Type exit to come back to j++.", wait=False) == 255:
        ui.say(f"The connection to {s['name']} ended with an error.", bad=True)


def work_there(ui, m, box=""):
    """The boxes show another server, and somebody opens one. The jobs of this j++ work on this server, so go there first.
    m: the server, from pulse.py."""
    if m.state != "on":
        ui.say(f"{m.name}: {m.why or 'still connecting'}", bad=m.state == "away")
        return
    there = m.facts.get("jpp") == "yes"
    login = f"ssh {' '.join(NOTICE)} -t -p {m.server['port']} {q(m.server['user'] + '@' + m.server['host'])}"

    def go(cmd, **more):
        if ui.interactive(cmd, wait=False, **more) == 255:
            ui.say(f"The connection to {m.name} is gone.", bad=True)

    rows = [(f"Open j++ on {m.name}", lambda: go(f"{login} j++"))] if there else []
    rows += [(f"Open Linux on {m.name}", lambda: go(login, note="Type exit to come back to j++.")), ("Go back to this server", lambda: setattr(ui.live.pulse, "view", None))]
    i = ui.choose(f"{box} on {m.name}" if box else m.name, [r[0] for r in rows],
                  "" if there else f"j++ isn't on {m.name} yet, so its boxes only show how it is doing. Install j++ there to change something.")
    if i is not None:
        rows[i][1]()


# ---------- jobs on many ----------

PROBE = r"""
echo "disk $(df -P / | awk 'NR==2{print $5}')"
echo "memory $(awk '/MemTotal/{t=$2}/MemAvailable/{a=$2}END{printf "%d%%",(t-a)*100/t}' /proc/meminfo)"
echo "failed $(systemctl --failed --no-legend --plain --type=service 2>/dev/null | awk '{print $1}' | sed 's/.service$//' | tr '\n' ' ')"
echo "updates $(LC_ALL=C apt list --upgradable 2>/dev/null | grep -c '\[')"
echo "security $(LC_ALL=C apt list --upgradable 2>/dev/null | grep -c -- '-security')"
[ -e /run/reboot-required ] && echo "restart yes" || echo "restart no"
echo "up $(awk '{printf "%d", $1/86400}' /proc/uptime)"
echo "system $(. /etc/os-release; echo $PRETTY_NAME)"
"""


@action("servers.check")
def check(ui, target=None, **said):
    chosen = [HERE] + load()
    one_ = said.get("server") or target
    if one_:
        chosen = [s for s in chosen if one_.lower() in (s["name"].lower(), s.get("host", "").lower(), *[g.lower() for g in s.get("groups", [])])]
        if not chosen:
            ui.say(f"There's no server called {one_} in the list. To see the list, type: show my servers", bad=True)
            return
    results = everywhere(ui, f"Check {one_ or 'all servers'}", chosen, PROBE, line="df; free; systemctl --failed", timeout=60, ask=False, show=False)
    rows, bad = [], 0
    for s, code, out in results:
        p = dict(ln.split(" ", 1) for ln in out.splitlines() if " " in ln)
        if "disk" not in p:
            rows.append((s["name"], "problem", "", "", "", reason(s, code, out) or out.strip()[:100]))
            bad += 1
            continue
        notes = []
        if int(p["disk"].rstrip("%") or 0) >= 90:
            notes.append("disk almost full")
        if int(p["memory"].rstrip("%") or 0) >= 90:
            notes.append("memory almost full")
        if p.get("failed", "").strip():
            notes.append(f"failed: {p['failed'].strip()}")
        later = []
        if p.get("security", "0") != "0":
            later.append(system.many(int(p["security"]), "security update"))
        elif p.get("updates", "0") != "0":
            later.append(system.many(int(p["updates"]), "update"))
        if p.get("restart") == "yes":
            later.append("needs a restart")
        bad += bool(notes)
        rows.append((s["name"], "problem" if notes else "waiting" if later else "good", p["disk"], p["memory"], system.many(int(p.get("up") or 0), "day"), ", ".join(notes + later) or "all fine"))
    heads = ["Server", "", "Disk", "Memory", "Running", ""]
    if not any(r[2] for r in rows):                 # none of them answered
        rows, heads = [(r[0], r[1], r[-1]) for r in rows], ["Server", "", ""]
    ui.page(f"Check of {one_}" if one_ else "All servers", table(rows, heads, of=lambda r: Thing("server", r[0], host=next((s["host"] for s in chosen if s["name"] == r[0]), "")) if r[0] != HERE["name"] else None) + ("\n\nTo install updates everywhere, type: update all servers" if any(r[1] == "waiting" for r in rows) else ""),
            status=[(f"{len(rows) - bad} of {len(rows)} are fine", "bad" if bad else "ok")])


@action("servers.waiting")
@guided("Updates waiting on a server", "Which server")
def waiting(ui, w, target=None, **said):
    s = pick(ui, w, said.get("server") or said.get("host") or target, "Which server", one=True)
    ui.say(f"Asking {s['name']}...")
    code, out = on(s, "LC_ALL=C apt list --upgradable 2>/dev/null; [ -e /run/reboot-required ] && echo RESTART; true", False, 60)
    if code != 0:
        ui.say(f"I couldn't ask {s['name']}: {reason(s, code, out) or out.strip()[:200]}", bad=True)
        return
    rows = [(m.group(1), m.group(5) or "-", m.group(3), "security" if "-security" in m.group(2) else "") for m in
            (re.match(r"([^/\s]+)/(\S+)\s+(\S+)\s+(\S+)(?:\s+\[.*?:\s*(\S+?)\])?", ln) for ln in out.splitlines()) if m]
    note = "\n\nIt needs a restart too." if "RESTART" in out else ""
    if rows:
        ui.page(f"Updates waiting on {s['name']}", table(rows, ["Package", "Now", "New", ""]) + note + f"\n\nTo install them, type: update all servers", things=Thing("server", s["name"], host=s["host"]),
                status=[(system.many(len(rows), "update"), "warn")])
    else:
        ui.say(f"{s['name']} has no updates waiting." + (" But it needs a restart." if note else ""))


class Everywhere(guard.Facts):
    """Another server: j++ can't see its rules, so the usual port counts."""


@action("servers.run")
@guided("Run a command on many", "The command", "Which servers", "As admin")
def run(ui, w, target=None, **said):
    known(ui)
    line = w.ask("The command", "Which command?", given=said.get("text"))
    chosen = pick(ui, w, said.get("server"))
    look_only = guard.read_only(line)
    admin = w.pick("As admin", [(False, "No, with my own rights"), (True, "Yes, with admin rights (sudo)")])
    stop = guard.lockout(line, Everywhere())
    if stop:
        ui.say(stop[1], bad=True)
        return
    danger = guard.danger(line)
    if line.split()[0] in ("top", "htop", "vi", "vim", "nano", "less", "more", "man", "watch"):
        ui.say(f"{line.split()[0]} needs a screen of its own. Log in to one server for that: log in to a server", bad=True)
        return
    everywhere(ui, "Run it?" if not look_only else "Run", chosen, line, admin, lines=[danger] if danger else [], level=2 if danger else 1, ask=not (look_only and not admin))


UPDATE = "export DEBIAN_FRONTEND=noninteractive; apt-get update -q && apt-get -y -o DPkg::Lock::Timeout=900 -o Dpkg::Options::=--force-confold upgrade"


@action("servers.update")
@guided("Install updates on many", "Which servers", "Restart")
def update(ui, w, target=None, **said):
    chosen = pick(ui, w, said.get("server"))
    again = w.pick("Restart", [(False, "Don't restart any server"), (True, "Restart the ones that need it, when they are ready")])
    script = UPDATE + (" && { [ ! -e /run/reboot-required ] || shutdown -r +1 'Restart after updates'; }" if again else
                       "; code=$?; [ -e /run/reboot-required ] && echo 'This server needs a restart.'; exit $code")
    everywhere(ui, "Install updates", chosen, script, True, 3600, "apt-get update && apt-get upgrade",
               ["Settings that you changed stay as they are." + (" This server restarts too, if it needs to." if again and any(not s["host"] for s in chosen) else "")])


TIMER = """[Unit]
Description=Install updates (set up by j++)

[Timer]
OnCalendar={when}
RandomizedDelaySec=10min
Persistent=true

[Install]
WantedBy=timers.target
"""
SERVICE = """[Unit]
Description=Install updates (set up by j++)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/bin/sh -c "export DEBIAN_FRONTEND=noninteractive; apt-get update -q && apt-get -y -o DPkg::Lock::Timeout=900 -o Dpkg::Options::=--force-confold {what}{then}"
"""


@action("servers.schedule")
@guided("Updates by themselves", "Which servers", "How often", "At what time", "Restart")
def schedule(ui, w, target=None, **said):
    chosen = pick(ui, w)
    often = w.pick("How often", [("*-*-*", "Every day"), ("Sat", "Every Saturday"), ("Sun", "Every Sunday"), ("Mon *-*-1..7", "The first Monday of the month"), ("off", "Turn it off again")])
    unit = "/etc/systemd/system/jpp-updates"
    if often == "off":
        everywhere(ui, "Stop automatic updates", chosen, f"systemctl disable --now jpp-updates.timer; rm -f {unit}.timer {unit}.service; systemctl daemon-reload", True, 60,
                   "systemctl disable --now jpp-updates.timer")
        return
    from .jobs import clock, is_clock
    at = clock(w.ask("At what time", "At what time?", "03:00", check=is_clock))
    again = w.pick("Restart", [(False, "Don't restart"), (True, "Restart when an update needs it")])
    then = " && { [ ! -e /run/reboot-required ] || systemctl reboot; }" if again else ""
    timer = TIMER.format(when=f"{often}{' *-*-*' if len(often) == 3 else ''} {at}:00")
    script = f"cat > {unit}.timer <<'END'\n{timer}END\ncat > {unit}.service <<'END'\n{SERVICE.format(what='upgrade', then=then)}END\n" \
             "systemctl daemon-reload && systemctl enable -q --now jpp-updates.timer && systemctl list-timers jpp-updates.timer --no-pager | sed -n 2p"
    everywhere(ui, "Turn on automatic updates", chosen, script, True, 60, f"write {unit}.timer; systemctl enable --now jpp-updates.timer",
               [f"Each server updates itself at {at}, not all in the same minute. j++ isn't needed for it any more."])


@action("servers.copy")
@guided("Copy a file to many", "Which file", "Which servers", "To which folder")
def copy(ui, w, target=None, **said):
    known(ui)
    path = w.path("Which file", "Copy which file or folder?", given=said.get("path") or target)
    chosen = [s for s in pick(ui, w, said.get("server")) if s["host"]]
    folder = w.ask("To which folder", "Folder there (it must exist):", "/tmp", check=lambda t: None if re.fullmatch(r"[~/][\w./~-]*", t) else "Give a whole path, like /srv/data")
    system_file = not folder.startswith(("/tmp", "~", "/home"))
    admin = w.pick("As admin", [(False, "With my own rights"), (True, "With admin rights (sudo)")]) if system_file else False
    name = os.path.basename(path)
    if not ui.confirm(f"Copy {name} to {len(chosen)} server{'' if len(chosen) == 1 else 's'}?", [f"On: {', '.join(s['name'] for s in chosen)}", f"It goes to {folder}/{name}. An older one with that name is replaced."], 1):
        return
    if not os.access(path, os.R_OK):
        ui.say(f"You may not read {path}.", bad=True)
        return
    results = []

    def one(s):
        tar = f"tar -cf - -C {q(os.path.dirname(path) or '/')} {q(name)}"
        inside = folder if folder.startswith("~") else q(folder)
        there = f"tar -xf - -C {inside} --no-same-owner"
        there = f"sudo -n {there}" if admin and s["user"] != "root" else there
        return system.run(["bash", "-c", f"set -o pipefail; {tar} | {shlex.join(ssh(s))} {q(there)}"], timeout=3600)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        jobs = {pool.submit(one, s): s for s in chosen}
        for n, job in enumerate(concurrent.futures.as_completed(jobs)):
            ui.say(f"{n + 1} of {len(chosen)} ready")
        results = [(s, *j.result()) for j, s in jobs.items()]
    history.add(f"Copied {path} to {', '.join(s['name'] for s in chosen)}", f"scp {path} SERVER:{folder}")
    outcome(ui, f"Copy {name}", [(s, c, o or f"it is in {folder}/{name}") for s, c, o in results])


def again(name):
    """systemd refuses a service that was started 5 times in 10 seconds. Then the limit is cleared, and it is restarted once more."""
    return (f"systemctl restart {name} || {{ test \"$(systemctl show -p Result --value {name})\" = start-limit-hit && "
            f"systemctl reset-failed {name} && systemctl restart {name}; }}")


@action("servers.service")
@guided("Restart a service on many", "Which service", "Which servers")
def service(ui, w, target=None, **said):
    known(ui)
    name = w.ask("Which service", "Restart which service?", given=said.get("service"), check=is_name)
    chosen = pick(ui, w, said.get("server"))
    everywhere(ui, f"Restart {name}", chosen, f"{{ {again(name)}; }} && sleep 1 && echo {name} is $(systemctl is-active {name})", True, 120, f"systemctl restart {name}")


@action("servers.past")
def past(ui, target=None):
    names = sorted(os.listdir(RUNS), reverse=True)[:200] if os.path.isdir(RUNS) else []
    runs = []
    for n in names:
        try:
            with open(os.path.join(RUNS, n)) as f:
                runs.append(json.load(f))
        except (OSError, ValueError):
            pass
    if not runs:
        ui.say("Nothing was run on many servers yet.")
        return
    lines = lines_of([(time.strftime("%d %b %H:%M", time.localtime(r["time"])), "good" if all(c == 0 for _, c, _ in r["results"]) else "problem",
                       r["title"], f"{sum(1 for _, c, _ in r['results'] if c == 0)} of {len(r['results'])} worked", r["command"][:80]) for r in runs])
    i = ui.choose("Earlier runs", lines)
    if i is not None:
        outcome(ui, runs[i]["title"], [(dict(HERE, name=n, host=n), c, o) for n, c, o in runs[i]["results"]])
