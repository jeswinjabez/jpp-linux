"""Alerts: every five minutes systemd starts "j++ --watch". It looks at the server, writes down how
busy it was, and sends one message when something goes wrong and one when it is fine again."""
import errno
import fcntl
import glob
import http.client
import json
import os
import re
import socket
import ssl
import subprocess
import time
import urllib.error
import urllib.request

from . import daytime, history, system
from .steps import ACTIONS, SELF, Put, Run, Stop, action, carry_out, guided, is_email, is_number, is_url, lines_of, look, menu, table
from .theme import S
from .things import Thing

FILE = "/etc/jpp/watch.json"                    # an address in it can be a secret, so only admins may read it
DIR = "/var/lib/jpp/watch"
STATE, DAY, PAST, PAUSE = f"{DIR}/state.json", f"{DIR}/samples.jsonl", f"{DIR}/alerts.jsonl", f"{DIR}/pause"
EVERY = 5
RULES = {"disk": 90, "memory": 95, "cpu": 95, "services": True, "backups": True, "certificates": 14, "logins": 0, "websites": [], "restart": False, "dbconnections": 90, "dbquery": 0, "dbcopy": 300}
UNITS = "/etc/systemd/system"
CHATS = {"slack": "Slack or Mattermost", "teams": "Microsoft Teams", "discord": "Discord", "telegram": "Telegram", "ntfy": "ntfy", "json": "Another web address   (gets JSON)"}


# ---------- the part that runs by itself ----------

def settings():
    try:
        with open(FILE) as f:
            data = json.loads(system.saw(FILE, f.read()))
    except (OSError, ValueError):
        return None
    return dict(data, rules=dict(RULES, **data.get("rules", {})))


def paused():
    """Until when alerts are quiet, or 0."""
    try:
        with open(PAUSE) as f:
            until = float(f.read())
        return until if until > time.time() else 0
    except (OSError, ValueError):
        return 0


def website(url):
    """None when a website answers well, else what is wrong."""
    for attempt in range(2):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "jpp-watch"}), timeout=15):
                return None
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):                  # it works, but wants a login
                return None
            why = f"answers with error {e.code}"
        except ssl.SSLError as e:
            why = f"has a problem with its certificate ({getattr(e, 'reason', e)})"
        except http.client.HTTPException:
            why = "doesn't answer like a website"
        except (OSError, ValueError) as e:
            why = "doesn't answer" if not isinstance(getattr(e, "reason", None), ssl.SSLError) else "has a problem with its certificate"
        if attempt == 0:
            time.sleep(5)
    return why


def look_around(rules, numbers):
    """{key: (what is wrong, how often in a row before it counts)}"""
    from . import backup, websites
    from .upkeep import filesystems
    bad = {}
    for _, kind, size, _, free, percent, folder in filesystems():
        if rules["disk"] and percent >= rules["disk"] and kind != "overlay" or folder == "/" and rules["disk"] and percent >= rules["disk"]:
            bad[f"disk {folder}"] = (f"The disk {folder} is {percent}% full. {system.gigabytes(free)} are free.", 1)
    if rules["memory"] and (numbers["memory"] or 0) >= rules["memory"]:
        bad["memory"] = (f"The memory is {numbers['memory']}% full.", 2)
    if rules["cpu"] and (numbers["cpu"] or 0) >= rules["cpu"]:
        bad["cpu"] = (f"The processor is {numbers['cpu']}% busy, for more than {3 * EVERY} minutes.", 3)
    if rules["services"]:
        for name in system.failed_services():
            if name.startswith("jpp-backup-"):
                continue                                          # has a message of its own
            bad[f"service {name}"] = (f"The job {name[8:]} failed." if name.startswith("jpp-job-") else f"{name} stopped with an error.", 1)
        for name in watched_services():
            if system.is_active(name) in ("inactive", "failed") and f"service {name}" not in bad:
                bad[f"service {name}"] = (f"{name} isn't running.", 1)
    if rules["backups"]:
        for s in backup.sets():
            st = backup.status(s["name"])
            if st and not st["ok"]:
                bad[f"backup {s['name']}"] = (f"The backup {s['name']} didn't work: {st['message'][:300]}", 1)
    if rules["certificates"]:
        for path, sites in websites.used_certificates(None).items():
            try:
                with open(path) as f:
                    left = websites.read_certificate(f.read())[0]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if left <= rules["certificates"]:
                bad[f"certificate {path}"] = (f"The certificate of {' and '.join(sites) or path} {'ran out' if left < 0 else f'runs out in {left} days'}.", 1)
    if rules["logins"]:
        out = subprocess.run(["journalctl", "-q", "--no-pager", "-o", "cat", "--since=-1hour", "-t", "sshd", "-t", "sshd-session", "-g", "Failed password"], capture_output=True, text=True).stdout
        n = len(out.splitlines())
        if n >= rules["logins"]:
            bad["logins"] = (f"{system.many(n, 'wrong password')} in the last hour.", 1)
    for url in rules["websites"]:
        why = website(url)
        if why:
            bad[f"website {url}"] = (f"{url} {why}.", 1)
    from . import dblook, monitor, power
    bad.update(dblook.troubles(rules))
    bad.update(monitor.troubles(rules))
    bad.update(power.troubles())
    if rules["restart"] and os.path.exists("/run/reboot-required"):
        bad["restart"] = ("The server must restart to finish an update.", 1)
    return bad


def watched_services():
    """Services that should always run: enabled, and important enough to know."""
    known = ("nginx", "apache2", "mariadb", "mysql", "postgresql", "redis-server", "docker", "ssh", "php*-fpm", "smbd", "nfs-server", "fail2ban", "cron")
    found = []
    for name in known:
        names = [os.path.basename(p)[:-8] for p in glob.glob(f"/usr/lib/systemd/system/{name}.service") + glob.glob(f"/lib/systemd/system/{name}.service")] if "*" in name else [name]
        found += [n for n in dict.fromkeys(names) if system.is_enabled(n) == "enabled"]
    for p in glob.glob(f"{UNITS}/*.service"):
        name = os.path.basename(p)[:-8]
        if not os.path.islink(p) and not name.startswith("jpp-") and system.is_enabled(name) == "enabled" and system.show_unit(name, "Type").get("Type") != "oneshot":
            found.append(name)
    return [n for n in found if n != "ssh" or system.is_active("ssh.socket") != "active"]


def _cpu_so_far():
    with open("/proc/stat") as f:
        n = [int(x) for x in f.readline().split()[1:9]]
    return n[3] + n[4], sum(n)


def cpu_percent(seconds=3):
    """How busy the processor is, over a few seconds."""
    idle, total = _cpu_so_far()
    time.sleep(seconds)
    idle_now, total_now = _cpu_so_far()
    return max(0, min(100, round(100 * (1 - (idle_now - idle) / max(1, total_now - total)))))


def background(argv):
    """j++ --watch. Returns the exit code."""
    s = settings()
    if not s:
        return 0
    os.makedirs(DIR, mode=0o755, exist_ok=True)
    with open(f"{DIR}/lock", "a") as lock:              # two at once would both tell the same news
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _look(s)


def _look(s):
    now = time.time()
    numbers = {"time": round(now), "disk": system.disk_percent("/"), "memory": system.memory_percent(), "cpu": cpu_percent(), "load": os.getloadavg()[0]}
    remember(DAY, numbers, 8 * 86400)
    try:
        with open(STATE) as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    bad, new = look_around(s["rules"], numbers), {}
    begun, over = [], []
    for key, (text, times) in bad.items():
        old = state.get(key, {"count": 0, "since": now, "told": False})
        old.update(count=old["count"] + 1, text=text, times=times)
        if old["count"] >= times and not old["told"] and not paused():
            old["told"] = True
            begun.append(text)
        new[key] = old
    for key, old in state.items():
        if key not in bad and old.get("told"):
            over.append(f"{fine(key)}  (it took {minutes(now - old['since'])})")
    if begun or over:
        host = socket.gethostname()
        title = f"{host}: {begun[0]}" if begun else f"{host}: fine again"
        text = "\n".join(begun + ([""] if begun and over else []) + over)
        text += f"\n\nServer {host}, {time.strftime('%d %b %Y %H:%M')}." + ("\nTo see and fix it, open j++ there and type: what's wrong" if begun else "")
        good, why = send(s, title, text)
        for t in begun:
            remember(PAST, {"time": round(now), "text": t, "kind": "problem", "sent": good, "why": why}, 400 * 86400)
        for t in over:
            remember(PAST, {"time": round(now), "text": t, "kind": "fine", "sent": good, "why": why}, 400 * 86400)
        if not good:                                    # try again next time
            print(why)
            for old in new.values():
                if old.get("text") in begun:
                    old["told"] = False
    write(STATE, json.dumps(new))
    return 0


def fine(key):
    kind, _, name = key.partition(" ")
    return {"disk": f"The disk {name} has room again.", "memory": "The memory has room again.", "cpu": "The processor isn't busy any more.", "service": f"{name.removeprefix('jpp-job-')} works again.",
            "backup": f"The backup {name} worked.", "certificate": "The certificate is new.", "logins": "The wrong passwords stopped.", "website": f"{name} answers again.", "watched": f"{name} answers again.", "farfull": f"The disk of {name} has room again.", "restart": "The server restarted.", "rule": f"The rule {name} is quiet again.",
            "dbconnections": f"{name} has room for more connections again.", "dbquery": f"The long question at {name} is over.", "dbcopy": f"The live copy {name} is up to date again.", "dbanswer": f"{name} answers again.", "dblimit": f"The database {name} is smaller than its limit again."}.get(kind, f"{key}: fine again.")


def minutes(seconds):
    n = max(1, round(seconds / 60))
    return f"{n} min" if n < 120 else f"{n // 60} hours" if n < 2880 else f"{n // 1440} days"


def write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def lines(path):
    rows = []
    try:
        with open(path) as f:
            for ln in f:
                try:
                    rows.append(json.loads(ln))
                except ValueError:
                    pass
    except OSError:
        pass
    return rows


def remember(path, row, keep):
    with open(path, "a") as f:
        f.write(json.dumps(row) + "\n")
    os.chmod(path, 0o644)
    if os.path.getsize(path) > 400000:
        write(path, "".join(json.dumps(r) + "\n" for r in lines(path) if r["time"] > time.time() - keep))


def message_for(kind, title, text, chat=""):
    """What each chat wants to get. Returns (data, headers)."""
    body = {"slack": {"text": f"*{title}*\n{text}"}, "discord": {"content": f"**{title}**\n{text}"[:1900]}, "telegram": {"chat_id": chat, "text": f"{title}\n\n{text}"[:4000]},
            "teams": {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": {"type": "AdaptiveCard", "version": "1.4", "body": [
                {"type": "TextBlock", "text": title, "weight": "Bolder", "wrap": True}, {"type": "TextBlock", "text": text.replace("\n", "\n\n"), "wrap": True}]}}]}}.get(kind, {"server": socket.gethostname(), "title": title, "text": text})
    if kind == "ntfy":
        return text.encode(), {"Title": title.encode("ascii", "replace").decode()}
    return json.dumps(body).encode(), {"Content-Type": "application/json"}


def send(s, title, text):
    """Send one message everywhere it should go. Returns (did all of it work, why not)."""
    problems = []
    if s.get("mail"):
        from .websites import send_mail
        ok, why = send_mail(s["mail"], title, text)
        if not ok:
            problems.append(f"mail: {why}")
    if s.get("url"):
        data, headers = message_for(s.get("chat", "json"), title, text, s.get("chat_id", ""))
        try:
            urllib.request.urlopen(urllib.request.Request(s["url"], data, dict(headers, **{"User-Agent": "jpp-watch"})), timeout=20).close()
        except urllib.error.HTTPError as e:
            problems.append(f"chat: it answered with error {e.code}")
        except (OSError, ValueError, http.client.HTTPException) as e:
            problems.append(f"chat: {system.no_answer(e)}")
    return not problems, "; ".join(problems)


# ---------- set up ----------

SERVICE = f"""# Made with j++.
[Unit]
Description=Looks if everything is fine and sends alerts (made with j++)

[Service]
Type=oneshot
Nice=5
ExecStart={SELF} --watch
"""
TIMER = f"""# Made with j++.
[Unit]
Description=Looks if everything is fine, every {EVERY} minutes

[Timer]
OnBootSec=3min
OnUnitActiveSec={EVERY}min
AccuracySec=20s

[Install]
WantedBy=timers.target
"""


def load(ui):
    """The settings, read as admin."""
    ok, out = look(ui, "cat", FILE, root=True)
    try:
        data = json.loads(out) if ok else None
    except ValueError:
        data = None
    return dict(data, rules=dict(RULES, **data.get("rules", {}))) if data else None


def store(ui, data, title, done, notes=(), ask=True):
    plan = [Run("install -d -m 755 /etc/jpp"), Put(FILE, json.dumps(data, indent=2) + "\n", "600", secret=bool(data.get("url")))]
    if system.is_active("jpp-watch.timer") != "active":
        refresh = "systemctl daemon-reload"
        plan += [Put(f"{UNITS}/jpp-watch.service", SERVICE, "644"), Put(f"{UNITS}/jpp-watch.timer", TIMER, "644"), Run(refresh, undo=refresh), Run("systemctl enable --now jpp-watch.timer", undo="systemctl disable --now jpp-watch.timer")]
    return carry_out(ui, title, plan, done, notes, ask=ask)


@action("alerts.setup")
@guided("Alerts", "How", "To", "Limit for the disk")
def setup(ui, w, target=None, **said):
    old = load(ui) or {}
    if old:
        now = ", ".join(x for x in (old.get("mail"), CHATS.get(old.get("chat"), "").split("   ")[0] if old.get("url") else "") if x)
        todo = w.pick("Alerts are on already", [("change", f"Send them somewhere else   (now {now})"), ("rules", "Choose what to watch"), ("off", "Turn alerts off")])
        if todo == "rules":
            ACTIONS["alerts.rules"](ui)
            return
        if todo == "off":
            carry_out(ui, "Turn alerts off?", [Run("systemctl disable --now jpp-watch.timer", undo="systemctl enable --now jpp-watch.timer"), Run(f"mv {FILE} {FILE}.off", undo=f"mv {FILE}.off {FILE}")], "No more alerts, and nothing is measured.")
            return
    typed = getattr(ui, "typed", "").lower()
    how = w.pick("How", [("mail", "By mail"), ("chat", "In a chat   (Slack, Teams, Discord, Telegram...)"), ("both", "Both")], given="mail" if re.search(r"\b(mail|email)\b", typed) else "chat" if re.search(r"\b(chat|" + "|".join(CHATS) + r")\b", typed) else None)
    data = {"rules": dict(old.get("rules", RULES))}
    if how != "chat":
        if not system.have("sendmail"):
            if not ui.sure("Set up mail first?", ["This server can't send mail yet. It needs an account at your mail provider, or your company's mail server."], 1):
                return
            ACTIONS["mail.setup"](ui)
            if not system.have("sendmail"):
                return
        data["mail"] = w.ask("To", "Send alerts to which address?", old.get("mail", ""), check=lambda t: next((is_email(x) for x in re.split(r"[\s,]+", t) if is_email(x)), None))
        data["mail"] = ", ".join(re.split(r"[\s,]+", data["mail"]))
    if how != "mail":
        chat = w.pick("Which chat", list(CHATS.items()), given=next((c for c in CHATS if c in typed), None))
        data["chat"] = chat
        if chat == "telegram":
            token = w.ask("Token", "The token that @BotFather gave you:", secret=True)
            data["chat_id"] = w.ask("Chat number", "The number of the chat (the bot @userinfobot tells it):", check=lambda t: None if re.fullmatch(r"-?\d+|@\w+", t) else "A number, like 123456789.")
            data["url"] = f"https://api.telegram.org/bot{token}/sendMessage"
        elif chat == "ntfy":
            topic = w.ask("Topic", "Your topic, or its whole address:", check=lambda t: None if re.fullmatch(r"[\w-]+|https?://\S+", t) else "Letters and numbers, or an address with https://")
            data["url"] = topic if "://" in topic else f"https://ntfy.sh/{topic}"
        else:
            data["url"] = w.ask("Web address", "The webhook address that the chat gave you:", check=is_url)
    disk = w.ask("Limit for the disk", "Warn when a disk is how full, in percent?", str(data["rules"]["disk"] or 90), check=is_number(50, 99))
    data["rules"]["disk"] = int(disk)
    if store(ui, data, "Turn alerts on?", "Alerts are on.", ["Every 5 minutes, j++ looks at the disks, memory, processor, services, jobs, backups and certificates.", "You get one message when something goes wrong, and one when it is fine again.", "j++ doesn't have to be open for it."]):
        if ui.choose("Send a test now?", ["Yes, send a test alert", "No"]) == 0:
            test(ui)


def need_setup(ui):
    s = load(ui)
    if not s:
        if ui.can_admin():
            ACTIONS["alerts.setup"](ui)
            s = load(ui)
        else:
            ui.say("Alerts aren't set up yet, or only an admin may see them.")
    if not s:
        raise Stop
    return s


@action("alerts.rules")
def rules(ui, target=None, **said):
    s = need_setup(ui)
    url = said.get("url") or target
    if url:
        if is_url(url):
            url = "https://" + url
        if url in s["rules"]["websites"]:
            ui.say(f"{url} is watched already.")
            return
        s["rules"]["websites"].append(url)
        why = website(url)
        store(ui, s, f"Watch {url}?", f"{url} is watched every 5 minutes.", [f"Careful: right now it {why}."] if why else ["It answers well right now."])
        return
    typed, once = getattr(ui, "typed", "").lower(), False
    meant = next((k for words, k in ((r"connections", "dbconnections"), (r"(?:query|question|queries)\b.*(?:long|minute)", "dbquery"), (r"replica|live copy", "dbcopy"), (r"certificate", "certificates"), (r"backup", "backups"), (r"restart", "restart"), (r"password", "logins"), (r"memory", "memory"),
                                     (r"\bdisk", "disk"), (r"\bstops\b|\bservice", "services")) if re.search(words, typed)), None) if re.match(r"(?:tell|warn|alert|mail|email|notify) me\b|(?:send|give) me an? (?:alert|message)", typed) else None
    while True:
        r = s["rules"]

        def percent(key):
            return f"from {r[key]}% on" if r[key] else "off"
        options = [("disk", "Disks are almost full", percent("disk")), ("memory", "Memory is almost full", percent("memory")), ("cpu", "Processor is busy for long", percent("cpu")), ("services", "A service or job fails", "on" if r["services"] else "off"),
                   ("backups", "A backup doesn't work", "on" if r["backups"] else "off"), ("certificates", "A certificate runs out", f"{r['certificates']} days before" if r["certificates"] else "off"),
                   ("logins", "Many wrong passwords", f"from {r['logins']} in an hour" if r["logins"] else "off"), ("restart", "The server must restart after an update", "on" if r["restart"] else "off")]
        from . import databases
        if databases.engines():
            options += [("dbconnections", "A database has too many connections", percent("dbconnections")), ("dbquery", "A question to a database takes too long", f"after {r['dbquery']} minutes" if r["dbquery"] else "off"),
                        ("dbcopy", "A live copy stops, or is behind", f"from {r['dbcopy']} seconds on" if r["dbcopy"] else "off")]
        options += [(("site", u), f"{u} doesn't answer", "on") for u in r["websites"]] + [("add", "Watch another website", "")]
        if meant and meant in [o[0] for o in options]:          # "tell me when replication stops": that line, and nothing else
            i, meant = [o[0] for o in options].index(meant), None
            if isinstance(r[options[i][0]], bool) and r[options[i][0]]:
                ui.say(f"You get a message for that already: {options[i][1]}.")
                return
            once = True
        elif once:
            return
        else:
            i = ui.choose("What to watch", lines_of([(b, c) for _, b, c in options]))
        if i is None:
            return
        key = options[i][0]
        new = json.loads(json.dumps(s))
        n = new["rules"]
        if key == "add":
            text = ui.ask("Which website? Like https://shop.example.com:")
            if not text:
                continue
            text = text if "://" in text else "https://" + text
            n["websites"].append(text)
            done = f"{text} is watched."
        elif isinstance(key, tuple):
            n["websites"].remove(key[1])
            done = f"{key[1]} isn't watched any more."
        elif isinstance(r[key], bool):
            n[key] = not r[key]
            done = f"{options[i][1]}: {'on' if n[key] else 'off'}."
        else:
            question = {"certificates": "How many days before? (0 for off)", "logins": "From how many in an hour? (0 for off)", "dbquery": "After how many minutes? (0 for off)", "dbcopy": "From how many seconds behind? (0 for off)"}.get(key, "From how many percent on? (0 for off)")
            text = ui.ask(question, str(r[key] or RULES[key] or 50))
            if text is None:
                continue
            if is_number(0, 100000)(text):
                ui.say("Type a number.", bad=True)
                continue
            n[key] = int(text)
            done = f"{options[i][1]}: {options[i][2]} until now, changed."
        if store(ui, new, "Change what is watched", done, ask=False):
            s = new
        if ui.pending:
            return


def certificate_alert(ui):
    """Warn before a certificate runs out: from Websites, Certificates."""
    s = need_setup(ui)
    days = ui.ask("How many days before a certificate runs out?", str(s["rules"]["certificates"] or 14))
    if days and is_number(1, 90)(days):
        ui.say("Type a number from 1 to 90.", bad=True)
    elif days:
        s["rules"]["certificates"] = int(days)
        store(ui, s, "Warn before a certificate runs out", f"You get a message {days} days before a certificate runs out.", ask=False)


@action("alerts.test")
def test(ui, target=None):
    need_setup(ui)
    ui.say("Sending a test...")
    host = socket.gethostname()
    code = f"import sys; sys.path.insert(0, {os.path.dirname(os.path.dirname(os.path.realpath(__file__)))!r}); from jpp import watch; ok, why = watch.send(watch.settings(), 'Test from {host}', 'This is a test from j++. Alerts work.'); print(why); sys.exit(not ok)"
    code, out = ui.capture(["/usr/bin/python3" if os.path.exists("/usr/bin/python3") else "python3", "-c", code], root=True, timeout=90)
    if code == 0:
        history.add("Sent a test alert", f"{SELF}: test alert", root=True)
        ui.say("The test alert is on its way. Did it arrive? If not, look in spam.")
    else:
        ui.fail("The test alert didn't go out", out)


@action("alerts.past")
def past(ui, target=None):
    rows = lines(PAST)[::-1][:500]
    if not rows:
        ui.say("There were no alerts yet." if os.path.exists(DAY) else "Alerts aren't set up yet. Type: email me when something is wrong")
        return
    ui.page("Earlier alerts (newest first)", table([(time.strftime("%d %b %H:%M", time.localtime(r["time"])), "problem" if r["kind"] == "problem" else "good", r["text"] + ("" if r["sent"] else f"   (not sent: {r['why']})")) for r in rows]))


def picture(rows, key, width, height=6):
    """The values of a day as a picture made of characters."""
    now = time.time()
    slots = [[] for _ in range(width)]
    for r in rows:
        n = int((r["time"] - (now - 86400)) / 86400 * width)
        if 0 <= n < width and r.get(key) is not None:
            slots[n].append(r[key])
    top = [max(s) if s else None for s in slots]
    out = []
    for level in range(height, 0, -1):
        low = 100 * (level - 1) / height
        out.append(f"{round(100 * level / height):>4}% " + "".join(S["full"] if v is not None and v > low + (0 if level > 1 else -1) else " " for v in top))
    text = [" "] * (width + 6)
    for h in range(0, 24, 4):
        t = now - 86400 + h * 3600
        t = t - t % 3600 + 3600
        at = int((t - (now - 86400)) / 86400 * width)
        for i, c in enumerate(time.strftime("%H:%M", time.localtime(t))):
            if at + i < width:
                text[at + i] = c
    return out + ["      " + "".join(text).rstrip()]


@action("alerts.day")
def day(ui, target=None):
    rows = [r for r in lines(DAY) if r["time"] > time.time() - 86400]
    if len(rows) < 2:
        if os.path.exists(DAY):
            ui.say("The first measurements are on their way. Look again in half an hour.")
        elif ui.choose("The last day", ["Yes, measure from now on, and set up alerts", "Not now"], status=[("Nothing was measured yet. Shall j++ do that every 5 minutes?", "plain")]) == 0:
            ACTIONS["alerts.setup"](ui)
        return
    width = max(24, min(96, ui.scr.getmaxyx()[1] - 14))
    out = []
    for key, name in (("cpu", "Processor"), ("memory", "Memory"), ("disk", "Disk")):
        values = [r[key] for r in rows if r.get(key) is not None]
        if values:
            top = max(rows, key=lambda r: r.get(key) or 0)
            out += [f"## {name}: now {values[-1]}%, most {top[key]}% at {time.strftime('%H:%M', time.localtime(top['time']))}, usually {round(sum(values) / len(values))}%"] + picture(rows, key, width) + [""]
    events = [r for r in lines(PAST) if r["time"] > time.time() - 86400]
    out += ["## What happened"] + ([time.strftime("%H:%M  ", time.localtime(r["time"])) + r["text"] for r in events] or ["No alerts in the last 24 hours."])
    ui.page("The last 24 hours", "\n".join(out))


# ---------- what is wrong right now, and was seen already ----------

SEEN = os.path.join(history.DIR, "seen.json")


def key_of(problem):
    return f"{problem['kind']}:{problem['name']}"


def seen():
    """{problem: 0 for as long as it lasts, or the time until it is quiet}"""
    try:
        with open(SEEN) as f:
            return {str(k): float(v) for k, v in json.load(f).items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def keep_seen(rows):
    os.makedirs(history.DIR, mode=0o700, exist_ok=True)
    with open(SEEN + ".new", "w") as f:
        json.dump(rows, f)
    os.replace(SEEN + ".new", SEEN)


def kept(ui, rows):
    """The same for a job. False when it can't be written down, like on a full disk."""
    try:
        keep_seen(rows)
        return True
    except OSError as e:
        ui.say(f"j++ can't remember that: {'the disk is full. To make room, type: what uses the most space' if e.errno == errno.ENOSPC else e.strerror}", bad=True)
        return False


def loud(problems):
    """The problems that nobody has seen yet. When a seen one is over, it counts again the next time."""
    known, now = seen(), time.time()
    if not known:
        return problems
    keys = {key_of(p) for p in problems}
    left = {k: v for k, v in known.items() if (k in keys if not v else v > now)}
    if left != known:
        try:
            keep_seen(left)
        except OSError:
            pass
    return [p for p in problems if key_of(p) not in left]


def health():
    """What system.health() finds, and what the look every five minutes found besides that: certificates, backups, websites,
    other disks... (ok, problems, disk, mem). A problem is {"kind", "name", "text"}, and "since" when that is known."""
    _, problems, disk, mem = system.health()
    known = {(p["kind"], p["name"]) for p in problems}
    try:
        fresh = time.time() - os.path.getmtime(STATE) < (2 * EVERY + 2) * 60
        with open(STATE) as f:
            state = json.load(f) if fresh else {}
    except (OSError, ValueError):
        state = {}
    for key, old in state.items():
        kind, _, name = key.partition(" ")
        if (kind, name) not in known and old.get("count", 0) >= old.get("times", 1) and not (kind == "service" and system.is_active(name) == "active"):
            problems = [p for p in problems if kind != "backup" or p["name"] != f"jpp-backup-{name}"]
            problems.append({"kind": kind, "name": name, "text": str(old.get("text", key)).rstrip("."), "since": old.get("since")})
    if abs(daytime.behind) > 120:                           # a Linux in Windows, after the computer slept
        problems = [*problems, {"kind": "clock", "name": "clock", "text": f"The clock of this Linux is {minutes(abs(daytime.behind))} {'behind' if daytime.behind > 0 else 'ahead of'} the one of Windows"}]
    return not problems, problems, disk, mem


BEGAN = os.path.join(history.DIR, "began.json")


def began(problems):
    """{problem: when it started}. For a service Debian knows it, for the rest it is when it was noticed first."""
    try:
        with open(BEGAN) as f:
            known = {str(k): float(v) for k, v in json.load(f).items()}
    except (OSError, ValueError, AttributeError, TypeError):
        known = {}
    now = {}
    for p in problems:
        key, since = key_of(p), p.get("since")
        if p["kind"] == "service":
            told = re.search(r"@(\d+)", system.run(["systemctl", "show", p["name"], "-p", "StateChangeTimestamp", "--timestamp=unix"])[1])
            since = int(told.group(1)) if told else since
        now[key] = float(since or known.get(key) or time.time())
    if now != known:
        try:
            os.makedirs(history.DIR, mode=0o700, exist_ok=True)
            with open(f"{BEGAN}.{os.getpid()}", "w") as f:
                json.dump(now, f)
            os.replace(f"{BEGAN}.{os.getpid()}", BEGAN)
        except OSError:
            pass
    return now


def about(p, **more):
    return Thing("alert", p["name"], text=p["text"], what=p["kind"], title=p["text"], **more)


@action("alerts.current")
def current(ui, target=None):
    """The page behind the red number at the top: everything that is wrong, in plain words, and since when."""
    m = ui.live.pulse.viewed
    if not m.here and len(ui.stack) == 1:                   # the boxes show another server, so its alerts are counted
        wrong = m.alerts() or ([m.why] if m.state == "away" else [])
        if not wrong:
            ui.say(f"{m.name}: no alerts.")
        elif ui.choose(f"Alerts of {m.name}", wrong, status=[(f"{m.name}: {system.many(len(wrong), 'alert')}", "bad")], things=Thing("farserver", m.name, title=m.name)) is not None:
            from .servers import work_there
            work_there(ui, m)
        return
    ok, problems, disk, mem = ui.health(force=True)
    if ok:
        ui.page("Alerts", f"No alerts.\n\nDisk {disk}% used.\nMemory {mem}% used.\nRunning for {system.uptime()}.\nNo services have failed.", status=[("No alerts", "plain")])
        return
    from .menus import ALERT_AT, jobs_for
    count, since = loud(problems), began(problems)
    quiet, rows = seen(), []
    problems = count + [p for p in problems if p not in count]
    for p in problems:
        at, until = since[key_of(p)], quiet.get(key_of(p))
        today = time.strftime("%Y%j", time.localtime(at)) == time.strftime("%Y%j")
        rows.append((p["text"], f"since {time.strftime('%H:%M' if today else '%d %b %H:%M', time.localtime(at))}, {minutes(time.time() - at)}",
                     ALERT_AT.get(p["kind"], "Keep it running/Alerts").split("/")[0] if p in count else f"quiet until {time.strftime('%H:%M', time.localtime(until))}" if until else "seen"))
    things = [about(p, quiet=p not in count) for p in problems]
    i = ui.choose("Alerts", lines_of(rows), things=things, status=[(system.many(len(count), "alert"), "bad")] if count else [("Nothing new", "plain")])
    if i is not None:
        jobs = jobs_for(ui, things[i])
        menu(ui, problems[i]["text"], [(e.label, lambda e=e: e.start(ui)) for e in jobs], status=[(rows[i][1][0].upper() + rows[i][1][1:], "warn")], about=things[i])


def a_problem(ui, title, target=None):
    problems = loud(health()[1])
    if target:
        problems = [p for p in problems if target in (key_of(p), p["name"])] or problems
    if not problems:
        ui.say("Nothing is wrong right now that you haven't seen.")
        return None
    i = 0 if len(problems) == 1 else ui.choose(title, [p["text"] for p in problems], things=[about(p) for p in problems])
    return None if i is None else problems[i]


@action("alerts.seen")
def mark_seen(ui, target=None, **said):
    p = a_problem(ui, "Which one did you see?", target)
    if p:
        if not kept(ui, {**seen(), key_of(p): 0}):
            return
        ui.changed = True
        ui.say(f"Seen: {p['text']}. It doesn't count at the top any more. When it is over and happens again, it counts again.")


def count_again(ui, key):
    """The other way round, for something that was marked as seen or is quiet."""
    if not kept(ui, {k: v for k, v in seen().items() if k != key}):
        return
    ui.changed = True


@action("alerts.mute")
def mute(ui, target=None, **said):
    p = a_problem(ui, "Which one should be quiet for an hour?", target)
    if not p:
        return
    end, sends = time.time() + 3600, os.path.exists(f"{UNITS}/jpp-watch.timer")
    lines_ = [f"Until {time.strftime('%H:%M', time.localtime(end))}, this doesn't count at the top: {p['text']}."] + (["No alert is sent by mail or chat for an hour, also not for other problems."] if sends else [])
    if sends:
        done = carry_out(ui, "Snooze it for 1 hour?", [Run(f"mkdir -p {DIR} && echo {int(end)} > {PAUSE}", undo=f"rm -f {PAUSE}")], "It is quiet for an hour.", lines_)
    else:
        done = True                                         # only a note of j++ itself, and it can be taken back
    if done:
        if not kept(ui, {**seen(), key_of(p): end}):
            return
        ui.changed = True
        ui.say(f"Quiet until {time.strftime('%H:%M', time.localtime(end))}: {p['text']}. The problem itself is still there.")


@action("alerts.pause")
def pause(ui, target=None, **said):
    need_setup(ui)
    until, words = paused(), getattr(ui, "typed", "").lower()
    if until and ("again" in words or ui.choose("Alerts are paused", ["Turn them on again", "Pause them longer"], status=[(f"Until {time.strftime('%d %b %H:%M', time.localtime(until))}", "warn")]) == 0):
        carry_out(ui, "Turn alerts on again", [f"rm -f {PAUSE}"], "Alerts are on again.", ask=False)
        return
    if "again" in words:
        ui.say("Alerts are on.")
        return
    n = said.get("n")
    if not n:
        i = ui.choose("Pause alerts for how long?", ["1 hour", "2 hours", "4 hours", "Until tomorrow morning, 8:00"])
        if i is None:
            return
        tomorrow = time.localtime(time.time() + 86400)
        end = time.mktime(tomorrow[:3] + (8, 0, 0, 0, 0, -1)) if i == 3 else time.time() + 3600 * (1, 2, 4)[i]
    else:
        end = time.time() + 3600 * min(int(n), 720)
    carry_out(ui, "Pause alerts", [Run(f"mkdir -p {DIR} && echo {int(end)} > {PAUSE}", undo=f"rm -f {PAUSE}")], f"No alerts until {time.strftime('%d %b %H:%M', time.localtime(end))}. What is still wrong then is told then.", ask=False)


