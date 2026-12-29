"""More for a site: keep copies of pages, limit how often somebody may ask, own error pages, PHP settings, and
certificates for all names of a domain at once."""
import glob
import os
import re

from . import system, websites
from .steps import Put, Run, action, carry_out, guided, is_domain, is_number, look, need, q, read
from .websites import CHECK, LIVE, OWN, RELOAD, feature, has, included, site, switch_off

CACHE, ROOM = "/etc/nginx/conf.d/jpp-cache.conf", "/var/cache/nginx/jpp"
# Pages for somebody who is logged in, or has something in the cart, are never kept.
CACHE_TEXT = """# Written by j++: room for copies of pages, used by the sites where caching is on.
proxy_cache_path {room}/proxy levels=1:2 keys_zone=jpp_proxy:20m max_size={size}m inactive=24h use_temp_path=off;
fastcgi_cache_path {room}/php levels=1:2 keys_zone=jpp_php:20m max_size={size}m inactive=24h use_temp_path=off;
map $http_cookie $jpp_known {{ default 0; "~*(wordpress_logged_in|wp-postpass|comment_author|woocommerce_items|session|sess|sid|auth|token|login|cart)" 1; }}
map $request_method $jpp_other {{ default 1; GET 0; HEAD 0; }}
map $sent_http_content_type $jpp_keep {{ default off; ~^image/ 30d; ~^font/ 30d; ~^text/css 30d; ~javascript 30d; }}
"""


@action("sitefast.cache")
@guided("Keep copies of pages", "Which site", "How long")
def cache(ui, w, target=None, **said):
    s = site(ui, w, said.get("site") or target)
    if has(s, "cache"):
        what = w.pick("What now", [("off", "Stop keeping copies"), ("time", "Change how long"), ("clear", "Throw away the copies, so that everybody sees the newest pages")])
        if what == "clear":
            clear(ui)
            return
        if what == "off":
            switch_off(ui, s, f"Stop keeping copies of {s[0]}?", "cache", f"Every page of {s[0]} is made fresh again.")
            return
    minutes = w.ask("How long", "For how many minutes is a copy shown? Visitors who don't log in may see a page that is so old.", "10", check=is_number(1, 10080))
    text = f"""# copies of whole pages, for apps and for PHP
proxy_cache jpp_proxy;
proxy_cache_key "$scheme$request_method$host$request_uri";
proxy_cache_valid 200 301 {minutes}m;
proxy_cache_valid 404 1m;
proxy_cache_use_stale error timeout updating http_500 http_502 http_503 http_504;
proxy_cache_lock on;
proxy_cache_bypass $jpp_known $jpp_other $http_authorization;
proxy_no_cache $jpp_known $jpp_other $http_authorization;
fastcgi_cache jpp_php;
fastcgi_cache_key "$scheme$request_method$host$request_uri";
fastcgi_cache_valid 200 301 {minutes}m;
fastcgi_cache_valid 404 1m;
fastcgi_cache_use_stale error timeout updating http_500 http_503;
fastcgi_cache_lock on;
fastcgi_cache_bypass $jpp_known $jpp_other $http_authorization;
fastcgi_no_cache $jpp_known $jpp_other $http_authorization;
# browsers keep pictures and styles for 30 days
expires $jpp_keep;
add_header X-Cache $upstream_cache_status;
"""
    extra = [Run(f"install -d -m 755 {os.path.dirname(ROOM)} && install -d -o www-data -m 700 {ROOM}")]
    if read(ui, CACHE) is None:
        extra.append(Put(CACHE, CACHE_TEXT.format(room=ROOM, size=1000), "644"))
    feature(ui, s, f"Keep copies of the pages of {s[0]}?", "cache", text, f"{s[0]} shows copies of its pages for {minutes} minutes. That is much faster.",
            ["Only for visitors who aren't logged in. Pages where the app says no are never kept.", "At most 1 GB of copies is kept."], extra)


@action("sitefast.clear")
def clear(ui, target=None):
    if not os.path.isdir(ROOM):
        ui.say("No site keeps copies of pages. Type: turn on caching for a site")
        return
    carry_out(ui, "Throw away all copies of pages?", [Run(f"find {ROOM} -type f -delete")], "The copies are gone. Everybody sees the newest pages.", ask=False, undoable=False)


@action("sitefast.limit")
@guided("Limit visits per second", "Which site", "How many")
def limit(ui, w, target=None, **said):
    s = site(ui, w, said.get("site") or target)
    zone = "/etc/nginx/conf.d/jpp-limit-" + re.sub(r"\W", "_", s[0]) + ".conf"
    if has(s, "limit") and w.pick("What now", [("change", "Change the limit"), ("off", "Take the limit away")]) == "off":
        switch_off(ui, s, f"Take the limit of {s[0]} away?", "limit", f"Everybody may open {s[0]} as often as they like.")
        return
    n = w.ask("How many", "How many requests per second may one visitor send? One page is often 10 to 50 of them, with its pictures.", "20", given=said.get("n"), check=is_number(1, 10000))
    name = "jpp_" + re.sub(r"\W", "_", s[0])
    feature(ui, s, f"Limit the visits of {s[0]}?", "limit", f"limit_req zone={name} burst={int(n) * 3} nodelay;\nlimit_req_status 429;\n", f"One visitor may send {n} requests per second to {s[0]}. More are refused (429).",
            [f"Short peaks of up to {int(n) * 3} go through."], [Put(zone, f"# Written by j++: counts the requests of each visitor of {s[0]}\nlimit_req_zone $binary_remote_addr zone={name}:10m rate={n}r/s;\n", "644")])


ERRORS = {"404": ("The page wasn't found (404)", "404", "We couldn't find this page", "Maybe the address has a typing mistake, or the page has moved."),
          "50x": ("Something is broken (500, 502, 503, 504)", "500 502 503 504", "Something went wrong", "We are working on it. Please try again in a few minutes."),
          "403": ("Not allowed (403)", "403", "You can't open this page", "It isn't open to everybody.")}
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{title}</title>
<style>body{{font-family:system-ui,sans-serif;text-align:center;margin:20vh 1rem;color:#222;background:#fff}}h1{{font-weight:600}}a{{color:inherit}}@media(prefers-color-scheme:dark){{body{{color:#eee;background:#1b1b1b}}}}</style>
</head><body><h1>{title}</h1><p>{text}</p><p><a href="/">To the start page</a></p></body></html>
"""


@action("sites.errorpage")
@guided("Own error page", "Which site", "Which page", "Title", "Text")
def error_page(ui, w, target=None, **said):
    s = site(ui, w, said.get("site") or target)
    which = w.pick("Which page", [(k, v[0] + ("   (own page is on)" if has(s, f"error-{k}") else "")) for k, v in ERRORS.items()], given={"404": "404", "403": "403", "500": "50x", "502": "50x", "503": "50x"}.get(said.get("n") or ""))
    if has(s, f"error-{which}"):
        what = w.pick("What now", [("change", "Write it again"), ("edit", "Open the page in the editor"), ("off", "Show the usual page again")])
        if what == "off":
            switch_off(ui, s, f"Show the usual page of nginx again on {s[0]}?", f"error-{which}", f"{s[0]} shows the usual page again.")
            return
        if what == "edit":
            from . import files
            files.edit(ui, f"{OWN}/{s[0]}/pages/{which}.html")
            return
    _, codes, title, text = ERRORS[which]
    title = w.ask("Title", "The big line on the page:", title)
    text = w.ask("Text", "The text below it:", text)
    folder = f"{OWN}/{s[0]}/pages"
    page = PAGE.format(title=title.replace("&", "&amp;").replace("<", "&lt;"), text=text.replace("&", "&amp;").replace("<", "&lt;"))
    feature(ui, s, f"Show an own page on {s[0]}?", f"error-{which}", f"error_page {codes} /jpp-error-{which}.html;\nproxy_intercept_errors on;\nfastcgi_intercept_errors on;\nlocation = /jpp-error-{which}.html {{\n    root /;\n    try_files {folder}/{which}.html =404;\n    internal;\n}}\n",
            f"{s[0]} shows your page now.", [f"The page is {folder}/{which}.html. You can change it as you like."], [Run(f"mkdir -p {q(folder)}"), Put(f"{folder}/{which}.html", page, "644")])


# ---------- PHP ----------

PHP = {"memory_limit": ("Memory", "How much memory one page may use, in MB:", "M"), "upload_max_filesize": ("Biggest upload", "The biggest file somebody may upload, in MB:", "M"),
       "max_execution_time": ("Longest time", "How many seconds one page may take:", ""), "max_input_vars": ("Fields in a form", "How many fields a form may have:", "")}


def php_now():
    """{setting: value} as the web server's PHP has it."""
    out = {}
    for ini in sorted(glob.glob("/etc/php/*/fpm/php.ini"))[-1:]:
        for f in [ini, *sorted(glob.glob(os.path.dirname(ini) + "/conf.d/*.ini"))]:
            try:
                with open(f) as h:
                    out.update(re.findall(r"(?m)^\s*([\w.]+)\s*=\s*([^;\n]*?)\s*$", h.read()))
            except OSError:
                pass
    return out


@action("php.settings")
@guided("PHP settings", "Which setting", "Value")
def php_settings(ui, w, target=None, **said):
    folders = sorted(glob.glob("/etc/php/*/fpm/conf.d"))
    if not folders:
        ui.say("PHP for websites isn't installed. Type: install php")
        return
    now = php_now()
    typed = getattr(ui, "typed", "").lower()
    guess = next((k for k, words in (("upload_max_filesize", "upload"), ("max_execution_time", "time"), ("memory_limit", "memory")) if words in typed), None)
    key = w.pick("Which setting", [(k, f"{v[0]}   now {now.get(k, '?')}") for k, v in PHP.items()] + [("display_errors", f"Show errors in the page   now {'on' if now.get('display_errors', 'Off').lower() in ('on', '1', 'stdout') else 'off'}")], given=guess)
    if key == "display_errors":
        value = "On" if w.yes("Value", "Show them, while you build the site", "Hide them. Visitors shouldn't see them") else "Off"
    else:
        _, ask, unit = PHP[key]
        value = w.ask("Value", ask, re.sub(r"\D", "", now.get(key, "")) or None, given=re.sub(r"\D", "", said.get("size") or said.get("n") or "") or None, check=is_number(1, 100000)) + unit
    new = {key: value}
    if key == "upload_max_filesize":
        new["post_max_size"] = str(int(value[:-1]) + 8) + "M"
    plan = []
    for folder in folders:
        path = f"{folder}/99-jpp.ini"
        have = dict(re.findall(r"(?m)^([\w.]+) = (.*)$", read(ui, path) or ""))
        plan.append(Put(path, "; Written by j++: Websites, PHP settings\n" + "".join(f"{k} = {v}\n" for k, v in {**have, **new}.items()), "644"))
    for f in folders:
        unit = f"php{f.split('/')[3]}-fpm"
        plan += [Run(f"{f'php-fpm{f.split(chr(47))[3]}'} -t"), Run(f"systemctl reload-or-restart {unit}", undo=f"systemctl reload-or-restart {unit}")]
    lines = []
    if key == "upload_max_filesize" and system.web_server() == "nginx":
        plan += [Put("/etc/nginx/conf.d/jpp-upload.conf", f"client_max_body_size {int(value[:-1]) + 8}m;\n"), CHECK, RELOAD]
        lines = ["The web server must allow it too, so that changes with it."]
    carry_out(ui, f"Change {key} to {value}?", plan, f"PHP uses {key} = {value} now, on all sites.", lines)


# ---------- certificates for all names ----------

# {name: (words, package, file of its login or None, [(what it asks for, line in the file)])}
DNS = {
    "cloudflare": ("Cloudflare", "python3-certbot-dns-cloudflare", [("API token", "dns_cloudflare_api_token")], "At Cloudflare: My Profile, API Tokens, Create Token, Edit zone DNS."),
    "route53": ("Amazon Route 53", "python3-certbot-dns-route53", [("Access key ID", "aws_access_key_id"), ("Secret access key", "aws_secret_access_key")], "At Amazon: IAM, a user who may change your zone in Route 53, Access keys."),
    "google": ("Google Cloud DNS", "python3-certbot-dns-google", [("JSON file", "file")], "At Google: a service account with the role DNS Administrator, and its key as a JSON file on this server."),
    "desec": ("deSEC", "python3-certbot-dns-desec", [("Token", "dns_desec_token")], "At deSEC: Token management, Create token."),
    "infomaniak": ("Infomaniak", "python3-certbot-dns-infomaniak", [("Token", "dns_infomaniak_token")], "At Infomaniak: Manager, API tokens, with the right domain."),
    "rfc2136": ("A DNS server of your own (BIND, Knot, PowerDNS)", "python3-certbot-dns-rfc2136", [("Address of the DNS server", "dns_rfc2136_server"), ("Name of the key", "dns_rfc2136_name"), ("The key", "dns_rfc2136_secret")], "It must allow changes with a TSIG key (HMAC-SHA512)."),
}


@action("https.wild")
@guided("Certificate for all names of a domain", "Domain", "Who runs its DNS", "Login", "Which site")
def wildcard(ui, w, target=None, **said):
    domain = w.ask("Domain", "Which domain? The certificate is for it and all names below, like *.example.com", given=(said.get("domain") or target or "").removeprefix("*.") or None, check=lambda t: is_domain(t) or ("Without the star, please." if "*" in t else None))
    how = w.pick("Who runs its DNS", [(k, v[0]) for k, v in DNS.items()] + [("manual", "Somebody else: I make an entry in DNS by hand, every 90 days")])
    sites = [s for s in system.nginx_sites() if any(d == domain or d.endswith("." + domain) for d in system.site_values(s[2], "server_name"))] if system.web_server() == "nginx" else []
    lines = ["Let's Encrypt checks the domain with an entry in its DNS, so nothing on this server needs to be open.", "You agree to its rules: letsencrypt.org/repository"]
    hook = " --deploy-hook 'systemctl try-reload-or-restart nginx apache2'"
    base = f"certbot certonly --agree-tos --register-unsafely-without-email --cert-name {q(domain)} -d {q(domain)} -d {q('*.' + domain)}{hook}"
    use = [s[0] for s in sites]
    if how == "manual":
        if not need(ui, "certbot", "certbot gets free certificates from Let's Encrypt.") or not ui.sure(f"Get a certificate for *.{domain} by hand?", [*lines, "", "It shows an entry (TXT) that you make where your DNS is. Wait a minute before you go on.", "After 90 days it ends. Then do this again."], 1):
            return
        ui.interactive(f"{base} --manual --preferred-challenges dns", root=True)
        plan = []
    else:
        _, package, asks, hint = DNS[how]
        answers = [(line, w.ask(what, f"{what}? {hint}" if n == 0 else f"{what}:", secret=line.endswith(("token", "secret", "key")) and "id" not in line.split("_"), check=None)) for n, (what, line) in enumerate(asks)]
        if not need(ui, f"certbot {package}", "certbot gets free certificates from Let's Encrypt. The second part talks to your DNS.", "certbot"):
            return
        file = f"/etc/jpp/dns/{how}-{domain}.ini"
        plan = [Run("install -d -m 700 /etc/jpp/dns")]
        if how == "route53":
            plan.append(Put(file, "[default]\n" + "".join(f"{k} = {v}\n" for k, v in answers), "600", secret=True))
            call = f"AWS_SHARED_CREDENTIALS_FILE={file} {base} --non-interactive --dns-route53"
            # the renewal needs the login too
            plan.append(Put("/etc/systemd/system/certbot.service.d/jpp-dns.conf", f"[Service]\nEnvironment=AWS_SHARED_CREDENTIALS_FILE={file}\n", "644"))
            plan.append(Run("systemctl daemon-reload", undo="systemctl daemon-reload"))
        elif how == "google":
            file = answers[0][1]
            call = f"{base} --non-interactive --dns-google --dns-google-credentials {q(file)} --dns-google-propagation-seconds 60"
        else:
            text = "".join(f"{k} = {v}\n" for k, v in answers) + ("dns_rfc2136_algorithm = HMAC-SHA512\n" if how == "rfc2136" else "")
            if how == "rfc2136" and ":" in answers[0][1]:
                host, port = answers[0][1].rsplit(":", 1)
                text = text.replace(answers[0][1], host) + f"dns_rfc2136_port = {port}\n"
            plan.append(Put(file, text, "600", secret=True))
            call = f"{base} --non-interactive --authenticator dns-{how} --dns-{how}-credentials {q(file)} --dns-{how}-propagation-seconds {WAIT}"
        plan.append(Run(call, show=f"certbot certonly --dns-{how} -d {domain} -d '*.{domain}'", timeout=600, explain=why))
    done = f"The certificate for {domain} and all names below it is there." + (" It renews by itself." if how != "manual" else "")
    if plan and not carry_out(ui, f"Get a certificate for *.{domain}?", plan, done, lines + ["The login for your DNS is kept in a file that only root reads."] * (how not in ("google",)), undoable=False):
        return
    if not system.run(["test", "-e", f"{LIVE}/{domain}/fullchain.pem"])[0] == 0 and not look(ui, "test", "-e", f"{LIVE}/{domain}/fullchain.pem", root=True)[0]:
        ui.say("There is no certificate yet.", bad=True)
        return
    names = [n for n in use if not has(next(s for s in sites if s[0] == n), "https")]
    if names and ui.sure(f"Use it for {' and '.join(names)}?", ["These sites belong to the domain and have no certificate from j++ yet."], 1):
        steps = []
        for s in sites:
            if s[0] in names:
                steps += [Run(f"mkdir -p {q(f'{OWN}/{s[0]}')}"), Put(f"{OWN}/{s[0]}/https.conf", f"listen 443 ssl;\nssl_certificate {LIVE}/{domain}/fullchain.pem;\nssl_certificate_key {LIVE}/{domain}/privkey.pem;\n"), Put(s[2], included(ui, s))]
        carry_out(ui, "Use it", [*steps, CHECK, RELOAD], f"https works on {' and '.join(names)}.", ask=False)


WAIT = 30           # seconds until the whole world sees a new entry in DNS


def why(out):
    if re.search(r"(?i)unauthorized|forbidden|didn't (like|know) the (signature|key)|invalid.*token|authentication|9109|403|BadKey|NOTAUTH|SignatureDoesNotMatch|InvalidClientTokenId", out) and not re.search(r"(?i)incorrect TXT", out):
        return "Your DNS doesn't accept that login. Is the key right, and may it change this domain?"
    if re.search(r"(?i)unable to (determine|find).*zone|No zone|zone.*not found", out):
        return "That login doesn't know this domain. Is it really run there?"
    return websites.why_no_certificate(out)


