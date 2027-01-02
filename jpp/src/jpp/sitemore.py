"""More for websites and the programs behind them: how many visitors a site takes, two versions side by side, a page that says what works,
how much downtime is left, scripts that start with a visit to a secret address (webhooks), and the settings of Docker itself."""
import html
import ipaddress
import json
import os
import re
import secrets
import socket
import time
import urllib.error
import urllib.request

from . import monitor, router, system
from .containers import docker_here, port_free
from .dbserver import address
from .steps import folder, Put, Run, action, carry_out, guided, is_domain, is_number, is_port, look, need, q, read, table
from .things import Thing
from .units import AGAIN, UNITS, timed, untimed
from .websites import CHECK, RELOAD, site

ID = r"[a-z0-9][a-z0-9-]{0,30}"


# ---------- how many visitors ----------

@system.aside
def is_here(host):
    """Does this name lead to this server? A test of somebody else's website is an attack."""
    try:
        found = {i[4][0] for i in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    _, out = system.run(["hostname", "-I"])
    return bool(found) and all(ipaddress.ip_address(a.split("%")[0]).is_loopback or a in out.split() for a in found)


def own_site(text):
    m = re.fullmatch(r"https?://([^/:\s]+)(:\d+)?(/\S*)?", text)
    if not m:
        return "The whole address, please, like http://localhost/ or https://shop.example.com/"
    return None if is_here(m.group(1)) else f"{m.group(1)} isn't on this server. Only test your own websites, on the server where they run: anything else is an attack."


@action("sites.load")
@guided("How many visitors a site takes", "Address", "Visitors at once", "Visits")
def load_test(ui, w, target=None, **said):
    url = w.ask("Address", "Which page? It must be on this server:", "http://localhost/", given=said.get("url") or (f"http://{said['domain']}/" if said.get("domain") else None), check=own_site)
    at_once = int(w.ask("Visitors at once", "How many visitors at the same moment?", "20", check=is_number(1, 500)))
    visits = int(w.ask("Visits", "How many visits in all?", str(max(500, at_once * 20)), check=lambda t: is_number(1, 100000)(t) or (None if int(t) >= at_once else f"At least {at_once}, please.")))
    if not need(ui, "apache2-utils", "Its program ab makes many visits and measures them.", "ab"):
        return
    url += "" if url.count("/") > 2 else "/"
    if not carry_out(ui, f"Visit {url} {visits} times?", [Run(["ab", "-q", "-r", "-s", "30", "-n", str(visits), "-c", str(at_once), url], root=False, timeout=900)], "The test is done.", ["The site is slower for everybody else meanwhile."], undoable=False):
        return
    out = ui.last_output

    def number(pattern):
        m = re.search(pattern, out)
        return float(m.group(1)) if m else 0.0
    each, wrong, other = number(r"Requests per second:\s+([\d.]+)"), int(number(r"Failed requests:\s+(\d+)")), int(number(r"Non-2xx responses:\s+(\d+)"))
    part = {k: str(max(1, int(v))) for k, v in re.findall(r"(?m)^\s+(\d+)%\s+(\d+)", out)}
    length = re.search(r"\(Connect: (\d+), Receive: (\d+), Length: (\d+), Exceptions: (\d+)\)", out)
    if length and int(length.group(3)):
        wrong -= int(length.group(3))                     # a page that isn't always equally long is no mistake
    rows = [("Visits per second", f"{each:,.0f}"), ("Half of them waited less than", f"{part.get('50', '?')} ms"), ("95 of 100 waited less than", f"{part.get('95', '?')} ms"), ("The slowest", f"{part.get('100', '?')} ms"),
            ("Got no answer", str(max(0, wrong))), ("Got an error page", str(other))]
    good = wrong <= 0 and not other
    ui.page(f"{url} with {at_once} visitors at once", table(rows) + "\n\n" + (f"Every visit worked. That is about {each * 60:,.0f} visits per minute." if good else "Some visits went wrong. Look at the errors: type show the web errors, or try fewer visitors.") + "\nTo find the limit, run it again with more visitors at once, until the waiting gets long.",
            status=[("Every visit worked", "ok") if good else ("Some visits went wrong", "bad")])


# ---------- two versions ----------

PASS = re.compile(r"(proxy_pass\s+http://)([^;/\s]+)(/?;)")


def split_of(name):
    """(share of the new one, old address, new address) of a site with two versions, or None."""
    try:
        with open(f"/etc/nginx/conf.d/jpp-two-{name}.conf") as f:
            m = re.search(r"# new (\d+) (\S+) (\S+)", f.read())
        return (int(m.group(1)), m.group(2), m.group(3)) if m else None
    except OSError:
        return None


def split_text(name, share, old, new):
    key = re.sub(r"\W", "_", name)
    share_lines = "    * jpp_new_{k};\n" if share >= 100 else "    * jpp_old_{k};\n" if share <= 0 else f"    {share}% jpp_new_{{k}};\n    * jpp_old_{{k}};\n"
    return (f"# Written by j++: two versions of the site {name}.\n# new {share} {old} {new}\nupstream jpp_old_{key} {{ server {old}; }}\nupstream jpp_new_{key} {{ server {new}; }}\n"
            f"split_clients \"$remote_addr$http_user_agent\" $jpp_two_{key} {{\n{share_lines.format(k=key)}}}\n")


@action("sites.two")
@guided("Two versions of a site", "Which site", "Where the new one is", "Visitors for the new one")
def two(ui, w, target=None, **said):
    s = site(ui, w, said.get("site") or said.get("domain") or target, only=lambda s: PASS.search(read(ui, s[2]) or ""))
    name, text = s[0], read(ui, s[2]) or ""
    now, conf = split_of(name), f"/etc/nginx/conf.d/jpp-two-{name}.conf"
    if now:
        share, old, new = now
        what = w.pick("Visitors for the new one", [("change", f"Another share   (now {share} of 100 see the new one)"), ("new", f"Only the new one from now on   ({new})"), ("old", f"Back to the old one   ({old})")])
        if what != "change":
            left = new if what == "new" else old
            back = PASS.sub(lambda m: m.group(1) + left + m.group(3), text) if "$jpp_two_" in text else text
            carry_out(ui, f"Everybody sees {'the new' if what == 'new' else 'the old'} version?", [Put(s[2], back), Run(f"mv {conf} {conf}.off", undo=f"mv {conf}.off {conf}"), CHECK, RELOAD], f"{name} shows only {left} now.")
            return
    else:
        old = PASS.search(text).group(2)
        new = w.ask("Where the new one is", f"The old one is {old}. Port of the new one here, or address:port:", given=said.get("port"), check=lambda t: (None if re.fullmatch(r"(?:[\w.-]+:)?\d{1,5}", t) else "Like 3001, or 10.0.0.5:3000") or ("That is the old one." if old in (t, f"127.0.0.1:{t}") else None))
        new = new if ":" in new else f"127.0.0.1:{new}"
    typed = re.search(r"\b(\d{1,3}) ?(?:%|percent)", getattr(ui, "typed", ""))
    share = int(w.ask("Visitors for the new one", "How many of 100 visitors see the new version? 100 is everybody:", "10", given=typed.group(1) if typed else None, check=is_number(0, 100)))
    key = re.sub(r"\W", "_", name)
    changed = text if now else PASS.sub(lambda m: f"{m.group(1)}$jpp_two_{key}{m.group(3)}", text)
    carry_out(ui, f"Send {share} of 100 visitors to {new}?", [Put(conf, split_text(name, share, old, new), "644"), *([Put(s[2], changed)] if changed != text else []), CHECK, RELOAD],
              f"{share} of 100 visitors of {name} see the new version.", ["The same visitor always sees the same version.", "When all is well, type this again and take: Only the new one."])


# ---------- a page that says what works ----------

BOARD, PAST, SHOWN = "/etc/jpp/status-page.json", "/var/lib/jpp/status-page.json", "/var/www/jpp-status"
PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta http-equiv="refresh" content="60"><title>{title}</title><style>
body{{font:16px system-ui,sans-serif;max-width:44rem;margin:3rem auto;padding:0 1rem;color:#222;background:#fff}}h1{{font-size:1.5rem}}.all{{padding:1rem;border-radius:.5rem;color:#fff;background:{tone}}}
section{{margin:1.6rem 0}}.now{{float:right}}.bars{{display:flex;gap:2px;margin-top:.4rem}}.bars i{{flex:1;height:1.8rem;border-radius:2px}}small{{color:#666}}@media(prefers-color-scheme:dark){{body{{background:#111;color:#ddd}}small{{color:#999}}}}
</style></head><body><h1>{title}</h1><p class="all">{all}</p>
{rows}<small>Last look: {when}. The bars are the last 60 days.</small></body></html>
"""


def answers(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "status-page"}), timeout=10) as r:
            return r.status < 400
    except urllib.error.HTTPError as e:
        return e.code in (401, 403)                   # it asks for a password: it works
    except (OSError, ValueError):
        return False


def draw(title, sites, past, when):
    """The page as HTML. sites: [(name, works now)], past: {name: {day: [good, all]}}"""
    down, rows = [n for n, ok in sites if not ok], ""
    days = [time.strftime("%Y-%m-%d", time.localtime(when - 86400 * n)) for n in range(59, -1, -1)]
    for name, ok in sites:
        seen, bars = past.get(name, {}), ""
        for d in days:
            good, every = seen.get(d, [0, 0])
            tone = "#8884" if not every else "#2e9e4f" if good == every else "#e0a100" if good / every > 0.98 else "#c62828"
            tip = f"{d}: {'nothing measured' if not every else f'{100 * good / every:.2f}%'}"
            bars += f'<i style="background:{tone}" title="{tip}"></i>'
        good, every = (sum(v[k] for v in seen.values()) for k in (0, 1))
        rows += f'<section><b>{html.escape(name)}</b><span class="now">{"works" if ok else "does not answer"}</span><div class="bars">{bars}</div><small>{100 * good / every if every else 0:.2f}% of the time it worked</small></section>\n'
    return PAGE.format(title=html.escape(title), tone="#c62828" if down else "#2e9e4f", all=html.escape(", ".join(down) + (" does" if len(down) == 1 else " do") + " not answer right now") if down else "Everything works", rows=rows, when=time.strftime("%d %b %Y %H:%M", time.localtime(when)))


def board():
    try:
        with open(BOARD) as f:
            return json.loads(system.saw(BOARD, f.read()))
    except (OSError, ValueError):
        return None


def background(args=()):
    """What the timer does every minute."""
    b, when = board(), time.time()
    if not b:
        return 1
    try:
        with open(PAST) as f:
            past = json.load(f)
    except (OSError, ValueError):
        past = {}
    now, day, old = [], time.strftime("%Y-%m-%d", time.localtime(when)), time.strftime("%Y-%m-%d", time.localtime(when - 86400 * 61))
    for name, url in b["sites"]:
        ok = answers(url) or answers(url)
        n = past.setdefault(name, {}).setdefault(day, [0, 0])
        n[0] += ok
        n[1] += 1
        now.append((name, ok))
    past = {name: {d: v for d, v in days.items() if d >= old} for name, days in past.items() if name in dict(now)}
    os.makedirs(os.path.dirname(PAST), exist_ok=True)
    for path, text in ((PAST, json.dumps(past)), (f"{SHOWN}/index.html", draw(b["title"], now, past, when))):
        with open(path + ".new", "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(path + ".new", 0o644)
        os.replace(path + ".new", path)
    return 0


@action("status.page")
@guided("A status page", "What now", "Title", "Websites", "Where")
def status_page(ui, w, target=None, **said):
    from . import actions
    if not actions._need_nginx(ui):
        return
    b = board()
    if b:
        what = w.pick("What now", [("add", "Add a website to it"), ("take", "Take one out"), ("off", "Take the page offline")])
        if what == "off":
            carry_out(ui, "Take the status page offline?", [*untimed("jpp-status-page"), Run("mv /etc/nginx/sites-enabled/jpp-status /var/lib/jpp/jpp-status.site", undo="mv /var/lib/jpp/jpp-status.site /etc/nginx/sites-enabled/jpp-status"), CHECK, RELOAD, Run(f"mv {BOARD} {BOARD}.off", undo=f"mv {BOARD}.off {BOARD}")], "The status page is offline.")
            return
        if what == "take":
            name = w.pick("Websites", [n for n, _ in b["sites"]])
            b["sites"] = [r for r in b["sites"] if r[0] != name]
            carry_out(ui, f"Take {name} out?", [Put(BOARD, json.dumps(b, indent=1) + "\n", "644"), Run("systemctl start jpp-status-page.service")], f"{name} isn't on the status page any more.")
            return
        rows = places(w)
        b["sites"] = [r for r in b["sites"] if r[0] not in dict(rows)] + rows
        carry_out(ui, "Add it?", [Put(BOARD, json.dumps(b, indent=1) + "\n", "644"), Run("systemctl start jpp-status-page.service")], f"{', '.join(n for n, _ in rows)} {'is' if len(rows) == 1 else 'are'} on the status page now.")
        return
    title = w.ask("Title", "What stands at the top?", "Do our websites work?", check=lambda t: None if len(t) < 80 else "Shorter, please.")
    rows = places(w)
    where = w.ask("Where", "Own domain for the page, like status.example.com, or a port, like 8090:", "8090" if port_free(ui, 8090) else "", check=lambda t: is_port(t) if t.isdigit() else is_domain(t) or (None if "." in t else "A name with a dot in it, like status.example.com, or a number."))
    listen = f"listen {where};\n    server_name _;" if where.isdigit() else f"listen 80;\n    server_name {where};"
    conf = f"# Written by j++: the status page.\nserver {{\n    {listen}\n    root {SHOWN};\n    index index.html;\n    add_header Cache-Control no-store;\n}}\n"
    plan = [folder(SHOWN), folder(os.path.dirname(PAST)), Run("true", undo=f"rm -f {SHOWN}/index.html {PAST}", show=f"# the page is {SHOWN}/index.html"), Put(BOARD, json.dumps({"title": title, "sites": rows}, indent=1) + "\n", "644"), *timed("jpp-status-page", "The status page", "--status-page", every="1min"), Run("systemctl start jpp-status-page.service"),
            Put("/etc/nginx/sites-available/jpp-status", conf, "644"), Run("ln -sf /etc/nginx/sites-available/jpp-status /etc/nginx/sites-enabled/jpp-status", undo="rm -f /etc/nginx/sites-enabled/jpp-status"), CHECK, RELOAD, *(router.allow(ui, f"allow {where}/tcp") if where.isdigit() else [])]
    url = f"http://{address(ui)}:{where}/" if where.isdigit() else f"http://{where}/"
    carry_out(ui, "Make a status page?", plan, f"The status page is at {url}", ["It looks at every website once a minute, and shows the last 60 days.", "Better still on another server: when this one is gone, the page is gone too."])


def places(w):
    def right(t):
        bad = next((x for x in t.split() if not re.fullmatch(r"https?://[^\s\"<>]+", x)), None)
        return f"{bad} is no web address. Like https://shop.example.com" if bad else None
    urls = w.ask("Websites", "Which web addresses does it watch? With spaces between:", check=right).split()
    return [[re.sub(r"^https?://|/$", "", u), u] for u in urls]


# ---------- how much downtime is left ----------

GOALS = [("99", "99%     7 hours and 12 minutes in 30 days"), ("99.5", "99.5%   3 hours and 36 minutes"), ("99.9", "99.9%   43 minutes"), ("99.95", "99.95%  22 minutes"), ("99.99", "99.99%  4 minutes")]


def left(goal, up):
    """(minutes allowed, minutes used) in 30 days, from the share of time it worked."""
    whole = 30 * 24 * 60
    return whole * (100 - goal) / 100, whole * (100 - up) / 100


@action("monitored.budget")
@guided("How much downtime is left", "Your promise")
def budget(ui, w, target=None, **said):
    if not monitor.ready(ui):
        return
    goal = float(w.pick("Your promise", GOALS, given=next((g for g, _ in GOALS[::-1] if g in getattr(ui, "typed", "")), None), hint="How much of the time it must work"))
    ui.say("Asking Prometheus...")
    up = {**monitor.values('100 * avg_over_time(up{job="servers"}[30d])'), **monitor.values("100 * avg_over_time(probe_success[30d])")}
    ui.say("")
    rows, worst = [], "ok"
    for name in [*monitor.targets(monitor.SERVERS), *monitor.targets(monitor.WEB)]:
        if name in up:
            may, used = left(goal, up[name])
            rows.append((name, f"{used:.0f} min", f"{may:.0f} min", f"{may - used:.0f} min left" if used <= may else "NOTHING LEFT"))
            worst = "bad" if used > may else worst
    ui.page(f"Downtime in 30 days, with a promise of {goal:g}%", table(rows, ["Name", "Was down", "May be down", ""]) or "Nothing was measured yet. Look again later.",
            status=[("All promises are kept", "ok") if worst == "ok" else ("A promise is broken", "bad")] if rows else [])


# ---------- webhooks ----------

HOOKS, HOME, PORT = "/etc/jpp/webhooks.json", "/etc/jpp/webhooks", 9000
SERVICE = f"""# Made with j++.
[Unit]
Description=Starts scripts when somebody opens their secret address (j++)
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/bin/webhook -hooks {HOOKS} -port {PORT} -hotreload
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
"""


def hooks(ui):
    try:
        return json.loads(look(ui, "cat", HOOKS, root=True)[1])
    except ValueError:
        return []


def hook_address(ui, h):
    ask = h["trigger-rule"]["match"]
    return f"http://{address(ui)}:{PORT}/hooks/{h['id']}" + (f"?key={ask['value']}" if ask["type"] == "value" else "")


@action("hook.add")
@guided("Run a script when a webhook comes", "Name", "Command", "Who runs it", "From")
def hook_add(ui, w, target=None, **said):
    have = hooks(ui)
    name = w.ask("Name", "A short name for it, like deploy:", check=lambda t: (None if re.fullmatch(ID, t) else "Small letters, digits and dashes only.") or (f"There is one called {t} already." if any(h["id"] == t for h in have) else None))
    line = w.ask("Command", "What shall run? A script or a command:", given=said.get("text") or said.get("path"))
    from .people import who
    person = who(ui, w, name="Who runs it")
    kind = w.pick("From", [("key", "Any program   (the secret is in the address)"), ("github", "GitHub or Gitea   (they sign it with a secret)"), ("gitlab", "GitLab   (it sends a secret)")])
    if not need(ui, "webhook", "It waits for visits to a secret address, and then starts your script."):
        return
    secret = secrets.token_hex(20)
    rule = {"key": {"type": "value", "value": secret, "parameter": {"source": "url", "name": "key"}}, "github": {"type": "payload-hmac-sha256", "secret": secret, "parameter": {"source": "header", "name": "X-Hub-Signature-256"}},
            "gitlab": {"type": "value", "value": secret, "parameter": {"source": "header", "name": "X-Gitlab-Token"}}}[kind]
    new = {"id": name, "execute-command": f"{HOME}/{name}.sh", "command-working-directory": "/", "response-message": "ok", "trigger-rule": {"match": rule}, "pass-environment-to-command": [{"source": "entire-payload", "envname": "HOOK_DATA"}]}
    script = f"#!/bin/sh\n# The webhook {name}, made with j++. What was sent is in $HOOK_DATA.\nexec runuser -u {person} -- /bin/bash -c {q(line)}\n"
    plan = [Run(f"install -d -m 700 {HOME}"), Put(f"{HOME}/{name}.sh", script, "700"), Put(HOOKS, json.dumps(have + [new], indent=1) + "\n", "600", secret=True), Put(f"{UNITS}/jpp-webhooks.service", SERVICE, "644"), Run(AGAIN, undo=AGAIN),
            Run("systemctl enable -q jpp-webhooks; systemctl restart jpp-webhooks", undo="systemctl restart jpp-webhooks" if have else "systemctl disable -q --now jpp-webhooks"), *router.allow(ui, f"allow {PORT}/tcp")]
    if carry_out(ui, f"Run it when the webhook {name} comes?", plan, f"The webhook {name} is ready.", [f"{person} runs: {line}", "Whoever knows the secret can start it, and nothing else."]):
        how = {"key": "Open this address, or give it to the other program:\n\n    " + hook_address(ui, new), "github": f"There, under Settings, Webhooks, Add webhook:\n\n    Payload URL    {hook_address(ui, new)}\n    Content type   application/json\n    Secret         {secret}",
               "gitlab": f"There, under Settings, Webhooks:\n\n    URL            {hook_address(ui, new)}\n    Secret token   {secret}"}[kind]
        ui.page(f"The webhook {name}", how + "\n\nWhat it said is in: show the logs of jpp-webhooks", things=Thing("hook", name))


@action("hook.list")
def hook_list(ui, target=None):
    rows = hooks(ui)
    ui.page("Webhooks", table([(h["id"], {"value": "a secret in the address" if h["trigger-rule"]["match"]["parameter"]["source"] == "url" else "GitLab"}.get(h["trigger-rule"]["match"]["type"], "GitHub or Gitea"), hook_address(ui, h).split("?")[0]) for h in rows], ["Name", "From", "Address"], of=[Thing("hook", h["id"]) for h in rows])
            or "None yet. Type: run a script when a webhook comes")


@action("hook.show")
@guided("The address of a webhook", "Which one")
def hook_show(ui, w, target=None, **said):
    rows = hooks(ui)
    name = w.pick("Which one", [h["id"] for h in rows], given=target, empty="There are no webhooks. Type: run a script when a webhook comes")
    h = next(h for h in rows if h["id"] == name)
    m, script = h["trigger-rule"]["match"], look(ui, "cat", h["execute-command"], root=True)[1]
    ui.page(f"The webhook {name}", f"Address   {hook_address(ui, h)}\n" + (f"Secret    {m.get('secret') or m.get('value')}\n" if m["parameter"]["source"] == "header" else "") + "\nIt runs:\n\n" + "\n".join("    " + ln for ln in script.splitlines()[2:]), things=Thing("hook", name))


@action("hook.remove")
@guided("Remove a webhook", "Which one")
def hook_remove(ui, w, target=None, **said):
    rows = hooks(ui)
    name = w.pick("Which one", [h["id"] for h in rows], given=target, empty="There are no webhooks.")
    rest = [h for h in rows if h["id"] != name]
    plan = [Put(HOOKS, json.dumps(rest, indent=1) + "\n", "600", secret=True), Run(f"mv {HOME}/{name}.sh {HOME}/{name}.off", undo=f"mv {HOME}/{name}.off {HOME}/{name}.sh"),
            Run("systemctl restart jpp-webhooks", undo="systemctl restart jpp-webhooks") if rest else Run("systemctl disable -q --now jpp-webhooks", undo="systemctl enable -q jpp-webhooks; systemctl restart jpp-webhooks", again=True)]
    carry_out(ui, f"Remove the webhook {name}?", plan, f"The webhook {name} is gone.", ["Its address does nothing any more."])


# ---------- Docker itself ----------

DAEMON = "/etc/docker/daemon.json"


@action("docker.settings")
@guided("Settings of Docker", "What", "Value")
def docker_settings(ui, w, target=None, **said):
    if not docker_here(ui, "Docker runs apps in containers."):
        return
    raw = read(ui, DAEMON)
    try:
        now = json.loads(raw) if raw and raw.strip() else {}
    except ValueError:
        ui.say(f"{DAEMON} has a mistake in it, so I leave it alone. To see it, type: edit {DAEMON}", bad=True)
        return
    logs = now.get("log-opts", {}).get("max-size")
    pools = now.get("default-address-pools") or []
    what = w.pick("What", [("logs", f"How big the log of an app may get   (now {logs or 'no limit'})"), ("alive", f"Apps go on while Docker restarts   (now {'yes' if now.get('live-restore') else 'no'})"), ("dns", f"DNS servers for apps   (now {', '.join(now.get('dns', [])) or 'those of this server'})"),
                           ("range", f"Addresses for the networks of apps   (now {pools[0].get('base') if pools else 'chosen by Docker'})"), ("mirror", f"Get images from another place first   (now {', '.join(now.get('registry-mirrors', [])) or 'no'})")],
                  given="logs" if re.search(r"\blogs?\b", getattr(ui, "typed", "").lower()) else None)
    new, extra = json.loads(json.dumps(now)), []
    if what == "logs":
        n = w.ask("Value", "At most how many MB for each app? 0 means no limit:", "50", check=is_number(0, 100000))
        new.pop("log-opts", None)
        if n != "0":
            new.update({"log-driver": "json-file", "log-opts": {**now.get("log-opts", {}), "max-size": f"{n}m", "max-file": "3"}})
        extra = ["It counts for apps that are made from now on. For the ones you have: update an app."]
    elif what == "alive":
        if not now.get("live-restore") and "active" in look(ui, "docker", "info", "-f", "{{.Swarm.LocalNodeState}}", root=True)[1].split():
            ui.say("This server is in a Docker swarm, and there Docker can't do that. The swarm starts the apps again itself.", bad=True)
            return
        new["live-restore"] = not now.get("live-restore", False)
    elif what == "dns":
        text = w.ask("Value", "Which DNS servers? With spaces between. Leave it empty for those of this server:", " ".join(now.get("dns", [])), optional=True, blank="those of this server", check=lambda t: next((f"{x} is no address." for x in t.split() if not is_ip(x)), None))
        new.pop("dns", None)
        new.update({"dns": text.split()} if text else {})
    elif what == "range":
        text = w.ask("Value", "Which range? Like 10.200.0.0/16. Every network of apps gets a small piece of it:", "10.200.0.0/16", check=lambda t: is_range(t))
        new["default-address-pools"] = [{"base": text, "size": 24}]
        extra = ["Networks that are there already keep their addresses."]
    else:
        text = w.ask("Value", "Its web address, like https://mirror.example.com. Leave it empty for none:", " ".join(now.get("registry-mirrors", [])), optional=True, blank="none", check=lambda t: None if re.fullmatch(r"https?://\S+", t) else "It starts with https://")
        new.pop("registry-mirrors", None)
        new.update({"registry-mirrors": [text]} if text else {})
    if new == now:
        ui.say("That is so already.")
        return
    live = now.get("live-restore") and new.get("live-restore")
    # Docker itself only starts the apps again that are set to start with the server. The others that run now would stay off.
    keep = "/var/lib/jpp/docker-running"
    again = (f"install -d -m 755 /var/lib/jpp; docker ps -q > {keep}; systemctl reset-failed docker 2>/dev/null; systemctl restart docker || exit 1; "
             f"[ ! -s {keep} ] || xargs docker start < {keep} >/dev/null 2>&1; rm -f {keep}; true")
    carry_out(ui, "Change the settings of Docker?", [Put(DAEMON, json.dumps(new, indent=2) + "\n", "644"), Run(f"! dockerd --help | grep -q -e --validate || dockerd --validate --config-file={DAEMON} 2>&1", show=f"dockerd --validate --config-file={DAEMON}"), Run(again, undo=again, timeout=300, show="systemctl restart docker, and start the apps again that run now")],
              "Docker uses it now.", extra + (["Docker restarts. Your apps go on meanwhile."] if live else ["Docker restarts, and so do all apps: they are away for a moment."]), level=1 if live else 2)


def is_ip(text):
    try:
        return bool(ipaddress.ip_address(text))
    except ValueError:
        return False


def is_range(text):
    try:
        net = ipaddress.ip_network(text)
    except ValueError:
        return "Like 10.200.0.0/16"
    return None if net.is_private and net.version == 4 and net.prefixlen <= 20 else "A private range with room, like 10.200.0.0/16 or 172.30.0.0/16"
