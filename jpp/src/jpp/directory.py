"""Company login: people from Active Directory or an LDAP server log in here with their own password.

realmd and sssd do the work. sssd also remembers people, so they can log in when the directory is away.
"""
import os
import re

from . import system
from .steps import (Put, Run, action, carry_out, guided, is_domain, is_name, look, need, q, read, table)

CONF = "/etc/sssd/sssd.conf"
RESTART = Run("systemctl restart sssd", undo="systemctl restart sssd")
FORGET = Run("rm -f /var/lib/sss/mc/* /var/lib/sss/db/*")       # else Linux goes on knowing the people for a while
HOMES = Run("pam-auth-update --package --enable mkhomedir", undo="pam-auth-update --package --remove mkhomedir")


def setting(text, key):
    m = re.search(rf"(?m)^\s*{re.escape(key)}\s*=\s*(.*)$", text or "")
    return m.group(1).strip() if m else ""


def put_setting(text, key, value):
    """Set one line in the part of the domain."""
    text = re.sub(rf"(?m)^\s*{re.escape(key)}\s*=.*\n?", "", text)
    return re.sub(r"(?m)^(\[domain/[^\]]+\]\s*)$", lambda m: f"{m.group(1)}\n{key} = {value}", text, count=1) if value is not None else text


def let_in(text, groups, users):
    """Only these may log in. With empty lists sssd would let everybody in, so then it must say deny."""
    text = put_setting(text, "access_provider", "simple" if groups or users else "deny")
    text = put_setting(text, "simple_allow_groups", ", ".join(dict.fromkeys(groups)) or None)
    return put_setting(text, "simple_allow_users", ", ".join(dict.fromkeys(users)) or None)


def domain(ui):
    """("ad" or "ldap", name, settings text), or None when this server isn't connected."""
    text = read(ui, CONF)
    m = re.search(r"(?m)^\[domain/([^\]]+)\]", text or "")
    if not m:
        return None
    return ("ad" if "ad" in (setting(text, "id_provider"), setting(text, "access_provider")) else "ldap"), m.group(1), text


def connected(ui):
    found = domain(ui)
    if not found:
        ui.say("This server isn't connected to a company directory. Type: join active directory, or: connect to ldap")
    return found


@action("ldap.status")
def status(ui, target=None):
    found = connected(ui)
    if not found:
        return
    kind, name, text = found
    ok, out = look(ui, "sssctl", "domain-status", name, root=True)
    online = "yes" if "Online status: Online" in out else "no, only people who logged in before can log in" if "Offline" in out else "?"
    allowed = " ".join(x for x in (setting(text, "simple_allow_users"), setting(text, "simple_allow_groups")) if x)
    rows = [("Directory", "Active Directory" if kind == "ad" else "LDAP"), ("Name", name), ("Server", setting(text, "ldap_uri") or setting(text, "ad_server") or "found by DNS"),
            ("Login service (sssd)", "running" if system.is_active("sssd") == "active" else "stopped. Type: what's wrong with sssd"), ("Can reach it", online),
            ("Who may log in", "nobody yet. Type: who from the company may log in" if setting(text, "access_provider") == "deny" else allowed or "everybody from the company")]
    ui.page("Company login", table(rows))


# realm asks PackageKit whether these are installed, and few servers have PackageKit. With a file to look for, it doesn't have to.
REALMD = """# Written by j++. Both come with sssd.
[sssd-packages]
libnss-sss = /usr/sbin/sssd
libpam-sss = /usr/sbin/sssd
"""


@action("ldap.join")
@guided("Join Active Directory", "Domain", "Admin there")
def join(ui, w, target=None, **said):
    now = domain(ui)
    if now:
        ui.say(f"This server is connected to {now[1]} already. To change that, first type: leave the domain", bad=True)
        return
    name = w.ask("Domain", "Name of the domain, like corp.example.com:", given=said.get("domain") or target, check=is_domain).lower()
    user = w.ask("Admin there", "A login name there that may add computers:", "Administrator", check=lambda t: "Without spaces." if " " in t else None)
    if not need(ui, "realmd sssd sssd-tools libnss-sss libpam-sss adcli samba-common-bin krb5-user", "These programs connect Linux to a Windows domain.", "realm"):
        return
    ui.say(f"Looking for {name}...")
    ok, out = look(ui, "realm", "discover", name, root=True, timeout=60)
    if not ok and "Not authorized" in out:          # just installed, and the message bus doesn't know the new programs yet
        ui.capture(["sh", "-c", "systemctl reload dbus; systemctl reset-failed polkit; systemctl restart polkit; systemctl try-restart realmd"], root=True)
        ok, out = look(ui, "realm", "discover", name, root=True, timeout=60)
    if not ok or "realm-name" not in out:
        ui.fail(f"I can't find the domain {name}", f"This server must use the DNS server of the domain. To set that, type: change dns servers\n\n{out}")
        return
    conf = read(ui, "/etc/realmd.conf") or ""
    later = "" if "libnss-sss" in conf or system.have("pkcon") else conf + "\n" * bool(conf) + REALMD
    if not ui.confirm(f"Join {name}?", [f"The server shows up as a computer in {name}. People from there can log in once you say who.", f"You type the password of {user} next. j++ doesn't see it.", "",
                                        "This runs:"] + (["    sudo write /etc/realmd.conf   (else it can't see that everything is installed)"] if later else []) +
                      [f"    sudo realm join --user={user} {name}"], 1):
        return
    if later:
        ui.capture(["sh", "-c", "cat > /etc/realmd.conf && systemctl try-restart realmd"], root=True, input_text=later)
    if ui.interactive(f"realm join --user={q(user)} {q(name)}", root=True) != 0:
        ui.say(f"Joining {name} didn't work. The reason was on the screen just now.", bad=True)
        return
    text = read(ui, CONF) or ""
    text = put_setting(put_setting(text, "use_fully_qualified_names", "False"), "fallback_homedir", "/home/%u")
    text = let_in(text, [], [])
    if carry_out(ui, "Finish it", [Put(CONF, text, "600"), HOMES, RESTART], f"This server is in {name} now. Next: allow company group NAME", ask=False,
                 log=f"Joined the domain {name}", undo_what="Take back the login settings"):
        ui.page("Joined", f"This server is in {name} now.\n\nNobody from there may log in yet. Say who:\n    who from the company may log in\n\nTo test a person:\n    test company user NAME")


@action("ldap.connect")
@guided("Connect to an LDAP server", "Server", "Base", "Reader")
def connect(ui, w, target=None, **said):
    now = domain(ui)
    if now:
        ui.say(f"This server is connected to {now[1]} already. To change that, first type: leave the domain", bad=True)
        return
    uri = w.ask("Server", "Address, like ldaps://ldap.example.com:", check=lambda t: None if re.fullmatch(r"ldaps?://[\w.:-]+/?", t) else "It starts with ldap:// or ldaps://")
    host = re.sub(r"^ldaps?://|[:/].*$", "", uri)
    guess = ",".join(f"dc={x}" for x in host.split(".")[1:]) if host.count(".") > 1 and not host.replace(".", "").isdigit() else ""
    base = w.ask("Base", "Where people are found (search base), like dc=example,dc=com:", guess, check=lambda t: None if re.fullmatch(r"(\w+=[^,=]+)(,\w+=[^,=]+)*", t) else "Like dc=example,dc=com")
    reader = w.ask("Reader", "Name to read with, like cn=reader,dc=example,dc=com:", optional=True)
    word = w.ask("Password", "Its password:", secret=True) if reader else ""
    ca = w.ask("Certificate", "Path of the company's CA certificate, if it has its own:", optional=True, check=lambda t: None if os.path.isfile(t) else f"There's no file {t}.")
    if not need(ui, "sssd sssd-ldap sssd-tools libnss-sss libpam-sss", "sssd asks the directory who people are and checks their passwords.", "sssd"):
        return
    name = is_name(host) and "company" or re.sub(r"[^\w.-]", "", host)
    text = f"""# Written by j++. To change it: j++, People and access, Company login.
[sssd]
services = nss, pam
domains = {name}

[domain/{name}]
id_provider = ldap
auth_provider = ldap
chpass_provider = ldap
access_provider = deny
ldap_uri = {uri}
ldap_search_base = {base}
cache_credentials = True
fallback_homedir = /home/%u
default_shell = /bin/bash
""" + (f"ldap_default_bind_dn = {reader}\nldap_default_authtok = {word}\n" if reader else "") + \
        (f"ldap_tls_cacert = {ca}\n" if ca else "") + ("ldap_id_use_start_tls = True\n" if uri.startswith("ldap:") else "")
    if carry_out(ui, f"Connect to {host}?", [Put(CONF, text, "600", secret=bool(word)), HOMES, Run("systemctl enable sssd", undo="systemctl disable --now sssd"),
                                             Run("systemctl restart sssd", undo="systemctl try-restart sssd")],
                 f"This server asks {host} now. Next: allow company group NAME",
                 ["Passwords only travel encrypted.", "Nobody from there may log in until you say who.", "People with an account on this server keep it."]):
        look(ui, "sss_cache", "-E", root=True)


@action("ldap.allow")
@guided("Who may log in", "Who", "Name")
def allow(ui, w, target=None, **said):
    found = connected(ui)
    if not found:
        return
    kind, name, text = found
    groups = [g.strip() for g in setting(text, "simple_allow_groups").split(",") if g.strip()]
    users = [u.strip() for u in setting(text, "simple_allow_users").split(",") if u.strip()]
    given = said.get("group") or said.get("person") or target
    options = [("group", "Let a group in"), ("user", "Let one person in"), ("all", "Let everybody from the company in")]
    options += [(("-group", g), f"Take away: group {g}") for g in groups] + [(("-user", u), f"Take away: {u}") for u in users]
    what = w.pick("Who", options, given="group" if given else None)
    if what == "all":
        new = put_setting(put_setting(put_setting(text, "access_provider", "permit"), "simple_allow_groups", None), "simple_allow_users", None)
        done = "Everybody from the company can log in now."
    elif isinstance(what, tuple):
        new = let_in(text, [g for g in groups if what != ("-group", g)], [u for u in users if what != ("-user", u)])
        done = f"{what[1]} can't log in any more."
    else:
        def known(t):
            ok, out = look(ui, "getent", "group" if what == "group" else "passwd", t)
            return None if ok else f"The directory doesn't know {'a group' if what == 'group' else 'anybody'} called {t}."
        who = w.ask("Name", f"Name of the {'group' if what == 'group' else 'person'}:", given=given, check=known)
        if what == "group":
            groups.append(who)
        else:
            users.append(who)
        new = let_in(text, groups, users)
        done = f"{who} can log in now."
    carry_out(ui, "Change who may log in?", [Put(CONF, new, "600", secret="authtok" in text), RESTART], done)


@action("ldap.test")
@guided("Test a person", "Login name")
def test(ui, w, target=None, **said):
    if not connected(ui):
        return
    name = w.ask("Login name", "Login name in the company:", given=said.get("person") or target, check=lambda t: "Without spaces." if " " in t else None)
    ok, out = look(ui, "getent", "passwd", name)
    if not ok:
        ui.say(f"The directory doesn't know {name}, or it can't be reached. Type: company login status", bad=True)
        return
    p = (out.strip().split(":") + [""] * 7)[:7]
    ok, groups = look(ui, "id", "-Gn", name)
    ok, out = look(ui, "sssctl", "user-checks", name, "-a", "acct", root=True)
    may = "yes" if re.search(r"pam_acct_mgmt: Success", out) else "no. Type: who from the company may log in" if "pam_acct_mgmt" in out else "?"
    from . import roles
    ui.page(f"{name} in the directory", table([("Known", "yes"), ("Full name", p[4]), ("May log in here", may), ("Groups", groups.strip()), ("Home folder", p[5]),
                                               ("Shell", p[6]), ("Role in j++", roles.of(name) or "none. Type: give a role")]))


@action("ldap.refresh")
def refresh(ui, target=None):
    if connected(ui):
        carry_out(ui, "Get changes from the directory", ["sss_cache -E"], "The next question goes to the directory again.", ask=False)


@action("ldap.leave")
@guided("Leave the domain", "Domain")
def leave(ui, w, target=None, **said):
    found = connected(ui)
    if not found:
        return
    kind, name, text = found
    lines = [f"People from {name} can't log in here any more. Accounts on this server itself keep working.", "Their home folders stay."]
    if not (system.admins() - _company(ui)):
        ui.say("There's no admin on this server itself, so nobody could manage it. First: add a user", bad=True)
        return
    if kind == "ad":
        carry_out(ui, f"Leave {name}?", ["realm leave", Run("systemctl disable --now sssd", fine=True), FORGET], f"This server isn't in {name} any more.", lines)
    else:
        carry_out(ui, f"Disconnect from {name}?", [Run("systemctl disable --now sssd", undo="systemctl enable --now sssd"), FORGET,
                                                   Run(f"mv {CONF} {CONF}.off", undo=f"mv {CONF}.off {CONF}")], f"This server doesn't ask {name} any more.", lines)


def _company(ui):
    """Admins who only exist in the directory."""
    local = {ln.split(":")[0] for ln in (read(ui, "/etc/passwd") or "").splitlines()}
    return {n for n in system.admins() if n not in local}
