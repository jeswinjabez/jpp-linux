"""What j++ can't do yet. When somebody asks for it, j++ says so, instead of starting something that only sounds like it.

Each line: (what is asked for, what it is in plain words, the program that does it in Linux). When j++ learns
one of these, its line goes away. A sentence of a real job always comes first (match.understand).
"""
import re

from . import system

NOT_YET = [(re.compile(rf"\b(?:{pattern})\b", re.I), what, how) for pattern, what, how in [
    (r"kubernetes|k3s|k8s|kubectl|(?:docker )?swarm", "Kubernetes or Docker Swarm, apps on many servers together", "k3s or docker swarm"),
    (r"mail ?server|mail ?box(?:es)?|imap|pop3|dovecot|webmail", "a mail server with mailboxes", "postfix and dovecot"),
    (r"grafana|prometheus|snmp|graphs?|charts?|monitor(?:ing)?(?= with| for| over)", "long-term monitoring with graphs", "prometheus and grafana"),
    (r"(?:collect|gather|receive) (?:the )?logs?|syslog server|log server", "collecting the logs of other servers", "rsyslog"),
    (r"printers?|printing|print (?:something|a|the|to)", "printers", "cups"),
    (r"load ?balanc\w*|fail ?over|high availability|takes? over|keepalived|haproxy", "sharing the work between servers, or a second server that takes over", "haproxy and keepalived"),
    (r"wordpress|joomla|drupal|nextcloud|moodle|web ?shop|cms", "installing ready-made websites like WordPress", "the files from their own website"),
    (r"(?:from|with|by) git\w*|deploy\w*|git (?:deploy|push|server|repo\w*)", "putting a site online from Git", "git"),
    (r"wild ?card", "certificates for all names of a domain at once (wildcard)", "certbot with a DNS plugin"),
    (r"(?:turn ?on |use |add |set up )?cach(?:e|ing) (?:for|of|on) .*(?:site|web|page)\w*|site cache|web cache|varnish", "keeping copies of pages so that a site is faster (caching)", "the proxy_cache setting of nginx"),
    (r"limit (?:the )?(?:visit\w*|requests?|hits)|rate limit\w*|(?:visit\w*|requests?) per (?:second|minute)", "limiting how often somebody may open a site", "the limit_req setting of nginx"),
    (r"(?:own |custom )?(?:error|404|500|503|maintenance) pages?", "own error pages of a site", "the error_page setting of nginx"),
    (r"php (?:settings?|memory|upload|limit|time)\w*|(?:memory|upload|size) limit (?:of|for|in) php|php\.ini", "changing the settings of PHP", "the file php.ini"),
    (r"replicat\w*|replicas?|live copy|standby server|master.?slave|primary.?secondary", "a live copy of a database on a second server (replication)", "the replication of your database server"),
    (r"mongo ?(?:db)?|cassandra|elastic ?search|influx ?(?:db)?|couch ?(?:db)?|neo4j|sql server|mssql|oracle", "databases other than MySQL, MariaDB, PostgreSQL, Redis and SQLite", "the packages of their makers"),
    (r"redis (?:password|memory|limit)|(?:password|memory|limit) (?:for|of|in|on) redis", "a password or a memory limit for Redis", "the file /etc/redis/redis.conf"),
    (r"encrypt\w* .*(?:database|mysql|postgres\w*|mariadb).*|(?:database|mysql|postgres\w*|mariadb) (?:over )?(?:ssl|tls|encrypt\w*).*", "encrypted connections to databases", "the TLS settings of your database server"),
    (r"(?:move|change) .*(?:database|mysql|postgres\w*|mariadb)\w*.* (?:data|disk|folder).*|where .*databases? keeps?.*", "moving the data of a database server to another disk", "its own settings file"),
    (r"(?:upgrade|update) (?:to )?(?:postgres\w*|mysql|mariadb)(?: to .*)?", "moving a database server to a new major version", "pg_upgradecluster, or a backup and a restore"),
    (r"tune (?:the )?(?:database|mysql|postgres\w*|mariadb).*|(?:database|mysql|postgres\w*|mariadb) (?:tuning|memory)", "tuning the memory of a database server", "its own settings file"),
    (r"php ?my ?admin|adminer|pg ?admin", "a web page to manage databases", "adminer or phpmyadmin"),
    (r"quotas?", "limits on how much disk space a person may use", "quota"),
    (r"sftp(?: |-)only|only sftp|sftp accounts?|ftp server|sftp", "accounts that may only copy files (SFTP)", "the ForceCommand setting of SSH"),
    (r"(?:sync(?:hronize)?|mirror)(?: \w+){0,3} folders?|folders? (?:in sync|the same)", "keeping two folders the same", "rsync"),
    (r"cloud(?: storage)?|s3|google drive|dropbox|one ?drive|rclone|back ?blaze", "storage in the cloud", "rclone"),
    (r"encrypt(?:ed)? (?:a |the |my |this |some )?(?:files?|folders?|zip)|decrypt\w*|gpg", "encrypting files", "gpg"),
    (r"checksums?|sha ?256(?:sum)?|sha ?512(?:sum)?|md5(?:sum)?|hash of", "checking a file with its checksum", "sha256sum"),
    (r"duplicate files?|files? twice|same files?", "finding files that are there twice", "fdupes"),
    (r"download (?:a |the |this |some )?(?:files?|something)|(?:file|something) from the (?:internet|web)|wget", "downloading a file from a web address", "wget"),
    (r"immutable|protect (?:a |the |this )?(?:file|folder)|write.?protect\w*", "protecting a file against every change", "chattr +i"),
    (r"i-?scsi|nas target|san", "disks over the network (iSCSI)", "open-iscsi"),
    (r"two.?(?:factor|step)\w*|2.?fa|otp|authenticator|mfa", "two-step login", "libpam-google-authenticator"),
    (r"login hours|only (?:at|during|between) .*(?:hours?|o'?clock|am|pm)|office hours", "logins only at certain hours", "the file /etc/security/time.conf"),
    (r"open files|(?:memory|process\w*|program\w*|cpu) (?:limits?|per) (?:for |of |per )?(?:a )?(?:user|person|people)|ulimit", "limits on memory and programs per person", "the file /etc/security/limits.conf"),
    (r"(?:own|run|set ?up|make|install) (?:an? |my )?(?:own )?(?:ldap|user directory|domain controller|active directory)(?: server)?|open ?ldap", "running your own user directory", "slapd or samba"),
    (r"record (?:what|sessions?|everything|all).*|session recording|key ?log\w*", "recording what people type", "tlog"),
    (r"environment variables?|env vars?", "setting environment variables", "the file /etc/environment"),
    (r"registry|registries", "private registries for app images", "docker login"),
    (r"(?:limit\w*|less|more|most) .*(?:memory|cpu|processors?).* (?:of|for|to|an?) .*(?:app|container)s?|(?:app|container)s? .*(?:memory|cpu) limit|give (?:an?|the) (?:app|container) more .*", "memory and processor limits for apps", "docker update"),
    (r"(?:change|add|other) (?:the )?(?:ports?|folders?|settings?) (?:of|to|for) (?:an? |the |my )?(?:app|container)s?", "changing the ports or folders of an app that is there", "docker compose, or starting it again with other settings"),
    (r"health ?checks? (?:of|for) .*(?:app|container)s?", "health checks for apps", "the healthcheck setting of docker compose"),
    (r"scan (?:an?|the|my|all)? ?(?:app|container|docker)? ?images?.*", "scanning images for security holes", "trivy"),
    (r"watchtower|(?:automatic\w*|auto) .*updates? .*(?:app|container)s?|update (?:apps|containers) automatic\w*", "updating apps by themselves", "watchtower"),
    (r"wi-?fi|wireless|wlan", "Wi-Fi", "nmcli or wpa_supplicant"),
    (r"vlans?", "VLANs, several networks over one cable", "ip link add ... type vlan"),
    (r"bond(?:ing|s)?|team(?:ing)? (?:two|network)|join (?:two|the) (?:network )?cards?|(?:network )?bridges?", "joining network cards (bonds and bridges)", "ifenslave and bridge-utils"),
    (r"ip ?v6", "IPv6 addresses", "the file /etc/network/interfaces"),
    (r"second (?:ip )?address|another (?:ip )?address on", "a second address on a card", "ip addr add"),
    (r"static routes?|add (?:a )?routes?|route to", "own routes to other networks", "ip route add"),
    (r"capture|tcpdump|wireshark|sniff\w*|packets?", "recording network traffic", "tcpdump"),
    (r"(?:which|what) (?:program|app|process)\w* us\w+ (?:the )?(?:network|internet|bandwidth|traffic).*|traffic (?:per|by|of) (?:program|app|process)\w*|nethogs", "traffic per program", "nethogs"),
    (r"speed between.*|iperf\d?", "measuring the speed between two servers", "iperf3"),
    (r"dyn(?:amic)? ?dns|ddns", "dynamic DNS", "ddclient"),
    (r"wake (?:a|the|my|another) \w+(?: up)?|wake.?on.?lan|wol", "waking up another computer", "wakeonlan"),
    (r"(?:limit|throttle)(?: the)? (?:bandwidth|internet speed|network speed|speed of)", "limiting the network speed", "tc"),
    (r"encrypt(?:ed)? (?:a |the |my |this |new )?(?:disks?|drives?|partitions?|server)|luks", "encrypting a disk", "cryptsetup"),
    (r"virus(?:es)?|root ?kits?|malware|clam ?av|anti.?virus|trojans?", "looking for viruses and rootkits", "clamav and rkhunter"),
    (r"(?:watch|alarm|alert|warn|tell).*(?:files?|folders?) (?:for changes|changes?|is changed|was changed)|aide|tripwire|file integrity", "an alarm when important files change", "aide"),
    (r"out ?going (?:traffic|connections?|ports?)|block (?:the )?(?:way out|internet)", "firewall rules for outgoing traffic", "ufw deny out"),
    (r"(?:block|allow|ban) (?:a |the |all of |only )?(?:country|countries|china|russia)|geo ?ip", "blocking a whole country", "ipset with a list of its addresses"),
    (r"app ?armor|se ?linux", "changing AppArmor rules", "aa-status and aa-complain"),
    (r"certificate authority|own ca|internal ca|root certificate", "an own certificate authority", "easy-rsa"),
    (r"password (?:manager|vault|safe)|(?:safe place|vault) .*|store (?:my |the )?(?:passwords?|secrets?).*", "a safe place for passwords and keys", "pass"),
    (r"block (?:the )?usb.*|usb ?guard|(?:no|forbid|disable) usb.*", "blocking USB devices", "usbguard"),
    (r"(?:boot|grub|bios) password|password (?:for|at) (?:the )?(?:boot|start)\w*", "a password at the start of the server", "grub-mkpasswd-pbkdf2"),
    (r"(?:upgrade|update|move|go) (?:debian )?to (?:a |the )?(?:new|next|newer|latest)?(?: major)? ?(?:version of )?(?:debian|release)\b.*|upgrade debian.*|dist-?upgrade|new debian version|debian \d+", "moving to a new version of Debian", "the release notes of Debian, then apt full-upgrade"),
    (r"kernels?|sysctl|modprobe", "choosing kernels, and their settings and modules", "sysctl, modprobe and apt"),
    (r"raids?|mdadm", "RAID, several disks that work as one", "mdadm"),
    (r"volume groups?|lvm|logical volumes?", "making LVM volume groups", "vgcreate and lvcreate"),
    (r"zfs|btrfs", "ZFS and Btrfs", "their own programs"),
    (r"temperatures?|how (?:hot|warm)|fan speed|sensors?", "the temperature of the server", "sensors, from lm-sensors"),
    (r"ups|battery|power (?:cut|failure|outage)", "a UPS, the battery for power cuts", "apcupsd or nut"),
    (r"encrypt\w* .*backups?|backups? .*encrypt\w*", "encrypted backups", "restic or borgbackup"),
    (r"(?:bring back|restore|recover|clone|copy|image of|rescue) (?:the |this |a )?(?:whole |entire |complete |full )server|bare.?metal.*|clone this server", "bringing back or copying a whole server", "a rescue system and rsync"),
    (r"log ?rotat\w*|rotate .*logs?", "changing when logs are cut and thrown away", "logrotate"),
    (r"nvidia|graphics? (?:card|driver)s?|gpu|video drivers?", "drivers for graphics cards", "the package nvidia-driver"),
    (r"keyboard(?: layout)?|key ?map", "the keyboard layout", "dpkg-reconfigure keyboard-configuration"),
    (r"(?:limit|less|most) .*(?:cpu|processors?|memory).* (?:of|for) .*services?|services? .*(?:cpu|memory) limit", "processor and memory limits for services", "systemctl set-property"),
    (r"(?:run|start|do) .*when (?:a|the|some) (?:file|folder) (?:changes|appears|arrives|is).*", "starting a job when a file changes", "a path unit of systemd"),
]]


def about(text):
    """(what it is, how Linux does it, the words that say so) when this asks for something j++ can't do yet, else None."""
    text = " ".join(text.replace("\u2019", "'").split())
    for pattern, what, how in NOT_YET:
        found = pattern.search(text)
        if found:
            return what, how, found.group().lower()
    return None


def asked_for(text):
    """The same for a whole request. A job that fits it comes first, but "start kubernetes" isn't about a service that is
    called like that, when there is none."""
    from . import match
    if match.named(text):
        return None
    away, real = about(text), match.understand(text)
    if not away or not real:
        return away
    _, action, names = real[0]
    if not any(str(v).lower() in away[2] for v in names.values()):
        return None
    name = str(next(iter(names.values())))
    if action == "updates.add" and name != "wordpress":
        code, out = system.run(["apt-cache", "policy", "--", name])
        return None if "Candidate: " in out and "Candidate: (none)" not in out else away
    if action.startswith("services."):
        return None if system.unit_exists(name) else away
    return None if action == "updates.remove" else away
