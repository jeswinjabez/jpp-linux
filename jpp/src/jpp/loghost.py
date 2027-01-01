"""One place for the logs of all servers. rsyslog takes them over the network, and each sender gets a file of its own
in /var/log/servers. Only senders in the list may send.

The lines go through the network without encryption, so they should stay in the own network or in a VPN.
"""
import re
import time

from . import router, servers, system
from .steps import Put, Run, action, carry_out, guided, is_host, is_number, lines_of, look, need, read, table
from .things import Thing

CONF, OUT, ROOM, ROTATE = "/etc/rsyslog.d/30-jpp-receive.conf", "/etc/rsyslog.d/60-jpp-send.conf", "/var/log/servers", "/etc/logrotate.d/jpp-servers"
PORT = 514


def senders(ui):
    """{address: name} of those who may send."""
    return dict(re.findall(r"(?m)^#: (\S+) (\S+)$", read(ui, CONF) or ""))


def here(ui):
    return read(ui, CONF) is not None


def text(who):
    allowed = ", ".join(f"[{a}]" if ":" in a else a for a in ["127.0.0.1", *who])
    return ("# Written by j++: takes the logs of other servers. To change it: j++, Monitoring.\n" + "".join(f"#: {a} {n}\n" for a, n in who.items()) +
            f'$AllowedSender TCP, {allowed}\n$AllowedSender UDP, {allowed}\nmodule(load="imtcp")\nmodule(load="imudp")\n'
            f'template(name="JppFar" type="string" string="{ROOM}/%HOSTNAME:::secpath-replace%.log")\n'
            'ruleset(name="jppfar") {\n  action(type="omfile" dynaFile="JppFar" template="RSYSLOG_FileFormat" fileOwner="root" fileGroup="adm" fileCreateMode="0640" dirOwner="root" dirGroup="adm" dirCreateMode="0750")\n}\n'
            f'input(type="imtcp" port="{PORT}" ruleset="jppfar")\ninput(type="imudp" port="{PORT}" ruleset="jppfar")\n')


def doors(who):
    return [f"allow from {a} to any port {PORT}" for a in who]


def store(ui, who):
    """Steps that let exactly these senders in."""
    again = "systemctl restart rsyslog"
    return [Put(CONF, text(who), "644"), Run("rsyslogd -N1", explain=lambda out: next((ln for ln in out.splitlines() if "error" in ln), None)), Run(again, undo=again), *router.allow(ui, *doors(who))]


def rotation(days):
    return f"{ROOM}/*.log {{\n    daily\n    rotate {days}\n    missingok\n    notifempty\n    compress\n    delaycompress\n    sharedscripts\n    postrotate\n        /usr/lib/rsyslog/rsyslog-rotate\n    endscript\n}}\n"


def days_now(ui):
    m = re.search(r"rotate (\d+)", read(ui, ROTATE) or "")
    return m.group(1) if m else "30"


def ready(ui):
    if here(ui):
        return True
    ui.say("This server doesn't collect logs yet. Type: collect the logs of other servers", bad=True)
    return False


@action("loghost.setup")
@guided("Collect the logs of other servers", "How many days")
def setup(ui, w, target=None, **said):
    if here(ui):
        ui.say("This server collects logs already. Next: send the logs of a server here")
        return
    days = w.ask("How many days", "How many days shall the logs be kept?", "30", check=is_number(1, 3650))
    if not need(ui, "rsyslog", "rsyslog takes logs over the network and writes them into files."):
        return
    carry_out(ui, "Collect the logs of other servers here?", [Run(f"install -d -o root -g adm -m 750 {ROOM}"), Put(ROTATE, rotation(days), "644"), *store(ui, {})],
              "This server can take logs now. Next: send the logs of a server here", [f"They come in at port {PORT} and go to {ROOM}, one file for each server.", "Only servers and devices that you add may send. So nobody can send yet.",
                                                                                     "The lines aren't encrypted on their way. Use it in your own network or through a VPN."])


SEND = """# Written by j++: sends a copy of all log lines to another server. They wait here while it can't be reached.
*.* action(type="omfwd" target="{host}" port="{port}" protocol="tcp" template="RSYSLOG_SyslogProtocol23Format"
           queue.type="LinkedList" queue.filename="jpp-send" queue.maxDiskSpace="200m" queue.saveOnShutdown="on" action.resumeRetryCount="-1")
"""


@action("loghost.send")
@guided("Send the logs of a server here", "Which servers")
def send(ui, w, target=None, **said):
    if not ready(ui):
        return
    chosen = [s for s in servers.pick(ui, w, said.get("server") or target) if s["host"]]
    names = ", ".join(s["name"] for s in chosen)
    if not ui.confirm(f"Send the logs of {names} here?", ["rsyslog there sends a copy of each log line to this server. The logs there stay as they are."], 1):
        return
    ways = {}
    for s in chosen:
        code, out = servers.on(s, 'echo "$SSH_CONNECTION"', False, 25)
        p = out.split()
        if code == 0 and len(p) >= 4:
            ways[s["name"]] = (p[0], p[2])                          # how that server sees this one, and its own address
    fine = [s for s in chosen if s["name"] in ways]
    if fine:
        who = senders(ui)
        who.update({ways[s["name"]][1]: s["name"] for s in fine})
        if not carry_out(ui, "Let them in", store(ui, who), "", ask=False, log=f"Take the logs of {names}"):
            return
    results = [(s, 1, servers.on(s, "true", False, 20)[1] or "it can't be reached") for s in chosen if s not in fine]
    for me in sorted({ways[s["name"]][0] for s in fine}):
        script = ("command -v rsyslogd >/dev/null || { export DEBIAN_FRONTEND=noninteractive; apt-get update -q; apt-get -o DPkg::Lock::Timeout=600 install -yq rsyslog; }\n"
                  f"cat > {OUT} <<'END'\n{SEND.format(host=me, port=PORT)}END\nrsyslogd -N1 >/dev/null 2>&1 || {{ rm -f {OUT}; echo 'rsyslog does not like the new settings'; exit 1; }}\n"
                  "systemctl restart rsyslog && logger -t jpp 'This server sends its logs to another one now' && echo its logs come here now")
        results += servers.everywhere(ui, "Send the logs here", [s for s in fine if ways[s["name"]][0] == me], script, True, 600, f"write {OUT}; systemctl restart rsyslog", ask=False, show=False)
    if all(code == 0 for _, code, _ in results):
        ui.say(f"{names}: the logs come here from now on. To see them: show the logs of a server")
    else:
        servers.outcome(ui, "Send the logs here", results)


@action("loghost.device")
@guided("Take the logs of a device", "Name", "Its address")
def device(ui, w, target=None, **said):
    if not ready(ui):
        return
    who = senders(ui)
    name = w.ask("Name", "A name for the router, switch or other device:", check=lambda t: None if re.fullmatch(r"[\w.-]+", t) else "Letters, digits, dots and - please.")
    ip = w.ask("Its address", "Its address, like 192.168.1.1:", given=said.get("ip"), check=lambda t: is_host(t) or (None if re.fullmatch(r"[\da-fA-F.:]+", t) else "The address in numbers, please.") or (f"{t} may send already." if t in who else None))
    from .monitor import host_ip
    carry_out(ui, f"Take the logs of {name} ({ip})?", store(ui, {**who, ip: name}), f"{name} may send now. In its settings, enter the syslog server {host_ip(ui)}, port {PORT}.", ["You turn it on in the settings of the device itself. It is often called syslog or remote log."])


@action("loghost.me")
@guided("Send the logs of this server to another one", "To which address")
def me(ui, w, target=None, **said):
    now = re.search(r'target="([^"]+)" port="(\d+)"', read(ui, OUT) or "")
    again = "systemctl restart rsyslog"
    if now:
        if re.search(r"\b(stop|off|don't)\b", getattr(ui, "typed", "").lower()) or w.pick("Now", [("stop", f"Stop sending them to {now.group(1)}"), ("new", "Send them somewhere else")]) == "stop":
            carry_out(ui, f"Stop sending the logs to {now.group(1)}?", [Run(f"mv {OUT} {OUT}.off", undo=f"mv {OUT}.off {OUT}"), Run(again, undo=again)], "The logs stay on this server only.")
            return
    host = w.ask("To which address", "Which server collects the logs? Its name or address:", check=is_host, given=said.get("ip") or said.get("host"))
    port = w.ask("Port", "At which port?", str(PORT), check=is_number(1, 65535))
    if not need(ui, "rsyslog", "rsyslog sends the log lines on."):
        return
    carry_out(ui, f"Send a copy of all logs to {host}?", [Put(OUT, SEND.format(host=host, port=port), "644"), Run("rsyslogd -N1", explain=lambda out: next((ln for ln in out.splitlines() if "error" in ln), None)), Run(again, undo=again)],
              f"The logs go to {host} too.", [f"{host} must let this server in. If j++ runs there, type there: take the logs of a device", "While it can't be reached, up to 200 MB of lines wait here."])


def files(ui):
    """{sender: its file}. Only admins may look into the folder."""
    ok, out = look(ui, "find", ROOM, "-maxdepth", "1", "-name", "*.log", "-printf", "%f %T@ %s\\n", root=True)
    return {ln.split()[0][:-4]: (float(ln.split()[1]), int(ln.split()[2])) for ln in out.splitlines() if len(ln.split()) == 3} if ok else {}


@action("loghost.list")
def show_all(ui, target=None):
    if not ready(ui):
        return
    who, found = senders(ui), files(ui)
    rows = [(n, time.strftime("%d %b, %H:%M", time.localtime(t)), system.gigabytes(size)) for n, (t, size) in sorted(found.items())]
    silent = [f"{n} ({a})" for a, n in who.items() if not any(n in (f, f.split(".")[0]) or a == f for f in found)]
    ui.page("Logs of other servers", (table(rows, ["From", "Last line", "Size of today"], of="farlog") or "No line came in yet.") + (f"\n\nMay send, but no file has that name: {', '.join(silent)}" if silent else "") +
            f"\n\nKept for {days_now(ui)} days in {ROOM}.")


@action("loghost.show")
@guided("The logs of another server", "Which one")
def show(ui, w, target=None, **said):
    if not ready(ui):
        return
    found = files(ui)
    given = said.get("server") or target
    name = w.pick("Which one", [(n, n) for n in sorted(found)], given=given if given in found else None, empty="No line came in yet. Type: send the logs of a server here")
    ok, out = look(ui, "tail", "-n", "600", f"{ROOM}/{name}.log", root=True, timeout=30)
    ui.page(f"Logs of {name}", "\n".join(short(ln) for ln in reversed(out.splitlines())) or "It is empty.")


def short(line):
    """A line without the parts that are the same everywhere."""
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d:\d\d:\d\d)\S* (\S+) (.*)", line)
    return f"{m.group(3)}.{m.group(2)}. {m.group(4)}  {m.group(6)}" if m else line


@action("loghost.search")
@guided("Search in all logs", "Word", "How far back")
def search(ui, w, target=None, **said):
    if not ready(ui):
        return
    word = w.ask("Word", "Which word or name?", given=said.get("text") or target)
    back = w.pick("How far back", [("1", "Today and yesterday"), ("8", "The last week"), ("4000", "Everything that is kept")])
    ui.say("Searching...")
    ok, out = look(ui, "find", ROOM, "-maxdepth", "1", "-name", "*.log*", "-mtime", f"-{back}", "-exec", "zgrep", "-iF", "-H", "-m", "300", "--", word, "{}", "+", root=True, timeout=120)
    ui.say("")
    rows = []
    for ln in out.splitlines():
        m = re.match(rf"{ROOM}/(.+?)\.log[^:]*:(.*)", ln)
        if m:
            rows.append((m.group(2)[:19], m.group(1), short(m.group(2))))
    rows = sorted(rows, reverse=True)[:1000]
    ui.page(f"Lines with {word}", table([(n, t) for _, n, t in rows], of=lambda r: Thing("farlog", r[0])) or f"No line has {word} in it.")


@action("loghost.keep")
@guided("How long the logs of others are kept", "How many days")
def keep(ui, w, target=None, **said):
    if not ready(ui):
        return
    now = days_now(ui)
    days = w.ask("How many days", f"How many days? Now: {now}.", given=said.get("n"), check=is_number(1, 3650))
    carry_out(ui, f"Keep them for {days} days?", [Put(ROTATE, rotation(days), "644")], f"The logs of other servers are kept for {days} days.", ["Older ones are deleted tonight."] if int(days) < int(now) else [])


@action("loghost.stop")
@guided("Take no logs from a server any more", "Which one")
def stop(ui, w, target=None, **said):
    if not ready(ui):
        return
    who = senders(ui)
    given = said.get("server") or target
    ip = w.pick("Which one", list(zip(who, lines_of([(n, a) for a, n in who.items()]))), given=next((a for a, n in who.items() if n == given), None), empty="Nobody may send logs here yet.")
    name = who.pop(ip)
    s = next((s for s in servers.load() if s["name"] == name), None)
    if carry_out(ui, f"Take no logs from {name} any more?", store(ui, who) + router.close(ui, *doors([ip])), f"{name} can't send logs here any more.", ["The lines from before stay."] + ([f"{name} stops sending too."] if s else ["Turn it off in the settings of the device too."])) and s:
        servers.everywhere(ui, "Stop sending", [s], f"rm -f {OUT}; systemctl restart rsyslog", True, 60, f"rm {OUT}; systemctl restart rsyslog", ask=False, show=False)


@action("loghost.off")
@guided("Stop collecting logs", "The logs from before")
def off(ui, w, target=None, **said):
    if not ready(ui):
        return
    who = senders(ui)
    keep_ = w.pick("The logs from before", [(True, f"Keep them in {ROOM}"), (False, "Delete them for good")])
    again = "systemctl restart rsyslog"
    plan = [Run(f"mv {CONF} {CONF}.off", undo=f"mv {CONF}.off {CONF}"), Run(again, undo=again), *router.close(ui, *doors(who))] + ([] if keep_ else [Run(f"rm -rf {ROOM}")])
    far = [n for n in who.values() if any(s["name"] == n for s in servers.load())]
    carry_out(ui, "Stop collecting logs?", plan, "This server doesn't take logs of others any more.", ([f"{', '.join(far)} still try to send. To stop that too, take them off one by one first."] if far else []) + ([] if keep_ else ["The collected logs are deleted. This can't be undone."]),
              level=1 if keep_ else 2, name="logs", undoable=keep_)
