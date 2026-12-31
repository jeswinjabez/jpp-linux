"""More screens for Containers, Networking, Security, Upkeep and Monitoring. spec.py puts them in their areas."""
from .spec_base import job, sub

APPS = [
    sub("Ready-made apps", "Pick one from a list \u00b7 With its data", [
        job("shop.new", "Start a ready-made app", "Vaultwarden, Jellyfin, Gitea...", 1, "start a ready-made app", "install a ready-made app", "list of ready-made apps", "which apps can i install", "install vaultwarden", "install jellyfin",
            "install gitea", "install home assistant", "install uptime kuma", "install immich", "install n8n", "install portainer", "install dozzle", "install navidrome", "install audiobookshelf", "install photoprism", "install adguard home", "install nginx proxy manager", "install freshrss", "install syncthing", "install mealie", "install memos", "install vikunja", "install actual", "install stirling pdf", "install it tools", "install excalidraw", "install changedetection", "install homepage", "install paperless", "install minecraft", "app store"),
        job("shop.list", "Ready-made apps that are here", "And their addresses", 0, "show my ready-made apps", "which ready-made apps are here"),
        job("apps.update", "Update an app", ""),
        job("apps.remove", "Remove an app", ""),
    ]),
    sub("Settings of an app", "Ports \u00b7 Folders \u00b7 Limits \u00b7 Health", [
        job("apps.change", "Change an app", "Its ports, folders or settings", 1, "change the ports of an app", "change the port of {app}", "change the settings of {app}", "add a folder to {app}", "add a port to an app", "change an environment variable of {app}", "add a folder to an app"),
        job("apps.limit", "Limit memory and processor", "", 1, "limit the memory of an app", "limit the memory of app {app}", "limit the processor of app {app}", "give {app} more memory", "memory limit for an app", "give an app more memory", "limit how much an app may use"),
        job("apps.healthy", "Are my apps healthy?", "", 0, "are my apps healthy", "health of my apps", "show health checks of apps"),
        job("apps.health", "Health check for an app", "Restart it when it hangs", 1, "health check for an app", "health check for {app}", "restart {app} when it hangs", "restart an app when it hangs", "health check"),
        job("apps.auto", "Update apps by themselves", "Back to the old one if it fails", 1, "update apps by themselves", "automatic updates for apps", "update {app} by itself", "update my containers automatically", "watchtower", "update apps every night", "update my apps automatically", "update containers every night"),
        job("apps.autolog", "What was updated by itself", "", 0, "which apps were updated by themselves", "log of automatic app updates"),
    ]),
    sub("Registry and scan", "Private images \u00b7 Security holes", [
        job("images.scan", "Look for security holes", "In the image of an app", 1, "scan an image for security holes", "scan {image} for security holes", "is image {image} safe", "are my images safe", "scan my apps for security holes", "scan image for vulnerabilities", "trivy"),
        job("registry.login", "Log in to a registry", "For private images", 1, "log in to a registry", "log in to docker hub", "log in to a private registry", "log in to the github registry"),
        job("registry.logout", "Log out of a registry", "", 1, "log out of a registry", "log out of docker hub"),
        job("registry.list", "My registries", "Own, and logged in", 0, "show my registries", "which registries am i logged in to"),
        job("registry.setup", "Run your own registry", "Your images stay with you", 1, "run my own registry", "set up a registry", "install a docker registry", "own docker registry"),
        job("registry.images", "What is in it", "", 0, "images in the registry", "show the images in my registry"),
        job("registry.push", "Send an image to it", "", 1, "send an image to the registry", "push an image", "push {image} to the registry"),
        job("registry.drop", "Delete an image from it", "", 2, "delete an image from the registry"),
    ], [
        job("registry.person", "Who may use it", "", 1, "who may use the registry", "give somebody access to the registry", "add a person to the registry"),
        job("registry.remove", "Remove your registry", "", 2, "remove my registry", "uninstall the docker registry"),
    ]),
]

NET = [
    sub("Wi-Fi", "Networks \u00b7 Connect \u00b7 On or off", [
        job("wifi.list", "Networks in the air", "And how strong they are", 0, "show wi-fi networks", "which wi-fi is there", "is wi-fi connected", "wi-fi", "which wireless networks are there"),
        job("wifi.connect", "Connect", "", 1, "connect to wi-fi", "connect to the wi-fi", "join a wi-fi network", "change the wi-fi password here", "wi-fi password", "join the wi-fi", "connect this server to the wireless network"),
        job("wifi.forget", "Forget a network", "", 1, "forget a wi-fi network", "disconnect from wi-fi"),
        job("wifi.power", "Turn it on or off", "", 1, "turn off wi-fi", "turn on wi-fi"),
    ]),
    sub("Cards and routes", "Second address \u00b7 VLAN \u00b7 Bond \u00b7 Bridge", [
        job("net.extras", "What was added", "", 0, "show extra networks", "show my vlans", "show my routes", "which vlans are there"),
        job("net.address", "Another address for a card", "IPv4 or IPv6", 1, "add a second ip address", "add another address to a card", "add an ipv6 address", "add address {ip} to a card", "second address for a card", "ipv6 next to ipv4"),
        job("net.addroute", "A route of your own", "The way to another network", 1, "add a static route", "add a route", "add a route to {ip}"),
        job("net.vlan", "Add a VLAN", "Several networks, one cable", 1, "add a vlan", "make a vlan", "vlan on a network card"),
        job("net.bond", "Join two cards", "If one breaks, the other goes on", 1, "join two network cards", "make a bond", "bond two network cards"),
        job("net.bridge", "Make a bridge", "For virtual machines", 1, "make a network bridge", "make a bridge for virtual machines"),
        job("net.dropextra", "Remove one of these", "", 1, "remove a vlan", "remove a static route", "remove a second address", "remove a network bridge"),
    ]),
    sub("Traffic", "Who uses it \u00b7 Speed \u00b7 Limit \u00b7 Capture", [
        job("net.programs", "Which program uses it", "Right now", 0, "which program uses the network", "traffic per program", "what is using my internet", "which app uses my bandwidth", "how much traffic does each program use", "who is using all the bandwidth", "which program uses the internet"),
        job("net.between", "Speed between two servers", "", 0, "speed between two servers", "test the speed to {server}", "how fast is the network to {server}", "iperf to {server}", "iperf", "measure the speed to another server", "how fast is the network between my servers", "speed to another server"),
        job("net.limit", "Limit the speed of a card", "", 1, "limit the network speed", "limit the bandwidth", "limit the upload speed", "remove the speed limit of the network", "limit the bandwidth to 10 mbit", "limit the internet speed", "slow down the network"),
        job("cap.start", "Capture traffic", "To look at in Wireshark", 1, "capture network traffic", "record network traffic", "capture packets", "capture traffic on port {port}", "capture traffic with tcpdump", "tcpdump", "see the packets on port {port}", "watch the packets"),
        job("cap.list", "What was captured", "", 0, "show captured traffic", "look at a capture"),
        job("cap.remove", "Delete captures", "", 1, "delete captures", "delete captured traffic"),
    ]),
]
NET_MORE = [
    job("wake.up", "Wake a computer", "Over the network", 0, "wake a computer", "wake up {name}", "wake on lan", "turn on my computer over the network", "turn on another computer over the network"),
    job("wake.list", "Computers I can wake", "", 0, "which computers can i wake", "show computers to wake"),
    job("wake.forget", "Forget one of them", "", 0, "forget a computer to wake"),
    job("wake.this", "Let others wake this server", "", 1, "let others wake this server", "turn on wake on lan here"),
    job("proxy.use", "Go out through a web proxy", "For apt and programs", 1, "use a web proxy", "go out through a proxy", "set the proxy of my company", "proxy for apt", "use a proxy for the internet", "this server needs a proxy"),
    job("proxy.off", "No longer use the proxy", "", 1, "no longer use a proxy", "stop using the web proxy"),
]
DNS_MORE = [
    job("dyndns.setup", "A name for a changing address", "Dynamic DNS", 1, "set up dynamic dns", "a name for a changing address", "set up duckdns", "dynamic dns", "keep my domain at my home address", "dyndns", "my address at home changes"),
    job("dyndns.list", "Names that follow this server", "", 0, "show dynamic dns", "does my dynamic dns work"),
    job("dyndns.now", "Send the address now", "", 0, "send my address to dynamic dns now", "update dynamic dns now"),
    job("dyndns.remove", "Stop following with a name", "", 1, "stop dynamic dns", "remove dynamic dns"),
]

FIREWALL_MORE = [
    job("fwland.block", "Block whole countries", "Or let only some in", 1, "block a country", "block countries", "only allow some countries", "only allow visitors from my country", "geo block", "block {country}", "block people from {country}", "only let people from {country} in", "only allow {country}", "block visitors from {country}", "only allow visitors from {country}"),
    job("fwland.show", "Which countries are blocked", "", 0, "which countries are blocked", "show blocked countries"),
    job("fwland.free", "Let a country in again", "", 1, "let a country in again", "unblock a country", "unblock {country}", "let {country} in again"),
    job("fwland.update", "Fresh lists of countries", "", 0, "update the lists of countries"),
    job("fwout.show", "What may go out", "", 0, "what may go out", "show outgoing firewall rules"),
    job("fwout.mode", "Only let out what is needed", "Or everything again", 1, "what may this server send out", "block outgoing traffic", "only let out what is needed", "let everything out again", "firewall for outgoing traffic", "only allow outgoing web traffic", "only let web traffic out"),
    job("fwout.rule", "Block or allow something going out", "", 1, "block something going out", "let something out", "block outgoing port {port}", "allow outgoing port {port}", "block outgoing connections to {ip}"),
    job("fwout.remove", "Remove a rule for going out", "", 1, "remove an outgoing rule", "delete an outgoing firewall rule"),
]
SAFETY = [
    sub("Encrypted disks", "Encrypt \u00b7 Open \u00b7 Lock \u00b7 Password", [
        job("crypt.list", "All encrypted disks", "Open or locked", 0, "show encrypted disks", "list encrypted disks", "is my disk encrypted"),
        job("crypt.new", "Encrypt a disk", "Or a part of this one", 2, "encrypt a disk", "encrypt a new disk", "make an encrypted disk", "make an encrypted folder", "luks", "encrypt a usb stick"),
        job("crypt.open", "Open a locked disk", "", 0, "open an encrypted disk", "unlock an encrypted disk"),
        job("crypt.close", "Lock it", "", 0, "lock an encrypted disk", "close an encrypted disk"),
        job("crypt.password", "Change its password", "", 1, "change the password of an encrypted disk"),
        job("crypt.auto", "Open it at every start", "Or only by hand", 1, "open an encrypted disk at every start", "unlock a disk at boot"),
        job("crypt.header", "Save its start", "When that breaks, all is lost", 1, "save the start of an encrypted disk", "back up the luks header"),
        job("crypt.remove", "Erase an encrypted disk", "", 2, "erase an encrypted disk", "remove an encrypted disk"),
    ]),
    sub("Viruses and changes", "Scan \u00b7 Rootkits \u00b7 Changed files", [
        job("virus.scan", "Look for viruses", "", 0, "look for viruses", "scan for viruses", "virus scan", "scan {path} for viruses", "is there a virus", "scan for malware", "antivirus", "check for malware", "look for malware"),
        job("virus.auto", "Look for them every night", "", 1, "look for viruses every night", "scan for viruses every night"),
        job("virus.lock", "Lock a virus away", "", 1, "lock a virus away", "quarantine a virus"),
        job("virus.away", "What is locked away", "Delete it, or put it back", 1, "files that are locked away", "show the quarantine"),
        job("virus.rootkit", "Look for hidden programs", "Rootkits", 0, "look for rootkits", "scan for rootkits", "rootkit", "check for rootkits"),
        job("alarm.on", "Alarm when files change", "Programs and settings", 1, "alarm when important files change", "tell me when system files change", "watch important files for changes", "warn me when important files change", "tell me if somebody changes a system file", "tell me when somebody changes system files"),
        job("alarm.show", "Which files changed", "", 0, "which files changed", "which important files changed", "which files were changed", "which important files were changed"),
        job("alarm.ok", "The changes are right", "Start again from here", 1, "the changed files are right", "accept the changed files"),
    ]),
    sub("Own certificates", "For names at home or at work", [
        job("ca.setup", "Make an authority", "It signs your certificates", 1, "make a certificate authority", "set up my own ca", "own certificate authority"),
        job("ca.new", "Sign a certificate", "For a server or a person", 1, "certificate from my authority", "sign a certificate", "certificate for an internal name", "make a client certificate", "make my own certificate", "create a certificate for the printer", "certificates for my home network"),
        job("ca.list", "All own certificates", "", 0, "show my own certificates", "what did my authority sign"),
        job("ca.use", "Use one for a site", "", 1, "use my certificate for a site", "own certificate for site {site}"),
        job("ca.get", "Get it as a file", "For other computers", 1, "get a certificate as a file", "get the file of my authority"),
        job("ca.trust", "Trust another authority", "Like the one of your company", 1, "trust a certificate authority", "add a root certificate", "trust the certificate of my company"),
        job("ca.trusted", "Who is trusted", "", 1, "which authorities are trusted", "stop trusting an authority"),
        job("ca.remove", "Delete a certificate", "", 2, "delete an own certificate"),
    ]),
    sub("Passwords and keys", "A safe of your own", [
        job("safe.list", "What is in the safe", "", 0, "what is in the safe", "open my password safe", "show my saved passwords"),
        job("safe.get", "Get one out", "", 0, "get a password out of the safe", "show a password from the safe", "show the password of the router"),
        job("safe.add", "Put one in", "Or make a strong one", 1, "put a password in the safe", "save a password", "keep a secret in the safe", "generate a password", "make a strong password", "make a password for the router"),
        job("safe.new", "Make a safe", "", 1, "make a safe", "make a safe for passwords", "password manager", "where can i keep my passwords"),
        job("safe.remove", "Throw one out", "", 1, "throw a password out of the safe", "remove a password from the safe"),
        job("safe.password", "New password for the safe", "", 1, "new password for the safe", "change the password of the safe"),
        job("safe.copy", "Copy it to another place", "It stays locked", 0, "copy the safe to another place", "back up the safe"),
    ]),
    sub("Locks", "AppArmor \u00b7 USB \u00b7 At the start", [
        job("armor.list", "Programs that are locked in", "AppArmor", 0, "show apparmor", "apparmor status", "which programs are locked in", "apparmor"),
        job("armor.mode", "Lock one in, or let it out", "", 1, "lock a program in with apparmor", "turn off apparmor for a program", "change an apparmor profile"),
        job("armor.refused", "What was refused", "", 0, "what did apparmor refuse", "apparmor log", "apparmor blocks a program", "apparmor blocks {service}"),
        job("usb.list", "USB devices", "", 0, "show usb devices", "what is plugged in", "usb devices"),
        job("usb.block", "Which USB devices work", "No sticks, or only known ones", 1, "which usb devices work", "block usb sticks", "block usb devices", "turn off usb storage", "allow usb sticks again"),
        job("usb.allow", "Allow a USB device", "", 1, "allow a usb device", "allow a new keyboard"),
        job("boot.password", "Password at the start", "For who sits at the server", 1, "password at the start of the server", "boot password", "protect the start menu", "grub password", "set a boot password", "password when the server starts"),
        job("look.toggle", "Look-only mode on or off", "Changes need the admin password", 1, "look-only mode", "look only mode",
            "turn on look only mode", "turn off look only mode", "read only mode", "lock changes"),
    ], [
        job("look.minutes", "How long changes stay unlocked", "5, 15, 30 or 60 minutes", 1, "unlock time", "change unlock time",
            "unlock for {n} minutes", "how long changes stay unlocked"),
    ]),
]

KEEP = [
    sub("Encrypted backups", "Here, on a server, in the cloud", [
        job("vault.new", "Make an encrypted backup", "Also to the cloud", 1, "make an encrypted backup", "encrypted backup", "back up to the cloud", "back up {path} to the cloud", "encrypted backup of {path}", "back up to google drive", "back up to s3", "encrypted backup to another server", "encrypted backup in the cloud"),
        job("vault.list", "All encrypted backups", "Did they work?", 0, "show encrypted backups", "did the encrypted backup work"),
        job("vault.now", "Run one now", "", 0, "run an encrypted backup now"),
        job("vault.copies", "What is saved", "", 0, "what does the encrypted backup have", "show the backups in the cloud"),
        job("vault.back", "Bring files back", "", 1, "bring back files from an encrypted backup", "restore from the cloud", "restore an encrypted backup"),
        job("vault.check", "Check one", "Can it be read?", 0, "check an encrypted backup", "is the encrypted backup ok"),
        job("vault.password", "Its password", "Write it down", 0, "password of an encrypted backup", "show the password of the encrypted backup"),
        job("vault.connect", "The backup of an old server", "Bring its files here", 1, "use the encrypted backup of an old server", "connect to an encrypted backup"),
    ], [
        job("vault.remove", "Stop one", "", 1, "stop an encrypted backup", "remove an encrypted backup"),
        job("whole.make", "Copy the whole server", "A disc that starts by itself", 1, "copy the whole server", "make an image of the server", "rescue disc of the server", "clone this server", "full image of the server", "rescue disk", "make a rescue disk"),
        job("whole.list", "Copies of the whole server", "", 0, "show the copies of the whole server"),
        job("whole.now", "New copy of it now", "", 1, "copy the whole server again now"),
        job("whole.auto", "Copy it by itself", "", 1, "copy the whole server by itself", "copy the whole server every week"),
        job("whole.help", "Bring the whole server back", "When it won't start", 0, "bring back the whole server", "restore the whole server", "move to new hardware", "bare metal restore", "my server is dead how do i get it back", "the server won't start any more"),
        job("whole.remove", "Delete a copy of it", "", 2, "delete a copy of the whole server"),
    ]),
    sub("Kernel and Debian", "New version \u00b7 Kernels \u00b7 Modules", [
        job("debian.upgrade", "Move to a new Debian version", "", 2, "move to a new debian version", "upgrade debian", "new debian version", "upgrade to the next debian", "is there a new debian", "move to a newer debian", "upgrade to trixie", "move to debian 13", "newer version of debian"),
        job("kernel.list", "Kernels", "", 0, "show kernels", "which kernels are installed", "list kernels", "which kernel am i running", "which kernel is running"),
        job("kernel.choose", "Choose the kernel", "For the next start", 1, "choose the kernel", "start with another kernel", "go back to the old kernel", "use the older kernel"),
        job("kernel.add", "Install another kernel", "", 1, "install another kernel", "install a newer kernel", "install a real time kernel"),
        job("kernel.remove", "Remove old kernels", "", 1, "remove old kernels", "remove a kernel"),
        job("kernel.settings", "Settings of the kernel", "", 0, "show kernel settings", "sysctl settings"),
        job("kernel.set", "Change a setting of it", "", 1, "change a kernel setting", "set a kernel setting", "change swappiness", "set swappiness to {name}", "set overcommit memory to {name}", "change sysctl", "turn on ip forwarding"),
        job("modules.list", "Drivers and modules", "", 0, "show kernel modules", "which drivers are loaded", "list modules"),
    ], [
        job("modules.load", "Load a module", "", 1, "load a kernel module", "load a driver"),
        job("modules.unload", "Unload a module", "", 1, "unload a kernel module"),
        job("modules.block", "Never load a module", "", 1, "never load a kernel module", "blacklist a kernel module", "block a kernel module"),
        job("kernel.unset", "Take a kernel setting back", "", 1, "take a kernel setting back", "remove a kernel setting"),
    ]),
    sub("RAID and volumes", "Several disks as one \u00b7 LVM \u00b7 ZFS", [
        job("raid.list", "RAIDs", "Is every disk fine?", 0, "show the raid", "raid status", "is the raid ok"),
        job("raid.new", "Join disks to a RAID", "A broken disk doesn't matter", 2, "join disks to a raid", "make a raid", "set up a mirror of two disks", "make a raid 1", "make a raid 5"),
        job("raid.replace", "Replace a disk", "", 2, "replace a disk of a raid", "replace a broken disk", "add a disk to the raid", "a disk in the raid is broken"),
        job("raid.check", "Check a RAID", "", 1, "check a raid"),
        job("lvm.list", "Volume groups", "LVM", 0, "show volume groups", "volume groups", "show lvm"),
        job("lvm.new", "Make a volume group", "From one or more disks", 2, "make a volume group", "set up lvm", "make one big disk out of two"),
        job("lvm.volume", "Make a volume", "It can grow later", 1, "make a volume", "make a logical volume", "make a volume in {name}"),
        job("lvm.grow", "Make a volume bigger", "", 1, "make a volume bigger", "grow a logical volume", "extend a logical volume"),
    ], [
        job("lvm.adddisk", "Add a disk to a group", "", 2, "add a disk to a volume group"),
        job("lvm.remove", "Remove a volume or group", "", 2, "remove a volume or a group", "remove a volume group", "delete a logical volume"),
        job("raid.remove", "Take a RAID apart", "", 2, "take a raid apart", "remove a raid"),
        job("pool.list", "ZFS and Btrfs", "", 0, "show zfs pools", "show btrfs disks", "zfs status"),
        job("pool.new", "Make a ZFS or Btrfs disk", "Snapshots in a second", 2, "make a zfs pool", "make a btrfs disk", "set up zfs", "set up btrfs"),
        job("pool.snap", "Snapshot of it", "", 1, "snapshot of a pool", "take a zfs snapshot", "take a btrfs snapshot"),
        job("pool.auto", "Snapshots by themselves", "", 1, "take snapshots of a pool every day", "automatic zfs snapshots"),
        job("pool.back", "Bring files back from one", "", 1, "bring files back from a pool snapshot", "restore a zfs snapshot"),
        job("pool.check", "Look for broken data", "", 1, "check a pool", "scrub a zfs pool"),
        job("pool.remove", "Remove a ZFS or Btrfs disk", "", 2, "remove a pool", "destroy a zfs pool"),
    ]),
]
KEEP_MORE = [
    job("temp.show", "Temperature", "How warm is the server?", 0, "show the temperature", "how hot is the server", "how warm is the cpu", "temperature of the server", "fan speed", "how hot is the cpu"),
    job("ups.show", "Battery for power cuts", "UPS", 0, "show the ups", "how full is the ups battery", "ups status", "ups", "battery of the server", "shut down when the battery is low", "is the ups working"),
    job("sys.keyboard", "Keyboard layout", "At the screen of the server", 1, "change the keyboard layout", "keyboard layout", "german keyboard", "french keyboard"),
    job("gpu.show", "Graphics cards", "", 0, "show the graphics card", "which graphics card is in here"),
    job("gpu.install", "Install a graphics driver", "", 1, "install a graphics driver", "install the nvidia driver", "install nvidia drivers"),
    job("set.about", "About this server", "Model, processor, memory, disks, Debian", 0, "about this server", "system properties", "properties of the server", "system information", "system info", "server information", "specs of the server",
        "show the processor", "which processor is in here", "cpu version", "cpu model", "which cpu does it have", "cpu information", "how many cores does it have", "how fast is the processor", "about this computer", "serial number of the server"),
    job("set.devices", "All devices", "What is inside and plugged in", 0, "show all devices", "device manager", "list the devices", "which devices are connected", "pci devices"),
    job("power.button", "What the power button does", "Shut down, restart or nothing", 1, "what does the power button do", "change the power button", "ignore the power button", "power button does nothing"),
    job("power.lid", "When a laptop is closed", "Go on, sleep or shut down", 1, "keep running when the lid is closed", "what happens when the laptop is closed", "ignore the lid", "close the lid without sleep", "laptop lid"),
    job("power.sleep", "Let the server sleep", "Never, or when asked", 1, "never let the server sleep", "server goes to sleep", "stop the server from sleeping", "turn off sleep mode", "turn off suspend", "sleep mode"),
    job("sys.formats", "Dates and numbers", "How they are written", 1, "change the date format", "date format", "number format", "24 hour clock", "paper size of the server"),
]
START_MORE = [
    job("boot.target", "Start with text or a desktop", "", 1, "start without a desktop", "start with the desktop", "start in text mode", "default target", "boot to the command line"),
    job("boot.wait", "How long the start menu waits", "GRUB", 1, "change the grub timeout", "grub timeout", "how long does the start menu wait", "start without waiting at the menu", "start menu waits {n} seconds"),
]
USUAL_PROGRAMS = job("default.programs", "Usual programs", "Text editor, browser and others", 1, "default programs", "change the default editor", "default editor", "use another text editor", "default browser", "default apps", "which editor is used")
WAY_OUT = [
    job("net.ipv6", "IPv6 on or off", "", 1, "turn off ipv6", "turn on ipv6", "disable ipv6", "enable ipv6", "is ipv6 on"),
]
SERVICES_MORE = [job("services.limit", "Limit memory and processor", "Of one service", 1, "limit the memory of a service", "limit the memory of service {service}", "limit the processor of service {service}", "limits for a service", "limit the memory of {daemon}", "limit the cpu of {daemon}", "limit the processor of {daemon}")]
JOBS_MORE = [
    job("onfile.add", "Run a job when a file changes", "", 1, "run a job when a file changes", "start a script when a file changes", "run something when a file arrives", "watch a folder and run a script", "run a command when a file changes", "start a script when a new file arrives"),
    job("onfile.list", "Jobs that wait for a file", "", 0, "show jobs that wait for a file"),
    job("onfile.remove", "Remove one of those", "", 1, "remove a job that waits for a file"),
]
LOGS_MORE = [
    job("logrot.list", "How logs are cut", "So they don't fill the disk", 0, "how are logs cut", "show log rotation", "log rotation"),
    job("logrot.add", "Cut a log that grows", "", 1, "cut a log that grows", "rotate a log", "rotate {path}", "add log rotation for {path}", "rotate the logs of my app", "my log files get too big"),
    job("logrot.change", "Change how a log is cut", "", 1, "change how a log is cut", "change the log rotation"),
    job("logrot.now", "Cut a log now", "", 1, "cut a log now", "rotate the logs now"),
    job("logrot.remove", "No longer cut a log", "", 1, "no longer cut a log", "remove a log rotation"),
]

HEAT = [
    sub("Heat and power", "Temperature \u00b7 Battery (UPS)", [
        job("temp.show", "Temperature", "How warm is the server?"),
        job("temp.driver", "Also of the hard disks", "", 1, "show the temperature of the hard disks"),
        job("ups.show", "Battery for power cuts", "Is there power?"),
        job("ups.setup", "Set up the battery (UPS)", "", 1, "set up the ups", "connect a ups", "use the ups of my nas", "set up a battery for power cuts"),
        job("ups.test", "Ready for a power cut?", "", 2, "test the ups", "is the server ready for a power cut"),
        job("ups.remove", "Stop using the battery", "", 1, "stop using the ups", "remove the ups"),
    ]),
]
