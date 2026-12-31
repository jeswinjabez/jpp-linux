"""What each j++ option does.

Every action gets `ui` (the screen) and an optional target taken from the
sentence, like "nginx" in "restart nginx". Changes are logged to history
with the real Linux command and, where possible, the command that undoes it.
"""
import difflib
import os
import re
import shlex

from . import configs, doctor, history, lookonly, report, system
from .steps import ACTIONS, Put, Run, action, carry_out, guided, is_domain, is_name, matches, need, shell, table
from .things import Thing

q = shlex.quote


# ---------- helpers ----------

def _show(ui, title, cmd, root=False, empty="Nothing to show.", things=None):
    code, out = ui.capture(cmd, root=root)
    text = out.strip() or empty
    ui.page(title, text, command=" ".join(cmd), things=things)
    return code


# What people call a service, and what Debian calls it.
CALLED = {"apache": "apache2", "httpd": "apache2", "mysql": "mariadb", "mariadb": "mysql", "postgres": "postgresql", "redis": "redis-server",
          "samba": "smbd", "nfs": "nfs-kernel-server", "sshd": "ssh", "firewall": "ufw", "mail": "postfix", "dns": "systemd-resolved",
          "logs": "systemd-journald", "time": "systemd-timesyncd", "clock": "systemd-timesyncd"}


# How Linux says what a service is doing, and what that means.
DOING = {"dead": "off", "exited": "done", "inactive": "off", "active": "running", "activating": "starting", "deactivating": "stopping",
         "auto-restart": "crashing", "start-pre": "starting", "start-post": "starting", "stop-sigterm": "stopping"}


def _pick_service(ui, title, target=None, only=None):
    if target:
        name = target.removesuffix(".service")
        if system.unit_exists(name):
            return name
        if system.unit_exists(CALLED.get(name.lower(), "?")):
            return CALLED[name.lower()]
        php = [n for n, _, _ in system.list_services() if n.startswith("php")] if name.lower() in ("php", "php-fpm") else []
        if php:
            return php[0]
        ui.say(f"There's no service called {name} here. To see them all, type: show all services", bad=True)
        return None
    rows = system.list_services()
    if only:
        rows = [r for r in rows if r[1] in only]
    if not rows:
        ui.say("I found no services to pick from.")
        return None
    items = [f"{n:<28} {DOING.get(a, a):<9} {d}" for n, a, d in rows]
    i = ui.choose(title, items, things=[Thing("service", n, state=a) for n, a, _ in rows])
    return None if i is None else rows[i][0]


def _service_do(ui, verb, name):
    code, out = ui.capture(["systemctl", verb, name], root=True)
    for part in system.with_parts(name)[1:] if code == 0 else ():       # one at a time: that is what the role of operator may do
        code, out = ui.capture(["systemctl", "stop" if verb == "stop" else "start", part], root=True)
    if code == 0:
        state = system.is_active(name)
        undo = {"stop": "start", "start": "stop"}.get(verb)
        history.add(f"{verb.capitalize()} {name}", f"sudo systemctl {verb} {name}",
                    undo=[f"systemctl {undo} " + " ".join(map(q, system.with_parts(name)))] if undo else None,
                    undo_what=f"{undo.capitalize()} {name}" if undo else None, root=True)
        ui.say(f"{verb.capitalize()}ed {name}. It is now {state}.".replace("Stoped", "Stopped"))
        if verb == "restart":
            configs.keep_working(name)
    else:
        ui.fail(f"Couldn't {verb} {name}", out.strip() or "systemctl gave no reason.",
                command=f"sudo systemctl {verb} {name}")
        if verb != "stop" and not ui.refused and system.unit_exists(name):
            ui.say(f"{name} didn't {verb}. For the cause and a fix, type: what's wrong with {name}", bad=True)


# ---------- Keep it running › Services ----------

def services_all(ui, target=None):
    name = _pick_service(ui, "All services", target)
    if not name:
        return
    state = system.is_active(name)
    boot = system.is_enabled(name)
    acts = ["Restart", "Stop \u2020", "Start", "Start at boot on or off",
            "Service logs", "What's wrong?"]
    i = ui.choose(f"{name}: {DOING.get(state, state)}, {'starts' if boot == 'enabled' else 'does not start'} with the server", acts, things=Thing("service", name, state=state))
    fn = [services_restart, services_stop, services_start, services_boot,
          ACTIONS["services.logs"], services_wrong]
    if i is not None:
        fn[i](ui, name)


def services_restart(ui, target=None):
    name = _pick_service(ui, "Restart which service?", target)
    if name:
        _service_do(ui, "restart", name)


def services_stop(ui, target=None):
    name = _pick_service(ui, "Stop which service?", target, only={"active", "reloading"})
    if name and not ui.blocked(["systemctl", "stop", name]) and ui.confirm(f"Stop {name}?", [f"This runs: sudo systemctl stop {name}",
                                             "You can undo it with: undo"], 1):
        _service_do(ui, "stop", name)


def services_start(ui, target=None):
    name = _pick_service(ui, "Start which service?", target, only={"inactive", "failed"})
    if name:
        _service_do(ui, "start", name)


def services_boot(ui, target=None):
    name = _pick_service(ui, "Start at boot on or off: which service?", target)
    if not name:
        return
    now, typed = system.is_enabled(name), getattr(ui, "typed", "").lower()
    verb, back = ("disable", "enable") if now == "enabled" else ("enable", "disable")
    want = "disable" if re.search(r"\b(?:don't|do not|not|never|stop|off|disable)\b", typed) else "enable" if re.search(r"\b(?:start|run|on|enable)\b", typed) and re.search(r"\b(?:boot|with the server|every start)\b", typed) and " or off" not in typed else verb
    if want != verb:                    # "start cron at every boot" must not offer to turn it off
        ui.say(f"{name} {'starts with the server already' if want == 'enable' else 'does not start with the server'}.")
        return
    if ui.blocked(["systemctl", verb, name]):
        return
    if not ui.confirm(f"Turn start at boot {'off' if verb == 'disable' else 'on'} for {name}?",
                      [f"Now: {now}", f"This runs: sudo systemctl {verb} {name}"], 1):
        return
    code, out = ui.capture(["systemctl", verb, name], root=True)
    if code == 0:
        history.add(f"Start at boot {verb}d for {name}", f"sudo systemctl {verb} {name}",
                    undo=[f"systemctl {back} {q(name)}"], undo_what=f"{back} {name}", root=True)
        ui.say(f"Done. {name} start at boot is now {system.is_enabled(name)}.")
    else:
        ui.fail("That didn't work", out)


def services_failed(ui, target=None):
    names = system.failed_services()
    if not names:
        ui.say("No services have failed.")
        return
    i = ui.choose("Failed services", names, things=[Thing("service", n, state="failed") for n in names])
    if i is not None:
        services_wrong(ui, names[i])


def services_wrong(ui, target=None):
    doctor.whats_wrong(ui, target)


# ---------- Keep it running › Processes ----------

def _ps(sort):
    code, out = system.run(["ps", "-eo", "pid,user,%cpu,%mem,comm", f"--sort=-{sort}"])
    return out.splitlines()


def _pick_process(ui, title, target=None):
    if not target:
        target = ui.ask("Which program? Type part of its name:")
    if not target:
        return None
    code, out = system.run(["ps", "-eo", "pid,user,%cpu,%mem,args", "--sort=-%cpu"])
    rows = [l for l in out.splitlines()[1:] if target.lower() in l.lower()
            and "ps -eo" not in l]
    if not rows:
        ui.say(f"No running program matches {target}.")
        return None
    i = ui.choose(title, [r.strip()[:150] for r in rows], things=[Thing("process", r.split()[0], title=f"{os.path.basename(r.split()[4])} (number {r.split()[0]})", program=os.path.basename(r.split()[4])) for r in rows])
    return None if i is None else rows[i].split()[0]


def proc_find(ui, target=None):
    _pick_process(ui, "Matching programs", target)


def _signal(ui, target, sig, word):
    pid = _pick_process(ui, f"{word} which program?", target)
    if not pid:
        return
    code, cmdline = system.run(["ps", "-o", "args=", "-p", pid])
    lines = [f"Program: {cmdline.strip()[:100]}", f"This runs: kill -{sig} {pid}"]
    if sig == "KILL":
        lines.append("Unsaved work in that program is lost.")
    if not ui.confirm(f"{word} process {pid}?", lines, 1):
        return
    code, out = ui.capture(["kill", f"-{sig}", pid])
    if code != 0:
        code, out = ui.capture(["kill", f"-{sig}", pid], root=True)
    if code == 0:
        history.add(f"{word} process {pid} ({cmdline.strip()[:40]})", f"kill -{sig} {pid}")
        ui.say(f"Told process {pid} to close." if sig == "TERM" else f"Closed process {pid}.")
    else:
        ui.fail("That didn't work", out)


def proc_close(ui, target=None):
    _signal(ui, target, "TERM", "Close")


def proc_kill(ui, target=None):
    _signal(ui, target, "KILL", "Force close")


def proc_top(ui, target=None):
    locked = ui.lock.locked            # look-only mode: without the keys that close programs
    if system.have("htop"):
        ui.interactive("htop --readonly" if locked else "htop", wait=False)
    else:
        ui.interactive("top -s" if locked else "top", wait=False)


# ---------- Files and storage › Disks ----------


# ---------- Keep it running › Updates and software ----------

def updates_check(ui, target=None):
    note = ""
    if ui.lock.locked or not ui.can_admin():
        note = "This is what the last check found. Only an admin can check for newer ones.\n\n"
    else:
        ui.say("Checking for new updates...")
        code, out = ui.capture(["apt-get", "update", "-q"], root=True, timeout=300)
        ui.say("")
        if code != 0:
            ui.fail("Couldn't check for new updates", out, "sudo apt update")
            return
    code, up = system.run(["apt", "list", "--upgradable"], plain=True, timeout=60)
    rows = re.findall(r"(?m)^([^/\s]+)/(\S+) (\S+) .*from: ([^\]]+)\]", up)
    text = "Everything is up to date."
    if rows:
        text = table([(n, old, new, "security" if "security" in where else "") for n, where, new, old in rows], ["Package", "Now", "New", ""], of=lambda r: Thing("update", r[0], security=bool(r[3]))) + \
            "\n\nTo install them, type: install all updates"
    ui.page("Updates waiting", note + text, status=[(f"{waiting(len(rows))} waiting", "warn")] if rows else "health")


def waiting(n):
    return f"{n} update{'s are' if n != 1 else ' is'}"


# Some packages ask something of their own, in Debian's words.
BLUE = "If a blue screen from Debian asks something you don't know: Tab goes to <Ok>, and Enter takes the usual answer.\n"


def updates_install(ui, target=None):
    code, up = system.run(["apt", "list", "--upgradable"], plain=True, timeout=60)
    n = len([l for l in up.splitlines() if "/" in l and "[" in l])
    if not ui.confirm("Install all updates?", [f"{waiting(n)} waiting (from the last check).",
                                              "This runs: sudo apt update && sudo apt upgrade",
                                              "apt shows the list and asks once more. Services that use something new restart for a moment."], 1):
        return
    if ui.interactive("export NEEDRESTART_MODE=a; apt-get update && apt-get upgrade", root=True, note=BLUE) == 0:
        history.add("Installed updates", "sudo apt update && sudo apt upgrade", root=True)


def _package_name(ui, target, question):
    name = target or ui.ask(question)
    if name and not re.fullmatch(r"[a-z0-9][a-z0-9+.\-]*", name):
        ui.say("That doesn't look like a package name.", bad=True)
        return None
    return name


def updates_add(ui, target=None):
    name = _package_name(ui, target, "Which software? (like htop)")
    if not name:
        return
    if system.installed(name):
        ui.say(f"{name} is already installed.")
        return
    code = ui.interactive(f"export NEEDRESTART_MODE=a; apt install {q(name)}", root=True, note=BLUE)
    if code == 0 and system.installed(name):
        history.add(f"Installed {name}", f"sudo apt install {name}",
                    undo=[f"apt-get remove -y {q(name)}"], undo_what=f"Remove {name}", root=True)


def updates_remove(ui, target=None):
    name = _package_name(ui, target, "Which software should I remove?")
    if not name:
        return
    if not system.installed(name):
        ui.say(f"{name} isn't installed.")
        return
    if ui.blocked(["apt", "remove", name]):
        return
    if not ui.confirm(f"Remove {name}?", [f"This runs: sudo apt remove {name}",
                                          "Its settings stay, so undo can put it back."], 1):
        return
    code = ui.interactive(f"apt remove {q(name)}", root=True)
    if code == 0 and not system.installed(name):
        history.add(f"Removed {name}", f"sudo apt remove {name}",
                    undo=[f"apt-get install -y {q(name)}"], undo_what=f"Install {name} again", root=True)


def updates_find(ui, target=None):
    word = target or ui.ask("Find software by name or word:")
    if word:
        _show(ui, f"Software matching {word}", ["apt-cache", "search", word], empty=f"Nothing in Debian's software is called {word}, or has it in its description.",
              things=lambda ln: Thing("package", ln.split(" - ")[0].strip()) if " - " in ln else None)


def updates_clean(ui, target=None):
    if ui.confirm("Clean up old packages?", ["This runs: sudo apt autoremove",
                                             "apt shows what it removes and asks once more."], 1):
        if ui.interactive("apt autoremove", root=True) == 0:
            history.add("Cleaned up old packages", "sudo apt autoremove", root=True)


# ---------- Keep it running › Logs, alerts, jobs, system ----------


def logs_live(ui, target=None):
    ui.interactive("journalctl -f -n 30", root=True, wait=True,
                   note="Press Ctrl+C to stop the live log.")


def logs_search(ui, target=None):
    word = target or ui.ask("Search the logs for:")
    if word:
        _show(ui, f"Log lines with {word}, newest first", ["journalctl", "-q", "--no-pager", "-r", "-n", "300", "-g", re.escape(word)], root=True,
              empty=f"No log line has {word} in it.", things=upkeep_line)


def upkeep_line(text):
    from .upkeep import log_line
    return log_line(text)


def logs_boot(ui, target=None):
    _show(ui, "Logs since the last start", ["journalctl", "-b", "-n", "400", "--no-pager"], root=True, things=upkeep_line)


def logs_kernel(ui, target=None):
    _show(ui, "Kernel and hardware messages", ["journalctl", "-k", "-n", "300", "--no-pager"], root=True, things=upkeep_line)


def alerts_current(ui, target=None):
    ok, problems, disk, mem = system.health()
    if ok:
        ui.say(f"All good. Disk {disk}%, memory {mem}%.")
        return
    ui.open_fixes(problems)


def sys_poweroff(ui, target=None):
    if ui.confirm("Shut down the server now?", ["j++ can't switch it on again. Do that where the server runs.",
                                                "This runs: sudo systemctl poweroff"], 1):
        ui.capture(["systemctl", "poweroff"], root=True)


# ---------- Websites (nginx) ----------

def _need_nginx(ui):
    ws = system.web_server()
    if ws == "nginx":
        return True
    if ws == "apache2":
        ui.say("This server uses Apache, and this job works only with nginx. For what works here, type: show apache sites", bad=True)
        return False
    return need(ui, "nginx", "No web server is installed yet. nginx is the one that j++ works with.", "nginx")


def _nginx_test(ui):
    ok, out = configs.check("nginx", lambda cmd: ui.capture(cmd, root=True))
    return bool(ok), out or "nginx isn't installed."


def _reload(ui):
    return ui.capture(["systemctl", "try-reload-or-restart", "nginx"], root=True)


def _pick_site(ui, title, target=None):
    sites = system.nginx_sites()
    if target:
        for s in sites:
            if s[0] == target or target in system.site_values(s[2], "server_name"):
                return s
    if not sites:
        ui.say("There are no sites yet. Try: add a site")
        return None
    i = ui.choose(title, [f"{n:<24} {'on ' if on else 'off'}  {' '.join(system.site_values(p, 'server_name'))}"
                          for n, on, p in sites], things=[Thing("site", n) for n, _, _ in sites])
    return None if i is None else sites[i]


def sites_all(ui, target=None):
    if not _need_nginx(ui):
        return
    s = _pick_site(ui, "All sites (on or off)", target)
    if not s:
        return
    acts = [("Turn it off" if s[1] else "Turn it on", "sites.toggle"), ("Open its folder", "sites.folder"),
            ("Edit its settings", "sites.settings"), ("Logs", "sites.logs"), ("Test it", "sites.test"),
            ("Free HTTPS certificate", "sites.https"), ("Ask for a password", "sites.protect"),
            ("Show a \"back soon\" page", "sites.pause"), ("Remove it", "sites.remove")]
    i = ui.choose(f"{s[0]}: {'on' if s[1] else 'off'}", [a for a, _ in acts], things=Thing("site", s[0]))
    if i is not None:
        ACTIONS[acts[i][1]](ui, s[0])


SITE_TEMPLATE = """server {{
    listen 80;
    server_name {domain};
    root {root};
    index index.html index.htm index.php;

    access_log /var/log/nginx/{name}.access.log;
    error_log /var/log/nginx/{name}.error.log;

    location / {{
        try_files $uri $uri/ =404;
    }}
}}
"""


is_plain_path = matches(r"/[\w./-]+", "Give the whole path, like /var/www/shop, without spaces.")


@guided("Add a site", "Short name", "Domain", "Folder")
def sites_add(ui, w, target=None, **said):
    if not _need_nginx(ui):
        return
    name = w.ask("Short name", "Short name for the site, like shop:", given=said.get("site") or target,
                 check=lambda t: is_name(t) or (f"There's already a site called {t}."
                                                if os.path.exists(f"/etc/nginx/sites-available/{t}") else None))
    domain = w.ask("Domain", "Domain people type (_ for any):", name if "." in name else name and f"{name}.local", given=said.get("domain"),
                   check=lambda t: next((is_domain(d) for d in t.split() if d != "_" and is_domain(d)), None))
    root = w.ask("Folder", "Folder for its files:", name and f"/var/www/{name}", check=is_plain_path)
    page = f"<!doctype html><title>{name}</title><h1>{name} works</h1><p>Made with j++.</p>\n"
    path, link = f"/etc/nginx/sites-available/{name}", f"/etc/nginx/sites-enabled/{name}"
    plan = [Put(path, SITE_TEMPLATE.format(name=name, domain=domain, root=root)), Run(f"mkdir -p {q(root)}")]
    if not os.path.exists(os.path.join(root, "index.html")):
        plan.append(Put(os.path.join(root, "index.html"), page))
    carry_out(ui, f"Add the site {name}?", plan + [
        Run(f"ln -s {q(path)} {q(link)}", undo=f"rm -f {q(link)}"), Run("nginx -t"),
        Run("systemctl try-reload-or-restart nginx", undo="systemctl try-reload-or-restart nginx")],
        f"The site {name} is on. Next: test site {name}",
        [f"{name} answers to {domain}. Its files go in {root}" + (", with a sample page to start." if len(plan) > 2 else ".")],
        undo_what=f"Remove the site {name}")


def sites_toggle(ui, target=None):
    if not _need_nginx(ui):
        return
    s = _pick_site(ui, "Turn which site on or off?", target)
    if not s:
        return
    name, on, path = s
    link = f"/etc/nginx/sites-enabled/{name}"
    if on:
        cmd, undo, word = ["rm", "-f", link], f"ln -sf {q(path)} {q(link)}", "off"
    else:
        cmd, undo, word = ["ln", "-sf", path, link], f"rm -f {q(link)}", "on"
    if not ui.confirm(f"Turn {name} {word}?", [f"This runs: sudo {' '.join(cmd)}",
                                               "then checks the settings and reloads nginx."], 1):
        return
    code, out = ui.capture(cmd, root=True)
    if code != 0:
        ui.fail(f"Couldn't turn {name} {word}", out, "sudo " + " ".join(cmd))
        return
    ok, test = _nginx_test(ui)
    if not ok:
        ui.capture(["sh", "-c", undo], root=True)
        ui.fail("That would break nginx, so I put it back", test, "sudo nginx -t")
        return
    _reload(ui)
    history.add(f"Turned site {name} {word}", "sudo " + " ".join(cmd) + "; reload nginx",
                undo=[undo, "systemctl try-reload-or-restart nginx"],
                undo_what=f"Turn {name} {'on' if word == 'off' else 'off'}", root=True)
    ui.say(f"{name} is now {word}.")


def edit_settings(ui, path, what, service=None, line=None):
    """Edit a settings file safely: copy, edit, preview the change, check, save, undo."""
    code, old = ui.capture(["cat", path], root=True)
    if code != 0:
        ui.fail(f"Couldn't read {path}", old)
        return
    if not ui.may_change(f"edit {path}"):
        return
    editor = configs.free_editor()
    os.makedirs(history.DIR, exist_ok=True)
    tmp = os.path.join(history.DIR, "edit-" + os.path.basename(path))
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(old)
    at = f"+{line} " if line and re.match(r"(nano|vi|vim|nvim|micro|emacs)\b", os.path.basename(editor)) else ""
    ui.interactive(f"{editor} {at}{q(tmp)}", wait=False)
    with open(tmp) as f:
        new = f.read()
    os.unlink(tmp)
    if new == old:
        ui.say("No changes, so nothing was saved.")
        return
    diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(), "before", "after", lineterm=""))
    checks = configs.KNOWN.get(configs.known_name(service or ""), (None, None))[1]
    if not ui.confirm(f"Save these changes to {what}?", ["Preview (- removed, + added):", ""] + diff +
                      ["", f"I check the settings before {service} uses them, and you can undo." if checks else
                       "You can undo this."], 1):
        ui.say("Not saved.")
        return
    code, out, back = doctor.write_file(ui, path, new)
    if code != 0:
        ui.fail(f"Couldn't save {path}", out)
        return
    ok, out = configs.check(service or "", lambda cmd: ui.capture(cmd, root=True))
    if ok is False:
        for c in back:
            ui.capture(["sh", "-c", c], root=True)
        ui.fail("The settings had a mistake, so I put the old ones back", out, " ".join(checks))
        return
    use = f"systemctl try-reload-or-restart {q(service)}" if service else "true"
    if service:
        failed = system.is_active(service) != "active"
        verb = "restart" if failed or service != "nginx" else "try-reload-or-restart"
        if failed:
            ui.capture(["systemctl", "reset-failed", service], root=True)
        code, out = ui.capture(["systemctl", verb, service], root=True)
        if code != 0:
            ui.fail(f"Saved, but {service} doesn't start", out)
    history.add(f"Edited {what}", f"edit {path}" + (f"; restart {service}" if service else ""),
                undo=back + [use], undo_what=f"Put back the old {what}", root=True)
    if code == 0:
        ui.say(f"Saved{f' and {service} uses it now' if service else ''}. Type undo to put the old version back.")


def sites_settings(ui, target=None):
    s = _pick_site(ui, "Settings for which site?", target)
    if s:
        edit_settings(ui, s[2], f"settings of {s[0]}", "nginx")


def sites_logs(ui, target=None):
    from . import websites
    s = _pick_site(ui, "Logs for which site?", target)
    if not s:
        return
    logs = [v for v in system.site_values(s[2], "access_log") + system.site_values(s[2], "error_log")
            if v.startswith("/")] or ["/var/log/nginx/access.log", "/var/log/nginx/error.log"]
    parts = []
    for path in logs:
        code, out = ui.capture(["tail", "-n", "40", path], root=True)
        parts.append(f"# {path}\n{out.strip() or 'Empty.'}")
    ui.page(f"Logs for {s[0]}", "\n\n".join(parts), things=websites.log_line)


def web_restart(ui, target=None):
    ws = system.web_server()
    if ws:
        _service_do(ui, "restart", ws)
    else:
        ui.say("No web server is installed.")


def web_stopstart(ui, target=None):
    ws = system.web_server()
    if not ws:
        ui.say("No web server is installed.")
    elif system.is_active(ws) == "active":
        services_stop(ui, ws)
    else:
        _service_do(ui, "start", ws)


def web_reload(ui, target=None):
    ok, out = _nginx_test(ui)
    if not ok:
        ui.fail("The settings have a mistake, so I didn't reload", out, "sudo nginx -t")
        return
    code, out = _reload(ui)
    if code == 0:
        ui.say("Reloaded with no downtime.")
    else:
        ui.fail("Couldn't reload", out)


def web_check(ui, target=None):
    if _need_nginx(ui):
        ok, out = _nginx_test(ui)
        if ok:
            ui.say("The settings look right.")
        else:
            ui.fail("The settings have a mistake", out, "sudo nginx -t")


def web_edit(ui, target=None):
    if _need_nginx(ui):
        edit_settings(ui, "/etc/nginx/nginx.conf", "the main nginx settings", "nginx")


# ---------- Users, networking, security (read-only in this version) ----------


def net_ping(ui, target=None):
    host = target or ui.ask("Ping which address or name?", "debian.org")
    if host:
        code, out = ui.capture(["ping", "-c", "4", "-W", "2", host])
        times = [float(t) for t in re.findall(r"time=([\d.]+)", out)]
        if times:
            text = f"{host} answers, in {sum(times) / len(times):.0f} ms." if len(times) == 4 else f"{host} answered {len(times)} of 4 times, so the connection is not good."
        elif re.search(r"not known|resolution|No address", out):
            text = f"No address was found for {host}. Is it spelled right? To see if names work here, type: test dns"
        else:
            text = f"{host} does not answer. It is off, or it does not answer to ping. Many servers don't."
        ui.page(f"Ping {host}", text + "\n\n" + out.strip(), command=f"ping -c 4 {host}")


def history_undo(ui, target=None):
    i, r = history.last_undoable()
    if r is None:
        ui.say("There's nothing to undo yet.")
        return
    later = [x for x in history.load()[i + 1:] if not x["what"].startswith("Undid: ") and not x.get("undone")]
    undo_entry(ui, i, r, [f"The last thing you did can't be undone: {later[-1]['what'].rstrip('.')}. This is what was done before that.", ""] if later else ())


def undo_entry(ui, i, r, lines=()):
    """Take back one change from the history."""
    if any(ui.blocked(["sh", "-c", c]) for c in r["undo"]):
        return
    back = (r.get("undo_what") or "").removeprefix("Take back: ")
    if not ui.confirm(f"Undo: {r['what'].rstrip('.')}?", list(lines) + [f"Done at {r['time']}."] + ([f"This puts it back: {back}"] if back and back != r["what"] else []) +
                      ["", "It runs:"] + ["    " + ("sudo " if r.get("root") else "") + c for c in r["undo"]], 1):
        return
    for c in r["undo"]:
        code, out = ui.capture(shell(c), root=r.get("root"), timeout=None if "pipefail" in c or "rsync" in c else 900)
        if code != 0:
            ui.fail("Undo stopped part way", out or "the command gave no reason", c)
            return
    history.mark_undone(i)
    history.add(f"Undid: {r['what']}", "; ".join(r["undo"]), root=r.get("root"))
    ui.say(f"Undone: {r['what'].rstrip('.')}.")


for _name, _fn in {
        "services.all": services_all,
        "services.restart": services_restart,
        "services.stop": services_stop,
        "services.start": services_start,
        "services.boot": services_boot,
        "services.failed": services_failed,
        "services.wrong": services_wrong,
        "proc.find": proc_find,
        "proc.close": proc_close,
        "proc.kill": proc_kill,
        "proc.top": proc_top,
        "updates.check": updates_check,
        "updates.install": updates_install,
        "updates.add": updates_add,
        "updates.remove": updates_remove,
        "updates.find": updates_find,
        "updates.clean": updates_clean,
        "logs.live": logs_live,
        "logs.search": logs_search,
        "logs.boot": logs_boot,
        "logs.kernel": logs_kernel,
        "alerts.current": alerts_current,
        "sys.poweroff": sys_poweroff,
        "sites.all": sites_all,
        "sites.add": sites_add,
        "sites.toggle": sites_toggle,
        "sites.settings": sites_settings,
        "sites.logs": sites_logs,
        "web.restart": web_restart,
        "web.stopstart": web_stopstart,
        "web.reload": web_reload,
        "web.check": web_check,
        "web.edit": web_edit,
        "net.ping": net_ping,
        "history.undo": history_undo,
        "report.create": lambda ui, target=None: report.create(ui, target),
        "look.toggle": lookonly.toggle,
}.items():
    action(_name)(_fn)
