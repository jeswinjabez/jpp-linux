"""Websites: more for sites, certificates, domains, logs, mail and PHP. The basics are in actions.py.

What j++ adds to a site goes in small files of its own under /etc/nginx/jpp/SITE/, which the site
includes. So a feature can be switched off again without touching what somebody wrote by hand.
"""
import collections
import glob
import os
import re
import socket
import ssl
import time
import urllib.error
import urllib.request

from . import actions, history, notepad, system
from .steps import (Put, Run, Stop, action, carry_out, guided, is_domain, is_email, is_login, is_name, is_number, is_place, is_port, is_url, lines_of, look,
                    need, q, read, table, there)
from .theme import S
from .things import Thing
from .steps import folder as new_place

OWN = "/etc/nginx/jpp"
FORCE = "if ($scheme = http) { return 301 https://$host$request_uri; }\n"
CHECK = Run("nginx -t")
RELOAD = Run("systemctl try-reload-or-restart nginx", undo="systemctl try-reload-or-restart nginx")
LOGS = "/var/log/nginx"


def site(ui, w, target=None, name="Which site", only=None):
    """Ask for a site. Returns (name, on, path)."""
    if not actions._need_nginx(ui):
        raise Stop
    sites = [s for s in system.nginx_sites() if not only or only(s)]
    if target:
        found = [s for s in sites if s[0] == target or target in system.site_values(s[2], "server_name")]
        target = found[0][0] if found else target
    rows = lines_of([(n, "on" if on else "off", " ".join(system.site_values(p, "server_name"))) for n, on, p in sites])
    picked = w.pick(name, list(zip([s[0] for s in sites], rows)), given=target, empty="There are no sites here yet. Type: add a site")
    return next(s for s in sites if s[0] == picked)


def included(ui, s):
    """The site's settings file, with the line that includes j++'s own small files."""
    text = read(ui, s[2]) or ""
    line = f"include {OWN}/{s[0]}/*.conf;"
    if line in text:
        return text
    names = system.nginx_lines(text, "server_name")
    for m in reversed(names):
        alone = text[text.rfind("\n", 0, m.start(2)) + 1:m.start(2)]          # what is before it on its line
        text = text[:m.end()] + (f"\n{alone}{line}" if not alone.strip() else f" {line}") + text[m.end():]
    if names:
        return text
    return re.sub(r"^(\s*server\s*\{)", rf"\1\n    {line}", text, flags=re.M)


def feature(ui, s, title, name, text, done, lines=(), extra=()):
    """Switch something on for a site, with a small file of its own."""
    folder = f"{OWN}/{s[0]}"
    return carry_out(ui, title, [new_place(folder), *extra, Put(f"{folder}/{name}.conf", text),
                                 Put(s[2], included(ui, s)), CHECK, RELOAD], done, lines)


def has(s, name):
    return os.path.exists(f"{OWN}/{s[0]}/{name}.conf")


def switch_off(ui, s, title, name, done):
    path = f"{OWN}/{s[0]}/{name}.conf"
    return carry_out(ui, title, [Run(f"mv -f {q(path)} {q(path + '.off')}", undo=f"mv -f {q(path + '.off')} {q(path)}"),
                                 CHECK, RELOAD], done)


# ---------- sites ----------

@action("sites.folder")
@guided("Open a site's folder", "Which site")
def folder(ui, w, target=None, **said):
    from . import files
    s = site(ui, w, said.get("site") or target)
    files.open_folder(ui, (system.site_values(s[2], "root") or ["/var/www/html"])[0])


@system.aside
def load(address, headers):
    """(the number of the answer, its size) of a page."""
    with urllib.request.urlopen(urllib.request.Request(address, headers=headers), timeout=8) as r:
        return r.status, len(r.read())


@action("sites.test")
def test(ui, target=None, **said):
    target = target or said.get("url") or said.get("domain")
    names = {n: system.site_values(p, "server_name") for n, on, p in system.nginx_sites() if on}
    if not target:
        rows = [(n, " ".join(v)) for n, v in names.items()]
        i = ui.choose("Test which website?", lines_of(rows + [("Another address", "")]), things=[Thing("site", n) for n in names])
        if i is None:
            return
        target = rows[i][0] if i < len(rows) else ui.ask("Which address? Like: https://example.com")
        if not target:
            return
    host = next((v for v in names.get(target, []) if v != "_"), "localhost") if target in names else \
        re.sub(r"^https?://", "", target).split("/")[0]
    url = target if re.match(r"https?://", target) else f"http://{host}/"
    ui.say("Testing...")
    rows, good = [], False
    tries = [("As a visitor", url, {})]
    if any(host in v or n == target for n, v in names.items()):
        tries.append(("On this server", "http://127.0.0.1/", {"Host": host}))
    for what, address, headers in tries:
        start = time.monotonic()
        try:
            status, size = load(address, headers)
            rows.append((what, "works", f"answer {status}, {system.gigabytes(size)}, {time.monotonic() - start:.1f} seconds"))
            good = True
        except urllib.error.HTTPError as e:
            rows.append((what, "answers with an error", f"{e.code} {e.reason}"))
        except Exception as e:
            rows.append((what, "doesn't load", system.no_answer(e)))
    ui.page(f"Test {host}", table(rows) + ("" if good else f"\n\nFor the cause, type: what's wrong with {host}"))


@action("sites.remove")
@guided("Remove a site", "Which site")
def remove(ui, w, target=None, **said):
    s = site(ui, w, said.get("site") or target)
    bin_ = f"{OWN}/removed/{s[0]}-{time.strftime('%Y%m%d-%H%M%S')}"
    link = f"/etc/nginx/sites-enabled/{s[0]}"
    root = (system.site_values(s[2], "root") or ["its folder"])[0]
    plan = [Run(f"rm -f {q(link)}", undo=f"ln -s {q(s[2])} {q(link)}")] if s[1] else []
    plan += [Run(f"mkdir -p {OWN}/removed"), Run(f"mv {q(s[2])} {q(bin_)}", undo=f"mv {q(bin_)} {q(s[2])}"), CHECK, RELOAD]
    carry_out(ui, f"Remove the site {s[0]}?", plan, f"The site {s[0]} is removed. Its files are still in {root}.",
              ["Visitors can't open it any more. The files of the site stay where they are."],
              undo_what=f"Put the site {s[0]} back")


@action("sites.copy")
@guided("Copy a site", "Which site", "New name", "Domain", "Folder")
def copy(ui, w, target=None, **said):
    s = site(ui, w, said.get("site") or target)
    name = w.ask("New name", "Name for the copy:", given=said.get("name"),
                 check=lambda t: is_name(t) or (f"There's already a site called {t}." if any(x[0] == t for x in system.nginx_sites())
                                                else None))
    domain = w.ask("Domain", "Domain of the copy:", name if "." in name else name and f"{name}.local", check=lambda t: next((is_domain(d) for d in t.split() if is_domain(d)), None))
    old = (system.site_values(s[2], "root") or ["/var/www/html"])[0]
    root = w.ask("Folder", "Folder for its files:", name and f"/var/www/{name}", check=actions.is_plain_path)
    text = read(ui, s[2]) or ""
    text = re.sub(r"(server_name\s+)[^;]*;", rf"\g<1>{domain};", text).replace(old, root)
    text = text.replace(f"/{s[0]}.access.log", f"/{name}.access.log").replace(f"/{s[0]}.error.log", f"/{name}.error.log")
    text = text.replace(f"{OWN}/{s[0]}/", f"{OWN}/{name}/").replace(" default_server", "")
    path, link = f"/etc/nginx/sites-available/{name}", f"/etc/nginx/sites-enabled/{name}"
    carry_out(ui, f"Copy {s[0]} to {name}?", [
        # undo takes the copy away again, but not when somebody has changed it since
        Run(f"cp -a -T {q(old)} {q(root)}", undo=None if os.path.lexists(root) else f"diff -rq {q(old)} {q(root)} >/dev/null 2>&1 && rm -r {q(root)}; true"), Put(path, text), Run(f"ln -s {q(path)} {q(link)}", undo=f"rm -f {q(link)}"),
        CHECK, RELOAD], f"{name} is a copy of {s[0]}. It answers to {domain}.")


@action("sites.protect")
@guided("Ask for a password on a site", "Which site")
def protect(ui, w, target=None, **said):
    s = site(ui, w, said.get("site") or target)
    if has(s, "password"):
        what = w.pick("What now", [("add", "Add another person or change a password"), ("off", "Stop asking for a password")])
        if what == "off":
            switch_off(ui, s, f"Stop asking for a password on {s[0]}?", "password", f"{s[0]} opens without a password again.")
            return
    person = w.ask("Name", "Name to log in with:", check=is_name)
    word, made = w.password()
    file = f"{OWN}/{s[0]}.htpasswd"
    old = [ln for ln in (read(ui, file) or "").splitlines() if ln and not ln.startswith(person + ":")]
    ok, hashed = look(ui, "openssl", "passwd", "-apr1", "-stdin", data=word + "\n")
    if not ok:
        ui.fail("Couldn't prepare the password", hashed)
        return
    plan = [Put(file, "\n".join(old + [f"{person}:{hashed.strip()}"]) + "\n", "640", secret=True),
            Run(f"chgrp www-data {q(file)}")]
    if feature(ui, s, f"Ask for a password on {s[0]}?", "password",
               f'auth_basic "Please log in";\nauth_basic_user_file {file};\n', f"{s[0]} now asks for a name and password.",
               extra=plan) and made:
        ui.page("The new password", f"Name:      {person}\nPassword:  {word}\n\nWrite it down now. j++ doesn't keep it.")


@action("sites.pause")
@guided('Show a "back soon" page', "Which site")
def pause(ui, w, target=None, **said):
    s = site(ui, w, said.get("site") or target)
    if has(s, "pause"):
        switch_off(ui, s, f"Show {s[0]} again?", "pause", f"Visitors see {s[0]} again.")
        return
    text = w.ask("Text", "What should visitors read?", "We're working on this site. Please come back soon.",
                 check=lambda t: "Leave out quotes, please." if "'" in t.replace("'re", "").replace("'ll", "") or '"' in t else None)
    text = text.replace("'", "&#39;").replace("<", "&lt;").replace("$", "")
    feature(ui, s, f"Show a \"back soon\" page on {s[0]}?", "pause",
            "default_type text/html;\n"
            f"return 503 '<!doctype html><meta charset=utf-8><title>Back soon</title><body style=\"font-family:sans-serif;"
            f"text-align:center;margin-top:20vh\"><h1>Back soon</h1><p>{text}</p>';\n",
            f"Visitors of {s[0]} see the \"back soon\" page. Do the same again to show the site.")


PROXY = """server {{
    listen 80;
    server_name {domain};
    access_log /var/log/nginx/{name}.access.log;
    error_log /var/log/nginx/{name}.error.log;

    location / {{
        proxy_pass http://{to};
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }}
}}
"""


@action("sites.proxy")
@guided("Send a site to an app", "Domain", "Where the app is")
def proxy(ui, w, target=None, **said):
    if not actions._need_nginx(ui):
        return
    domain = w.ask("Domain", "Which domain do people type? (_ for any)", given=said.get("domain"),
                   check=lambda t: None if t == "_" else is_domain(t))
    port = said.get("port")
    to = w.ask("Where the app is", "Port of the app here, or address:port:", given=port,
               check=lambda t: is_port(t) if t.isdigit() else is_place(t) if ":" in t else "Like 3000, or 10.0.0.5:3000")
    to = to if ":" in to else f"127.0.0.1:{to}"
    name = "app" if domain == "_" else domain
    path, link = f"/etc/nginx/sites-available/{name}", f"/etc/nginx/sites-enabled/{name}"
    plan = [Put(path, PROXY.format(domain=domain, name=name, to=to))]
    if not os.path.lexists(link):
        plan.append(Run(f"ln -s {q(path)} {q(link)}", undo=f"rm -f {q(link)}"))
    carry_out(ui, f"Send {domain} to the app at {to}?", plan + [CHECK, RELOAD], f"{domain} now goes to the app at {to}.",
              ["Visitors talk to the web server, and it passes everything on to the app."])


@action("sites.php")
@guided("Let a site use PHP", "Which site")
def php(ui, w, target=None, **said):
    s = site(ui, w, said.get("site") or target)
    if has(s, "php"):
        switch_off(ui, s, f"Turn PHP off for {s[0]}?", "php", f"PHP is off for {s[0]}.")
        return
    socks = sorted(glob.glob("/run/php/php*-fpm.sock")) or sorted(glob.glob("/run/php/*.sock"))
    if not socks:
        if not need(ui, "php-fpm", "PHP isn't installed yet. The web server needs PHP-FPM to run PHP pages."):
            return
        socks = sorted(glob.glob("/run/php/php*-fpm.sock"))
        if not socks:
            ui.say("PHP is installed but not running. Type: what's wrong with php", bad=True)
            return
    feature(ui, s, f"Turn PHP on for {s[0]}?", "php",
            f"location ~ \\.php$ {{\n    include snippets/fastcgi-php.conf;\n    fastcgi_pass unix:{socks[-1]};\n}}\n",
            f"{s[0]} can use PHP now.")


# ---------- web server ----------

@action("web.install")
def install(ui, target=None):
    if system.have("nginx"):
        ui.say(f"nginx is already installed and {'running' if system.is_active('nginx') == 'active' else 'stopped'}.")
    elif system.have("apache2"):
        ui.say("Apache is already installed here, and j++ works with it too. Next: add a site")
    elif need(ui, "nginx", "nginx is the web server that j++ works with.", "nginx"):
        ui.say(f"nginx is installed and {'running' if system.is_active('nginx') == 'active' else 'stopped'}. "
               "Next: add a site")


@action("web.remove")
def uninstall(ui, target=None):
    name = system.web_server()
    if not name:
        ui.say("No web server is installed.")
        return
    ok, out = look(ui, "dpkg-query", "-W", "-f", "${Package} ${db:Status-Abbrev}\\n", f"{name}*", "libnginx-mod*")
    packages = sorted(ln.split()[0] for ln in out.splitlines() if len(ln.split()) > 1 and ln.split()[1].startswith("ii"))
    if not packages:
        ui.say(f"{name} wasn't installed from a package, so j++ can't remove it.", bad=True)
        return
    names = " ".join(packages)
    carry_out(ui, f"Remove the web server ({name})?", [
        Run(f"DEBIAN_FRONTEND=noninteractive apt-get remove -y {names}",
            undo=f"DEBIAN_FRONTEND=noninteractive apt-get install -y {names}"),
        Run(f"systemctl reset-failed {name}", fine=True)],
        f"{name} is removed. The sites' settings and files are still here.",
        ["All websites on this server stop working. Their settings and files stay, so undo brings everything back."],
        undo_what=f"Install {name} again")


@action("web.status")
def status(ui, target=None):
    ws = system.web_server()
    if not ws:
        ui.say("No web server is installed. Type: install web server")
        return
    p = system.show_unit(ws, "ActiveState", "ActiveEnterTimestamp", "MemoryCurrent")
    memory = p.get("MemoryCurrent", "")
    ok, ver = look(ui, ws, "-v")
    rows = [("Web server", ver.strip().split("/")[-1] and ver.strip().split(": ")[-1]),
            ("Now", "running" if p.get("ActiveState") == "active" else "stopped"),
            ("Since", p.get("ActiveEnterTimestamp") or "-"),
            ("Starts with the server", "yes" if system.is_enabled(ws) == "enabled" else "no"),
            ("Memory", system.gigabytes(int(memory)) if memory.isdigit() else "-"),
            ("Sites that are on", str(sum(1 for s in system.nginx_sites() if s[1])))]
    ui.page("Web server", table(rows), things=Thing("web", ws, title=f"The web server {ws}"))


@action("web.boot")
def boot(ui, target=None):
    ws = system.web_server()
    if ws:
        actions.ACTIONS["services.boot"](ui, ws)
    else:
        ui.say("No web server is installed.")


def everywhere(ui, title, name, text, done, lines=()):
    """A setting for all sites, in a file of its own."""
    if actions._need_nginx(ui):
        carry_out(ui, title, [Put(f"/etc/nginx/conf.d/jpp-{name}.conf", text), CHECK, RELOAD], done, lines)


@action("web.upload")
@guided("Biggest upload allowed", "How big")
def upload(ui, w, target=None, **said):
    size = w.ask("How big", "The biggest file somebody may upload, in MB:", "100",
                 given=re.sub(r"\D", "", said.get("size") or "") or None, check=is_number(1, 100000))
    everywhere(ui, f"Allow uploads up to {size} MB?", "upload", f"client_max_body_size {size}m;\n",
               f"Uploads up to {size} MB are allowed on all sites.")


@action("web.headers")
def headers(ui, target=None):
    everywhere(ui, "Use safer browser settings on all sites?", "headers",
               'add_header X-Content-Type-Options "nosniff" always;\nadd_header X-Frame-Options "SAMEORIGIN" always;\n'
               'add_header Referrer-Policy "strict-origin-when-cross-origin" always;\n',
               "Browsers now guard visitors of your sites better.",
               ["Other sites can't show yours inside a frame any more, and browsers guess less about files."])


@action("web.version")
def version(ui, target=None):
    old = read(ui, "/etc/nginx/nginx.conf") or ""
    if re.search(r"^\s*server_tokens\s+off;", old, re.M):
        ui.say("The version is already hidden.")
    elif re.search(r"^\s*server_tokens\b", old, re.M):
        carry_out(ui, "Hide the web server's version?", [
            Put("/etc/nginx/nginx.conf", re.sub(r"^(\s*)server_tokens\s+\w+;", r"\1server_tokens off;", old, flags=re.M)),
            CHECK, RELOAD], "The version is hidden.")
    else:
        everywhere(ui, "Hide the web server's version?", "version", "server_tokens off;\n", "The version is hidden.")


@action("web.errorlog")
def errorlog(ui, target=None):
    show_logs(ui, "Web server errors (newest last)", "error", 80, "No errors.")


# ---------- certificates ----------

@system.aside
def certificate_of(host, port=443):
    """(days left, issuer, names, trusted) of the certificate a server shows."""
    trusted, why = True, ""
    try:
        with socket.create_connection((host, port), timeout=6) as s, \
                ssl.create_default_context().wrap_socket(s, server_hostname=host):
            pass
    except ssl.SSLCertVerificationError as e:
        trusted, why = False, e.verify_message
    context = ssl._create_unverified_context()
    with socket.create_connection((host, port), timeout=6) as s, context.wrap_socket(s, server_hostname=host) as t:
        pem = ssl.DER_cert_to_PEM_cert(t.getpeercert(True))
    return read_certificate(pem) + (trusted, why)


def read_certificate(pem):
    """(days left, issuer, names) from the text of a certificate."""
    code, out = system.run(["openssl", "x509", "-noout", "-enddate", "-issuer", "-ext", "subjectAltName", "-subject"],
                           input_text=pem, plain=True)
    end = re.search(r"notAfter=(.*)", out)
    if not end:
        raise ValueError("this isn't a certificate")
    days = int((ssl.cert_time_to_seconds(end.group(1).strip()) - time.time()) // 86400)
    issuer = re.search(r"issuer=.*?(?:O\s*=\s*([^,/\n]+)|CN\s*=\s*([^,/\n]+))", out)
    names = re.findall(r"DNS:([^,\s]+)", out) or re.findall(r"subject=.*?CN\s*=\s*([^,/\n]+)", out)
    return days, next((g.strip() for g in issuer.groups() if g), "?") if issuer else "?", names


def used_certificates(ui):
    """{certificate file: [sites that use it]}"""
    found = collections.OrderedDict()
    for name, on, path in system.nginx_sites():
        files = system.site_values(path, "ssl_certificate")
        for extra in glob.glob(f"{OWN}/{name}/*.conf"):
            files += system.site_values(extra, "ssl_certificate")
        for f in files:
            if name not in found.setdefault(f, []):
                found[f].append(name)
    for s in glob.glob("/etc/apache2/sites-enabled/*.conf"):
        for f in re.findall(r"(?im)^\s*SSLCertificateFile\s+\"?([^\s\"]+)", read(ui, s) or ""):
            if os.path.basename(s)[:-5] not in found.setdefault(f, []):
                found[f].append(os.path.basename(s)[:-5])
    for f in glob.glob("/etc/letsencrypt/live/*/fullchain.pem"):
        found.setdefault(f, [])
    return found


def in_words(days):
    return "over since " + (f"{-days} days" if days < -1 else "yesterday") if days < 0 else \
        "today is the last day" if days == 0 else f"{days} days left"


@action("https.list")
def certificates(ui, target=None):
    rows = []
    for f, sites in used_certificates(ui).items():
        try:
            days, issuer, names = read_certificate(read(ui, f) or "")
            row = (" ".join(names[:3]) or "-", "problem" if days < 0 else "waiting" if days < 15 else "good", in_words(days), issuer, " ".join(sites) or "-")
        except ValueError as e:
            days, row = -999, (f, "problem", str(e), "-", " ".join(sites))
        rows.append((days, row, Thing("cert", own_name(f) or f, title=f"Certificate of {row[0]}")))
    if not rows:
        ui.say("There are no certificates here yet. Type: free certificate")
        return
    rows.sort(key=lambda r: r[0])
    ui.page("Certificates", table([r for _, r, _ in rows], ["For", "", "Expires", "From", "Used by"], of=[t for _, _, t in rows]))


def own_name(f):
    """The name that certbot has for a certificate file, or None when it came from somewhere else."""
    m = re.fullmatch(rf"{LIVE}/([^/]+)/fullchain\.pem", f)
    return m and m.group(1)


def one_certificate(ui, w, target, free=False):
    """Ask for a certificate. Returns (name, file, sites that use it). free: only the ones that certbot renews."""
    found = {own_name(f) or f: (f, sites) for f, sites in used_certificates(ui).items() if own_name(f) or not free}
    name = w.pick("Which one", list(found), given=target,
                  empty="There are no free certificates here yet. Type: free certificate" if free else "There are no certificates here yet. Type: free certificate")
    return (name, *found[name])


@action("https.one")
@guided("When does a certificate expire?", "Which one")
def certificate(ui, w, target=None, **said):
    name, f, sites = one_certificate(ui, w, target)
    try:
        days, issuer, names = read_certificate(read(ui, f) or "")
    except ValueError as e:
        ui.say(f"I can't read {f}: {e}.", bad=True)
        return
    ui.page(f"Certificate {name}", table([
        ("Expires", f"{time.strftime('%d %B %Y', time.localtime(time.time() + days * 86400))}, {in_words(days)}"), ("From", issuer), ("For", " ".join(names)),
        ("Used by", " ".join(sites) or "no site"), ("Renews by itself", "yes" if own_name(f) and system.is_enabled("certbot.timer") == "enabled" else "no"), ("File", f)]),
        things=Thing("cert", name))


@action("https.renewone")
@guided("Renew one certificate", "Which one")
def renew_one(ui, w, target=None, **said):
    name, f, sites = one_certificate(ui, w, target, free=True)
    try:
        days = read_certificate(read(ui, f) or "")[0]
    except ValueError:
        days = 0
    carry_out(ui, f"Renew the certificate {name} now?", [
        Run(f"certbot renew --cert-name {q(name)} --non-interactive --no-random-sleep-on-renew --force-renewal", timeout=400, explain=why_no_certificate), RELOAD],
        f"The certificate {name} is new, and lasts 90 days.",
        [f"It has {in_words(days)}."] + ["It renews by itself in the last 30 days, so you don't have to. Let's Encrypt gives only a few new ones per week for the same names."] * (days > 30), undoable=False)


@action("https.sites")
@guided("Which sites use a certificate?", "Which one")
def certificate_sites(ui, w, target=None, **said):
    name, f, sites = one_certificate(ui, w, target)
    on = {n: (o, p) for n, o, p in system.nginx_sites()}
    ui.page(f"Sites that use {name}", table([(n, "on" if on[n][0] else "off", " ".join(system.site_values(on[n][1], "server_name"))) for n in sites], of="site")
            or "No site here uses it. Another program can still use it, like a mail server.")


@action("https.check")
@guided("Check a site's certificate", "Which site")
def check_certificate(ui, w, target=None, **said):
    host = w.ask("Which site", "Address of the site:", given=said.get("domain") or target,
                 check=lambda t: "That's a network, not a site. Like: shop.example.com" if re.fullmatch(r"[\d.]+/\d+", t) else is_place(re.sub(r"^https?://", "", t).split("/")[0]))
    host = re.sub(r"^https?://", "", host).split("/")[0]
    name, _, port = host.partition(":")
    ui.say(f"Asking {name}...")
    try:
        days, issuer, names, trusted, why = certificate_of(name, int(port or 443))
    except (OSError, ValueError) as e:
        ui.say(f"{name} gave no certificate: {system.no_answer(e)}", bad=True)
        return
    fits = any(n == name or n.startswith("*.") and name.split(".", 1)[-1] == n[2:] for n in names)
    ui.page(f"Certificate of {name}", table([
        ("Expires", in_words(days)), ("From", issuer), ("For", " ".join(names[:8])),
        ("Right name", "yes" if fits else "no, browsers will warn"),
        ("Browsers trust it", "yes" if trusted else f"no: {why}")]))


@action("https.renew")
def renew(ui, target=None):
    if not system.have("certbot"):
        ui.say("There are no free certificates here to renew. Type: free certificate")
        return
    if carry_out(ui, "Renew certificates now?", [Run("certbot renew --non-interactive --no-random-sleep-on-renew", explain=why_no_certificate)], "Certificates are renewed where needed.",
                 ["Only certificates that are almost over are renewed."]):
        ui.page("Renewal", ui.last_output)


@action("https.test")
def test_renewal(ui, target=None):
    """target: one certificate, or all of them."""
    if not system.have("certbot"):
        ui.say("There are no free certificates here. Type: free certificate")
        return
    ui.say("Testing the renewal, this can take a minute...")
    code, out = ui.capture(["certbot", "renew", "--dry-run", "--no-random-sleep-on-renew"] + (["--cert-name", target] if target else []), root=True, timeout=300)
    if code == 0 and "No simulated renewals" in out:
        ui.say("There are no free certificates here yet, so there is nothing to renew. Type: free certificate")
        return
    ui.page("Test of the renewal", ("It works: certificates will renew by themselves.\n\n" if code == 0 else
                                    "It didn't work. The reason is below.\n\n") + out)


@action("https.auto")
def auto_renew(ui, target=None):
    if not system.unit_exists("certbot") and not system.have("certbot"):
        ui.say("There are no free certificates here. Type: free certificate")
        return
    on = system.is_enabled("certbot.timer") == "enabled"
    now, back = ("disable --now", "enable --now") if on else ("enable --now", "disable --now")
    carry_out(ui, f"Turn automatic renewal {'off' if on else 'on'}?", [
        Run(f"systemctl {now} certbot.timer", undo=f"systemctl {back} certbot.timer")],
        f"Certificates {'no longer renew' if on else 'now renew'} by themselves.",
        [f"It is {'on' if on else 'off'} now."])


KEYS = "/etc/ssl/jpp"


def put_pair(to, *make):
    """Steps that make the certificate and the key of a site. Undo puts the old ones back, or takes the new ones away."""
    old = os.path.exists(f"{to}.crt") or os.path.exists(f"{to}.key")
    keep = f"/var/lib/jpp/certificates/{os.path.basename(to)}-{time.strftime('%Y%m%d-%H%M%S')}"
    first = Run(f"install -d -m 700 {keep} && cp -p {to}.* {keep}/", undo=f"cp -p {keep}/* {KEYS}/ && rm -r {keep}") if old else Run("true", undo=f"rm -f {to}.crt {to}.key {to}.csr", show=f"# the certificate goes to {to}.crt, its key to {to}.key")
    return [new_place(KEYS), first, *make]


def tls(ui, s, plan, cert, key, done):
    return feature(ui, s, f"Use this certificate for {s[0]}?", "https",
                   f"listen 443 ssl;\nssl_certificate {cert};\nssl_certificate_key {key};\n", done, extra=plan)


CERTBOT = "certbot python3-certbot-nginx"
LIVE = "/etc/letsencrypt/live"


def why_no_certificate(out):
    """The reason Let's Encrypt gave, in plain words."""
    name = re.search(r"Domain: (\S+)", out)
    name = name.group(1) if name else "the name"
    for pattern, text in (
            (r"NXDOMAIN|no valid A(AAA)? records|DNS problem", f"{name} has no address in DNS. Set it where you bought the domain (an A record), and wait a few minutes."),
            (r"Timeout during connect|likely firewall", "Let's Encrypt can't reach this server on port 80. Open it in the firewall (type: open port 80), and in your router or cloud settings."),
            (r"Connection refused", f"Nothing answers on port 80 at the address of {name}. Does the name point to this server?"),
            (r"Invalid response|unauthorized|incorrect validation", f"Another server answered for {name}. The name has to point to this one."),
            (r"rateLimited|too many (certificates|failed|requests)", "It was tried too often. Let's Encrypt allows it again later, mostly after an hour, sometimes after a week."),
            (r"CAA record", f"The owner of {name} only allows other companies to make certificates (a CAA record in DNS)."),
            (r"Max retries|NewConnectionError|Name or service not known|Temporary failure in name|ConnectionError|timed out", "This server can't reach Let's Encrypt. To see why, type: check my network"),
            (r"another instance of certbot", "certbot is busy with something else right now. Try again in a minute.")):
        if re.search(pattern, out, re.I):
            return text
    return None


def own_https(ui, s):
    """The certificate that stands in the site's own file, not in j++'s part."""
    return next(iter(system.site_values(s[2], "ssl_certificate")), None)


@action("sites.https")
@guided("Free HTTPS certificate", "Which site", "Always https")
def free_certificate(ui, w, target=None, **said):
    s = site(ui, w, target)
    other = own_https(ui, s)
    if other:
        try:
            days = in_words(read_certificate(read(ui, other) or "")[0])
        except ValueError:
            days = "but I can't read it"
        ui.say(f"{s[0]} has a certificate already: {days}." + (" It renews by itself." if other.startswith(LIVE) else ""))
        return
    names = [d for d in system.site_values(s[2], "server_name") if "." in d and "*" not in d and not is_domain(d)]
    if not names:
        ui.say(f"{s[0]} has no domain yet, and a certificate is for a domain. Type: add domain to {s[0]}", bad=True)
        return
    always = w.pick("Always https", [(True, "Yes, visitors always get https"), (False, "No, http keeps working too")])
    code, plugins = system.run(["certbot", "plugins"]) if system.have("certbot") and not system.have("snap") else (1, "")
    if not re.search(r"^\* nginx", plugins, re.M) and not need(ui, CERTBOT, "certbot gets free certificates from Let's Encrypt, and renews them by itself.", "certbot"):
        return
    ui.say("Looking where the names point...")
    unknown, elsewhere, mine = [], [], set(system.run(["hostname", "-I"])[1].split() + [public_address()])
    for n in names:
        try:
            if not {a[4][0] for a in system.aside(socket.getaddrinfo)(n, None)} & mine:
                elsewhere.append(n)
        except socket.gaierror as e:
            if e.errno == socket.EAI_AGAIN:
                ui.say("The DNS servers don't answer, so I can't see where the names point. Type: test dns", bad=True)
                return
            unknown.append(n)
    names = [n for n in names if n not in unknown]
    if not names:
        ui.say(f"{' and '.join(unknown)} {'has' if len(unknown) == 1 else 'have'} no address yet, so there can't be a certificate. Set it where you bought the domain (an A record).", bad=True)
        return
    lines = [f"Let's Encrypt gives a free certificate for {' and '.join(names)}. It lasts 90 days and renews by itself.",
             "It checks the names over port 80, so that has to be open to the internet. You agree to its rules: letsencrypt.org/repository"]
    lines += [f"Left out, because there is no address in DNS yet: {' '.join(unknown)}"] * bool(unknown)
    lines += [f"Careful: {' and '.join(elsewhere)} may point to another server. Then this doesn't work."] * bool(elsewhere)
    folder, to = f"{OWN}/{s[0]}", f"{LIVE}/{s[0]}"
    text = f"listen 443 ssl;\nssl_certificate {to}/fullchain.pem;\nssl_certificate_key {to}/privkey.pem;\n"
    plan = [Run(f"certbot certonly --nginx --non-interactive --agree-tos --register-unsafely-without-email --expand --cert-name {q(s[0])} --deploy-hook 'systemctl reload nginx' "
                + " ".join(f"-d {q(n)}" for n in names), timeout=400, explain=why_no_certificate),
            Run(f"mkdir -p {q(folder)}"), Put(f"{folder}/https.conf", text)]
    if always:
        plan.append(Put(f"{folder}/force-https.conf", FORCE))
    if system.have("ufw"):
        plan.append(Run("ufw allow 443/tcp", undo=None if "443" in system.run(["ufw", "show", "added"])[1] else "ufw delete allow 443/tcp"))
    carry_out(ui, f"Get a free certificate for {s[0]}?", plan + [Put(s[2], included(ui, s)), CHECK, RELOAD], f"https works on {s[0]}. Look: https://{names[0]}", lines,
              undo_what=f"{s[0]} works without https again. The certificate stays")


@action("https.own")
@guided("Add your own certificate", "Which site", "Certificate file", "Key file")
def own_certificate(ui, w, target=None, **said):
    s = site(ui, w, target)
    cert = os.path.expanduser(w.ask("Certificate file", "Path of the certificate (.crt or .pem):", check=there))
    key = os.path.expanduser(w.ask("Key file", "Path of its private key (.key):", check=there))
    try:
        days, issuer, names = read_certificate(read(ui, cert) or "")
    except ValueError:
        ui.say(f"{cert} isn't a certificate.", bad=True)
        return
    _, a = look(ui, "openssl", "x509", "-noout", "-pubkey", data=read(ui, cert))
    _, b = look(ui, "openssl", "pkey", "-pubout", data=read(ui, key))
    if a.strip() != b.strip():
        ui.say("This key doesn't belong to this certificate. Ask for the key that was made with it.", bad=True)
        return
    to = f"/etc/ssl/jpp/{s[0]}"
    tls(ui, s, put_pair(to, Run(f"install -m 644 {q(cert)} {to}.crt"), Run(f"install -m 600 {q(key)} {to}.key")),
        f"{to}.crt", f"{to}.key", f"{s[0]} uses your certificate for {' '.join(names[:3])}, with {in_words(days)}.")


@action("https.selfsigned")
@guided("Make a test certificate", "Which site")
def self_signed(ui, w, target=None, **said):
    s = site(ui, w, target)
    names = [d for d in system.site_values(s[2], "server_name") if d != "_"] or [socket.gethostname()]
    to = f"/etc/ssl/jpp/{s[0]}"
    alt = ",".join(f"DNS:{n}" for n in names)
    tls(ui, s, put_pair(to,
                Run(f"openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj /CN={q(names[0])} -addext subjectAltName={q(alt)} "
                    f"-keyout {to}.key -out {to}.crt"), Run(f"chmod 600 {to}.key")),
        f"{to}.crt", f"{to}.key", f"https works on {s[0]}. Browsers warn, because nobody they know signed it.")


@action("https.request")
@guided("Ask a company for a certificate", "Domain", "Company", "Country")
def request(ui, w, target=None, **said):
    domain = w.ask("Domain", "Which domain?", given=target, check=is_domain)
    company = w.ask("Company", "Name of the company:", check=lambda t: "Leave out / and quotes." if re.search(r"[/'\"]", t) else None)
    country = w.ask("Country", "Country, in two letters (like IN, DE or US):",
                    check=lambda t: None if re.fullmatch(r"[A-Za-z]{2}", t) else "Two letters, like IN")
    to = f"/etc/ssl/jpp/{domain}"
    if carry_out(ui, f"Make a certificate request for {domain}?", put_pair(to,
            Run(f"openssl req -new -newkey rsa:2048 -nodes -subj {q(f'/C={country.upper()}/O={company}/CN={domain}')} "
                f"-addext subjectAltName=DNS:{domain} -keyout {to}.key -out {to}.csr"), Run(f"chmod 600 {to}.key")),
            f"The request is in {to}.csr. The key stays here in {to}.key."):
        ui.page("Certificate request", f"Send this text to the company that makes the certificate.\nWhen it comes back, type: "
                                       f"add your own certificate\nIts key is {to}.key\n\n" + (read(ui, to + ".csr") or ""))


@action("https.force")
@guided("Always use HTTPS", "Which site")
def force(ui, w, target=None, **said):
    s = site(ui, w, target)
    if has(s, "force-https"):
        switch_off(ui, s, f"Allow plain http on {s[0]} again?", "force-https", f"{s[0]} works with http and https.")
        return
    text = (read(ui, s[2]) or "") + "".join(read(ui, f) or "" for f in glob.glob(f"{OWN}/{s[0]}/*.conf"))
    if "ssl_certificate" not in text:
        ui.say(f"{s[0]} has no certificate yet, so https doesn't work there. First: free certificate", bad=True)
        return
    feature(ui, s, f"Always use https on {s[0]}?", "force-https", FORCE,
            f"Visitors of {s[0]} always get https.")


@action("https.revoke")
@guided("Revoke a certificate", "Which one")
def revoke(ui, w, target=None, **said):
    ok, out = look(ui, "ls", "/etc/letsencrypt/live", root=True)
    names = [n for n in out.split() if n != "README"] if ok else []
    name = w.pick("Which one", names, empty="There are no free certificates here.")
    plan, lines = [], ["Browsers stop trusting it, everywhere. Do this when somebody else got its key."]
    for sname, _, path in system.nginx_sites():
        if any(f"{LIVE}/{name}/" in v for v in system.site_values(path, "ssl_certificate")):
            ui.say(f"The site {sname} still uses it in its own settings, and would stop. Take the lines with ssl_ out first: edit site {sname}", bad=True)
            return
        if f"{LIVE}/{name}/" in (read(ui, f"{OWN}/{sname}/https.conf") or ""):
            lines.append(f"{sname} works without https after this, until it gets a new certificate.")
            plan += [Run(f"mv -f {f} {f}.off", undo=f"mv -f {f}.off {f}") for f in (q(f"{OWN}/{sname}/{n}.conf") for n in ("https", "force-https") if has((sname,), n))]
    if plan:
        plan += [CHECK, RELOAD]
    plan.append(Run(f"certbot revoke --non-interactive --cert-name {q(name)} --delete-after-revoke", explain=why_no_certificate))
    carry_out(ui, f"Revoke the certificate of {name}?", plan, f"The certificate of {name} is revoked and deleted.", lines + ["This can't be undone."], level=2, name=name, undoable=False)


@action("https.alert")
def expiry_alert(ui, target=None):
    from . import watch
    watch.certificate_alert(ui)


# ---------- domains ----------

@action("domains.list")
def domains(ui, target=None):
    rows = [(d, n, "on" if on else "off") for n, on, p in system.nginx_sites() for d in system.site_values(p, "server_name")]
    ui.page("Domains on this server", table([(("any other name" if d == "_" else d), n, on) for d, n, on in rows],
                                            ["Domain", "Site", ""], of=lambda r: Thing("domain", r[0], site=r[1]) if r[0] != "any other name" else Thing("site", r[1])) or "No sites yet.")


@action("domains.site")
@guided("Which site uses a domain?", "Domain")
def domain_site(ui, w, target=None, **said):
    domain = w.ask("Domain", "Which domain?", given=said.get("domain") or target, check=is_domain)
    rows = [(n, "on" if on else "off", (system.site_values(p, "root") or ["-"])[0]) for n, on, p in system.nginx_sites() if domain in system.site_values(p, "server_name")]
    if rows:
        ui.page(f"Sites that use {domain}", table(rows, ["Site", "", "Folder"], of="site"))
    else:
        rest = [n for n, on, p in system.nginx_sites() if on and "_" in system.site_values(p, "server_name")]
        ui.say(f"No site here has the name {domain}." + (f" Visitors who type it get the site {rest[0]}." if rest else ""))


def server_names(text, change):
    """Change the list of names in every server_name line."""
    for m in reversed(system.nginx_lines(text, "server_name")):
        text = text[:m.start(3)] + (" ".join(change(m.group(3).split())) or "_") + text[m.end(3):]
    return text


@action("domains.add")
@guided("Add a domain to a site", "Domain", "Which site")
def domain_add(ui, w, target=None, **said):
    domain = w.ask("Domain", "Which domain?", given=said.get("domain") or target, check=is_domain)
    s = site(ui, w, said.get("site"))
    text = server_names(read(ui, s[2]) or "", lambda n: [x for x in n if x not in ("_", domain)] + [domain])
    carry_out(ui, f"Add {domain} to {s[0]}?", [Put(s[2], text), CHECK, RELOAD], f"{s[0]} answers to {domain} now.",
              [f"The domain must also point to this server. Check that with: does {domain} point here"])


@action("domains.remove")
@guided("Remove a domain from a site", "Which site", "Domain")
def domain_remove(ui, w, target=None, **said):
    target = said.get("domain") or target
    owner = next((n for n, on, p in system.nginx_sites() if target and target in system.site_values(p, "server_name")), None)
    s = site(ui, w, owner)
    names = [d for d in system.site_values(s[2], "server_name") if d != "_"]
    domain = w.pick("Domain", sorted(set(names)), given=target if target in names else None, empty=f"{s[0]} has no domain of its own.")
    carry_out(ui, f"Remove {domain} from {s[0]}?", [
        Put(s[2], server_names(read(ui, s[2]) or "", lambda n: [x for x in n if x != domain])), CHECK, RELOAD],
        f"{s[0]} doesn't answer to {domain} any more.")


@action("domains.check")
@guided("Does a domain point here?", "Domain")
def domain_check(ui, w, target=None, **said):
    name = w.ask("Domain", "Which domain?", given=said.get("domain") or target, check=is_domain)
    ui.ready()
    try:
        theirs = sorted({a[4][0] for a in system.aside(socket.getaddrinfo)(name, None)})
    except socket.gaierror as e:
        ui.say(f"I can't look up {name}: {system.no_answer(e)}" if e.errno == socket.EAI_AGAIN else
               f"{name} has no address yet. Set it where you bought the domain (an A record).", bad=True)
        return
    mine = system.run(["hostname", "-I"])[1].split()
    outside = public_address()
    hit = set(theirs) & set(mine + [outside])
    ui.page(f"Does {name} point here?", ("Yes, it points here." if hit else "No, it points somewhere else.") + "\n\n" + table([
        (f"{name} points to", ", ".join(theirs)), ("This server's addresses", ", ".join(mine)),
        ("Seen from the internet", outside or "unknown")]) +
        ("" if hit else "\n\nIf this server is behind a router, the router must pass ports 80 and 443 on to it."))


@system.aside
def public_address():
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip", "https://icanhazip.com"):
        try:
            with urllib.request.urlopen(url, timeout=4) as r:
                text = r.read(100).decode().strip()
            if re.fullmatch(r"[0-9a-fA-F.:]+", text):
                return text
        except (OSError, ValueError):
            continue
    return ""


def redirect(ui, source, to, done, home=None, keep=None):
    """home, keep: the file of a site that has to answer to this other name, in the same change."""
    name = "redirect-" + source
    path, link = f"/etc/nginx/sites-available/{name}", f"/etc/nginx/sites-enabled/{name}"
    plan = [Put(path, f"server {{\n    listen 80;\n    server_name {source};\n    return 301 {to}$request_uri;\n}}\n")]
    if not os.path.lexists(link):
        plan.append(Run(f"ln -s {q(path)} {q(link)}", undo=f"rm -f {q(link)}"))
    for n, on, p in system.nginx_sites():                       # the name can only live in one place
        names = system.site_values(p, "server_name")
        new = [keep] if p == home and keep not in names else []
        if n != name and (source in names or new):
            plan.append(Put(p, server_names(read(ui, p) or "", lambda x, new=new: [d for d in x if d != source] + new)))
    carry_out(ui, f"Send {source} to {to}?", plan + [CHECK, RELOAD], done)


@action("domains.redirect")
@guided("Send a domain elsewhere", "From", "To")
def domain_redirect(ui, w, target=None, **said):
    source = w.ask("From", "Which domain should go elsewhere?", given=said.get("domain") or target, check=is_domain)
    to = said.get("url")
    to = w.ask("To", "Where to? Like https://www.example.com", given=to and (to if "://" in to else "https://" + to), check=is_url)
    redirect(ui, source, to.rstrip("/"), f"{source} goes to {to} now.")


@action("domains.www")
@guided("www or no www", "Which site", "Which one stays")
def www(ui, w, target=None, **said):
    s = site(ui, w, target)
    names = [d for d in system.site_values(s[2], "server_name") if "." in d]
    if not names:
        ui.say(f"{s[0]} has no domain yet. Type: add a domain")
        return
    bare = names[0].removeprefix("www.")
    keep = w.pick("Which one stays", [(bare, f"{bare}   (www goes to it)"), (f"www.{bare}", f"www.{bare}   (without www goes to it)")])
    other = f"www.{bare}" if keep == bare else bare
    safe = "https" if re.search(r"listen[^;]*\b443\b", read(ui, s[2]) or "") else "http"
    redirect(ui, other, f"{safe}://{keep}", f"{other} goes to {keep} now.", s[2], keep)


@action("domains.subdomain")
@guided("Add a subdomain", "Subdomain", "What should it show")
def subdomain(ui, w, target=None, **said):
    name = w.ask("Subdomain", "The whole name, like blog.example.com:", given=said.get("domain") or target, check=is_domain)
    what = w.pick("What should it show", [("new", "A new site of its own"), ("old", "A site that is already here"),
                                          ("app", "An app on a port")])
    if what == "new":
        actions.ACTIONS["sites.add"](ui, name.split(".")[0], domain=name)
    elif what == "old":
        domain_add(ui, name)
    else:
        proxy(ui, None, domain=name)


@action("domains.lookup")
@guided("DNS records of a domain", "Domain")
def records(ui, w, target=None, **said):
    name = w.ask("Domain", "Which domain?", given=said.get("domain") or target, check=is_domain)
    if not need(ui, "bind9-dnsutils", "The program dig asks for all kinds of records.", "dig"):
        return
    rows = []
    for kind, means in (("A", "Address"), ("AAAA", "Address (IPv6)"), ("CNAME", "Other name for"), ("MX", "Mail goes to"),
                        ("NS", "Looked after by"), ("TXT", "Text"), ("CAA", "Who may make certificates")):
        ok, out = look(ui, "dig", "+short", "+time=3", "+tries=1", name, kind)
        if not ok:
            ui.say(f"The DNS servers don't answer, so I can't look up {name}. Type: test dns", bad=True)
            return
        rows += [(means if n == 0 else "", ln) for n, ln in enumerate(out.splitlines()) if ln and not ln.startswith(";")]
    if not rows and "status: NXDOMAIN" in look(ui, "dig", "+time=3", "+tries=1", name)[1]:
        ui.say(f"There's no domain {name}. Is it spelled right?", bad=True)
        return
    ui.page(f"DNS records of {name}", table(rows) or f"{name} is known, but it has no records.")


# ---------- the logs of sites ----------

def log_text(ui, kind, n=400):
    """The newest lines of all access or error logs together."""
    files = sorted(glob.glob(f"{LOGS}/*{kind}.log")) or [f"{LOGS}/{kind}.log"]
    ok, out = look(ui, "tail", "-q", "-n", str(n), *files, root=True)
    return out.strip() if ok else ""


def log_line(text):
    """What a line of a site's log is about: the visitor in it."""
    m = re.match(r"([0-9a-fA-F.:]+) \S+ \S+ \[", text) or re.search(r"\bclient: ([0-9a-fA-F.:]+)", text)
    return Thing("visit", m.group(1) if m else "", line=text, title=f"Visit from {m.group(1)}" if m else "This line") if text.strip() and not text.startswith("# /") else None


def show_logs(ui, title, kind, n, empty):
    text = log_text(ui, kind, n)
    ui.page(title, text or empty, command=f"tail {LOGS}/*{kind}.log", things=log_line if text else None)


VISIT = re.compile(r'^(\S+) \S+ \S+ \[(\d+)/(\w+)/(\d+):(\d+):[^\]]*\] "(?:\w+ )?(\S*)[^"]*" (\d{3})')


MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def visits(ui):
    """The visits of all sites, the newest last. Each site has a log of its own, so they are put in order here."""
    def when(line):
        d, mon, y, clock = re.search(r"\[(\d+)/(\w+)/(\d+):([\d:]+)", line).groups()
        return y, MONTHS.index(mon) if mon in MONTHS else 0, int(d), clock
    return [VISIT.match(ln).groups() for ln in sorted(filter(VISIT.match, log_text(ui, "access", 50000).splitlines()), key=when)]


@action("sitelogs.access")
def recent_visits(ui, target=None):
    rows = [(f"{d} {mon} {h}h", ip, code, page) for ip, d, mon, _, h, page, code in visits(ui)[-200:]]
    ui.page("Recent visits (newest last)", table(rows, ["When", "Who", "Answer", "Page"], of=lambda r: Thing("visit", r[1], line="  ".join(r), title=f"Visit from {r[1]}"))
            or "No visits yet.")


@action("sitelogs.visitor")
@guided("What one visitor did", "Address")
def one_visitor(ui, w, target=None, **said):
    seen = visits(ui)
    ip = said.get("ip") or target or w.pick("Address", [a for a, _ in collections.Counter(v[0] for v in seen).most_common(40)], empty="No visits yet.")
    rows = [(f"{d} {mon} {h}h", code, page) for a, d, mon, _, h, page, code in seen if a == ip]
    wrong = sum(1 for r in rows if r[1] >= "400")
    ui.page(f"Visits from {ip} (newest last)", f"{system.many(len(rows), 'visit')}, {wrong} with an error.\n\n" +
            table(rows[-300:], ["When", "Answer", "Page"]) if rows else f"{ip} didn't visit a site here lately.", things=Thing("visit", ip, title=f"Visitor {ip}"))


@action("sitelogs.today")
@guided("Errors of a site today", "Which site")
def errors_today(ui, w, target=None, **said):
    s = site(ui, w, said.get("site") or target)
    parts, day = [], time.strftime("%d/%b/%Y")
    ok, out = look(ui, "tail", "-q", "-n", "50000", *([v for v in system.site_values(s[2], "access_log") if v.startswith("/")] or [f"{LOGS}/access.log"]), root=True)
    count = collections.Counter((m.group(7), m.group(6)) for m in map(VISIT.match, out.splitlines() if ok else []) if m and m.group(7) >= "400" and "/".join(m.group(2, 3, 4)) == day)
    if count:
        parts.append("Pages that didn't work today:\n\n" + table([(str(n), code, page, CODES.get(code, "")) for (code, page), n in count.most_common(40)], ["Times", "Error", "Page", ""]))
    ok, out = look(ui, "tail", "-q", "-n", "20000", *([v for v in system.site_values(s[2], "error_log") if v.startswith("/")] or [f"{LOGS}/error.log"]), root=True)
    lines = [ln for ln in (out.splitlines() if ok else []) if ln.startswith(time.strftime("%Y/%m/%d"))]
    if lines:
        parts.append("What the web server wrote today, newest last:\n\n" + "\n".join(lines[-100:]))
    ui.page(f"Errors today on {s[0]}", "\n\n".join(parts) or f"No errors on {s[0]} today.", things=Thing("site", s[0]))


@action("sitelogs.live")
def live_visits(ui, target=None):
    notepad.live(ui, "Live site logs", ["sh", "-c", f"exec tail -q -n 50 -F {LOGS}/*.log"], root=True)


@action("sitelogs.search")
@guided("Search the site logs", "What")
def search_visits(ui, w, target=None, **said):
    text = w.ask("What", "Search the site logs for:", given=said.get("text") or target)
    if not os.path.isdir(LOGS):
        ui.say("There are no site logs on this server: nginx isn't installed." if not system.have("nginx") else "There are no site logs yet.")
        return
    ok, out = look(ui, "grep", "-rhiFs", "--", text, LOGS, root=True)
    ui.page(f"Site logs with {text}", "\n".join(out.splitlines()[-400:]) or "No lines match.")


def counted(ui, title, values, head, empty="No visits yet.", of=None):
    rows = collections.Counter(values).most_common(40)
    ui.page(title, table([(str(c), v) for v, c in rows], ["Times", head], of=of) or empty)


@action("sitelogs.top")
def top_pages(ui, target=None):
    counted(ui, "Most visited pages", (v[5] for v in visits(ui)), "Page")


@action("sitelogs.visitors")
def top_visitors(ui, target=None):
    counted(ui, "Busiest visitors", (v[0] for v in visits(ui)), "Address", of=lambda r: Thing("visit", r[1], title=f"Visitor {r[1]}"))


CODES = {"400": "the request made no sense", "401": "a password is needed", "403": "not allowed", "404": "page not found",
         "405": "not allowed that way", "408": "too slow", "413": "the upload was too big", "429": "too many requests",
         "499": "the visitor didn't wait", "500": "the site has a mistake", "502": "the app behind the site isn't running",
         "503": "too busy or paused", "504": "the app behind the site was too slow"}


@action("sitelogs.codes")
def by_code(ui, target=None):
    counted(ui, "Errors by type", (f"{v[6]}  {CODES.get(v[6], '')}  {v[5]}" for v in visits(ui) if v[6] >= "400"),
            "Error and page", "No errors. All visits got their page.")


@action("sitelogs.days")
def by_day(ui, target=None):
    count = collections.OrderedDict()
    for v in visits(ui):
        day = f"{v[1]} {v[2]}"
        count[day] = count.get(day, 0) + 1
    most = max(count.values(), default=1)
    ui.page("Visits per day", table([(d, str(c), S["full"] * max(1, round(40 * c / most))) for d, c in count.items()],
                                    ["Day", "Visits", ""]) or "No visits yet.")


@action("sitelogs.save")
def save_logs(ui, target=None):
    to = os.path.expanduser(f"~/site-logs-{time.strftime('%Y%m%d-%H%M')}.tar.gz")
    if carry_out(ui, "Save a copy of the site logs?", [Run(f"tar -czf {q(to)} -C /var/log nginx"),
                                                      Run(f"chown {system.me()}: {q(to)}")], f"Saved in {to}.", ask=False):
        actions.ACTIONS["files.download"](ui, to)


@action("sitelogs.clean")
def clean_logs(ui, target=None):
    ok, out = look(ui, "find", LOGS, "-name", "*.gz", "-o", "-name", "*.log.[0-9]*", root=True)
    n = len(out.split()) if ok else 0
    if not n:
        ui.say("There are no old site logs.")
        return
    carry_out(ui, f"Delete {system.many(n, 'old log file')}?", [Run(f"find {LOGS} -name '*.gz' -delete -o -name '*.log.[0-9]*' -delete")],
              f"{system.many(n, 'old log file')} deleted.", ["The newest logs stay."], level=2, name="delete")


# ---------- mail and PHP ----------

MSMTP = "/etc/msmtprc"                  # for everybody: hand it to the small mail service of this server
ACCOUNT = "/etc/jpp/msmtprc"            # only for that service: the account at the mail provider
SECRET = "/etc/jpp/mail-password"
MAILER = "jpp-mail"


@action("mail.setup")
@guided("Let this server send mail", "Mail server", "Port", "Login name", "Sender")
def mail_setup(ui, w, target=None, **said):
    if os.path.exists("/etc/postfix/jpp-domains"):
        ui.say("This server has its own mail server, so it can send mail already. To send it through a provider, type: send mail through a provider")
        return
    host = w.ask("Mail server", "Outgoing mail server, like smtp.example.com:", check=is_domain)
    port = w.ask("Port", "Its port:", "587", check=is_port)
    user = w.ask("Login name", "Login name there:", optional=True, check=is_login)
    word = w.ask("Password", "Password there:", secret=True) if user else ""
    sender = w.ask("Sender", "Mails come from:", user if "@" in user else "", check=is_email)
    if not need(ui, "msmtp-mta", "msmtp hands the mail of this server to your mail provider.", "msmtp"):
        return
    login = f'auth on\nuser {user}\npasswordeval "cat {SECRET}"\n' if user else "auth off\n"
    account = (f"# Written by j++. The account at the mail provider, only for {MAILER}.service.\ndefaults\ntls on\ntls_starttls {'off' if port == '465' else 'on'}\n"
               f"syslog on\n\naccount default\nhost {host}\nport {port}\nfrom {sender}\n{login}")
    # Everybody may send, but nobody may read the password. So a small service on this server has it, and programs hand their mail to that.
    door = next((m.group(1) for m in [re.search(r"--port=(\d+)", read(ui, f"/etc/systemd/system/{MAILER}.service") or "")] if m), None) or \
        ("2525" if look(ui, "ss", "-Hltn", "sport = :25")[1].strip() else "25")
    everybody = (f"# Written by j++. All mail of this server goes to {MAILER}.service, and from there to {host}.\ndefaults\ntls off\nauth off\n\n"
                 f"account default\nhost 127.0.0.1\nport {door}\nfrom {sender}\n")
    unit = (f"# Made with j++.\n[Unit]\nDescription=Hands the mail of this server to {host} (made with j++)\nAfter=network-online.target\nWants=network-online.target\n\n[Service]\n"
            f"ExecStart=/usr/bin/msmtpd --interface=127.0.0.1 --port={door} --command='/usr/bin/msmtp -C {ACCOUNT} --'\nDynamicUser=yes\nSupplementaryGroups=msmtp\n"
            "AmbientCapabilities=CAP_NET_BIND_SERVICE\nCapabilityBoundingSet=CAP_NET_BIND_SERVICE\nNoNewPrivileges=yes\nProtectHome=yes\nRestart=on-failure\nRestartSec=5\n\n"
            "[Install]\nWantedBy=multi-user.target\n")
    refresh, again = "systemctl daemon-reload", f"systemctl restart {MAILER}"
    guard, shut = "/etc/apparmor.d/local/usr.bin.msmtp", "/etc/apparmor.d/disable/usr.bin.msmtp"      # AppArmor may allow msmtp only its usual file
    closed = os.path.exists(guard) and not os.path.lexists(shut) and ACCOUNT not in (read(ui, guard) or "")
    reload_ = "apparmor_parser -r /etc/apparmor.d/usr.bin.msmtp"
    old = system.unit_exists(MAILER)
    plan = [Run("install -d -m 755 /etc/jpp"), Put(ACCOUNT, account, "640"), Run(f"chgrp msmtp {ACCOUNT}"),
            *([Put(SECRET, word + "\n", "640", secret=True), Run(f"chgrp msmtp {SECRET}")] if user else []), Put(MSMTP, everybody, "644"),
            *([Put(guard, (read(ui, guard) or "") + f"{ACCOUNT} r,\n"), Run(reload_, undo=reload_, fine=True)] if closed else []),
            Put(f"/etc/systemd/system/{MAILER}.service", unit, "644"), Run(refresh, undo=refresh),
            Run(f"systemctl enable -q {MAILER} && {again}", undo=again if old else f"systemctl disable --now {MAILER}"),
            Run(f"for i in 1 2 3 4 5 6 7 8 9 10; do ss -Hltn 'sport = :{door}' | grep -q . && exit 0; sleep 0.3; done; systemctl status --no-pager {MAILER}; exit 1", show=f"(wait until {MAILER} is ready)")]
    if carry_out(ui, f"Send mail through {host}?", plan, "Mail is set up. Next: send a test mail",
                 [f"All mail of this server goes to {host}, port {port}, as {sender}. Websites and people here can send too.",
                  *[f"The password is kept in {SECRET}, which only admins can read."] * bool(user)]):
        ui.sender = sender


def send_mail(to, subject, text, files=()):
    """Send a mail with the server's own mail program. files: [(name, bytes)] to go with it. Returns (worked, reason)."""
    from email.message import EmailMessage
    if not system.have("sendmail"):
        return False, "This server can't send mail yet. Type: set up mail"
    mail = EmailMessage()
    mail["To"], mail["Subject"] = to, subject
    sender = re.search(r"^from (\S+)", _own_config(), re.M)
    if sender:
        mail["From"] = sender.group(1)
    mail.set_content(text)
    for name, data in files:
        mail.add_attachment(data, maintype="application", subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet" if name.endswith(".xlsx") else "octet-stream", filename=name)
    code, out = system.run(["/usr/sbin/sendmail", "-t"], timeout=40, input_text=mail.as_string())
    if code != 0 and os.path.exists(ACCOUNT):               # past the small service: that works without it, or tells the reason
        code, out = system.run(["msmtp", "-C", ACCOUNT, "-t"], timeout=40, input_text=mail.as_string())
    return code == 0, out.strip()


def _own_config():
    try:
        with open(MSMTP) as f:
            return f.read()
    except OSError:
        return ""


@action("mail.test")
@guided("Send a test mail", "To")
def mail_test(ui, w, target=None, **said):
    to = w.ask("To", "Send it to which address?", given=target if target and "@" in target else None, check=is_email)
    if not system.have("sendmail"):
        ui.say("This server can't send mail yet. Type: set up mail", bad=True)
        return
    text = f"Subject: Test from {socket.gethostname()}\nTo: {to}\n\nThis is a test mail from j++. Mail works.\n"
    ui.say("Sending...")
    # Not as an admin, because websites and people must be able to send too.
    code, out = ui.capture(["runuser", "-u", "nobody", "--", "/usr/sbin/sendmail", "-t"], root=True, input_text=text, timeout=60)
    if code != 0 and not ui.refused:
        code, why = ui.capture(["msmtp", "-C", ACCOUNT, "-t"] if system.unit_exists(MAILER) else ["/usr/sbin/sendmail", "-t"], root=True, input_text=text, timeout=60)
        if code == 0:
            ui.say(f"The mail to {to} is on its way, but only admins can send now, not websites and people. " +
                   (f"Type: what's wrong with {MAILER}" if system.unit_exists(MAILER) else "To repair that, type: set up mail"), bad=True)
            return
        out = why
    if code == 0:
        history.add(f"Sent a test mail to {to}", "sendmail -t", root=True)
        ui.say(f"The mail to {to} is on its way. Look in your inbox, and in spam.")
    else:
        ui.fail("The mail didn't go out", out)


@action("mail.queue")
def mail_queue(ui, target=None):
    if system.have("postqueue"):
        ok, out = look(ui, "postqueue", "-p", root=True)
        ui.page("Mail that is waiting", out, things=Thing("service", "postfix", state=system.is_active("postfix")))
    elif system.have("sendmail"):
        ui.say("No mail is waiting: this server hands every mail to your provider straight away.")
    else:
        ui.say("This server can't send mail yet. Type: set up mail")


def waiting_mail(ui):
    """How many mails wait in Postfix. None when there's no Postfix."""
    if not system.have("postqueue"):
        ui.say("No mail is waiting: this server hands every mail to your provider straight away." if system.have("sendmail") else "This server can't send mail yet. Type: set up mail")
        return None
    ok, out = look(ui, "postqueue", "-p", root=True)
    m = re.search(r"in (\d+) Requests?", out)
    return int(m.group(1)) if m else 0


@action("mail.retry")
def mail_retry(ui, target=None):
    n = waiting_mail(ui)
    if n == 0:
        ui.say("No mail is waiting.")
    elif n:
        if carry_out(ui, "Try the waiting mail again", [Run("postqueue -f")], f"{system.many(n, 'mail')} tried again now.", ask=False):
            system.rest(3)
            left = waiting_mail(ui)
            ui.say(f"All {system.many(n, 'mail')} went out." if not left else f"{system.many(left, 'mail')} still waiting. For the reason, type: show waiting mail", bad=bool(left))


@action("mail.clear")
def mail_clear(ui, target=None):
    n = waiting_mail(ui)
    if n == 0:
        ui.say("No mail is waiting.")
    elif n:
        carry_out(ui, f"Delete {system.many(n, 'waiting mail')}?", [Run("postsuper -d ALL")], "No mail is waiting any more.", ["These mails are never sent, and can't be brought back."], level=2, name="mail")


@action("php.versions")
def php_versions(ui, target=None):
    found = sorted(re.findall(r"php(\d\.\d)", " ".join(glob.glob("/usr/bin/php[0-9]*"))))
    rows = [(v, "running" if system.is_active(f"php{v}-fpm") == "active" else
             "stopped" if system.unit_exists(f"php{v}-fpm") else "only for the command line") for v in found]
    ui.page("PHP versions", table(rows, ["Version", "For websites"])) if rows else ui.say("PHP isn't installed. Type: install php")


@action("php.install")
def php_install(ui, target=None):
    if glob.glob("/usr/sbin/php-fpm*"):
        php_versions(ui)
    elif need(ui, "php-cli php-fpm php-mysql php-xml php-mbstring php-curl",
              "This is PHP with the parts most websites need.", "php"):
        ui.say("PHP is installed. Next: turn on PHP for a site")
