"""Kubernetes: apps on many servers together. j++ sets up k3s, a small complete Kubernetes in one program, and
works with every other Kubernetes that kubectl on this server reaches."""
import json
import os
import platform
import re

from . import containers, network, router, servers, system
from .containers import is_image, port_free
from .steps import Put, Run, Stop, action, carry_out, guided, is_domain, is_host, is_number, is_port, lines_of, look, matches, need, q, read, table
from .things import Thing

BIN, CONFIG, DATA = "/usr/local/bin/k3s", "/etc/rancher/k3s/config.yaml", "/var/lib/rancher"
TOKEN = DATA + "/k3s/server/node-token"
KINDS = {"Deployment": "deploy", "StatefulSet": "sts", "DaemonSet": "ds"}
OWN = ("kube-system", "kube-public", "kube-node-lease")
NETS = ("10.42.0.0/16", "10.43.0.0/16")             # the inner networks of k3s: apps, and names of apps
UNIT = """# Written by j++, like the installer of k3s does it.
[Unit]
Description=Kubernetes (k3s{what})
After=network-online.target
Wants=network-online.target

[Service]
Type={type}
EnvironmentFile=-/etc/default/k3s
ExecStartPre=-/sbin/modprobe br_netfilter
ExecStartPre=-/sbin/modprobe overlay
ExecStart={bin} {role}
KillMode=process
Delegate=yes
LimitNOFILE=1048576
LimitNPROC=infinity
LimitCORE=infinity
TasksMax=infinity
TimeoutStartSec=0
Restart=always
RestartSec=5s

[Install]
WantedBy=multi-user.target
"""
SERVER, AGENT = UNIT.format(what="", type="notify", bin=BIN, role="server"), UNIT.format(what=", works for another server", type="exec", bin=BIN, role="agent")
UNITS = "/etc/systemd/system"
# what k3s leaves behind when it stops: its programs, networks and firewall lines. Then everything it made.
AWAY = """systemctl disable -q --now k3s k3s-agent 2>/dev/null
for p in $(ps -e -o pid= -o args= | grep -E '^ *[0-9]+ {data}/k3s/data/[^/]+/bin/containerd-shim' | awk '{{print $1}}'); do pkill -9 -P $p; kill -9 $p; done
for m in $(awk '{{print $2}}' /proc/self/mounts | grep -E '^(/run/k3s|{data}|/var/lib/kubelet|/run/netns/cni-)' | sort -r); do umount -l "$m"; done
for c in $(ip -o link show master cni0 2>/dev/null | awk -F': ' '{{print $2}}' | cut -d@ -f1); do ip link delete "$c"; done
for c in cni0 flannel.1 kube-ipvs0; do ip link delete "$c" 2>/dev/null; done
for t in iptables ip6tables; do command -v $t-save >/dev/null && $t-save 2>/dev/null | grep -v 'KUBE-\\|CNI-\\|[Ff][Ll][Aa][Nn][Nn][Ee][Ll]' | $t-restore; done
ip netns list 2>/dev/null | awk '/^cni-/ {{print $1}}' | xargs -r -n1 ip netns delete
rm -rf /etc/rancher /run/k3s /run/flannel /var/lib/cni {data} /var/lib/kubelet {bin} {units}/k3s.service {units}/k3s-agent.service
systemctl daemon-reload; true""".format(data=DATA, bin=BIN, units=UNITS)

is_app = matches(r"[a-z]([a-z0-9-]{0,50}[a-z0-9])?", "Small letters, digits and - please, like shop or web-2.")


def tool():
    """How to call kubectl here: (words, as root)."""
    if os.path.exists(BIN) and os.path.exists(f"{UNITS}/k3s.service"):
        return [BIN, "kubectl"], True
    if system.have("kubectl"):
        return ["kubectl"], False
    return None, False


def here(ui):
    """Can j++ talk to a Kubernetes? Stops with a hint when not."""
    cmd, root = tool()
    if not cmd:
        ui.say("This server works for the Kubernetes of another one. Open j++ there." if os.path.exists(f"{UNITS}/k3s-agent.service") else "There is no Kubernetes on this server yet. Type: install kubernetes")
        raise Stop
    return cmd, root


def ask(ui, *args, timeout=30, data=None):
    cmd, root = here(ui)
    return look(ui, *cmd, *args, root=root, timeout=timeout, data=data)


def get(ui, *args):
    """The objects as Python data. Stops with the reason when Kubernetes doesn't answer."""
    ok, out = ask(ui, "get", *args, "-o", "json", "--request-timeout=15s")
    if not ok and re.search(r"took too long|[Tt]imeout|deadline|refused|TLS handshake", out):     # busy: it gets one more chance
        ok, out = ask(ui, "get", *args, "-o", "json", "--request-timeout=40s", timeout=60)
    try:
        return json.loads(out[out.index("{"):])["items"] if ok else fail(ui, out)
    except (ValueError, KeyError):
        return fail(ui, out)


def fail(ui, out):
    off = os.path.exists(f"{UNITS}/k3s.service") and system.is_active("k3s") != "active"
    ui.fail("Kubernetes doesn't answer", "k3s is off. Type: start k3s" if off else out[-1500:])
    raise Stop


def step(ui, args, undo=None, **kw):
    cmd, root = here(ui)
    name = " ".join(cmd)
    return Run(f"{name} {args}", undo=f"{name} {undo}" if undo else None, root=root, **kw)


def apply_text(ui, file="-", **kw):
    """kubectl apply. A slow server can need some time until it takes something, above all shortly after the start.
    What j++ wrote itself is only checked by the server: the check of kubectl needs a big download from it first."""
    cmd, root = here(ui)
    name = " ".join(cmd)
    line = f'printf "%s\\n" "$text" | {name} apply --validate=false -f -' if file == "-" else f"{name} apply -f {q(file)}"
    script = ('text=$(cat); ' if file == "-" else "") + (f'for i in 1 2 3 4 5; do out=$({line} 2>&1) && {{ echo "$out"; exit 0; }}; '
              'case "$out" in *Timeout*|*"deadline exceeded"*|*"connection refused"*|*"currently unable"*) sleep 5;; *) break;; esac; done; echo "$out"; exit 1')
    undo = kw.pop("undo", None)
    return Run(script, undo=f"{name} {undo}" if undo else None, root=root, **{"show": f"{name} apply -f {file}", "timeout": 240, **kw})


def apps(ui, own=False):
    """[{name, space, kind, image, want, ready, ports}]"""
    out = []
    for o in get(ui, "deployments,statefulsets,daemonsets", "-A"):
        space, spec, st = o["metadata"]["namespace"], o["spec"], o.get("status", {})
        if space in OWN and not own:
            continue
        want = st.get("desiredNumberScheduled", 0) if o["kind"] == "DaemonSet" else spec.get("replicas", 1)
        ready = st.get("numberReady", 0) if o["kind"] == "DaemonSet" else st.get("readyReplicas", 0)
        boxes = spec["template"]["spec"]["containers"]
        out.append({"name": o["metadata"]["name"], "space": space, "kind": o["kind"], "want": want, "ready": ready, "image": boxes[0]["image"], "box": boxes[0]["name"], "labels": spec["template"]["metadata"].get("labels", {})})
    return sorted(out, key=lambda a: (a["space"] != "default", a["space"], a["name"]))


def title(a):
    return a["name"] if a["space"] == "default" else f"{a['space']}/{a['name']}"


def pick(ui, w, given=None, name="Which app", kinds=None):
    rows = [a for a in apps(ui) if not kinds or a["kind"] in kinds]
    key = w.pick(name, list(zip([title(a) for a in rows], lines_of([(title(a), f"{a['ready']} of {a['want']} run", a["image"]) for a in rows]))), given=given, empty="No apps of yours run in Kubernetes yet. Type: run an app in kubernetes")
    return next(a for a in rows if title(a) == key)


def ref(a):
    return f"-n {a['space']} {KINDS[a['kind']]}/{a['name']}"


def doors(ui):
    """{(space, app): [how it can be reached]}"""
    found = {}
    all_ = get(ui, "services,ingresses", "-A")
    served = {(o["metadata"]["namespace"], o["metadata"]["name"]): o["spec"].get("selector") or {} for o in all_ if o["kind"] == "Service"}
    ways = []
    for o in all_:
        space, spec = o["metadata"]["namespace"], o["spec"]
        if o["kind"] == "Service" and spec.get("type") in ("LoadBalancer", "NodePort"):
            ways.append(((space, o["metadata"]["name"]), ["port " + str(p["port"] if spec["type"] == "LoadBalancer" else p["nodePort"]) for p in spec["ports"]]))
        elif o["kind"] == "Ingress":
            for r in spec.get("rules") or []:
                for p in (r.get("http") or {}).get("paths", []):
                    ways.append(((space, p["backend"].get("service", {}).get("name")), [r.get("host", "every name")]))
    for key, words in ways:
        found.setdefault((key[0], json.dumps(served.get(key, {}), sort_keys=True)), []).extend(words)
    return found


def trouble(ui, a=None):
    """[(space/pod, reason, more)] of what doesn't run."""
    rows = []
    for p in get(ui, "pods", *(["-n", a["space"]] if a else ["-A"])):
        labels = p["metadata"].get("labels", {})
        if a and any(labels.get(k) != v for k, v in a["labels"].items()) or p.get("status", {}).get("phase") == "Succeeded":
            continue
        st = p.get("status", {})
        for c in st.get("containerStatuses") or []:
            wait, last = (c.get("state") or {}).get("waiting"), (c.get("lastState") or {}).get("terminated") or {}
            if not c.get("ready"):
                why = (wait or {}).get("reason") or ("starting" if (c.get("state") or {}).get("running") else "stopped")
                rows.append((p["metadata"]["name"], REASONS.get(why, why), ((wait or {}).get("message") or "")[:200] if why != "CrashLoopBackOff" else f"it ended with code {last.get('exitCode', '?')}" + (", it ran out of memory" if last.get("reason") == "OOMKilled" else "")))
        if not st.get("containerStatuses"):
            why = next((c.get("message", "") for c in st.get("conditions") or [] if c.get("status") == "False"), "")
            rows.append((p["metadata"]["name"], "waits for a server", why[:200]))
    return rows


REASONS = {"CrashLoopBackOff": "stops again and again", "ImagePullBackOff": "its image can't be downloaded", "ErrImagePull": "its image can't be downloaded", "InvalidImageName": "that image name is wrong",
           "ContainerCreating": "starting", "PodInitializing": "starting", "CreateContainerConfigError": "a setting it needs is missing"}


# ---------- the servers ----------

def nodes(ui):
    """[(name, state, role, version, address)]"""
    out = []
    for n in get(ui, "nodes"):
        ready = any(c["type"] == "Ready" and c["status"] == "True" for c in n["status"].get("conditions", []))
        boss = any("control-plane" in k for k in n["metadata"].get("labels", {}))
        ip = next((a["address"] for a in n["status"].get("addresses", []) if a["type"] == "InternalIP"), "")
        out.append((n["metadata"]["name"], ("paused" if n["spec"].get("unschedulable") else "works") if ready else "DOESN'T ANSWER", "leads" if boss else "works for it", n["status"]["nodeInfo"]["kubeletVersion"], ip))
    return out


@action("kube.status")
def status(ui, target=None):
    rows = nodes(ui)
    ok, top = ask(ui, "top", "nodes", "--no-headers")
    use = {p[0]: (f"{p[2]} busy", f"{p[4]} memory") for p in (ln.split() for ln in top.splitlines()) if len(p) >= 5} if ok else {}
    text = table([(*r[:3], *use.get(r[0], ("", "")), r[4], r[3]) for r in rows], ["Server", "", "", "", "", "Address", "Version"], of=[Thing("node", r[0], paused=r[1] == "paused") for r in rows])
    bad = trouble(ui)
    more = ["", "## What doesn't run", "", *table(bad).splitlines()] if bad else ["", "Everything runs."]
    ui.page("Kubernetes", text + "\n" + "\n".join(more))


def machine():
    return {"x86_64": ("amd64", "k3s"), "aarch64": ("arm64", "k3s-arm64"), "armv7l": ("arm", "k3s-armhf")}.get(platform.machine(), (None, None))


def program(ui):
    """The program k3s, checked with its checksum. True when it is there."""
    if os.path.exists(BIN):
        return True
    arch, name = machine()
    if not arch:
        ui.say(f"There is no k3s for this kind of processor ({platform.machine()}).", bad=True)
        return False
    if not need(ui, "curl", "curl downloads files."):
        return False
    ok, url = look(ui, "curl", "-fsSL", "-o", "/dev/null", "-w", "%{url_effective}", "https://update.k3s.io/v1-release/channels/stable", timeout=40)
    version = url.strip().rsplit("/", 1)[-1]
    if not ok or not re.fullmatch(r"v\d[\w.+-]+", version):
        ui.fail("I can't ask which version of k3s is the newest", url)
        return False
    base = "https://github.com/k3s-io/k3s/releases/download/" + version.replace("+", "%2B")
    if not ui.sure(f"Download k3s {version}?", ["k3s is a complete Kubernetes in one program, about 75 MB.", f"From: {base}", "", "Its checksum is compared afterwards."], 1):
        return False
    part = BIN + ".part"
    ui.interactive(f"curl -fL --retry 3 --progress-bar -o {part} {base}/{name} && curl -fsSL {base}/sha256sum-{arch}.txt | awk '$2 == \"{name}\" {{print $1\"  {part}\"}}' | sha256sum -c --status && chmod 755 {part} && mv {part} {BIN} || rm -f {part}", root=True, wait=False)
    if not os.path.exists(BIN):
        ui.say("The download didn't work, or the file was damaged. Try it again.", bad=True)
        return False
    return True


def wait_for(line, seconds, why):
    return f"for i in $(seq {seconds}); do {line} && exit 0; sleep 1; done; echo {q(why)}; journalctl -u k3s -u k3s-agent -n 15 -o cat --no-pager; exit 1"


@action("kube.setup")
@guided("Install Kubernetes", "Websites by name")
def setup(ui, w, target=None, **said):
    if tool()[0] and os.path.exists(f"{UNITS}/k3s.service"):
        ui.say("Kubernetes is on this server already. Type: kubernetes status")
        return
    if os.path.exists(f"{UNITS}/k3s-agent.service"):
        ui.say("This server works for the Kubernetes of another one already. To change that, type: remove kubernetes", bad=True)
        return
    size = int((re.findall(r"MemTotal:\s+(\d+)", read(ui, "/proc/meminfo") or "") or [0])[0]) * 1024
    ports = [p[2] or "something" for p in network.listening(ui) if str(p[0]) in ("80", "443")]
    if ports:
        own = False
        note = f"{ports[0]} uses the ports 80 and 443 here already, so Kubernetes leaves them alone. Apps get a port of their own, and {ports[0]} can send a website to it."
    else:
        own = w.yes("Websites by name", "Kubernetes takes the ports 80 and 443, and sends each name to its app", "No: each app gets a port of its own")
        note = "Kubernetes takes the ports 80 and 443 of this server." if own else "Each app gets a port of its own."
    if not program(ui):
        return
    config = 'write-kubeconfig-mode: "0600"\n' + ("" if own else "disable:\n  - traefik\n")
    plan = [Run(f"install -d -m 700 {os.path.dirname(CONFIG)}"), Put(CONFIG, "# Written by j++. After a change: systemctl restart k3s\n" + config, "600"), Put(f"{UNITS}/k3s.service", SERVER, "644"), Run("systemctl daemon-reload"),
            *router.allow(ui, *[f"allow from {n}" for n in NETS]), Run("systemctl enable -q --now k3s", undo=AWAY, timeout=600, explain=why_not),
            Run(wait_for(f"{BIN} kubectl get nodes 2>/dev/null | grep -q ' Ready'", 180, "It didn't get ready."), show=f"{BIN} kubectl get nodes   (until it is ready)", timeout=200),
            Run(f"for i in $(seq 60); do [ \"$({BIN} kubectl get deploy -n kube-system -o name 2>/dev/null | wc -l)\" -ge 3 ] && break; sleep 1; done; {BIN} kubectl wait --for=condition=Available deploy --all -n kube-system --timeout=300s",
                show=f"{BIN} kubectl wait deploy --all -n kube-system   (until its own parts run)", timeout=400, fine=True)]
    if carry_out(ui, "Install Kubernetes on this server?", plan, "Kubernetes runs. Next: run an app in kubernetes", [note, "It needs about 700 MB of memory for itself."] + (["This server has little memory. It may get slow."] if 0 < size < 1.9e9 else []), undoable=False):
        ui.live.refresh()


def why_not(out):
    return "Kubernetes didn't start. Its log says why: type show logs of k3s"


def reach(ui, ip):
    """Firewall steps so that a server may work together with this one."""
    return router.allow(ui, f"allow from {ip} to any port 6443 proto tcp", f"allow from {ip} to any port 10250 proto tcp", f"allow from {ip} to any port 8472 proto udp")


def token(ui):
    text = (read(ui, TOKEN) or "").strip()
    if not text:
        ui.say("Only the server where Kubernetes was installed can invite others.", bad=True)
        raise Stop
    return text


@action("kube.invite")
@guided("Add a server to Kubernetes", "Which server")
def invite(ui, w, target=None, **said):
    here(ui)
    key, known = token(ui), servers.load()
    name = w.pick("Which server", [(s["name"], f"{s['name']}   {s['host']}, I do it over SSH") for s in known] + [("", "Another one: I show what to type there")], given=said.get("server") or target)
    if not name:
        ip = w.ask("Its address", "Its address, so that the firewall lets it in:", check=router.is_ip)
        mine = way_to(ui, ip)
        plan = reach(ui, ip)
        if plan and not carry_out(ui, f"Let {ip} in?", plan, f"{ip} may work together with this server."):
            return
        ui.page("Add a server to Kubernetes", f"On the other server, open j++ and type: join kubernetes\n\nIt asks for two things:\n\nAddress   {mine}\nToken     {key}\n\nThe token is like a password: who has it can add servers.")
        return
    s = next(s for s in known if s["name"] == name)
    code, out = servers.on(s, "uname -m; hostname; echo ${SSH_CONNECTION%% *}; ls " + f"{UNITS}/k3s.service {UNITS}/k3s-agent.service 2>/dev/null", True, 25)
    lines = out.split()
    if code and len(lines) < 3:
        ui.say(f"{name}: {servers.reason(s, code, out) or out[-200:]}", bad=True)
        return
    if len(lines) > 3:
        ui.say(f"{name} has a Kubernetes already. Remove that first.", bad=True)
        return
    if lines[0] != platform.machine():
        ui.say(f"{name} has another kind of processor. Open j++ there and type: join kubernetes", bad=True)
        return
    ok, ip = look(ui, "getent", "ahostsv4", s["host"])
    ip = ip.split()[0] if ok and ip.split() else s["host"]
    config = f"server: https://{lines[2]}:6443\ntoken: {key}\n"
    text = AGENT.replace("'", "'\\''")
    plan = [*reach(ui, ip), Run(f"cat {BIN} | {servers.far(s, f'cat > {BIN} && chmod 755 {BIN}')}", undo=servers.far(s, AWAY), show=f"(on {name}) the same k3s as here", timeout=900),
            Run(servers.far(s, f"umask 077; mkdir -p {os.path.dirname(CONFIG)} && cat > {CONFIG}"), data=config, show=f"(on {name}) write {CONFIG}   (with the token in it)"),
            Run(servers.far(s, f"printf %s '{text}' > {UNITS}/k3s-agent.service && systemctl daemon-reload && {{ command -v ufw >/dev/null && for n in {' '.join(NETS)} {lines[2]}; do ufw allow from $n >/dev/null; done; true; }} && systemctl enable -q --now k3s-agent"), show=f"(on {name}) systemctl enable --now k3s-agent", timeout=300),
            Run(wait_for(f"{BIN} kubectl get node {q(lines[1].lower())} 2>/dev/null | grep -q ' Ready'", 150, f"{name} didn't join."), show=f"{BIN} kubectl get node {lines[1].lower()}   (until it is ready)", timeout=200)]
    if lines[1].lower() in [n[0] for n in nodes(ui)]:
        ui.say(f"A server with the name {lines[1]} is in there already. Each server needs a name of its own. On {name}, type: change the server name", bad=True)
        return
    carry_out(ui, f"Add {name} to Kubernetes?", plan, f"{name} works for this Kubernetes now. Apps can run there too.", ["The two talk over the ports 6443, 10250 and 8472. Both need to be in one network, or let each other in."])


def way_to(ui, ip):
    ok, out = look(ui, "ip", "-j", "route", "get", ip)
    try:
        return json.loads(out)[0]["prefsrc"]
    except (ValueError, KeyError, IndexError):
        return "the address of this server"


@action("kube.join")
@guided("Work for another Kubernetes", "Address", "Token")
def join(ui, w, target=None, **said):
    if any(os.path.exists(f"{UNITS}/{u}.service") for u in ("k3s", "k3s-agent")):
        ui.say("This server has a Kubernetes already. To take it away, type: remove kubernetes", bad=True)
        return
    ip = w.ask("Address", "The address of the server where Kubernetes is installed. There, type: add a server to kubernetes", given=said.get("ip"), check=is_host)
    key = w.ask("Token", "The token it shows:", check=lambda t: None if re.fullmatch(r"K10[0-9a-f]{64}::(server|node):\w+", t) else "The whole token, please. It starts with K10.")
    if not program(ui):
        return
    plan = [Run(f"install -d -m 700 {os.path.dirname(CONFIG)}"), Put(CONFIG, f"server: https://{ip}:6443\ntoken: {key}\n", "600", secret=True), Put(f"{UNITS}/k3s-agent.service", AGENT, "644"), Run("systemctl daemon-reload"),
            *router.allow(ui, *[f"allow from {n}" for n in (*NETS, ip)]), Run("systemctl enable -q --now k3s-agent", undo=AWAY, timeout=300, explain=why_not),
            Run(wait_for("ip link show cni0 >/dev/null 2>&1 || ip link show flannel.1 >/dev/null 2>&1", 120, "It didn't join. Does the other server let this one in at the ports 6443, 10250 and 8472?"), show="ip link show flannel.1   (until it is connected)", timeout=150)]
    carry_out(ui, f"Work for the Kubernetes of {ip}?", plan, f"This server works for the Kubernetes of {ip} now. You see it there.", ["Apps are managed on the other server."], undoable=False)


def pick_node(ui, w, given, others=False):
    rows = [n for n in nodes(ui) if not others or n[2] != "leads"]
    return w.pick("Which server", list(zip([r[0] for r in rows], lines_of(rows))), given=given, empty="There is only this one server in Kubernetes.")


@action("kube.pause")
@guided("Pause a server of Kubernetes", "Which server")
def pause(ui, w, target=None, **said):
    here(ui)
    n = pick_node(ui, w, target)
    if next(r for r in nodes(ui) if r[0] == n)[1] == "paused":
        carry_out(ui, f"Let apps run on {n} again?", [step(ui, f"uncordon {q(n)}", undo=f"cordon {q(n)}")], f"New apps may run on {n} again.")
        return
    if len(nodes(ui)) == 1:
        ui.say("It is the only server of this Kubernetes. The apps couldn't go anywhere.", bad=True)
        return
    carry_out(ui, f"Move all apps away from {n}?", [step(ui, f"drain {q(n)} --ignore-daemonsets --delete-emptydir-data --timeout=240s", undo=f"uncordon {q(n)}", timeout=260)], f"{n} is empty now. You can work on it. When it is ready, type: pause a server of kubernetes",
              ["The apps start on the other servers. Apps that keep data on this server wait until it is back."])


@action("kube.drop")
@guided("Take a server out of Kubernetes", "Which server")
def drop(ui, w, target=None, **said):
    here(ui)
    n = pick_node(ui, w, target, others=True)
    ip = next(r for r in nodes(ui) if r[0] == n)[4]
    s = next((s for s in servers.load() if s["host"] == ip or s["name"] == n), None)
    plan = [step(ui, f"drain {q(n)} --ignore-daemonsets --delete-emptydir-data --force --timeout=120s", fine=True, timeout=140), step(ui, f"delete node {q(n)}"),
            *([Run(servers.far(s, AWAY), show=f"(on {s['name']}) remove k3s", fine=True, timeout=200)] if s else []), *router.close(ui, *(f"allow from {ip} to any port {p}" for p in ("6443 proto tcp", "10250 proto tcp", "8472 proto udp")))]
    carry_out(ui, f"Take {n} out of Kubernetes?", plan, f"{n} doesn't belong to it any more.", ["Its apps start on the other servers. Data that apps kept on it is deleted for good."] + ([] if s else [f"On {n} itself, open j++ and type: remove kubernetes"]), level=2, undoable=False)


@action("kube.uninstall")
@guided("Remove Kubernetes from this server")
def uninstall(ui, w, target=None, **said):
    if not any(os.path.exists(f"{UNITS}/{u}.service") for u in ("k3s", "k3s-agent")):
        ui.say("There is no Kubernetes of j++ on this server.")
        return
    lead = os.path.exists(f"{UNITS}/k3s.service")
    carry_out(ui, "Remove Kubernetes from this server?", [Run(AWAY, show="systemctl disable --now k3s; rm -rf /var/lib/rancher /etc/rancher", timeout=300), *router.close(ui, *[f"allow from {n}" for n in NETS])], "Kubernetes is gone from this server.",
              ["All its apps and their data are deleted for good." if lead else "The apps on this server start on another one. Data they kept here is deleted for good."], level=2, undoable=False)


# ---------- the apps ----------

@action("kube.apps")
def show(ui, target=None):
    here(ui)
    rows, ways = apps(ui), doors(ui)
    text = table([(title(a), f"{a['ready']} of {a['want']} run", a["image"], ", ".join(dict.fromkeys(next((w for (s, sel), w in ways.items() if s == a["space"] and sel != "{}" and all(a["labels"].get(k) == v for k, v in json.loads(sel).items())), [])))) for a in rows],
                 ["App", "", "Image", "Reached at"], of=[Thing("kubeapp", title(a), app=a["kind"]) for a in rows])
    ui.page("Apps in Kubernetes", text or "No apps of yours run in Kubernetes yet. Type: run an app in kubernetes")


def manifest(name, image, copies, port, way, value, env, folder, space="default"):
    """The objects of one app, as JSON (kubectl reads that too)."""
    labels = {"app": name}
    box = {"name": name, "image": image}
    pod = {"containers": [box]}
    out = []
    if port:
        box["ports"] = [{"containerPort": int(port)}]
        box["readinessProbe"] = {"tcpSocket": {"port": int(port)}, "periodSeconds": 5}
    if env:
        out.append({"apiVersion": "v1", "kind": "Secret", "metadata": {"name": f"{name}-settings", "labels": labels}, "stringData": env})
        box["envFrom"] = [{"secretRef": {"name": f"{name}-settings"}}]
    if folder:
        out.append({"apiVersion": "v1", "kind": "PersistentVolumeClaim", "metadata": {"name": f"{name}-data", "labels": labels}, "spec": {"accessModes": ["ReadWriteOnce"], "resources": {"requests": {"storage": "5Gi"}}}})
        box["volumeMounts"] = [{"name": "data", "mountPath": folder}]
        pod["volumes"] = [{"name": "data", "persistentVolumeClaim": {"claimName": f"{name}-data"}}]
    out.append({"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "labels": labels},
                "spec": {"replicas": int(copies), "selector": {"matchLabels": labels}, **({"strategy": {"type": "Recreate"}} if folder else {}), "template": {"metadata": {"labels": labels}, "spec": pod}}})
    if port:
        out.append({"apiVersion": "v1", "kind": "Service", "metadata": {"name": name, "labels": labels},
                    "spec": {"selector": labels, "type": "LoadBalancer" if way == "port" else "ClusterIP", "ports": [{"port": int(value) if way == "port" else int(port), "targetPort": int(port)}]}})
        if way == "name":
            out.append({"apiVersion": "networking.k8s.io/v1", "kind": "Ingress", "metadata": {"name": name, "labels": labels},
                        "spec": {"rules": [{"host": value, "http": {"paths": [{"path": "/", "pathType": "Prefix", "backend": {"service": {"name": name, "port": {"number": int(port)}}}}]}}]}})
    for o in out:
        o["metadata"]["namespace"] = space
    return json.dumps({"apiVersion": "v1", "kind": "List", "items": out}, indent=1)


def ready_line(ui, a, seconds=300):
    """Waits until the app runs, and says why when it doesn't. What can't get better, like a wrong image, ends it early."""
    cmd = " ".join(here(ui)[0])
    pods = " -l ".join(["", ",".join(f"{k}={v}" for k, v in a["labels"].items())])
    waiting = f"{cmd} get pods -n {a['space']}{pods} -o jsonpath='{{.items[*].status.containerStatuses[*].state.waiting.reason}}'"
    script = (f"end=$(($(date +%s) + {seconds})); bad=0; while [ $(date +%s) -lt $end ] && [ $bad -lt 3 ]; do {cmd} rollout status {ref(a)} --timeout=8s 2>&1 && exit 0; "
              f"case \"$({waiting})\" in *ImagePull*|*InvalidImage*|*ConfigError*) bad=$((bad + 1));; *) bad=0;; esac; done; echo; {cmd} get pods -n {a['space']}{pods} -o jsonpath='{{range .items[*].status.containerStatuses[*]}}{{.state.waiting.reason}}: {{.state.waiting.message}}{{\"\\n\"}}{{end}}'; "
              f"{cmd} logs -n {a['space']}{pods} --tail=15 2>&1; exit 1")
    return Run(script, root=here(ui)[1], show=f"{cmd} rollout status {ref(a)}", timeout=seconds + 40, explain=lambda out: next((f"The app didn't get ready: {t}." for k, t in REASONS.items() if k in out and t != "starting"), None))


@action("kube.run")
@guided("Run an app in Kubernetes", "Image", "Namespace", "Name", "Port", "How to reach it", "Copies", "Folder", "Settings")
def run(ui, w, target=None, **said):
    here(ui)
    image = w.ask("Image", "Which image? Like nginx or postgres:17", given=said.get("image") or target, check=is_image)
    from .kubemore import pick_space
    space = pick_space(ui, w)
    taken = [a["name"] for a in apps(ui) if a["space"] == space]
    guess = re.sub(r"[^a-z0-9-]", "-", re.sub(r"[:@][^/]*$", "", image).split("/")[-1].lower())
    name = w.ask("Name", "Name for the app:", guess if guess not in taken else "", check=lambda t: is_app(t) or (f"There's already an app called {t}." if t in taken else None))
    port = w.ask("Port", "Which port does the app use inside? Like 80 for a website. Nothing when it has none.", "80" if re.match(r"(nginx|httpd|caddy)\b", image) else "", optional=True, check=is_port)
    way = value = ""
    if port:
        names = any(o["metadata"]["name"] == "traefik" for o in get(ui, "services", "-n", "kube-system"))
        way = w.pick("How to reach it", ([("name", "By its name, like shop.example.com")] if names else []) + [("port", "At a port of each server"), ("", "Only other apps in Kubernetes reach it")])
        if way == "name":
            value = w.ask("Domain", "Under which name?", check=is_domain)
        elif way == "port":
            value = w.ask("Port outside", "Which port on the servers?", next((str(p) for p in range(8080, 8180) if port_free(ui, p)), "8080"), check=lambda t: is_port(t) or (None if port_free(ui, int(t)) else f"Port {t} is in use already."))
    folder = w.ask("Folder", "Does it keep data? Then the folder inside the app, like /var/lib/postgresql/data. Nothing when it has none.", optional=True, check=lambda t: None if re.fullmatch(r"/[\w./-]+", t) else "The whole path, starting with /")
    copies = "1" if folder else w.ask("Copies", "How many of it, for more visitors? They share the work.", "1", check=is_number(1, 100))
    env = w.ask("Settings", "Settings, like TZ=Asia/Kolkata PASSWORD=secret:", optional=True, check=lambda t: next((f"{x}: write it as NAME=value." for x in containers._split(t) if not re.match(r"[A-Za-z_]\w*=", x)), None))
    pairs = dict(x.split("=", 1) for x in containers._split(env))
    a = {"name": name, "space": space, "kind": "Deployment", "labels": {"app": name}}
    text = manifest(name, image, copies, port, way, value, pairs, folder, space)
    kinds = ["Deployment"] + ["Service"] * bool(port) + ["Ingress"] * (way == "name") + ["Secret with " + ", ".join(pairs)] * bool(pairs) + [f"PersistentVolumeClaim for {folder}"] * bool(folder)
    plan = [apply_text(ui, undo=f"delete deploy,svc,ing,secret,pvc -n {space} -l app={name} --ignore-not-found", data=text, show=f"{' '.join(here(ui)[0])} apply -f -   ({', '.join(kinds)})"), ready_line(ui, a)]
    where = {"name": f"Open http://{value} once the domain points to this server.", "port": f"It is at port {value} of each server of this Kubernetes.", "": f"Other apps reach it as {name if space == 'default' else name + '.' + space}:{port}." if port else ""}[way]
    carry_out(ui, f"Run {name} in Kubernetes?", plan, f"{name} runs. {where}".strip(), [f"{image}, {copies} {'copy' if copies == '1' else 'copies'}"] + (["Its data stays on the server where it runs."] if folder else []) + (["Kubernetes opens that port itself, also when the firewall is on."] if way == "port" else []))


@action("kube.scale")
@guided("More or fewer copies", "Which app", "Copies")
def scale(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target, kinds=("Deployment", "StatefulSet"))
    if any(o["spec"]["scaleTargetRef"]["name"] == a["name"] for o in get(ui, "hpa", "-n", a["space"])):
        ui.say(f"{title(a)} changes the number of its copies by itself. For other numbers, type: copies that follow the work")
        return
    n = w.ask("Copies", f"How many copies? Now {a['want']}. 0 stops the app.", given=said.get("number"), check=is_number(0, 500))
    if int(n) == a["want"]:
        ui.say(f"{a['name']} has {n} already.")
        return
    kept = [v["persistentVolumeClaim"]["claimName"] for o in get(ui, KINDS[a["kind"]], "-n", a["space"], f"--field-selector=metadata.name={a['name']}") for v in o["spec"]["template"]["spec"].get("volumes", []) if "persistentVolumeClaim" in v]
    carry_out(ui, f"Run {n} of {title(a)}?", [step(ui, f"scale {ref(a)} --replicas={n}", undo=f"scale {ref(a)} --replicas={a['want']}"), *([ready_line(ui, a)] if n != "0" else [])], f"{title(a)} is stopped. Its settings and data stay" if n == "0" else f"{n} of {title(a)} run now.",
              [f"All copies use the same data ({kept[0]}). Not every program can do that; a database can't."] if kept and int(n) > 1 and a["kind"] == "Deployment" else [])


@action("kube.logs")
@guided("Log of an app in Kubernetes", "Which app")
def logs(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target)
    ok, out = ask(ui, "logs", "-n", a["space"], "-l", ",".join(f"{k}={v}" for k, v in a["labels"].items()), "--tail=300", "--timestamps", "--all-containers", "--max-log-requests=50", timeout=40)
    lines = sorted(re.sub(r"^(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)\S*", r"\1 \2", ln) for ln in out.splitlines())
    ui.page(f"Log of {title(a)} (newest last)", "\n".join(lines) or "Its log is empty.")


@action("kube.update")
@guided("New version of an app in Kubernetes", "Which app", "Image")
def update(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target)
    image = w.ask("Image", "Which image? The version comes after the colon.", a["image"], given=said.get("image"), check=is_image)
    if image == a["image"]:
        first = step(ui, f"rollout restart {ref(a)}", undo=f"rollout undo {ref(a)}")
        lines = ["The image name stays the same. Kubernetes only looks for a newer one when it is without a version, or :latest."]
    else:
        first, lines = step(ui, f"set image {ref(a)} {q(a['box'] + '=' + image)}", undo=f"set image {ref(a)} {q(a['box'] + '=' + a['image'])}"), [f"{a['image']} becomes {image}"]
    carry_out(ui, f"Update {title(a)}?", [first, ready_line(ui, a)], f"{title(a)} is updated.", lines + ["The old one runs until the new one is ready." if a["want"] else ""])


@action("kube.back")
@guided("Go back to the version before", "Which app")
def back(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target)
    ok, out = ask(ui, "rollout", "history", "-n", a["space"], f"{KINDS[a['kind']]}/{a['name']}")
    if len(re.findall(r"(?m)^\d+ ", out)) < 2:
        ui.say(f"{title(a)} has no version before this one.")
        return
    carry_out(ui, f"Go back to the version of {title(a)} before?", [step(ui, f"rollout undo {ref(a)}", undo=f"rollout undo {ref(a)}"), ready_line(ui, a)], f"{title(a)} runs the version before again.")


@action("kube.restart")
@guided("Restart an app in Kubernetes", "Which app")
def restart(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target)
    carry_out(ui, f"Restart {title(a)}?", [step(ui, f"rollout restart {ref(a)}"), ready_line(ui, a)], f"{title(a)} is restarted.")


@action("kube.shell")
@guided("Go inside an app in Kubernetes", "Which app")
def shell(ui, w, target=None, **said):
    cmd, root = here(ui)
    a = pick(ui, w, said.get("name") or target)
    ui.interactive(f"{' '.join(cmd)} exec -it {ref(a)} -- sh -c 'command -v bash >/dev/null && exec bash || exec sh'", root=root, note=f"You are inside {a['name']}. Type exit to come back.")


@action("kube.remove")
@guided("Remove an app from Kubernetes", "Which app")
def remove(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target)
    mine = a["labels"].get("app") == a["name"]
    data = [o["metadata"]["name"] for o in get(ui, "pvc", "-n", a["space"], "-l", f"app={a['name']}")] if mine else []
    what = f"delete deploy,sts,ds,svc,ing,secret,pvc -n {a['space']} -l app={q(a['name'])} --ignore-not-found" if mine else f"delete {ref(a)}"
    carry_out(ui, f"Remove {title(a)} from Kubernetes?", [step(ui, what, timeout=180)], f"{title(a)} is gone.", ([f"Its data ({', '.join(data)}) is deleted for good."] if data else ["This can't be undone."]), level=2 if data else 1, name=a["name"] if data else None)


@action("kube.apply")
@guided("Use a file for Kubernetes", "Which file")
def apply(ui, w, target=None, **said):
    here(ui)
    path = w.path("Which file", "Which file? It is called YAML and says what should run.", "file", given=said.get("path") or target)
    ok, out = ask(ui, "apply", "--dry-run=server", "-f", os.path.abspath(path), timeout=60)
    if not ok and re.search(r"Timeout|deadline exceeded|connection refused|timed out", out):
        ui.say("Kubernetes is too busy to answer just now. Try again in a minute.", bad=True)
        return
    if not ok:
        ui.fail("Kubernetes doesn't accept this file", out)
        return
    new = [m.split(" ")[0] for m in re.findall(r"(?m)^(\S+ created) ", out)]
    lines = [re.sub(r" \((server )?dry run\)$", "", ln) for ln in out.splitlines()]
    changed = [ln for ln in lines if ln.endswith("configured")]
    carry_out(ui, f"Use {os.path.basename(path)}?", [apply_text(ui, os.path.abspath(path), undo=f"delete --ignore-not-found {' '.join(map(q, new))}" if new and not changed else None)], "Kubernetes does what the file says now.", lines[:20])


@action("kube.events")
def events(ui, target=None):
    here(ui)
    bad = trouble(ui)
    rows = {}
    for e in get(ui, "events", "-A", "--field-selector=type=Warning"):
        o = e.get("involvedObject", {})
        when = e.get("lastTimestamp") or e.get("eventTime") or e["metadata"].get("creationTimestamp") or ""
        rows[(o.get("name", ""), e.get("reason", ""))] = (when[:16].replace("T", " "), o.get("name", ""), e.get("message", "").replace("\n", " ")[:200])
    text = table(sorted(rows.values(), reverse=True)[:60])
    ui.page("What's wrong in Kubernetes", ("## What doesn't run\n\n" + table(bad) if bad else "Everything runs.") + (f"\n\n## Warnings of the last hour\n\n{text}" if text else ""))

