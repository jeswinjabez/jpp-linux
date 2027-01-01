"""The jobs that j++ 1.0 added (kubemore.py, cicd.py, own.py and others), in the same way as in spec_daily.py."""
from .spec_base import job

# {screen: [jobs]}: they stand under "More" there.
MORE = {
    "Kubernetes": [
        job("kube.open", "Name or port of an app", "How it is reached", 1, "give an app in kubernetes a domain", "domain for an app in kubernetes", "change how an app in kubernetes is reached", "name or port of an app in kubernetes", "expose a deployment", "ingress for an app in kubernetes", "create a kubernetes ingress", "create an ingress for my domain", "make an ingress", "make a kubernetes service"),
        job("kube.port", "Open a port to an app", "From this server", 1, "open a port to an app in kubernetes", "open a port to a pod", "port to a pod", "port forward to a pod", "forward a port to a pod", "way to an app in kubernetes", "forward port {port} to a pod"),
        job("kube.ways", "Close a port to an app", "", 1, "close a port to a pod", "close the way to an app in kubernetes", "stop the port forward to a pod", "close a port to an app in kubernetes"),
        job("kube.auto", "Copies that follow the work", "More when it is busy", 1, "scale the app automatically when it is busy", "scale an app automatically", "scale an app in kubernetes automatically", "autoscale", "autoscaling", "autoscale a deployment", "automatic scaling", "more copies when an app is busy", "horizontal pod autoscaler", "copies that follow the work"),
        job("kube.settings", "Settings and secrets", "What apps in it use", 0, "show kubernetes secrets", "show the config maps", "kubernetes secrets", "configmaps", "config maps", "list kubernetes secrets", "settings and secrets in kubernetes", "show kubernetes settings"),
        job("kube.setting", "Make or change a secret", "Or settings", 1, "keep a secret in kubernetes", "make a secret in kubernetes", "create a kubernetes secret", "add a secret to kubernetes", "create a configmap", "make a config map", "change a kubernetes secret", "change a configmap", "add settings to kubernetes"),
        job("kube.give", "Give a secret to an app", "Or settings", 1, "give a secret to an app in kubernetes", "give a setting to an app in kubernetes", "use a secret in a deployment", "use a configmap in a deployment", "mount a secret in a pod"),
        job("kube.value", "What is in a secret", "Or in settings", 0, "show the value of a kubernetes secret", "what is in a kubernetes secret", "read a kubernetes secret", "decode a kubernetes secret", "what is in a configmap"),
        job("kube.unsetting", "Remove a secret", "Or settings", 1, "remove a kubernetes secret", "delete a kubernetes secret", "delete a configmap", "remove a config map"),
        job("kube.crons", "Jobs at fixed times in it", "", 0, "show kubernetes cron jobs", "kubernetes cronjobs", "list the cron jobs of kubernetes", "jobs at fixed times in kubernetes"),
        job("kube.cron", "Add a job at fixed times", "Image \u00b7 Command \u00b7 Time", 1, "add a job at fixed times in kubernetes", "add a cron job in kubernetes", "create a kubernetes cronjob", "run a job in kubernetes every night", "make a cron job in kubernetes", "schedule a job in kubernetes"),
        job("kube.cronnow", "Run such a job now", "", 1, "run a kubernetes job now", "run a cron job of kubernetes now", "start a kubernetes cronjob now"),
        job("kube.cronlog", "Log of such a job", "", 0, "log of a kubernetes job", "logs of a kubernetes cronjob", "why did my kubernetes job fail"),
        job("kube.cronpause", "Pause such a job", "Or go on", 1, "pause a kubernetes cronjob", "pause a job of kubernetes", "suspend a kubernetes cronjob"),
        job("kube.uncron", "Remove such a job", "", 2, "remove a kubernetes cronjob", "delete a cron job of kubernetes", "remove a job of kubernetes"),
        job("kube.disks", "Storage of apps in it", "", 0, "show kubernetes volumes", "persistent volumes", "persistent volume claims", "storage of kubernetes", "storage of apps in kubernetes", "show the pvcs"),
        job("kube.disk", "Keep a folder of an app", "Storage that stays", 1, "add storage to an app in kubernetes", "add a volume to a deployment", "persistent volume for an app in kubernetes", "keep the data of an app in kubernetes", "create a persistent volume claim"),
        job("kube.undisk", "Delete storage in it", "", 2, "delete storage of kubernetes", "delete a persistent volume", "delete a persistent volume claim", "delete a kubernetes volume"),
        job("kube.spaces", "Namespaces", "Areas for teams or projects", 0, "show the namespaces", "kubernetes namespaces", "list namespaces", "show kubernetes namespaces"),
        job("kube.space", "Make a namespace", "", 1, "create a namespace", "make a namespace", "create a kubernetes namespace", "make the namespace {name}", "create namespace {name}", "add a namespace"),
        job("kube.unspace", "Remove a namespace", "", 2, "delete a namespace", "remove a namespace", "delete a kubernetes namespace", "delete namespace {name}"),
        job("kube.charts", "Ready-made apps (Helm)", "", 0, "show helm charts", "list helm releases", "helm releases", "installed helm charts", "ready made apps in kubernetes"),
        job("kube.chart", "Install a Helm chart", "", 1, "install a helm chart", "helm chart", "helm install", "install {name} with helm", "install a chart in kubernetes", "add a ready made app to kubernetes"),
        job("kube.chartup", "New version of a Helm chart", "Or other settings", 1, "update a helm chart", "upgrade a helm release", "change the settings of a helm chart", "helm upgrade"),
        job("kube.chartback", "Go back with a Helm chart", "", 1, "roll back a helm release", "roll back a helm chart", "helm rollback", "go back to the old version of a helm chart"),
        job("kube.unchart", "Remove a Helm chart", "", 2, "remove a helm chart", "uninstall a helm release", "delete a helm release", "helm uninstall"),
        job("kube.save", "Copy the whole Kubernetes", "Apps, settings, data", 1, "back up kubernetes", "back up the kubernetes cluster", "back up my kubernetes cluster", "kubernetes backup", "back up kubernetes every night", "back up the whole cluster", "etcd backup"),
        job("kube.load", "Put a copy of Kubernetes back", "", 2, "restore kubernetes", "restore the kubernetes cluster", "put a copy of kubernetes back", "restore a kubernetes backup"),
    ],
    "Images": [
        job("images.many", "For several kinds of processors", "PC and ARM", 1, "build an image for several processors", "build a multi-arch image", "multi arch image", "multi platform image", "build a multi platform image", "docker buildx", "image for arm and amd64", "build an image for arm", "build an image for arm and intel", "build {path} for arm and intel"),
    ],
    "Many servers": [
        job("play.run", "Run a playbook of Ansible", "On your servers", 1, "run an ansible playbook", "run a playbook", "run the playbook {path}", "ansible playbook", "run ansible", "ansible", "try a playbook without changing anything", "test an ansible playbook"),
        job("terra.run", "Carry out a plan of Terraform", "Servers from a file", 1, "run terraform", "install terraform", "terraform apply", "terraform plan", "terraform", "apply a terraform plan", "run terraform in {path}", "make servers with terraform", "carry out a terraform plan", "what would terraform change"),
        job("terra.away", "Take down what Terraform made", "", 2, "terraform destroy", "take down what terraform made", "remove what terraform made", "delete the servers of terraform"),
        job("dc.setup", "A domain controller", "One login for all Windows computers", 1, "set up a domain controller", "make this server a domain controller", "domain controller", "active directory domain controller", "create a windows domain", "make a windows domain", "set up active directory", "active directory server", "own active directory", "samba domain controller"),
        job("dc.status", "The Windows domain", "Computers in it", 0, "show the windows domain", "show the domain controller", "is the domain controller working", "computers in the windows domain", "which computers are in the domain", "check the windows domain"),
        job("dc.people", "People in the Windows domain", "", 0, "show the people in the windows domain", "people in the windows domain", "users in active directory", "list active directory users", "list the users of the domain controller"),
        job("dc.person", "Add a person to the Windows domain", "", 1, "add a person to the windows domain", "add {person} to the windows domain", "add a user to active directory", "create an active directory user", "new person in the windows domain"),
        job("dc.password", "New password in the Windows domain", "", 1, "change a password in the windows domain", "reset an active directory password", "new password for {person} in the windows domain", "unlock a person in the windows domain", "reset a password in active directory"),
        job("dc.pause", "Turn a person of the domain off or on", "", 1, "turn off a person in the windows domain", "turn on a person in the windows domain", "disable an active directory user", "enable an active directory user", "block {person} in the windows domain"),
        job("dc.unperson", "Delete a person of the domain", "", 2, "delete a person from the windows domain", "delete {person} from the windows domain", "delete an active directory user", "remove a user from active directory"),
        job("dc.groups", "Groups in the Windows domain", "", 0, "show the groups in the windows domain", "groups in the windows domain", "active directory groups", "list active directory groups"),
        job("dc.group", "Add somebody to a group of the domain", "Or make a group", 1, "add somebody to a group in the windows domain", "make a group in the windows domain", "make an active directory group", "add a user to an active directory group", "take somebody out of a group in the windows domain"),
        job("dc.remove", "Remove the domain controller", "", 2, "remove the domain controller", "delete the windows domain", "remove the windows domain", "stop being a domain controller"),
    ],
    "Scheduled jobs": [
        job("runner.list", "Runners for GitHub and GitLab", "They do the jobs of your projects", 0, "show the runners", "list runners", "github runners", "gitlab runners", "ci runners", "are my runners online"),
        job("runner.add", "Add a runner", "For GitHub or GitLab", 1, "add a github runner", "add a gitlab runner", "set up a github actions runner", "set up a self hosted runner", "self hosted runner", "add a runner", "install a gitlab runner", "install a github runner", "run my github actions here", "add a ci runner"),
        job("runner.remove", "Remove a runner", "", 2, "remove a runner", "delete a github runner", "remove a gitlab runner", "remove the runner {name}"),
    ],
    "Domains": [
        job("cloud.names", "Names at Cloudflare", "DNS records of your domain", 0, "show my dns records at cloudflare", "cloudflare dns records", "names at cloudflare", "cloudflare", "show the cloudflare records", "records at cloudflare"),
        job("cloud.name", "Set a name at Cloudflare", "", 1, "add a dns record at cloudflare", "add a name at cloudflare", "set a name at cloudflare", "add a record at cloudflare", "change a dns record at cloudflare", "point {domain} at this server with cloudflare", "create a cloudflare record"),
        job("cloud.unname", "Remove a name at Cloudflare", "", 2, "remove a dns record at cloudflare", "delete a cloudflare record", "delete a dns record at cloudflare", "remove a name at cloudflare"),
    ],
    "Graphs": [
        job("rule.list", "My own alert rules", "", 0, "show my alert rules", "list prometheus rules", "my own alert rules", "prometheus alert rules", "show the prometheus rules"),
        job("rule.add", "Add an alert rule", "For any number that is measured", 1, "add a prometheus rule", "add an alert rule", "add a prometheus alert rule", "make an alert rule", "write an alert rule", "create a prometheus alert", "own rule for alerts", "alert me when a number gets too high"),
        job("rule.remove", "Remove an alert rule", "", 1, "remove a prometheus rule", "delete an alert rule", "remove an alert rule", "delete a prometheus alert rule"),
    ],
    "RAID and volumes": [
        job("lvm.shrink", "Make a volume smaller", "And its files fit into it", 2, "make a volume smaller", "shrink a volume", "shrink a logical volume", "shrink the volume {name}", "reduce a logical volume", "lvreduce", "make {name} smaller", "make a logical volume smaller"),
    ],
    "Wi-Fi": [
        job("wifi.share", "A Wi-Fi network of this server", "For phones and laptops", 1, "make a wifi hotspot", "wifi hotspot", "create a hotspot", "make a hotspot", "turn this server into an access point", "wifi access point", "wireless access point", "share the internet over wifi", "make a wifi network"),
        job("wifi.guests", "Who is in this Wi-Fi network", "", 0, "who is in my wifi hotspot", "who is connected to my hotspot", "devices in my hotspot", "show the hotspot", "hotspot status", "password of my hotspot"),
        job("wifi.unshare", "Turn the Wi-Fi network off", "", 1, "turn off the hotspot", "stop the hotspot", "stop the wifi hotspot", "remove the hotspot", "turn off the access point"),
    ],
    "Server basics": [
        job("firmware.show", "Firmware of the hardware", "BIOS, disks, processor", 0, "show the firmware", "bios version", "which bios version is this", "firmware versions", "is there new firmware", "show the bios", "firmware of my disks"),
        job("firmware.update", "Install new firmware", "From the makers of the hardware", 2, "update the firmware", "update the bios", "install new firmware", "firmware update", "bios update", "flash the bios", "upgrade the firmware"),
        job("firmware.cpu", "Fixes for the processor", "Microcode", 1, "update the microcode", "microcode", "install the cpu microcode", "fixes for the processor", "intel microcode", "amd microcode"),
        job("firmware.setup", "Restart into the BIOS settings", "", 2, "restart into the bios", "restart into the bios settings", "open the bios settings", "reboot into the bios", "enter the bios", "uefi settings", "reboot into uefi"),
        job("desk.setup", "A desktop from another computer", "With Remote Desktop", 1, "set up a remote desktop", "remote desktop", "install a desktop", "xrdp", "install xrdp", "graphical desktop", "desktop environment", "install xfce", "install a graphical desktop", "rdp", "connect with remote desktop to this server", "i want a desktop on this server"),
        job("desk.status", "The remote desktop", "Who is on it", 0, "show the remote desktop", "who is on the remote desktop", "open desktops", "is the remote desktop on"),
        job("desk.people", "Who may use the remote desktop", "", 1, "who may use the remote desktop", "let {person} use the remote desktop", "give somebody the remote desktop", "take the remote desktop away from {person}", "allow remote desktop for a person"),
        job("desk.end", "End the desktop of somebody", "", 1, "end the desktop of {person}", "end the desktop of somebody", "close a remote desktop", "end a remote desktop session", "log somebody out of the remote desktop"),
        job("desk.remove", "Remove the remote desktop", "", 2, "remove the remote desktop", "remove xrdp", "uninstall the remote desktop", "remove the desktop"),
    ],
    "Updates and sources": [
        job("own.update", "Update j++", "To the newest version", 1, "update j++", "update jpp", "upgrade j++", "is there a new version of j++", "new version of j++", "get the newest j++", "install the newest j++"),
        job("own.version", "Version of j++", "", 0, "which version of j++ is this", "version of j++", "j++ version", "about j++", "how old is this j++"),
        job("own.news", "What is new in j++", "", 0, "what is new in j++", "what's new in j++", "news of j++", "changes in j++", "changelog of j++", "release notes of j++", "what can the new j++ do"),
        job("own.send", "j++ settings to another server", "Favorites, list of servers", 1, "copy my j++ settings to another server", "send my j++ settings to {server}", "same j++ settings on another server", "copy the settings of j++", "use my j++ settings on another server", "send my settings to another server"),
        job("own.save", "Save the settings of j++", "To a file", 1, "save the settings of j++", "export my j++ settings", "save my j++ settings to a file", "export settings", "back up the settings of j++"),
        job("own.load", "Use settings of j++ from a file", "", 1, "use settings of j++ from a file", "import my j++ settings", "import settings", "load the settings of j++", "bring back the settings of j++", "use the j++ settings in {path}"),
        job("own.manual", "The manual of j++", "", 0, "read the manual", "manual of j++", "the manual", "how does j++ work", "open the manual", "documentation of j++"),
        job("own.bug", "Tell the makers about a problem", "Nothing is sent by itself", 0, "report a bug", "report a problem with j++", "j++ has a bug", "j++ doesn't work right", "tell the makers about a problem", "contact the makers of j++", "i found a bug in j++", "send feedback about j++"),
        job("own.remove", "Remove j++", "What it set up goes on", 2, "remove j++", "uninstall j++", "delete j++", "remove jpp", "uninstall jpp", "get rid of j++"),
    ],
}
ON = {}
# More ways to say what was there already.
SAYINGS = {
    "history.show": ["show what j++ did today", "what did j++ do today", "what did j++ change"],
    "images.clean": ["docker prune", "docker image prune"],
}
# Ways to say it that belong to one of the new jobs now: {job: [ways that go away there]}.
MOVED = {"kube.run": ["create an ingress for my domain", "make an ingress"]}
