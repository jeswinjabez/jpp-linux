"""Containers: apps in Docker or Podman, their images, data, networks and compose groups."""
import concurrent.futures
import glob
import json
import os
import re
import time

from . import notepad, system
from .files import free_name
from .pulse import STILL
from .form import kept
from .steps import (Put, Run, Stop, absolute, action, carry_out, guided, is_name, is_port, lines_of, look, matches, menu, need, q, read, table,
                    there)
from .things import Thing

is_image = matches(r"[a-z0-9][a-zA-Z0-9._/:@-]*", "That doesn't look like an image. Like: nginx, or ghcr.io/company/app:2.1")
BACKUPS = "/var/backups/jpp/apps"
SAFE = "/var/lib/jpp/apps"
OLD = "-before-update"


def engine(ui):
    """"docker" or "podman". Stops with a hint when there is none."""
    for name in ("docker", "podman"):
        if system.have(name):
            if name == "docker" and system.unit_exists("docker") and system.is_active("docker") != "active":
                ui.say("Docker is installed but not running. Type: restart docker", bad=True)
                raise Stop
            return name
    ui.say("There are no containers on this server yet. Type: install docker")
    raise Stop


def root_for(name):
    return name == "podman" or not os.access("/var/run/docker.sock", os.W_OK)


def ask(ui, *args, timeout=60):
    """Ask Docker something. Returns (worked, output)."""
    e = engine(ui)
    return look(ui, e, *args, root=root_for(e), timeout=timeout)


def step(ui, args, undo=None, **kw):
    """A Docker command as a step of a plan. args and undo are what comes after "docker"."""
    e = engine(ui)
    return Run(f"{e} {args}", undo=f"{e} {undo}" if undo else None, root=root_for(e), **kw)


def apps(ui, running=None):
    """[(name, image, state, status, ports)]"""
    ok, out = ask(ui, "ps", "-a", "--format", "{{.Names}}\t{{.Image}}\t{{.State}}\t{{.Status}}\t{{.Ports}}")
    if not ok:
        ui.fail("Docker didn't answer", out)
        raise Stop
    rows = [ln.split("\t") for ln in out.splitlines() if ln.count("\t") == 4]
    return sorted([r for r in rows if not r[0].endswith(OLD) and (running is None or (r[2] == "running") == running)])


def ports_in_words(text):
    """"0.0.0.0:8080->80/tcp, [::]:8080->80/tcp" becomes "8080"."""
    found = []
    for m in re.finditer(r"(?:([\d.]+|\[?::1?\]?):)?(\d+(?:-\d+)?)->", text):
        word = m.group(2) + (" (only here)" if m.group(1) in ("127.0.0.1", "[::1]", "::1") else "")
        if word not in found:
            found.append(word)
    return ", ".join(found)


def app(ui, w, given=None, name="Which app", running=None):
    rows = apps(ui, running)
    if given and given not in [r[0] for r in rows]:
        close = [r[0] for r in rows if given.lower() in r[0].lower() or given.lower() in r[1].lower()]
        given = close[0] if len(close) == 1 else given
        if running is not None and any(r[0] == given for r in apps(ui)):
            ui.say(f"{given} is {'not ' if running else ''}running already." if not running else f"{given} isn't running.")
            raise Stop
    texts = lines_of([(n, "running" if s == "running" else "stopped", i, ports_in_words(p)) for n, i, s, _, p in rows])
    return w.pick(name, list(zip([r[0] for r in rows], texts)), given=given,
                  empty="There are no apps yet. Type: start a new app" if running is None else "No app is running." if running else "All apps are running.")


def inspect(ui, name, kind="container"):
    ok, out = ask(ui, kind, "inspect", name) if kind != "container" else ask(ui, "inspect", name)
    try:
        return json.loads(out)[0] if ok else {}
    except (ValueError, IndexError):
        return {}


def inspect_all(ui, names, kind="container"):
    """The same for many, with one question: {name: what Docker knows}."""
    found, names = {}, list(names)
    for n in range(0, len(names), 200):
        ok, out = ask(ui, kind, "inspect", *names[n:n + 200])
        try:                                                # it prints what it has, also when one of them is gone meanwhile
            found.update({d.get("Name", "").lstrip("/"): d for d in json.loads(out[out.index("["):out.rindex("]") + 1])})
        except ValueError:
            pass
    return found


def date(text):
    return str(text or "")[:16].replace("T", " ") if not str(text).startswith("0001") else "-"


# ---------- running apps ----------

@action("apps.list")
def show(ui, target=None):
    rows = apps(ui)
    if not rows:
        ui.say("There are no apps yet. Type: start a new app")
        return
    i = ui.choose("Apps", lines_of([(n, "running" if s == "running" else "stopped", st, i, ports_in_words(p)) for n, i, s, st, p in rows]),
                  things=[Thing("app", n, running=s == "running") for n, _, s, _, _ in rows])
    if i is not None:
        what_with(ui, rows[i][0], rows[i][2] == "running")


def what_with(ui, name, on):
    """What can be done with one app."""
    from .steps import ACTIONS
    acts = [("Details", "apps.details"), ("Logs", "apps.logs")]
    acts += [("Restart", "apps.restart"), ("Stop", "apps.stop"), ("Go inside", "apps.shell")] if on else [("Start", "apps.start"), ("Why did it stop?", "apps.why")]
    acts += [("Update it", "apps.update"), ("Start with the server on or off", "apps.boot"), ("Remove it", "apps.remove")]
    menu(ui, f"{name}: {'running' if on else 'stopped'}", [(t, lambda a=a: ACTIONS[a](ui, name)) for t, a in acts], about=Thing("app", name, running=on))


@action("apps.state")
def state(ui, target=None):
    """What the numbers Running and Stopped on the home screen count: the services behind websites, databases and mail, and the
    containers. target: running or stopped, None for all of them with the stopped ones first."""
    from .steps import ACTIONS
    here, began = ui.live.pulse.here, time.monotonic()
    while ui.live.pulse.running and not here.known and time.monotonic() - began < 15:       # a click right after j++ opened
        system.rest(0.1)
    about = {n: d for n, _, d in system.list_services()} if here.apps else {}
    rows = [(n, "running" if system.is_active(n) == "active" else "stopped", about.get(n, "service"), "") for n in sorted(here.apps)]
    if here.boxes:
        rows += [(n, "running" if s == "running" else "stopped", f"container, {st}", ports_in_words(p)) for n, _, s, st, p in apps(ui) if s == "running" or s in STILL]
    boxes = {r[0] for r in rows[len(here.apps):]}
    rows = sorted((r for r in rows if target in (None, r[1])), key=lambda r: (r[1] == "running", r[0]))
    if not rows:
        name, says = {"running": ("Running", "No app is running yet."), "stopped": ("Stopped", "No app is stopped.")}.get(target, ("Running and stopped", "There are no apps yet."))
        ui.page(name, says)
        return
    i = ui.choose({"running": "Running", "stopped": "Stopped"}.get(target, "Running and stopped"), lines_of(rows),
                  things=[Thing("app", r[0], running=r[1] == "running") if r[0] in boxes else Thing("service", r[0], state="active" if r[1] == "running" else "inactive") for r in rows])
    if i is not None and rows[i][0] in boxes:
        what_with(ui, rows[i][0], rows[i][1] == "running")
    elif i is not None:
        ACTIONS["services.all"](ui, rows[i][0])


def port_free(ui, port):
    ok, out = look(ui, "ss", "-Hltn", f"sport = :{port}")
    return not (ok and out.strip())


@action("apps.new")
@guided("Start a new app", "Image", "Name", "Port", "Folders", "Settings")
def new(ui, w, target=None, **said):
    e = engine(ui)
    image = w.ask("Image", "Which image? Like nginx or postgres:17", given=said.get("image") or target, check=is_image)
    info = inspect(ui, image, "image")
    if not info:
        if not ui.may_change(f"download {image}"):
            return
        ui.interactive(f"{e} pull {q(image)}", root=root_for(e), wait=False)       # it tells which port and folders it needs
        info = inspect(ui, image, "image")
        if not info:
            ui.say(f"{image} couldn't be downloaded. Is the name right, and is there internet?", bad=True)
            return
    taken = [r[0] for r in apps(ui)]
    guess = re.sub(r"[:@][^/]*$", "", image).split("/")[-1]
    name = w.ask("Name", "Name for the app:", guess if guess not in taken else "", given=said.get("name"),
                 check=lambda t: is_name(t) or (f"There's already an app called {t}." if t in taken else None))
    inside = sorted(int(p.split("/")[0]) for p in ((info.get("Config") or {}).get("ExposedPorts") or {}) if p.split("/")[0].isdigit() and p.endswith("tcp"))
    options = []
    where, outside, inner = "", "", ""
    if inside or w.yes("Port", "It has a port that others use", "It needs no port"):
        inner = str(inside[0]) if len(inside) == 1 else w.ask("Port inside", "Port inside the app:", str(inside[0]) if inside else "", check=is_port)
        free = next((p for p in [int(inner)] + list(range(8080, 8180)) if port_free(ui, p) and p >= 1024 or p == int(inner) and port_free(ui, p)), 8080)
        outside = w.ask("Port", f"The app uses port {inner}. Which port on this server?", str(free),
                        check=lambda t: is_port(t) or (None if port_free(ui, int(t)) else f"Port {t} is in use already."))
        where = w.pick("Who may reach it", [("127.0.0.1:", "Only this server   (then send a website to it)"), ("", "Everybody who can reach this server")])
        options.append(f"-p {where}{outside}:{inner}")
    volumes = sorted((info.get("Config") or {}).get("Volumes") or {})
    hint = f" The app keeps its data in {volumes[0]}." if volumes else ""
    folders = w.ask("Folders", "Folders to keep, like /srv/data:/data." + hint, " ".join(f"{name}-data{n or ''}:{v}" for n, v in enumerate(volumes)), optional=True,
                    check=lambda t: next((f"{x}: first the folder here, then : and the folder in the app." for x in t.split() if not re.fullmatch(r"[\w./-]+:/[\w./-]+(:ro)?", x)), None))
    options += [f"-v {q(x)}" for x in folders.split()]
    env = w.ask("Settings", "Settings, like TZ=Asia/Kolkata PASSWORD=secret:", optional=True,
                check=lambda t: next((f"{x}: write it as NAME=value." for x in _split(t) if not re.match(r"[A-Za-z_]\w*=", x)), None))
    pairs = _split(env)
    if pairs:
        options.append("--env-file /dev/stdin")
    args = f"run -d --name {name} --restart unless-stopped {' '.join(options)} {q(image)}".replace("  ", " ")
    shown = f"{e} {args}" + (f"   (with {', '.join(p.split('=')[0] for p in pairs)})" if pairs else "")
    lines = [f"{name} starts now, and again after every restart of the server."]
    if outside and not where:
        lines.append(f"Docker opens port {outside} itself, also when the firewall is on." if e == "docker" else f"To let others in, the firewall must let port {outside} in.")
    if carry_out(ui, f"Start {name}?", [step(ui, args, undo=f"rm -f {name}", data="\n".join(pairs) + "\n" if pairs else None, show=shown)], f"{name} is started.", lines):
        system.rest(1.5)
        state = inspect(ui, name).get("State", {})
        if not state.get("Running") or state.get("Restarting"):
            ui.say(f"{name} stopped right away. Type: why did app {name} stop", bad=True)
        elif outside:
            ui.say(f"{name} runs on port {outside}." + (f" To give it a name on the internet, type: send DOMAIN to port {outside}" if where else ""))


def _split(text):
    import shlex
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


@action("apps.details")
@guided("Details of an app", "Which app")
def details(ui, w, target=None, **said):
    name = app(ui, w, said.get("app") or target)
    d = inspect(ui, name)
    s, c, h = d.get("State", {}), d.get("Config", {}), d.get("HostConfig", {})
    nets = (d.get("NetworkSettings") or {}).get("Networks") or {}
    ports = [f"{b.get('HostIp') or '*'}:{b.get('HostPort')} to {p}" for p, bs in ((d.get("NetworkSettings") or {}).get("Ports") or {}).items() for b in bs or []]
    rows = [("App", name), ("Image", c.get("Image", "")), ("State", s.get("Status", "?") + (f", {s['Health']['Status']}" if s.get("Health") else "")),
            ("Started", date(s.get("StartedAt"))), ("Restarts so far", str(d.get("RestartCount", 0))),
            ("Starts with the server", "yes" if (h.get("RestartPolicy") or {}).get("Name") in ("always", "unless-stopped") else "no")]
    rows += [("Port" if n == 0 else "", p) for n, p in enumerate(dict.fromkeys(ports))]
    rows += [("Folder" if n == 0 else "", f"{m.get('Name') or m.get('Source')} to {m.get('Destination')}{'' if m.get('RW', True) else ' (only reading)'}") for n, m in enumerate(d.get("Mounts") or [])]
    rows += [("Network" if n == 0 else "", f"{k}  {v.get('IPAddress') or ''}") for n, (k, v) in enumerate(nets.items())]
    rows += [("Settings", " ".join(x.split("=")[0] for x in c.get("Env") or []) + "   (values are hidden)")]
    ui.page(f"The app {name}", table(rows), things=Thing("app", name, running=s.get("Running")))


@action("apps.ports")
@guided("Ports of an app", "Which app")
def app_ports(ui, w, target=None, **said):
    name = app(ui, w, said.get("app") or target)
    d = inspect(ui, name)
    open_ = (d.get("NetworkSettings") or {}).get("Ports") or {}
    rows = [(b.get("HostPort", "-"), "only from this server" if (b.get("HostIp") or "").startswith(("127.", "::1")) else "everybody who can reach this server", p)
            for p, bs in open_.items() for b in bs or []]
    closed = [p for p, bs in open_.items() if not bs]
    ui.page(f"Ports of {name}", (table(list(dict.fromkeys(rows)), ["Port here", "Who can use it", "In the app"]) or f"{name} has no port that others can use.") +
            (f"\n\nOnly other apps in the same network can use: {', '.join(closed)}" if closed else "") +
            ("" if d.get("State", {}).get("Running") else f"\n\n{name} is stopped, so its ports are closed now."), things=Thing("app", name, running=d.get("State", {}).get("Running")))


@action("apps.use")
def use(ui, target=None, **said):
    """target: one app, or all of them."""
    only = [target] if target else []
    ui.say("Measuring...")
    ok, out = ask(ui, "stats", "--no-stream", "--format", "{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}\t{{.NetIO}}\t{{.BlockIO}}", *only)
    rows = [ln.split("\t") for ln in out.splitlines() if ln.count("\t") == 5]

    def number(t):
        m = re.match(r"[\d.]+", t)
        return float(m.group()) if m else 0
    rows.sort(key=lambda r: -number(r[3]))
    ui.page("Memory and processor per app", table(rows, ["App", "CPU", "Memory", "", "Network in / out", "Disk read / write"], of=lambda r: Thing("app", r[0], running=True)) or "No app is running.")


@action("apps.shell")
@guided("Go inside an app", "Which app")
def shell(ui, w, target=None, **said):
    e, name = engine(ui), app(ui, w, said.get("app") or target, running=True)
    ui.interactive(f"{e} exec -it {q(name)} sh -c 'command -v bash >/dev/null && exec bash || exec sh'", root=root_for(e), wait=False,
                   note="You're inside the app. Changes here are gone after an update of the app. Type exit to come back.")


@action("apps.files")
@guided("Copy a file in or out", "Which way", "Which app", "File", "To")
def files(ui, w, target=None, **said):
    words = getattr(ui, "typed", "").lower()
    way = w.pick("Which way", [("in", "Into the app"), ("out", "Out of the app")], given="out" if "out of" in words else "in" if "into" in words else None)
    name = app(ui, w, said.get("app") or target)
    if way == "in":
        path = w.path("File", "Which file or folder?", given=said.get("path"))
        to = w.ask("To", "To which folder in the app?", "/tmp", check=lambda t: None if t.startswith("/") else "Start with /")
        carry_out(ui, f"Copy {os.path.basename(path)} into {name}?", [step(ui, f"cp {q(path)} {q(name + ':' + to)}")], f"{os.path.basename(path)} is in {name} now, in {to}.",
                  ["It is gone after an update of the app, unless this folder is kept outside."])
    else:
        path = w.ask("File", "Which file or folder in the app?", check=lambda t: None if t.startswith("/") else "Start with /")
        home = getattr(ui, "folder", None) or os.path.expanduser("~")
        to = os.path.join(home, free_name(home, os.path.basename(path.rstrip("/")) or "copy"))
        carry_out(ui, f"Copy {path} out of {name}?", [step(ui, f"cp {q(name + ':' + path)} {q(to)}"), Run(f"chown -R {system.me()}: {q(to)}", undo=f"rm -rf {q(to)}")], f"It is in {to}.", ask=False)


def run_args(ui, d, env_file):
    """The "docker run" that makes this container again, and its settings (which can hold passwords)."""
    c, h = d.get("Config", {}), d.get("HostConfig", {})
    img = (inspect(ui, d.get("Image", ""), "image").get("Config") or {})
    name = d.get("Name", "").lstrip("/")
    out = [f"--name {name}"]
    policy = h.get("RestartPolicy") or {}
    if policy.get("Name") not in (None, "", "no"):
        out.append(f"--restart {policy['Name']}" + (f":{policy['MaximumRetryCount']}" if policy.get("MaximumRetryCount") else ""))
    for port, binds in (h.get("PortBindings") or {}).items():
        for b in binds or []:
            ip = b.get("HostIp") or ""
            out.append("-p " + (f"[{ip}]:" if ":" in ip else f"{ip}:" if ip and ip != "0.0.0.0" else "") + f"{b.get('HostPort', '')}:{port}")
    if h.get("PublishAllPorts"):
        out.append("-P")
    for m in d.get("Mounts") or []:
        if m.get("Type") in ("bind", "volume"):
            out.append("-v " + q(f"{m.get('Name') or m.get('Source')}:{m.get('Destination')}{'' if m.get('RW', True) else ':ro'}"))
    out += [f"--tmpfs {q(k + (':' + v if v else ''))}" for k, v in (h.get("Tmpfs") or {}).items()]
    net = h.get("NetworkMode") or "default"
    if net not in ("default", "bridge", "podman", "pasta", "slirp4netns"):
        out.append(f"--network {q(net)}")
        for a in ((d.get("NetworkSettings") or {}).get("Networks") or {}).get(net, {}).get("Aliases") or []:
            if a != d.get("Id", "")[:12] and a != name:
                out.append(f"--network-alias {q(a)}")
    for flag, value, usual in (("--user", c.get("User"), img.get("User")), ("--workdir", c.get("WorkingDir"), img.get("WorkingDir"))):
        if value and value != usual:
            out.append(f"{flag} {q(value)}")
    if c.get("Hostname") and not d.get("Id", "").startswith(c["Hostname"]) and net != "host":
        out.append(f"--hostname {q(c['Hostname'])}")
    for flag, key in (("--add-host", "ExtraHosts"), ("--cap-add", "CapAdd"), ("--cap-drop", "CapDrop"), ("--dns", "Dns"), ("--security-opt", "SecurityOpt")):
        out += [f"{flag} {q(x)}" for x in h.get(key) or [] if not (key == "SecurityOpt" and x.startswith("label="))]
    out += [f"--device {q(x['PathOnHost'] + ':' + x['PathInContainer'])}" for x in h.get("Devices") or [] if x.get("PathOnHost")]
    for flag, key in (("--privileged", "Privileged"), ("--init", "Init"), ("--read-only", "ReadonlyRootfs")):
        out += [flag] if h.get(key) else []
    for flag, key in (("--memory", "Memory"), ("--cpu-shares", "CpuShares"), ("--pids-limit", "PidsLimit")):
        if (h.get(key) or 0) > 0 and not (key == "PidsLimit" and h[key] == 2048):
            out.append(f"{flag} {h[key]}")
    if h.get("NanoCpus"):
        out.append(f"--cpus {h['NanoCpus'] / 1e9:g}")
    if h.get("ShmSize") and h["ShmSize"] not in (67108864, 65536000):
        out.append(f"--shm-size {h['ShmSize']}")
    out += [f"--{k.lower()[:3]} {q(h[k])}" for k in ("PidMode", "IpcMode") if h.get(k) in ("host",)]
    for k, v in (c.get("Labels") or {}).items():
        if (img.get("Labels") or {}).get(k) != v and not k.startswith("io.podman"):
            out.append(f"--label {q(f'{k}={v}')}")
    check = c.get("Healthcheck") or {}
    if check.get("Test") and check != (img.get("Healthcheck") or {}):
        test = check["Test"]
        out.append("--no-healthcheck" if test[0] == "NONE" else f"--health-cmd {q(test[1] if test[0] == 'CMD-SHELL' else ' '.join(map(q, test[1:])))}")
        out += [f"--health-{k} {check[v] / 1e9:g}s" for k, v in (("interval", "Interval"), ("timeout", "Timeout"), ("start-period", "StartPeriod")) if check.get(v) and test[0] != "NONE"]
        out += [f"--health-retries {check['Retries']}"] if check.get("Retries") and test[0] != "NONE" else []
    env = [e for e in c.get("Env") or [] if e not in (img.get("Env") or []) and not e.startswith(("container=", "HOSTNAME=", "HOME=", "TERM="))]
    if env:
        out.append(f"--env-file {env_file}")
    entry, cmd = c.get("Entrypoint") or [], c.get("Cmd") or []
    entry, cmd = [x if isinstance(x, list) else [x] for x in (entry, cmd)]
    tail = [q(c.get("Image", ""))]
    if entry and entry != (img.get("Entrypoint") or []):
        out.append(f"--entrypoint {q(entry[0])}")
        tail += [q(x) for x in entry[1:]]
    if cmd != (img.get("Cmd") or []):
        tail += [q(x) for x in cmd]
    return " ".join(out + tail), env


def compose_project(d):
    return ((d.get("Config") or {}).get("Labels") or {}).get("com.docker.compose.project")


@action("apps.update")
@guided("Update an app", "Which app")
def update(ui, w, target=None, **said):
    e, name = engine(ui), app(ui, w, said.get("app") or target)
    d = inspect(ui, name)
    if compose_project(d):
        ui.say(f"{name} belongs to the app group {compose_project(d)}. To update it, type: update an app group")
        return
    image = d.get("Config", {}).get("Image", "")
    if not ui.may_change(f"download {image}"):
        return
    ui.interactive(f"{e} pull {q(image)}", root=root_for(e), wait=False)
    fresh = inspect(ui, image, "image").get("Id")
    if not fresh:
        ui.say(f"{image} couldn't be downloaded, so nothing was changed.", bad=True)
        return
    if fresh.replace("sha256:", "") == d.get("Image", "").replace("sha256:", ""):
        ui.say(f"{name} already uses the newest {image}.")
        return
    file = f"{SAFE}/{name}.env"
    args, env = run_args(ui, d, file)
    on = d.get("State", {}).get("Running")
    if any("\n" in x for x in env):
        ui.say(f"{name} has a setting of more than one line, so j++ can't copy it safely. Update it by hand.", bad=True)
        return
    plan = [Run(f"{e} rm -f {name}{OLD}", fine=True, root=root_for(e))]
    if env:
        plan += [Run(f"install -d -m 700 {SAFE}"), Put(file, "\n".join(env) + "\n", "600", secret=True)]
    plan += [step(ui, f"stop {name}", undo=f"start {name}" if on else None, timeout=120), step(ui, f"rename {name} {name}{OLD}", undo=f"rename {name}{OLD} {name}"),
             Run(f"{e} {'run -d' if on else 'create'} {args}", undo=f"{e} rm -f {name}")]
    if carry_out(ui, f"Update {name}?", plan, f"{name} uses the new {image} now.",
                 ["The app stops for a moment and starts again with the new image and the same settings, ports and folders.",
                  "The old one is kept, stopped, so undo brings it back.", "Files inside the app that aren't in a kept folder are gone."]) and on:
        system.rest(3)
        if not inspect(ui, name).get("State", {}).get("Running"):
            ui.say(f"The new {name} doesn't keep running. Type undo to go back to the old one, or: why did app {name} stop", bad=True)


@action("apps.remove")
@guided("Remove an app", "Which app")
def remove(ui, w, target=None, **said):
    e, name = engine(ui), app(ui, w, said.get("app") or target)
    d = inspect(ui, name)
    file = f"{SAFE}/{name}-{time.strftime('%Y%m%d-%H%M%S')}.env"
    args, env = run_args(ui, d, file)
    plan = [Run(f"install -d -m 700 {SAFE}"), Put(file, "\n".join(env) + "\n", "600", secret=True)] if env else []
    plan.append(Run(f"{e} rm -f {name}", undo=f"{e} run -d {args}"))
    if inspect(ui, name + OLD):                     # the one that was kept when it was updated
        plan.append(Run(f"{e} rm -f {name}{OLD}", fine=True))
    carry_out(ui, f"Remove the app {name}?", plan, f"The app {name} is removed.",
              ["It stops. Its image, its volumes and its folders on this server stay, so undo can start it again.",
               "Files inside the app that aren't in a kept folder are gone."], undo_what=f"Start {name} again")


@action("apps.install")
@guided("Install Docker or Podman", "Which one")
def install(ui, w, target=None, **said):
    words = getattr(ui, "typed", "").lower()
    kind = w.pick("Which one", [("docker", "Docker   (what most apps and guides use)"), ("podman", "Podman   (works without a program in the background)")],
                  given="podman" if "podman" in words else "docker" if "docker" in words else None)
    if system.have(kind):
        ui.say(f"{kind.capitalize()} is already installed.")
        return
    wish = ["docker.io", "docker-cli", "docker-compose-v2", "docker-compose"] if kind == "docker" else ["podman", "podman-compose"]
    if ui.can_admin() and ui.may_change(f"install {kind}"):
        ui.say("Looking for the newest version...")
        ui.capture(["apt-get", "update", "-q"], root=True, timeout=300)
    there_ = [p for p in wish if re.search(r"Candidate: (?!\(none\))", look(ui, "apt-cache", "policy", p)[1])]
    if "docker-compose-v2" in there_ and "docker-compose" in there_:
        there_.remove("docker-compose")
    if need(ui, " ".join(there_ or wish[:1]), f"{kind.capitalize()} runs apps in containers: each with everything it needs, apart from the rest of the server.", kind):
        ui.say(f"{kind.capitalize()} is installed. Next: start a new app")


def docker_here(ui, why):
    """Is Docker there and running? For jobs that need Docker itself; offers to install it."""
    if not system.have("docker"):
        there_ = [p for p in ("docker.io", "docker-cli", "docker-compose") if re.search(r"Candidate: (?!\(none\))", look(ui, "apt-cache", "policy", p)[1])]
        if not need(ui, " ".join(there_ or ["docker.io"]), why, "docker"):
            return False
    if system.unit_exists("docker") and system.is_active("docker") != "active":
        ui.say("Docker is installed but not running. Type: restart docker", bad=True)
        return False
    return True


# ---------- start and stop ----------

def _do(ui, w, given, verb, back, done, running, ask_first=False, lines=()):
    name = app(ui, w, given, running=running)
    carry_out(ui, f"{verb.capitalize()} {name}?", [step(ui, f"{verb} {name}", undo=f"{back} {name}" if back else None, timeout=120)], f"{name} is {done}.", lines, ask=ask_first)


@action("apps.restart")
@guided("Restart an app", "Which app")
def restart(ui, w, target=None, **said):
    _do(ui, w, said.get("app") or target, "restart", None, "restarted", None)


@action("apps.stop")
@guided("Stop an app", "Which app")
def stop(ui, w, target=None, **said):
    _do(ui, w, said.get("app") or target, "stop", "start", "stopped", True, True, ["Its data stays. It starts again when you say so."])


@action("apps.start")
@guided("Start an app", "Which app")
def start(ui, w, target=None, **said):
    _do(ui, w, said.get("app") or target, "start", "stop", "started", False)


@action("apps.boot")
@guided("Start with the server on or off", "Which app")
def boot(ui, w, target=None, **said):
    name = app(ui, w, said.get("app") or target)
    now = (inspect(ui, name).get("HostConfig", {}).get("RestartPolicy") or {}).get("Name") or "no"
    on = now in ("always", "unless-stopped")
    carry_out(ui, f"Start {name} with the server: {'off' if on else 'on'}?", [step(ui, f"update --restart {'no' if on else 'unless-stopped'} {name}", undo=f"update --restart {now} {name}")],
              f"{name} {'does not start by itself any more' if on else 'starts by itself after a restart of the server, and after a crash'}.", [f"It is {'on' if on else 'off'} now."])


CODES = {0: "it was done, or it was stopped normally", 1: "the app had an error. The log below usually says which", 2: "the app was started in a wrong way", 125: "Docker couldn't start it",
         126: "its program isn't allowed to run", 127: "its program isn't in the image", 137: "it was closed by force", 139: "it crashed", 143: "it was asked to stop"}


@action("apps.why")
@guided("Why did an app stop?", "Which app")
def why(ui, w, target=None, **said):
    name = app(ui, w, said.get("app") or target)
    d = inspect(ui, name)
    s = d.get("State", {})
    if s.get("Running") and not s.get("Restarting") and not d.get("RestartCount"):
        ui.say(f"{name} is running since {date(s.get('StartedAt'))}.")
        return
    code = s.get("ExitCode", 0)
    cause = "The memory was full, so Linux closed it" if s.get("OOMKilled") else CODES.get(code, f"it ended with code {code}")
    ok, out = ask(ui, "logs", "--tail", "40", name)
    ui.page(f"Why did {name} stop?", table([("Stopped", date(s.get("FinishedAt"))), ("Reason", cause[0].upper() + cause[1:]), ("Docker says", s.get("Error") or "-"),
                                            ("Restarts so far", str(d.get("RestartCount", 0)))]) + "\n\n## The last lines of its log\n" + (out.strip() or "Its log is empty."))


@action("apps.docker")
def docker(ui, target=None):
    e = "docker" if system.unit_exists("docker") else "podman" if system.have("podman") else None
    if e != "docker":
        ui.say("Podman has no program in the background, so there's nothing to restart." if e else "Docker isn't installed. Type: install docker")
        return
    carry_out(ui, "Restart Docker?", ["systemctl reset-failed docker || true", "systemctl restart docker"], "Docker is restarted.",
              ["All apps stop for a moment. The ones that start with the server come back by themselves."])


# ---------- logs ----------

@action("apps.logs")
@guided("App logs", "Which app")
def logs(ui, w, target=None, **said):
    name = app(ui, w, said.get("app") or target)
    ok, out = ask(ui, "logs", "--tail", "400", "-t", name)
    ui.page(f"Log of {name} (newest last)", re.sub(r"(?m)^(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)\S*", r"\1 \2", out).strip() or "Its log is empty.")


@action("apps.live")
@guided("Live app log", "Which app")
def live(ui, w, target=None, **said):
    e, name = engine(ui), app(ui, w, said.get("app") or target, running=True)
    notepad.live(ui, f"Live log of {name}", [e, "logs", "-f", "--tail", "200", "-t", name], root=root_for(e))


def _logs(ui, names):
    """[(name, the end of its log)], asked side by side: a server can have a hundred of them."""
    first = [(n, ask(ui, "logs", "--tail", "3000", n)[1]) for n in names[:1]]          # this one asks for admin rights when they are missing
    e = engine(ui)
    cmd = (["sudo", "-n"] if root_for(e) and os.geteuid() != 0 else []) + [e, "logs", "--tail", "3000"]
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        return first + list(zip(names[1:], pool.map(lambda n: system.run([*cmd, n], timeout=60)[1], names[1:])))


def _grep(ui, names, pattern):
    out = []
    for name, text in _logs(ui, names):
        hits = [ln for ln in text.splitlines() if re.search(pattern, ln, re.I)][-60:]
        out += [f"## {name}"] + hits + [""] if hits else []
    return "\n".join(out)


@action("apps.errors")
def errors(ui, target=None, **said):
    names = [said.get("app") or target] if said.get("app") or target else [r[0] for r in apps(ui)]
    ui.page("Errors in the app logs", _grep(ui, names, r"\b(error|fatal|exception|panic|critical|fail(ed|ure)?)\b") or "No errors found.")


@action("apps.search")
@guided("Search app logs", "What")
def search(ui, w, target=None, **said):
    text = w.ask("What", "Search all app logs for:", given=said.get("text") or target)
    ui.page(f"App logs with {text}", _grep(ui, [r[0] for r in apps(ui)], re.escape(text)) or "Nothing found.")


@action("apps.events")
def events(ui, target=None):
    words = {"start": "started", "die": "ended", "stop": "was stopped", "kill": "was told to stop", "create": "was made", "destroy": "was removed", "oom": "used too much memory",
             "restart": "was restarted", "pull": "was downloaded", "rename": "got a new name", "health_status: unhealthy": "doesn't answer well", "remove": "was removed", "died": "ended"}
    ok, out = ask(ui, "events", "--since", "24h", "--until", "0s", "--format", "{{json .}}", timeout=30)
    rows = []
    for ln in out.splitlines():
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        what = e.get("Action") or e.get("Status") or ""
        name = (e.get("Actor", {}).get("Attributes") or {}).get("name") or e.get("Name") or e.get("from", "")
        if what in words and not re.fullmatch(r"[0-9a-f]{64}", str(name)):
            when = e.get("time")
            rows.append((time.strftime("%d %b %H:%M", time.localtime(when)) if isinstance(when, int) else date(e.get("Time")), str(name), words[what]))
    ui.page("The last 24 hours", table(rows[::-1]) or "Nothing happened to the apps.")


# ---------- images ----------

def images(ui):
    ok, out = ask(ui, "images", "--format", "{{.Repository}}:{{.Tag}}\t{{.ID}}\t{{.Size}}\t{{.CreatedSince}}")
    return [r for r in (ln.split("\t") for ln in out.splitlines()) if len(r) == 4]


def image(ui, w, given=None):
    rows = images(ui)
    keys = [r[1] if r[0].endswith("<none>") else r[0] for r in rows]
    if given and ":" not in given and f"{given}:latest" in keys:
        given += ":latest"
    return w.pick("Which image", list(zip(keys, lines_of([(r[0], r[2], r[3]) for r in rows]))), given=given, empty="There are no images yet.")


@action("images.list")
def image_list(ui, target=None):
    used, rows = {r[1] for r in apps(ui)}, images(ui)
    ui.page("Images", table([(n, size, made, "in use" if n in used or n.removesuffix(":latest") in used else "") for n, _, size, made in rows], ["Image", "Size", "Made", ""],
                            of=[Thing("image", id_ if n.endswith("<none>") else n, named=not n.endswith("<none>")) for n, id_, _, _ in rows]) or "There are no images yet.")


def used_by(ui, name):
    """The apps that were made from an image."""
    id_ = inspect(ui, name, "image").get("Id", "?").replace("sha256:", "")
    rows = apps(ui)
    known = inspect_all(ui, [r[0] for r in rows])
    return [r for r in rows if r[1] in (name, name.removesuffix(":latest")) or known.get(r[0], {}).get("Image", "").replace("sha256:", "") == id_]


@action("images.apps")
@guided("Apps that use an image", "Which image")
def image_apps(ui, w, target=None, **said):
    name = image(ui, w, said.get("image") or target)
    rows = [(n, "running" if s == "running" else "stopped", st) for n, _, s, st, _ in used_by(ui, name)]
    if rows:
        ui.page(f"Apps that use {name}", table(rows, ["App", "", ""], of=lambda r: Thing("app", r[0], running=r[1] == "running")))
    else:
        ui.say(f"No app uses {name}. It can go, and comes back by itself when an app needs it.")


@action("images.size")
@guided("Size of an image", "Which image")
def image_size(ui, w, target=None, **said):
    name = image(ui, w, said.get("image") or target)
    d = inspect(ui, name, "image")
    ui.say(f"{name} takes {system.gigabytes(d.get('Size') or 0)}. It was made {date(d.get('Created'))[:10]}, in {system.many(len((d.get('RootFS') or {}).get('Layers') or []), 'layer')}.")


@action("images.pull")
@guided("Download an image", "Which image")
def pull(ui, w, target=None, **said):
    e, name = engine(ui), w.ask("Which image", "Which image? Like nginx or postgres:17", given=said.get("image") or target, check=is_image)
    ui.interactive(f"{e} pull {q(name)}", root=root_for(e), wait=False)
    ui.say(f"{name} is here now. To start it, type: start a new app from {name}" if inspect(ui, name, "image") else f"{name} couldn't be downloaded. Is the name right?", bad=not inspect(ui, name, "image"))


@action("images.remove")
@guided("Remove an image", "Which image")
def image_remove(ui, w, target=None, **said):
    name = image(ui, w, said.get("image") or target)
    carry_out(ui, f"Remove the image {name}?", [step(ui, f"rmi {q(name)}", undo=f"pull {q(name)}" if ":" in name else None)], f"The image {name} is removed.",
              ["Apps that use it must be removed first. Undo downloads it again."])


@action("images.clean")
def clean(ui, target=None):
    carry_out(ui, "Remove images that no app uses?", [step(ui, "image prune -a -f", timeout=600)], "The unused images are gone.",
              ["Apps and their data stay. An image comes back by itself when an app needs it."]) and ui.page("Cleaned up", ui.last_output)


@action("images.build")
@guided("Make an image from a folder", "Which folder", "Name")
def build(ui, w, target=None, **said):
    e = engine(ui)
    folder = w.path("Which folder", "Folder with the Dockerfile?", "folder", given=said.get("path") or target,
                    check=lambda t: there(t) or (None if glob.glob(t + "/Dockerfile") + glob.glob(t + "/Containerfile") else "There's no Dockerfile in that folder."))
    name = w.ask("Name", "Name for the image:", re.sub(r"[^a-z0-9._-]", "-", os.path.basename(folder).lower()), check=is_image)
    cmd = f"{e} build -t {q(name)} {q(folder)}"
    if ui.confirm(f"Make the image {name}?", [f"This runs: {cmd}"], 1):
        code = ui.interactive(cmd, root=root_for(e))
        ui.say(f"The image {name} is ready. To start it, type: start a new app from {name}" if code == 0 else "Making the image didn't work. The reason was on the screen just now.", bad=code != 0)


@action("images.save")
@guided("Save an image to a file", "Which image")
def save(ui, w, target=None, **said):
    e, name = engine(ui), image(ui, w, said.get("image") or target)
    home = getattr(ui, "folder", None) or os.path.expanduser("~")
    to = os.path.join(home, free_name(home, re.sub(r"[^\w.-]", "-", name) + ".tar.gz"))
    carry_out(ui, f"Save {name}", [Run(f"set -o pipefail; {e} save {q(name)} | gzip > {q(to)}", undo=f"rm -f {q(to)}", root=root_for(e), timeout=3600),
                                   Run(f"chown {system.me()}: {q(to)}")], f"Saved in {to}. On the other server, type: load an image", ask=False)


@action("images.load")
@guided("Load an image from a file", "Which file")
def load(ui, w, target=None, **said):
    path = w.path("Which file", "Which file?", "file", given=said.get("path") or target)
    if carry_out(ui, f"Load {os.path.basename(path)}", [step(ui, f"load -i {q(path)}", timeout=3600)], "The image is loaded.", ask=False):
        m = re.search(r"Loaded image.*?:\s*(\S+)", ui.last_output)
        ui.say(f"{m.group(1) if m else 'The image'} is here now.")


# ---------- app groups (compose) ----------

def compose(ui):
    """The words before a compose command."""
    e = engine(ui)
    if look(ui, e, "compose", "version", root=root_for(e))[0]:
        return f"{e} compose"
    if system.have(f"{e}-compose"):
        return f"{e}-compose"
    package = "docker-compose-v2" if "Candidate: (none)" not in look(ui, "apt-cache", "policy", "docker-compose-v2")[1] and \
        "Candidate" in look(ui, "apt-cache", "policy", "docker-compose-v2")[1] else "docker-compose"
    if need(ui, package if e == "docker" else "podman-compose", "This starts groups of apps from one compose file.", "docker-compose" if e == "docker" else "podman-compose") or \
            look(ui, e, "compose", "version", root=root_for(e))[0]:
        return f"{e} compose" if look(ui, e, "compose", "version", root=root_for(e))[0] else f"{e}-compose"
    raise Stop


def groups(ui):
    """[(name, state, file)]"""
    rows = {}
    ok, out = ask(ui, "ps", "-a", "--format", '{{.Label "com.docker.compose.project"}}\t{{.Label "com.docker.compose.project.config_files"}}\t{{.State}}')
    for ln in out.splitlines() if ok else []:
        name, file, state = (ln.split("\t") + ["", ""])[:3]
        if name:
            r = rows.setdefault(name, [file.split(",")[0], 0, 0])
            r[1] += state == "running"
            r[2] += 1
    for f in glob.glob("/opt/*/*compose*.y*ml") + glob.glob("/srv/*/*compose*.y*ml") + glob.glob("/home/*/*/*compose*.y*ml") + glob.glob("/opt/*compose*.y*ml"):
        if not any(r[0] == f for r in rows.values()):
            rows.setdefault(os.path.basename(os.path.dirname(f)), [f, 0, 0])
    return [(n, f"{on} of {n_} running" if n_ else "stopped", f) for n, (f, on, n_) in sorted(rows.items())]


def group(ui, w, given=None):
    """Returns (name, file)."""
    rows = groups(ui)
    file = absolute(given) if given and "/" in given else None
    if file and os.path.isdir(file):
        file = (glob.glob(file + "/*compose*.y*ml") + [file])[0]
    if file:
        w.pick("Which group", [file], given=file)
        return os.path.basename(os.path.dirname(file)), file
    name = w.pick("Which group", list(zip([r[0] for r in rows], lines_of(rows))) + [("", "Another compose file")], given=given) if rows else ""
    if name:
        return name, next(f for n, _, f in rows if n == name)
    file = w.path("Compose file", "Path of the compose file?", "file")
    return os.path.basename(os.path.dirname(file)), file


@action("compose.list")
def compose_list(ui, target=None):
    ui.page("App groups", table(groups(ui), ["Group", "", "File"], of=lambda r: Thing("group_of_apps", r[2], title=f"The group {r[0]}", running=r[1] != "stopped" and not r[1].startswith("0 "))) or "There are no app groups yet. To start one, type: start compose /path/of/compose.yaml")


@action("compose.up")
@guided("Start an app group", "Which group")
def up(ui, w, target=None, **said):
    name, file = group(ui, w, said.get("path") or target)
    c, r = compose(ui), root_for(engine(ui))
    carry_out(ui, f"Start the group {name}?", [Run(f"{c} -f {q(file)} up -d", undo=f"{c} -f {q(file)} down", root=r, timeout=3600)], f"The group {name} is started.",
              ["Images that aren't here yet are downloaded first, which can take a while."])


@action("compose.down")
@guided("Stop an app group", "Which group")
def down(ui, w, target=None, **said):
    name, file = group(ui, w, said.get("path") or target)
    c = compose(ui)
    carry_out(ui, f"Stop the group {name}?", [Run(f"{c} -f {q(file)} down", undo=f"{c} -f {q(file)} up -d", root=root_for(engine(ui)), timeout=600)], f"The group {name} is stopped.",
              ["All its apps stop. Their data stays."])


@action("compose.restart")
@guided("Restart an app group", "Which group")
def compose_restart(ui, w, target=None, **said):
    name, file = group(ui, w, said.get("path") or target)
    carry_out(ui, f"Restart the group {name}?", [Run(f"{compose(ui)} -f {q(file)} restart", root=root_for(engine(ui)), timeout=600)], f"All apps of {name} are restarted.",
              ["All its apps stop for a moment."])


@action("compose.update")
@guided("Update an app group", "Which group")
def compose_update(ui, w, target=None, **said):
    name, file = group(ui, w, said.get("path") or target)
    c, r = compose(ui), root_for(engine(ui))
    if not ui.confirm(f"Update the group {name}?", ["New images are downloaded. Then only the apps with a new image start again, with the same data.", "", f"This runs: {c} -f {file} pull && {c} -f {file} up -d"], 1):
        return
    code = ui.interactive(f"{c} -f {q(file)} pull && {c} -f {q(file)} up -d", root=r)
    if code == 0:
        from . import history
        history.add(f"Updated the app group {name}", f"{c} -f {file} pull; {c} -f {file} up -d", root=r)
    ui.say(f"The group {name} is up to date." if code == 0 else "The update didn't work. The reason was on the screen just now.", bad=code != 0)


@action("compose.logs")
@guided("Logs of an app group", "Which group")
def compose_logs(ui, w, target=None, **said):
    name, file = group(ui, w, said.get("path") or target)
    ok, out = look(ui, *compose(ui).split(), "-f", file, "logs", "--tail", "100", "--no-color", root=root_for(engine(ui)))
    ui.page(f"Logs of {name}", out.strip() or "The logs are empty.")


@action("compose.edit")
@guided("Edit a compose file", "Which group")
def compose_edit(ui, w, target=None, **said):
    from . import files as f
    name, file = group(ui, w, said.get("path") or target)
    before = read(ui, file)
    f.edit(ui, file)
    if read(ui, file) == before:
        return
    ok, out = look(ui, *compose(ui).split(), "-f", file, "config", "-q", root=root_for(engine(ui)))
    if ok:
        cmd = f"{compose(ui)} -f {q(file)} up -d"
        if not carry_out(ui, "Use the new settings now?", [Run(cmd, root=root_for(engine(ui)), timeout=3600)], f"The group {name} runs with the new settings.",
                         ["The file is saved, and it has no mistakes. Only apps with a change in it start again."], undoable=False) and not ui.msg_bad:
            ui.say(f"The file is saved. To use it later, type: start compose {file}")
    else:
        ui.fail("Saved, but there's a mistake in it. Type undo to put the old one back", out)


# ---------- app data ----------

@kept
def volumes(ui):
    """[(name, folder on this server, apps that use it)]"""
    ok, out = ask(ui, "volume", "ls", "-q")
    used = {}
    rows = apps(ui)
    known, places = inspect_all(ui, [r[0] for r in rows]), inspect_all(ui, out.split(), "volume") if ok else {}
    for r in rows:
        for m in known.get(r[0], {}).get("Mounts") or []:
            if m.get("Name"):
                used.setdefault(m["Name"], []).append(r[0])
    return [(n, places.get(n, {}).get("Mountpoint", ""), used.get(n, [])) for n in out.split()] if ok else []


def volume(ui, w, given=None):
    rows = volumes(ui)
    name = w.pick("Which app data", list(zip([r[0] for r in rows], lines_of([(n[:50], "used by " + ", ".join(u) if u else "not used now") for n, _, u in rows]))), given=given,
                  empty="No app keeps data in a volume yet.")
    return next(r for r in rows if r[0] == name)


@action("volumes.list")
def volume_list(ui, target=None):
    rows = volumes(ui)
    size = {}
    if rows:
        ok, out = look(ui, "du", "-sB1", *[r[1] for r in rows if r[1]], root=True, timeout=120)
        size = {ln.split("\t")[1]: int(ln.split("\t")[0]) for ln in out.splitlines() if re.match(r"\d+\t", ln)}
    ui.page("App data (volumes)", table([(n[:50], system.gigabytes(size.get(f, 0)), ", ".join(u) or "nobody") for n, f, u in rows], ["Name", "Size", "Used by"],
                                        of=[Thing("volume", n, title=n[:40], used=len(u)) for n, _, u in rows]) or "No app keeps data in a volume yet.")


@action("volumes.size")
@guided("Size of app data", "Which app data")
def volume_size(ui, w, target=None, **said):
    name, folder, users = volume(ui, w, said.get("volume") or target)
    ok, out = look(ui, "du", "-sB1", folder, root=True, timeout=120)
    ui.say(f"{name} takes {system.gigabytes(int(out.split()[0]))}, in {folder}." if ok and out[:1].isdigit() else f"I couldn't look in {folder}.", bad=not ok)


@action("volumes.apps")
@guided("Apps that use app data", "Which app data")
def volume_apps(ui, w, target=None, **said):
    name, folder, users = volume(ui, w, said.get("volume") or target)
    state = {r[0]: r[2] == "running" for r in apps(ui)}
    if users:
        ui.page(f"Apps that use {name}"[:60], table([(u, "running" if state.get(u) else "stopped") for u in users], ["App", ""], of=lambda r: Thing("app", r[0], running=r[1] == "running")))
    else:
        ui.say(f"No app uses {name} now. Its data stays until you delete it.")


def pause(ui, users, plan):
    """Stop the apps that use some data around a plan, so nothing changes half way."""
    on = [r[0] for r in apps(ui, True) if r[0] in users]
    return [step(ui, f"stop {n}", undo=f"start {n}", timeout=120) for n in on] + plan + [step(ui, f"start {n}") for n in on], on


@action("volumes.backup")
@guided("Back up app data", "Which app data")
def volume_backup(ui, w, target=None, **said):
    name, folder, users = volume(ui, w, said.get("volume") or target)
    to = f"{BACKUPS}/{name}-{time.strftime('%Y%m%d-%H%M%S')}.tar.gz"
    plan, on = pause(ui, users, [Run(f"install -d -m 700 {BACKUPS} && umask 077 && tar -czf {q(to)} -C {q(folder)} .", timeout=None)])
    carry_out(ui, f"Back up {name}?", plan, f"{name} is backed up in {to}.", [f"{' and '.join(on)} stops for a moment, so the copy is right."] if on else [], ask=bool(on), undoable=False)


@action("volumes.restore")
@guided("Put app data back", "Which app data", "Which backup")
def volume_restore(ui, w, target=None, **said):
    name, folder, users = volume(ui, w, said.get("volume") or target)
    ok, out = look(ui, "find", BACKUPS, "-name", f"{name}-*.tar.gz", root=True)
    files = sorted(out.split(), reverse=True) if ok else []
    file = w.pick("Which backup", [(f, os.path.basename(f)) for f in files], empty=f"There's no backup of {name} yet.")
    safe = f"{BACKUPS}/{name}-{time.strftime('%Y%m%d-%H%M%S')}-before-restore.tar.gz"
    empty = f"find {q(folder)} -mindepth 1 -delete"
    plan, on = pause(ui, users, [Run(f"umask 077 && tar -czf {q(safe)} -C {q(folder)} .", timeout=None), Run(f"{empty} && tar -xzf {q(file)} -C {q(folder)}", undo=f"{empty} && tar -xzf {q(safe)} -C {q(folder)}", timeout=None)])
    carry_out(ui, f"Put {name} back?", plan, f"{name} is as it was in {os.path.basename(file)}.", ["What is in it now is replaced. It is saved first, so undo can bring it back."] +
              ([f"{' and '.join(on)} stops for a moment."] if on else []), level=2, name=name)


@action("volumes.remove")
@guided("Delete app data", "Which app data")
def volume_remove(ui, w, target=None, **said):
    name, folder, users = volume(ui, w, said.get("volume") or target)
    if users:
        ui.say(f"{' and '.join(users)} uses {name}. First remove that app, then its data.", bad=True)
        return
    carry_out(ui, f"Delete {name}?", [step(ui, f"volume rm {q(name)}")], f"{name} is deleted.", ["All data in it is deleted for good."], level=2, name=name)


@action("appnet.list")
def net_list(ui, target=None):
    ok, out = ask(ui, "network", "ls", "--format", "{{.Name}}\t{{.Driver}}")
    rows = []
    for name, driver in (ln.split("\t") for ln in out.splitlines() if ln.count("\t") == 1):
        d = inspect(ui, name, "network")
        inside = [c.get("Name") or c.get("name", "") for c in (d.get("Containers") or d.get("containers") or {}).values()]
        sub = ((d.get("IPAM") or {}).get("Config") or d.get("subnets") or [{}])
        if name not in ("none", "host"):
            rows.append((name, (sub[0].get("Subnet") or sub[0].get("subnet") or "-") if sub else "-", ", ".join(inside) or "nobody"))
    ui.page("App networks", table(rows, ["Network", "Addresses", "Apps in it now"]) + "\n\nApps in the same network can reach each other by name.")


@action("appnet.add")
@guided("Make an app network", "Name", "Which apps")
def net_add(ui, w, target=None, **said):
    ok, out = ask(ui, "network", "ls", "--format", "{{.Name}}")
    name = w.ask("Name", "Name of the network:", given=said.get("name") or target, check=lambda t: is_name(t) or ("It is there already." if t in out.split() else None))
    known = [r[0] for r in apps(ui)]
    who = w.ask("Which apps", "Which apps go in it? Names with a space between them:", optional=True, check=lambda t: next((f"There's no app {x}." for x in t.split() if x not in known), None))
    carry_out(ui, f"Make the network {name}?", [step(ui, f"network create {name}", undo=f"network rm {name}")] +
              [step(ui, f"network connect {name} {a}", undo=f"network disconnect {name} {a}") for a in who.split()],
              f"The network {name} is there. Apps in it reach each other by name.")


@action("apps.space")
def space(ui, target=None):
    ok, out = ask(ui, "system", "df", "--format", "{{.Type}}\t{{.TotalCount}}\t{{.Active}}\t{{.Size}}\t{{.Reclaimable}}")
    names = {"Images": "Images", "Containers": "Apps", "Local Volumes": "App data (volumes)", "Build Cache": "Left over from building"}
    rows = [(names.get(r[0], r[0]), *r[1:]) for r in (ln.split("\t") for ln in out.splitlines()) if len(r) == 5]
    if not ok or not rows:
        ui.fail("I couldn't find out how much room the apps take", out)
        return
    ui.page("Room used by apps", table(rows, ["", "How many", "In use", "Room", "Can go"]) + "\n\nTo get room back, type: clean up images")
