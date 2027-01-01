"""Docker Swarm: several servers with Docker work as one. It is a part of Docker, and simpler than Kubernetes."""
import json
import os
import re

from . import containers, network, router, servers, system
from .containers import is_image, port_free, step
from .steps import Run, Stop, action, carry_out, guided, is_host, is_name, is_number, is_port, lines_of, look, q, table
from .things import Thing

PORTS = ("port 2377 proto tcp", "port 7946", "port 4789 proto udp")


def state(ui):
    ok, out = containers.ask(ui, "info", "--format", "{{json .Swarm}}")
    try:
        return json.loads(out[out.index("{"):])
    except ValueError:
        return {}


def here(ui, lead=True):
    """What Docker says about the swarm. Stops with a hint when this server isn't in one, or doesn't lead it."""
    if not system.have("docker"):
        ui.say("There is no Docker on this server yet. Type: set up a swarm")
        raise Stop
    s = state(ui)
    if s.get("LocalNodeState") != "active":
        ui.say("This server isn't in a swarm. Type: set up a swarm")
        raise Stop
    if lead and not s.get("ControlAvailable"):
        ui.say(f"This server only works for the swarm. The one at {(s.get('RemoteManagers') or [{}])[0].get('Addr', '?').rsplit(':', 1)[0]} leads it: open j++ there.")
        raise Stop
    return s


def rows_of(ui, *args):
    """Lines of JSON as data."""
    ok, out = containers.ask(ui, *args, "--format", "{{json .}}")
    if not ok:
        ui.fail("Docker didn't answer", out)
        raise Stop
    return [json.loads(ln) for ln in out.splitlines() if ln.startswith("{")]


def nodes(ui):
    """[(id, name, state, role)]"""
    return [(n["ID"], n["Hostname"], "DOESN'T ANSWER" if n["Status"] != "Ready" else "paused" if n["Availability"] != "Active" else "works", "leads" if n["ManagerStatus"] else "works for it") for n in rows_of(ui, "node", "ls")]


@action("swarm.status")
def status(ui, target=None):
    here(ui)
    rows = nodes(ui)
    apps = services(ui)
    bad = [(a["Name"], f"only {a['Replicas'].split('/')[0]} of {a['Replicas'].split('/')[1].split(' ')[0]} run") for a in apps if a["Replicas"].split("/")[0] != a["Replicas"].split("/")[1].split(" ")[0]]
    ui.page("Swarm", table([r[1:] for r in rows], ["Server", "", ""], of=[Thing("swarmnode", r[0], title=r[1], paused=r[2] == "paused") for r in rows]) + (("\n\n## What doesn't run\n\n" + table(bad)) if bad else f"\n\n{system.many(len(apps), 'app')}, everything runs." if apps else "\n\nNo apps run in it yet. Type: run an app in the swarm"))


def addresses(ui):
    """[(card, address)] where other servers reach this one."""
    return [(c["ifname"], a["local"]) for c in network.cards(ui, True) if c["ifname"] != "lo" and not network.INNER.match(c["ifname"]) for a in c.get("addr_info", []) if a.get("family") == "inet" and a.get("scope") == "global"]


@action("swarm.setup")
@guided("Set up a swarm", "Address of this server")
def setup(ui, w, target=None, **said):
    if not containers.docker_here(ui, "Swarm is a part of Docker."):
        return
    if state(ui).get("LocalNodeState") == "active":
        ui.say("This server is in a swarm already. Type: swarm status")
        return
    found = addresses(ui)
    if not found:
        ui.say("This server has no network address.", bad=True)
        return
    ip = w.pick("Address of this server", [(a, f"{a}   on {c}") for c, a in found], hint="The other servers reach this one there.")
    if carry_out(ui, "Set up a swarm?", [step(ui, f"swarm init --advertise-addr {ip}", undo="swarm leave --force", timeout=60)], "The swarm is ready, with this server in it. Next: add a server to the swarm",
                 ["Several servers with Docker work as one: you say how many copies of an app should run, and Docker spreads them.", "Your apps of today go on as they are, outside the swarm."]):
        ui.live.refresh()


def doors(ui, ip):
    return router.allow(ui, *[f"allow from {ip} to any {p}" for p in PORTS])


def word(ui, role="worker"):
    ok, out = containers.ask(ui, "swarm", "join-token", "-q", role)
    return out.strip()


@action("swarm.invite")
@guided("Add a server to the swarm", "Which server", "What it does")
def invite(ui, w, target=None, **said):
    s = here(ui)
    known = servers.load()
    name = w.pick("Which server", [(x["name"], f"{x['name']}   {x['host']}, I do it over SSH") for x in known] + [("", "Another one: I show what to type there")], given=said.get("server") or target)
    role = w.pick("What it does", [("worker", "It works for the swarm"), ("manager", "It also leads: the swarm goes on when this server fails. Best are 3 that lead")])
    mine = s["NodeAddr"]
    if not name:
        ip = w.ask("Its address", "Its address, so that the firewall lets it in:", check=router.is_ip)
        plan = doors(ui, ip)
        if plan and not carry_out(ui, f"Let {ip} in?", plan, f"{ip} may work together with this server."):
            return
        ui.page("Add a server to the swarm", f"On the other server, open j++ and type: join a swarm\n\nIt asks for two things:\n\nAddress   {mine}\nToken     {word(ui, role)}\n\nThe token is like a password: who has it can add servers.")
        return
    peer = next(x for x in known if x["name"] == name)
    code, out = servers.on(peer, "echo in; docker info --format '{{.Swarm.LocalNodeState}}' 2>&1 | tail -1", True, 40)
    if "in" not in out.split("\n")[0]:
        ui.say(f"{name}: {servers.reason(peer, code, out) or out[-200:]}", bad=True)
        return
    if out.strip().endswith("\nactive"):
        ui.say(f"{name} is in a swarm already.")
        return
    ok, ip = look(ui, "getent", "ahostsv4", peer["host"])
    ip = ip.split()[0] if ok and ip.split() else peer["host"]
    install = "export DEBIAN_FRONTEND=noninteractive; command -v docker >/dev/null || { apt-get update -q; apt-get -o DPkg::Lock::Timeout=600 install -y docker.io docker-cli || apt-get -o DPkg::Lock::Timeout=600 install -y docker.io; } || exit 1; " \
              f"command -v ufw >/dev/null && {{ {'; '.join(f'ufw allow from {mine} to any {p} >/dev/null' for p in PORTS)}; }}; true"
    plan = [*doors(ui, ip), Run(servers.far(peer, install), show=f"(on {name}) install Docker when it isn't there, open the firewall for {mine}", timeout=900),
            Run(servers.far(peer, f"read -r t; docker swarm join --token \"$t\" {mine}:2377"), data=word(ui, role) + "\n", undo=servers.far(peer, "docker swarm leave --force"), show=f"(on {name}) docker swarm join {mine}:2377   (with the token)", timeout=90)]
    carry_out(ui, f"Add {name} to the swarm?", plan, f"{name} is in the swarm now.", ["The two talk over the ports 2377, 7946 and 4789."])


@action("swarm.join")
@guided("Join a swarm", "Address", "Token")
def join(ui, w, target=None, **said):
    if not containers.docker_here(ui, "Swarm is a part of Docker."):
        return
    if state(ui).get("LocalNodeState") == "active":
        ui.say("This server is in a swarm already. To leave it, type: leave the swarm", bad=True)
        return
    ip = w.ask("Address", "The address of the server that leads the swarm. There, type: add a server to the swarm", given=said.get("ip"), check=is_host)
    key = w.ask("Token", "The token it shows:", check=lambda t: None if re.fullmatch(r"SWMTKN-1-\w+-\w+", t) else "The whole token, please. It starts with SWMTKN.")
    carry_out(ui, f"Join the swarm of {ip}?", [*doors(ui, ip), Run(f"read -r t; docker swarm join --token \"$t\" {q(ip + ':2377')}", data=key + "\n", undo="docker swarm leave --force", root=containers.root_for("docker"), show=f"docker swarm join {ip}:2377   (with the token)", timeout=90,
                                                                          explain=lambda out: "The other server doesn't answer. Does its firewall let this server in at port 2377?" if re.search(r"(?i)deadline|refused|unreachable|timeout", out) else None)],
              f"This server works for the swarm of {ip} now.", ["Apps are managed on the server that leads."])


@action("swarm.leave")
@guided("Leave the swarm")
def leave(ui, w, target=None, **said):
    s = here(ui, lead=False)
    lead = s.get("ControlAvailable")
    last = lead and s.get("Managers") == 1
    apps = services(ui) if lead else []
    others = (s.get("Nodes") or 1) - 1 if lead else 0
    down = [step(ui, f"node demote {s['NodeID']}")] if lead and not last else []          # somebody else leads then
    carry_out(ui, "End the swarm?" if last else "Leave the swarm?", [*down, step(ui, "swarm leave" + " --force" * bool(last), timeout=60)], "This server isn't in a swarm any more.",
              ([f"{system.many(len(apps), 'app')} in it {'stops' if len(apps) == 1 else 'stop'} and {'is' if len(apps) == 1 else 'are'} deleted for good: {', '.join(a['Name'] for a in apps)[:200]}"] if apps else []) +
              ([f"{system.many(others, 'other server')} must leave it too."] if others else []) + ([] if last else ["Its apps start on the other servers. This can't be undone, but it can join again."]), level=2 if last else 1, undoable=False)


def pick_node(ui, w, given, others=False):
    """A server of the swarm. Two of them can have the same name, so each is known by its id."""
    rows = [r for r in nodes(ui) if not others or r[3] != "leads"]
    named = [r[0] for r in rows if given in r[:2]]
    key = w.pick("Which server", list(zip([r[0] for r in rows], lines_of([(*r[1:], r[0][:6] if [x[1] for x in rows].count(r[1]) > 1 else "") for r in rows]))), given=named[0] if len(named) == 1 else None, empty="Only servers that lead are in this swarm.")
    return next(r for r in rows if r[0] == key)


@action("swarm.pause")
@guided("Pause a server of the swarm", "Which server")
def pause(ui, w, target=None, **said):
    here(ui)
    n = pick_node(ui, w, target)
    want = n[2] == "paused"
    line = "node update --availability {} " + n[0]
    carry_out(ui, f"Let apps run on {n[1]} again?" if want else f"Move all apps away from {n[1]}?", [step(ui, line.format("active" if want else "drain"), undo=line.format("drain" if want else "active"))], f"New copies may run on {n[1]} again." if want else f"The apps move to the other servers. You can work on {n[1]} now.",
              ["Apps that run already stay where they are."] if want else ["Data that an app keeps on this server doesn't move along."])


@action("swarm.drop")
@guided("Take a server out of the swarm", "Which server")
def drop(ui, w, target=None, **said):
    here(ui)
    n = pick_node(ui, w, target, others=True)
    name = n[1]
    carry_out(ui, f"Take {name} out of the swarm?", [step(ui, f"node rm --force {n[0]}")], f"{name} doesn't belong to the swarm any more.", ["Its apps start on the other servers.", f"On {name} itself, type: leave the swarm"], undoable=False)


# ---------- apps ----------

def services(ui):
    return sorted(rows_of(ui, "service", "ls"), key=lambda a: a["Name"])


def pick(ui, w, given=None, name="Which app"):
    rows = services(ui)
    key = w.pick(name, list(zip([a["Name"] for a in rows], lines_of([(a["Name"], a["Replicas"], a["Image"]) for a in rows]))), given=given, empty="No apps run in the swarm yet. Type: run an app in the swarm")
    return next(a for a in rows if a["Name"] == key)


@action("swarm.apps")
def show(ui, target=None):
    here(ui)
    rows = services(ui)
    where = {}
    if rows:
        for t in rows_of(ui, "service", "ps", "--filter", "desired-state=running", *[a["Name"] for a in rows]):
            where.setdefault(t["Name"].rsplit(".", 1)[0], []).append(t["Node"])
    ui.page("Apps in the swarm", table([(a["Name"], f"{a['Replicas'].split(' ')[0].replace('/', ' of ')} run", a["Image"], ", ".join(dict.fromkeys(re.findall(r":(\d+)->", a["Ports"]))), ", ".join(sorted(set(where.get(a["Name"], []))))) for a in rows], ["App", "", "Image", "Port", "On"],
                                      of=[Thing("swarmapp", a["Name"]) for a in rows]) or "No apps run in the swarm yet. Type: run an app in the swarm")


def result(out):
    m = re.search(r"(?i)(No such image|invalid reference|pull access denied|no suitable node|port .* is already in use)[^\n\"]*", out)
    return f"Docker says: {m.group(0)[:200]}" if m else None


@action("swarm.run")
@guided("Run an app in the swarm", "Image", "Name", "Port", "Copies", "Folder", "Settings")
def run(ui, w, target=None, **said):
    here(ui)
    image = w.ask("Image", "Which image? Like nginx or postgres:17", given=said.get("image") or target, check=is_image)
    taken = [a["Name"] for a in services(ui)]
    guess = re.sub(r"[:@][^/]*$", "", image).split("/")[-1]
    name = w.ask("Name", "Name for the app:", guess if guess not in taken else "", check=lambda t: is_name(t) or (f"There's already an app called {t}." if t in taken else None))
    inner = w.ask("Port", "Which port does the app use inside? Like 80 for a website. Nothing when it has none.", "80" if re.match(r"(nginx|httpd|caddy)\b", image) else "", optional=True, check=is_port)
    outer = w.ask("Port outside", "Which port on the servers? Each server of the swarm answers there.", next((str(p) for p in range(8080, 8180) if port_free(ui, p)), "8080"), check=lambda t: is_port(t) or (None if port_free(ui, int(t)) else f"Port {t} is in use already.")) if inner else ""
    folder = w.ask("Folder", "Does it keep data? Then the folder inside the app, like /var/lib/mysql. Nothing when it has none.", optional=True, check=lambda t: None if re.fullmatch(r"/[\w./-]+", t) else "The whole path, starting with /")
    here_ = next(r[1] for r in nodes(ui) if r[0] == state(ui)["NodeID"])
    copies = "1" if folder else w.ask("Copies", "How many of it, for more visitors? They share the work.", "1", check=is_number(1, 100))
    env = w.ask("Settings", "Settings, like TZ=Asia/Kolkata PASSWORD=secret:", optional=True, check=lambda t: next((f"{x}: write it as NAME=value." for x in containers._split(t) if not re.match(r"[A-Za-z_]\w*=", x)), None))
    pairs = containers._split(env)
    args = f"service create --name {name} --replicas {copies}" + f" -p {outer}:{inner}" * bool(inner) + (f" --mount type=volume,source={name}-data,target={q(folder)} --constraint node.hostname=={here_}" if folder else "") + " --env-file /dev/stdin" * bool(pairs)
    carry_out(ui, f"Run {name} in the swarm?", [step(ui, f"{args} {q(image)}", undo=f"service rm {name}", data="\n".join(pairs) + "\n" if pairs else None, show=f"docker {args} {image}" + (f"   (with {', '.join(p.split('=')[0] for p in pairs)})" if pairs else ""), timeout=400, explain=result)],
              f"{name} runs." + (f" Each server of the swarm answers at port {outer}." if inner else ""), ([f"It stays on {here_}, because its data is there."] if folder else []) + (["Docker opens that port itself, also when the firewall is on."] if inner else []))


@action("swarm.scale")
@guided("Copies of an app in the swarm", "Which app", "Copies")
def scale(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target)
    now = re.search(r"/(\d+)", a["Replicas"]).group(1)
    if a["Mode"].startswith("global"):
        ui.say(f"{a['Name']} runs once on each server.")
        return
    n = w.ask("Copies", f"How many copies? Now {now}. 0 stops the app.", given=said.get("number"), check=is_number(0, 500))
    if n == now:
        ui.say(f"{a['Name']} has {n} already.")
        return
    carry_out(ui, f"Run {n} of {a['Name']}?", [step(ui, f"service scale {a['Name']}={n}", undo=f"service scale {a['Name']}={now}", timeout=300, explain=result)], f"{a['Name']} is stopped. Its settings and data stay" if n == "0" else f"{n} of {a['Name']} run now.")


@action("swarm.update")
@guided("New version of an app in the swarm", "Which app", "Image")
def update(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target)
    image = w.ask("Image", "Which image? The version comes after the colon.", a["Image"], given=said.get("image"), check=is_image)
    carry_out(ui, f"Update {a['Name']}?", [Run(f"docker service update --force --image {q(image)} {a['Name']} || {{ echo; docker service update --rollback {a['Name']}; exit 1; }}", undo=f"docker service update --rollback {a['Name']}", root=containers.root_for("docker"),
                                                show=f"docker service update --image {image} {a['Name']}", timeout=600, explain=result)], f"{a['Name']} is updated.",
              [f"{a['Image']} becomes {image}" if image != a["Image"] else "Docker looks if there is a newer one with the same name.", "One copy after the other is changed."])


@action("swarm.restart")
@guided("Restart an app in the swarm", "Which app")
def restart(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target)
    carry_out(ui, f"Restart {a['Name']}?", [step(ui, f"service update --force {a['Name']}", timeout=300, explain=result)], f"{a['Name']} is restarted.")


@action("swarm.logs")
@guided("Log of an app in the swarm", "Which app")
def logs(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target)
    ok, out = containers.ask(ui, "service", "logs", "--tail", "300", "-t", "--raw", a["Name"], timeout=40)
    lines = sorted(re.sub(r"^(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)\S*", r"\1 \2", ln) for ln in out.splitlines())
    tasks = [(t["Name"], t["Node"], t["CurrentState"], t["Error"]) for t in rows_of(ui, "service", "ps", "--no-trunc", a["Name"]) if t["Error"]][:8]
    ui.page(f"Log of {a['Name']} (newest last)", ("## What went wrong\n\n" + table(tasks) + "\n\n## Log\n\n" if tasks else "") + ("\n".join(lines) or "Its log is empty."))


@action("swarm.remove")
@guided("Remove an app from the swarm", "Which app")
def remove(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target)
    carry_out(ui, f"Remove {a['Name']} from the swarm?", [step(ui, f"service rm {a['Name']}")], f"{a['Name']} is gone.", ["Its data stays as a volume. This can't be undone."], undoable=False)


@action("swarm.stack")
@guided("Run a compose file in the swarm", "Which file", "Name")
def stack(ui, w, target=None, **said):
    here(ui)
    path = os.path.abspath(w.path("Which file", "Which compose file? Like /srv/shop/compose.yaml", "file", given=said.get("path") or target))
    name = w.ask("Name", "A name for it:", re.sub(r"[^a-z0-9_-]", "", os.path.basename(os.path.dirname(path)).lower()) or "apps", check=is_name)
    have = [r["Name"] for r in rows_of(ui, "stack", "ls")]
    carry_out(ui, f"Run {os.path.basename(path)} in the swarm?", [Run(f"cd {q(os.path.dirname(path))} && docker stack deploy -c {q(path)} --detach=false {name}", undo=None if name in have else f"docker stack rm {name}", root=containers.root_for("docker"), timeout=600, explain=result)],
              f"The apps of {name} run in the swarm.", ["Its apps are updated, because they run already." if name in have else "Images must be downloadable: the swarm can't build them itself."])


@action("swarm.unstack")
@guided("Remove a compose file from the swarm", "Which one")
def unstack(ui, w, target=None, **said):
    here(ui)
    rows = rows_of(ui, "stack", "ls")
    name = w.pick("Which one", [(r["Name"], f"{r['Name']}   {r['Services']} apps") for r in rows], given=target, empty="No compose files run in the swarm.")
    carry_out(ui, f"Remove {name} from the swarm?", [Run(f"docker stack rm {name}", root=containers.root_for("docker"), timeout=120)], f"The apps of {name} are gone.", ["Their data stays as volumes. This can't be undone."], undoable=False)

