"""Long-term monitoring: how busy the servers were, over months, and how often they and the websites could be reached.
Prometheus asks everybody once a minute and keeps the answers. j++ writes its list of whom to ask, and draws the graphs.

Prometheus has no login, so it only listens to this server itself. On the other servers, a small program (the node
exporter) tells the numbers, and systemd lets only this server ask it.
"""
import json
import os
import re
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from . import router, servers, system
from .steps import SELF, Put, Run, action, carry_out, guided, is_host, is_name, is_number, is_url, lines_of, look, need, q, read, table
from .theme import S
from .things import Thing

CONF, HOME, URL = "/etc/prometheus/prometheus.yml", "/etc/prometheus/jpp", "http://127.0.0.1:9090"
SERVERS, WEB, PROBE = f"{HOME}/servers.json", f"{HOME}/websites.json", f"{HOME}/blackbox.yml"
DEVICES, TEXT, DATA = "/etc/jpp/snmp.json", "/var/lib/prometheus/node-exporter", "/var/lib/prometheus/metrics2"
ARGS = "/etc/default/prometheus"
GRAFANA = "/etc/jpp/grafana"
DROP = "/etc/systemd/system/prometheus-node-exporter.service.d/jpp.conf"
SPANS = [("day", "The last day", 86400), ("week", "The last 7 days", 7 * 86400), ("month", "The last month", 31 * 86400), ("quarter", "The last 3 months", 92 * 86400), ("year", "The last year", 366 * 86400)]
CARDS = 'device!~"lo|veth.*|br-.*|docker.*|virbr.*|vnet.*|lxcbr.*"'
DISKS = 'fstype!~"tmpfs|ramfs|overlay|squashfs|iso9660|nsfs|fuse.*",mountpoint!~"/(run|snap|var/lib/docker).*"'

SETTINGS = """# Written by j++. To change it: j++, Monitoring. The settings from before: prometheus.yml.before-jpp
global:
  scrape_interval: 1m
  evaluation_interval: 1m

rule_files: [/etc/prometheus/jpp/rules.yml]

scrape_configs:
  - job_name: servers
    file_sd_configs:
      - files: [{servers}]
    metric_relabel_configs:
      - source_labels: [__name__]
        regex: node_scrape_.*|go_.*|promhttp_.*|node_netstat_.*|node_softnet_.*|node_sockstat_.*
        action: drop
  - job_name: websites
    metrics_path: /probe
    params:
      module: [web]
    file_sd_configs:
      - files: [{web}]
    relabel_configs:
      - source_labels: [__address__]
        target_label: __param_target
      - source_labels: [__param_target]
        target_label: instance
      - target_label: __address__
        replacement: 127.0.0.1:9115
"""
WEBS = """# Written by j++: a website is fine when it answers. Asking for a login is fine too.
modules:
  web:
    prober: http
    timeout: 15s
    http:
      preferred_ip_protocol: ip4
      ip_protocol_fallback: true
      valid_status_codes: [200, 201, 202, 203, 204, 206, 401, 403]
"""


# ---------- asking Prometheus ----------

def there():
    return os.path.exists(SERVERS)


def ready(ui):
    """Is there monitoring? Says so when there is none."""
    if there():
        return True
    ui.say("Nothing is measured over a long time yet. Type: set up monitoring", bad=True)
    return False


@system.aside
def answer(path, **params):
    """What Prometheus says, or None when it doesn't answer."""
    try:
        with urllib.request.urlopen(f"{URL}/api/v1/{path}?{urllib.parse.urlencode(params)}", timeout=30) as r:
            data = json.load(r)
        return data["data"]["result"] if data.get("status") == "success" else None
    except (OSError, ValueError, KeyError):
        return None


def values(query, by="name"):
    """{name: number} right now."""
    found = {}
    for r in answer("query", query=query) or []:
        try:
            n = float(r["value"][1])
        except ValueError:
            continue
        if n == n:
            found[r["metric"].get(by, "")] = n
    return found


def series(query, seconds, points):
    """The numbers of a time span: a list as long as points, None where there is nothing."""
    end, step = time.time(), max(60, seconds // points)
    out = [None] * points
    for r in (answer("query_range", query=query, start=end - step * (points - 1), end=end, step=step) or [])[:1]:
        for t, v in r["values"]:
            i = round((t - (end - step * (points - 1))) / step)
            if 0 <= i < points and v not in ("NaN", "+Inf", "-Inf"):
                out[i] = float(v)
    return out


def window(seconds, points):
    """How far back each point of a graph looks, so that nothing between two points is lost."""
    return f"{max(300, seconds // points)}s"


def one(name):
    return 'name="' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def queries(name, span, points):
    """[(what, unit, query, query of the highest moments or None)] for the graphs of a server."""
    who, w = one(name), window(span, points)

    def both(what, unit, now):
        """Over a long time, each point stands for hours. Then the average and the highest moment are both shown."""
        return (what, unit, f"avg_over_time(({now})[{w}:15m])", f"max_over_time(({now})[{w}:15m])") if span > 2 * 86400 else (what, unit, now, None)
    return [both("Processor", "%", f'100 * (1 - avg(rate(node_cpu_seconds_total{{mode="idle",{who}}}[15m])))' if span > 2 * 86400 else f'100 * (1 - avg(rate(node_cpu_seconds_total{{mode="idle",{who}}}[{w}])))'),
            both("Memory", "%", f"100 * (1 - node_memory_MemAvailable_bytes{{{who}}} / node_memory_MemTotal_bytes{{{who}}})"),
            ("Fullest disk", "%", f"max(100 * (1 - node_filesystem_avail_bytes{{{who},{DISKS}}} / node_filesystem_size_bytes{{{who},{DISKS}}}))", None),
            both("Comes in over the network", "bit", f"8 * sum(rate(node_network_receive_bytes_total{{{who},{CARDS}}}[15m]))"),
            both("Goes out over the network", "bit", f"8 * sum(rate(node_network_transmit_bytes_total{{{who},{CARDS}}}[15m]))")]


# ---------- drawing ----------

def amount(n, unit):
    if n is None:
        return ""
    if unit == "%":
        return f"{n:.0f}%"
    if unit == "s":
        return f"{n * 1000:.0f} ms" if n < 1 else f"{n:.1f} s"
    for word, size in ((" Gbit", 1e9), (" Mbit", 1e6), (" kbit", 1e3)):
        if n >= size:
            return f"{n / size:.3g}{word}"
    return f"{n:.0f} bit"


def nice_top(n):
    """The next round number, for the top of a graph."""
    if n <= 0:
        return 1
    size = 10 ** len(str(int(n))) / 10 if n >= 1 else 10 ** -len(re.match(r"0\.(0*)", f"{n:.9f}").group(1)) / 10
    return next(size * k for k in (1, 2, 5, 10) if size * k >= n)


def drawing(points, unit, seconds, height=6, most=()):
    """A graph of characters, with its numbers at the left and the time below. most: the highest moments, drawn lighter."""
    have = [v for v in (*points, *most) if v is not None]
    most = most or points
    top = 100 if unit == "%" else nice_top(max(have, default=0))
    out = []
    for level in range(height, 0, -1):
        low = top * (level - 1) / height
        high = low + (0 if level > 1 else -1)
        out.append(f"{amount(top * level / height, unit):>9} " + "".join(S["full"] if v is not None and v > high else S["rest"] if m is not None and m > high else " " for v, m in zip(points, most)).rstrip())
    width, text = len(points), [" "] * (len(points) + 8)
    style = "%H:%M" if seconds <= 2 * 86400 else "%a" if seconds <= 8 * 86400 else "%d.%m." if seconds < 200 * 86400 else "%b"
    unit_s = 4 * 3600 if seconds <= 2 * 86400 else 86400 if seconds <= 8 * 86400 else 5 * 86400 if seconds < 60 * 86400 else 14 * 86400 if seconds < 200 * 86400 else 61 * 86400
    now, last = time.time(), -9
    for n in range(int(seconds / unit_s) + 1):
        t = now - seconds + n * unit_s
        t = t - t % 3600 + 3600 if unit_s < 86400 else t
        at, word = int((t - (now - seconds)) / seconds * width), time.strftime(style, time.localtime(t))
        if at + len(word) <= width and at > last:
            text[at:at + len(word)] = word
            last = at + len(word)
    return out + [" " * 10 + "".join(text).rstrip()]


def told(points, unit, most=()):
    """"now 3%, most 80%, usually 12%\""""
    have = [v for v in points if v is not None]
    return f"now {amount(have[-1], unit)}, most {amount(max([v for v in most if v is not None] or have), unit)}, usually {amount(sum(have) / len(have), unit)}" if have else "nothing measured"


def graphs(ui, title, asked, seconds):
    """A page with graphs. asked: [(what, unit, query, query of the highest moments or None)]"""
    width = max(24, min(110, ui.scr.getmaxyx()[1] - 14))
    out = []
    ui.say("Asking Prometheus...")
    light = False
    for what, unit, query, high in asked:
        points, most = series(query, seconds, width), series(high, seconds, width) if high else []
        if any(v is not None for v in points):
            out += [f"## {what}: {told(points, unit, most)}", ""] + drawing(points, unit, seconds, most=most) + [""]
            light = light or bool(high)
    ui.say("")
    if light and out:
        out.append(f"{S['full']} the average   {S['rest']} the highest moments")
    since = began()
    if since and time.time() - since < seconds:
        out.append(f"Measured since {time.strftime('%d %b %Y, %H:%M', time.localtime(since))}. Before that, the graphs are empty.")
    ui.page(title, "\n".join(out) or ("Nothing was measured yet. Look again in a few minutes." if answer("query", query="up") is not None else "Prometheus doesn't answer. Type: what's wrong with prometheus"))


def began():
    """Since when there are numbers."""
    try:
        with open(f"{HOME}/began") as f:
            return float(f.read())
    except (OSError, ValueError):
        return None


# ---------- who is watched ----------

def targets(path):
    """{name: address} of one of the lists."""
    try:
        with open(path) as f:
            return {r["labels"]["name"]: r["targets"][0] for r in json.loads(system.saw(path, f.read()))}
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return {}


def listed(path, rows):
    return Put(path, json.dumps([{"targets": [a], "labels": {"name": n}} for n, a in rows.items()], indent=1) + "\n", "644")


def devices(ui=None):
    """{name: {host, community, ...}}. Only admins may read it, because the community is a password."""
    text = read(ui, DEVICES) if ui else None
    if ui is None:
        try:
            with open(DEVICES) as f:
                text = f.read()
        except OSError:
            return {}
    try:
        return json.loads(text) if text else {}
    except ValueError:
        return {}


def here():
    return socket.gethostname()


def pick_span(w, given=None):
    return w.pick("How long back", [(s, text) for _, text, s in SPANS], given=next((s for n, _, s in SPANS if given and n in given), None))


def words_of(ui):
    return getattr(ui, "typed", "").lower()


@action("graph.show")
@guided("How busy a server was", "Which server", "How long back")
def show(ui, w, target=None, **said):
    if not ready(ui):
        return
    rows = targets(SERVERS)
    given = said.get("server") or target
    name = next(iter(rows)) if len(rows) == 1 else w.pick("Which server", [(n, n) for n in rows], given=given if given in rows else None)
    span = pick_span(w, words_of(ui))
    graphs(ui, f"{name}: {next(t for _, t, s in SPANS if s == span).lower()}", queries(name, span, 80), span)


@action("graph.all")
def everybody(ui, target=None):
    if not ready(ui):
        return
    ui.say("Asking Prometheus...")
    cpu = values('100 * (1 - avg by (name) (rate(node_cpu_seconds_total{mode="idle"}[5m])))')
    cpu_top = values('max_over_time((100 * (1 - avg by (name) (rate(node_cpu_seconds_total{mode="idle"}[15m]))))[7d:15m])')
    memory = values("100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)")
    memory_top = values("max_over_time((100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes))[7d:15m])")
    disk = values(f"max by (name) (100 * (1 - node_filesystem_avail_bytes{{{DISKS}}} / node_filesystem_size_bytes{{{DISKS}}}))")
    full = values(f"min by (name) (predict_linear(node_filesystem_avail_bytes{{{DISKS}}}[3d], 30*86400) < 0)")
    up = values('up{job="servers"}')
    ui.say("")
    rows = [(n, "on" if up.get(n) else "off" if n in up else "not asked yet", amount(cpu.get(n), "%"), amount(cpu_top.get(n), "%"), amount(memory.get(n), "%"), amount(memory_top.get(n), "%"), amount(disk.get(n), "%"), "full in a month" if n in full else "") for n in targets(SERVERS)]
    ui.page("All servers", table(rows, ["Server", "", "Processor", "most", "Memory", "most", "Disk", ""], of=lambda r: Thing("watched", r[0], on=r[1] == "on")) + "\n\nMost: in the last 7 days. Disk: the fullest one.")


# ---------- setting it up ----------

KEEP = [("90d", "3 months"), ("365d", "1 year"), ("730d", "2 years"), ("1825d", "5 years")]


def args(keep):
    return f'# Written by j++: only this server itself may ask, because Prometheus has no login.\nARGS="--web.listen-address=127.0.0.1:9090 --storage.tsdb.retention.time={keep}"\n'


def kept_now(ui=None):
    try:
        with open(ARGS) as f:
            m = re.search(r"retention\.time=(\w+)", f.read())
        return m.group(1) if m else "15d"
    except OSError:
        return "15d"


READY = Run("for i in $(seq 60); do python3 -c \"import urllib.request as u; u.urlopen('http://127.0.0.1:9090/-/ready', timeout=3)\" 2>/dev/null && exit 0; systemctl is-active -q prometheus || break; sleep 1; done; "
            "journalctl -u prometheus -n 5 -o cat --no-pager; exit 1", show="wait until Prometheus answers", timeout=80)


@action("monitor.setup")
@guided("Set up monitoring", "How long to keep it")
def setup(ui, w, target=None, **said):
    if there():
        ui.say("Monitoring is here already. Next: show graphs, or: watch another server")
        return
    keep = w.pick("How long to keep it", [(k, t + ("   (about 1 GB of disk for each server)" if k == "365d" else "")) for k, t in KEEP])
    if not need(ui, "prometheus prometheus-node-exporter", "Prometheus keeps numbers about servers for a long time. The node exporter measures them.", "prometheus", lean=True):
        return
    again = "systemctl restart prometheus prometheus-node-exporter"
    old = "".join(f"[ ! -e {f}.before-jpp ] || cp -p {f}.before-jpp {f}; " for f in (CONF, ARGS, "/etc/default/prometheus-node-exporter"))
    plan = [Run("; ".join(f"[ -e {f}.before-jpp ] || cp -p {f} {f}.before-jpp" for f in (CONF, ARGS, "/etc/default/prometheus-node-exporter")), undo=old + "true", show=f"cp -p {CONF} {CONF}.before-jpp (and the same for the files in /etc/default)"),
            Run(f"install -d -m 755 {HOME}", undo=f"rm -rf {HOME}"), Put(SERVERS, json.dumps([{"targets": ["127.0.0.1:9100"], "labels": {"name": here()}}], indent=1) + "\n", "644"), Put(WEB, "[]\n", "644"), Put(RULES, rules_text([]), "644"), Put(f"{HOME}/began", f"{time.time():.0f}\n", "644"),
            Put(CONF, SETTINGS.format(servers=SERVERS, web=WEB), "644"), Put(ARGS, args(keep), "644"),
            Put("/etc/default/prometheus-node-exporter", '# Written by j++: only this server itself may ask.\nARGS="--web.listen-address=127.0.0.1:9100"\n', "644"),
            Run("promtool check config " + CONF, explain=lambda out: None), Run("systemctl enable -q prometheus prometheus-node-exporter"), Run(again, undo=again), READY]
    if carry_out(ui, "Measure this server from now on?", plan, "This server is measured once a minute from now on. The first graph is there in ten minutes: show graphs",
                 ["Two small programs run in the background. They need about 100 MB of memory.", "Nobody else can ask them: they only listen to this server itself."]):
        ui.live.refresh()


@action("monitor.keep")
@guided("How long the numbers are kept", "How long")
def keep_(ui, w, target=None, **said):
    if not ready(ui):
        return
    now = kept_now(ui)
    keep = w.pick("How long", [(k, t + ("   (as now)" if k == now else "")) for k, t in KEEP])
    again = "systemctl restart prometheus"
    shorter = int(keep[:-1]) < int(re.sub(r"\D", "", now) or 0)
    carry_out(ui, f"Keep the numbers for {dict(KEEP)[keep]}?", [Put(ARGS, args(keep), "644"), Run(again, undo=again)], f"The numbers are kept for {dict(KEEP)[keep]}.",
              ["Older numbers are deleted soon after. This can't be undone."] if shorter else [])


def size_of(ui, folder):
    ok, out = look(ui, "du", "-sk", folder, root=True)
    m = re.match(r"(\d+)", out)
    return system.gigabytes(int(m.group(1)) * 1024) if ok and m else "?"


@action("monitor.status")
def status(ui, target=None):
    if not ready(ui):
        return
    units = [("prometheus", "keeps the numbers"), ("prometheus-node-exporter", "measures this server")]
    if targets(WEB):
        units.append(("prometheus-blackbox-exporter", "asks the websites"))
    if devices(ui):
        units.append(("jpp-snmp.timer", "asks the devices"))
    rows = [("On" if system.is_active(u) == "active" else "OFF", text, u) for u, text in units]
    since = began()
    more = [("Watched", f"{system.many(len(targets(SERVERS)), 'server')}, {system.many(len(targets(WEB)), 'website')}, {system.many(len(devices(ui)), 'device')}"), ("Kept for", dict(KEEP).get(kept_now(ui), kept_now(ui))),
            ("On the disk", size_of(ui, DATA)), ("Measured since", time.strftime("%d %b %Y", time.localtime(since)) if since else "?")]
    if os.path.exists(GRAFANA):
        more.append(("Grafana", f"http://{host_ip(ui)}:3000"))
    from . import watch
    more.append(("Alerts", "on" if watch.settings() else "off. Type: warn me when something is wrong"))
    ui.page("Monitoring", str(table(rows)) + "\n\n" + str(table(more)), things=[Thing("service", u, state="active" if s == "On" else "inactive") for s, _, u in rows])


def host_ip(ui):
    from . import network
    return next((a["local"] for c in network.cards(ui) for a in c.get("addr_info", []) if a.get("family") == "inet" and a.get("scope") == "global"), "this-server")


@action("monitor.remove")
@guided("Remove the monitoring", "The numbers")
def remove(ui, w, target=None, **said):
    if not ready(ui):
        return
    keep = w.pick("The numbers", [(True, "Keep what was measured until now"), (False, "Delete everything that was measured")])
    others = [n for n, a in targets(SERVERS).items() if not a.startswith("127.")]
    plan = []
    if os.path.exists(GRAFANA):
        plan.append(Run("docker rm -f grafana", fine=True))
    if devices(ui):
        plan.append(Run("systemctl disable -q --now jpp-snmp.timer", fine=True))
    plan += [Run("systemctl disable -q --now prometheus prometheus-node-exporter", undo="systemctl enable -q --now prometheus prometheus-node-exporter"), Run("systemctl disable -q --now prometheus-blackbox-exporter 2>/dev/null", fine=True),
             Run(f"rm -rf {HOME}.off && mv {HOME} {HOME}.off", undo=f"mv {HOME}.off {HOME}")]
    plan += [] if keep else [Run(f"find {DATA} -mindepth 1 -delete")]
    carry_out(ui, "Remove the monitoring?", plan, "Nothing is measured any more. The programs are still installed." if keep else "Nothing is measured any more, and the numbers are deleted.",
              ([f"The small program on {' and '.join(others)} stays there. To take it away too, stop watching them first."] if others else []) + ([] if keep else ["All numbers and graphs are deleted. This can't be undone."]),
              level=1 if keep else 2, name="monitoring", undoable=keep)


# ---------- other servers, websites, devices ----------

def states():
    """{name: True, False or None (not asked yet)} of everything that is watched."""
    up = {**values('up{job="servers"}'), **values("probe_success"), **values("jpp_device_up", "device")}
    return lambda n: bool(up[n]) if n in up else None


@action("monitored.list")
def watched(ui, target=None):
    if not ready(ui):
        return
    state = states()
    rows = [(n, "server", a.rsplit(":", 1)[0], "watched") for n, a in targets(SERVERS).items()] + [(n, "website", a, "watchedweb") for n, a in targets(WEB).items()] + [(n, "device", d["host"], "watcheddevice") for n, d in devices(ui).items()]
    ui.page("What is watched", table([(n, kind, {True: "answers", False: "DOESN'T ANSWER", None: "not asked yet"}[state(n)], a) for n, kind, a, _ in rows], ["Name", "", "", "Address"], of=[Thing(k, n, on=state(n)) for n, _, _, k in rows]))


@action("monitored.uptime")
def uptime(ui, target=None):
    if not ready(ui):
        return
    ui.say("Asking Prometheus...")
    parts = {s: {**values(f'100 * avg_over_time(up{{job="servers"}}[{s}])'), **values(f"100 * avg_over_time(probe_success[{s}])"), **values(f"100 * avg_over_time(jpp_device_up[{s}])", "device")} for s in ("1d", "7d", "30d", "365d")}
    took = values("avg_over_time(probe_duration_seconds[7d])")
    ui.say("")

    def share(n):
        return "" if n is None else "100%" if n >= 99.9995 else f"{n:.3f}%" if n > 99.9 else f"{n:.2f}%"
    names = [(n, "watched") for n in targets(SERVERS)] + [(n, "watchedweb") for n in targets(WEB)] + [(n, "watcheddevice") for n in devices(ui)]
    rows = [(n, *(share(parts[s].get(n)) for s in parts), amount(took[n], "s") if n in took else "") for n, _ in names]
    ui.page("How often they could be reached", table(rows, ["Name", "1 day", "7 days", "30 days", "1 year", "Answers in"], of=[Thing(k, n) for n, k in names]) + "\n\n99.9% in 30 days means: not there for 43 minutes.")


EXPORTER = """set -e
command -v prometheus-node-exporter >/dev/null || {{ export DEBIAN_FRONTEND=noninteractive; apt-get update -q; apt-get -o DPkg::Lock::Timeout=600 install -yq --no-install-recommends prometheus-node-exporter; }}
mkdir -p {folder}
printf '# Written by j++: only this address may ask.\\n[Service]\\nIPAddressDeny=any\\nIPAddressAllow=localhost {me}\\n' > {drop}
systemctl daemon-reload; systemctl enable -q prometheus-node-exporter; systemctl restart prometheus-node-exporter
if command -v ufw >/dev/null; then ufw allow from {me} to any port 9100 proto tcp >/dev/null; fi
echo it is measured now"""


@system.aside
def metrics(host):
    """Does the exporter of a server answer?"""
    try:
        with urllib.request.urlopen(f"http://{'[' + host + ']' if ':' in host else host}:9100/metrics", timeout=8) as r:
            return b"node_" in r.read(200000)
    except (OSError, ValueError):
        return False


@action("monitored.server")
@guided("Watch other servers", "Which servers")
def add_server(ui, w, target=None, **said):
    if not ready(ui):
        return
    chosen = [s for s in servers.pick(ui, w, said.get("server") or target) if s["host"]]
    names = ", ".join(s["name"] for s in chosen)
    if not ui.confirm(f"Watch {names} too?", ["A small program (prometheus-node-exporter) is installed there. It tells how busy the server is.", "Only this server may ask it, at port 9100. j++ sees to that, also in the firewall there."], 1):
        return
    seen = {}
    for s in chosen:
        code, out = servers.on(s, 'echo "${SSH_CONNECTION%% *}"', False, 25)
        if code == 0 and re.fullmatch(r"[\da-fA-F.:]+", out.strip()):
            seen[s["name"]] = out.strip()
    results = []
    for me in sorted(set(seen.values())):
        script = EXPORTER.format(folder=os.path.dirname(DROP), drop=DROP, me=me)
        results += servers.everywhere(ui, "Watch them too", [s for s in chosen if seen.get(s["name"]) == me], script, True, 600, "apt-get install prometheus-node-exporter", ask=False, show=False)
    results += [(s, 1, servers.on(s, "true", False, 20)[1] or "it can't be reached") for s in chosen if s["name"] not in seen]
    good = [s for s, code, _ in results if code == 0]
    if good:
        rows = targets(SERVERS)
        rows.update({s["name"]: f"{'[' + s['host'] + ']' if ':' in s['host'] else s['host']}:9100" for s in good})
        if not carry_out(ui, "Watch them too", [listed(SERVERS, rows)], f"{', '.join(s['name'] for s in good)}: measured once a minute from now on.", ask=False, log=f"Watch {names}"):
            return
    closed, until = [s["name"] for s in good if not metrics(s["host"])], time.monotonic() + 15
    while closed and time.monotonic() < until:                     # a slow server needs a moment to start it
        system.rest(1)
        closed = [s["name"] for s in good if s["name"] in closed and not metrics(s["host"])]
    if closed:
        ui.say(f"{' and '.join(closed)}: port 9100 is closed for this server. Something between them blocks it, maybe the firewall of the hoster.", bad=True)
    if len(good) < len(chosen):
        servers.outcome(ui, "Watch them too", results)


@action("monitored.web")
@guided("Watch a website", "Address")
def add_web(ui, w, target=None, **said):
    if not ready(ui):
        return
    url = w.ask("Address", "Which website, like https://example.com?", given=said.get("url") or target, check=lambda t: is_url(t if "://" in t else "https://" + t))
    url = url if "://" in url else "https://" + url
    rows = targets(WEB)
    if url in rows.values():
        ui.say(f"{url} is watched already.")
        return
    if not need(ui, "prometheus-blackbox-exporter", "This small program asks websites, so that Prometheus knows if they answer.", "prometheus-blackbox-exporter"):
        return
    name = re.sub(r"^https?://", "", url).rstrip("/")
    again, conf = "systemctl restart prometheus-blackbox-exporter", "/etc/default/prometheus-blackbox-exporter"
    plan = [] if read(ui, PROBE) else [Put(PROBE, WEBS, "644"), Put(conf, f'# Written by j++: only this server itself may ask.\nARGS="--config.file={PROBE} --web.listen-address=127.0.0.1:9115"\n', "644"),
                                       Run("systemctl enable -q prometheus-blackbox-exporter"), Run(again, undo=again)]
    carry_out(ui, f"Watch {url}?", plan + [listed(WEB, {**rows, name: url})], f"{name} is asked once a minute from now on. To see it: how often was a website reachable")


@action("monitored.speed")
@guided("How fast a website answered", "Which website", "How long back")
def speed(ui, w, target=None, **said):
    if not ready(ui):
        return
    rows = targets(WEB)
    name = w.pick("Which website", [(n, n) for n in rows], given=target or said.get("url"), empty="No website is watched yet. Type: watch a website")
    span = pick_span(w, words_of(ui))
    who, back = one(name), window(span, 80)
    graphs(ui, f"{name}: {next(t for _, t, s in SPANS if s == span).lower()}", [("Time until it answered", "s", f"avg_over_time(probe_duration_seconds{{{who}}}[{back}])", f"max_over_time(probe_duration_seconds{{{who}}}[{back}])"), ("Could be reached", "%", f"100 * avg_over_time(probe_success{{{who}}}[{back}])", None)], span)


@action("monitored.remove")
@guided("Stop watching something", "What")
def unwatch(ui, w, target=None, **said):
    if not ready(ui):
        return
    far, webs, dev = targets(SERVERS), targets(WEB), devices(ui)
    rows = [(("s", n), n, "server") for n, a in far.items() if not a.startswith("127.")] + [(("w", n), n, "website") for n in webs] + [(("d", n), n, "device") for n in dev]
    given = next((k for k, n, _ in rows if n in (target, said.get("server"), said.get("url"))), None)
    kind, name = w.pick("What", list(zip([r[0] for r in rows], lines_of([r[1:] for r in rows]))), given=given, empty="Only this server is watched.")
    if kind == "s":
        s = next((s for s in servers.load() if s["name"] == name), None)
        there_too = w.pick("The program there", [(True, "Take it away there too"), (False, "Leave it there")]) if s else False
        del far[name]
        if carry_out(ui, f"Stop watching {name}?", [listed(SERVERS, far)], f"{name} isn't watched any more.", ["The numbers from before stay."]) and there_too:
            servers.everywhere(ui, "Take the program away", [s], f"systemctl disable -q --now prometheus-node-exporter; rm -f {DROP}; systemctl daemon-reload; if command -v ufw >/dev/null; then "
                               "ufw status numbered | grep 9100/tcp | sed 's/.*ALLOW IN *//' | sort -u | while read a; do ufw delete allow from $a to any port 9100 proto tcp; done; fi; true", True, 120, "systemctl disable --now prometheus-node-exporter", ask=False, show=False)
        return
    if kind == "w":
        del webs[name]
        plan = [listed(WEB, webs)]
    else:
        del dev[name]
        plan = [Put(DEVICES, json.dumps(dev, indent=1) + "\n", "600", secret=True), Run(f"rm -f {TEXT}/jpp-snmp.prom")] + ([] if dev else [Run("systemctl disable -q --now jpp-snmp.timer", undo="systemctl enable -q --now jpp-snmp.timer")])
    carry_out(ui, f"Stop watching {name}?", plan, f"{name} isn't watched any more.", ["The numbers from before stay."])


# ---------- routers, switches and other devices (SNMP) ----------

OID = "1.3.6.1.2.1."
TIMER = "[Unit]\nDescription=Ask routers and switches how busy they are (set up by j++)\n\n[Timer]\nOnBootSec=1min\nOnUnitActiveSec=1min\nAccuracySec=5s\n\n[Install]\nWantedBy=timers.target\n"
SERVICE = f"[Unit]\nDescription=Ask routers and switches how busy they are (set up by j++)\n\n[Service]\nType=oneshot\nExecStart={SELF} --snmp\nTimeoutStartSec=50\n"


@system.aside
def snmp(d, *oids, walk=False):
    """{oid: value}. The password goes into a file that only this program can read, so it is never on a command line."""
    with tempfile.TemporaryDirectory(prefix="jpp-snmp") as tmp:
        lines = ["defVersion 3", f"defSecurityName {d['user']}", "defSecurityLevel authPriv", f"defAuthType {d.get('auth', 'SHA')}", f"defAuthPassphrase {d['word']}", f"defPrivType {d.get('priv', 'AES')}", f"defPrivPassphrase {d.get('word2') or d['word']}"] if d.get("user") else \
            ["defVersion 2c", f"defCommunity {d['word']}"]
        with open(os.open(f"{tmp}/snmp.conf", os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
            f.write("\n".join(lines) + "\n")
        env = dict(os.environ, SNMPCONFPATH=tmp, MIBS="")
        found = {}
        for cmd in ([["snmpbulkwalk", "-On", "-Oq", "-Oe", "-Ot", "-t", "3", "-r", "1", d["host"], o] for o in oids] if walk else [["snmpget", "-On", "-Oq", "-Oe", "-Ot", "-t", "3", "-r", "1", d["host"], *oids]]):
            try:
                out = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=25, env=env, stdin=subprocess.DEVNULL).stdout
            except (OSError, subprocess.TimeoutExpired):
                return found
            for ln in out.splitlines():
                m = re.match(r"\.([\d.]+) (.*)", ln)
                if m and "No Such" not in m.group(2) and "No more variables" not in m.group(2):
                    found[m.group(1)] = m.group(2).strip().strip('"')
        return found


def ask_device(d):
    """{"name", "text", "up", "cpu", "ports": {port: (on, bytes in, bytes out, what it is for)}}, or None when it doesn't answer."""
    base = snmp(d, OID + "1.5.0", OID + "1.1.0", OID + "1.3.0")
    if not base:
        return None
    walk = snmp(d, OID + "31.1.1.1.1", OID + "31.1.1.1.6", OID + "31.1.1.1.10", OID + "31.1.1.1.18", OID + "2.2.1.2", OID + "2.2.1.8", OID + "25.3.3.1.2", walk=True)

    def column(o):
        return {k.rsplit(".", 1)[1]: v for k, v in walk.items() if k.rsplit(".", 1)[0] == OID + o}
    names, on, into, out, about = column("31.1.1.1.1") or column("2.2.1.2"), column("2.2.1.8"), column("31.1.1.1.6"), column("31.1.1.1.10"), column("31.1.1.1.18")
    if not into:                                            # a small device: only the short counters
        small = snmp(d, OID + "2.2.1.10", OID + "2.2.1.16", walk=True)
        into, out = ({k.rsplit(".", 1)[1]: v for k, v in small.items() if k.startswith(OID + o + ".")} for o in ("2.2.1.10", "2.2.1.16"))
    cpu = [int(v) for v in column("25.3.3.1.2").values() if v.isdigit()]
    ticks = re.sub(r"\D", "", base.get(OID + "1.3.0", ""))
    return {"name": base.get(OID + "1.5.0", ""), "text": base.get(OID + "1.1.0", ""), "up": int(ticks) / 100 if ticks else None, "cpu": sum(cpu) / len(cpu) if cpu else None,
            "ports": {names[i]: (on.get(i) in ("1", "up"), into.get(i, ""), out.get(i, ""), about.get(i, "")) for i in names}}


def text_of(found):
    """What the node exporter shall tell about the devices. found: {name: what ask_device gave}"""
    def label(**kw):
        return "{" + ",".join(f'{k}="' + str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"' for k, v in kw.items()) + "}"
    out = {"jpp_device_up": [], "jpp_device_uptime_seconds": [], "jpp_device_cpu_percent": [], "jpp_port_up": [], "jpp_port_in_bytes_total": [], "jpp_port_out_bytes_total": []}
    for name, d in found.items():
        out["jpp_device_up"].append(label(device=name) + f" {1 if d else 0}")
        if not d:
            continue
        for key, m in (("up", "jpp_device_uptime_seconds"), ("cpu", "jpp_device_cpu_percent")):
            if d[key] is not None:
                out[m].append(label(device=name) + f" {d[key]:g}")
        for port, (on, a, b, _) in d["ports"].items():
            out["jpp_port_up"].append(label(device=name, port=port) + f" {int(on)}")
            for m, v in (("jpp_port_in_bytes_total", a), ("jpp_port_out_bytes_total", b)):
                if v.isdigit():
                    out[m].append(label(device=name, port=port) + f" {v}")
    return "".join(f"# TYPE {m} {'counter' if m.endswith('total') else 'gauge'}\n" + "".join(f"{m}{r}\n" for r in rows) for m, rows in out.items() if rows)


def background(argv):
    """j++ --snmp, once a minute."""
    rows = devices()
    if rows:
        text = text_of({n: ask_device(d) for n, d in rows.items()})
        with open(f"{TEXT}/jpp-snmp.tmp", "w") as f:
            f.write(text)
        os.chmod(f"{TEXT}/jpp-snmp.tmp", 0o644)
        os.replace(f"{TEXT}/jpp-snmp.tmp", f"{TEXT}/jpp-snmp.prom")
    return 0


@action("monitored.device")
@guided("Watch a router, switch or other device", "Name", "Address", "How it asks who we are", "Its password")
def add_device(ui, w, target=None, **said):
    if not ready(ui):
        return
    rows = devices(ui)
    name = w.ask("Name", "A name for it, like switch-office:", check=lambda t: is_name(t) or (f"{t} is watched already." if t in rows or t in targets(SERVERS) else None))
    host = w.ask("Address", "Its address in the network:", given=said.get("ip") or target, check=is_host)
    how = w.pick("How it asks who we are", [("2c", "A community, one password for reading (SNMP 2c, the usual one)"), ("3", "Login name and password (SNMP 3, encrypted)")])
    if how == "3":
        user = w.ask("Login name", "The SNMP user on the device:")
        d = {"host": host, "user": user, "word": w.ask("Its password", "Its password (for SHA and AES):", secret=True, check=lambda t: None if len(t) >= 8 else "SNMP 3 passwords have at least 8 characters.")}
    else:
        d = {"host": host, "word": w.ask("Its password", "The community for reading. Often it is: public", secret=True)}
    if not need(ui, "snmp", "This program asks routers and switches over SNMP.", "snmpbulkwalk"):
        return
    ui.say(f"Asking {host}...")
    got = ask_device(d)
    ui.say("")
    if not got:
        ui.say(f"{host} doesn't answer. Is SNMP turned on in its settings, for this server? And is the password right?", bad=True)
        return
    unit = "/etc/systemd/system/jpp-snmp"
    plan = [Put(DEVICES, json.dumps({**rows, name: d}, indent=1) + "\n", "600", secret=True)]
    if not os.path.exists(unit + ".timer"):
        plan += [Put(unit + ".service", SERVICE, "644"), Put(unit + ".timer", TIMER, "644"), Run("systemctl daemon-reload", undo="systemctl daemon-reload")]
    plan += [Run("systemctl enable -q --now jpp-snmp.timer", undo=None if rows else "systemctl disable -q --now jpp-snmp.timer"), Run("systemctl start jpp-snmp.service")]
    ports = len(got["ports"])
    carry_out(ui, f"Watch {name} at {host}?", plan, f"{name} is asked once a minute from now on. To see it: traffic of a device",
              [f"It says: {got['name'] or 'no name'}, {got['text'][:90]}", f"It has {system.many(ports, 'port')}, {sum(1 for p in got['ports'].values() if p[0])} of them in use."])


@action("monitored.ports")
@guided("Traffic of a device", "Which device", "How long back")
def ports(ui, w, target=None, **said):
    if not ready(ui):
        return
    rows = devices(ui)
    name = w.pick("Which device", [(n, f"{n}   {d['host']}") for n, d in rows.items()], given=target, empty="No device is watched yet. Type: watch a router or switch")
    span = pick_span(w, words_of(ui))
    who, back = one(name).replace("name=", "device="), window(span, 80)
    most = values(f"topk(4, avg_over_time((rate(jpp_port_in_bytes_total{{{who}}}[5m]) + rate(jpp_port_out_bytes_total{{{who}}}[5m]))[{min(span, 7 * 86400)}s:10m]))", "port") or values(f"topk(4, jpp_port_up{{{who}}})", "port")
    asked = [("Processor", "%", f"jpp_device_cpu_percent{{{who}}}", None)]
    for port in sorted(most, key=most.get, reverse=True):
        at = one(port).replace("name=", "port=")
        asked += [(f"{port}, in", "bit", f"8 * rate(jpp_port_in_bytes_total{{{who},{at}}}[{back}])", None), (f"{port}, out", "bit", f"8 * rate(jpp_port_out_bytes_total{{{who},{at}}}[{back}])", None)]
    graphs(ui, f"{name}: {next(t for _, t, s in SPANS if s == span).lower()}", asked, span)


# ---------- for the alerts (watch.py) ----------

def troubles(rules):
    """What is wrong with the others: {key: (words, how often in a row before it counts)}"""
    if not there():
        return {}
    bad = {}
    for n in values('up{job="servers"} == 0'):
        bad[f"watched {n}"] = (f"The server {n} doesn't answer.", 1)
    for n in values("probe_success == 0"):
        bad[f"watched {n}"] = (f"The website {n} doesn't answer.", 1)
    for n in values("jpp_device_up == 0", "device"):
        bad[f"watched {n}"] = (f"{n} doesn't answer.", 1)
    for key, text in firing():
        bad[f"rule {key}"] = (text, 1)
    if rules.get("disk"):
        for n, full in values(f"max by (name) (100 * (1 - node_filesystem_avail_bytes{{{DISKS}}} / node_filesystem_size_bytes{{{DISKS}}})) >= {int(rules['disk'])}").items():
            if n != here():
                bad[f"farfull {n}"] = (f"A disk of {n} is {full:.0f}% full.", 1)
    return bad


# ---------- own alert rules ----------

RULES = HOME + "/rules.yml"
# what to look at: (words, formula, the sign in front of the number, above or below, usual number)
LOOKS = {
    "memory": ("Free memory in %", "100 * node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes", "%", "<", "10"),
    "cpu": ("How busy the processor is, in %", '100 * (1 - avg by (name) (rate(node_cpu_seconds_total{mode="idle"}[5m])))', "%", ">", "90"),
    "load": ("Programs that wait for the processor (load per core)", "node_load5 / on (name) group_left () count by (name) (node_cpu_seconds_total{mode=\"idle\"})", "", ">", "2"),
    "disk": ("Free room on a disk in %", f"100 * min by (name, mountpoint) (node_filesystem_avail_bytes{{{DISKS}}} / node_filesystem_size_bytes{{{DISKS}}})", "%", "<", "15"),
    "io": ("How busy a disk is, in %", "100 * max by (name) (rate(node_disk_io_time_seconds_total[5m]))", "%", ">", "90"),
    "in": ("What comes in over the network, in MB per second", f"sum by (name) (rate(node_network_receive_bytes_total{{{CARDS}}}[5m])) / 1e6", " MB/s", ">", "100"),
    "out": ("What goes out over the network, in MB per second", f"sum by (name) (rate(node_network_transmit_bytes_total{{{CARDS}}}[5m])) / 1e6", " MB/s", ">", "100"),
    "slow": ("How long a website takes to answer, in seconds", "probe_duration_seconds", " seconds", ">", "3"),
    "cert": ("Days until the certificate of a website runs out", "(probe_ssl_earliest_cert_expiry - time()) / 86400", " days", "<", "14"),
}


def own_rules(ui=None):
    """[{name, expr, for, words}]"""
    try:
        with open(RULES) as f:
            text = f.read()
        return [{"name": r["alert"], "expr": r["expr"], "for": r.get("for", "0m"), "words": r.get("annotations", {}).get("words", "")} for g in json.loads(text[text.index("{"):])["groups"] for r in g["rules"]]
    except (OSError, ValueError, KeyError):
        return []


@system.aside
def firing():
    """[(name of the rule and what it is about, words)] of everything Prometheus warns about now, also by rules of somebody else."""
    try:
        with urllib.request.urlopen(f"{URL}/api/v1/alerts", timeout=15) as r:
            alerts = json.load(r)["data"]["alerts"]
    except (OSError, ValueError, KeyError):
        return []
    out = []
    for a in alerts:
        if a.get("state") != "firing":
            continue
        who = a["labels"].get("name") or a["labels"].get("instance", "")
        where = a["labels"].get("mountpoint", "")
        notes = a.get("annotations", {})
        text = notes.get("words") or notes.get("summary") or notes.get("description") or a["labels"]["alertname"]
        out.append((" ".join(x for x in (a["labels"]["alertname"], who, where) if x), text[:300].rstrip(".") + "."))
    return out


def rules_text(rows):
    return "# Written by j++. To change it: j++, Alerts, Own alert rules\n" + json.dumps({"groups": [{"name": "jpp", "rules": [{"alert": r["name"], "expr": r["expr"], "for": r["for"], "annotations": {"words": r["words"]}} for r in rows]}]}, indent=1) + "\n"


def keep_rules(ui, rows, title, done, lines=()):
    again = "systemctl reload prometheus"
    conf = read(ui, CONF) or ""
    plan = [Put(RULES, rules_text(rows), "644")]
    if "rule_files" not in conf:                            # the monitoring was set up by an older j++
        plan.append(Put(CONF, re.sub(r"(?m)^scrape_configs:", f"rule_files: [{RULES}]\n\nscrape_configs:", conf, count=1), "644"))
    plan += [Run(f"promtool check rules {RULES}"), Run(again, undo=again)]
    return carry_out(ui, title, plan, done, lines)


@system.aside
def wrong_formula(text):
    """None when Prometheus understands it, else its words."""
    try:
        with urllib.request.urlopen(f"{URL}/api/v1/query?" + urllib.parse.urlencode({"query": text}), timeout=15) as r:
            return None if json.load(r)["data"]["resultType"] == "vector" else "This formula gives no list of numbers."
    except urllib.error.HTTPError as e:
        try:
            return "Prometheus says: " + json.load(e)["error"][:200]
        except (ValueError, KeyError):
            return f"Prometheus answers with error {e.code}."
    except (OSError, ValueError, KeyError):
        return "Prometheus doesn't answer."


@action("rule.list")
def show_rules(ui, target=None):
    if not ready(ui):
        return
    now = {k.split(" ")[0] for k, _ in firing()}
    rows = own_rules()
    ui.page("Own alert rules", table([(r["name"], "WARNS NOW" if r["name"] in now else "quiet", re.sub(r" of \{\{.*", "", r["words"]), f"for {r['for'][:-1]} minutes", r["expr"][-30:] if r["expr"].split()[-2:-1] in (["<"], [">"]) else "") for r in rows], ["Rule", "", "Looks at", "", ""], of=[Thing("alertrule", r["name"]) for r in rows])
            or "No rule of your own yet. Type: add an alert rule")


@action("rule.add")
@guided("Own alert rule", "What to look at", "Formula", "Above or below", "Number", "For how long", "Name")
def rule_add(ui, w, target=None, **said):
    if not ready(ui):
        return
    key = w.pick("What to look at", [(k, v[0]) for k, v in LOOKS.items()] + [("own", "Something else: a formula for Prometheus (PromQL)")])
    words, expr, unit, side, usual = LOOKS.get(key, ("", "", "", ">", ""))
    if key == "own":
        expr = w.ask("Formula", "The formula, without the comparison. Like rate(node_disk_read_bytes_total[5m])", check=wrong_formula)
        words = expr
    side = w.pick("Above or below", [(">", "Warn when it is above a number"), ("<", "Warn when it is below a number")], given=side if key != "own" else None)
    number = w.ask("Number", f"{words}: warn when it is {'above' if side == '>' else 'below'}", usual, check=lambda t: None if re.fullmatch(r"-?\d+(\.\d+)?", t) else "A number, please.")
    long = w.ask("For how long", "For how many minutes must it be like that?", "5", check=is_number(0, 1440))
    rows = own_rules()
    have = [r["name"] for r in rows]
    name = w.ask("Name", "Name for the rule:", next(n for n in ([key] if key != "own" else []) + [f"{key}{i}" for i in range(2, 99)] if n not in have), check=lambda t: (None if re.fullmatch(r"[A-Za-z_][\w-]{0,40}", t) else "Letters, digits, - and _ please.") or ("There is a rule with that name already." if t in have else None))
    text = f"{re.sub(r', in .*| in %| in MB per second| in seconds', '', words)} of {{{{ or $labels.name $labels.instance }}}} {{{{ $labels.mountpoint }}}}: {{{{ $value | printf \"%.1f\" }}}}{unit}"
    if keep_rules(ui, [*rows, {"name": name, "expr": f"{expr} {side} {number}", "for": f"{long}m", "words": text}], f"Warn when {words[0].lower() + words[1:]} is {'above' if side == '>' else 'below'} {number}?", f"The rule {name} is on. It counts for everything that is watched"):
        from . import watch
        if not watch.settings():
            ui.say("The rule is on. Nobody gets a message yet: type: warn me when something is wrong")


@action("rule.remove")
@guided("Remove an own alert rule", "Which one")
def rule_remove(ui, w, target=None, **said):
    if not ready(ui):
        return
    rows = own_rules()
    name = w.pick("Which one", list(zip([r["name"] for r in rows], lines_of([(r["name"], r["expr"][-60:]) for r in rows]))), given=said.get("name") or target, empty="There is no rule of your own.")
    keep_rules(ui, [r for r in rows if r["name"] != name], f"Remove the rule {name}?", f"The rule {name} is gone")


# ---------- Grafana ----------

def dashboard():
    """One page for Grafana with the graphs that j++ draws too."""
    who = 'name=~"$name"'
    rows = [("Processor", "percent", f'100 * (1 - avg by (name) (rate(node_cpu_seconds_total{{mode="idle",{who}}}[$__rate_interval])))'),
            ("Memory", "percent", f"100 * (1 - node_memory_MemAvailable_bytes{{{who}}} / node_memory_MemTotal_bytes{{{who}}})"),
            ("Fullest disk", "percent", f"max by (name) (100 * (1 - node_filesystem_avail_bytes{{{who},{DISKS}}} / node_filesystem_size_bytes{{{who},{DISKS}}}))"),
            ("Network, in", "bps", f"8 * sum by (name) (rate(node_network_receive_bytes_total{{{who},{CARDS}}}[$__rate_interval]))"),
            ("Network, out", "bps", f"8 * sum by (name) (rate(node_network_transmit_bytes_total{{{who},{CARDS}}}[$__rate_interval]))"),
            ("Websites: time until they answer", "s", "probe_duration_seconds"), ("Websites: could be reached", "percentunit", "probe_success"), ("Devices: traffic of all ports", "bps", "8 * sum by (device) (rate(jpp_port_in_bytes_total[$__rate_interval]))")]
    panels = [{"id": n + 1, "type": "timeseries", "title": t, "datasource": {"type": "prometheus", "uid": "jpp"}, "gridPos": {"h": 8, "w": 12, "x": 12 * (n % 2), "y": 8 * (n // 2)},
               "fieldConfig": {"defaults": {"unit": u, "min": 0, **({"max": 100} if u == "percent" else {})}, "overrides": []}, "targets": [{"expr": e, "refId": "A", "legendFormat": "{{name}}{{device}}"}]} for n, (t, u, e) in enumerate(rows)]
    return {"uid": "jpp-servers", "title": "Servers", "tags": ["jpp"], "timezone": "browser", "refresh": "1m", "schemaVersion": 39, "time": {"from": "now-24h", "to": "now"}, "panels": panels,
            "templating": {"list": [{"name": "name", "label": "Server", "type": "query", "datasource": {"type": "prometheus", "uid": "jpp"}, "query": "label_values(node_uname_info, name)", "refresh": 2, "includeAll": True, "multi": True, "current": {"text": "All", "value": "$__all"}}]}}


@action("graph.grafana")
@guided("Graphs in the browser", "Password")
def grafana(ui, w, target=None, **said):
    if not ready(ui):
        return
    if os.path.exists(GRAFANA):
        ui.say(f"Grafana is here already: http://{host_ip(ui)}:3000. The login name is admin.")
        return
    word, made = w.password("Password", who="admin")
    from . import containers
    if not containers.docker_here(ui, "Grafana runs as an app in Docker."):
        return
    source = json.dumps({"apiVersion": 1, "datasources": [{"name": "Prometheus", "type": "prometheus", "uid": "jpp", "access": "proxy", "url": URL, "isDefault": True}]}, indent=1) + "\n"
    boards = json.dumps({"apiVersion": 1, "providers": [{"name": "jpp", "type": "file", "options": {"path": "/etc/grafana/provisioning/jpp"}}]}, indent=1) + "\n"
    run = f"docker run -d --name grafana --restart unless-stopped --network host --env-file {GRAFANA}/env -v grafana-data:/var/lib/grafana -v {GRAFANA}/provisioning:/etc/grafana/provisioning:ro grafana/grafana-oss"
    base = f"{GRAFANA}/provisioning"
    plan = [Run(f"install -d -m 755 {base}/datasources {base}/dashboards {base}/jpp", undo=f"rm -rf {GRAFANA}"), Put(f"{GRAFANA}/env", f"GF_SECURITY_ADMIN_PASSWORD={word}\nGF_ANALYTICS_REPORTING_ENABLED=false\nGF_ANALYTICS_CHECK_FOR_UPDATES=false\nGF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH=/etc/grafana/provisioning/jpp/servers.json\n", "600", secret=True),
            Put(f"{base}/datasources/jpp.yaml", source, "644"), Put(f"{base}/dashboards/jpp.yaml", boards, "644"), Put(f"{base}/jpp/servers.json", json.dumps(dashboard(), indent=1) + "\n", "644"),
            Run("docker pull grafana/grafana-oss", timeout=1800), Run(run, undo="docker rm -f grafana"), *router.allow(ui, "allow 3000/tcp")]
    if carry_out(ui, "Show the graphs in the browser with Grafana?", plan, f"Open http://{host_ip(ui)}:3000 in a browser. Login name: admin",
                 ["Grafana runs as a Docker app. It takes about 200 MB of memory.", "For https and a nice name, type afterwards: send a site to an app (its port is 3000)"]) and made:
        ui.page("Grafana", f"http://{host_ip(ui)}:3000\n\nLogin name  admin\nPassword    {word}\n\nThe password is shown only now.")


@action("graph.nografana")
def no_grafana(ui, target=None):
    if not os.path.exists(GRAFANA):
        ui.say("Grafana isn't here.")
        return
    carry_out(ui, "Remove Grafana?", [Run("docker rm -f grafana", fine=True), Run("docker volume rm grafana-data", fine=True), Run(f"rm -rf {q(GRAFANA)}"), *router.close(ui, "allow 3000/tcp")], "Grafana is gone. The numbers are still measured, and j++ still draws them.",
              ["Dashboards that you made yourself are deleted. This can't be undone."], level=2, name="grafana")
