"""More of Kubernetes: areas (namespaces), settings and secrets of apps, jobs at fixed times, storage, a way to an app,
copies that follow the work, ready-made apps (Helm charts), and a copy of the whole Kubernetes."""
import base64
import binascii
import json
import os
import re
import time

from . import containers, jobs, kube, system
from .containers import is_image, port_free
from .kube import BIN, KINDS, OWN, ask, get, here, pick, ready_line, ref, step, title
from .steps import Put, Run, Stop, action, carry_out, guided, is_domain, is_number, is_port, lines_of, look, matches, need, q, read, table
from .things import Thing

HELM, CHARTS = "/usr/local/bin/helm", "/etc/jpp/charts.json"
COPIES, STATE = "/var/backups/jpp/kubernetes", "/var/lib/rancher/k3s"
is_space = matches(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", "Small letters, digits and - please, like shop or team-2.")
is_key = re.compile(r"[A-Za-z0-9_.-]+=", re.S)


def put(ui, *objects, undo=None, show=""):
    """Give objects to Kubernetes. They are read from the input, so a password in them is on no command line."""
    return kube.apply_text(ui, undo=undo, data=json.dumps({"apiVersion": "v1", "kind": "List", "items": list(objects)}), show=f"{' '.join(here(ui)[0])} apply -f -   ({show})")


def patch(ui, a, change, show):
    return step(ui, f"patch {ref(a)} --type strategic -p {q(json.dumps({'spec': {'template': {'spec': change}}}))}", undo=f"rollout undo {ref(a)}", show=f"{' '.join(here(ui)[0])} patch {ref(a)}   ({show})")


def object_of(ui, a):
    return next(iter(get(ui, KINDS[a["kind"]], "-n", a["space"], f"--field-selector=metadata.name={a['name']}")), None) or kube.fail(ui, f"{title(a)} isn't there any more.")


def since(stamp):
    return (stamp or "")[:16].replace("T", " ")


# ---------- areas ----------

def spaces(ui):
    return [o["metadata"]["name"] for o in get(ui, "namespaces") if o["metadata"]["name"] not in OWN]


def pick_space(ui, w, given=None):
    """Which area something belongs to. Nobody is asked when there is only the usual one."""
    names = sorted(spaces(ui), key=lambda n: (n != "default", n))
    return w.pick("Namespace", [(n, n + "   the usual one" * (n == "default")) for n in names], given=given) if len(names) > 1 else "default"


@action("kube.spaces")
def show_spaces(ui, target=None):
    here(ui)
    rows, count = get(ui, "namespaces"), {}
    for a in kube.apps(ui, own=True):
        count[a["space"]] = count.get(a["space"], 0) + 1
    rows = [(o["metadata"]["name"], f"{count.get(o['metadata']['name'], 0)} apps", "going away" if o["status"].get("phase") == "Terminating" else "of Kubernetes itself" if o["metadata"]["name"] in OWN else "", since(o["metadata"]["creationTimestamp"])) for o in rows]
    ui.page("Namespaces of Kubernetes", "A namespace is an area of its own for some apps, like one for each team or project.\n\n" + table(rows, ["Namespace", "", "", "Made"], of=[Thing("kubespace", r[0], own=r[0] in (*OWN, "default")) for r in rows]))


@action("kube.space")
@guided("Make a namespace", "Name")
def space(ui, w, target=None, **said):
    here(ui)
    taken = [o["metadata"]["name"] for o in get(ui, "namespaces")]
    name = w.ask("Name", "Name of the namespace, like shop or team-2:", given=said.get("name") or target, check=lambda t: is_space(t) or (f"There is a namespace {t} already." if t in taken else None))
    carry_out(ui, f"Make the namespace {name}?", [step(ui, f"create namespace {name}", undo=f"delete namespace {name}")], f"The namespace {name} is there. Next: run an app in kubernetes, and pick it there")


@action("kube.unspace")
@guided("Remove a namespace", "Which one")
def unspace(ui, w, target=None, **said):
    here(ui)
    names = [n for n in spaces(ui) if n != "default"]
    name = w.pick("Which one", names, given=said.get("name") or target, empty="There is no namespace of yours. The usual one, default, stays.")
    inside = [a["name"] for a in kube.apps(ui) if a["space"] == name]
    data = [o["metadata"]["name"] for o in get(ui, "pvc", "-n", name)]
    carry_out(ui, f"Remove the namespace {name}?", [step(ui, f"delete namespace {name} --timeout=180s", timeout=200)], f"The namespace {name} is gone.",
              [f"These apps in it go too: {', '.join(inside)}." if inside else "No app is in it."] + ([f"Their data ({', '.join(data)}) is deleted for good."] if data else ["Its settings and secrets are deleted for good."]), level=2, name=name, undoable=False)


# ---------- settings and secrets ----------

def own_settings(ui):
    """[(space, name, secret?, {key: value})] of what people made."""
    out = []
    for o in get(ui, "secrets,configmaps", "-A"):
        space, name, secret = o["metadata"]["namespace"], o["metadata"]["name"], o["kind"] == "Secret"
        if space in OWN or name == "kube-root-ca.crt" or o.get("type", "").startswith(("helm.sh/", "kubernetes.io/service-account")):
            continue
        out.append((space, name, secret, {k: plain(v) if secret else v for k, v in {**(o.get("data") or {}), **({} if secret else dict.fromkeys(o.get("binaryData") or {}, None))}.items()}))
    return sorted(out, key=lambda s: (s[0] != "default", s[:2]))


def plain(value):
    try:
        return base64.b64decode(value).decode()
    except (binascii.Error, UnicodeDecodeError, TypeError):
        return None


def called(s):
    return s[1] if s[0] == "default" else f"{s[0]}/{s[1]}"


def users_of(ui, space, name, secret):
    """The apps that get this setting."""
    out = []
    for o in get(ui, "deployments,statefulsets,daemonsets", "-n", space):
        pod = o["spec"]["template"]["spec"]
        ref_, key, file = ("secretRef", "secretKeyRef", ("secret", "secretName")) if secret else ("configMapRef", "configMapKeyRef", ("configMap", "name"))
        boxes = pod["containers"] + pod.get("initContainers", [])
        if any(e.get(ref_, {}).get("name") == name for b in boxes for e in b.get("envFrom") or []) or any((e.get("valueFrom") or {}).get(key, {}).get("name") == name for b in boxes for e in b.get("env") or []) \
                or any(v.get(file[0], {}).get(file[1]) == name for v in pod.get("volumes") or []):
            out.append({"name": o["metadata"]["name"], "space": space, "kind": o["kind"], "labels": o["spec"]["template"]["metadata"].get("labels", {})})
    return out


def pick_setting(ui, w, given=None, empty="No app has settings or secrets here yet. Type: make a secret in kubernetes"):
    rows = own_settings(ui)
    key = w.pick("Which one", list(zip([called(s) for s in rows], lines_of([(called(s), "secret" if s[2] else "settings", ", ".join(s[3])[:60]) for s in rows]))), given=given, empty=empty)
    return next(s for s in rows if called(s) == key)


@action("kube.settings")
def settings(ui, target=None):
    here(ui)
    rows = own_settings(ui)
    ui.page("Settings and secrets in Kubernetes", table([(called(s), "secret" if s[2] else "settings", ", ".join(s[3])[:60], ", ".join(a["name"] for a in users_of(ui, *s[:3]))) for s in rows], ["Name", "", "Values", "Used by"], of=[Thing("kubesetting", called(s)) for s in rows])
            or "No app has settings or secrets here yet. Type: make a secret in kubernetes")


@action("kube.value")
@guided("Show the values of a setting or secret", "Which one")
def value(ui, w, target=None, **said):
    here(ui)
    s = pick_setting(ui, w, said.get("name") or target)
    ui.page(called(s), "\n\n".join(f"## {k}\n\n{v if v is not None else 'This is not text.'}" for k, v in s[3].items()) or "It is empty.", things=Thing("kubesetting", called(s)))


def pairs_of(text):
    return dict(x.split("=", 1) for x in containers._split(text))


@action("kube.setting")
@guided("Settings or a secret in Kubernetes", "What", "Name", "Values", "Namespace")
def setting(ui, w, target=None, **said):
    here(ui)
    rows = own_settings(ui)
    old = next((s for s in rows if called(s) == target), None)
    if old:
        space, name, secret, now = old
    else:
        asked = getattr(ui, "typed", "").lower()
        secret = w.pick("What", [(True, "A secret: passwords and keys"), (False, "Settings (a config map): what everybody may read")], given=False if re.search(r"config ?map|settings", asked) else True if "secret" in asked else None)
        space = pick_space(ui, w)
        name = w.ask("Name", "Name for it, like shop-settings:", given=said.get("name") or target, check=lambda t: is_space(t) or ("It is there already, and is " + ("settings, not a secret." if secret else "a secret, not settings.") if (space, t, not secret) in [s[:3] for s in rows] else None))
        now = next((s[3] for s in rows if s[:3] == (space, name, secret)), {})
    text = w.ask("Values", "Its values, like PASSWORD=secret USER=shop. Or the path of a file:" + (f" It has {', '.join(now)} already." if now else ""),
                 check=lambda t: None if os.path.isfile(t) else next((f"{x}: write it as NAME=value." for x in containers._split(t) if not is_key.match(x)), None) if t else "At least one, please.")
    if os.path.isfile(text):
        body = read(ui, text)
        if body is None or "\ufffd" in body:
            ui.say("I can only use files with text.", bad=True)
            return
        new = {os.path.basename(text): body}
    else:
        new = pairs_of(text)
    object_ = {"apiVersion": "v1", "kind": "Secret" if secret else "ConfigMap", "metadata": {"name": name, "namespace": space}, "stringData" if secret else "data": new}
    fresh = not any(s[:3] == (space, name, secret) for s in rows)
    users = [] if fresh else users_of(ui, space, name, secret)
    word = "secret" if secret else "settings"
    plan = [put(ui, object_, undo=f"delete {'secret' if secret else 'configmap'} -n {space} {name}" if fresh else None, show=f"{'Secret' if secret else 'ConfigMap'} {name} with {', '.join(new)}"), *(x for a in users for x in (step(ui, f"rollout restart {ref(a)}"), ready_line(ui, a)))]
    carry_out(ui, f"{'Make' if fresh else 'Change'} the {word} {name}?", plan, f"{name} is saved." + ("" if users else " Next: give a setting to an app in kubernetes"),
              [f"{k}: {'(secret)' if secret else v[:60]}" for k, v in new.items()] + ([f"These apps start again with it: {', '.join(a['name'] for a in users)}."] if users else []), undoable=fresh)


@action("kube.give")
@guided("Give a setting or secret to an app", "Which one", "Which app", "How", "Folder")
def give(ui, w, target=None, **said):
    here(ui)
    s = pick_setting(ui, w, target)
    space, name, secret, values = s
    rows = [a for a in kube.apps(ui) if a["space"] == space]
    key = w.pick("Which app", [a["name"] for a in rows], given=said.get("name"), empty=f"No app runs in the namespace {space}. A setting can only be used by apps in the same one.")
    a = next(a for a in rows if a["name"] == key)
    how = w.pick("How", [("env", "As variables: each name is one"), ("files", "As files in a folder: each name is one")])
    box = next(b for b in object_of(ui, a)["spec"]["template"]["spec"]["containers"] if b["name"] == a["box"])
    if how == "env":
        source = {"secretRef" if secret else "configMapRef": {"name": name}}
        if source in (box.get("envFrom") or []):
            ui.say(f"{title(a)} has it already.")
            return
        odd = [k for k in values if not re.fullmatch(r"[A-Za-z_][\w.-]*", k)]
        change, note = {"containers": [{"name": a["box"], "envFrom": [*(box.get("envFrom") or []), source]}]}, [f"The app can't see {odd[0]}: that isn't a name for a variable."] if odd else []
    else:
        folder = w.ask("Folder", "Which folder inside the app? Like /etc/shop. What is in it now can't be seen any more.", check=lambda t: None if re.fullmatch(r"/[\w./-]+", t) else "The whole path please, like /etc/shop.")
        volume = {"name": f"set-{name}"[:63].rstrip("-"), **({"secret": {"secretName": name}} if secret else {"configMap": {"name": name}})}
        change, note = {"volumes": [volume], "containers": [{"name": a["box"], "volumeMounts": [{"name": volume["name"], "mountPath": folder, "readOnly": True}]}]}, [f"{folder}/{k}" for k in values]
    carry_out(ui, f"Give {name} to {title(a)}?", [patch(ui, a, change, f"{how} from {name}"), ready_line(ui, a)], f"{title(a)} has {name} now.", [*note, "The app starts again with it."])


@action("kube.unsetting")
@guided("Remove a setting or secret", "Which one")
def unsetting(ui, w, target=None, **said):
    here(ui)
    space, name, secret, _ = s = pick_setting(ui, w, said.get("name") or target)
    users = users_of(ui, space, name, secret)
    carry_out(ui, f"Remove {called(s)}?", [step(ui, f"delete {'secret' if secret else 'configmap'} -n {space} {name}")], f"{called(s)} is gone.",
              [f"{', '.join(a['name'] for a in users)} can't start again without it."] * bool(users) + ["Its values are deleted for good."], level=2 if users else 1, undoable=False)


# ---------- jobs at fixed times ----------

def timed(ui):
    """[{name, space, when, off, last, good, image}]"""
    runs = {}
    for j in get(ui, "jobs", "-A"):
        for o in j["metadata"].get("ownerReferences") or [{"name": j["metadata"].get("annotations", {}).get("jpp/of")}]:
            runs.setdefault((j["metadata"]["namespace"], o["name"]), []).append(j)
    out = []
    for o in get(ui, "cronjobs", "-A"):
        space, name = o["metadata"]["namespace"], o["metadata"]["name"]
        if space in OWN:
            continue
        mine = sorted(runs.get((space, name), []), key=lambda j: j["metadata"]["creationTimestamp"])
        st = mine[-1].get("status", {}) if mine else {}
        out.append({"name": name, "space": space, "when": jobs.cron_words(o["spec"]["schedule"]) or o["spec"]["schedule"], "off": bool(o["spec"].get("suspend")), "last": since(mine[-1]["metadata"]["creationTimestamp"]) if mine else "",
                    "state": "" if not mine else "worked" if st.get("succeeded") else "FAILED" if any(c["type"] == "Failed" and c["status"] == "True" for c in st.get("conditions") or []) else "runs now", "run": mine[-1]["metadata"]["name"] if mine else None,
                    "image": o["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]["image"]})
    return sorted(out, key=lambda c: (c["space"] != "default", c["space"], c["name"]))


def pick_timed(ui, w, given=None):
    rows = timed(ui)
    key = w.pick("Which job", list(zip([title(c) for c in rows], lines_of([(title(c), "paused" if c["off"] else c["when"], c["state"]) for c in rows]))), given=given, empty="There are no jobs at fixed times in Kubernetes yet. Type: add a cron job in kubernetes")
    return next(c for c in rows if title(c) == key)


@action("kube.crons")
def crons(ui, target=None):
    here(ui)
    rows = timed(ui)
    ui.page("Jobs at fixed times in Kubernetes", table([(title(c), "paused" if c["off"] else c["when"], c["last"], c["state"], c["image"]) for c in rows], ["Job", "When", "Last run (UTC)", "", "Image"], of=[Thing("kubecron", title(c), off=c["off"]) for c in rows])
            or "There are no jobs at fixed times in Kubernetes yet. Type: add a cron job in kubernetes")


@action("kube.cron")
@guided("A job at fixed times in Kubernetes", "Image", "Command", "Namespace", "Name", "How often", "Time")
def cron(ui, w, target=None, **said):
    here(ui)
    image = w.ask("Image", "Which image does the work? Like busybox or postgres:17", given=said.get("image"), check=is_image)
    line = w.ask("Command", "Which command runs in it? Nothing when the image knows it itself.", optional=True)
    space = pick_space(ui, w)
    taken = [c["name"] for c in timed(ui) if c["space"] == space]
    name = w.ask("Name", "Name for the job:", given=said.get("name") or target, check=lambda t: (is_space(t) if len(t) < 53 else "At most 52 letters, please.") or (f"There is a job {t} already." if t in taken else None))
    when = jobs.ask_when(w)
    box = {"name": name, "image": image, **({"command": ["/bin/sh", "-c", line]} if line else {})}
    thing = {"apiVersion": "batch/v1", "kind": "CronJob", "metadata": {"name": name, "namespace": space, "labels": {"app": name}},
             "spec": {"schedule": when.cron, "concurrencyPolicy": "Forbid", "successfulJobsHistoryLimit": 3, "failedJobsHistoryLimit": 3, "jobTemplate": {"spec": {"backoffLimit": 2, "template": {"metadata": {"labels": {"job": name}}, "spec": {"restartPolicy": "Never", "containers": [box]}}}}}}
    carry_out(ui, f"Run {name} {when.words}?", [put(ui, thing, undo=f"delete cronjob -n {space} {name}", show=f"CronJob {name}")], f"{name} runs {when.words}. Next: run a kubernetes job now", [f"{image}: {line}" if line else image, "The times are those of the server where Kubernetes is installed."])


@action("kube.cronnow")
@guided("Run a job of Kubernetes now", "Which job")
def cronnow(ui, w, target=None, **said):
    cmd = " ".join(here(ui)[0])
    c = pick_timed(ui, w, said.get("name") or target)
    run = f"{c['name'][:40].rstrip('-')}-now-{int(time.time())}"
    wait = f"for i in $(seq 300); do s=$({cmd} get job -n {c['space']} {run} -o jsonpath='{{.status.succeeded}}:{{.status.conditions[?(@.type==\"Failed\")].status}}'); case \"$s\" in 1:*|*:True) break;; esac; sleep 1; done; {cmd} logs -n {c['space']} job/{run} --tail=200 2>&1; case \"$s\" in 1:*) exit 0;; esac; exit 1"
    if carry_out(ui, f"Run {title(c)} now?", [step(ui, f"create job -n {c['space']} {run} --from=cronjob/{c['name']} --dry-run=client -o json | {cmd} annotate --local -f - jpp/of={c['name']} -o json | {cmd} apply -f -", show=f"{cmd} create job {run} --from=cronjob/{c['name']}"),
                                              Run(wait, root=here(ui)[1], show=f"{cmd} logs job/{run}   (when it is done)", timeout=330, explain=lambda out: "The job failed. What it said:" if out.strip() else "The job failed without a word.")], f"{title(c)} worked.", undoable=False):
        ui.page(f"{title(c)} worked", ui.last_output or "It said nothing.")


@action("kube.cronlog")
@guided("Log of a job of Kubernetes", "Which job")
def cronlog(ui, w, target=None, **said):
    here(ui)
    c = pick_timed(ui, w, said.get("name") or target)
    if not c["run"]:
        ui.say(f"{title(c)} didn't run yet. It runs {c['when']}.")
        return
    ok, out = ask(ui, "logs", "-n", c["space"], f"job/{c['run']}", "--tail=500")
    ui.page(f"{title(c)}: last run, {c['last']} (UTC), {c['state'].lower()}", out or "It said nothing.")


@action("kube.cronpause")
@guided("Pause a job of Kubernetes, or go on", "Which job")
def cronpause(ui, w, target=None, **said):
    here(ui)
    c = pick_timed(ui, w, said.get("name") or target)
    line = f"patch cronjob -n {c['space']} {c['name']} -p '{{\"spec\":{{\"suspend\":%s}}}}'"
    now, then = ("true", "false") if c["off"] else ("false", "true")
    carry_out(ui, f"Let {title(c)} run again?" if c["off"] else f"Pause {title(c)}?", [step(ui, line % then, undo=line % now)], f"{title(c)} runs {c['when']} again." if c["off"] else f"{title(c)} doesn't run until you let it go on.")


@action("kube.uncron")
@guided("Remove a job of Kubernetes", "Which job")
def uncron(ui, w, target=None, **said):
    here(ui)
    c = pick_timed(ui, w, said.get("name") or target)
    carry_out(ui, f"Remove {title(c)}?", [step(ui, f"delete cronjob -n {c['space']} {c['name']}"), step(ui, f"delete jobs -n {c['space']} -l job={c['name']} --ignore-not-found", fine=True)], f"{title(c)} is gone.", [f"It ran {c['when']}. Its logs go too."], level=2, undoable=False)


# ---------- storage ----------

def disks(ui):
    """[{name, space, size, state, app, path}]"""
    folders = {(o["spec"].get("claimRef") or {}).get("uid"): (o["spec"].get("hostPath") or o["spec"].get("local") or {}).get("path") for o in get(ui, "pv")}
    users = {}
    for o in get(ui, "deployments,statefulsets,daemonsets", "-A"):
        for v in o["spec"]["template"]["spec"].get("volumes") or []:
            if "persistentVolumeClaim" in v:
                users.setdefault((o["metadata"]["namespace"], v["persistentVolumeClaim"]["claimName"]), []).append(o["metadata"]["name"])
    out = []
    for o in get(ui, "pvc", "-A"):
        space, name = o["metadata"]["namespace"], o["metadata"]["name"]
        sets = [n["name"] for n in o["metadata"].get("ownerReferences") or []]
        out.append({"name": name, "space": space, "size": (o["status"].get("capacity") or o["spec"]["resources"]["requests"])["storage"], "state": {"Bound": "", "Pending": "waits for an app"}.get(o["status"].get("phase"), o["status"].get("phase")),
                    "apps": users.get((space, name), []) or sets, "path": folders.get(o["metadata"]["uid"])})
    return sorted(out, key=lambda d: (d["space"] != "default", d["space"], d["name"]))


@action("kube.disks")
def show_disks(ui, target=None):
    here(ui)
    rows = disks(ui)
    paths = [d["path"] for d in rows if d["path"] and re.fullmatch(r"/[\w./-]+", d["path"])]
    ok, out = look(ui, "du", "-shc", *paths, root=True, timeout=40) if paths else (False, "")
    used = {p: n for n, _, p in (ln.partition("\t") for ln in out.splitlines())}
    ui.page("Storage of apps in Kubernetes", table([(title(d), ", ".join(d["apps"]) or "no app", f"{used[d['path']]} used" if d["path"] in used else "", f"{d['size']} asked for", d["state"]) for d in rows], ["Name", "App", "", "", ""], of=[Thing("kubedisk", title(d)) for d in rows])
            or "No app keeps data in Kubernetes yet. Type: add storage to an app in kubernetes")


@action("kube.disk")
@guided("A folder that stays, for an app in Kubernetes", "Which app", "Folder", "Size")
def disk(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target, kinds=("Deployment",))
    folder = w.ask("Folder", "Which folder inside the app should stay? Like /data", check=lambda t: None if re.fullmatch(r"/[\w./-]*[\w-]", t) else "The whole path please, like /data.")
    size = w.ask("Size", "How many GB does it need at most?", "5", given=said.get("size"), check=is_number(1, 100000))
    pod = object_of(ui, a)["spec"]["template"]["spec"]
    if any(m["mountPath"].rstrip("/") == folder.rstrip("/") for b in pod["containers"] for m in b.get("volumeMounts") or []):
        ui.say(f"{folder} stays already.")
        return
    name = f"{a['name']}-{re.sub(r'[^a-z0-9]+', '-', folder.lower()).strip('-') or 'data'}"[:60].rstrip("-")
    if name in [d["name"] for d in disks(ui) if d["space"] == a["space"]]:
        name = f"{name[:50]}-{int(time.time()) % 100000}"
    claim = {"apiVersion": "v1", "kind": "PersistentVolumeClaim", "metadata": {"name": name, "namespace": a["space"], "labels": {"app": a["name"]}}, "spec": {"accessModes": ["ReadWriteOnce"], "resources": {"requests": {"storage": f"{size}Gi"}}}}
    change = {"volumes": [{"name": name[:63], "persistentVolumeClaim": {"claimName": name}}], "containers": [{"name": a["box"], "volumeMounts": [{"name": name[:63], "mountPath": folder}]}]}
    carry_out(ui, f"Keep {folder} of {title(a)}?", [put(ui, claim, undo=f"delete pvc -n {a['space']} {name} --wait=false", show=f"PersistentVolumeClaim {name}"), patch(ui, a, change, f"{folder} on {name}"), ready_line(ui, a)], f"{folder} of {title(a)} stays now, also when the app starts again.",
              ["What is in this folder of the app now isn't copied. It starts empty."] + ([f"{a['want']} copies of the app share it. Not every program can do that; a database can't."] if a["want"] > 1 else []))


@action("kube.undisk")
@guided("Delete storage of Kubernetes", "Which one")
def undisk(ui, w, target=None, **said):
    here(ui)
    rows = disks(ui)
    key = w.pick("Which one", list(zip([title(d) for d in rows], lines_of([(title(d), ", ".join(d["apps"]) or "no app uses it", d["size"]) for d in rows]))), given=said.get("name") or target, empty="No app keeps data in Kubernetes.")
    d = next(d for d in rows if title(d) == key)
    if d["apps"]:
        ui.say(f"{', '.join(d['apps'])} uses it. Remove the app first.", bad=True)
        return
    carry_out(ui, f"Delete {key}?", [step(ui, f"delete pvc -n {d['space']} {d['name']} --timeout=60s", timeout=80)], f"{key} is gone.", ["Everything in it is deleted for good."], level=2, name=d["name"], undoable=False)


# ---------- the way to an app ----------

@action("kube.open")
@guided("How an app in Kubernetes is reached", "Which app", "How", "Domain", "Port outside", "Port inside")
def open_(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target, kinds=("Deployment", "StatefulSet"))
    names = any(o["metadata"]["name"] for o in get(ui, "ingressclasses"))
    domain = said.get("domain")
    way = w.pick("How", ([("name", "By a name, like shop.example.com")] if names else []) + [("port", "At a port of each server"), ("", "Only other apps in Kubernetes reach it")], given="name" if domain and names else None)
    value = w.ask("Domain", "Under which name?", given=domain, check=is_domain) if way == "name" else ""
    old = next((o for o in get(ui, "services", "-n", a["space"]) if o["metadata"]["name"] == a["name"]), None)
    now = [p["port"] for p in old["spec"]["ports"]] if old and old["spec"].get("type") == "LoadBalancer" else []
    outside = w.ask("Port outside", "Which port on the servers?", next((str(p) for p in range(8080, 8180) if port_free(ui, p)), "8080"), check=lambda t: is_port(t) or (None if int(t) in now or port_free(ui, int(t)) else f"Port {t} is taken.")) if way == "port" else ""
    boxes = object_of(ui, a)["spec"]["template"]["spec"]["containers"]
    guess = next((str(p["containerPort"]) for b in boxes for p in b.get("ports") or []), str(old["spec"]["ports"][0]["targetPort"]) if old else "80")
    inside = w.ask("Port inside", "Which port does the app use inside?", guess, check=is_port)
    sel, meta = a["labels"] if a["labels"] else {"app": a["name"]}, {"name": a["name"], "namespace": a["space"], "labels": {"app": a["name"]}}
    keep = {k: v for k, v in (object_of(ui, a)["spec"]["selector"].get("matchLabels") or sel).items()}
    things = [{"apiVersion": "v1", "kind": "Service", "metadata": meta, "spec": {"selector": keep, "type": "LoadBalancer" if way == "port" else "ClusterIP", "ports": [{"name": "main", "port": int(outside or inside), "targetPort": int(inside)}]}}]
    if way == "name":
        things.append({"apiVersion": "networking.k8s.io/v1", "kind": "Ingress", "metadata": meta, "spec": {"rules": [{"host": value, "http": {"paths": [{"path": "/", "pathType": "Prefix", "backend": {"service": {"name": a["name"], "port": {"number": int(inside)}}}}]}}]}})
    was = any(o["metadata"]["name"] == a["name"] for o in get(ui, "ingresses", "-n", a["space"]))
    plan = [step(ui, f"delete service -n {a['space']} {a['name']}") if old else None, put(ui, *things, undo=None if old or was else f"delete svc,ing -n {a['space']} -l app={a['name']} --ignore-not-found", show=", ".join(t["kind"] for t in things)),
            step(ui, f"delete ingress -n {a['space']} {a['name']}") if was and way != "name" else None]
    carry_out(ui, f"Change how {title(a)} is reached?", plan, {"name": f"Open http://{value} once the domain points to this server", "port": f"{title(a)} is at port {outside} of each server of this Kubernetes", "": f"Other apps reach it as {a['name']}:{inside}"}[way],
              ["The way it is reached now stops."] if old else [], undoable=not (old or was))


def ways(ui):
    """[(unit, app, port here, for everybody?, until)] of the ways that are open now."""
    ok, out = look(ui, "systemctl", "list-units", "--plain", "--no-legend", "--state=active", "jpp-way-*", timeout=10)
    rows = []
    for unit in re.findall(r"(?m)^(jpp-way-\S+\.service)", out):
        _, text = look(ui, "systemctl", "show", unit, "-p", "Description", "--value", timeout=10)
        rows.append((unit, *(text.split("|") + ["", "", ""])[:4]))
    return rows


@action("kube.port")
@guided("A way to an app in Kubernetes", "Which app", "Port inside", "Port here", "For whom", "How long")
def port(ui, w, target=None, **said):
    cmd = " ".join(here(ui)[0])
    a = pick(ui, w, said.get("name") or target)
    boxes = object_of(ui, a)["spec"]["template"]["spec"]["containers"]
    guess = next((str(p["containerPort"]) for b in boxes for p in b.get("ports") or []), "")
    inside = w.ask("Port inside", "Which port does the app use inside? Like 80 or 5432", guess, check=is_port)
    mine = w.ask("Port here", "Which port on this server?", next((str(p) for p in range(max(1024, int(inside) + (8000 if int(inside) < 1000 else 0)), 65000) if port_free(ui, p)), ""), given=said.get("port"), check=lambda t: is_port(t) or (None if port_free(ui, int(t)) else f"Port {t} is taken."))
    who = w.pick("For whom", [("127.0.0.1", "Only this server itself"), ("0.0.0.0", "Everybody who reaches this server")])
    hours = w.pick("How long", [("1", "One hour"), ("8", "Eight hours"), ("0", "Until I close it, or the server restarts")])
    unit = f"jpp-way-{mine}"
    line = f"while :; do {cmd} port-forward {ref(a)} --address {who} {mine}:{inside}; sleep 2; done"
    until = time.strftime("%H:%M", time.localtime(time.time() + int(hours) * 3600)) if hours != "0" else "you close it"
    plan = [Run(f"systemctl reset-failed {unit} 2>/dev/null; systemd-run -q --collect --unit {unit} --description {q('|'.join([title(a), mine, 'everybody' if who == '0.0.0.0' else 'this server', until]))} " + (f"timeout {int(hours) * 3600} " if hours != "0" else "") + f"/bin/sh -c {q(line)}",
                undo=f"systemctl stop {unit}", show=f"{cmd} port-forward {ref(a)} --address {who} {mine}:{inside}   (in the background)"),
            Run(f"for i in $(seq 20); do ss -Hltn 'sport = :{mine}' | grep -q . && exit 0; sleep 1; done; journalctl -u {unit} -n 5 -o cat --no-pager; exit 1", show=f"wait until port {mine} is open", timeout=40)]
    carry_out(ui, f"Open a way to {title(a)}?", plan, f"{title(a)} is at port {mine} of this server until {until}", ["The firewall isn't changed. To let others in, type: open a port"] if who == "0.0.0.0" else ["Other computers can't use it."])


@action("kube.ways")
@guided("Close a way to an app in Kubernetes", "Which one")
def close(ui, w, target=None, **said):
    rows = ways(ui)
    unit = w.pick("Which one", list(zip([r[0] for r in rows], lines_of([(r[1], f"port {r[2]}", f"for {r[3]}", f"until {r[4]}") for r in rows]))), given=target, empty="No way to an app is open. Type: open a port to an app in kubernetes")
    row = next(r for r in rows if r[0] == unit)
    carry_out(ui, f"Close the way to {row[1]}?", [f"systemctl stop {unit}"], f"Port {row[2]} doesn't lead to {row[1]} any more.", undoable=False)


# ---------- copies that follow the work ----------

@action("kube.auto")
@guided("Copies that follow the work", "Which app", "Least", "Most", "How busy")
def auto(ui, w, target=None, **said):
    here(ui)
    a = pick(ui, w, said.get("name") or target, kinds=("Deployment", "StatefulSet"))
    old = next((o for o in get(ui, "hpa", "-n", a["space"]) if o["spec"]["scaleTargetRef"]["name"] == a["name"]), None)
    if old:
        now = f"{old['spec'].get('minReplicas', 1)} to {old['spec']['maxReplicas']}"
        name = old["metadata"]["name"]
        if w.pick("What", [("change", "Change the numbers"), ("stop", "Stop it: the copies stay as they are now")], hint=f"{title(a)} has {now} copies by itself now.") == "stop":
            carry_out(ui, f"Stop changing the copies of {title(a)}?", [step(ui, f"delete hpa -n {a['space']} {name}")], f"{title(a)} keeps {a['want']} copies.", undoable=False)
            return
    least = w.ask("Least", "How many copies at least?", str(old["spec"].get("minReplicas", 1)) if old else str(max(1, a["want"])), check=is_number(1, 500))
    most = w.ask("Most", "How many at most?", str(old["spec"]["maxReplicas"]) if old else str(max(int(least) + 1, int(least) * 3)), check=lambda t: is_number(1, 500)(t) or (None if int(t) >= int(least) else f"At least {least}, please."))
    busy = w.ask("How busy", "From how many percent on does another one start? It is about the processor time the app asks for.", "70", check=is_number(5, 500))
    pod = object_of(ui, a)["spec"]["template"]["spec"]
    asks = (next(b for b in pod["containers"] if b["name"] == a["box"]).get("resources") or {}).get("requests", {}).get("cpu")
    thing = {"apiVersion": "autoscaling/v2", "kind": "HorizontalPodAutoscaler", "metadata": {"name": old["metadata"]["name"] if old else a["name"], "namespace": a["space"], "labels": {"app": a["name"]}},
             "spec": {"scaleTargetRef": {"apiVersion": "apps/v1", "kind": a["kind"], "name": a["name"]}, "minReplicas": int(least), "maxReplicas": int(most), "metrics": [{"type": "Resource", "resource": {"name": "cpu", "target": {"type": "Utilization", "averageUtilization": int(busy)}}}]}}
    plan = [None if asks else step(ui, f"set resources {ref(a)} -c {a['box']} --requests=cpu=100m", undo=f"rollout undo {ref(a)}"), put(ui, thing, undo=None if old else f"delete hpa -n {a['space']} {a['name']}", show="HorizontalPodAutoscaler")] + ([] if asks else [ready_line(ui, a)])
    kept = any("persistentVolumeClaim" in v for v in pod.get("volumes") or [])
    carry_out(ui, f"Let {title(a)} have {least} to {most} copies by itself?", plan, f"{title(a)} gets more copies when they are more than {busy}% busy, and fewer when it is quiet",
              ([] if asks else ["The app didn't say how much processor time it needs. It asks for a tenth of a processor from now on, and starts again."]) + (["All copies use the same data. Not every program can do that; a database can't."] if kept else []) + ["It needs a few minutes until the first change."], undoable=not old)


# ---------- ready-made apps (Helm) ----------

def helm(ui):
    """The program helm, checked with its checksum: what to put in front of a command, or None."""
    here(ui)
    if not os.path.exists(HELM) and not system.have("helm"):
        arch, _ = kube.machine()
        if not arch or not need(ui, "curl", "curl downloads files."):
            return None
        ok, out = look(ui, "curl", "-fsSL", "https://get.helm.sh/helm4-latest-version", timeout=30)
        version = out.strip().splitlines()[0] if ok and out.strip() else ""
        if not re.fullmatch(r"v\d+\.\d+\.\d+", version):
            ui.fail("I can't ask which version of Helm is the newest", out)
            return None
        url = f"https://get.helm.sh/helm-{version}-linux-{arch}.tar.gz"
        if not ui.sure(f"Download Helm {version}?", ["Helm installs ready-made apps in Kubernetes. They are called charts.", f"From: {url}", "", "Its checksum is compared afterwards."], 1):
            return None
        ui.interactive(f"t=$(mktemp -d) && cd $t && curl -fL --retry 3 --progress-bar -o helm.tgz {url} && echo \"$(curl -fsSL {url}.sha256 | cut -c1-64)  helm.tgz\" | sha256sum -c --status && tar xzf helm.tgz --strip-components=1 linux-{arch}/helm && install -m 755 helm {HELM}; cd /; rm -r \"$t\"", root=True, wait=False)
        if not os.path.exists(HELM):
            ui.say("The download didn't work, or the file was damaged. Try it again.", bad=True)
            return None
    own = os.path.exists(f"{kube.UNITS}/k3s.service")
    return ("KUBECONFIG=/etc/rancher/k3s/k3s.yaml " if own else "") + (HELM if os.path.exists(HELM) else "helm"), own


def charts(ui, h):
    ok, out = look(ui, "sh", "-c", f"case $({h[0]} version --short) in v3*) all=-a;; esac; {h[0]} list -A $all -o json", root=h[1], timeout=40)        # Helm 4 lists them all by itself
    try:
        return [c for c in json.loads(out[out.index("["):]) if c["namespace"] not in OWN]
    except ValueError:
        return kube.fail(ui, out)


def pick_chart(ui, w, h, given=None):
    rows = [{**c, "space": c["namespace"]} for c in charts(ui, h)]
    key = w.pick("Which one", list(zip([title(c) for c in rows], lines_of([(title(c), c["chart"], c["status"]) for c in rows]))), given=given, empty="No ready-made app is installed in Kubernetes yet. Type: install a helm chart")
    return next(c for c in rows if title(c) == key)


def known(ui):
    try:
        return json.loads(read(ui, CHARTS) or "{}")
    except ValueError:
        return {}


@action("kube.charts")
def show_charts(ui, target=None):
    here(ui)
    if not os.path.exists(HELM) and not system.have("helm"):
        ui.say("No ready-made app is installed in Kubernetes yet. Type: install a helm chart")
        return
    rows = charts(ui, helm(ui))
    ui.page("Ready-made apps in Kubernetes (Helm)", table([(title({**c, "space": c["namespace"]}), c["chart"], c.get("app_version", ""), {"deployed": "installed", "failed": "FAILED"}.get(c["status"], c["status"]), f"change {c['revision']}", c["updated"][:16]) for c in rows],
                                                         ["Name", "Chart", "Version", "", "", "Since"], of=[Thing("kubechart", title({**c, "space": c["namespace"]})) for c in rows]) or "No ready-made app is installed in Kubernetes yet. Type: install a helm chart")


def nested(pairs):
    """a.b=1 as {"a": {"b": 1}}, like helm --set does it."""
    out = {}
    for key, v in pairs.items():
        spot, parts = out, key.split(".")
        for p in parts[:-1]:
            spot = spot.setdefault(p, {})
            if not isinstance(spot, dict):
                raise ValueError(key)
        spot[parts[-1]] = {"true": True, "false": False, "null": None}.get(v, int(v) if re.fullmatch(r"0|-?[1-9]\d{0,15}", v) else v)
    return out


def fits(text):
    if os.path.isfile(text):
        return None
    bad = next((x for x in containers._split(text) if not re.match(r"[\w-]+(\.[\w-]+)*=", x)), None)
    if bad:
        return f"{bad}: write it as name=value, or give the path of a file with settings."
    try:
        nested(pairs_of(text))
    except ValueError as e:
        return f"{e}: this name is used twice in different ways."


def values_step(ui, h, line, text, undo, **kw):
    """A helm command with settings. They are read from the input, so a password in them is on no command line."""
    if text and os.path.isfile(text):
        return Run(f"{h[0]} {line} -f {q(os.path.abspath(text))}", undo=undo and f"{h[0]} {undo}", root=h[1], **kw)
    data = json.dumps(nested(pairs_of(text))) if text else None
    return Run(f"{h[0]} {line}" + (" -f -" if text else ""), undo=undo and f"{h[0]} {undo}", root=h[1], data=data, show=f"helm {line}" + (f" -f -   (with {', '.join(pairs_of(text))})" if text else ""), **kw)


def chart_trouble(out):
    return next((why for words, why in (("cannot be reached|no such host|dial tcp|connection refused", "That address doesn't answer."), ("not found in .* repository|chart .* not found|404", "There is no such chart there."),
                                        ("timed out|context deadline|not ready", "It didn't get ready in time. What's wrong: type kubernetes problems"), ("already exists|cannot re-use a name", "Something with this name is there already.")) if re.search(words, out)), None)


@action("kube.chart")
@guided("Install a ready-made app (Helm chart)", "Which one", "From where", "Name", "Namespace", "Settings")
def chart(ui, w, target=None, **said):
    h = helm(ui)
    if not h:
        return
    what = w.ask("Which one", "What do you want to install? A word to look for, like wordpress. Or the address of a chart, or its folder here.", given=said.get("chart") or target)
    repo, name = "", ""
    if re.match(r"(oci|https?)://", what):
        source = what
    elif os.path.exists(os.path.expanduser(what)):
        source = os.path.abspath(os.path.expanduser(what))
    else:
        ok, out = look(ui, "sh", "-c", f"{h[0]} search hub {q(what)} -o json --list-repo-url", timeout=40)
        try:
            found = json.loads(out[out.index("["):]) if ok else []
        except ValueError:
            found = []
        if not ok:
            ui.fail("The list of charts (artifacthub.io) doesn't answer", out)
            return
        rows = [(c["url"].rstrip("/").split("/")[-1], c["repository"]["url"], c.get("version", ""), (c.get("description") or "").replace("\n", " ")[:60]) for c in found if c.get("repository", {}).get("url")][:60]
        rows.sort(key=lambda r: r[0] != what.lower())
        pair = w.pick("From where", list(zip([f"{r[0]} {r[1]}" for r in rows], lines_of([(r[0], r[1], r[2], r[3]) for r in rows]))), hint="Anybody can offer charts. Take one from somebody you trust.", empty=f"Nobody offers a chart for {what}.")
        name, repo = pair.split(" ", 1)
        source = f"{repo.rstrip('/')}/{name}" if repo.startswith("oci://") else name
    guess = re.sub(r"[^a-z0-9-]+", "-", re.sub(r"(-\d[\w.+-]*)?\.tgz$|:[\w.-]+$", "", (name or source).rstrip("/").split("/")[-1].lower())).strip("-")[:40]
    space = pick_space(ui, w)
    taken = [c["name"] for c in charts(ui, h) if c["namespace"] == space]
    called_ = w.ask("Name", "Name for it here:", guess if guess not in taken else "", check=lambda t: kube.is_app(t) or (f"There is a {t} already." if t in taken else None))
    text = w.ask("Settings", "Settings that differ from the usual ones, like replicaCount=2 service.type=LoadBalancer. Or the path of a file. Nothing takes the usual ones.", optional=True, check=fits)
    from_ = f" --repo {q(repo)}" if repo and not repo.startswith("oci://") else ""
    book = {**known(ui), f"{space}/{called_}": {"chart": source, "repo": repo if from_ else ""}}
    plan = [values_step(ui, h, f"install {called_} {q(source)}{from_} -n {space} --wait --timeout 8m", text, f"uninstall {called_} -n {space} --ignore-not-found", timeout=520, explain=chart_trouble), Put(CHARTS, json.dumps(book, indent=1) + "\n", "600")]
    # a chart that doesn't get ready stays behind as "failed": it goes away again, like every step that didn't work
    plan[0] = Run(f"{{ {plan[0].shell}; }} || {{ {h[0]} uninstall {called_} -n {space} --ignore-not-found >/dev/null 2>&1; exit 1; }}", undo=plan[0].undo, data=plan[0].data, show=plan[0].show, root=h[1], timeout=560, explain=chart_trouble)
    if carry_out(ui, f"Install {called_} in Kubernetes?", plan, f"{called_} is installed", [f"From {repo or source}", "j++ waits until it runs. That can take some minutes."]):
        ok, notes = look(ui, "sh", "-c", f"{h[0]} get notes {called_} -n {space}", root=h[1])
        if ok and notes.strip():
            ui.page(f"{called_} is installed. Its makers say", re.sub(r"^NOTES:\n", "", notes.strip()))


@action("kube.chartup")
@guided("New version or settings of a ready-made app", "Which one", "Where it comes from", "Settings")
def chartup(ui, w, target=None, **said):
    h = helm(ui)
    if not h:
        return
    c = pick_chart(ui, w, h, said.get("name") or target)
    book = known(ui)
    source = book.get(f"{c['namespace']}/{c['name']}") or {}
    if not source:
        where = w.ask("Where it comes from", f"{c['name']} wasn't installed with j++. What is the address of its chart? Like oci://... or https://.../name.tgz, or its folder here.", check=lambda t: None if re.match(r"(oci|https?)://", t) or os.path.exists(t) else "An address or a folder, please.")
        source = {"chart": where, "repo": ""}
    text = w.ask("Settings", "Settings to change, like replicaCount=3, or the path of a file. Nothing keeps them as they are.", optional=True, check=fits)
    line = f"upgrade {c['name']} {q(source['chart'])}{' --repo ' + q(source['repo']) if source['repo'] else ''} -n {c['namespace']} --reset-then-reuse-values --wait --timeout 8m"
    plan = [values_step(ui, h, line, text, f"rollback {c['name']} {c['revision']} -n {c['namespace']} --wait", timeout=520, explain=chart_trouble)]
    plan[0] = Run(f"{{ {plan[0].shell}; }} || {{ {h[0]} rollback {c['name']} {c['revision']} -n {c['namespace']} >/dev/null 2>&1; exit 1; }}", undo=plan[0].undo, data=plan[0].data, show=plan[0].show, root=h[1], timeout=560, explain=chart_trouble)
    carry_out(ui, f"Update {title({**c, 'space': c['namespace']})}?", [*plan, Put(CHARTS, json.dumps({**book, f"{c['namespace']}/{c['name']}": source}, indent=1) + "\n", "600")], f"{c['name']} is up to date", [f"It is {c['chart']} now. The newest one from {source['repo'] or source['chart']} is used.", "Your own settings stay."])


@action("kube.chartback")
@guided("Go back to an older state of a ready-made app", "Which one", "To when")
def chartback(ui, w, target=None, **said):
    h = helm(ui)
    if not h:
        return
    c = pick_chart(ui, w, h, said.get("name") or target)
    ok, out = look(ui, "sh", "-c", f"{h[0]} history {c['name']} -n {c['namespace']} -o json", root=h[1])
    try:
        rows = [r for r in json.loads(out[out.index("["):]) if str(r["revision"]) != str(c["revision"])][::-1]
    except ValueError:
        return kube.fail(ui, out)
    n = w.pick("To when", list(zip([str(r["revision"]) for r in rows], lines_of([(r["updated"][:16].replace("T", " "), r["chart"], r["status"], r.get("description", "")[:50]) for r in rows]))), empty=f"{c['name']} has no older state.")
    carry_out(ui, f"Go back with {c['name']}?", [Run(f"{h[0]} rollback {c['name']} {n} -n {c['namespace']} --wait --timeout 5m", undo=f"{h[0]} rollback {c['name']} {c['revision']} -n {c['namespace']} --wait", root=h[1], timeout=330, explain=chart_trouble)], f"{c['name']} is as it was then")


@action("kube.unchart")
@guided("Remove a ready-made app from Kubernetes", "Which one")
def unchart(ui, w, target=None, **said):
    h = helm(ui)
    if not h:
        return
    c = pick_chart(ui, w, h, said.get("name") or target)
    book = {k: v for k, v in known(ui).items() if k != f"{c['namespace']}/{c['name']}"}
    kept = [d["name"] for d in disks(ui) if d["space"] == c["namespace"] and (d["name"].endswith(c["name"]) or f"-{c['name']}-" in d["name"] or d["name"].startswith(c["name"] + "-"))]
    carry_out(ui, f"Remove {c['name']} from Kubernetes?", [Run(f"{h[0]} uninstall {c['name']} -n {c['namespace']} --wait --timeout 3m", root=h[1], timeout=200), Put(CHARTS, json.dumps(book, indent=1) + "\n", "600")], f"{c['name']} is gone",
              ["Its settings are deleted for good."] + ([f"Storage that may stay behind: {', '.join(kept)}. To delete it, type: delete storage of kubernetes"] if kept else []), level=2, undoable=False)


# ---------- a copy of everything ----------

SAVE = r"""umask 077; d={home}; t=$(mktemp -d {home}/.new.XXXXXX); trap 'rm -r "$t"' EXIT
mkdir -p "$t/server"; hostname > "$t/server-name"; {bin} --version | head -n 1 > "$t/version"
if [ -d {state}/server/db/etcd/member ]; then {bin} etcd-snapshot save --etcd-snapshot-dir "$t" --name etcd >/dev/null
else python3 - "$t/state.db" <<'X'
import sqlite3, sys
a, b = sqlite3.connect("file:{state}/server/db/state.db?mode=ro", uri=True, timeout=30), sqlite3.connect(sys.argv[1])
a.backup(b)
assert b.execute("pragma integrity_check").fetchone()[0] == "ok"
b.close()
X
fi
cp -a {state}/server/token {state}/server/tls {state}/server/cred "$t/server/"; cp -a /etc/rancher/k3s "$t/config"
if [ -d {state}/storage ]; then tar -C {state} -cf "$t/storage.tar" --warning=no-file-changed storage || [ $? = 1 ]; fi
f="$d/kubernetes-$(date +%Y-%m-%d_%H%M%S).tar.gz"; tar -C "$t" -czf "$f.part" . && mv "$f.part" "$f"
ls -t "$d"/kubernetes-*.tar.gz | tail -n +{keep} | xargs -r rm -f
echo "$f"
"""
BACK = r"""set -e; f={file}; t=$(mktemp -d {home}/.old.XXXXXX); trap 'rm -r "$t"' EXIT; tar -C "$t" -xzf "$f"
[ -f "$t/state.db" ] || {{ echo "This copy is of an etcd. j++ can't bring that one back."; exit 1; }}
systemctl stop k3s
for p in $(ps -e -o pid= -o args= | grep -E '^ *[0-9]+ {state}/data/[^/]+/bin/containerd-shim' | awk '{{print $1}}'); do pkill -9 -P $p || true; kill -9 $p || true; done
for m in $(awk '{{print $2}}' /proc/self/mounts | grep -E '^(/run/k3s|/var/lib/kubelet|/run/netns/cni-)' | sort -r); do umount -l "$m" || true; done
mkdir -p {state}/server/db; rm -rf {state}/server/db/state.db* {state}/server/tls {state}/server/cred {state}/server/token {state}/storage
cp "$t/state.db" {state}/server/db/state.db; cp -a "$t"/server/* {state}/server/; cp -a "$t/config/." /etc/rancher/k3s/
if [ -f "$t/storage.tar" ]; then tar -C {state} -xf "$t/storage.tar"; fi
sync; systemctl start k3s
"""


def only_here(ui):
    if not os.path.exists(f"{kube.UNITS}/k3s.service"):
        ui.say("That works on the server where Kubernetes was installed with j++.", bad=True)
        raise Stop


def saved(ui):
    """[(path, size, when)], newest first."""
    ok, out = look(ui, "find", COPIES, "-maxdepth", "1", "-name", "*.tar.gz", "-printf", r"%p\t%s\t%TY-%Tm-%Td %TH:%TM\n", root=True)
    return sorted((tuple(ln.split("\t")) for ln in out.splitlines() if ln.count("\t") == 2), key=lambda r: r[0], reverse=True) if ok else []


@action("kube.save")
@guided("Copy the whole Kubernetes", "When", "How many", "How often", "Time")
def save(ui, w, target=None, **said):
    only_here(ui)
    often = w.pick("When", [("now", "Once, now"), ("timer", "Again and again, by itself")], given="timer" if re.search(r"\bevery\b|daily|nightly|weekly", getattr(ui, "typed", "").lower()) else None)
    keep = w.ask("How many", "How many copies stay? Older ones are deleted.", "14", check=is_number(1, 1000)) if often == "timer" else "1000"
    script = SAVE.format(home=COPIES, state=STATE, bin=BIN, keep=int(keep) + 1)
    notes = [f"It holds every app, setting and secret, the keys of Kubernetes and the data of the apps. It goes to {COPIES}.", "Only an admin can read it.", "Apps go on while it is made. Of a database, make an own copy too."]
    if often == "now":
        if carry_out(ui, "Copy the whole Kubernetes?", [Run(f"install -d -m 700 {COPIES}"), Run(["bash", "-e", "-o", "pipefail", "-c", script], show=f"copy {STATE} and /etc/rancher/k3s to {COPIES}", timeout=3600)], "Kubernetes is copied", notes, undoable=False):
            ui.say(f"The copy is {ui.last_output.strip().splitlines()[-1]}. Keep one on another computer too.")
        return
    from .dbsafe import by_itself
    when = jobs.ask_when(w)
    by_itself(ui, "kubernetes-copy", f"Copy the whole Kubernetes {when.words}?", f"install -d -m 700 {COPIES}\n{script}", when, f"Kubernetes is copied {when.words}", notes)


@action("kube.load")
@guided("Put a copy of Kubernetes back", "Which copy")
def load(ui, w, target=None, **said):
    only_here(ui)
    rows = saved(ui)
    path = w.pick("Which copy", list(zip([r[0] for r in rows], lines_of([(r[2], system.gigabytes(int(r[1])), os.path.basename(r[0])) for r in rows]))), given=target, empty=f"There is no copy in {COPIES}. Type: back up kubernetes. A copy from another computer goes into that folder.")
    ok, out = look(ui, "tar", "-xzOf", path, "./server-name", "./version", root=True, timeout=120)
    name = out.splitlines()[0] if ok and out.strip() else ""
    if not name:
        ui.say("This file isn't a copy of Kubernetes from j++.", bad=True)
        return
    if name != os.uname().nodename:
        ui.say(f"This copy is of a server called {name}, and Kubernetes knows its data by that name. First type: change the server name, and take {name}.", bad=True)
        return
    plan = [Run(f"install -d -m 700 {COPIES}"), Run(["bash", "-e", "-o", "pipefail", "-c", SAVE.format(home=COPIES, state=STATE, bin=BIN, keep=1001)], show=f"copy everything as it is now to {COPIES}", timeout=3600),
            Run(["bash", "-c", BACK.format(home=COPIES, state=STATE, file=q(path))], show=f"systemctl stop k3s; put {os.path.basename(path)} back into {STATE}; systemctl start k3s", timeout=3600),
            Run(kube.wait_for(f"{BIN} kubectl get nodes 2>/dev/null | grep -q ' Ready'", 180, "It didn't get ready."), show=f"{BIN} kubectl get nodes   (until it is ready)", timeout=200)]
    carry_out(ui, "Put this copy of Kubernetes back?", plan, "Kubernetes is as it was then. Its apps start now", [f"All apps, settings and data are replaced by those of {next(r[2] for r in rows if r[0] == path)}.", "What is there now is copied first, so you can go back to it the same way.", "All apps stop for a few minutes."], level=2, undoable=False)
