"""An own certificate authority: certificates for names inside the company or at home, that every computer trusts which knows the authority."""
import os
import re
import time

from . import system
from .steps import Put, Run, action, carry_out, folder, guided, is_number, lines_of, look, q, table, there
from .things import Thing

HOME = "/etc/jpp/ca"
CA_KEY, CA = f"{HOME}/ca.key", f"{HOME}/ca.crt"
OUT = f"{HOME}/issued"
NAME = r"(?:\*\.)?[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"


def ready(ui):
    if os.path.exists(CA):
        return True
    ui.say("There is no certificate authority yet. Type: make a certificate authority", bad=True)
    return False


def facts(ui, path):
    """(name, days left, text of who it is for)"""
    ok, out = look(ui, "openssl", "x509", "-noout", "-subject", "-enddate", "-ext", "subjectAltName", "-nameopt", "multiline", "-in", path, root=True)
    name = re.search(r"commonName\s*= (.*)", out)
    end = re.search(r"notAfter=(.*)", out)
    try:
        days = int((time.mktime(time.strptime(end.group(1), "%b %d %H:%M:%S %Y %Z")) - time.time()) / 86400) if end else 0
    except ValueError:
        days = 0
    return name.group(1).strip() if name else os.path.basename(path), days, ", ".join(re.findall(r"(?:DNS|IP Address):([^,\s]+)", out))


def issued(ui):
    ok, out = look(ui, "sh", "-c", f"ls -1 {OUT}/*.crt 2>/dev/null", root=True)
    return [os.path.basename(f)[:-4] for f in out.split() if not f.endswith(".chain.crt")] if ok else []


@action("ca.setup")
@guided("Make a certificate authority", "Name")
def setup(ui, w, target=None, **said):
    if os.path.exists(CA):
        ui.say(f"There is one already: {facts(ui, CA)[0]}. Next: certificate from my authority")
        return
    name = w.ask("Name", "Name of the authority, as people see it:", f"{os.uname().nodename} authority", check=lambda t: None if re.fullmatch(r"[\w .,'-]{2,60}", t) else "Letters, digits and spaces only.")
    conf = ("[req]\ndistinguished_name=dn\nx509_extensions=v3\nprompt=no\n[dn]\nCN=" + name + "\n[v3]\nbasicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n")
    plan = [folder(HOME), folder(OUT, "700"), Put(f"{HOME}/ca.conf", conf, "644"),
            Run(f"umask 077; openssl ecparam -name prime256v1 -genkey -noout -out {CA_KEY} && openssl req -new -x509 -days 3650 -key {CA_KEY} -config {HOME}/ca.conf -out {CA} && chmod 644 {CA}", undo=f"rm -f {CA_KEY} {CA}", show=f"openssl req -new -x509 -days 3650 -out {CA}"),
            *trust_plan(CA, "jpp-own")]
    carry_out(ui, "Make a certificate authority?", plan, f"The authority {name} is ready, for 10 years. This server trusts it. Next: certificate from my authority",
              ["It signs certificates for names that only exist in your network, like nas.home or 192.168.1.5.", f"Every computer that should trust them needs the file {CA} once.", f"Keep {CA_KEY} secret: who has it can make certificates that your computers believe."])


def trust_plan(path, name):
    return [Run(f"install -m 644 {q(path)} /usr/local/share/ca-certificates/{name}.crt", undo=f"rm -f /usr/local/share/ca-certificates/{name}.crt"), Run("update-ca-certificates", undo="update-ca-certificates --fresh >/dev/null", again=True)]


@action("ca.list")
def ca_list(ui, target=None):
    if not ready(ui):
        return
    name, days, _ = facts(ui, CA)
    rows = [(n, *facts(ui, f"{OUT}/{n}.crt")) for n in issued(ui)]
    ui.page("Own certificates", f"The authority: {name}, {days // 365} years left. Its file for other computers: {CA}\n\n" +
            (table([(n, what or cn, f"{days} days left" if days >= 0 else "TOO OLD") for n, cn, days, what in rows], ["Name", "For", ""], of=[Thing("owncert", n, days=days) for n, _, days, _ in rows]) or "It hasn't signed anything yet. Type: certificate from my authority"))


@action("ca.new")
@guided("Certificate from your own authority", "What for", "Names", "Days", "Password")
def new(ui, w, target=None, **said):
    if not ready(ui):
        return
    kind = w.pick("What for", [("server", "A website, or another server or device"), ("person", "A person or a computer, to log in with")])
    if kind == "server":
        names = w.ask("Names", "Which names or addresses? With spaces between them, like nas.home 192.168.1.5:", target or said.get("domain") or "", check=lambda t: next((f"{x} isn't a name or an address." for x in t.split() if not re.fullmatch(NAME, x)), None) if t.split() else "At least one.").split()
    else:
        names = [w.ask("Names", "Name of the person or computer:", check=lambda t: None if re.fullmatch(r"[\w.@ -]{1,60}", t) else "Letters, digits, spaces, dots and @ only.")]
    days = w.ask("Days", "How many days does it count?", "397" if kind == "server" else "730", check=is_number(1, 3650))
    file = re.sub(r"[^\w.-]", "-", names[0].replace("*", "all"))
    word, made = w.password("Password") if kind == "person" else ("", False)
    again = file in issued(ui)
    alt = ",".join(("IP:" if re.fullmatch(r"[\d.]+|[0-9a-fA-F:]*:[0-9a-fA-F:]*", n) else "DNS:") + n for n in names) if kind == "server" else ("email:" + names[0] if "@" in names[0] else "DNS:" + re.sub(r"[^\w.-]", "-", names[0]))
    ext = f"basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage={'serverAuth' if kind == 'server' else 'clientAuth'}\nsubjectAltName={alt}\n"
    base = f"{OUT}/{file}"
    plan = [Put(f"{base}.ext", ext, "644"),
            Run(f"umask 077; openssl ecparam -name prime256v1 -genkey -noout -out {base}.key && openssl req -new -key {base}.key -subj {q('/CN=' + names[0].replace('/', '-'))} -out {base}.csr && "
                f"openssl x509 -req -in {base}.csr -CA {CA} -CAkey {CA_KEY} -CAcreateserial -days {days} -sha256 -extfile {base}.ext -out {base}.crt && rm -f {base}.csr && cat {base}.crt {CA} > {base}.chain.crt && chmod 644 {base}.crt {base}.chain.crt",
                undo=None if again else f"rm -f {base}.key {base}.crt {base}.chain.crt", show=f"openssl x509 -req -CA {CA} -days {days} -out {base}.crt")]
    if kind == "person":
        plan.append(Run(f"umask 077; openssl pkcs12 -export -in {base}.crt -inkey {base}.key -certfile {CA} -name {q(names[0])} -passout stdin -out {base}.p12", data=word, undo=f"rm -f {base}.p12"))
    if not carry_out(ui, f"Sign a certificate for {' '.join(names)}?", plan, f"It is ready. {'Use it for a site: use my certificate for a site' if kind == 'server' else 'Give it to them: get a certificate as a file'}", [f"It counts {days} days."] + (["There is one with this name. The new one takes its place."] if again else [])):
        return
    if made:
        ui.page("The password", f"The password of the file for {names[0]}:\n\n    {word}\n\nThe browser asks for it once, when the file is opened. It is shown only now.")


def one(ui, w, given=None, name="Which one"):
    rows = [(n, *facts(ui, f"{OUT}/{n}.crt")) for n in issued(ui)]
    return w.pick(name, list(zip([r[0] for r in rows], lines_of([(n, what or cn, f"{days} days left") for n, cn, days, what in rows]))), given=given, empty="The authority hasn't signed anything yet. Type: certificate from my authority")


@action("ca.use")
@guided("Use an own certificate for a site", "Which one", "Which site")
def use(ui, w, target=None, **said):
    from .websites import put_pair, site, tls
    if not ready(ui):
        return
    name = one(ui, w, target)
    s = site(ui, w, None)
    to = f"/etc/ssl/jpp/{s[0]}"
    names = facts(ui, f"{OUT}/{name}.crt")[2].split(", ")
    wrong = [d for d in system.site_values(s[2], "server_name") if d != "_" and d not in names and "*." + d.split(".", 1)[-1] not in names]
    if wrong:
        ui.say(f"This certificate isn't for {' '.join(wrong)}. Make one that has this name too: certificate from my authority", bad=True)
        return
    tls(ui, s, put_pair(to, Run(f"install -m 644 {OUT}/{name}.chain.crt {to}.crt"), Run(f"install -m 600 {OUT}/{name}.key {to}.key")), f"{to}.crt", f"{to}.key", f"https works on {s[0]}. Computers that know your authority trust it.")


@action("ca.get")
@guided("Get a certificate as a file", "Which one", "Folder")
def get(ui, w, target=None, **said):
    if not ready(ui):
        return
    names = issued(ui)
    which = w.pick("Which one", [("", "The authority itself   (for every computer that should trust it)")] + [(n, n) for n in names], given=target if target in names else None)
    folder = w.path("Folder", "Into which folder?", "folder").rstrip("/")
    me = f"{os.getuid()}:{os.getgid()}"
    if not which:
        plan = [Run(f"install -m 644 {CA} {q(folder + '/authority.crt')} && chown {me} {q(folder + '/authority.crt')}", undo=f"rm -f {q(folder + '/authority.crt')}")]
        carry_out(ui, "Copy the file of the authority?", plan, f"It is in {folder}/authority.crt.", HOW)
        return
    ok, _ = look(ui, "test", "-e", f"{OUT}/{which}.p12", root=True)
    files = [f"{which}.p12"] if ok else [f"{which}.chain.crt", f"{which}.key"]
    plan = [Run(f"install -m 600 {OUT}/{f} {q(f'{folder}/{f}')} && chown {me} {q(f'{folder}/{f}')}", undo=f"rm -f {q(f'{folder}/{f}')}") for f in files]
    carry_out(ui, f"Copy {which} to {folder}?", plan, f"It is in {folder}: {' and '.join(files)}.", ["Whoever has the .key or .p12 file can say that they are this one. Delete it here when you have moved it."])


HOW = ["On Windows: double click, Install, Local Machine, Trusted Root Certification Authorities.", "On a Mac: double click, then in Keychain Access set it to Always Trust.",
       "On an iPhone: open it, then Settings, General, About, Certificate Trust Settings.", "On Debian: j++, then type: trust a certificate authority", "Firefox has a list of its own: Settings, Privacy, View Certificates, Authorities, Import."]


@action("ca.trust")
@guided("Trust a certificate authority", "File")
def trust(ui, w, target=None, **said):
    file = os.path.expanduser(w.ask("File", "Path of its certificate (.crt or .pem):", given=said.get("path") or target, check=there))
    ok, out = look(ui, "openssl", "x509", "-noout", "-subject", "-nameopt", "multiline", "-ext", "basicConstraints", "-in", file, root=not os.access(file, os.R_OK))
    if not ok:
        ui.say(f"{file} isn't a certificate.", bad=True)
        return
    name = (re.search(r"commonName\s*= (.*)", out) or re.search(r"organizationName\s*= (.*)", out) or re.match(r"()", "")).group(1) or os.path.basename(file)
    if "CA:TRUE" not in out:
        ui.say(f"{name} is the certificate of one server, not of an authority.", bad=True)
        return
    short = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    carry_out(ui, f"Trust {name}?", trust_plan(file, f"jpp-{short}"), f"This server trusts {name}.", ["Every certificate that it signed is believed from now on, for every name. Only do this when you know who it is."])


@action("ca.trusted")
@guided("Own authorities this server trusts", "Which one")
def trusted(ui, w, target=None, **said):
    folder = "/usr/local/share/ca-certificates"
    files = sorted(f for f in os.listdir(folder) if f.endswith(".crt")) if os.path.isdir(folder) else []
    file = w.pick("Which one", [(f, f"{facts(ui, f'{folder}/{f}')[0]}   {f}") for f in files], given=target, hint="Choose one to stop trusting it", empty="This server only trusts the authorities that Debian brings.")
    name = facts(ui, f"{folder}/{file}")[0]
    carry_out(ui, f"No longer trust {name}?", [Run(f"mv {folder}/{q(file)} {folder}/{q(file)}.off", undo=f"mv {folder}/{q(file)}.off {folder}/{q(file)}"), Run("update-ca-certificates --fresh >/dev/null", undo="update-ca-certificates --fresh >/dev/null")], f"This server no longer trusts {name}.")


@action("ca.remove")
@guided("Delete an own certificate", "Which one")
def remove(ui, w, target=None, **said):
    if not ready(ui):
        return
    name = one(ui, w, target)
    carry_out(ui, f"Delete the certificate {name}?", [Run(f"rm -f {OUT}/{q(name)}.*")], f"{name} is deleted here.", ["Computers that have it can still use it until it is too old."], level=2, name=name, undoable=False)
