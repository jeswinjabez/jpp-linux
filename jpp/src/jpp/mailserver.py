"""A mail server with mailboxes. Postfix takes and sends the mail, Dovecot keeps it and lets mail programs in,
and rspamd finds spam and signs what goes out.

What j++ knows about it is in small text files that these programs read themselves: the domains, the mailboxes with
their passwords (never readable, only as hashes), and which address belongs to which mailbox.
"""
import collections
import glob
import json
import os
import re
import socket
import time

from . import router, system
from .steps import is_login, Put, Run, action, carry_out, guided, is_domain, is_email, is_name, is_port, lines_of, look, need, q, read, table
from .things import Thing

DOMAINS, BOXES, NAMES, LOGINS = [f"/etc/postfix/jpp-{x}" for x in ("domains", "mailboxes", "names", "logins")]
USERS, STORE, KEYS, HOME = "/etc/dovecot/jpp-users", "/var/mail/jpp", "/var/lib/rspamd/dkim", "/etc/jpp/mail"
RELAY, SPAM = "/etc/postfix/jpp-relay", "/etc/rspamd/local.d"
CERT, KEY = f"{HOME}/fullchain.pem", f"{HOME}/privkey.pem"
UNITS = ["postfix", "dovecot", "rspamd"]
PORTS = ["25", "465", "587", "993"]
KEYNAME = "jpp"                     # the name of the signing key in DNS: jpp._domainkey.example.com
SIZE = r"\d+(\.\d+)?[MGT]"


class Mail:
    """Everything j++ knows about the mail server, read from its files and written back."""

    def __init__(self, ui):
        self.ui = ui
        text = read(ui, DOMAINS) or ""
        self.there = bool(text)
        self.host = (re.findall(r"(?m)^#: host (\S+)", text) or [""])[0]
        self.domains = re.findall(r"(?m)^([^#\s]\S*) OK", text)
        self.boxes = collections.OrderedDict()                  # address: (hash, most room or "", may it be used)
        for ln in (read(ui, USERS) or "").splitlines():
            p = ln.split(":", 7)
            if len(p) == 8 and "@" in p[0]:
                size = re.search(rf"=(?:\*:storage=)?({SIZE})", p[7])
                self.boxes[p[0]] = (p[1].replace("{SHA512-CRYPT}!", "{SHA512-CRYPT}"), size.group(1) if size else "", "}!" not in p[1])
        self.names = collections.OrderedDict((a, to.split(",")) for a, to in re.findall(r"(?m)^(\S*@\S+) (\S+)$", (read(ui, NAMES) or "").split("# Every mailbox")[0]))

    def write(self):
        """Dovecot looks at its file of people once a second at most, and misses a second change. So it is told."""
        new = dovecot_new()
        users = "".join(f"{a}:{h if on else h.replace('}', '}!', 1)}::::::" + ((f"userdb_quota_storage_size={size}" if new else f"userdb_quota_rule=*:storage={size}") if size else "") + "\n" for a, (h, size, on) in self.boxes.items())
        names = "".join(f"{a} {','.join(to)}\n" for a, to in self.names.items())
        if any(a.startswith("@") for a in self.names):          # else the address for the rest would take their mail too
            names += "# Every mailbox gets its own mail first\n" + "".join(f"{a} {a}\n" for a in self.boxes if a not in self.names)
        may = collections.OrderedDict((a, [a]) for a in self.boxes)                      # who may send with which address
        for a, to in self.names.items():
            for t in to:
                if t in self.boxes and t not in may.setdefault(a, []):
                    may[a].append(t)
        again = "postfix reload 2>/dev/null; doveadm reload 2>/dev/null; true"
        return [Put(DOMAINS, f"# Written by j++. To change it: j++, Mail server.\n#: host {self.host}\n" + "".join(f"{d} OK\n" for d in self.domains), "644"),
                Put(BOXES, "".join(f"{a} OK\n" for a in self.boxes), "644"), Put(NAMES, names, "644"), Put(LOGINS, "".join(f"{a} {','.join(to)}\n" for a, to in may.items() if to), "644"),
                Put(USERS, users, "640", secret=True), Run(f"chgrp dovecot {USERS}"), Run(again, undo=again, show="postfix reload; doveadm reload")]


def dovecot_new():
    """Dovecot 2.4 (Debian 13) writes its settings in another way than 2.3 (Debian 12)."""
    m = re.match(r"(\d+)\.(\d+)", system.run(["dovecot", "--version"])[1])
    return not m or (int(m.group(1)), int(m.group(2))) >= (2, 4)


def the_mail(ui):
    """The mail server, or None after saying that there is none."""
    m = Mail(ui)
    if not m.there:
        ui.say("This server has no mail server yet. Type: set up a mail server", bad=True)
        return None
    return m


def size_check(t):
    return None if re.fullmatch(SIZE, t.upper()) else "Like 500M or 5G."


def in_(m):
    """A check: is this an address in one of the domains?"""
    return lambda t: is_email(t) or (None if t.split("@")[1].lower() in m.domains else f"Its domain must be one of this mail server: {', '.join(m.domains)}. Another one? Type: add a mail domain")


def hashed(word):
    """A password as Dovecot keeps it. openssl reads it, so it is never on a command line."""
    code, out = system.run(["openssl", "passwd", "-6", "-stdin"], input_text=word + "\n", plain=True)
    return "{SHA512-CRYPT}" + out.strip() if code == 0 and out.strip().startswith("$6$") else None


# ---------- setting it up ----------

def dovecot_conf():
    listen = "*, ::" if os.path.exists("/proc/net/if_inet6") else "*"
    inner = """
  unix_listener /var/spool/postfix/private/%s {
    mode = 0660
    user = postfix
    group = postfix
  }"""
    boxes = "\n".join(f"  mailbox {name} {{\n    special_use = \\{use}\n    auto = subscribe\n  }}" for name, use in (("Drafts", "Drafts"), ("Junk", "Junk"), ("Sent", "Sent"), ("Trash", "Trash")))
    sockets = "service lmtp {" + inner % "dovecot-lmtp" + "\n}\nservice auth {" + inner % "auth" + "\n}\n"
    if dovecot_new():
        return f"""# Written by j++. To change it: j++, Mail server. The settings from before: dovecot.conf.before-jpp
dovecot_config_version = 2.4.0
dovecot_storage_version = 2.4.0
listen = {listen}
protocols = imap lmtp sieve
mail_driver = maildir
mail_home = {STORE}/%{{user | domain}}/%{{user | username}}
mail_path = %{{home}}/Maildir
mail_uid = vmail
mail_gid = vmail
first_valid_uid = 100
auth_username_format = %{{user | lower}}

passdb passwd-file {{
  passwd_file_path = {USERS}
}}
userdb passwd-file {{
  passwd_file_path = {USERS}
  fields {{
    uid = vmail
    gid = vmail
    home = {STORE}/%{{user | domain}}/%{{user | username}}
  }}
}}

mail_plugins = quota
quota "Mailbox" {{
  driver = count
}}
namespace inbox {{
  inbox = yes
{boxes}
}}

ssl = required
ssl_server {{
  cert_file = {CERT}
  key_file = {KEY}
}}

{sockets}
protocol imap {{
  mail_plugins {{
    imap_quota = yes
  }}
}}
protocol lmtp {{
  mail_plugins {{
    sieve = yes
  }}
}}
sieve_script personal {{
  type = personal
  driver = file
  path = ~/sieve
  active_path = ~/.dovecot.sieve
}}
sieve_script spam {{
  type = before
  driver = file
  path = /etc/dovecot/jpp-spam.sieve
}}
"""
    return f"""# Written by j++. To change it: j++, Mail server. The settings from before: dovecot.conf.before-jpp
listen = {listen}
protocols = imap lmtp sieve
mail_location = maildir:~/Maildir
mail_home = {STORE}/%Ld/%Ln
mail_uid = vmail
mail_gid = vmail
first_valid_uid = 100
auth_username_format = %Lu

passdb {{
  driver = passwd-file
  args = username_format=%Lu {USERS}
}}
userdb {{
  driver = passwd-file
  args = username_format=%Lu {USERS}
  default_fields = uid=vmail gid=vmail home={STORE}/%Ld/%Ln
}}

mail_plugins = $mail_plugins quota
plugin {{
  quota = count:Mailbox
  quota_vsizes = yes
  sieve = file:~/sieve;active=~/.dovecot.sieve
  sieve_before = /etc/dovecot/jpp-spam.sieve
}}
namespace inbox {{
  inbox = yes
{boxes}
}}

ssl = required
ssl_cert = <{CERT}
ssl_key = <{KEY}

{sockets}
protocol imap {{
  mail_plugins = $mail_plugins imap_quota
}}
protocol lmtp {{
  mail_plugins = $mail_plugins sieve
}}
"""


SPAM_SIEVE = """# Written by j++: what looks like spam goes to the folder Junk.
require ["fileinto", "mailbox"];
if header :contains "X-Spam" "Yes" {
    fileinto :create "Junk";
    stop;
}
"""


def postfix_settings(m):
    v6 = os.path.exists("/proc/net/if_inet6") and "scope global" in system.run(["ip", "-6", "addr"])[1]
    main = {"myhostname": m.host, "myorigin": "$myhostname", "mydestination": "localhost" if m.host in m.domains else "$myhostname, localhost", "inet_interfaces": "all", "inet_protocols": "all" if v6 else "ipv4",
            "virtual_mailbox_domains": f"texthash:{DOMAINS}", "virtual_mailbox_maps": f"texthash:{BOXES}", "virtual_alias_maps": f"texthash:{NAMES}", "virtual_transport": "lmtp:unix:private/dovecot-lmtp",
            "smtpd_sasl_type": "dovecot", "smtpd_sasl_path": "private/auth", "smtpd_tls_cert_file": CERT, "smtpd_tls_key_file": KEY, "smtpd_tls_chain_files": "", "smtpd_tls_security_level": "may", "smtpd_tls_auth_only": "yes",
            "smtp_tls_security_level": "may", "smtpd_relay_restrictions": "permit_mynetworks, permit_sasl_authenticated, reject_unauth_destination", "smtpd_helo_required": "yes", "disable_vrfy_command": "yes",
            "smtpd_milters": "inet:localhost:11332", "non_smtpd_milters": "inet:localhost:11332", "milter_default_action": "accept", "message_size_limit": "52428800", "mailbox_size_limit": "0"}
    inside = {"smtpd_tls_security_level": "encrypt", "smtpd_sasl_auth_enable": "yes", "smtpd_client_restrictions": "permit_sasl_authenticated,reject", "smtpd_sender_login_maps": f"texthash:{LOGINS}",
              "smtpd_sender_restrictions": "reject_sender_login_mismatch", "smtpd_relay_restrictions": "permit_sasl_authenticated,reject", "milter_macro_daemon_name": "ORIGINATING"}
    doors = []
    for name, more in (("submission", {}), ("submissions", {"smtpd_tls_wrappermode": "yes"})):
        doors.append("postconf -M " + q(f"{name}/inet={name} inet n - y - - smtpd"))
        doors.append("postconf -P " + " ".join(q(f"{name}/inet/{k}={v}") for k, v in {"syslog_name": f"postfix/{name}", **inside, **more}.items()))
    return "postconf -e " + " ".join(q(f"{k} = {v}") for k, v in main.items()), " && ".join(doors)


def new_key(domain):
    """Steps that make the key a domain signs its mail with."""
    f = f"{KEYS}/{domain}.{KEYNAME}.key"
    if os.path.exists(f):
        return []
    return [Run(f"install -d -o _rspamd -g _rspamd -m 750 {KEYS} && rspamadm dkim_keygen -b 2048 -s {KEYNAME} -d {q(domain)} -k {q(f)} > {q(f)}.txt && chown _rspamd: {q(f)} && chmod 600 {q(f)}",
                show=f"rspamadm dkim_keygen -d {domain} (makes the key for its signature)", undo=f"rm -f {q(f)} {q(f)}.txt")]


def kept(path):
    """Keep a settings file as it was before j++."""
    return f"[ -e {path}.before-jpp ] || cp -p {path} {path}.before-jpp"


def why_not(out):
    m = re.search(r"(?m)^.*?(?:fatal|Fatal|Error): (.+)$", out)
    return m.group(1) if m else None


@action("mailserver.setup")
@guided("Set up a mail server", "Domain", "Name of the server", "First mailbox", "Password")
def setup(ui, w, target=None, **said):
    m = Mail(ui)
    if m.there:
        ui.say(f"The mail server is here already, for {' and '.join(m.domains)}. Another domain? Type: add a mail domain")
        return
    domain = w.ask("Domain", "Mail for which domain, like example.com?", check=is_mail_domain, given=said.get("domain") or target).lower()
    host = w.ask("Name of the server", "The name other mail servers find this server by. It needs an address in DNS.", default=f"mail.{domain}", check=is_mail_domain).lower()
    m.host, m.domains = host, [domain]
    first = w.ask("First mailbox", f"The first address, like anita@{domain}. It also gets the mail for postmaster.", default=f"info@{domain}", check=in_(m)).lower()
    word, made = w.password("Password", who=first)
    if not need(ui, "postfix dovecot-imapd dovecot-lmtpd dovecot-managesieved rspamd", "A mail server is made of three programs from Debian: Postfix takes and sends the mail, Dovecot keeps it, rspamd finds spam.", "dovecot",
                before="" if os.path.exists("/proc/net/if_inet6") else "mkdir -p /etc/dovecot && echo 'listen = *' > /etc/dovecot/local.conf"):       # without IPv6 it can't even start
        return
    m.boxes[first] = (hashed(word), "", True)
    for n in ("postmaster", "abuse", "root"):
        if f"{n}@{domain}" != first:
            m.names[f"{n}@{domain}"] = [first]
    main, doors = postfix_settings(m)
    if not re.search(r"(?m)^root:", read(ui, "/etc/aliases") or ""):
        root = [Run(f"echo {q('root: ' + first)} >> /etc/aliases && newaliases", undo="sed -i '/^root:/d' /etc/aliases && newaliases")]
    else:
        root = []
    old = "postfix check && systemctl try-restart postfix"
    plan = [Run("getent passwd vmail >/dev/null || useradd --system --user-group --home-dir " + STORE + " --shell /usr/sbin/nologin vmail"), Run(f"install -d -o vmail -g vmail -m 770 {STORE}"), Run(f"install -d -m 755 {HOME}"),
            Run(f"[ -e {KEY} ] || {{ openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -keyout {HOME}/own.key -out {HOME}/own.pem -subj /CN={q(host)} -addext subjectAltName=DNS:{q(host)} 2>/dev/null && chmod 600 {HOME}/own.key && ln -sfn own.pem {CERT} && ln -sfn own.key {KEY}; }}",
                show=f"openssl req -x509 ... -out {HOME}/own.pem (a certificate made by this server itself, for the start)"),
            *new_key(domain), *m.write(), Run(kept("/etc/postfix/main.cf")), Run(kept("/etc/postfix/master.cf")), Run(kept("/etc/dovecot/dovecot.conf")),
            Run(main, undo=f"cp -p /etc/postfix/main.cf.before-jpp /etc/postfix/main.cf; {old}", show="postconf -e (the settings of the mail server in /etc/postfix/main.cf)"),
            Run(doors, undo=f"cp -p /etc/postfix/master.cf.before-jpp /etc/postfix/master.cf; {old}", show="postconf -M, postconf -P (ports 465 and 587 for mail programs, in /etc/postfix/master.cf)"),
            *root, Put("/etc/dovecot/jpp-spam.sieve", SPAM_SIEVE, "644"), Put("/etc/dovecot/dovecot.conf", dovecot_conf(), "644"), Run("sievec /etc/dovecot/jpp-spam.sieve"),
            Put(f"{SPAM}/dkim_signing.conf", f'# Written by j++.\npath = "{KEYS}/$domain.$selector.key";\nselector = "{KEYNAME}";\nallow_username_mismatch = true;\n', "644"),
            Run("doveconf -n >/dev/null", explain=why_not), Run("postfix check", explain=why_not),
            *[Run(f"systemctl enable -q {u}; systemctl restart {u}", undo=f"systemctl {'restart' if u == 'postfix' else 'stop'} {u}", explain=lambda out, u=u: reason(ui, u)) for u in ("rspamd", "dovecot", "postfix")],
            *router.allow(ui, *[f"allow {p}/tcp" for p in PORTS])]
    if any(system.installed(p) for p in ("exim4-daemon-light", "exim4-daemon-heavy")):
        ui.say("The mail program Exim is on this server. Only one can take mail, so remove it first: uninstall exim4-base", bad=True)
        return
    if carry_out(ui, f"Set up the mail server for {domain}?", plan, f"The mail server for {domain} works. Next: what to enter at the domain",
                 [f"Mail to {first} is kept on this server. Phones and mail programs use the name {host}.", "Mail needs a real server on the internet, with port 25 open. Most internet lines at home, and some hosters, block that.",
                  "After this, j++ shows what to enter where you bought the domain."]):
        shown = f"\n\n## The password of {first}\n\n{word}\n\nIt is shown only now." if made else ""
        ui.page("Your mail server", program_text(m, first) + shown + "\n\n## Next: what to enter at the domain\n\n" + records_text(ui, m, domain, False))


def is_mail_domain(t):
    return is_domain(t) or (None if "." in t and "*" not in t else "Use the whole name, like example.com")


def reason(ui, unit):
    ok, out = look(ui, "journalctl", "-u", unit, "-n", "15", "-o", "cat", "--no-pager", root=True)
    return next((re.sub(r"^\S*: ", "", ln) for ln in reversed(out.splitlines()) if re.search(r"fatal|error", ln, re.I)), None)


def program_text(m, address=None):
    return ("Phones and mail programs find most of this themselves. If one asks:\n\n" + str(table([
        ("Login name", address or "the whole address, like " + next(iter(m.boxes), f"anita@{m.domains[0]}")), ("Incoming mail (IMAP)", f"{m.host}, port 993, SSL/TLS"),
        ("Outgoing mail (SMTP)", f"{m.host}, port 465, SSL/TLS"), ("or", f"{m.host}, port 587, STARTTLS"), ("Password", "the one of the mailbox, for both")])))


@action("mailserver.program")
def program(ui, target=None):
    m = the_mail(ui)
    if m:
        ui.page("Settings for phones and mail programs", program_text(m, target if target in m.boxes else None))


# ---------- what belongs into DNS ----------

def records(ui, m, domain):
    """[(name, kind, value, what it is for)]"""
    ok, text = look(ui, "cat", f"{KEYS}/{domain}.{KEYNAME}.key.txt", root=True)
    key = "".join(re.findall(r'"([^"]*)"', text)) if ok else ""
    from .websites import public_address
    return [(m.host, "A", public_address() or "(the public address of this server)", "where the server is"), (domain, "MX", f"10 {m.host}", "who takes the mail"), (domain, "TXT", "v=spf1 mx ~all", "who may send for it (SPF)"),
            (f"{KEYNAME}._domainkey.{domain}", "TXT", key or "?", "the signature (DKIM)"), (f"_dmarc.{domain}", "TXT", f"v=DMARC1; p=quarantine; rua=mailto:postmaster@{domain}", "what to do with fakes (DMARC)")]


def in_dns(ui, name, kind):
    ok, out = look(ui, "dig", "+short", "+time=3", "+tries=1", name, kind)
    if "timed out" in out or "no servers" in out:
        return None
    return ["".join(re.findall(r'"([^"]*)"', ln)) if '"' in ln else ln.rstrip(".") for ln in out.splitlines() if ln and not ln.startswith(";")]


def same(kind, want, have):
    if kind == "MX":
        return have.split()[-1:] == want.split()[-1:]
    if want.startswith("v=spf1"):
        return have.startswith("v=spf1") and have != "v=spf1 -all"
    return have.startswith("v=DMARC1") if want.startswith("v=DMARC1") else re.sub(r"\s", "", have) == re.sub(r"\s", "", want)


def records_text(ui, m, domain, check=True):
    out = ["Enter these lines where you bought the domain, or where its DNS is.", ""]
    for name, kind, want, use in records(ui, m, domain):
        state = ""
        if check:
            have = in_dns(ui, name, kind)
            if have is None:
                state = "   (the DNS servers don't answer)"
            else:
                fits = [h for h in have if same(kind, want, h)]
                near = [h for h in have if kind != "TXT" or h.split(" ")[0].split(";")[0] == want.split(" ")[0].split(";")[0]]
                state = "   \u2713 right" if fits else "   missing" if not near else f"   wrong now: {near[0][:60]}"
        out += [f"## {use[0].upper() + use[1:]}{state}", "", f"Name   {name}", f"Kind   {kind}", f"Value  {want}", ""]
    ip = records_ip(ui)
    back = ""
    if ip and check:
        names = [ln.rstrip(".") for ln in look(ui, "dig", "+short", "+time=3", "+tries=1", "-x", ip)[1].splitlines() if ln and not ln.startswith(";")]
        back = "   \u2713 right" if m.host in names else f"   now: {names[0]}" if names else "   missing"
    out += [f"## The name of the address{back}", "", f"Your hoster has a setting \"reverse DNS\" or \"PTR\" for the address{' ' + ip if ip else ''}. Set it to {m.host}. Without it, many servers refuse your mail."]
    return "\n".join(out)


def records_ip(ui):
    from .websites import public_address
    return public_address()


def pick_domain(ui, w, m, given=None, name="Which domain"):
    return w.pick(name, m.domains, given=given.lower() if given else None)


@action("mailserver.dns")
@guided("What to enter at the domain", "Which domain")
def dns(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    domain = pick_domain(ui, w, m, said.get("domain") or target)
    if not need(ui, "bind9-dnsutils", "The program dig looks what is in DNS now.", "dig"):
        return
    ui.say("Asking the DNS servers...")
    ui.page(f"DNS lines for {domain}", records_text(ui, m, domain))


@action("mailserver.domain")
@guided("Add a mail domain", "Domain", "Who gets its mail")
def add_domain(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    domain = w.ask("Domain", "Which domain, like example.org?", given=said.get("domain") or target, check=lambda t: is_mail_domain(t) or (f"{t} is here already." if t.lower() in m.domains else None)).lower()
    owner = w.pick("Who gets its mail", [(None, "New mailboxes, I add them afterwards")] + [("=" + d, f"The same people as {d}, like anita@{domain} for anita@{d}") for d in m.domains] + [(b, b) for b in m.boxes])
    m.domains.append(domain)
    if owner and owner.startswith("="):
        for a in [*m.boxes, *m.names]:
            if a.endswith("@" + owner[1:]):
                m.names.setdefault(f"{a.split('@')[0]}@{domain}", [a])
    elif owner:
        m.names["@" + domain] = [owner]
    m.names.setdefault(f"postmaster@{domain}", [next(iter(m.boxes), f"postmaster@{m.domains[0]}")])
    carry_out(ui, f"Take mail for {domain}?", new_key(domain) + m.write(), f"The server takes mail for {domain}. Next: what to enter at the domain", undo_what=f"No mail for {domain} any more")


@action("mailserver.undomain")
@guided("Remove a mail domain", "Which domain")
def drop_domain(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    domain = pick_domain(ui, w, m, said.get("domain") or target)
    if len(m.domains) == 1:
        ui.say("That's the only domain. To take everything away, type: remove the mail server", bad=True)
        return
    inside = [a for a in m.boxes if a.endswith("@" + domain)]
    if inside:
        ui.say(f"{domain} still has {system.many(len(inside), 'mailbox')}: {', '.join(inside[:4])}. Remove them first.", bad=True)
        return
    m.domains.remove(domain)
    m.names = collections.OrderedDict((a, to) for a, to in m.names.items() if not a.endswith("@" + domain))
    carry_out(ui, f"Stop taking mail for {domain}?", m.write(), f"The server doesn't take mail for {domain} any more. Remove its MX line in DNS too.")


# ---------- certificate, provider, on and off ----------

@action("mailserver.cert")
@guided("Certificate of the mail server", "Which one")
def certificate(ui, w, target=None, **said):
    from . import websites
    m = the_mail(ui)
    if not m:
        return
    now = os.path.realpath(CERT)
    fits = []
    for f in websites.used_certificates(ui):
        try:
            days, issuer, names = websites.read_certificate(read(ui, f) or "")
        except ValueError:
            continue
        if days > 0 and any(n == m.host or n.startswith("*.") and n[2:] == m.host.split(".", 1)[-1] for n in names) and os.path.realpath(f) != now:
            fits.append((f, f"The one for {' '.join(names[:2])}, {websites.in_words(days)}"))
    try:
        days, issuer, _ = websites.read_certificate(read(ui, CERT) or "")
        state = "Now: " + ("made by this server itself, so mail programs warn" if now.startswith(HOME) else f"from {issuer}, {websites.in_words(days)}")
    except ValueError:
        state = "I can't read the one it has now."
    which = w.pick("Which one", fits + [("free", f"A free one for {m.host} from Let's Encrypt, renews by itself")], hint=state)
    plan, notes = [], [state + "."]
    web = system.have("nginx") and system.is_active("nginx") == "active"
    if which == "free":
        if not need(ui, "certbot" + " python3-certbot-nginx" * web, "certbot gets free certificates from Let's Encrypt, and renews them by itself.", "certbot"):
            return
        plan.append(Run(f"certbot certonly {'--nginx' if web else '--standalone'} --non-interactive --agree-tos --register-unsafely-without-email --cert-name {q(m.host)} -d {q(m.host)} --deploy-hook 'systemctl reload postfix dovecot'",
                        timeout=400, explain=websites.why_no_certificate))
        plan += router.allow(ui, "allow 80/tcp") if not web else []
        plan = plan[1:] + plan[:1]
        which = f"{websites.LIVE}/{m.host}/fullchain.pem"
        notes += [f"Let's Encrypt checks {m.host} over port 80, so its name must point to this server. You agree to its rules: letsencrypt.org/repository"]
        key = f"{websites.LIVE}/{m.host}/privkey.pem"
    else:
        key = key_for(ui, which)
        if not key:
            ui.say("I can't find the key of that certificate.", bad=True)
            return
    old, again = [os.readlink(x) for x in (CERT, KEY)], "systemctl reload postfix dovecot"
    plan += [Run(f"ln -sfn {q(which)} {CERT}", undo=f"ln -sfn {q(old[0])} {CERT}"), Run(f"ln -sfn {q(key)} {KEY}", undo=f"ln -sfn {q(old[1])} {KEY}"), Run(again, undo=again),
             # a reload says "fine" even when the program can't read the new certificate and goes on with the old one
             Run(f"want=$(openssl x509 -in {CERT} -noout -fingerprint); for i in 1 2 3 4 5 6 7 8; do [ \"$(openssl s_client -connect 127.0.0.1:993 </dev/null 2>/dev/null | openssl x509 -noout -fingerprint 2>/dev/null)\" = \"$want\" ] && exit 0; sleep 1; done; "
                 "echo 'The mail server cannot read this certificate.'; journalctl -u dovecot -n 20 -o cat --no-pager | grep Fatal | tail -1; exit 1", fine=False, show="openssl s_client -connect 127.0.0.1:993", timeout=60)]
    carry_out(ui, f"Use this certificate for {m.host}?", plan, "The mail server uses it now. Mail programs don't warn any more.", notes)


def key_for(ui, cert):
    """The key that belongs to a certificate of a site, or of certbot."""
    if cert.endswith("/fullchain.pem") and os.path.exists(cert.replace("fullchain", "privkey")) or "/etc/letsencrypt/live/" in cert:
        return cert.replace("fullchain", "privkey")
    for name, on, path in system.nginx_sites():
        for f in [path, *glob.glob(f"/etc/nginx/jpp/{name}/*.conf")]:
            if cert in system.site_values(f, "ssl_certificate"):
                return next(iter(system.site_values(f, "ssl_certificate_key")), None)
    return None


@action("mailserver.relay")
@guided("Send mail through a provider", "How", "Mail server", "Port", "Login name", "Password")
def relay(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    now = look(ui, "postconf", "-h", "relayhost")[1].strip()
    again = "postfix reload"
    old = " ".join(q(ln) for ln in look(ui, "postconf", "relayhost", "smtp_sasl_auth_enable", "smtp_sasl_password_maps", "smtp_sasl_security_options", "smtp_tls_security_level", "smtp_tls_wrappermode")[1].splitlines())
    if w.pick("How", [("via", "Through a provider, when port 25 is blocked here")] + ([("self", f"Straight to the other mail servers, not through {now}")] if now else [])) == "self":
        carry_out(ui, "Send mail without the provider?", [Run("postconf -e relayhost= smtp_sasl_auth_enable=no smtp_tls_security_level=may smtp_tls_wrappermode=no", undo=f"postconf -e {old}"), Run(again, undo=again)], "Mail goes straight to the other mail servers again.")
        return
    host = w.ask("Mail server", "Outgoing mail server of the provider, like smtp.example.com:", check=is_domain)
    port = w.ask("Port", "Its port:", "587", check=is_port)
    user = w.ask("Login name", "Login name there:", optional=True, check=is_login)
    word = w.ask("Password", "Password there:", secret=True) if user else ""
    door = f"[{host}]:{port}"
    more = [f"relayhost = {door}", f"smtp_tls_security_level = {'encrypt' if user else 'may'}", f"smtp_tls_wrappermode = {'yes' if port == '465' else 'no'}"]
    if user:
        more += ["smtp_sasl_auth_enable = yes", f"smtp_sasl_password_maps = texthash:{RELAY}", "smtp_sasl_security_options = noanonymous"]
    plan = [Put(RELAY, f"{door} {user}:{word}\n", "600", secret=True)] if user else []
    carry_out(ui, f"Send all mail through {host}?", plan + [Run("postconf -e " + " ".join(q(x) for x in more), undo=f"postconf -e {old}"), Run(again, undo=again)], f"All mail goes out through {host} now. Next: send a test mail",
              ["The provider must allow the addresses of your domain as sender.", "Mail to this server still comes straight here."])


def states(ui):
    return [(u, system.is_active(u) == "active") for u in UNITS]


@action("mailserver.status")
def status(ui, target=None):
    from . import websites
    m = the_mail(ui)
    if not m:
        return
    rows = [(f"{'On' if on else 'OFF'}", {"postfix": "takes and sends mail (Postfix)", "dovecot": "keeps it, for mail programs (Dovecot)", "rspamd": "finds spam (rspamd)"}[u]) for u, on in states(ui)]
    try:
        days, issuer, _ = websites.read_certificate(read(ui, CERT) or "")
        cert = "made by this server itself, mail programs warn. Type: mail server certificate" if os.path.realpath(CERT).startswith(HOME) else f"from {issuer}, {websites.in_words(days)}"
    except ValueError:
        cert = "I can't read it"
    waiting = re.search(r"in (\d+) Request", look(ui, "postqueue", "-p", root=True)[1])
    via = look(ui, "postconf", "-h", "relayhost")[1].strip()
    out = str(table(rows)) + "\n\n" + str(table([("Name", m.host), ("Domains", ", ".join(m.domains)), ("Mailboxes", str(len(m.boxes))), ("Certificate", cert), ("Waiting to be sent", system.many(int(waiting.group(1)), "mail") if waiting else "nothing"),
                                                ("Goes out", f"through {via}" if via else "straight to the other servers" + port25())]))
    ui.page("Mail server", out, things=[Thing("service", u, state="active" if on else "inactive") for u, on in states(ui)])


@system.aside
def port25():
    """Can this server reach others at port 25? Many hosters block it."""
    try:
        with socket.create_connection(("gmail-smtp-in.l.google.com", 25), timeout=4):
            return ""
    except OSError:
        return ". But port 25 looks blocked here. Ask your hoster, or type: send mail through a provider"


@action("mailserver.toggle")
def toggle(ui, target=None):
    if not the_mail(ui):
        return
    on, words = all(x for _, x in states(ui)), getattr(ui, "typed", "").lower()
    want = True if re.search(r"turn(ed)? on|\bstart|enable", words) else False if re.search(r"turn(ed)? off|\bstop|disable", words) else not on
    if want == on:
        ui.say(f"The mail server is {'on' if on else 'off'} already.")
        return
    line = "systemctl {} --now postfix dovecot rspamd"
    carry_out(ui, f"Turn {'on' if want else 'off'} the mail server?", [Run(line.format("enable -q" if want else "disable -q"), undo=line.format("disable -q" if want else "enable -q"))], f"The mail server is {'on' if want else 'off'}.",
              [] if want else ["Other servers keep mail for you and try again, mostly for five days."])


@action("mailserver.remove")
@guided("Remove the mail server", "The mails")
def remove(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    keep = w.pick("The mails", [(True, f"Keep all mails in {STORE}"), (False, "Delete them for good")])
    files = [DOMAINS, BOXES, NAMES, LOGINS, RELAY, USERS, "/etc/dovecot/jpp-spam.sieve", f"{SPAM}/dkim_signing.conf"]
    back = "".join(f"[ ! -e {f}.off ] || mv {f}.off {f}; " for f in files)
    move = "".join(f"[ ! -e {f} ] || mv {f} {f}.off; " for f in files)
    conf = ["/etc/postfix/main.cf", "/etc/postfix/master.cf", "/etc/dovecot/dovecot.conf"]
    plan = [Run("systemctl disable -q --now dovecot rspamd", undo="systemctl enable -q --now rspamd dovecot; systemctl restart postfix")]
    plan += [Run(f"cp -p {f} {f}.with-jpp && [ ! -e {f}.before-jpp ] || cp -p {f}.before-jpp {f}", undo=f"cp -p {f}.with-jpp {f}", show=f"cp -p {f}.before-jpp {f}") for f in conf]
    plan += [Run(move + "true", undo=back + "true", show="put away the files of j++ in /etc/postfix, /etc/dovecot and /etc/rspamd"), Run("systemctl restart postfix", fine=True), *router.close(ui, *[f"allow {p}/tcp" for p in PORTS])]
    if not keep:
        plan.append(Run(f"find {STORE} -mindepth 1 -delete"))
    carry_out(ui, "Remove the mail server?", plan, "The mail server is gone. The programs are still installed." + (f" All mails are in {STORE}." if keep else ""),
              [f"{system.many(len(m.boxes), 'mailbox')} can't be used any more, and new mail is refused."] + ([] if keep else ["All mails are deleted. This can't be undone."]), level=1 if keep else 2, name="mail", undoable=keep)


# ---------- mailboxes ----------

def used(ui):
    """{address: (kilobytes, mails)}"""
    ok, out = look(ui, "doveadm", "-f", "tab", "quota", "get", "-A", root=True)
    found = {}
    for ln in out.splitlines()[1:]:
        p = ln.split("\t")
        if len(p) >= 4 and p[3].isdigit():
            size, n = found.get(p[0], (0, 0))
            found[p[0]] = (int(p[3]), n) if p[2] == "STORAGE" else (size, int(p[3]))
    return found


def size_words(kb):
    return f"{kb / 1048576:.1f} GB" if kb >= 1048576 else f"{kb / 1024:.0f} MB" if kb >= 1024 else f"{kb} KB"


@action("mailbox.list")
def boxes(ui, target=None):
    m = the_mail(ui)
    if not m:
        return
    room = used(ui)
    others = collections.Counter(t for to in m.names.values() for t in to)
    rows = [(a, size_words(room.get(a, (0, 0))[0]), f"of {size}" if size else "", system.many(room.get(a, (0, 0))[1], "mail"), "" if on else "locked", f"+{others[a]} more addresses" if others[a] > 1 else "+1 more address" if others[a] else "")
            for a, (_, size, on) in m.boxes.items()]
    ui.page("Mailboxes", table(rows, ["Address", "Used", "", "", "", ""], of=lambda r: Thing("mailbox", r[0], on=r[4] != "locked")) or "There are no mailboxes yet. Type: add a mailbox")


def pick_box(ui, w, m, given=None, name="Which mailbox"):
    given = given.lower() if given else None
    if given and "@" not in given:
        given = next((a for a in m.boxes if a.split("@")[0] == given), given)
    return w.pick(name, list(m.boxes), given=given, empty="There are no mailboxes yet. Type: add a mailbox")


@action("mailbox.add")
@guided("Add a mailbox", "Address", "Password", "Most room")
def add_box(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return

    def whole(t):
        return t.lower() if "@" in t else f"{t.lower()}@{m.domains[0]}"
    given = said.get("email") or target
    address = whole(w.ask("Address", f"The new address, like anita@{m.domains[0]}:", given=whole(given) if given else None,
                          check=lambda t: in_(m)(whole(t)) or is_name(whole(t).split("@")[0].replace("+", "")) or (f"{whole(t)} is a mailbox already." if whole(t) in m.boxes else None)))
    word, made = w.password("Password", who=address)
    size = w.ask("Most room", "How big may it get? Like 5G.", optional=True, blank="as big as it wants", check=size_check).upper()
    notes = []
    if address in m.names:
        notes = [f"Until now, mail to {address} went to {' and '.join(m.names[address])}. Now it stays in this mailbox."]
        del m.names[address]
    m.boxes[address] = (hashed(word), size, True)
    if carry_out(ui, f"Make the mailbox {address}?", m.write(), f"{address} can send and get mail now.", notes) and made:
        ui.page(f"The mailbox {address}", f"## The password\n\n{word}\n\nIt is shown only now.\n\n## For the phone or mail program\n\n" + program_text(m, address))


@action("mailbox.password")
@guided("New password for a mailbox", "Which mailbox", "Password")
def password(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    a = pick_box(ui, w, m, said.get("email") or target)
    word, made = w.password("Password", who=a)
    m.boxes[a] = (hashed(word), *m.boxes[a][1:])
    if carry_out(ui, f"Change the password of {a}?", m.write(), f"{a} has a new password. Every phone and mail program needs it now.") and made:
        ui.page("The new password", f"{word}\n\nIt is shown only now. It belongs to {a}.")


@action("mailbox.size")
@guided("How big a mailbox may get", "Which mailbox", "Most room")
def size_(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    a = pick_box(ui, w, m, said.get("email") or target)
    h, old, on = m.boxes[a]
    size = w.ask("Most room", f"How big may it get? Like 5G. Now: {old or 'no limit'}.", optional=True, blank="as big as it wants", check=size_check).upper()
    m.boxes[a] = (h, size, on)
    carry_out(ui, f"Change the room of {a}?", m.write(), f"{a} may get {'as big as ' + size if size else 'as big as it wants'}.", ["When it is full, new mail goes back to the sender."] if size else [])


@action("mailbox.lock")
@guided("Lock or unlock a mailbox", "Which mailbox")
def lock(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    a = pick_box(ui, w, m, said.get("email") or target)
    h, size, on = m.boxes[a]
    words = getattr(ui, "typed", "").lower()
    want = True if re.search(r"\b(unlock|open)", words) else False if re.search(r"\block", words) else not on
    if want == on:
        ui.say(f"{a} is {'open' if on else 'locked'} already.")
        return
    m.boxes[a] = (h, size, want)
    plan = m.write() + ([] if want else [Run(f"doveadm kick {q(a)}", fine=True)])
    carry_out(ui, f"{'Unlock' if want else 'Lock'} {a}?", plan, f"{a} {'can log in again' if want else 'can not log in any more'}.", [] if want else ["New mail still comes in and is kept."])


@action("mailbox.remove")
@guided("Remove a mailbox", "Which mailbox", "Its mails")
def remove_box(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    a = pick_box(ui, w, m, said.get("email") or target)
    keep = w.pick("Its mails", [(True, "Keep them in a folder on this server"), (False, "Delete them for good")])
    user, domain = a.split("@")
    folder = f"{STORE}/{domain}/{user}"
    away = f"{folder}.removed-{time.strftime('%Y%m%d-%H%M%S')}"
    del m.boxes[a]
    lost = []
    for n, to in list(m.names.items()):
        if a in to:
            left = [t for t in to if t != a]
            if left:
                m.names[n] = left
            else:
                del m.names[n]
                lost.append(n)
    if any(n.split("@")[0] == "postmaster" for n in lost) and m.boxes:
        other = next(iter(m.boxes))
        for n in [n for n in lost if n.split("@")[0] == "postmaster"]:
            m.names[n] = [other]
            lost.remove(n)
    plan = m.write() + [Run(f"doveadm kick {q(a)}", fine=True), Run(f"[ ! -d {q(folder)} ] || mv {q(folder)} {q(away)}", undo=f"[ ! -d {q(away)} ] || mv {q(away)} {q(folder)}") if keep else Run(f"rm -rf {q(folder)}")]
    carry_out(ui, f"Remove the mailbox {a}?", plan, f"{a} is gone." + (f" Its mails are in {away}." if keep else ""), ["Mail to it goes back to the sender from now on."] + ([f"These addresses go too: {', '.join(lost)}"] if lost else []) +
              ([] if keep else ["Its mails are deleted. This can't be undone."]), level=1 if keep else 2, name=a, undoable=keep)


@action("mailbox.away")
@guided("Away message", "Which mailbox", "Message")
def away(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    a = pick_box(ui, w, m, said.get("email") or target)
    ok, out = look(ui, "doveadm", "sieve", "list", "-u", a, root=True)
    active = next((ln.split()[0] for ln in out.splitlines() if "ACTIVE" in ln), None)
    if active == "away" or re.search(r"\b(off|stop|remove|back)\b", getattr(ui, "typed", "").lower()):
        if active != "away":
            ui.say(f"{a} has no away message.")
            return
        carry_out(ui, f"Turn off the away message of {a}?", [Run(f"doveadm sieve deactivate -u {q(a)}", undo=f"doveadm sieve activate -u {q(a)} away")], f"{a} doesn't answer by itself any more.")
        return
    text = w.ask("Message", "What does everybody get who writes? Like: I'm back on 7 January.")
    script = 'require ["vacation"];\nvacation :days 3 :addresses [%s] "%s";\n' % (", ".join(f'"{x}"' for x in [a, *[n for n, to in m.names.items() if to == [a] and not n.startswith("@")]]), text.replace("\\", "\\\\").replace('"', '\\"'))
    carry_out(ui, f"Answer mail to {a} with this message?", [Run(f"doveadm sieve put -a -u {q(a)} away", data=script, undo=f"doveadm sieve {'activate' if active else 'deactivate'} -u {q(a)}{' ' + q(active) if active else ''}", show=f"doveadm sieve put -a -u {a} away")],
              f"{a} answers by itself now. To stop it, type: away message off", ["Everybody gets it once in three days at most. The mails stay in the mailbox.", *([f"The filter {active}, which was made in a mail program, rests meanwhile."] if active else [])])


# ---------- more addresses ----------

@action("mailname.list")
def names_(ui, target=None):
    m = the_mail(ui)
    if not m:
        return
    rows = [(a if not a.startswith("@") else f"all others {a}", ", ".join(to)) for a, to in m.names.items()]
    ui.page("More addresses", (table(rows, ["Mail to", "goes to"], of=lambda r: Thing("mailname", r[0].replace("all others ", ""))) or "There are none yet. Type: add a mail address") +
            ("" if any(a.startswith("@") for a in m.names) else "\n\nMail to an address that isn't there goes back to the sender."))


def targets(m):
    def check(t):
        for x in re.split(r"[,\s]+", t.strip().lower()):
            why = is_email(x) or (None if x.split("@")[1] not in m.domains or x in m.boxes or x in m.names else f"{x} isn't here. Type: add a mailbox")
            if why:
                return why
        return None
    return check


@action("mailname.add")
@guided("Another address", "New address", "Goes to")
def name_add(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    a = w.ask("New address", f"Which address, like info@{m.domains[0]}?", check=in_(m), given=said.get("email") or target).lower()
    now = m.names.get(a) or ([a] if a in m.boxes else [])
    where = w.pick("Goes to", [(b, b) for b in m.boxes if b != a] + [("other", "Somewhere else, or to several people")])
    if where == "other":
        where = w.ask("To whom", "One or more addresses, with commas. Another provider is fine too.", check=targets(m)).lower()
    to = [t for t in re.split(r"[,\s]+", where) if t]
    copy = False
    if now:
        copy = w.yes("As before", f"Also to {' and '.join(now)}, as before", "Only to the new one")
    m.names[a] = (now if copy else []) + [t for t in to if not copy or t not in now]
    outside = [t for t in to if t.split("@")[1] not in m.domains]
    carry_out(ui, f"Send mail for {a} to {' and '.join(m.names[a])}?", m.write(), f"Mail to {a} goes to {' and '.join(m.names[a])}.",
              ["Whoever has this mailbox may also send with that address."] * bool(not outside) + ["Some providers put forwarded mail into spam."] * bool(outside))


@action("mailname.remove")
@guided("Remove an address", "Which address")
def name_remove(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    a = w.pick("Which address", list(zip(m.names, lines_of([(n if not n.startswith("@") else f"all others {n}", f"goes to {', '.join(to)}") for n, to in m.names.items()]))), given=(said.get("email") or target or "").lower() or None, empty="There are no other addresses.")
    to = m.names.pop(a)
    carry_out(ui, f"Remove the address {a}?", m.write(), f"{a} is only its own mailbox again." if a in m.boxes else f"Mail to {a} goes back to the sender now.", [f"It went to {', '.join(to)}."])


@action("mailname.rest")
@guided("Mail to unknown addresses", "Which domain", "What happens")
def rest(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    domain = pick_domain(ui, w, m, said.get("domain") or target)
    now = m.names.get("@" + domain)
    to = w.pick("What happens", [(None, "It goes back to the sender" + ("" if now else " (as now)"))] + [(b, f"It goes to {b}" + (" (as now)" if now == [b] else "")) for b in m.boxes])
    if to:
        m.names["@" + domain] = [to]
    elif now:
        del m.names["@" + domain]
    carry_out(ui, "Change what happens to it?", m.write(), f"Mail to unknown addresses at {domain} goes {'to ' + to if to else 'back to the sender'}.", ["That mailbox gets much more spam then, because spammers try many names."] if to else [])


# ---------- spam ----------

LEVELS = [("careful", 8, 20), ("normal", 6, 15), ("strict", 4, 10)]


def level_now(ui):
    text = read(ui, f"{SPAM}/actions.conf") or ""
    m = re.search(r"add_header = (\d+)", text)
    return next((n for n, junk, _ in LEVELS if m and int(m.group(1)) == junk), "normal")


@action("spam.status")
def spam_status(ui, target=None):
    m = the_mail(ui)
    if not m:
        return
    ok, out = look(ui, "rspamc", "stat")
    rows = []
    for words, pattern in (("Looked at", r"Messages scanned: (\d+)"), ("Fine", r"action no action: (\d+)"), ("To Junk", r"action add header: (\d+)"), ("Refused as spam", r"action reject: (\d+)")):
        found = re.search(pattern, out)
        rows.append((words, found.group(1) if found else "0"))
    lists = [(kind, who) for kind, f in (("always refused", "block"), ("always let in", "allow")) for who in listed(ui, f)]
    ui.page("Spam", ("" if ok else "The spam filter is off. Type: turn on the mail server\n\n") + "Since the filter started:\n\n" + str(table(rows)) + f"\n\nHow strict it is: {level_now(ui)}\n\n" +
            (table([(who, kind) for kind, who in lists], ["Sender", ""], of=lambda r: Thing("mailsender", r[0], on=r[1] == "always let in")) or "No senders of your own are blocked or let in."))


@action("spam.level")
@guided("How strict the spam filter is", "How strict")
def spam_level(ui, w, target=None, **said):
    if not the_mail(ui):
        return
    now = level_now(ui)
    texts = {"careful": "Careful: more spam comes through, hardly ever a good mail in Junk", "normal": "Normal", "strict": "Strict: less spam, but look into Junk more often"}
    which = w.pick("How strict", [(n, texts[n] + ("   (as now)" if n == now else "")) for n, _, _ in LEVELS])
    _, junk, refuse = next(x for x in LEVELS if x[0] == which)
    carry_out(ui, "Change the spam filter?", [Put(f"{SPAM}/actions.conf", f"# Written by j++.\nadd_header = {junk};\nreject = {refuse};\ngreylist = null;\n", "644"), *spam_again()], f"The spam filter is {which} now.")


def spam_again():
    again = "systemctl restart rspamd"
    return [Run("rspamadm configtest", explain=why_not), Run(again, undo=again)]


def listed(ui, which):
    return [re.sub(r"\\(.)", r"\1", x) for x in re.findall(r"(?m)^/\^?(.*?)\$/i$", read(ui, f"/etc/rspamd/jpp-{which}.map") or "")]


def lists_plan(ui, which, who):
    """Write one of the two lists of senders. who: addresses, or @domains."""
    text = "".join("/" + ("" if a.startswith("@") else "^") + re.sub(r"([.+])", r"\\\1", a) + "$/i\n" for a in who)
    conf = ("# Written by j++: senders that are always refused, and always let in.\n" +
            "".join(f'JPP_{w.upper()} {{ type = "from"; extract_from = "both"; regexp = true; map = "/etc/rspamd/jpp-{w}.map"; prefilter = true; action = "{act}"; }}\n' for w, act in (("allow", "accept"), ("block", "reject"))))
    other = "allow" if which == "block" else "block"
    return [Put(f"/etc/rspamd/jpp-{which}.map", text, "644")] + ([Put(f"/etc/rspamd/jpp-{other}.map", "", "644")] if read(ui, f"/etc/rspamd/jpp-{other}.map") is None else []) + [Put(f"{SPAM}/multimap.conf", conf, "644"), *spam_again()]


def is_sender(t):
    return None if re.fullmatch(r"[^@\s]*@?[\w.-]+\.\w+", t) else "Like bob@example.com, or a whole domain like example.com"


def sender_job(ui, w, which, given, title, done):
    if not the_mail(ui):
        return
    who = w.ask("Sender", "Which address, like bob@example.com? Or a whole domain, like example.com.", check=is_sender, given=given).lower()
    who = who if "@" in who else "@" + who
    if who in listed(ui, which):
        ui.say(f"{who} is on that list already.")
        return
    other = "allow" if which == "block" else "block"
    left = [x for x in listed(ui, other) if x != who]
    plan = ([Put(f"/etc/rspamd/jpp-{other}.map", "".join("/" + ("" if a.startswith("@") else "^") + re.sub(r"([.+])", r"\\\1", a) + "$/i\n" for a in left), "644")] if len(left) != len(listed(ui, other)) else [])
    carry_out(ui, title.format(who), plan + lists_plan(ui, which, listed(ui, which) + [who]), done.format(who))


@action("spam.block")
@guided("Block a sender", "Sender")
def spam_block(ui, w, target=None, **said):
    sender_job(ui, w, "block", said.get("email") or said.get("domain") or target, "Refuse all mail from {}?", "Mail from {} is refused.")


@action("spam.allow")
@guided("Always let a sender in", "Sender")
def spam_allow(ui, w, target=None, **said):
    sender_job(ui, w, "allow", said.get("email") or said.get("domain") or target, "Never treat {} as spam?", "Mail from {} never goes to Junk.")


@action("spam.forget")
@guided("Take a sender off the lists", "Sender")
def spam_forget(ui, w, target=None, **said):
    if not the_mail(ui):
        return
    both = [(x, "block") for x in listed(ui, "block")] + [(x, "allow") for x in listed(ui, "allow")]
    who = w.pick("Sender", [(x, f"{x}   {'blocked' if k == 'block' else 'always let in'}") for x, k in both], given=target, empty="No senders of your own are blocked or let in.")
    which = dict(both)[who]
    carry_out(ui, f"Take {who} off the list?", lists_plan(ui, which, [x for x in listed(ui, which) if x != who]), f"The filter decides about {who} again.")


# ---------- what went in and out ----------

def traffic(ui, n=6000):
    """[(time, from, to, state, why, id)] of the last mails, newest last."""
    ok, out = look(ui, "journalctl", "-t", "postfix/qmgr", "-t", "postfix/smtp", "-t", "postfix/lmtp", "-t", "postfix/local", "-t", "postfix/smtpd", "-t", "postfix/bounce", "-n", str(n), "-o", "short-iso", "--no-pager", root=True)
    who, rows = {}, []
    for ln in out.splitlines():
        t = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d:\d\d)", ln)
        when = f"{t.group(3)}.{t.group(2)}. {t.group(4)}" if t else ""
        f = re.search(r"\]: (\w+): from=<([^>]*)>, size", ln)
        if f:
            who[f.group(1)] = f.group(2) or "(an error message)"
        m = re.search(r"\]: (\w+): to=<([^>]*)>.*?status=(\w+) \((.*)\)$", ln)
        if m:
            rows.append((when, who.get(m.group(1), "?"), m.group(2), {"sent": "delivered", "deferred": "waiting", "bounced": "came back"}.get(m.group(3), m.group(3)), m.group(4), m.group(1)))
        r = re.search(r"NOQUEUE: (?:milter-)?reject: .*?: (\d{3} .*?); from=<([^>]*)> to=<([^>]*)>|(\w+): milter-reject: .*?: (\d.*?); from=<([^>]*)> to=<([^>]*)>", ln)
        if r:
            why, a, b = (r.group(1), r.group(2), r.group(3)) if r.group(1) else (r.group(5), r.group(6), r.group(7))
            rows.append((when, a or "(nobody)", b, "refused", why, ""))
    return rows


@action("mailflow.log")
def flow(ui, target=None):
    if not the_mail(ui):
        return
    rows = traffic(ui)[-200:][::-1]
    ui.page("Sent and received mail", table([r[:4] for r in rows], ["When", "From", "To", ""], of=lambda r: Thing("mail", r[1], to=r[2])) or "No mail came in or went out yet.")


@action("mailflow.search")
@guided("What happened to a mail", "Address or word")
def flow_search(ui, w, target=None, **said):
    if not the_mail(ui):
        return
    word = w.ask("Address or word", "The sender, the receiver, or a part of it:", given=said.get("email") or target).lower()
    rows = [r for r in traffic(ui, 60000) if word in f"{r[1]} {r[2]} {r[5]}".lower()][-60:][::-1]
    ui.page(f"Mails with {word}", "\n\n".join(f"{when}  {a} \u2192 {b}\n   {state}: {why}" for when, a, b, state, why, _ in rows) or f"No mail with {word} came in or went out lately.")


@action("mailflow.refused")
def refused(ui, target=None):
    if not the_mail(ui):
        return
    rows = [r for r in traffic(ui, 60000) if r[3] in ("refused", "came back")][-100:][::-1]
    ui.page("Refused mail and mail that came back", "\n\n".join(f"{when}  {a} \u2192 {b}\n   {state}: {why}" for when, a, b, state, why, _ in rows) or "No mail was refused, and none came back.")


@action("mailflow.senders")
def senders(ui, target=None):
    if not the_mail(ui):
        return
    ok, out = look(ui, "journalctl", "-t", "postfix/submission/smtpd", "-t", "postfix/submissions/smtpd", "--since", "-7days", "-o", "cat", "--no-pager", root=True)
    n = collections.Counter(re.findall(r"(?m)^(?!NOQUEUE)\w+: client=.*sasl_username=(\S+)", out))
    ui.page("Who sent how many mails in the last 7 days", table([(a, c) for a, c in n.most_common(50)], ["Mailbox", "Mails"], of="mailbox") + "\n\nVery many mails from one mailbox? Somebody may know its password. Type: lock a mailbox" if n else "Nobody sent mail in the last 7 days.")


@action("mailflow.drop")
@guided("Delete one waiting mail", "Which mail")
def drop(ui, w, target=None, **said):
    ok, out = look(ui, "postqueue", "-j", root=True) if system.have("postqueue") else (False, "")
    rows = []
    for ln in out.splitlines():
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        rows.append((d["queue_id"], d.get("sender") or "(an error message)", ", ".join(r["address"] for r in d["recipients"])[:40], (d["recipients"][0].get("delay_reason") or "")[:60]))
    which = w.pick("Which mail", list(zip([r[0] for r in rows], lines_of([(r[1], "\u2192 " + r[2], r[3]) for r in rows]))), given=target, empty="No mail is waiting.")
    r = next(x for x in rows if x[0] == which)
    carry_out(ui, "Delete this waiting mail?", [Run(f"postsuper -d {q(which)}")], "It is deleted.", [f"From {r[1]} to {r[2]}. It is never sent, and can't be brought back."], level=1)


# ---------- mail in the browser ----------

ROUNDCUBE = "/etc/roundcube/jpp.php"
WEBMAIL = """server {{
    listen 80;
    server_name {name};
    root /var/lib/roundcube/public_html;
    index index.php;
    client_max_body_size 50m;
    access_log /var/log/nginx/webmail.access.log;
    error_log /var/log/nginx/webmail.error.log;

    location ~ \\.php$ {{
        include snippets/fastcgi-php.conf;
        fastcgi_pass unix:{sock};
    }}
    location ~ /\\. {{
        deny all;
    }}
}}
"""


@action("webmail.setup")
@guided("Mail in the browser", "Address")
def webmail(ui, w, target=None, **said):
    m = the_mail(ui)
    if not m:
        return
    path, link = "/etc/nginx/sites-available/webmail", "/etc/nginx/sites-enabled/webmail"
    if os.path.exists(path):
        name = next(iter(system.site_values(path, "server_name")), "")
        ui.say(f"Webmail is here already: http://{name}. To remove it, type: delete site webmail")
        return
    name = w.ask("Address", "Under which name? It needs an address in DNS.", default=f"webmail.{m.domains[0]}", check=is_mail_domain).lower()
    if not need(ui, "roundcube-core roundcube-sqlite3 php-fpm php-sqlite3 nginx", "Roundcube is a mail program in the browser. It needs a web server and PHP.", "roundcube-core"):
        return
    socks = sorted(glob.glob("/run/php/php*-fpm.sock"))
    if not socks:
        ui.say("PHP isn't running. Type: what's wrong with php", bad=True)
        return
    here = "'ssl' => ['verify_peer' => false, 'verify_peer_name' => false]"
    text = f"""<?php
// Written by j++: Roundcube works with the mail server on this machine.
$config['db_dsnw'] = 'sqlite:////var/lib/jpp/webmail/roundcube.db?mode=0640';
$config['imap_host'] = 'localhost:143';
$config['smtp_host'] = 'tls://localhost:587';
$config['smtp_user'] = '%u';
$config['smtp_pass'] = '%p';
$config['smtp_conn_options'] = [{here}];          // the server talks to itself
$config['managesieve_host'] = 'tls://localhost:4190';
$config['managesieve_conn_options'] = [{here}];
$config['plugins'] = ['managesieve'];
$config['product_name'] = 'Mail for {m.domains[0]}';
"""
    add = f'include("{ROUNDCUBE}");'
    old = "/etc/roundcube/config.inc.php"
    plan = [Run("install -d -m 755 /var/lib/jpp && install -d -o www-data -g www-data -m 750 /var/lib/jpp/webmail"), Put(ROUNDCUBE, text, "644"),
            Run(f"grep -qF '{add}' {old} || echo '{add}' >> {old}", undo=f"sed -i '\\#{ROUNDCUBE}#d' {old}"), Put(path, WEBMAIL.format(name=name, sock=socks[-1])), Run(f"ln -sfn {path} {link}", undo=f"rm -f {link}"),
            Run("nginx -t"), Run("systemctl reload nginx", undo="systemctl reload nginx")]
    carry_out(ui, f"Show the mail at http://{name}?", plan, f"Mail works in the browser: http://{name}. Next: free https certificate for webmail",
              ["People log in with their whole mail address and their password. So it needs https before real use: j++ gets a free certificate with \"free https certificate for webmail\".",
               f"{name} must point to this server."])
