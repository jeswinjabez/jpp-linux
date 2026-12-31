"""More screens for Websites, Databases, Shared files and Users. spec.py puts them in their areas."""
from .spec_base import job, sub

SITES = [
    sub("Ready-made sites", "WordPress · Nextcloud · From Git", [
        job("webapp.new", "Install a ready-made site", "WordPress, Nextcloud, Drupal...", 1, "install wordpress", "install nextcloud", "install drupal", "install a ready-made website", "set up wordpress", "set up nextcloud", "set up a ready-made site",
            "install wordpress on {domain}", "install nextcloud on {domain}", "add a wordpress site", "new wordpress site"),
        job("webapp.list", "All ready-made sites", "Which version, and its address", 0, "show my ready-made sites", "list wordpress sites", "which wordpress sites are there"),
        job("webapp.password", "New password for WordPress", "For somebody who can't log in", 1, "new wordpress password", "reset the wordpress password", "i forgot my wordpress password"),
        job("webapp.remove", "Remove a ready-made site", "With its database", 2, "remove wordpress", "remove a ready-made website", "uninstall nextcloud", "delete the wordpress site"),
        job("gitsite.add", "Put a site online from Git", "Follows a repository", 1, "put a website online from git", "put a site online from git", "get a site from git", "deploy a website from git", "site from git", "deploy from {url}", "clone a website from github", "put a git repository online"),
        job("gitsite.list", "All sites from Git", "Which version is shown", 0, "show the sites from git", "which sites come from git", "list git sites"),
        job("gitsite.update", "Get the newest version now", "Back to the old one if it fails", 1, "get the newest version from git", "update the site from git", "deploy the newest version"),
        job("gitsite.back", "Show an older version", "", 1, "show an older version from git", "go back to an older version of the site", "roll back the website"),
    ], [
        job("gitsite.auto", "How often it follows Git", "Every few minutes, or never", 1, "update the site from git by itself", "how often does the site follow git", "automatic deploys"),
        job("gitsite.key", "Key for a private repository", "To put in at GitHub or GitLab", 0, "show the deploy key", "key for a private repository"),
        job("gitsite.remove", "Take a site from Git offline", "", 2, "take a site from git offline", "remove a git site"),
    ]),
    sub("Speed and limits", "Caching · Visits per second · PHP", [
        job("sitefast.cache", "Keep copies of pages", "Caching makes a site faster", 1, "turn on caching for a site", "turn off caching for a site", "cache the pages of a site", "make my site faster with caching", "turn on the web cache"),
        job("sitefast.clear", "Throw the copies away", "To see a change at once", 1, "clear the site cache", "empty the web cache", "throw away the cached pages"),
        job("sitefast.limit", "Limit visits per second", "Against attacks and robots", 1, "limit visits per second", "limit requests per second", "rate limit a site", "limit how often somebody opens a site"),
        job("sites.errorpage", "Own error page", "Not found, or something broke", 1, "make an own error page", "custom 404 page", "change the error page of a site", "own 404 page"),
        job("php.settings", "PHP settings", "Memory, upload size, time", 1, "change php settings", "php memory limit", "bigger uploads in php", "php upload limit", "change the memory limit of php"),
    ]),
    sub("Apache", "Sites when Apache is the web server", [
        job("apache.list", "All sites on Apache", "", 0, "show apache sites", "list the sites on apache", "which sites are on apache"),
        job("apache.add", "Add a site on Apache", "", 1, "add a site on apache", "new apache site", "add an apache site"),
        job("apache.toggle", "Turn one on or off", "", 1, "turn an apache site on or off", "turn off an apache site", "enable an apache site"),
        job("apache.https", "Free HTTPS certificate", "", 1, "https for an apache site", "certificate for an apache site"),
        job("apache.protect", "Ask for a password", "", 1, "password for an apache site", "protect an apache site with a password"),
        job("apache.proxy", "Send it to an app", "", 1, "send an apache site to an app", "apache reverse proxy"),
        job("apache.check", "Check Apache", "Settings and every site", 0, "check apache", "is apache ok", "check the apache settings"),
        job("apache.logs", "Logs of a site", "", 0, "logs of an apache site", "show the errors of an apache site"),
    ], [
        job("apache.domain", "Domains of a site", "", 1, "change the domain of an apache site", "add a domain to an apache site"),
        job("apache.php", "PHP for a site", "", 1, "php for an apache site", "turn on php in apache"),
        job("apache.edit", "Edit the settings of a site", "Checked before saving", 1, "edit an apache site", "change the settings of an apache site"),
        job("apache.remove", "Remove a site", "", 2, "remove an apache site", "delete a site on apache"),
    ]),
]

WILDCARD = job("https.wild", "Certificate for all names of a domain", "Wildcard, like *.example.com", 1, "get a wildcard certificate", "certificate for all names of {domain}", "wildcard certificate for {domain}", "one certificate for all subdomains")

BASES = [
    sub("Database server", "Memory · Encryption · Another disk · New version", [
        job("db.tune", "Memory for the database", "More memory, less waiting", 1, "tune the database", "give the database more memory", "memory for the database", "database memory"),
        job("db.tls", "Encrypted connections", "", 1, "encrypt the connections to the database", "encrypted database connections", "database over tls"),
        job("db.move", "Move the data to another disk", "", 1, "move the database to another disk", "move the data of the database", "change the data folder of the database"),
        job("db.upgrade", "Move to a new version", "With a copy of everything first", 1, "move the database to a new version", "upgrade postgresql", "upgrade mariadb", "newer version of the database server"),
        job("db.web", "A web page for the databases", "Adminer, in the browser", 1, "a web page to manage databases", "install adminer", "phpmyadmin", "manage databases in the browser"),
        job("redis.password", "Password for Redis", "", 1, "password for redis", "set a redis password"),
        job("redis.memory", "Memory limit for Redis", "", 1, "memory limit for redis", "limit the memory of redis", "how much memory may redis use"),
    ]),
    sub("Copy on a second server", "A live copy that can take over", [
        job("dbcopy.status", "Is the copy up to date?", "", 0, "is the database copy up to date", "state of the live copy", "replication status", "is replication working", "how far is the replica behind", "why did replication stop", "skip the replication error"),
        job("dbcopy.pause", "Pause or continue the live copy", "", 1, "pause replication", "pause the live copy", "stop replication", "start replication again", "continue the live copy"),
        job("dbcopy.setup", "Make a live copy", "On another server", 1, "live copy of the database on a second server", "make a live copy of the database", "live copy of a database", "add a second live copy", "set up replication", "replicate the database", "copy the database to {server} all the time", "database standby server"),
        job("dbcopy.promote", "Use the copy as the main one", "When the first server is gone", 2, "use the copy as the main database", "promote the database copy", "fail over to the second database"),
        job("dbcopy.remove", "Stop the live copy", "", 2, "remove the live copy of the database", "remove the live copy", "remove replication"),
    ]),
    sub("More databases", "MongoDB · InfluxDB · Elasticsearch...", [
        job("otherdb.list", "The other databases", "", 0, "show the other databases", "show other databases", "is mongodb running", "list mongodb and others"),
        job("otherdb.new", "Install another database", "MongoDB, InfluxDB, CouchDB...", 1, "install mongodb", "install elasticsearch", "install influxdb", "install couchdb", "install oracle database", "install neo4j", "install clickhouse", "install cassandra", "install sql server", "install microsoft sql server",
            "install another kind of database"),
        job("otherdb.console", "Ask one yourself", "", 0, "open the mongodb console", "ask mongodb", "mongodb shell"),
        job("otherdb.backup", "Back one up", "", 1, "back up mongodb", "back up another database", "backup of influxdb"),
        job("otherdb.restore", "Bring a backup back", "", 2, "restore mongodb", "bring back a backup of mongodb"),
        job("otherdb.remove", "Remove one", "", 2, "remove mongodb", "uninstall elasticsearch", "remove another database"),
    ]),
]

FILE_JOBS = [
    job("files.fetch", "Get a file from the internet", "From a web address", 1, "download a file from the internet", "get a file from the internet", "download {url}", "get {url}", "fetch {url}"),
    job("files.checksum", "Checksum of a file", "Is it the right one?", 0, "checksum of a file", "sha256 of {path}", "checksum of {path}", "check the checksum of a file"),
    job("files.same", "Files that are there twice", "", 0, "find duplicate files", "which files are there twice", "duplicate files in {path}"),
    job("files.encrypt", "Lock a file with a password", "", 1, "encrypt a file", "lock a file with a password", "encrypt {path}"),
    job("files.decrypt", "Open a locked file", "", 1, "decrypt a file", "open a locked file", "decrypt {path}"),
    job("files.protect", "Protect against every change", "Nobody can change or delete it", 1, "protect a file against every change", "make a file immutable", "protect {path} against changes"),
]

SHARED = [
    sub("Sync and cloud", "Two folders the same · Cloud storage", [
        job("sync.list", "Folders that stay the same", "Did it work the last time?", 0, "which folders are kept the same", "show my synced folders", "list folder syncs"),
        job("sync.new", "Keep two folders the same", "Here, on a server, in the cloud", 1, "keep two folders the same", "sync two folders", "keep {path} and {to} the same", "sync {path} with {to}", "sync a folder with another server", "sync a folder to the cloud", "mirror a folder"),
        job("sync.now", "Make them the same now", "", 1, "sync the folders now", "make the folders the same now"),
        job("sync.remove", "Stop keeping them the same", "", 1, "stop syncing a folder", "stop keeping two folders the same"),
        job("cloud.list", "My cloud storage", "Does it answer, how full is it", 0, "show my cloud storage", "how full is the cloud storage", "which clouds are connected"),
        job("cloud.add", "Connect cloud storage", "S3, Google Drive, Nextcloud...", 1, "connect cloud storage", "connect google drive", "connect amazon s3", "connect dropbox", "connect onedrive", "add an s3 bucket", "connect backblaze"),
        job("cloud.files", "What is in it", "", 0, "show the files in the cloud", "what is in the cloud storage"),
        job("cloud.send", "Copy something there", "", 1, "copy {path} to the cloud", "copy a file to the cloud", "upload a folder to the cloud"),
    ], [
        job("cloud.get", "Bring something back", "", 1, "bring something back from the cloud", "copy a file from the cloud", "download from the cloud storage"),
        job("cloud.mount", "Show it as a folder", "", 1, "show the cloud storage as a folder", "mount the cloud storage", "cloud storage as a drive"),
        job("cloud.remove", "Disconnect cloud storage", "", 1, "disconnect the cloud storage", "remove the cloud storage"),
    ]),
    sub("Disk limits and SFTP", "Room per person · Copy-only people", [
        job("quota.list", "Who uses how much", "And who has a limit", 0, "how much disk room does everybody use", "disk room per person", "show quotas"),
        job("quota.set", "Limit the room of a person", "", 1, "limit the disk room of a person", "limit how much room a person has", "limit how much room {person} has", "limit how much disk {person} may use", "limit how much disk {person} can use", "set a quota", "set a quota for {person}", "limit the disk room of {person}", "disk quota for {person}"),
        job("sftp.list", "Who may only copy files", "", 0, "who may only copy files", "list sftp accounts", "show sftp only people"),
        job("sftp.add", "Add somebody who only copies files", "SFTP, no command line", 1, "add an sftp account", "give {person} an sftp only account", "somebody who may only copy files", "make an sftp user", "sftp only account for {person}"),
        job("sftp.make", "Let a person only copy files", "", 1, "let {person} only copy files", "make a person sftp only"),
        job("sftp.free", "Allow normal login again", "", 1, "allow normal login again for {person}", "no longer only sftp"),
    ]),
    sub("Network disks", "iSCSI: use one, or give one", [
        job("iscsi.list", "All network disks", "", 0, "show network disks", "list iscsi disks", "which iscsi disks are connected"),
        job("iscsi.connect", "Use a disk of a NAS", "Or of another server", 1, "connect a network disk", "use an iscsi disk", "connect to an iscsi target", "use a disk of the nas", "connect the iscsi disk of {ip}"),
        job("iscsi.disconnect", "Disconnect one", "", 1, "disconnect a network disk", "disconnect an iscsi disk"),
        job("iscsi.give", "Give a disk to another server", "", 1, "give a disk over the network", "share a disk with iscsi", "make an iscsi target", "give {ip} a disk over the network"),
        job("iscsi.take", "Stop giving a disk", "", 2, "stop giving a disk", "remove an iscsi target"),
    ]),
]

LIMITS = sub("Limits and sessions", "Two-step login · Hours · Memory · Recording", [
    job("twostep.on", "Two-step login", "A code from the phone", 1, "turn on two-step login", "two-step login for {person}", "turn on two-factor login", "ask for a code from the phone at login", "turn on 2fa"),
    job("hours.set", "Login only at certain hours", "", 1, "login hours of a person", "let {person} log in only during office hours", "limit the login hours of {person}", "login only at certain hours"),
    job("limits.set", "Limit memory and processor", "Of one person", 1, "limit what a person may use", "limit the memory of {person}", "memory limit for a person", "limit the processor of {person}", "how many programs may a person run"),
    job("limits.list", "Who uses how much", "And who has a limit", 0, "what does each person use", "show the limits of people", "who uses the most memory"),
    job("record.on", "Record what somebody types", "Over SSH, from the next login", 1, "record a person", "record what a person types", "record what {person} types", "record the sessions of {person}", "record what {person} does", "session recording"),
    job("record.list", "Recorded sessions", "", 0, "show recorded sessions", "list the recordings"),
    job("record.play", "Play a recorded session", "As text, or like a film", 0, "play a recorded session", "watch a recording"),
    job("env.set", "Set an environment variable", "For everybody, or one service", 1, "set an environment variable", "add an environment variable", "set an environment variable for {service}"),
], [
    job("twostep.list", "Who has two-step login", "", 0, "who has two-step login", "show two-step login"),
    job("twostep.off", "Turn two-step login off", "", 1, "turn off two-step login", "turn off two-step login for {person}", "somebody lost the phone for two-step login"),
    job("hours.list", "All login hours", "", 0, "show login hours", "who may log in when"),
    job("record.off", "Stop recording somebody", "", 1, "stop recording a person", "stop recording {person}"),
    job("env.list", "All environment variables", "", 0, "show environment variables", "list environment variables"),
    job("env.remove", "Remove an environment variable", "", 1, "remove an environment variable", "unset an environment variable"),
])

DIRECTORY = [
    job("ldapserver.setup", "Make your own user directory", "One list for many servers", 1, "set up a user directory", "set up an ldap server", "make this server the ldap server", "run my own user directory", "install openldap"),
    job("ldapserver.list", "People in your directory", "", 0, "people in the directory", "show the user directory", "list ldap people"),
    job("ldapserver.person", "Add a person to it", "", 1, "add a person to the directory", "add {person} to the directory", "new ldap person"),
    job("ldapserver.password", "New password in it", "", 1, "new password in the directory", "reset the ldap password of {person}"),
    job("ldapserver.member", "Its groups", "Put in, or take out", 1, "groups of the directory", "put somebody in a directory group", "new group in the directory"),
    job("ldapserver.remove", "Remove a person from it", "", 2, "remove a person from the directory", "remove {person} from the directory"),
    job("ldapserver.off", "Remove your directory", "", 2, "remove the user directory", "uninstall the ldap server"),
]
