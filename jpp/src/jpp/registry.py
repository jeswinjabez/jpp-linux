"""Containers: private registries, where the images of a company live. Log in to one, or run one here."""
import base64
import json
import os
import re

from . import router, system
from .containers import apps, docker_here, engine, image, inspect, port_free, root_for
from .steps import Put, Run, Stop, action, carry_out, guided, is_host, is_person, is_port, look, need, q, table
from .things import Thing

HOLD, NAME, IMAGE = "/etc/jpp/registry", "registry", "registry:3"
ROOTS = "/root/.docker/config.json"


def known(ui):
    """{address: (name, password)} that Docker logs in with."""
    e = engine(ui)
    path = ROOTS if e == "docker" else "/run/containers/0/auth.json"
    ok, out = look(ui, "cat", path, root=True)
    try:
        auths = json.loads(out).get("auths") or {} if ok else {}
    except ValueError:
        auths = {}
    found = {}
    for k, v in auths.items():
        try:
            user, word = base64.b64decode(v.get("auth", "")).decode().split(":", 1)
        except ValueError:
            user, word = "", ""
        found["docker.io" if "index.docker.io" in k else k] = (user, word)
    return found


def is_registry(t):
    host, _, port = t.partition(":")
    return is_host(host) or (is_port(port) if port else None) if "/" not in t else "Only its address, like registry.example.com or 10.0.0.5:5000"


@action("registry.list")
def show(ui, target=None):
    rows = [(k, u or "?") for k, (u, _) in known(ui).items()]
    mine = own(ui)
    text = table(rows, ["Registry", "Logged in as"], of="registry") or "You aren't logged in to any registry. Most public images need no login. Type: log in to a registry"
    if mine:
        text += f"\n\n## The registry of this server\n\n{mine}, for the names: {', '.join(people(ui)) or 'nobody'}\nFingerprint: {finger(ui)}\nTo see what is in it, type: images in the registry"
    ui.page("Registries", text)


@action("registry.login")
@guided("Log in to a registry", "Address", "Name", "Password or token")
def login(ui, w, target=None, **said):
    e = engine(ui)
    where = w.ask("Address", "Which registry? docker.io, ghcr.io, registry.gitlab.com, or an address like 10.0.0.5:5000", given=said.get("host") or said.get("ip") or target, check=is_registry)
    user = w.ask("Name", "Your name there:", check=lambda t: None if re.fullmatch(r"\S+", t) else "Without spaces, please.")
    word = w.ask("Password", "The password. Most of them want a token (an access key) that you make on their website:", secret=True)
    ui.ready()
    plan = []
    if ":" in where or re.fullmatch(r"[\d.]+", where):                     # one of your own often has a certificate of its own
        folder = f"/etc/{'docker' if e == 'docker' else 'containers'}/certs.d/{where}"
        ok, out = look(ui, "sh", "-c", f"curl -sS -m 8 -o /dev/null {f'--cacert {folder}/ca.crt ' if os.path.exists(folder + '/ca.crt') else ''}https://{q(where)}/v2/", timeout=15)
        if not ok and re.search(r"certificate|SSL|issuer", out):
            host, _, port = where.partition(":")
            ok, cert = look(ui, "sh", "-c", f"openssl s_client -connect {q(host)}:{port or 443} -showcerts </dev/null 2>/dev/null | awk '/BEGIN CERT/{{c=\"\"}} {{c=c $0 \"\\n\"}} /END CERT/{{last=c}} END{{printf \"%s\", last}}'", timeout=20)
            print_ = look(ui, "openssl", "x509", "-noout", "-fingerprint", "-sha256", data=cert)[1].partition("=")[2].strip()
            if not print_:
                ui.say(f"{where} has a certificate that I can't read.", bad=True)
                return
            if ui.choose("Trust this registry?", [f"Yes, the fingerprint is right: {print_[:47]}...", "No, stop"]) != 0:
                ui.say("Nothing was changed. On the server of the registry, j++ shows the fingerprint: show the registries")
                return
            plan += [Run(f"install -d -m 755 {q(folder)}"), Put(f"{folder}/ca.crt", cert.strip() + "\n", "644")]
        elif not ok:
            ui.say(f"{where} doesn't answer: {' '.join(out.split())[-100:]}", bad=True)
            return

    def why(out):
        if re.search(r"unauthorized|incorrect username|401|denied", out, re.I):
            return "It doesn't accept that name and password. Many want a token instead of the password."
        return "It doesn't answer." if re.search(r"timeout|refused|no such host|deadline", out, re.I) else None
    there = where if where != "docker.io" else ""
    line = f"{e} login -u {q(user)} --password-stdin {q(there) if there else ''}".rstrip()
    plan.append(Run(line, data=word + "\n", undo=f"{e} logout {q(there) if there else ''}".rstrip(), explain=why, timeout=60))
    if not root_for(e) and system.me() != "root":                          # Docker keeps a login for each person
        plan.append(Run(line, data=word + "\n", undo=f"{e} logout {q(there) if there else ''}".rstrip(), root=False, fine=True, timeout=60))
    carry_out(ui, f"Log in to {where}?", plan, f"You are logged in to {where}. Its images are called {where}/NAME, like: start a new app from {where}/{user.lower()}/shop",
              [f"Docker keeps the login in {ROOTS}, which only root can read."])


@action("registry.logout")
@guided("Log out of a registry", "Which one")
def logout(ui, w, target=None, **said):
    e, rows = engine(ui), known(ui)
    where = w.pick("Which one", [(k, f"{k}   as {u}") for k, (u, _) in rows.items()], given=said.get("host") or target, empty="You aren't logged in to any registry.")
    there = "" if where == "docker.io" else q(where)
    plan = [Run(f"{e} logout {there}".rstrip())] + ([Run(f"{e} logout {there}".rstrip(), root=False, fine=True)] if system.me() != "root" else [])
    carry_out(ui, f"Log out of {where}?", plan, f"You are logged out of {where}.", ["Apps that run now go on. Their images can't be updated without a login."])


# ---------- a registry on this server ----------

def own(ui):
    """The address of the registry that runs here, or ""."""
    try:
        with open(f"{HOLD}/address") as f:
            return f.read().strip()
    except OSError:
        return ""


def people(ui):
    ok, out = look(ui, "cut", "-d:", "-f1", f"{HOLD}/people", root=True)
    return out.split() if ok else []


def finger(ui):
    """What the certificate of the registry here looks like, to compare on other servers."""
    return look(ui, "openssl", "x509", "-noout", "-fingerprint", "-sha256", "-in", f"{HOLD}/cert.pem", root=True)[1].partition("=")[2].strip()


def mine(ui):
    if not own(ui):
        ui.say("This server has no registry of its own. Type: set up a registry")
        raise Stop


@action("registry.setup")
@guided("Your own registry", "Address", "Port", "Name", "Password")
def setup(ui, w, target=None, **said):
    from .dbserver import address
    if own(ui):
        ui.say(f"The registry runs already, at {own(ui)}. To see what is in it, type: images in the registry")
        return
    host = w.ask("Address", "How do the other servers reach this one? Its address, or a name they all know:", address(ui), given=said.get("ip") or said.get("host"), check=is_host)
    port = w.ask("Port", "On which port?", "5000", check=lambda t: is_port(t) or (None if port_free(ui, t) else f"Port {t} is in use already."))
    user = w.ask("Name", "A name to log in with:", "images", check=is_person)
    word, made = w.password(who=user)
    if not docker_here(ui, "A registry runs as an app in Docker."):
        return
    if not need(ui, "apache2-utils", "apache2-utils keeps the passwords of the registry.", "htpasswd", lean=True):
        return
    where = f"{host}:{port}"
    kind = "IP" if re.fullmatch(r"[\d.]+|[\da-fA-F:]*:[\da-fA-F:]+", host) else "DNS"
    trust = f"/etc/docker/certs.d/{where}"
    run = (f"docker run -d --name {NAME} --restart unless-stopped -p {port}:5000 -v registry-data:/var/lib/registry -v {HOLD}:/hold:ro -e REGISTRY_AUTH=htpasswd -e REGISTRY_AUTH_HTPASSWD_REALM=j++ "
           f"-e REGISTRY_AUTH_HTPASSWD_PATH=/hold/people -e REGISTRY_HTTP_TLS_CERTIFICATE=/hold/cert.pem -e REGISTRY_HTTP_TLS_KEY=/hold/key.pem -e REGISTRY_STORAGE_DELETE_ENABLED=true "
           f"-e OTEL_TRACES_EXPORTER=none {IMAGE}")
    if any(r[0] == NAME for r in apps(ui)):
        ui.say(f"There is an app called {NAME} already. Remove or rename it first.", bad=True)
        return
    plan = [Run(f"docker pull -q {IMAGE}", timeout=900), Run(f"install -d -m 700 {HOLD}", undo=f"rm -rf {HOLD}"),
            Run(f"openssl req -x509 -newkey rsa:3072 -nodes -days 3650 -keyout {HOLD}/key.pem -out {HOLD}/cert.pem -subj /CN={q(host)} -addext subjectAltName={kind}:{q(host)} 2>&1", show="make a certificate for 10 years"),
            Run(f"htpasswd -niB {q(user)} > {HOLD}/people", data=word + "\n", show="save the name and the password"),
            Run(run, undo=f"docker rm -f {NAME}"), Run(f"install -d -m 755 {q(trust)} && cp {HOLD}/cert.pem {q(trust)}/ca.crt", undo=f"rm -rf {q(trust)}"), Put(f"{HOLD}/address", where + "\n", "644"),
            Run(f"chmod 711 {HOLD}"), Run(f"for i in $(seq 30); do curl -sk -m 3 -o /dev/null https://127.0.0.1:{port}/v2/ && exit 0; sleep 1; done; docker logs --tail 5 {NAME} 2>&1; exit 1", show="wait until it answers"),
            *router.allow(ui, f"allow {port}/tcp")]
    if carry_out(ui, "Run a registry on this server?", plan, f"The registry runs at {where}.", ["Images are kept in the app data registry-data. Back it up like other app data.", "The connection is encrypted, with a certificate made here. Each server is asked once if it trusts it."]):
        ui.page("Your registry", f"Address       {where}\nName          {user}\nPassword      {word if made else '(the one you chose)'}\nFingerprint   {finger(ui)}\n\nOn every server that uses it, type in j++: log in to a registry\n\nThen here: send an image to the registry\nAnd there: start a new app from {where}/NAME")


def api(ui, where, path, more=""):
    """Ask a registry. The password goes in over standard input. Returns (worked, answer)."""
    user, word = known(ui).get(where, ("", ""))
    ca = f"/etc/docker/certs.d/{where}/ca.crt"
    secret = f'user = "{user}:{word}"\n' if user else ""
    return look(ui, "sh", "-c", f"curl -sS -f -m 20 -K - {f'--cacert {q(ca)}' if os.path.exists(ca) else ''} {more} https://{q(where)}/v2/{path}", root=True, data=secret)


def pick_registry(ui, w, given=None, private=True):
    rows = [k for k in known(ui) if not private or k not in ("docker.io", "ghcr.io")]
    where = own(ui)
    if where and where not in rows and private:
        ui.say(f"This server isn't logged in to its own registry yet. Type: log in to {where}")
        raise Stop
    return w.pick("Which registry", [(k, k) for k in rows], given=given or (rows[0] if len(rows) == 1 else None), empty="You aren't logged in to a private registry. Type: log in to a registry")


@action("registry.images")
@guided("Images in a registry", "Which registry")
def images(ui, w, target=None, **said):
    where = pick_registry(ui, w, said.get("host") or target)
    ok, out = api(ui, where, "_catalog?n=500")
    try:
        names = json.loads(out).get("repositories") or []
    except ValueError:
        ui.fail(f"{where} doesn't say what is in it", out[-300:] + "\n\nSome registries, like the ones of GitHub and Docker, only show it on their website.")
        return
    rows, last = [], {}
    for n in names[:200]:
        ok, out = api(ui, where, f"{n}/tags/list")
        try:
            tags = sorted(json.loads(out).get("tags") or [])
        except ValueError:
            tags = []
        if tags:
            rows.append((n, ", ".join(tags[:8]) + (f" and {len(tags) - 8} more" if len(tags) > 8 else "")))
            last[n] = "latest" if "latest" in tags else tags[-1]
    ui.page(f"Images in {where}", table(rows, ["Image", "Versions"], of=lambda r: Thing("stored", r[0], image=f"{where}/{r[0]}:{last[r[0]]}")) or "It is empty. Type: send an image to the registry")


@action("registry.push")
@guided("Send an image to a registry", "Which image", "Which registry", "Name there")
def push(ui, w, target=None, **said):
    e, name = engine(ui), image(ui, w, said.get("image") or target)
    where = pick_registry(ui, w, said.get("host"), private=False)
    user = known(ui)[where][0]
    short = re.sub(r"^[^/]*[.:][^/]*/", "", name) if "/" in name else name
    guess = short if where not in ("docker.io", "ghcr.io") else f"{user.lower()}/{short.split('/')[-1]}"
    there = w.ask("Name there", "What is it called there? With its version:", guess, check=lambda t: None if re.fullmatch(r"[a-z0-9][a-z0-9._/-]*(:[\w.-]+)?", t) else "Small letters, digits, dots and dashes. Like shop/web:1.2")
    full = f"{where}/{there}"
    new = not inspect(ui, full, "image")
    plan = [Run(f"{e} tag {q(name)} {q(full)}", undo=f"{e} rmi --no-prune {q(full)}" if new else None),
            Run(f"{e} push -q {q(full)}", timeout=3600, explain=lambda out: "That registry doesn't let you write there." if re.search(r"denied|unauthorized", out) else None)]
    carry_out(ui, f"Send {name} to {where}?", plan, f"It is there as {full}. Other servers can use it now, with that name.", undoable=False)


@action("registry.drop")
@guided("Delete an image from the registry", "Which image", "Version")
def drop(ui, w, target=None, **said):
    mine(ui)
    where = own(ui)
    if where not in known(ui):
        ui.say(f"This server isn't logged in to its own registry yet. Type: log in to {where}")
        return
    ok, out = api(ui, where, "_catalog?n=500")
    names = json.loads(out).get("repositories") or [] if ok else []
    name = w.pick("Which image", [(n, n) for n in names], given=target, empty="The registry is empty.")
    ok, out = api(ui, where, f"{name}/tags/list")
    tags = sorted(json.loads(out).get("tags") or []) if ok else []
    tag = w.pick("Version", [(t, t) for t in tags], empty=f"{name} has no versions left.")
    accept = "-H 'Accept: application/vnd.docker.distribution.manifest.v2+json' -H 'Accept: application/vnd.oci.image.index.v1+json' -H 'Accept: application/vnd.docker.distribution.manifest.list.v2+json' -H 'Accept: application/vnd.oci.image.manifest.v1+json'"
    ok, head = api(ui, where, f"{name}/manifests/{tag}", f"-I {accept}")
    digest = (re.findall(r"(?im)^docker-content-digest:\s*(\S+)", head) or [""])[0]
    if not digest:
        ui.fail("The registry doesn't know that version", head[-300:])
        return
    user, word = known(ui)[where]
    plan = [Run(f"curl -sS -f -K - --cacert {q(f'/etc/docker/certs.d/{where}/ca.crt')} -X DELETE https://{q(where)}/v2/{name}/manifests/{digest}", data=f'user = "{user}:{word}"\n', show=f"delete {name}:{tag} in the registry"),
            Run(f"docker exec {NAME} registry garbage-collect --delete-untagged /etc/distribution/config.yml 2>&1 | tail -n 1; docker restart {NAME}", fine=True, show="free its room", timeout=600)]
    carry_out(ui, f"Delete {name}:{tag} from the registry?", plan, f"{name}:{tag} is gone from the registry.", ["This can't be undone. Servers that have the image already keep it.", "Other versions with exactly the same content go too."], level=2, name=f"{name}:{tag}", undoable=False)


@action("registry.person")
@guided("Who may use the registry", "Name", "Password")
def person(ui, w, target=None, **said):
    mine(ui)
    have = people(ui)
    who = w.pick("Name", [(p, f"{p}   (new password, or take out)") for p in have] + [("", "Somebody new")], given=target if target in have else None)
    if who and len(have) > 1 and ui_yes(w):
        carry_out(ui, f"Take {who} out of the registry?", [Run(f"cp -p {HOLD}/people {HOLD}/people.old && htpasswd -D {HOLD}/people {q(who)}", undo=f"mv {HOLD}/people.old {HOLD}/people")], f"{who} can't use the registry any more.")
        return
    who = who or w.ask("New name", "The name:", check=lambda t: is_person(t) or (f"{t} is there already." if t in have else None))
    word, made = w.password(who=who)
    if carry_out(ui, f"Let {who} use the registry?", [Run(f"cp -p {HOLD}/people {HOLD}/people.old && htpasswd -iB {HOLD}/people {q(who)}", data=word + "\n", undo=f"mv {HOLD}/people.old {HOLD}/people")], f"{who} can use the registry now.") and made:
        ui.page("The new password", f"Name        {who}\nPassword    {word}\n\nWrite it down now. j++ doesn't keep it.")


def ui_yes(w):
    return w.pick("What", [("word", "Give a new password"), ("out", "Take out")]) == "out"


@action("registry.remove")
@guided("Remove the registry", "The images")
def remove(ui, w, target=None, **said):
    mine(ui)
    where = own(ui)
    keep = w.yes("The images", "Keep them, for later", "Delete them for good")
    keepat = "/var/lib/jpp/registry-off"
    plan = [Run(f"docker rm -f {NAME}"), Run(f"rm -rf {keepat} && mkdir -p /var/lib/jpp && mv {HOLD} {keepat}"), Run(f"rm -rf {q(f'/etc/docker/certs.d/{where}')}"), *router.close(ui, f"allow {where.rsplit(':', 1)[-1]}/tcp")]
    plan += [] if keep else [Run("docker volume rm registry-data")]
    carry_out(ui, "Remove the registry of this server?", plan, "The registry is gone.", ["Servers that get their images from here can't update any more. Apps that run go on."] + ([] if keep else ["All images in it are deleted for good."]),
              level=2, name="registry", undoable=False)
