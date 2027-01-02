"""Ready-made websites (WordPress, Nextcloud...) and sites that come from Git.

A ready-made site gets everything it needs: its files, a database with a user of its own, PHP and a site in nginx. It is
set up to the end here, so nobody else can find an open installer on the internet first."""
import glob
import json
import os
import re
import time

from . import actions, databases, system
from .databases import lit
from .steps import (no_more, Put, Run, action, carry_out, guided, is_domain, is_email, is_name, is_url, lines_of, look, matches, need, q, read,
                    strong_password, table)
from .things import Thing
from .websites import CHECK, RELOAD

HOME = "/etc/jpp/webapps"               # what j++ installed: NAME.json
BASE = ["nginx", "mariadb-server", "php-fpm", "php-cli", "php-mysql", "php-curl", "php-gd", "php-mbstring", "php-xml", "php-zip", "php-intl", "unzip", "curl", "bzip2"]
SITE = """server {{
    listen 80;
    server_name {domain};

    root {root};
    index index.php index.html;
    client_max_body_size {size};

    access_log /var/log/nginx/{name}.access.log;
    error_log /var/log/nginx/{name}.error.log;
{rules}
}}
"""
FRONT = """
    location / {{
        try_files $uri $uri/ /index.php?$args;
    }}

    # settings, hidden files, and programs among the uploads are never shown or run (nginx takes the first rule that fits)
    location ~ /\\.(?!well-known) {{ deny all; }}
    location ~* /(?:uploads|files)/.*\\.php$ {{ deny all; }}

    location ~ \\.php$ {{
        include snippets/fastcgi-php.conf;
        fastcgi_pass unix:{sock};
        fastcgi_read_timeout 300;
    }}
    location ~* \\.(?:css|js|png|jpe?g|gif|webp|svg|ico|woff2?)$ {{ expires 30d; try_files $uri /index.php?$args; }}"""
CLOUD = """
    # as the makers of Nextcloud say
    add_header Referrer-Policy "no-referrer" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-Permitted-Cross-Domain-Policies "none" always;
    add_header X-Robots-Tag "noindex, nofollow" always;
    fastcgi_hide_header X-Powered-By;
    client_body_timeout 300s;
    fastcgi_buffers 64 4K;

    location = /robots.txt {{ allow all; }}
    location ^~ /.well-known {{
        location = /.well-known/carddav {{ return 301 /remote.php/dav/; }}
        location = /.well-known/caldav  {{ return 301 /remote.php/dav/; }}
        location /.well-known/acme-challenge {{ try_files $uri $uri/ =404; }}
        return 301 /index.php$request_uri;
    }}
    location ~ ^/(?:build|tests|config|lib|3rdparty|templates|data)(?:$|/) {{ return 404; }}
    location ~ ^/(?:\\.|autotest|occ|issue|indie|db_|console) {{ return 404; }}

    location ~ \\.php(?:$|/) {{
        rewrite ^/(?!index|remote|public|cron|core\\/ajax\\/update|status|ocs\\/v[12]|updater\\/.+|ocs-provider\\/.+|.+\\/richdocumentscode(_arm64)?\\/proxy) /index.php$request_uri;
        fastcgi_split_path_info ^(.+?\\.php)(/.*)$;
        set $path_info $fastcgi_path_info;
        try_files $fastcgi_script_name =404;
        include fastcgi_params;
        fastcgi_param SCRIPT_FILENAME $document_root$fastcgi_script_name;
        fastcgi_param PATH_INFO $path_info;
        fastcgi_param modHeadersAvailable true;
        fastcgi_param front_controller_active true;
        fastcgi_pass unix:{sock};
        fastcgi_intercept_errors on;
        fastcgi_request_buffering off;
        fastcgi_read_timeout 3600;
    }}
    location ~ \\.(?:css|js|mjs|svg|gif|ico|jpg|png|webp|wasm|tflite|map|ogg|flac|mp4|webm)$ {{ try_files $uri /index.php$request_uri; expires 6M; }}
    location ~ \\.(?:otf|woff2?)$ {{ try_files $uri /index.php$request_uri; expires 7d; }}
    location /remote {{ return 301 /remote.php$request_uri; }}
    location / {{ try_files $uri $uri/ /index.php$request_uri; }}"""

# Finishes WordPress like its own page in the browser would. The words come in over standard input.
WORDPRESS = """<?php
$w = json_decode(stream_get_contents(STDIN), true);
define('WP_INSTALLING', true);
$_SERVER['HTTP_HOST'] = $w['domain']; $_SERVER['REQUEST_URI'] = '/'; $_SERVER['SERVER_PROTOCOL'] = 'HTTP/1.1';
define('WP_SITEURL', $w['url']); define('WP_HOME', $w['url']);
require $w['root'] . '/wp-load.php';
require_once ABSPATH . 'wp-admin/includes/upgrade.php';
if (is_blog_installed()) { echo "It is installed already.\\n"; exit(1); }
add_filter('pre_wp_mail', '__return_true');
$r = wp_install($w['title'], $w['user'], $w['mail'], $w['seen'], '', wp_slash($w['word']));
if (is_wp_error($r) || !is_blog_installed()) { echo "WordPress could not finish.\\n"; exit(1); }
update_option('siteurl', $w['url']); update_option('home', $w['url']);
echo "ready\\n";
"""
NEWWORD = """<?php
$w = json_decode(stream_get_contents(STDIN), true);
$_SERVER['HTTP_HOST'] = 'localhost'; $_SERVER['REQUEST_URI'] = '/';
require $w['root'] . '/wp-load.php';
$u = get_user_by('login', $w['user']) ?: get_user_by('email', $w['user']);
if (!$u) { echo "There is no " . $w['user'] . " there. There are: " . implode(', ', array_map(fn($x) => $x->user_login, get_users(['number' => 20]))) . "\\n"; exit(1); }
wp_set_password($w['word'], $u->ID); echo "ready\\n";
"""
APPS = {        # name: (what it is, address of its newest version, address of its checksum, folder in the archive, needs memory)
    "wordpress": ("WordPress", "websites and blogs", "https://wordpress.org/latest.tar.gz", "https://wordpress.org/latest.tar.gz.sha1", "64M"),
    "nextcloud": ("Nextcloud", "your own cloud: files, calendar, contacts", "https://download.nextcloud.com/server/releases/latest.tar.bz2", "https://download.nextcloud.com/server/releases/latest.tar.bz2.sha256", "10G"),
    "drupal": ("Drupal", "bigger websites", "https://www.drupal.org/download-latest/tar.gz", "", "64M"),
}


def installed(ui=None):
    """{name of the site: {app, root, domain, database}} that j++ installed."""
    out = {}
    for f in sorted(glob.glob(f"{HOME}/*.json")):
        try:
            with open(f) as h:
                out[os.path.basename(f)[:-5]] = json.load(h)
        except (OSError, ValueError):
            pass
    return out


def version(d):
    for path, pattern in (("wp-includes/version.php", r"\$wp_version = '([^']+)'"), ("version.php", r"OC_VersionString = '([^']+)'"), ("core/lib/Drupal.php", r"const VERSION = '([^']+)'")):
        m = re.search(pattern, system_read(f"{d['root']}/{path}"))
        if m:
            return m.group(1)
    return ""


def system_read(path):
    try:
        with open(path, errors="replace") as f:
            return f.read(200000)
    except OSError:
        return ""


def php_sock():
    return next(reversed(sorted(glob.glob("/run/php/php*-fpm.sock"))), None)


def ready(ui, extra=()):
    """Web server, PHP and database for a ready-made site. Offers to install what is missing."""
    if system.web_server() == "apache2":
        ui.say("This server uses Apache. For ready-made sites, j++ needs nginx.", bad=True)
        return False
    have_db = [p for p in ("mariadb-server", "mysql-server", "default-mysql-server") if system.installed(p)]
    wanted = [p for p in [*BASE, *extra] if not (p == "mariadb-server" and have_db)]
    missing = [p for p in wanted if not system.installed(p)]
    if missing and not need(ui, " ".join(missing), "A ready-made site needs a web server, PHP and a database. These parts are missing.", missing[0]):
        return False
    if not php_sock():
        ui.say("PHP isn't running. Type: what's wrong with php", bad=True)
        return False
    return True


def database(ui):
    return next((e for e in databases.engines() if e.kind == "mysql"), None)


@action("webapp.new")
@guided("Install a ready-made website", "Which one", "Domain", "Title", "Admin name", "Password", "Mail address", "Found by Google")
def new(ui, w, target=None, **said):
    typed = getattr(ui, "typed", "").lower()
    app = w.pick("Which one", [(k, f"{v[0]}   {v[1]}") for k, v in APPS.items()] + [("other", "Another one, from a web address (.zip or .tar.gz)")], given=next((k for k in APPS if k in typed or k == target), None))
    url = "" if app != "other" else w.ask("Address of the file", "The address of the .zip or .tar.gz. You find it on the website of the maker:", check=lambda t: is_url(t) or (None if re.search(r"\.(zip|tar\.gz|tgz|tar\.bz2)(\?|$)", t) else "It must end in .zip, .tar.gz or .tar.bz2"))
    domain = w.ask("Domain", "Under which domain? Like shop.example.com", given=said.get("domain"), check=lambda t: is_domain(t) or (f"There's already a site for {t}." if taken(t) else None))
    name = domain
    whole = app in ("wordpress", "nextcloud")
    title = w.ask("Title", "The title of the website:", domain) if app == "wordpress" else ""
    user = w.ask("Admin name", "Your login name there. Better not admin, which attackers try first:", system.me() if system.me() != "root" else "", check=is_name) if whole else ""
    word, made = w.password() if whole else ("", False)
    mail = w.ask("Mail address", "Your mail address. It is needed when you forget the password:", check=is_email) if app == "wordpress" else ""
    seen = w.yes("Found by Google", "Yes, search engines may show it", "No, not yet") if app == "wordpress" else False
    if not ready(ui, ["php-bcmath", "php-gmp", "php-imagick", "php-apcu"] if app == "nextcloud" else []):
        return
    db = database(ui)
    if not db:
        ui.say("The database server isn't running. Type: restart the database", bad=True)
        return
    shown, _, source, sums, size = APPS.get(app, ("the website", "", url, "", "64M"))
    root, key = f"/var/www/{name}", re.sub(r"\W", "_", name)[:28]
    if os.path.isdir(root) and os.listdir(root):
        ui.say(f"{root} has files in it already. Move them away first.", bad=True)
        return
    secret = strong_password(24)
    pack = "/var/cache/jpp/" + re.sub(r"[^\w.]", "-", source.split("?")[0].rsplit("/", 2)[-1] if app != "drupal" else "drupal.tar.gz")
    unpack = f"unzip -q {pack} -d \"$t\"" if ".zip" in pack else f"tar xf {pack} -C \"$t\" --no-same-owner"
    check = f" && echo \"$(curl -fsSL {q(sums)} | grep -oE '^[0-9a-f]{{40,}}' | head -1)  {pack}\" | {'sha1sum' if sums.endswith('sha1') else 'sha256sum'} -c --status" if sums else ""
    rules = (CLOUD if app == "nextcloud" else FRONT).format(sock=php_sock())
    path, link = f"/etc/nginx/sites-available/{name}", f"/etc/nginx/sites-enabled/{name}"
    account = f"CREATE USER {lit(key)}@'localhost' IDENTIFIED BY {lit(secret)}; GRANT ALL PRIVILEGES ON {db.ident(key)}.* TO {lit(key)}@'localhost'; FLUSH PRIVILEGES;"
    plan = [Run(f"mkdir -p /var/cache/jpp && curl -fL --retry 2 -sS -o {pack} {q(source)}{check}", show=f"curl {source}" + "   (and compare its checksum)" * bool(sums), timeout=1500, explain=lambda out: "The download didn't work. Is this server on the internet?" if "curl:" in out else "The file was damaged on the way. Try again."),
            # an archive has all its files in one folder, or not
            Run(f"t=$(mktemp -d) && {unpack} && n=$(ls -A \"$t\" | wc -l) && s=\"$t\" && if [ \"$n\" = 1 ] && [ -d \"$t/$(ls -A \"$t\")\" ]; then s=\"$t/$(ls -A \"$t\")\"; fi && mkdir -p {q(root)} && cp -a \"$s\"/. {q(root)}/ && chown -R www-data:www-data {q(root)} && rm -rf \"$t\"",
                undo=f"rm -rf {q(root)}", show=f"unpack it into {root}", timeout=900),
            databases.sql(db, f"CREATE DATABASE {db.ident(key)} CHARACTER SET utf8mb4;", undo=f"DROP DATABASE IF EXISTS {db.ident(key)};"),
            databases.sql(db, account, undo=f"DROP USER IF EXISTS {lit(key)}@'localhost';", show=f"a database user {key} with a password of its own")]
    if app == "wordpress":
        plan += wordpress(root, key, secret, {"root": root, "domain": domain, "url": f"http://{domain}", "title": title, "user": user, "mail": mail, "word": word, "seen": bool(seen)})
    elif app == "nextcloud":
        plan += nextcloud(root, name, domain, key, secret, user, word)
    plan += [Put(path, SITE.format(domain=domain, name=name, root=root, size=size, rules=rules), "644"), Run(f"ln -s {q(path)} {q(link)}", undo=f"rm -f {q(link)}"), CHECK, RELOAD,
             Put(f"{HOME}/{name}.json", json.dumps({"app": app, "root": root, "domain": domain, "database": key, "user": user}, indent=1) + "\n", "644")]
    lines = [f"Its files go to {root}. It gets a database of its own ({key})."]
    lines += ["It updates itself."] if app == "wordpress" else ["Every 5 minutes it does its upkeep by itself."] if app == "nextcloud" else ["The last steps are in the browser. Do them straight away: until then, everybody who finds it could."]
    if not carry_out(ui, f"Install {shown} at {domain}?", plan, f"{shown} is ready: http://{domain} Next: a free certificate for {name}", lines, undo_what=f"Remove {shown} at {domain}, with everything in it"):
        return
    if not whole:
        ui.page("The last steps", f"Open http://{domain} in your browser now. It asks for the database:\n\nKind        MySQL or MariaDB\nServer      localhost\nDatabase    {key}\nUser        {key}\nPassword    {secret}\n\nWrite the password down now. j++ doesn't keep it.")
    elif made:
        ui.page("The new password", f"Address:   http://{domain}{'/wp-admin' if app == 'wordpress' else ''}\nName:      {user}\nPassword:  {word}\n\nWrite it down now. j++ doesn't keep it.")


def taken(domain):
    return os.path.exists(f"/etc/nginx/sites-available/{domain}") or any(domain in system.site_values(p, "server_name") for _, _, p in system.nginx_sites())


def php_text(text):
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def wordpress(root, key, secret, words):
    salts = "\n".join(f"define('{n}', {php_text(strong_password(64))});" for n in ("AUTH_KEY", "SECURE_AUTH_KEY", "LOGGED_IN_KEY", "NONCE_KEY", "AUTH_SALT", "SECURE_AUTH_SALT", "LOGGED_IN_SALT", "NONCE_SALT"))
    config = f"""<?php
// Written by j++
define('DB_NAME', {php_text(key)});
define('DB_USER', {php_text(key)});
define('DB_PASSWORD', {php_text(secret)});
define('DB_HOST', 'localhost');
define('DB_CHARSET', 'utf8mb4');
define('DB_COLLATE', '');
{salts}
$table_prefix = 'wp_';
define('WP_DEBUG', false);
define('FS_METHOD', 'direct');
if (($_SERVER['HTTP_X_FORWARDED_PROTO'] ?? '') === 'https') {{ $_SERVER['HTTPS'] = 'on'; }}
if (!defined('ABSPATH')) {{ define('ABSPATH', __DIR__ . '/'); }}
require_once ABSPATH . 'wp-settings.php';
"""
    file = "/var/cache/jpp/wordpress.php"
    return [Put(f"{root}/wp-config.php", config, "640", secret=True), Run(f"chown www-data:www-data {q(root + '/wp-config.php')}"), Put(file, WORDPRESS, "644"),
            Run(f"cd / && runuser -u www-data -- php {file}", data=json.dumps(words), show="WordPress sets itself up", timeout=200)]


def nextcloud(root, name, domain, key, secret, user, word):
    data = f"/srv/nextcloud/{name}"
    first = f"""<?php
$AUTOCONFIG = [
  'dbtype' => 'mysql', 'dbname' => {php_text(key)}, 'dbuser' => {php_text(key)}, 'dbpass' => {php_text(secret)}, 'dbhost' => 'localhost', 'dbtableprefix' => 'oc_',
  'adminlogin' => {php_text(user)}, 'adminpass' => {php_text(word)}, 'directory' => {php_text(data)},
];
"""
    occ = f"runuser -u www-data -- php {q(root + '/occ')}"
    unit = "jpp-" + re.sub(r"[^\w.-]", "-", name)
    service = f"[Unit]\nDescription=Upkeep of Nextcloud at {domain} (j++)\n\n[Service]\nType=oneshot\nUser=www-data\nExecStart=/usr/bin/php -f {root}/cron.php\n"
    timer = "[Unit]\nDescription=Upkeep of Nextcloud every 5 minutes (j++)\n\n[Timer]\nOnBootSec=5min\nOnUnitActiveSec=5min\n\n[Install]\nWantedBy=timers.target\n"
    return [Run(f"install -d -o www-data -g www-data -m 750 {q(data)}", undo=f"rm -rf {q(data)}"), Put(f"{root}/config/autoconfig.php", first, "640", secret=True), Run(f"chown www-data:www-data {q(root + '/config/autoconfig.php')}"),
            # the first visit does it
            Run(f"cd {q(root)} && runuser -u www-data -- php -d memory_limit=512M -r '$_SERVER[\"HTTP_HOST\"]=\"{domain}\"; $_SERVER[\"REQUEST_METHOD\"]=\"GET\"; $_SERVER[\"REQUEST_URI\"]=\"/index.php\"; $_SERVER[\"SCRIPT_NAME\"]=\"/index.php\"; $_SERVER[\"SCRIPT_FILENAME\"]=\"{root}/index.php\"; $_SERVER[\"REMOTE_ADDR\"]=\"127.0.0.1\"; require \"index.php\";' >/dev/null 2>&1; "
                f"rm -f config/autoconfig.php; {occ} status | grep -q 'installed: true' || {{ tail -3 {q(data)}/nextcloud.log 2>/dev/null; exit 1; }}", show="Nextcloud sets itself up", timeout=900),
            Run(f"{occ} config:system:set trusted_domains 0 --value={q(domain)} && {occ} config:system:set overwrite.cli.url --value={q('http://' + domain)} && {occ} config:system:set memcache.local --value={q(chr(92) + 'OC' + chr(92) + 'Memcache' + chr(92) + 'APCu')} && {occ} background:cron", show=f"php occ config:system:set trusted_domains 0 --value={domain}", timeout=200),
            Put(f"/etc/systemd/system/{unit}.service", service, "644"), Put(f"/etc/systemd/system/{unit}.timer", timer, "644"), Run("systemctl daemon-reload", undo="systemctl daemon-reload"), Run(f"systemctl enable -q --now {unit}.timer", undo=f"systemctl disable -q --now {unit}.timer")]


@action("webapp.list")
def show(ui, target=None):
    rows = installed()
    found = {d["root"] for d in rows.values()}
    more = [(p.split("/wp-includes")[0], "wordpress") for p in glob.glob("/var/www/*/wp-includes/version.php") + glob.glob("/var/www/*/*/wp-includes/version.php")]
    others = [(os.path.basename(r), {"app": a, "root": r, "domain": ""}) for r, a in more if r not in found]
    ui.page("Ready-made websites", table([(n, APPS.get(d["app"], ("made from a web address",))[0], version(d), f"http://{d['domain']}" if d["domain"] else "", d["root"]) for n, d in [*rows.items(), *others]], ["Site", "", "Version", "Address", "Folder"],
                                         of=[Thing("webapp", n, app=d["app"], root=d["root"], url=f"http://{d['domain']}" if d["domain"] else "") for n, d in [*rows.items(), *others]]) or "There are none yet. Type: install wordpress")


@action("webapp.password")
@guided("New password for WordPress", "Which site", "Login name", "Password")
def password(ui, w, target=None, **said):
    roots = {n: d["root"] for n, d in installed().items() if d["app"] == "wordpress"}
    for p in glob.glob("/var/www/*/wp-includes/version.php") + glob.glob("/var/www/*/*/wp-includes/version.php"):
        root = p.split("/wp-includes")[0]
        if root not in roots.values():
            roots[os.path.basename(root)] = root
    name = w.pick("Which site", [(n, f"{n}   {r}") for n, r in roots.items()], given=said.get("site") or target, empty="There is no WordPress on this server.")
    user = w.ask("Login name", "Whose password? The login name or mail address in WordPress:", installed().get(name, {}).get("user", ""))
    word, made = w.password(who=user)
    file = "/var/cache/jpp/wordpress-password.php"
    if carry_out(ui, f"Give {user} a new password in {name}?", [Put(file, NEWWORD, "644"), Run(f"cd / && runuser -u www-data -- php {file}", data=json.dumps({"root": roots[name], "user": user, "word": word}), show="WordPress saves the new password", timeout=60, explain=lambda out: out.strip() if "There is no" in out else None), Run(f"rm -f {file}")],
                 f"{user} has a new password in {name}.", undoable=False) and made:
        ui.page("The new password", f"Name:      {user}\nPassword:  {word}\n\nWrite it down now. j++ doesn't keep it.")


@action("webapp.remove")
@guided("Remove a ready-made website", "Which site")
def remove(ui, w, target=None, **said):
    rows = installed()
    name = w.pick("Which site", [(n, f"{n}   {APPS.get(d['app'], ('a website',))[0]}") for n, d in rows.items()], given=said.get("site") or target, empty="There are none of j++ here.")
    d, db = rows[name], database(ui)
    key = d["database"]
    path, link = f"/etc/nginx/sites-available/{name}", f"/etc/nginx/sites-enabled/{name}"
    save = f"/var/backups/jpp/webapps/{name}-{time.strftime('%Y%m%d-%H%M%S')}"
    unit = "jpp-" + re.sub(r"[^\w.-]", "-", name)
    plan = [Run(f"install -d -m 700 {q(save)}"), Run(f"rm -f {q(link)}", undo=f"ln -s {q(path)} {q(link)}"), CHECK, RELOAD]
    if db:
        plan.append(Run(f"set -o pipefail; {db.dump_line(key)} | gzip > {q(save + '/database.sql.gz')}", timeout=900))
    if d["app"] == "nextcloud":
        plan += [Run(f"systemctl disable -q --now {unit}.timer; rm -f /etc/systemd/system/{unit}.service /etc/systemd/system/{unit}.timer; systemctl daemon-reload", fine=True), Run(f"mv /srv/nextcloud/{q(name)} {q(save + '/data')}")]
    plan += [Run(f"mv {q(d['root'])} {q(save + '/files')}"), Run(f"mv {q(path)} {q(save + '/nginx.conf')}"), Run(f"mv {q(f'{HOME}/{name}.json')} {q(save + '/jpp.json')}")]
    if db:
        plan.append(databases.sql(db, f"DROP DATABASE IF EXISTS {db.ident(key)}; DROP USER IF EXISTS {lit(key)}@'localhost';"))
    carry_out(ui, f"Remove {name}?", plan, f"{name} is gone. Everything it had is kept in {save}.", ["Visitors can't open it any more. Its files and its database are saved first."], level=2, name=name, undoable=False)


# ---------- a site from Git ----------

GIT, REPOS = "/etc/jpp/git", "/srv/git-sites"
PULL = """#!/bin/sh
# Written by j++. It gets the newest version of {name} from Git, and does nothing when there is none.
cd {there} || exit 1
export GIT_TERMINAL_PROMPT=0 GIT_SSH_COMMAND='ssh -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile={keys}/known_hosts -o BatchMode=yes{ident}'
git fetch -q origin {branch} || exit 1
old=$(git rev-parse HEAD) && new=$(git rev-parse FETCH_HEAD) || exit 1
[ "$old" = "$new" ] && [ "$1" != again ] && {{ echo "nothing new"; exit 0; }}
git reset -q --hard "$new" || exit 1
{build}
echo "$(git log -1 --format='%h %s')"
"""
is_repo = matches(r"(https?://|ssh://|git@|file:///|/)[^\s'\"]+", "The address of the repository, like https://github.com/anita/website.git")


def git_sites():
    out = {}
    for f in sorted(glob.glob(f"{GIT}/*.json")):
        try:
            with open(f) as h:
                out[os.path.basename(f)[:-5]] = json.load(h)
        except (OSError, ValueError):
            pass
    return out


def runner(name, d, again=False):
    return f"runuser -u {d['user']} -- sh {q(f'{GIT}/{name}.sh')}" + " again" * again


def git_step(name, d, text="get the newest version"):
    return Run(runner(name, d, True), show=f"(as {d['user']}) git fetch, git reset --hard" + (f", {d['build']}" if d["build"] else ""), timeout=1800, explain=why_git)


def why_git(out):
    for pattern, text in ((r"Permission denied \(publickey|could not read Username|Authentication failed|terminal prompts disabled", "The server with the repository doesn't let this one in. Is it private? Then its key must be added there: type show the git key of a site"),
                          (r"not found|does not exist|does not appear to be", "There is no repository at that address, or it is private."), (r"access rights", "The server with the repository doesn't let this one in."), (r"couldn't find remote ref", "There is no such branch."), (r"Could not resolve host|unable to access|timed out", "This server can't reach the one with the repository.")):
        if re.search(pattern, out, re.I):
            return text
    return None


@action("gitsite.add")
@guided("Put a website online from Git", "Repository", "Branch", "Domain", "Folder in it", "Command", "Newest version by itself")
def add(ui, w, target=None, **said):
    if not actions._need_nginx(ui):
        return
    repo = w.ask("Repository", "The address of the repository, like https://github.com/anita/website.git", given=said.get("url") or target, check=is_repo)
    private = w.pick("Public or private", [(False, "Everybody may read it"), (True, "It is private: j++ makes a key for it")]) if repo.startswith(("git@", "ssh://")) else False
    branch = w.ask("Branch", "Which branch?", "main", check=lambda t: None if re.fullmatch(r"[\w./-]+", t) else "That doesn't look like the name of a branch.")
    domain = w.ask("Domain", "Under which domain? Like www.example.com", check=lambda t: is_domain(t) or (f"There's already a site for {t}." if taken(t) else None))
    sub = w.ask("Folder in it", "Which folder in the repository is shown? Like public or dist. A dot means all of it.", ".", check=lambda t: None if re.fullmatch(r"[\w./-]+", t) and ".." not in t else "A folder in the repository, like public")
    build = w.ask("Command", "A command after each new version, like: npm ci && npm run build. Nothing when it needs none.", optional=True)
    every = w.pick("Newest version by itself", [(5, "Every 5 minutes"), (60, "Every hour"), (0, "Only when I say so")])
    if not need(ui, "git", "git gets the files."):
        return
    name, there = domain, f"{REPOS}/{domain}"
    user = "jpp-git"
    d = {"repo": repo, "branch": branch, "folder": sub, "build": build, "user": user, "every": every, "key": bool(private)}
    key = f"{GIT}/keys/{name}"
    first = [] if system.run(["id", user])[0] == 0 else [Run(f"useradd --system --create-home --home-dir /var/lib/jpp-git --shell /usr/sbin/nologin {user}", undo=f"ls {GIT}/*.json >/dev/null 2>&1 || userdel -r {user} 2>/dev/null; true")]
    first += [Run(f"install -d -m 755 {GIT} {REPOS} && install -d -m 700 -o {user} {GIT}/keys", undo=no_more(f"{GIT}/keys", GIT, REPOS))]
    if private:
        plan = first + ([] if os.path.exists(key) else [Run(f"runuser -u {user} -- ssh-keygen -q -t ed25519 -N '' -C {q('j++ ' + name)} -f {q(key)}")])
        if system.run(["test", "-f", key + ".pub"])[0] and not carry_out(ui, f"Make a key for {name}?", plan, "The key is ready.", undoable=False):
            return
        first = []
        ok, public = look(ui, "cat", key + ".pub", root=True)
        ui.page("Add this key to the repository", f"GitHub: open the repository, Settings, Deploy keys, Add deploy key.\nGitLab: Settings, Repository, Deploy keys.\n\nPaste this line there. It may only read:\n\n{public.strip()}\n\nPress Esc when it is done.")
    sock = php_sock()
    root = there if sub == "." else f"{there}/{sub.strip('/')}"
    rules = "\n    location / {\n        try_files $uri $uri/ $uri.html =404;\n    }\n" + (f"\n    location ~ \\.php$ {{\n        include snippets/fastcgi-php.conf;\n        fastcgi_pass unix:{sock};\n    }}\n" if sock else "") + "\n    # nobody may read the history of the files\n    location ~ /\\.(?!well-known) { deny all; }"
    path, link = f"/etc/nginx/sites-available/{name}", f"/etc/nginx/sites-enabled/{name}"
    plan = [*first, Run(f"install -d -m 755 -o {user} {q(there)} && runuser -u {user} -- git -C {q(there)} init -q && runuser -u {user} -- git -C {q(there)} remote add origin {q(repo)} && runuser -u {user} -- git -C {q(there)} -c user.name=jpp -c user.email=jpp@localhost commit -q --allow-empty -m start", undo=f"rm -rf {q(there)}", show=f"git init {there}"),
            *files_of(name, d), git_step(name, d), Put(path, SITE.format(domain=domain, name=name, root=root, size="64M", rules=rules), "644"), Run(f"ln -s {q(path)} {q(link)}", undo=f"rm -f {q(link)}"), CHECK, RELOAD, *timer_of(name, every)]
    carry_out(ui, f"Put {repo} online at {domain}?", plan, f"{domain} shows what is in Git." + (" It follows by itself." if every else " For a newer version, type: get the newest version of a git site"),
              [f"The files are in {there}. Don't change them there: the next version from Git replaces them."] + ([f"The command runs as the user {user}, who has no admin rights."] if build else []), undo_what=f"Take {domain} offline")


def files_of(name, d):
    ident = f" -i {GIT}/keys/{name}" if d["key"] else ""
    script = PULL.format(name=name, there=f"{REPOS}/{name}", branch=d["branch"], ident=ident, keys=f"{GIT}/keys", build=f"( {d['build']} ) || {{ git reset -q --hard \"$old\"; echo 'The command failed, so the version before stays.'; exit 1; }}" if d["build"] else "")
    return [Put(f"{GIT}/{name}.json", json.dumps(d, indent=1) + "\n", "644"), Put(f"{GIT}/{name}.sh", script, "755")]


def timer_of(name, every):
    unit = "jpp-git-" + name
    if not every:
        return [Run(f"systemctl disable -q --now {unit}.timer 2>/dev/null; true", undo=f"systemctl enable -q --now {unit}.timer")] if system.is_enabled(f"{unit}.timer") == "enabled" else []
    start = f"systemctl enable -q {unit}.timer && systemctl restart {unit}.timer"
    service = f"[Unit]\nDescription=Newest version of {name} from Git (j++)\nAfter=network-online.target\n\n[Service]\nType=oneshot\nUser=jpp-git\nExecStart=/bin/sh {GIT}/{name}.sh\n"
    timer = f"[Unit]\nDescription=Look for a newer version of {name} (j++)\n\n[Timer]\nOnBootSec=2min\nOnUnitActiveSec={every}min\nRandomizedDelaySec=20\n\n[Install]\nWantedBy=timers.target\n"
    return [Put(f"/etc/systemd/system/{unit}.service", service, "644"), Put(f"/etc/systemd/system/{unit}.timer", timer, "644"), Run("systemctl daemon-reload", undo="systemctl daemon-reload"), Run(start, undo=start if system.is_enabled(f"{unit}.timer") == "enabled" else f"systemctl disable -q --now {unit}.timer", show=f"systemctl enable --now {unit}.timer")]


def pick(ui, w, given):
    rows = git_sites()
    name = w.pick("Which site", list(zip(rows, lines_of([(n, d["repo"], d["branch"]) for n, d in rows.items()]))), given=given, empty="No site comes from Git yet. Type: put a website online from git")
    return name, rows[name]


@action("gitsite.list")
def git_list(ui, target=None):
    rows = []
    for n, d in git_sites().items():
        ok, out = look(ui, "git", "-c", "safe.directory=*", "-C", f"{REPOS}/{n}", "log", "-1", "--format=%h  %s  (%cr)")
        bad = system.is_active(f"jpp-git-{n}.service") == "failed"
        rows.append((n, "THE LAST TRY FAILED" if bad else "", out.strip()[:80] if ok else "?", f"every {d['every']} minutes" if d["every"] else "by hand", d["repo"], d["branch"]))
    ui.page("Sites from Git", table(rows, ["Site", "", "Version", "Looks", "Repository", "Branch"], of=[Thing("gitsite", r[0]) for r in rows]) or "No site comes from Git yet. Type: put a website online from git")


@action("gitsite.update")
@guided("Get the newest version from Git", "Which site")
def git_update(ui, w, target=None, **said):
    name, d = pick(ui, w, said.get("site") or target)
    ok, old = look(ui, "git", "-c", "safe.directory=*", "-C", f"{REPOS}/{name}", "rev-parse", "HEAD")
    if carry_out(ui, f"Get the newest version of {name}?", [Run(runner(name, d, True), undo=f"runuser -u {d['user']} -- git -C {q(f'{REPOS}/{name}')} reset -q --hard {old.strip()}" if ok else None, show="git fetch, git reset --hard" + (f", {d['build']}" if d["build"] else ""), timeout=1800, explain=why_git)], f"{name} is up to date"):
        last = ui.last_output.strip().splitlines()[-1:]
        ui.say(f"{name} shows this version now: {last[0] if last else '?'}")


@action("gitsite.back")
@guided("Show an older version from Git", "Which site", "Which version")
def git_back(ui, w, target=None, **said):
    name, d = pick(ui, w, said.get("site") or target)
    there = f"{REPOS}/{name}"
    ok, out = look(ui, "git", "-c", "safe.directory=*", "-C", there, "log", "-30", "--format=%H\t%cd\t%s", "--date=format:%d %b %H:%M")
    rows = [ln.split("\t") for ln in out.splitlines() if ln.count("\t") >= 2]
    which = w.pick("Which version", [(r[0], f"{r[1]}   {r[2][:80]}" + ("   (now)" if not n else "")) for n, r in enumerate(rows)])
    git = f"runuser -u {d['user']} -- git -C {q(there)}"
    unit = f"jpp-git-{name}.timer"
    plan = ([Run(f"systemctl stop {unit}", undo=f"systemctl start {unit}")] if d["every"] else []) + [Run(f"{git} reset -q --hard {which}", undo=f"{git} reset -q --hard {rows[0][0]}")]
    if d["build"]:
        plan.append(Run(f"cd {q(there)} && runuser -u {d['user']} -- sh -c {q(d['build'])}", timeout=1800))
    carry_out(ui, f"Show an older version of {name}?", plan, f"{name} shows the older version.", ["j++ stops looking for newer ones until the next restart of the server, or until you type: get the newest version of a git site"] if d["every"] else [])


@action("gitsite.auto")
@guided("How often a site follows Git", "Which site", "Newest version by itself")
def git_auto(ui, w, target=None, **said):
    name, d = pick(ui, w, said.get("site") or target)
    every = w.pick("Newest version by itself", [(n, t + ("   (now)" if n == d["every"] else "")) for n, t in ((5, "Every 5 minutes"), (60, "Every hour"), (0, "Only when I say so"))])
    carry_out(ui, f"Change how often {name} follows Git?", [Put(f"{GIT}/{name}.json", json.dumps({**d, "every": every}, indent=1) + "\n", "644"), *timer_of(name, every)], f"{name} looks for a newer version " + (f"every {every} minutes." if every else "only when you say so."))


@action("gitsite.key")
@guided("Show the key of a site from Git", "Which site")
def git_key(ui, w, target=None, **said):
    name, d = pick(ui, w, said.get("site") or target)
    text = read(ui, f"{GIT}/keys/{name}.pub")
    if not text:
        ui.say(f"{name} needs no key: everybody may read its repository.")
        return
    ui.page(f"The key of {name}", f"It belongs to the deploy keys of {d['repo']}. It may only read:\n\n{text.strip()}")


@action("gitsite.remove")
@guided("Take a site from Git offline", "Which site")
def git_remove(ui, w, target=None, **said):
    name, d = pick(ui, w, said.get("site") or target)
    path, link, unit = f"/etc/nginx/sites-available/{name}", f"/etc/nginx/sites-enabled/{name}", f"jpp-git-{name}"
    keep = f"/var/lib/jpp/git/{name}-{time.strftime('%Y%m%d-%H%M%S')}"
    plan = [Run(f"mkdir -p {q(keep)}"), Run(f"rm -f {q(link)}", undo=f"ln -s {q(path)} {q(link)}")]
    plan += [Run(f"systemctl disable -q --now {unit}.timer", undo=f"systemctl enable -q --now {unit}.timer")] if d["every"] else []
    for old in (path, f"{GIT}/{name}.json", f"{GIT}/{name}.sh", f"{REPOS}/{name}"):
        new = f"{keep}/{os.path.basename(old)}" + ("-site" if old == path else "-files" if old.startswith(REPOS) else "")
        plan.append(Run(f"mv {q(old)} {q(new)}", undo=f"mv {q(new)} {q(old)}"))
    carry_out(ui, f"Take {name} offline?", plan + [CHECK, RELOAD], f"{name} is offline. The repository itself isn't touched.")
