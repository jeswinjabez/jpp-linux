"""Containers: change an app that is there, limits, health checks, updates by themselves, and holes in images."""
import copy
import json
import os
import re
import shutil
import time

from . import system
from .containers import OLD, SAFE, app, apps, ask, compose_project, engine, image, inspect, inspect_all, port_free, root_for, run_args, step
from .steps import Put, Run, action, carry_out, guided, is_number, look, matches, q, table
from .things import Thing
from .units import Quiet, tell, timed, untimed

AUTO = "/etc/jpp/apps-auto.json"
SECRET = re.compile(r"pass|secret|token|key|auth|credential|private", re.I)


def alone(ui, name, d, how="edit a compose file"):
    """An app of a group is changed in the file of its group, or the next start of the group takes the change back."""
    group = compose_project(d)
    if group:
        ui.say(f"{name} belongs to the app group {group}, so this is changed in the file of the group. Type: {how}")
    return not group


def rebuilt(ui, d, new, keep_env=False):
    """The steps that replace an app by the same one with other settings. new: what "inspect" would say about it.
    None when one of its settings can't be copied safely."""
    e, name = engine(ui), d["Name"].lstrip("/")
    file = f"{SAFE}/{name}.env"
    args, env = run_args(ui, new, file)
    if any("\n" in x for x in env):
        ui.say(f"{name} has a setting of more than one line, so j++ can't copy it safely. Change it by hand.", bad=True)
        return None
    on, root = d.get("State", {}).get("Running"), root_for(e)
    plan = [Run(f"{e} rm -f {name}{OLD}", fine=True, root=root)]
    if env:
        plan += [Run(f"install -d -m 700 {SAFE}"), Put(file, "\n".join(env) + "\n", "600", secret=True)]
        args = args if not root else args
    return plan + [step(ui, f"stop {name}", undo=f"start {name}" if on else None, timeout=120), step(ui, f"rename {name} {name}{OLD}", undo=f"rename {name}{OLD} {name}"),
                   Run(f"{e} {'run -d' if on else 'create'} {args}", undo=f"{e} rm -f {name}")]


def still_runs(ui, d, name, seconds=3):
    if not d.get("State", {}).get("Running"):
        return
    time.sleep(seconds)
    s = inspect(ui, name).get("State", {})
    if not s.get("Running") or s.get("Restarting"):
        ui.say(f"{name} doesn't keep running like this. Type undo to go back, or: why did app {name} stop", bad=True)


WARN = ["The app stops for a moment and starts again. The old one is kept, stopped, so undo brings it back.", "Files inside the app that aren't in a kept folder are gone."]


def ports_now(d):
    out = []
    for port, binds in (d.get("HostConfig", {}).get("PortBindings") or {}).items():
        for b in binds or []:
            ip = b.get("HostIp") or ""
            out.append((f"{ip}:" if ip and ip != "0.0.0.0" and ":" not in ip else "") + f"{b.get('HostPort')}:{port.removesuffix('/tcp')}")
    return out


PORT = re.compile(r"(?:(\d+\.\d+\.\d+\.\d+):)?(\d{1,5}):(\d{1,5})(/udp|/tcp)?")


@action("apps.change")
@guided("Change an app", "Which app", "What", "Setting", "Value")
def change(ui, w, target=None, **said):
    name = app(ui, w, said.get("app") or target)
    d = inspect(ui, name)
    if not alone(ui, name, d):
        return
    words = getattr(ui, "typed", "").lower()
    what = w.pick("What", [("ports", "Its ports"), ("folders", "The folders it keeps"), ("settings", "Its settings   (like TZ or a password)"), ("network", "The app network it is in")],
                  given=next((k for k in ("port", "folder", "network", "setting") if k in words), "") and next({"port": "ports", "folder": "folders", "network": "network", "setting": "settings"}[k] for k in ("port", "folder", "network", "setting") if k in words))
    new = copy.deepcopy(d)
    h = new.setdefault("HostConfig", {})
    if what == "ports":
        now = ports_now(d)
        mine = {m.group(2) for m in map(PORT.fullmatch, now) if m}

        def fits(t):
            for x in t.split():
                m = PORT.fullmatch(x)
                if not m or not 0 < int(m.group(2)) < 65536 or not 0 < int(m.group(3)) < 65536:
                    return f"{x}: first the port here, then : and the port in the app, like 8080:80"
                if m.group(2) not in mine and not port_free(ui, m.group(2)):
                    return f"Port {m.group(2)} is in use already."
            return None
        exposed = [p.removesuffix("/tcp") for p in (d.get("Config", {}).get("ExposedPorts") or {})]
        hint = f" The app itself uses {', '.join(exposed)}." if exposed else ""
        text = w.ask("Ports", f"Port here:port in the app, with spaces between them. 127.0.0.1: before it means only this server.{hint}", " ".join(now), optional=True, check=fits)
        h["PortBindings"], told = {}, text or "no ports"
        for x in text.split():
            m = PORT.fullmatch(x)
            h["PortBindings"].setdefault(m.group(3) + (m.group(4) or "/tcp"), []).append({"HostIp": m.group(1) or "", "HostPort": m.group(2)})
        if (h.get("NetworkMode") or "") == "host":
            ui.say(f"{name} uses the network of the server itself, so its ports can't be changed here. Change them in the app's own settings.", bad=True)
            return
    elif what == "folders":
        now = [f"{m.get('Name') or m.get('Source')}:{m.get('Destination')}{'' if m.get('RW', True) else ':ro'}" for m in d.get("Mounts") or [] if m.get("Type") in ("bind", "volume")]
        text = w.ask("Folders", "Folder here:folder in the app. :ro at the end means only reading:", " ".join(now), optional=True,
                     check=lambda t: next((f"{x}: first the folder here, then : and the folder in the app." for x in t.split() if not re.fullmatch(r"[\w./-]+:/[\w./-]+(:ro)?", x)), None))
        told = text or "no folders"
        new["Mounts"] = []
        for x in text.split():
            here, there, *ro = x.split(":")
            new["Mounts"].append({"Type": "bind" if here.startswith("/") else "volume", "Source": here, "Name": "" if here.startswith("/") else here, "Destination": there, "RW": not ro})
        lost = [x for x in now if x.split(":")[1] not in [m["Destination"] for m in new["Mounts"]]]
        if lost:
            told += f"\nNot in the app any more: {', '.join(lost)}. What is in there stays on this server."
    elif what == "settings":
        img = (inspect(ui, d.get("Image", ""), "image").get("Config") or {}).get("Env") or []
        have = dict(x.split("=", 1) for x in d.get("Config", {}).get("Env") or [] if "=" in x and x not in img)
        key = w.pick("Setting", [(k, f"{k} = {'(hidden)' if SECRET.search(k) else v[:50]}") for k, v in have.items()] + [("", "A new one")]) if have else ""
        if key:
            value = w.ask("Value", f"The new value of {key}. Leave it empty to take the setting away:", optional=True, secret=bool(SECRET.search(key)))
        else:
            line = w.ask("Value", "The setting and its value, like TZ=Asia/Kolkata:", check=lambda t: None if re.match(r"[A-Za-z_]\w*=.", t) else "Write it as NAME=value.")
            key, value = line.split("=", 1)
        env = [x for x in d.get("Config", {}).get("Env") or [] if not x.startswith(key + "=")]
        new["Config"]["Env"] = env + ([f"{key}={value}"] if value else [])
        told = f"{key} is {'hidden' if SECRET.search(key) else value}" if value else f"without {key}"
    else:
        ok, out = ask(ui, "network", "ls", "--format", "{{.Name}}")
        now = h.get("NetworkMode") or "default"
        now = "bridge" if now == "default" else now
        nets = [n for n in out.split() if n not in ("none", now)]
        net = w.pick("App network", [(n, {"bridge": "bridge   (the usual one)", "host": "host   (the network of the server itself, without its own ports)"}.get(n, n)) for n in nets], empty="There is no other network. Type: make an app network")
        h["NetworkMode"] = "default" if net == "bridge" else net
        if net == "host":
            h["PortBindings"] = {}
        told = f"in the network {net}"
    plan = rebuilt(ui, d, new)
    if plan and carry_out(ui, f"Change {name}?", plan, f"{name} is changed.", [f"{what.capitalize()}: {told}", *WARN], undo_what=f"Bring back {name} as it was"):
        still_runs(ui, d, name)


# ---------- limits ----------

is_size = matches(r"\d+(\.\d+)?\s?[kKmMgG]?[bB]?|0", "Like 512M or 2G. 0 means no limit.")


def in_bytes(text):
    m = re.match(r"([\d.]+)\s?([kKmMgG]?)", text)
    return int(float(m.group(1)) * {"": 1048576, "k": 1024, "m": 1048576, "g": 1073741824}[m.group(2).lower()])


def nice(n):
    return f"{n / 1073741824:g} GB" if n >= 1073741824 else f"{n / 1048576:.0f} MB"


@action("apps.limit")
@guided("Limit an app", "Which app", "Memory", "Processors")
def limit(ui, w, target=None, **said):
    name = app(ui, w, said.get("app") or target)
    d = inspect(ui, name)
    h = d.get("HostConfig", {})
    ok, out = ask(ui, "stats", "--no-stream", "--format", "{{.MemUsage}}", name)
    uses = out.split("/")[0].strip() if ok and "/" in out else ""
    whole = int(re.search(r"\d+", open("/proc/meminfo").read()).group()) * 1024
    old_mem, old_cpu = h.get("Memory") or 0, (h.get("NanoCpus") or 0) / 1e9
    mem = w.ask("Memory", f"The most memory it may use, like 512M or 2G. 0 means no limit.{f' Now it uses {uses}.' if uses else ''}", nice(old_mem).replace(" ", "")[:-1] if old_mem else "0",
                check=lambda t: is_size(t) or ("The least is 6M." if 0 < in_bytes(t) < 6291456 else f"The server has only {nice(whole)}." if in_bytes(t) > whole else None))
    cores = os.cpu_count() or 1
    cpu = w.ask("Processors", f"How many processor cores it may use, like 0.5 or 2. The server has {cores}. 0 means no limit.", f"{old_cpu:g}",
                check=lambda t: None if re.fullmatch(r"\d+(\.\d+)?", t) and float(t) <= cores else f"A number from 0 to {cores}.")
    mem, cpu = in_bytes(mem), float(cpu)
    lines = [f"Memory: {nice(mem) if mem else 'no limit'}. Processors: {f'{cpu:g}' if cpu else 'no limit'}.", "When an app needs more memory than that, Linux closes it, and it starts again." if mem else ""]
    group = compose_project(d)
    if (old_mem and not mem) or (old_cpu and not cpu):                      # Docker can't take a limit away from a running app
        if not alone(ui, name, d):
            return
        new = copy.deepcopy(d)
        new["HostConfig"].update(Memory=mem, MemorySwap=mem * 2, NanoCpus=int(cpu * 1e9))
        plan = rebuilt(ui, d, new)
        lines += WARN
    elif not mem and not cpu:
        ui.say(f"{name} has no limits, and it stays like that.")
        return
    else:
        def flags(m, c):
            return " ".join(([f"--memory {m} --memory-swap {m * 2}"] if m else []) + ([f"--cpus {c:g}"] if c else []))
        plan = [step(ui, f"update {flags(mem, cpu)} {name}", undo=f"update {flags(old_mem or (whole if mem else 0), old_cpu or (cores if cpu else 0))} {name}",
                     explain=lambda out: "It uses more than that right now. Choose more, or restart it first." if "smaller than" in out or "busy" in out else None)]
        if group:
            lines.append(f"{name} belongs to the app group {group}. When the group is changed or updated, the limit is gone. To keep it for good, put it into the file: edit a compose file")
    if plan:
        carry_out(ui, f"Limit {name}?", plan, f"{name} may use {nice(mem) if mem else 'any'} memory" + (f" and {cpu:g} processor core{'s' * (cpu != 1)}" if cpu else "") + " now.", [x for x in lines if x])


# ---------- health ----------

DOCTOR = "jpp-app-doctor"


def health_of(d):
    test = (d.get("Config", {}).get("Healthcheck") or {}).get("Test") or []
    return "" if not test or test[0] == "NONE" else " ".join(test[1:])


@action("apps.healthy")
def healthy(ui, target=None):
    rows, sick, all_ = [], [], apps(ui)
    known = inspect_all(ui, [r[0] for r in all_])
    for name, _, state, status, _ in all_:
        d = known.get(name, {})
        test, s = health_of(d), (d.get("State") or {}).get("Health") or {}
        words = {"healthy": "healthy", "unhealthy": "NOT HEALTHY", "starting": "starting"}.get(s.get("Status"), "") if state == "running" else "stopped"
        rows.append((name, words or "runs, no health check", test[:60]))
        if s.get("Status") == "unhealthy" and s.get("Log"):
            sick += [f"## {name}", (s["Log"][-1].get("Output") or "").strip()[-600:] or "The check gave no reason.", ""]
    ui.page("Are the apps healthy?", (table(rows, ["App", "", "How it is checked"], of=lambda r: Thing("app", r[0], running=r[1] != "stopped")) or "There are no apps yet.") + ("\n\n" + "\n".join(sick) if sick else ""))


@action("apps.health")
@guided("Health check for an app", "Which app", "How", "Port", "Page", "When it is sick")
def health(ui, w, target=None, **said):
    e = engine(ui)
    name = app(ui, w, said.get("app") or target)
    d = inspect(ui, name)
    if not alone(ui, name, d):
        return
    now = health_of(d)
    exposed = [int(p.split("/")[0]) for p in {**(d.get("Config", {}).get("ExposedPorts") or {}), **(d.get("HostConfig", {}).get("PortBindings") or {})} if p.endswith("/tcp")]
    how = w.pick("How", [("web", "Does its web page answer?"), ("port", "Does its port answer?"), ("own", "With a command of my own")] + ([("none", f"No check any more   (now: {now[:40]})")] if now else []))
    port = w.ask("Port", "Which port inside the app?", str(min(exposed)) if exposed else "", check=is_number(1, 65535)) if how in ("web", "port") else ""
    page = w.ask("Page", "Which page?", "/", check=lambda t: None if re.fullmatch(r"/[^\s'\"\\$`]*", t) else "It starts with / and has no spaces.") if how == "web" else ""
    if how == "web":
        url = f"http://127.0.0.1:{port}{page}"
        test = f"if command -v curl >/dev/null; then curl -fsS -m 8 -o /dev/null '{url}'; elif command -v wget >/dev/null; then wget -q -T 8 -O /dev/null '{url}'; else bash -c 'exec 3<>/dev/tcp/127.0.0.1/{port}'; fi || exit 1"
    elif how == "port":
        h = f"{int(port):04X}"
        test = f"grep -qiE ':{h} 0{{8,32}}:0000 0A' /proc/net/tcp /proc/net/tcp6 || exit 1"
    elif how == "own":
        test = w.ask("Command", "A command that works when all is well, inside the app:", now) + " || exit 1"
    else:
        test = ""
    restart = w.yes("When it is sick", "Restart it by itself", "Only show it") if test else False
    if test and d.get("State", {}).get("Running"):
        ok, out = ask(ui, "exec", name, "sh", "-c", test, timeout=20)
        if not ok:
            ui.say(f"That check doesn't work in {name} right now, so it would never be healthy: {' '.join(out.split())[-120:] or 'no answer'}", bad=True)
            return
    new = copy.deepcopy(d)
    new["Config"]["Healthcheck"] = {"Test": ["CMD-SHELL", test], "Interval": 30_000_000_000, "Timeout": 10_000_000_000, "Retries": 3, "StartPeriod": 60_000_000_000} if test else {"Test": ["NONE"]}
    new["Config"].setdefault("Labels", {}).pop("jpp.restart", None)
    if restart:
        new["Config"]["Labels"]["jpp.restart"] = "yes"
    plan = rebuilt(ui, d, new)
    if not plan:
        return
    if restart and system.is_active(f"{DOCTOR}.timer") != "active":
        plan += timed(DOCTOR, "Restarts apps that don't answer", f"/bin/sh -c '{e} ps -q -f health=unhealthy -f label=jpp.restart=yes | xargs -r {e} restart'", every="1min")
    lines = ["It is checked every 30 seconds. After 3 failures it counts as sick." if test else "", "Then it is restarted within a minute." if restart else "", *WARN]
    if carry_out(ui, f"{'Check' if test else 'No longer check'} the health of {name}?", plan, f"{name} is checked every 30 seconds. To see it: are the apps healthy" if test else f"{name} isn't checked any more.", [x for x in lines if x], undo_what=f"Bring back {name} as it was"):
        still_runs(ui, d, name)


# ---------- updates by themselves ----------

UPDATER = "jpp-app-updates"


def auto_settings(ui=None):
    try:
        with open(AUTO) as f:
            return json.loads(system.saw(AUTO, f.read()))
    except (OSError, ValueError):
        return {}


@action("apps.auto")
@guided("Apps that update themselves", "Which apps", "Time")
def auto(ui, w, target=None, **said):
    from .jobs import clock, is_clock
    engine(ui)
    now, given = auto_settings(), said.get("app") or target
    on = system.is_active(f"{UPDATER}.timer") == "active"
    names = [r[0] for r in apps(ui)]
    listed = now.get("apps") or []
    choices = [("all", "All apps, also new ones")] + [(n, f"{n}   {'(on, take it out)' if n in listed and on else ''}".rstrip()) for n in names]
    if on:
        choices.append(("off", f"None, turn it off   (now: {'all apps' if now.get('all') else ', '.join(listed)}, at {now.get('at')})"))
    which = w.pick("Which apps", choices, given=given if given in names else "off" if re.search(r"\b(off|stop|no)\b", getattr(ui, "typed", "").lower()) and on else None)
    if which == "off":
        carry_out(ui, "Stop updating apps by themselves?", untimed(UPDATER), "Apps are only updated when you say so.")
        return
    at = clock(w.ask("Time", "At what time, every night?", now.get("at", "04:20"), check=is_clock))
    if which == "all":
        new = {"all": True, "apps": [], "at": at}
    else:
        new = {"all": False, "at": at, "apps": sorted(set(listed) ^ {which} if on and not now.get("all") else {which})}
        if not new["apps"]:
            carry_out(ui, "Stop updating apps by themselves?", untimed(UPDATER), "No app is left, so apps are only updated when you say so.")
            return
    told = "all apps" if new["all"] else ", ".join(new["apps"])
    carry_out(ui, f"Update {told} every night?", [Run("install -d -m 755 /etc/jpp"), Put(AUTO, json.dumps(new, indent=1) + "\n", "644"), *timed(UPDATER, "Updates apps in containers", "--update-apps", calendar=f"*-*-* {at}")],
              f"Every night at {at}: {told}.", ["Each gets the newest image of the version it uses now, like postgres:17, and starts again with the same settings.",
                                                 "An app that doesn't run well afterwards goes back to its old version, and you get an alert (when alerts are set up).",
                                                 "What was done is in: when were the apps updated"])


@action("apps.autolog")
def auto_log(ui, target=None):
    on, s = system.is_active(f"{UPDATER}.timer") == "active", auto_settings()
    ok, out = look(ui, "journalctl", "-u", f"{UPDATER}.service", "-n", "200", "-o", "short-iso", "--no-pager", root=True)
    rows = [re.sub(r"^(\S{10})T(\S{5})\S*\s+\S+\s+\S+?:\s+", r"\1 \2  ", ln) for ln in out.splitlines() if re.search(r"\]: (updated|kept|went back|failed|newest|group)", ln)]
    head = f"On: {'all apps' if s.get('all') else ', '.join(s.get('apps') or [])}, every night at {s.get('at')}." if on else "Off. To turn it on, type: update apps by themselves"
    ui.page("Apps that update themselves", head + "\n\n" + ("\n".join(rows[::-1]) or "Nothing was updated yet."))


def update_one(ui, name):
    """Update one app without a screen. Returns a line that says what happened."""
    e = engine(ui)
    d = inspect(ui, name)
    group = compose_project(d)
    labels = (d.get("Config") or {}).get("Labels") or {}
    img = d.get("Config", {}).get("Image", "")
    ok, out = ui.sh(f"{e} pull -q {q(img)}", 1800)
    if not ok:
        return f"failed    {name}: {img} couldn't be downloaded: {' '.join(out.split())[-150:]}"
    if inspect(ui, img, "image").get("Id", "").replace("sha256:", "") == d.get("Image", "").replace("sha256:", ""):
        return f"newest    {name} already uses the newest {img}"
    if group:
        folder, files = labels.get("com.docker.compose.project.working_dir", ""), labels.get("com.docker.compose.project.config_files", "")
        ok, out = ui.sh(f"cd {q(folder)} && {e} compose -p {q(group)} {' '.join('-f ' + q(f) for f in files.split(',') if f)} up -d {q(labels.get('com.docker.compose.service', ''))}", 600)
        return f"group     {name} of {group} is updated" if ok else f"failed    {name} of {group}: {' '.join(out.split())[-150:]}"
    file = f"{SAFE}/{name}.env"
    args, env = run_args(ui, d, file)
    if any("\n" in x for x in env):
        return f"kept      {name}: it has a setting of more than one line, so update it by hand"
    os.makedirs(SAFE, 0o700, exist_ok=True)
    fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(env) + "\n")
    on = d.get("State", {}).get("Running")
    ok, out = ui.sh(f"{e} rm -f {name}{OLD} >/dev/null 2>&1; {e} stop {name} && {e} rename {name} {name}{OLD} && {e} {'run -d' if on else 'create'} {args}", 300)
    if ok and on:
        for _ in range(20):                     # it has to stay alive, and to be healthy when it has a check
            time.sleep(3)
            s = inspect(ui, name).get("State", {})
            if s.get("Restarting") or not s.get("Running") or (s.get("Health") or {}).get("Status") == "unhealthy":
                ok, out = False, f"it didn't keep running: {(s.get('Error') or '')[:100]}"
                break
            if _ >= 4 and (s.get("Health") or {}).get("Status", "healthy") == "healthy":
                break
    if ok:
        return f"updated   {name} uses the new {img} now"
    ui.sh(f"{e} container inspect {name}{OLD} >/dev/null && {e} rm -f {name}; {e} rename {name}{OLD} {name}; {e} {'start' if on else 'inspect'} {name}")
    return f"went back {name}: the new {img} didn't work, so the old one runs again. {' '.join(out.split())[-150:]}"


def background(names=()):
    """j++ --update-apps, from the timer."""
    ui = Quiet()
    s = auto_settings()
    try:
        rows = [r[0] for r in apps(ui)]
    except Exception as e:
        print(f"failed    {e}")
        return 1
    bad = []
    for name in names or (rows if s.get("all") else [n for n in s.get("apps") or [] if n in rows]):
        try:
            line = update_one(ui, name)
        except Exception as e:                  # one strange app must not stop the others
            line = f"failed    {name}: {e}"
        print(line, flush=True)
        if line.startswith(("failed", "went back")):
            bad.append(line.split(None, 1)[1].removeprefix("back "))
    if bad:
        tell(f"{system.hostname() if hasattr(system, 'hostname') else os.uname().nodename}: an app couldn't be updated", "\n".join(bad))
    return 0


# ---------- holes in images ----------

SCANNER = "aquasec/trivy:latest"


@action("images.scan")
@guided("Look for security holes", "Which image")
def scan(ui, w, target=None, **said):
    e = engine(ui)
    name = image(ui, w, said.get("image") or (inspect(ui, said["app"]).get("Config", {}).get("Image") if said.get("app") else None) or target)
    ui.ready()
    if not inspect(ui, SCANNER, "image") and not ui.sure("Get the scanner?", ["Trivy looks for known security holes in the programs of an image. It is an app itself, about 200 MB, and downloads a list of holes (about 100 MB) once a day.",
                                                                              "It only gets a copy of the image, no access to Docker or to your data.", "", f"This runs: {e} pull {SCANNER}"], 1):
        return
    folder = "/var/lib/jpp/scan"
    size = (inspect(ui, name, "image") or {}).get("Size") or 0
    free = shutil.disk_usage("/var/lib").free
    if free < size + 1.5e9:
        ui.say(f"There is only {system.gigabytes(free)} free. The scan needs about {system.gigabytes(size + 1.5e9)} for a short time. Type: make room on the disk", bad=True)
        return
    bundle = "/etc/ssl/certs/ca-certificates.crt"
    trust = f"-v {bundle}:{bundle}:ro " if os.path.exists(bundle) else ""             # it trusts whom this server trusts, for networks with a certificate authority of their own
    line = (f"set -e; rm -f {folder}/last.json {folder}/last.txt; trap 'rm -f {folder}/image.tar' EXIT; {e} image inspect {SCANNER} >/dev/null 2>&1 || {e} pull {SCANNER}; install -d -m 700 {folder}; {e} save -o {folder}/image.tar {q(name)}; echo Looking for holes, this takes a minute...; "
            f"{e} run --rm --cap-drop ALL --cap-add DAC_READ_SEARCH -v {folder}/image.tar:/image.tar:ro -v jpp-trivy:/root/.cache {trust}{SCANNER} image --input /image.tar --quiet --scanners vuln --format json > {folder}/last.json 2> {folder}/last.txt")
    ui.interactive(line, root=True, wait=False)
    ok, out = look(ui, "cat", f"{folder}/last.json", root=True)
    try:
        found = [(r.get("Target", ""), v) for r in json.loads(out).get("Results") or [] for v in r.get("Vulnerabilities") or []]
    except ValueError:
        began, said = look(ui, "tail", "-c", "700", f"{folder}/last.txt", root=True)
        if not began:                           # it didn't come as far as the scan
            there_ = inspect(ui, SCANNER, "image")
            ui.fail(f"The scanner couldn't be {'started' if there_ else 'downloaded'}, so I can't say anything about the image", "" if there_ else f"Try it by hand to see why: {e} pull {SCANNER}")
            return
        ui.fail("The scan didn't finish, so I can't say anything about the image" + (": the list of holes couldn't be downloaded" if "DB" in said else ""), said)
        return
    order = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"]
    count = {k: sum(v.get("Severity") == k for _, v in found) for k in order}
    rows, seen = [], set()
    for where, v in sorted(found, key=lambda x: (order.index(x[1].get("Severity", "UNKNOWN")), not x[1].get("FixedVersion"), x[1].get("PkgName", ""))):
        key = (v.get("PkgName"), v.get("VulnerabilityID"))
        if v.get("Severity") in ("CRITICAL", "HIGH") and key not in seen:
            seen.add(key)
            rows.append(({"CRITICAL": "very bad", "HIGH": "bad"}[v["Severity"]], v.get("PkgName", "")[:28], v.get("VulnerabilityID", ""), f"fixed in {v['FixedVersion'].split(',')[0][:18]}" if v.get("FixedVersion") else "not fixed yet", (v.get("Title") or "")[:60]))
    fixed = sum(1 for r in rows if r[3].startswith("fixed"))
    head = table([("Very bad", str(count["CRITICAL"])), ("Bad", str(count["HIGH"])), ("Smaller ones", str(count["MEDIUM"] + count["LOW"] + count["UNKNOWN"]))])
    advice = "No known holes." if not found else f"{fixed} of the {len(rows)} serious ones are fixed in newer programs. Usually a newer image has them. Type: update an app" if fixed else "There is no newer version for them yet. Look again in a few days." if rows else "Only small ones. That is normal."
    ui.page(f"Security holes in {name}", head + f"\n\n{advice}\n\n" + (table(rows[:200], ["", "Program", "Hole", "", ""]) if rows else ""))
