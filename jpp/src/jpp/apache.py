"""Websites on Apache. The jobs for nginx sites go on here when this server has Apache instead."""
import glob
import os
import re

from . import files, system
from .actions import edit_settings, is_plain_path
from .steps import ACTIONS, Put, Run, action, carry_out, folder, guided, is_domain, is_name, lines_of, look, need, q, read, table
from .things import Thing
from .websites import why_no_certificate

SITES, ON, OWN = "/etc/apache2/sites-available", "/etc/apache2/sites-enabled", "/etc/apache2/jpp"
CHECK = Run("apache2ctl configtest")
RELOAD = Run("systemctl try-reload-or-restart apache2", undo="systemctl try-reload-or-restart apache2")

SITE = """# Made with j++.
<VirtualHost *:80>
    ServerName {first}
{alias}    DocumentRoot {root}
    ErrorLog ${{APACHE_LOG_DIR}}/{name}.error.log
    CustomLog ${{APACHE_LOG_DIR}}/{name}.access.log combined

    <Directory {root}>
        Options -Indexes +FollowSymLinks
        AllowOverride All
        Require all granted
    </Directory>

    IncludeOptional {own}/{name}/*.conf
</VirtualHost>
"""


def here(ui):
    """Is Apache there? When not, it offers to install it."""
    web = system.web_server()
    if web == "apache2":
        return True
    if web:
        ui.say("This server uses nginx. The jobs for its sites are under Websites, Sites.", bad=True)
        return False
    return need(ui, "apache2", "No web server is installed yet. Apache is one of the two that j++ works with.", "apache2ctl")


def sites():
    """[{name, on, file, domains, root, https}]"""
    rows = []
    for f in sorted(glob.glob(f"{SITES}/*.conf")):
        name = os.path.basename(f)[:-5]
        if name.endswith("-le-ssl"):
            continue
        try:
            with open(f, errors="replace") as h:
                text = re.sub(r"(?m)^\s*#.*$", "", h.read())
        except OSError:
            text = ""
        safe = f"{SITES}/{name}-le-ssl.conf"
        words = re.findall(r"(?im)^\s*Server(?:Name|Alias)\s+(.+)$", text)
        rows.append({"name": name, "on": os.path.lexists(f"{ON}/{name}.conf"), "file": f, "domains": [d for w in words for d in w.split()], "root": (re.findall(r'(?im)^\s*DocumentRoot\s+"?([^"\s]+)', text) or [""])[0],
                     "https": os.path.exists(f"{ON}/{name}-le-ssl.conf") or bool(re.search(r"(?im)^\s*SSLEngine\s+on", text)), "safe": safe if os.path.exists(safe) else ""})
    return rows


def pick(ui, w, given, title="Which site"):
    rows = sites()
    given = next((s["name"] for s in rows if given and (given == s["name"] or given in s["domains"])), None)
    name = w.pick(title, list(zip([s["name"] for s in rows], lines_of([(s["name"], "on" if s["on"] else "off", " ".join(s["domains"])) for s in rows]))), given=given, empty="There are no sites yet. Type: add a site")
    return next(s for s in rows if s["name"] == name)


def conf(s, name):
    return f"{OWN}/{s['name']}/{name}.conf"


def feature(ui, s, title, name, text, done, lines=(), extra=(), level=1):
    """Write one part of a site's settings, in its own file, and make sure that the site reads it."""
    plan = [*extra, Put(conf(s, name), f"# Written by j++\n{text}", "644")]
    for f in filter(None, (s["file"], s["safe"])):
        old = read(ui, f) or ""
        if f"{OWN}/{s['name']}/" not in old:
            plan.append(Put(f, re.sub(r"(?im)^(\s*)</VirtualHost>", rf"\1    IncludeOptional {OWN}/{s['name']}/*.conf\n\1</VirtualHost>", old)))
    return carry_out(ui, title, [*plan, CHECK, RELOAD], done, list(lines), level=level)


def switch_off(ui, s, name, title, done):
    f, keep = conf(s, name), f"/var/lib/jpp/apache-{s['name']}-{name}"
    return carry_out(ui, title, [Run(f"mkdir -p /var/lib/jpp && mv {q(f)} {q(keep)}", undo=f"mv {q(keep)} {q(f)}"), CHECK, RELOAD], done)


def mods(*names):
    """Steps that turn on parts of Apache that aren't on yet."""
    off = [n for n in names if not os.path.exists(f"/etc/apache2/mods-enabled/{n}.load")]
    return [Run(f"a2enmod -q {' '.join(off)}", undo=f"a2dismod -q -f {' '.join(off)}"), Run("systemctl restart apache2", undo="systemctl restart apache2")] if off else []


@action("apache.list")
def show(ui, target=None):
    if not here(ui):
        return
    rows = sites()
    text = table([(s["name"], "on" if s["on"] else "OFF", "https" if s["https"] else "http", " ".join(s["domains"])[:40] or "any name", s["root"] or ("goes to an app" if os.path.exists(conf(s, "proxy")) else "")) for s in rows], ["Site", "", "", "Answers to", "Folder"], of=[Thing("apachesite", s["name"], on=s["on"]) for s in rows])
    ui.page("Sites on Apache", text or "There are no sites yet. Type: add a site")


@action("apache.add")
@guided("Add a site on Apache", "Short name", "Domain", "Folder")
def add(ui, w, target=None, **said):
    if not here(ui):
        return
    have = [s["name"] for s in sites()]
    name = w.ask("Short name", "Short name for the site, like shop:", given=said.get("site") or said.get("name") or target, check=lambda t: is_name(t) or (f"There's already a site called {t}." if t in have else None))
    domain = w.ask("Domain", "Domain people type. More than one: with a space between.", name if "." in name else f"{name}.local", given=said.get("domain"), check=lambda t: next((is_domain(d) for d in t.split() if is_domain(d)), None))
    root = w.ask("Folder", "Folder for its files:", f"/var/www/{name}", check=is_plain_path)
    first, *more = domain.split()
    text = SITE.format(first=first, alias=f"    ServerAlias {' '.join(more)}\n" if more else "", root=root, name=name, own=OWN)
    plan = [folder(root), folder(f"{OWN}/{name}"), Put(f"{SITES}/{name}.conf", text, "644")]
    if not os.path.exists(f"{root}/index.html") and not os.path.exists(f"{root}/index.php"):
        plan.append(Put(f"{root}/index.html", f"<!doctype html><title>{name}</title><h1>{name} works</h1><p>Made with j++.</p>\n", "644"))
    carry_out(ui, f"Add the site {name}?", plan + [Run(f"a2ensite -q {name}", undo=f"a2dissite -q {name}"), CHECK, RELOAD], f"The site {name} is on.", [f"{name} answers to {domain}. Its files go in {root}."], undo_what=f"Remove the site {name}")


@action("apache.toggle")
@guided("Turn a site on or off", "Which site")
def toggle(ui, w, target=None, **said):
    if not here(ui):
        return
    s = pick(ui, w, said.get("site") or target)
    names = s["name"] + (f" {s['name']}-le-ssl" if s["safe"] else "")
    a, b = ("a2dissite", "a2ensite") if s["on"] else ("a2ensite", "a2dissite")
    carry_out(ui, f"Turn {s['name']} {'off' if s['on'] else 'on'}?", [Run(f"{a} -q {names}", undo=f"{b} -q {names}"), CHECK, RELOAD], f"{s['name']} is {'off' if s['on'] else 'on'} now.", ["Its files stay where they are."] if s["on"] else [])


@action("apache.domain")
@guided("Domains of a site", "Which site", "Domains")
def domains(ui, w, target=None, **said):
    if not here(ui):
        return
    s = pick(ui, w, said.get("site") or target)
    new = w.ask("Domains", "All names it answers to, with a space between:", " ".join(s["domains"]), given=said.get("domain"), check=lambda t: next((is_domain(d) for d in t.split() if is_domain(d)), None)).split()
    if new == s["domains"]:
        ui.say("Nothing was changed.")
        return
    plan = []
    for f in filter(None, (s["file"], s["safe"])):
        text = re.sub(r"(?im)^\s*Server(Name|Alias)\s.*\n", "", read(ui, f) or "")
        lines = f"    ServerName {new[0]}\n" + (f"    ServerAlias {' '.join(new[1:])}\n" if new[1:] else "")
        plan.append(Put(f, re.sub(r"(?im)^(\s*<VirtualHost[^>]*>\s*\n)", lambda m: m.group(1) + lines, text)))
    carry_out(ui, f"Let {s['name']} answer to {', '.join(new)}?", [*plan, CHECK, RELOAD], f"{s['name']} answers to {', '.join(new)}.", ["The HTTPS certificate has to have the new names too. Type: https for an apache site"] if s["https"] else [])


@action("apache.https")
@guided("Free HTTPS certificate", "Which site", "Always https", "Email")
def https(ui, w, target=None, **said):
    if not here(ui):
        return
    s = pick(ui, w, said.get("site") or said.get("domain") or target)
    names = [d for d in s["domains"] if "." in d and not d.endswith((".local", ".lan")) and not re.fullmatch(r"[\d.]+", d)]
    if not names:
        ui.say(f"{s['name']} has no real domain yet. Set it first: domains of a site", bad=True)
        return
    always = w.yes("Always https", "Yes, send visitors from http to https", "No, keep both")
    mail = "" if os.path.isdir("/etc/letsencrypt/accounts") and glob.glob("/etc/letsencrypt/accounts/*/directory/*") else w.ask("Email", "Your email, for warnings before a certificate runs out:", optional=True, check=lambda t: None if re.fullmatch(r"\S+@\S+\.\S+", t) else "That isn't an email address.")
    if not need(ui, "certbot python3-certbot-apache", "certbot gets free certificates from Let's Encrypt and renews them by itself.", "/usr/share/doc/python3-certbot-apache"):
        return
    line = f"certbot --apache -n --agree-tos --keep-until-expiring --expand {'--redirect' if always else '--no-redirect'} {'-m ' + q(mail) if mail else '--register-unsafely-without-email'} --cert-name {q(names[0])} " + " ".join(f"-d {q(d)}" for d in names)
    back = f"a2dissite -q {s['name']}-le-ssl; cp -a /var/lib/jpp/apache-{s['name']}.conf {q(s['file'])}; systemctl reload apache2"
    carry_out(ui, f"Get a certificate for {', '.join(names)}?", [Run(f"mkdir -p /var/lib/jpp && cp -a {q(s['file'])} /var/lib/jpp/apache-{s['name']}.conf"), Run(line, undo=back, timeout=300, explain=why_no_certificate)], f"https://{names[0]} works. It renews by itself.",
              ["Let's Encrypt must reach this server on port 80, under these names."])


@action("apache.protect")
@guided("Ask for a password on a site", "Which site", "Who")
def protect(ui, w, target=None, **said):
    if not here(ui):
        return
    s = pick(ui, w, said.get("site") or target)
    file = f"{OWN}/{s['name']}/passwords"
    have = [ln.split(":")[0] for ln in (read(ui, file) or "").splitlines() if ":" in ln]
    if os.path.exists(conf(s, "password")):
        what = w.pick("What now", [("add", "Let one more person in, or give a new password"), ("off", "Let everybody in again")])
        if what == "off":
            switch_off(ui, s, "password", f"Let everybody see {s['name']}?", f"{s['name']} asks for no password any more.")
            return
    who = w.ask("Who", "Login name:", check=is_name)
    word, made = w.password(who=who)
    if not need(ui, "apache2-utils", "htpasswd keeps the passwords, scrambled.", "htpasswd", lean=True):
        return
    ok, line = look(ui, "htpasswd", "-niB", who, data=word + "\n")
    if not ok:
        ui.fail("Couldn't scramble the password", line)
        return
    text = "".join(ln + "\n" for ln in (read(ui, file) or "").splitlines() if ln and not ln.startswith(who + ":")) + line.strip() + "\n"
    rule = f'<Location "/">\n    AuthType Basic\n    AuthName "{s["name"]}"\n    AuthUserFile {file}\n    <RequireAny>\n        Require valid-user\n        Require expr "%{{REQUEST_URI}} =~ m#^/\\.well-known/acme-challenge/#"\n    </RequireAny>\n</Location>\n'
    extra = [*mods("auth_basic", "authn_file", "authz_user"), Put(file, text, "644"), Run(f"chown root:www-data {file} && chmod 640 {file}")]
    if feature(ui, s, f"Ask for a password on {s['name']}?", "password", rule, f"{s['name']} lets in only {', '.join(dict.fromkeys(have + [who]))}.", [] if s["https"] else ["Without https, the password can be read on the way. Next: https for an apache site"], extra) and made:
        ui.page("The password", f"Login     {who}\nPassword  {word}\n\nWrite it down. It isn't shown again.")


@action("apache.php")
@guided("PHP for a site", "Which site")
def php(ui, w, target=None, **said):
    if not here(ui):
        return
    s = pick(ui, w, said.get("site") or target)
    if os.path.exists(conf(s, "php")):
        ui.ready()
        if ui.choose(f"{s['name']} can use PHP already", ["Leave it like that", "Turn PHP off for it"]) == 1:
            switch_off(ui, s, "php", f"Turn PHP off for {s['name']}?", f"{s['name']} doesn't run PHP any more.")
        return
    if not need(ui, "php-fpm", "PHP runs the programs of a site, like WordPress.", "/etc/php"):
        return
    ver = (sorted(glob.glob("/etc/php/*/fpm"), key=lambda p: [int(x) for x in re.findall(r"\d+", p)]) or [""])[-1].split("/")[3:4]
    if not ver:
        ui.say("PHP is there, but not its server part (php-fpm).", bad=True)
        return
    text = f'<FilesMatch "\\.php$">\n    SetHandler "proxy:unix:/run/php/php{ver[0]}-fpm.sock|fcgi://localhost"\n</FilesMatch>\nDirectoryIndex index.php index.html\n'
    feature(ui, s, f"Let {s['name']} use PHP {ver[0]}?", "php", text, f"{s['name']} can use PHP now.", [], mods("proxy_fcgi", "setenvif"))


@action("apache.proxy")
@guided("Send a site to an app", "Which site", "Address")
def proxy(ui, w, target=None, **said):
    if not here(ui):
        return
    s = pick(ui, w, said.get("site") or target)
    if os.path.exists(conf(s, "proxy")) and w.pick("What now", [("new", "Another address"), ("off", "Show its folder again")]) == "off":
        switch_off(ui, s, "proxy", f"Let {s['name']} show its folder again?", f"{s['name']} shows its folder again.")
        return
    port = said.get("port")
    to = w.ask("Address", "Where does the app answer? A port, or an address like http://10.0.0.5:3000", given=port, check=lambda t: None if re.fullmatch(r"\d{1,5}|https?://[\w.-]+(:\d+)?/?", t) else "A port like 3000, or an address like http://10.0.0.5:3000")
    to = f"http://127.0.0.1:{to}" if to.isdigit() else to.rstrip("/")
    text = f'ProxyPreserveHost On\nProxyPass /.well-known/acme-challenge/ !\nProxyPass / {to}/ upgrade=websocket\nProxyPassReverse / {to}/\nRequestHeader set X-Forwarded-Proto "expr=%{{REQUEST_SCHEME}}"\n' + ("SSLProxyEngine On\n" if to.startswith("https") else "")
    feature(ui, s, f"Send {s['name']} to {to}?", "proxy", text, f"{s['name']} shows what answers at {to}.", [], mods("proxy", "proxy_http", "headers", *(["ssl"] if to.startswith("https") else [])))


@action("apache.edit")
@guided("Edit the settings of a site", "Which site")
def edit(ui, w, target=None, **said):
    if not here(ui):
        return
    s = pick(ui, w, said.get("site") or target)
    ui.ready()
    edit_settings(ui, s["file"], f"settings of {s['name']}", "apache2")


@action("apache.logs")
@guided("Logs of a site", "Which site", "What")
def logs(ui, w, target=None, **said):
    if not here(ui):
        return
    s = pick(ui, w, said.get("site") or target)
    kind = w.pick("What", [("error", "Errors"), ("access", "Visits")])
    text = read(ui, s["file"]) or ""
    m = re.search(rf"(?im)^\s*{'ErrorLog' if kind == 'error' else 'CustomLog'}\s+\"?([^\s\"]+)", text)
    path = (m.group(1) if m else f"${{APACHE_LOG_DIR}}/{kind}.log").replace("${APACHE_LOG_DIR}", "/var/log/apache2")
    ok, out = look(ui, "tail", "-n", "300", path, root=True)
    ui.page(f"{'Errors' if kind == 'error' else 'Visits'} of {s['name']}", "\n".join(reversed(out.splitlines())) if ok and out.strip() else f"Nothing yet in {path}.")


@action("apache.check")
def check(ui, target=None):
    if not here(ui):
        return
    ok, out = look(ui, "apache2ctl", "configtest", root=True)
    on = system.is_active("apache2") == "active"
    rows = []
    for s in sites():
        if s["on"]:
            name = (s["domains"] or ["localhost"])[0]
            code, got = system.run(["curl", "-s", "-o", "/dev/null", "-m", "5", "-w", "%{http_code}", "-H", f"Host: {name}", "http://127.0.0.1/"])
            rows.append((s["name"], name, "works" if got[:1] in ("2", "3") else "asks for a password" if got == "401" else "doesn't answer" if got in ("", "000") else f"answers with error {got}"))
    ui.page("Apache", f"Apache is {'running' if on else 'STOPPED'}.\nIts settings are {'fine' if ok else 'WRONG'}.\n\n" + ("" if ok else out + "\n\n") + (table(rows, ["Site", "Name", ""], of=[Thing("apachesite", r[0], on=True) for r in rows]) if rows else "No site is on."))


@action("apache.remove")
@guided("Remove a site", "Which site", "Its files")
def remove(ui, w, target=None, **said):
    if not here(ui):
        return
    s = pick(ui, w, said.get("site") or target)
    root = s["root"]
    mine = root.startswith(("/var/www/", "/srv/")) and root.strip("/").count("/") >= 1 and root not in ("/var/www/html",) and os.path.isdir(root) and not any(o["root"].startswith(root) for o in sites() if o["name"] != s["name"])
    keep = w.yes("Its files", f"Keep {root}", "Put them in the trash") if mine else True
    name, away = s["name"], f"/var/lib/jpp/apache-gone-{s['name']}"
    names = name + (f" {name}-le-ssl" if s["safe"] else "")
    move = " ".join(q(f) for f in (s["file"], s["safe"]) if f)
    plan = ([Run(f"a2dissite -q {names}", undo=f"a2ensite -q {names}")] if s["on"] else []) + [
        Run(f"mkdir -p {away} && mv {move} {away}/ && if [ -d {OWN}/{name} ]; then rm -rf {away}/own; mv {OWN}/{name} {away}/own; fi", undo=f"mv {away}/*.conf {SITES}/ && if [ -d {away}/own ]; then mv {away}/own {OWN}/{name}; fi", show=f"take the settings of {name} away"), CHECK, RELOAD]
    if carry_out(ui, f"Remove the site {name}?", plan, f"The site {name} is gone.", [f"Its files stay in {root}."] if keep else [f"{root} goes to the trash."], level=2, name=name) and not keep:
        files.trash_many(ui, [root])


# on a server with Apache, the jobs of the nginx part do the same thing here
SAME = {"sites.all": "apache.list", "sites.add": "apache.add", "sites.toggle": "apache.toggle", "sites.https": "apache.https", "sites.protect": "apache.protect", "sites.php": "apache.php", "sites.proxy": "apache.proxy",
        "sites.settings": "apache.edit", "sites.logs": "apache.logs", "sites.test": "apache.check", "sites.remove": "apache.remove", "sites.check": "apache.check"}


def both(old, new):
    def run(ui, target=None, **said):
        if system.web_server() == "apache2":
            return ACTIONS[new](ui, target, **{k: v for k, v in said.items() if k in ("site", "domain", "port", "name")})
        return old(ui, target, **said)
    run.takes_all = True
    return run


def join():
    """Called once, when all jobs are known."""
    for a, b in SAME.items():
        if a in ACTIONS:
            ACTIONS[a] = both(ACTIONS[a], b)
