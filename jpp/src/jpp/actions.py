"""What each j++ option does.

Every action gets `ui` (the screen) and an optional target taken from the
sentence, like "nginx" in "restart nginx". Changes are logged to history
with the real Linux command and, where possible, the command that undoes it.
"""
import difflib
import os
import re
import shlex
import socket

from . import configs, doctor, files, history, lookonly, report, system

q = shlex.quote


# ---------- helpers ----------

def _show(ui, title, cmd, root=False, empty="Nothing to show."):
    code, out = ui.capture(cmd, root=root)
    text = out.strip() or empty
    ui.page(title, text, command=" ".join(cmd))
    return code


def _pick_service(ui, title, target=None, only=None):
    if target:
        return target.removesuffix(".service")
    rows = system.list_services()
    if only:
        rows = [r for r in rows if r[1] in only]
    if not rows:
        ui.say("I found no services to pick from.")
        return None
    items = [f"{n:<28} {a:<9} {d}" for n, a, d in rows]
    i = ui.choose(title, items, hint="Type a number or part of a name.")
    return None if i is None else rows[i][0]


def _service_do(ui, verb, name):
    code, out = ui.capture(["systemctl", verb, name], root=True)
    if code == 0:
        state = system.is_active(name)
        undo = {"stop": "start", "start": "stop"}.get(verb)
        history.add(f"{verb.capitalize()} {name}", f"sudo systemctl {verb} {name}",
                    undo=[f"systemctl {undo} {q(name)}"] if undo else None,
                    undo_what=f"{undo.capitalize()} {name}" if undo else None, root=True)
        ui.say(f"{verb.capitalize()}ed {name}. It is now {state}.".replace("Stoped", "Stopped"))
        if verb == "restart":
            configs.keep_working(name)
    else:
        ui.fail(f"Couldn't {verb} {name}", out.strip() or "systemctl gave no reason.",
                command=f"sudo systemctl {verb} {name}")
        if verb != "stop" and not ui.refused and system.unit_exists(name):
            ui.say(f"{name} didn't {verb}. For the cause and a fix, type: what's wrong with {name}", bad=True)


# ---------- Upkeep › Services ----------

def services_all(ui, target=None):
    name = _pick_service(ui, "All services", target)
    if not name:
        return
    state = system.is_active(name)
    boot = system.is_enabled(name)
    acts = ["Restart", "Stop \u2020", "Start", "Start at boot on or off",
            "Service logs", "What's wrong?"]
    i = ui.choose(f"{name}: {state}, start at boot: {boot}", acts)
    fn = [services_restart, services_stop, services_start, services_boot,
          services_logs, services_wrong]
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
    now = system.is_enabled(name)
    verb, back = ("disable", "enable") if now == "enabled" else ("enable", "disable")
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


def services_logs(ui, target=None):
    name = _pick_service(ui, "Logs for which service?", target)
    if name:
        _show(ui, f"Logs for {name} (newest last)",
              ["journalctl", "-u", name, "-n", "200", "--no-pager"], root=True)


def services_failed(ui, target=None):
    names = system.failed_services()
    if not names:
        ui.say("No services have failed.")
        return
    i = ui.choose("Failed services", names, hint="Pick one to find out what's wrong")
    if i is not None:
        services_wrong(ui, names[i])


def services_wrong(ui, target=None):
    doctor.whats_wrong(ui, target)


# ---------- Upkeep › Processes ----------

def _ps(sort):
    code, out = system.run(["ps", "-eo", "pid,user,%cpu,%mem,comm", f"--sort=-{sort}"])
    return out.splitlines()


def proc_cpu(ui, target=None):
    ui.page("Top by CPU", "\n".join(_ps("%cpu")[:30]), command="ps -eo pid,user,%cpu,%mem,comm --sort=-%cpu")


def proc_mem(ui, target=None):
    pct = system.memory_percent()
    code, free = system.run(["free", "-h"])
    ui.page(f"Memory {pct}% used", free.strip() + "\n\nTop by memory:\n" +
            "\n".join(_ps("%mem")[:25]), command="free -h; ps --sort=-%mem")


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
    i = ui.choose(title, [r.strip()[:150] for r in rows])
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


def proc_tree(ui, target=None):
    _show(ui, "Process tree", ["ps", "-ejH", "-o", "pid,user,comm"])


def proc_top(ui, target=None):
    locked = ui.lock.locked            # look-only mode: without the keys that close programs
    if system.have("htop"):
        ui.interactive("htop --readonly" if locked else "htop", wait=False)
    else:
        ui.interactive("top -s" if locked else "top", wait=False)


# ---------- Upkeep › Disks ----------

def disks_free(ui, target=None):
    _show(ui, "Free space per disk", ["df", "-h", "-x", "tmpfs", "-x", "devtmpfs"])


def disks_biggest(ui, target=None):
    folder = target if target and target.startswith("/") else None
    if not folder:
        folder = ui.ask("Which folder? (Enter for the whole disk, /)", "/") or "/"
    ui.say("Measuring folders, this can take a moment...")
    code, out = ui.capture(["du", "-xh", "--max-depth=1", folder], root=True, timeout=300)
    rows = [l for l in out.splitlines() if "\t" in l]

    def size(l):
        n = l.split("\t")[0]
        mult = {"K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}.get(n[-1], 1)
        try:
            return float(n.rstrip("KMGT")) * mult
        except ValueError:
            return 0
    rows.sort(key=size, reverse=True)
    ui.page(f"Biggest folders in {folder}", "\n".join(rows[:30]) or out,
            command=f"sudo du -xh --max-depth=1 {folder}")


def disks_list(ui, target=None):
    _show(ui, "Disks and partitions", ["lsblk", "-o", "NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS"])


def disks_swap(ui, target=None):
    code, a = system.run(["swapon", "--show"])
    code, b = system.run(["free", "-h"])
    ui.page("Swap", (a.strip() or "No swap is turned on.") + "\n\n" + b.strip(),
            command="swapon --show; free -h")


# ---------- Upkeep › Updates and software ----------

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
    rows = [l for l in up.splitlines() if "/" in l and "[" in l]
    text = (f"{len(rows)} updates waiting.\n\n" + "\n".join(rows)) if rows else "Everything is up to date."
    ui.page("Updates waiting", note + text, command="sudo apt update; apt list --upgradable")


def updates_install(ui, target=None):
    code, up = system.run(["apt", "list", "--upgradable"], plain=True, timeout=60)
    n = len([l for l in up.splitlines() if "/" in l and "[" in l])
    if not ui.confirm("Install all updates?", [f"{n} updates are waiting (from the last check).",
                                              "This runs: sudo apt update && sudo apt upgrade",
                                              "apt shows the list and asks once more."], 1):
        return
    if ui.interactive("apt-get update && apt-get upgrade", root=True) == 0:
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
    code = ui.interactive(f"apt install {q(name)}", root=True)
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
        _show(ui, f"Software matching {word}", ["apt-cache", "search", word])


def updates_installed(ui, target=None):
    code, out = system.run(["dpkg-query", "-W", "-f", "${Package}\t${Version}\n"])
    rows = out.splitlines()
    ui.page(f"{len(rows)} packages installed", out, command="dpkg-query -W")


def updates_sources(ui, target=None):
    texts = []
    d = "/etc/apt/sources.list.d"
    extra = [os.path.join(d, f) for f in sorted(os.listdir(d))] if os.path.isdir(d) else []
    for path in ["/etc/apt/sources.list"] + extra:
        try:
            with open(path) as f:
                texts.append(f"# {path}\n" + f.read().strip())
        except OSError:
            pass
    ui.page("Software sources", "\n\n".join(texts) or "No sources found.")


def updates_clean(ui, target=None):
    if ui.confirm("Clean up old packages?", ["This runs: sudo apt autoremove",
                                             "apt shows what it removes and asks once more."], 1):
        if ui.interactive("apt autoremove", root=True) == 0:
            history.add("Cleaned up old packages", "sudo apt autoremove", root=True)


# ---------- Upkeep › Logs, alerts, jobs, system ----------

def logs_errors(ui, target=None):
    _show(ui, "Recent errors (today)", ["journalctl", "-p", "err", "--since", "today",
                                         "--no-pager"], root=True, empty="No errors today.")


def logs_live(ui, target=None):
    ui.interactive("journalctl -f -n 30", root=True, wait=True,
                   note="Press Ctrl+C to stop the live log.")


def logs_search(ui, target=None):
    word = ui.ask("Search the logs for:")
    if word:
        _show(ui, f"Log lines with {word}", ["journalctl", "--no-pager", "-n", "300",
                                              "-g", word], root=True, empty="No lines match.")


def logs_boot(ui, target=None):
    _show(ui, "Logs since the last start", ["journalctl", "-b", "-n", "400", "--no-pager"], root=True)


def logs_kernel(ui, target=None):
    _show(ui, "Kernel and hardware messages", ["journalctl", "-k", "-n", "300", "--no-pager"], root=True)


def alerts_current(ui, target=None):
    ok, problems, disk, mem = system.health()
    if ok:
        ui.say(f"All good. Disk {disk}%, memory {mem}%.")
        return
    ui.open_fixes(problems)


def jobs_list(ui, target=None):
    code, timers = system.run(["systemctl", "list-timers", "--all", "--no-pager"])
    code, cron = system.run(["crontab", "-l"])
    ui.page("Scheduled jobs", "Timers:\n" + timers.strip() + "\n\nYour cron jobs:\n" +
            (cron.strip() if code == 0 else "None."), command="systemctl list-timers; crontab -l")


def sys_time(ui, target=None):
    _show(ui, "Date and time", ["timedatectl"])


def sys_reboot(ui, target=None):
    if ui.confirm("Restart the server now?", ["Everyone connected is cut off.",
                                              "This runs: sudo systemctl reboot"], 1):
        ui.capture(["systemctl", "reboot"], root=True)


def sys_poweroff(ui, target=None):
    if ui.confirm("Shut down the server now?", ["j++ can't switch it on again. Do that where the server runs.",
                                                "This runs: sudo systemctl poweroff"], 1):
        ui.capture(["systemctl", "poweroff"], root=True)


def sys_hardware(ui, target=None):
    code, cpu = system.run(["lscpu"])
    code, mem = system.run(["free", "-h"])
    ui.page("Hardware", cpu.strip() + "\n\n" + mem.strip(), command="lscpu; free -h")


def sys_kernel(ui, target=None):
    _show(ui, "Kernel version", ["uname", "-a"])


# ---------- Websites (nginx) ----------

def _need_nginx(ui):
    ws = system.web_server()
    if ws == "nginx":
        return True
    if ws == "apache2":
        ui.say("This test version manages nginx. Apache shows status only.")
        return False
    if ui.confirm("No web server is installed. Install nginx?",
                  ["This runs: sudo apt install nginx"], 1):
        web_install(ui)
        return system.web_server() == "nginx"
    return False


def web_install(ui, target=None):
    if system.installed("nginx"):
        ui.say("nginx is already installed.")
        return
    code = ui.interactive("apt install nginx", root=True)
    if code == 0 and system.installed("nginx"):
        history.add("Installed nginx", "sudo apt install nginx",
                    undo=["apt-get remove -y nginx"], undo_what="Remove nginx", root=True)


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
                          for n, on, p in sites])
    return None if i is None else sites[i]


def sites_all(ui, target=None):
    if not _need_nginx(ui):
        return
    s = _pick_site(ui, "All sites (on or off)")
    if not s:
        return
    acts = ["Turn on or off \u2020", "Open the site's folder", "Site settings \u2020",
            "Site logs", "Test the site"]
    i = ui.choose(f"{s[0]}: {'on' if s[1] else 'off'}", acts)
    fn = [sites_toggle, sites_folder, sites_settings, sites_logs, sites_test]
    if i is not None:
        fn[i](ui, s[0])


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


def sites_add(ui, target=None):
    if not _need_nginx(ui):
        return
    name = target or ui.ask("Short name for the site (like shop):")
    if not name:
        return
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
        ui.say("Use letters, numbers, dots and dashes only.", bad=True)
        return
    if os.path.exists(f"/etc/nginx/sites-available/{name}"):
        ui.say(f"A site called {name} already exists.", bad=True)
        return
    domain = ui.ask("Domain (type _ for any name):", f"{name}.local")
    if not domain:
        return
    if not re.fullmatch(r"[\w.*-]+(\s+[\w.*-]+)*", domain):
        ui.say("That doesn't look like a domain name.", bad=True)
        return
    root = ui.ask("Folder for its files:", f"/var/www/{name}")
    if not root:
        return
    if not re.fullmatch(r"/[\w./-]+", root):
        ui.say("Give the whole path, like /var/www/shop, without spaces.", bad=True)
        return
    conf = SITE_TEMPLATE.format(name=name, domain=domain, root=root)
    if not ui.confirm(f"Add the site {name}?",
                      [f"New file /etc/nginx/sites-available/{name}:", ""] + conf.splitlines() +
                      ["", f"Also makes {root} with a sample page, turns the site on,",
                       "checks the settings and reloads nginx. You can undo it."], 1):
        return
    page = f"<!doctype html><title>{name}</title><h1>{name} works</h1><p>Made with j++.</p>\n"
    steps = [
        (["tee", f"/etc/nginx/sites-available/{name}"], conf),
        (["mkdir", "-p", root], None),
    ]
    for cmd, data in steps:
        code, out = ui.capture(cmd, root=True, input_text=data)
        if code != 0:
            ui.fail("Couldn't add the site", out)
            return
    if not os.path.exists(os.path.join(root, "index.html")):
        ui.capture(["tee", os.path.join(root, "index.html")], root=True, input_text=page)
    ui.capture(["ln", "-sf", f"/etc/nginx/sites-available/{name}",
                f"/etc/nginx/sites-enabled/{name}"], root=True)
    ok, out = _nginx_test(ui)
    undo = [f"rm -f /etc/nginx/sites-enabled/{q(name)}",
            f"mv /etc/nginx/sites-available/{q(name)} /tmp/jpp-removed-{q(name)}",
            "systemctl try-reload-or-restart nginx"]
    if not ok:
        for c in undo[:2]:
            ui.capture(["sh", "-c", c], root=True)
        ui.fail("nginx refused the new settings, so I put things back", out, "sudo nginx -t")
        return
    _reload(ui)
    history.add(f"Added site {name}", f"create /etc/nginx/sites-available/{name}; ln -s; reload nginx",
                undo=undo, undo_what=f"Remove the site {name}", root=True)
    ui.say(f"Added {name}. Try: test a site")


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


def sites_folder(ui, target=None):
    s = _pick_site(ui, "Which site's folder?", target)
    if s:
        roots = system.site_values(s[2], "root") or ["/var/www/html"]
        _show(ui, f"Files in {roots[0]}", ["ls", "-la", roots[0]])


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


def sites_https(ui, target=None):
    if not _need_nginx(ui):
        return
    if not system.have("certbot"):
        if not ui.confirm("Free HTTPS needs certbot. Install it?",
                          ["This runs: sudo apt install certbot python3-certbot-nginx",
                           "The domain must point to this server and port 80 must be open."], 1):
            return
        if ui.interactive("apt install certbot python3-certbot-nginx", root=True) != 0:
            return
    s = _pick_site(ui, "HTTPS for which site?", target)
    if not s:
        return
    domains = [d for d in system.site_values(s[2], "server_name") if d != "_" and "." in d]
    if not domains:
        ui.say("This site has no real domain name yet, so a certificate can't be issued.", bad=True)
        return
    if ui.confirm(f"Get a free certificate for {', '.join(domains)}?",
                  ["certbot changes the site file and asks a few questions.",
                   "This runs: sudo certbot --nginx -d " + " -d ".join(domains)], 1) and \
            ui.interactive("certbot --nginx " + " ".join(f"-d {q(d)}" for d in domains), root=True) == 0:
        history.add(f"HTTPS for {s[0]}", "sudo certbot --nginx -d " + " -d ".join(domains), root=True)


def sites_logs(ui, target=None):
    s = _pick_site(ui, "Logs for which site?", target)
    if not s:
        return
    logs = [v for v in system.site_values(s[2], "access_log") + system.site_values(s[2], "error_log")
            if v.startswith("/")] or ["/var/log/nginx/access.log", "/var/log/nginx/error.log"]
    parts = []
    for path in logs:
        code, out = ui.capture(["tail", "-n", "40", path], root=True)
        parts.append(f"# {path}\n{out.strip() or 'Empty.'}")
    ui.page(f"Logs for {s[0]}", "\n\n".join(parts))


def sites_test(ui, target=None):
    import urllib.request
    import urllib.error
    site = None
    if not target:
        site = _pick_site(ui, "Test which site?") if system.nginx_sites() else None
    else:
        site = next((x for x in system.nginx_sites() if x[0] == target), None)
    if site:
        names = system.site_values(site[2], "server_name")
        host = next((n for n in names if n != "_"), "localhost")
    else:
        host = re.sub(r"^https?://", "", target or "localhost").split("/")[0]
    url = target if target and re.match(r"https?://", target) else f"http://{host}/"
    lines, good = [], False
    for what, try_url, headers in (("From the outside", url, {}),
                                   ("On this server", "http://127.0.0.1/", {"Host": host})):
        try:
            req = urllib.request.Request(try_url, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=8) as r:
                lines.append(f"{what}: works. {try_url} answered {r.status} {r.reason}, {len(r.read())} bytes")
                good = True
        except urllib.error.HTTPError as e:
            lines.append(f"{what}: it answers, but with an error. {try_url} said {e.code} {e.reason}")
        except Exception as e:
            lines.append(f"{what}: doesn't load. {try_url}: {getattr(e, 'reason', e)}")
    if not good:
        lines += ["", "For the cause, type: what's wrong with my site"]
    ui.page(f"Test {host}", "\n".join(lines))


def web_status(ui, target=None):
    ws = system.web_server()
    if not ws:
        ui.say("No web server is installed. Try: install web server")
        return
    _show(ui, f"{ws} status", ["systemctl", "status", ws, "--no-pager"])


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


def web_errorlog(ui, target=None):
    _show(ui, "Web server errors (newest last)", ["tail", "-n", "80", "/var/log/nginx/error.log"],
          root=True, empty="No errors.")


def https_list(ui, target=None):
    if not system.have("certbot"):
        ui.say("certbot isn't installed, so there are no free certificates yet.")
        return
    _show(ui, "Certificates", ["certbot", "certificates"], root=True)


def https_renew(ui, target=None):
    if ui.confirm("Renew certificates now?", ["This runs: sudo certbot renew"], 1):
        _show(ui, "Renew", ["certbot", "renew"], root=True)


def https_test(ui, target=None):
    _show(ui, "Test renewal (nothing changes)", ["certbot", "renew", "--dry-run"], root=True)


def domains_list(ui, target=None):
    rows = []
    for n, on, p in system.nginx_sites():
        rows.append(f"{n:<20} {'on ' if on else 'off'}  {' '.join(system.site_values(p, 'server_name'))}")
    ui.page("Domains on this server", "\n".join(rows) or "No sites yet.")


def domains_check(ui, target=None):
    name = target or ui.ask("Which domain?")
    if not name:
        return
    try:
        theirs = sorted({a[4][0] for a in socket.getaddrinfo(name, None)})
    except socket.gaierror:
        ui.say(f"{name} doesn't resolve to any address yet.", bad=True)
        return
    code, out = system.run(["hostname", "-I"])
    mine = out.split()
    hit = set(theirs) & set(mine)
    ui.page(f"Does {name} point here?",
            f"{name} points to: {', '.join(theirs)}\nThis server's addresses: {', '.join(mine)}\n\n" +
            ("Yes, it points here." if hit else
             "No match. If the server is behind a router (like a UTM VM), that can be expected."))


def sitelogs_access(ui, target=None):
    _show(ui, "Recent visits", ["tail", "-n", "60", "/var/log/nginx/access.log"], root=True, empty="No visits yet.")


def sitelogs_live(ui, target=None):
    ui.interactive("tail -f /var/log/nginx/access.log /var/log/nginx/error.log", root=True,
                   note="Press Ctrl+C to stop.")


def sitelogs_search(ui, target=None):
    word = ui.ask("Search site logs for:")
    if word:
        _show(ui, f"Site log lines with {word}", ["grep", "-rhiF", "--", word, "/var/log/nginx/"],
              root=True, empty="No lines match.")


def sitelogs_top(ui, target=None):
    code, out = ui.capture(["cat", "/var/log/nginx/access.log"], root=True)
    counts = {}
    for line in out.splitlines():
        m = re.search(r'"[A-Z]+ (\S+)', line)
        if m:
            counts[m.group(1)] = counts.get(m.group(1), 0) + 1
    top = sorted(counts.items(), key=lambda kv: -kv[1])[:25]
    ui.page("Top pages", "\n".join(f"{c:>7}  {p}" for p, c in top) or "No visits yet.")


# ---------- Users, networking, security (read-only in this version) ----------

def users_list(ui, target=None):
    rows = []
    with open("/etc/passwd") as f:
        for line in f:
            p = line.strip().split(":")
            if len(p) >= 7 and (int(p[2]) >= 1000 or p[2] == "0") and p[0] != "nobody":
                rows.append(f"{p[0]:<16} {p[4].split(',')[0]:<24} {p[5]:<20} {p[6]}")
    ui.page("People", "\n".join(rows))


def users_who(ui, target=None):
    _show(ui, "Logged in now", ["who"], empty="Nobody else is logged in.")


def net_ip(ui, target=None):
    _show(ui, "Current addresses", ["ip", "-br", "addr"])


def net_links(ui, target=None):
    _show(ui, "Network cards", ["ip", "-br", "link"])


def net_routes(ui, target=None):
    _show(ui, "Gateway and routes", ["ip", "route"])


def net_hostname(ui, target=None):
    _show(ui, "Server name", ["hostnamectl"])


def net_dns(ui, target=None):
    if system.have("resolvectl"):
        code, out = system.run(["resolvectl", "dns"])
        if code == 0:
            ui.page("DNS servers", out)
            return
    with open("/etc/resolv.conf") as f:
        ui.page("DNS servers", f.read())


def net_lookup(ui, target=None):
    name = target or ui.ask("Look up which name?")
    if name:
        _show(ui, f"Look up {name}", ["getent", "ahosts", name], empty=f"{name} didn't resolve.")


def net_ports(ui, target=None):
    _show(ui, "Open ports and what listens on each", ["ss", "-tulpn"], root=True)


def net_port(ui, target=None):
    port = target if target and target.isdigit() else ui.ask("Which port number?")
    if port and port.isdigit():
        code, out = ui.capture(["ss", "-tulpn", f"sport = :{port}"], root=True)
        lines = out.strip().splitlines()
        ui.page(f"Port {port}", out if len(lines) > 1 else f"Nothing is using port {port}.")


def net_ping(ui, target=None):
    host = target or ui.ask("Ping which address or name?", "debian.org")
    if host:
        _show(ui, f"Ping {host}", ["ping", "-c", "4", "-W", "2", host])


def sec_ssh(ui, target=None):
    name = "ssh" if system.unit_exists("ssh") else "sshd"
    _show(ui, "Remote login (SSH)", ["systemctl", "status", name, "--no-pager"],
          empty="SSH isn't installed. Install it with: install openssh-server")


def sec_last(ui, target=None):
    if system.have("last"):
        _show(ui, "Recent logins", ["last", "-n", "30"])
    else:
        _show(ui, "Recent logins", ["journalctl", "-u", "ssh", "-g", "Accepted", "-n", "50", "--no-pager"],
              root=True, empty="No logins recorded.")


def sec_failed(ui, target=None):
    _show(ui, "Failed logins", ["journalctl", "-g", "Failed password|authentication failure",
                                "-n", "60", "--no-pager"], root=True, empty="No failed logins found.")


def history_show(ui, target=None):
    rows = history.load()
    lines = []
    for r in reversed(rows[-200:]):
        mark = " (undone)" if r.get("undone") else (" (can undo)" if r.get("undo") else "")
        lines.append(f"{r['time']}  {r['what']}{mark}\n                     $ {r['command']}")
    ui.page("Everything done in j++ (newest first)", "\n".join(lines) or "Nothing yet.")


def history_undo(ui, target=None):
    i, r = history.last_undoable()
    if r is None:
        ui.say("There's nothing to undo yet.")
        return
    if not ui.confirm(f"Undo: {r['what']}?", [f"Done at {r['time']}.",
                                              f"This puts it back: {r.get('undo_what') or ''}", "",
                                              "It runs:"] + ["    " + ("sudo " if r.get("root") else "") + c
                                                             for c in r["undo"]], 1):
        return
    for c in r["undo"]:
        code, out = ui.capture(["sh", "-c", c], root=r.get("root"))
        if code != 0:
            ui.fail("Undo stopped part way", out or "the command gave no reason", c)
            return
    history.mark_undone(i)
    history.add(f"Undid: {r['what']}", "; ".join(r["undo"]), root=r.get("root"))
    ui.say(f"Undone: {r['what']}.")


ACTIONS = {
    "services.all": services_all, "services.restart": services_restart,
    "services.stop": services_stop, "services.start": services_start,
    "services.boot": services_boot, "services.logs": services_logs,
    "services.failed": services_failed, "services.wrong": services_wrong,
    "proc.cpu": proc_cpu, "proc.mem": proc_mem, "proc.find": proc_find,
    "proc.close": proc_close, "proc.kill": proc_kill, "proc.tree": proc_tree, "proc.top": proc_top,
    "disks.free": disks_free, "disks.biggest": disks_biggest, "disks.list": disks_list,
    "disks.swap": disks_swap,
    "updates.check": updates_check, "updates.install": updates_install, "updates.add": updates_add,
    "updates.remove": updates_remove, "updates.find": updates_find,
    "updates.installed": updates_installed, "updates.sources": updates_sources,
    "updates.clean": updates_clean,
    "logs.errors": logs_errors, "logs.live": logs_live, "logs.search": logs_search,
    "logs.boot": logs_boot, "logs.kernel": logs_kernel, "alerts.current": alerts_current,
    "jobs.list": jobs_list, "sys.time": sys_time, "sys.reboot": sys_reboot,
    "sys.poweroff": sys_poweroff, "sys.hardware": sys_hardware, "sys.kernel": sys_kernel,
    "sites.all": sites_all, "sites.add": sites_add, "sites.toggle": sites_toggle,
    "sites.folder": sites_folder, "sites.settings": sites_settings, "sites.https": sites_https,
    "sites.logs": sites_logs, "sites.test": sites_test,
    "web.status": web_status, "web.restart": web_restart, "web.stopstart": web_stopstart,
    "web.reload": web_reload, "web.check": web_check, "web.edit": web_edit,
    "web.install": web_install, "web.errorlog": web_errorlog,
    "https.list": https_list, "https.renew": https_renew, "https.test": https_test,
    "domains.list": domains_list, "domains.check": domains_check,
    "sitelogs.access": sitelogs_access, "sitelogs.live": sitelogs_live,
    "sitelogs.search": sitelogs_search, "sitelogs.top": sitelogs_top,
    "users.list": users_list, "users.who": users_who,
    "net.ip": net_ip, "net.links": net_links, "net.routes": net_routes,
    "net.hostname": net_hostname, "net.dns": net_dns, "net.lookup": net_lookup,
    "net.ports": net_ports, "net.port": net_port, "net.ping": net_ping,
    "sec.ssh": sec_ssh, "sec.last": sec_last, "sec.failed": sec_failed,
    "history.show": history_show, "history.undo": history_undo,
    "report.create": lambda ui, target=None: report.create(ui, target),
    "look.toggle": lookonly.toggle,
    "files.open": files.open_folder, "files.copy": files.start_copy, "files.move": files.start_move,
}
