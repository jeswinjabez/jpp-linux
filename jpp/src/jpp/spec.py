"""The j++ map: the areas, their screens, and every job j++ can do.

A job is job(action, name, short line, level, sentences...).
Level: 0 runs straight away, 1 asks before it starts, 2 deletes something for good, so it takes two steps. None of this stands on a screen.
The sentences are the plain-English ways to ask for it. A word in {} is a name to fill in,
like {person}; a word in () may be left out.
"""

from .spec_base import job, sub
from . import spec_daily as DAILY
from . import spec_one as ONE
from . import spec_databases as DB
from .spec_deep import APPS, DNS_MORE, FIREWALL_MORE, HEAT, JOBS_MORE, KEEP, KEEP_MORE, LOGS_MORE, NET, NET_MORE, SAFETY, SERVICES_MORE, START_MORE, USUAL_PROGRAMS, WAY_OUT
from .spec_extra import BASES, DIRECTORY, FILE_JOBS, LIMITS, SHARED, SITES, WILDCARD
from .spec_machines import MACHINES
from .spec_mail import MAIL
from .spec_monitor import MONITOR
from .spec_services import SERVICES

WEBSITES = {
    "name": "Websites",
    "items": "Sites \u00b7 HTTPS certificates \u00b7 WordPress \u00b7 From Git \u00b7 Domains \u00b7 Site logs",
    "top": ["sites.add", "web.restart", "sites.https", "web.errorlog", "sites.test"],
    "subs": [
        sub("Sites", "All sites \u00b7 Add \u00b7 Turn on or off \u00b7 Settings", [
            job("sites.all", "All sites", "Every site, on or off", 0, "show my sites", "list sites", "all sites", "my websites"),
            job("sites.add", "Add a site", "Name \u00b7 Domain \u00b7 Folder", 1, "add site", "add site {site}",
                "add site called {site}", "create a new website", "host a website"),
            job("sites.toggle", "Turn a site on or off", "Checked before it changes", 1, "turn a site on or off",
                "turn off site {site}", "turn on site {site}", "turn off {site} site", "turn on {site} site",
                "disable site {site}", "enable site {site}"),
            job("sites.folder", "Open the site's folder", "See and change the site's files", 0, "open site folder",
                "show files of site {site}", "open the folder of site {site}"),
            job("sites.settings", "Site settings", "Edit, checked before saving", 1, "site settings", "edit site {site}",
                "change settings of site {site}"),
            job("sites.logs", "Logs of one site", "Recent visits and errors", 0, "site logs", "website logs",
                "show logs for site {site}", "show errors for site {site}", "show errors for {site} site"),
            job("sites.test", "Test a site", "Does it load?", 0, "test a site", "test website {domain}", "check site {domain}",
                "is my site working", "does {domain} load"),
            job("sites.remove", "Remove a site", "Its files stay", 1, "remove a site", "delete site {site}",
                "delete {site} site", "remove website {site}"),
        ], [
            job("sites.copy", "Copy a site", "Same settings, new name", 1, "copy a site", "copy site {site} to {name}",
                "duplicate a site"),
            job("sites.protect", "Ask for a password on a site", "Name and password before it opens", 1,
                "password protect a site", "protect site {site} with password", "ask for a password on site {site}"),
            job("sites.pause", "Show a \"back soon\" page", "While you work on the site", 1, "maintenance page",
                "put site {site} in maintenance", "show a back soon page", "maintenance mode for site {site}"),
            job("sites.proxy", "Send a site to an app", "Like an app on port 3000", 1, "send a site to an app", "reverse proxy",
                "send {domain} to port {port}", "proxy {domain} to port {port}", "point site to app"),
            job("sites.php", "Let a site use PHP", "", 1, "let a site use php", "set up php for a site", "turn on php for site {site}", "enable php"),
            job("domains.site", "Which site uses a domain", "", 0, "which site uses {domain}",
                "which site has {domain}"),
        ]),
        sub("Web server", "Restart \u00b7 Status \u00b7 Check settings \u00b7 Error log", [
            job("web.status", "Status", "Running or not", 0, "web server status", "is nginx running", "nginx status"),
            job("web.restart", "Restart", "", 0, "restart the web server", "restart nginx"),
            job("web.stopstart", "Stop or start", "Turn the web server off or on", 1, "stop the web server", "start the web server",
                "turn off the web server", "turn on the web server"),
            job("web.reload", "Reload settings", "No downtime", 0, "reload web server", "reload nginx"),
            job("web.check", "Check settings for mistakes", "Changes nothing", 0, "check web server settings",
                "test nginx config", "check nginx"),
            job("web.edit", "Edit settings", "Checked before saving, with undo", 1, "edit web server settings", "edit nginx"),
            job("web.errorlog", "Error log", "Recent errors", 0, "web server errors", "site errors", "nginx errors"),
            job("web.install", "Install a web server", "nginx", 1, "install web server", "install nginx"),
        ], [
            job("web.boot", "Start with the server on or off", "", 1, "start web server at boot", "start nginx at boot"),
            job("web.upload", "Biggest upload allowed", "Like 100 MB", 1, "change upload size", "upload limit",
                "allow bigger uploads", "allow uploads of {size}"),
            job("web.headers", "Safer browser settings", "Security headers for all sites", 1, "security headers",
                "add security headers"),
            job("web.version", "Hide the web server's version", "", 1, "hide nginx version", "hide web server version"),
            job("web.remove", "Remove the web server", "Sites and their files stay", 1, "remove web server",
                "uninstall web server", "remove nginx", "uninstall nginx"),
        ]),
        sub("HTTPS certificates", "Free certificate \u00b7 Renew \u00b7 Expiry dates", [
            job("https.list", "All certificates", "With the day they expire", 0, "show certificates", "certificate expiry",
                "when does my certificate expire"),
            job("sites.https", "Get a free certificate", "Let's Encrypt", 1, "get https", "add https", "free certificate",
                "get certificate for {domain}", "get https for site {site}", "renew https for site {site}"),
            job("https.renew", "Renew now", "Only what is almost over", 1, "renew certificates", "renew certificate"),
            job("https.auto", "Automatic renewal on or off", "", 1, "automatic certificate renewal", "auto renew certificates",
                "turn on automatic renewal", "turn off automatic renewal"),
            job("https.test", "Test the renewal", "Nothing changes", 0, "test renewal", "test certificate renewal"),
            job("https.own", "Add your own certificate", "From a company or your IT team", 1, "add your own certificate",
                "use my own certificate", "install a certificate", "upload certificate"),
            job("https.force", "Always use HTTPS", "http goes to https by itself", 1, "always use https", "force https",
                "redirect http to https"),
            job("https.check", "Check any site's certificate", "Also on another server", 0, "check certificate",
                "check certificate of {domain}", "is the certificate of {domain} valid"),
        ], [
            job("https.selfsigned", "Make a test certificate", "Browsers will warn about it", 1, "make a test certificate",
                "self signed certificate"),
            job("https.request", "Ask a company for a certificate", "Makes the request file (CSR)", 1, "certificate request",
                "create a csr", "make a certificate request"),
            job("https.alert", "Warn before a certificate expires", "", 0, "certificate alerts", "expiry alerts",
                "warn me before my certificate expires"),
            job("https.revoke", "Revoke a certificate", "", 2, "revoke a certificate"),
            job("https.one", "When does a certificate expire", "One certificate, with its names", 0,
                "when does the certificate {domain} expire"),
            job("https.renewone", "Renew one certificate", "", 1, "renew certificate {domain}"),
            job("https.sites", "Sites that use a certificate", "", 0, "which sites use certificate {domain}"),
            WILDCARD,
        ]),
        sub("Domains", "Add \u00b7 Check DNS \u00b7 Send elsewhere", [
            job("domains.list", "Domains on this server", "", 0, "show domains", "domains on this server", "list domains"),
            job("domains.add", "Add a domain to a site", "", 1, "add a domain", "add domain {domain} to site {site}",
                "add domain {domain}"),
            job("domains.remove", "Remove a domain from a site", "", 1, "remove a domain", "remove domain {domain}"),
            job("domains.check", "Does a domain point here?", "", 0, "check domain", "does {domain} point here",
                "does domain point here", "check that {domain} points here", "check dns for {domain}"),
            job("domains.www", "www or no www", "One of them goes to the other", 1, "www or no www", "remove www", "add www"),
            job("domains.redirect", "Send a domain elsewhere", "", 1, "redirect a domain", "redirect {domain} to {url}",
                "send domain {domain} to {url}"),
            job("domains.subdomain", "Add a subdomain", "Like blog.example.com", 1, "add a subdomain", "subdomains",
                "add subdomain {domain}"),
            job("domains.lookup", "All DNS records of a domain", "Address, mail, text", 0, "dns records",
                "show dns records of {domain}"),
        ]),
        sub("Site logs", "Errors \u00b7 Visits \u00b7 Live log \u00b7 Search", [
            job("web.errorlog", "Recent errors", ""),
            job("sitelogs.access", "Recent visits", "", 0, "recent visits", "show visits", "access log"),
            job("sitelogs.live", "Live log", "New lines as they come", 0, "live site log", "watch site visits"),
            job("sitelogs.search", "Search", "", 0, "search site logs", "search site logs for {text}"),
            job("sitelogs.top", "Most visited pages", "", 0, "top pages", "most visited pages", "which pages are visited most"),
            job("sitelogs.visitors", "Busiest visitors", "By address", 0, "busiest visitors", "who visits my site most", "who visits my sites",
                "top visitors"),
            job("sitelogs.codes", "Errors by type", "404, 500 and others", 0, "errors by type", "site errors by type",
                "how many 404 errors"),
            job("sitelogs.days", "Visits per day", "", 0, "visits per day", "how many visits"),
        ], [
            job("sitelogs.save", "Save a copy of the logs", "To send or download", 0, "save site logs", "download site logs"),
            job("sitelogs.clean", "Delete old site logs", "", 2, "delete old site logs", "clean up site logs"),
            job("sitelogs.today", "Errors of a site today", "", 0, "errors of site {site} today",
                "site errors today"),
            job("sitelogs.visitor", "What one visitor did", "By address", 0, "what did visitor {ip} do",
                "visits from {ip}"),
        ]),
        *SITES,
    ],
    "more": [
        job("mail.setup", "Let this server send mail", "Through your mail provider", 1, "set up mail", "send mail from this server",
            "mail settings"),
        job("mail.test", "Send a test mail", "", 0, "send a test mail", "test mail"),
        job("mail.queue", "Mail that is waiting", "", 0, "mail queue", "show waiting mail"),
        job("mail.retry", "Send waiting mail again", "", 0, "send waiting mail again", "retry waiting mail"),
        job("mail.clear", "Delete all waiting mail", "", 2, "delete waiting mail", "clear the mail queue"),
        job("php.versions", "PHP versions", "", 0, "php versions", "which php version"),
        job("php.install", "Install PHP", "", 1, "install php"),
    ],
}

DATABASES = {
    "name": "Databases",
    "items": "Databases \u00b7 Access \u00b7 Backups \u00b7 Speed \u00b7 Settings \u00b7 Copies \u00b7 Redis",
    "top": ["db.backup", "db.create", "db.restore", "db.restart", "db.running"],
    "subs": [
        sub("Databases", "All \u00b7 Create \u00b7 Import \u00b7 Restart", [
            job("db.list", "All databases", "With their size", 0, "show my databases", "list databases", "all databases",
                "which database is the biggest", "database size"),
            job("db.create", "Create a database", "", 1, "create a database", "create database {database}",
                "create database called {database}", "new database {database}"),
            job("db.tables", "Open a database", "Its tables, and SQL", 0, "show tables", "show tables in {database}", "open a database",
                "open database {database}", "what is in database {database}"),
            job("db.import", "Import a file", ".sql or .sql.gz", 1, "import a database", "import {path} into {database}",
                "load a sql file"),
            job("db.export", "Export to a file", "", 0, "export a database", "export database {database}",
                "download database {database}"),
            job("db.console", "Type SQL yourself", "With the client program", 0, "query console", "sql console", "type sql yourself",
                "run sql"),
            job("db.restart", "Start, stop or restart", "The database server", 1, "restart the database", "restart database server",
                "stop the database server", "start the database server", "restart mariadb", "restart mysql",
                "restart postgresql"),
            job("db.install", "Install a database server", "MariaDB, PostgreSQL or Redis", 1, "install a database",
                "install database server", "install mariadb", "install mysql", "install postgresql", "install postgres",
                "install redis"),
        ], [
            job("db.copy", "Copy a database", "To try something safely", 1, "copy a database",
                "copy database {database} to {name}"),
            job("db.status", "Status and version", "", 0, "database status", "database version", "is the database running", "how long has the database been running", "which version of mariadb do i have", "which version of postgresql do i have"),
            job("db.logs", "Database log", "", 0, "database logs", "database errors"),
            job("db.drop", "Delete a database", "A backup is made first", 2, "delete a database", "delete database {database}",
                "drop database {database}"),
            job("dbtable.check", "Check and repair one table", "", 0, "repair a table", "check table {table}",
                "repair table {table}"),
            job("dbtable.export", "Export one table", "", 0, "export a table", "export table {table}"),
        ]),
        sub("Access", "Who's connected \u00b7 From other servers \u00b7 Make it safe", [
            job("db.connected", "Who is connected now", "", 0, "who is connected to the database", "database connections", "how many database connections are open", "which connections are idle", "from where do programs connect to the database"),
            job("db.remote", "Allow other servers to connect", "On or off", 1, "remote database access",
                "allow remote database access", "let other servers use the database"),
            job("db.whomay", "Who may connect, from where", "In plain words", 0, "who may connect to the database",
                "who may connect to postgresql", "from where may people connect to the database"),
            job("db.endconn", "End connections", "Of one user, or to one database", 1, "end a database connection", "end database connections",
                "end all connections to {database}", "end all connections of {dbuser}", "disconnect {dbuser} from the database", "disconnect a database user"),
            job("dblook.failed", "Failed logins at the databases", "Who, and from where", 0, "failed database logins",
                "wrong passwords in the database", "who failed to log in to the database"),
            job("db.secure", "Make the database server safe", "No test database, nobody without a password", 1, "make mariadb secure",
                "make postgresql secure", "make the database server safe", "mysql_secure_installation"),
        ]),
        sub("Backups", "Back up now \u00b7 Every night \u00b7 Restore", [
            job("db.backup", "Back up one database now", "", 0, "back up a database", "back up database {database}",
                "back up {database} database"),
            job("db.backupall", "Back up all databases now", "", 0, "back up all databases", "back up every database"),
            job("db.nightly", "Back up by itself", "Every night, or when you like", 1, "schedule database backups",
                "back up databases every night", "automatic database backup"),
            job("db.backups", "All database backups", "", 0, "show database backups", "list database backups"),
            job("db.restore", "Restore a database", "", 2, "restore {database} database", "restore a database", "restore database {database}"),
        ], [
            job("dbbackup.check", "Check a database backup", "Can it be read back?", 0, "check a database backup",
                "is my database backup ok"),
            job("dbbackup.remove", "Delete a database backup", "", 2, "delete a database backup"),
        ]),
        sub("Speed", "What's running \u00b7 Slow queries \u00b7 Tidy up", [
            job("db.busy", "How busy is it", "Connections, queries, memory", 0, "how busy is the database", "database load"),
            job("db.running", "What's running now", "And stop one", 0, "what is the database doing", "running queries",
                "show running queries", "stop a query", "queries that run longer than a minute", "stop a running query"),
            job("db.slow", "Slow queries", "", 0, "show slow queries", "slow queries", "open the slow query log"),
            job("db.slowlog", "Remember slow queries on or off", "", 1, "log slow queries", "turn on slow query log",
                "turn off slow query log"),
            job("db.check", "Check and repair tables", "", 1, "check database tables", "repair database", "repair tables",
                "check database for errors"),
            job("db.optimize", "Tidy up tables", "Gives space back", 1, "optimize database", "optimize tables", "vacuum database", "tidy up the database"),
            job("db.limit", "Most connections allowed", "", 1, "database connection limit", "change max connections",
                "too many connections", "most connections allowed to the database"),
        ]),
        DB.SETTINGS,
        *BASES[:2],
        DB.MOVING,
        DB.REDIS,
        *BASES[2:],
    ],
    "more": [
        job("db.remove", "Remove a database server", "The data stays", 1, "remove database server", "uninstall mariadb",
            "uninstall postgresql", "remove mariadb"),
    ],
}

FILES = {
    "name": "Shared files",
    "items": "Browse files \u00b7 Permissions \u00b7 Trash \u00b7 Network shares \u00b7 Compress",
    "top": ["files.open", "files.find", "perm.give", "shares.add", "zip.make"],
    "subs": [
        sub("Browse files", "Open \u00b7 Copy \u00b7 Move \u00b7 Rename \u00b7 Find \u00b7 Trash", [
            job("files.open", "Open a folder", "Ctrl+C, Ctrl+X and Ctrl+V work there", 0, "open a folder", "browse files", "show files",
                "show my files", "open folder {path}", "open {path}", "show files in {path}", "go to {path}"),
            job("files.new", "New file or folder", "", 0, "new file", "new folder", "create a folder", "create folder {path}",
                "create file {path}", "make a folder called {path}", "make a file called {path}"),
            job("files.copy", "Copy", "To another folder", 0, "copy a file", "copy a folder", "copy {path} to {to}"),
            job("files.move", "Move", "To another folder", 0, "move a file", "move a folder", "move {path} to {to}"),
            job("files.rename", "Rename", "", 0, "rename a file", "rename a folder", "rename {path} to {to}", "rename {path}"),
            job("files.trash", "Move to Trash", "You can get it back", 0, "delete a file", "delete a folder", "move {path} to trash",
                "delete {path}", "delete file {path}", "delete folder {path}"),
            job("files.find", "Find a file", "By part of its name", 0, "find {path}", "find a file", "find file {name}", "find file called {name}",
                "where is file {name}", "search for file {name}"),
            job("disks.biggest", "Folder size", "What takes the most room", 0, "what is filling the disk", "biggest folders",
                "folder size", "why is the disk full", "what is filling {path}", "how big is {path}", "size of {path}",
                "what takes the most space"),
        ], [
            job("files.edit", "Read or edit a file", "", 0, "edit a file", "edit {path}", "read a file", "show file {path}"),
            job("files.text", "Find text inside files", "", 0, "find text in files", "find {name} in {path}",
                "search inside files", "which file contains {name}"),
            job("files.big", "Biggest files", "", 0, "biggest files", "find big files", "large files", "find large files in {path}"),
            job("files.recent", "Files changed lately", "", 0, "recent files", "files changed today", "which files changed today",
                "what changed in {path}"),
            job("files.compare", "Compare two files", "", 0, "compare two files", "compare {path} with {to}",
                "difference between {path} and {to}"),
            job("files.link", "Make a shortcut (link)", "", 0, "make a link", "create a shortcut", "link {path} to {to}"),
            job("files.details", "Details of a file", "Size, owner, dates", 0, "file details", "details of {path}",
                "who owns {path}"),
            job("files.send", "Copy to another server", "", 1, "copy a file to another server", "send a file",
                "send {path} to {host}", "copy files to another server", "copy {path} to another server", "send {path} to another server",
                "copy {path} to {ip}", "copy {path} to server {host}"),
            job("files.download", "Get a file on your laptop", "Shows how", 0, "download a file", "download {path}",
                "upload a file", "how do i download a file"),
            *FILE_JOBS,
        ]),
        sub("Permissions", "Who can open it \u00b7 Let someone in \u00b7 Owner", [
            job("perm.show", "Who can open it", "", 0, "who can access {path}", "show permissions", "who can open {path}", "who can edit {path}",
                "who has access to {path}", "permissions of {path}", "who can open this folder"),
            job("perm.give", "Let a person or group in", "Read, or also change", 1, "let someone use a folder",
                "let {person} edit {path}", "give {person} read access to {path}", "let {person} read {path}", "let {person} open {path}",
                "give {person} access to {path}", "share folder {path} with {person}"),
            job("perm.take", "Take access away", "", 1, "take away access to a folder", "take away access of {person} to {path}",
                "remove access of {person} to {path}", "remove {person} from {path}"),
            job("perm.owner", "Change the owner", "", 1, "change owner", "change owner of {path} to {person}", "change owner of {path} to {to}", "make {to} the owner of {path}",
                "make {person} owner of {path}"),
            job("perm.private", "Make it private", "Only for its owner", 1, "make a folder private", "make {path} private"),
            job("perm.readonly", "Only reading for others", "The owner can change it", 1, "make a folder read only",
                "make {path} read only"),
            job("perm.run", "Let a script run", "", 1, "make a script executable", "make {path} executable", "let {path} run"),
            job("perm.web", "Right settings for a website", "The web server can read it", 1, "fix website permissions",
                "fix permissions of {path}", "fix permissions"),
        ]),
        sub("Trash", "Restore \u00b7 Show \u00b7 Empty", [
            job("trash.list", "What's in the Trash", "", 0, "show the trash", "what is in trash", "open trash"),
            job("trash.restore", "Put something back", "", 0, "restore a file", "restore file {name}", "restore {name}",
                "get {name} back", "undelete {name}"),
            job("trash.old", "Delete what is older than 30 days", "", 2, "clean up trash", "delete old trash"),
            job("trash.empty", "Empty the Trash", "", 2, "empty the trash"),
        ]),
        sub("Network shares", "Share a folder \u00b7 Who's connected \u00b7 Connect", [
            job("shares.list", "All shared folders", "", 0, "show shares", "list shared folders", "network shares"),
            job("shares.add", "Share a folder", "With Windows, Mac and Linux", 1, "share a folder", "share folder {path}", "share {path}", "share {path} with windows"),
            job("shares.stop", "Stop sharing a folder", "Its files stay", 1, "stop sharing a folder", "stop sharing {path}", "stop sharing {name}",
                "remove a share"),
            job("shares.who", "Who's connected", "", 0, "who is using the shares", "who is connected to shares"),
            job("shares.password", "Password for a person", "To open the shares", 1, "share password", "set share password for {person}",
                "add {person} to shares"),
            job("shares.mount", "Connect to a share elsewhere", "Another server or a NAS", 1, "connect to a share",
                "connect network drive", "mount a share", "connect to a nas"),
            job("shares.unmount", "Disconnect a share", "", 1, "disconnect a share", "disconnect network drive"),
            job("shares.nfs", "Share with Linux servers", "NFS", 1, "nfs share", "share {path} with nfs", "set up nfs"),
        ], [
            job("shares.change", "Change who can use a share", "", 1, "change who can use a share",
                "change share {name}"),
        ]),
        sub("Compress", "Zip \u00b7 Extract \u00b7 Look inside", [
            job("zip.make", "Zip a folder or file", "For Windows and Mac", 0, "zip a folder", "zip {path}", "zip folder {path}",
                "zip logs folder", "compress {path}", "compress a folder"),
            job("zip.tar", "Make a .tar.gz", "Keeps owners and rights", 0, "make a tar", "tar folder {path}", "make a tar of {path}"),
            job("zip.extract", "Extract", "zip, tar.gz and others", 0, "extract a file", "unzip a file", "unzip {path}",
                "extract {path}", "unpack {path}"),
            job("zip.look", "Look inside", "Without extracting", 0, "look inside a zip", "what is in {path}", "show contents of {path}"),
        ], [
            job("zip.into", "Extract to another folder", "", 0, "extract to another folder",
                "extract {path} in another folder"),
        ]),
        *SHARED,
    ],
    "more": [],
}

USERS = {
    "name": "Users",
    "items": "People \u00b7 Groups \u00b7 Admin rights \u00b7 Passwords \u00b7 Login keys \u00b7 Company login \u00b7 Roles",
    "top": ["pass.reset", "users.add", "users.lock", "admin.give", "keys.add"],
    "subs": [
        sub("People", "Add \u00b7 Lock or unlock \u00b7 Remove \u00b7 Who's logged in", [
            job("users.list", "All people", "With their groups and last login", 0, "show users", "all users", "list users", "all people"),
            job("users.add", "Add a person", "Name \u00b7 Password \u00b7 Admin or not", 1, "add a user", "add user {person}",
                "add user called {person}", "create an account for {person}", "new user {person}", "add {person} as user"),
            job("users.lock", "Lock or unlock", "Locked people can't log in", 1, "block {person} from logging in", "stop {person} from logging in", "lock a user", "lock {person}", "lock user {person}",
                "unlock user {person}", "unlock {person}", "disable user {person}", "enable user {person}",
                "lock account of {person}", "unlock account of {person}"),
            job("users.remove", "Remove a person", "Their files can stay", 1, "{person} left the company", "remove a user", "delete user {person}",
                "remove user {person}", "delete account of {person}"),
            job("users.who", "Who's logged in", "", 0, "who is logged in", "who's online", "logged in now", "who is on the server"),
            job("users.details", "Details of a person", "Groups, last login, password", 0, "user details", "show user {person}",
                "details of user {person}", "who is {person}"),
            job("users.edit", "Change name or shell", "", 1, "change full name", "change name of user {person}",
                "change shell of {person}", "change login shell"),
            job("users.logout", "Log someone out", "Their programs are closed", 1, "log someone out", "log out {person}",
                "log out user {person}", "kick {person}"),
        ], [
            job("users.expire", "Account that ends on a date", "For temporary people", 1, "temporary account",
                "account end date", "end account of {person} on {date}", "end the account of {person} on {date}"),
            job("users.idle", "Who never logged in", "Or not for 90 days", 0, "who never logged in", "unused accounts",
                "inactive users"),
            job("users.rename", "Change a login name", "", 1, "rename a user", "rename user {person} to {name}",
                "change login name of {person}"),
            job("users.many", "Add many people from a list", "One name per line", 1, "add many users", "add users from a list", "add many users from a list",
                "import users"),
        ]),
        sub("Groups", "Add a person \u00b7 Create \u00b7 Who is in it", [
            job("groups.list", "All groups", "And who is in them", 0, "show groups", "list groups", "all groups"),
            job("groups.join", "Add a person to a group", "", 1, "add someone to a group", "add {person} to group {group}",
                "add {person} to {group} group", "add {person} to {group}", "put {person} in group {group}"),
            job("groups.leave", "Take a person out of a group", "", 1, "kick {person} out of {group}", "take {person} out of {group}", "take someone out of a group",
                "remove {person} from group {group}", "remove {person} from {group} group", "remove {person} from {group}"),
            job("groups.add", "Create a group", "", 1, "create a group", "create group {group}", "create group called {group}",
                "new group {group}"),
            job("groups.show", "Who is in a group", "", 0, "who is in group {group}", "who is in a group", "show group {group}",
                "members of {group}"),
            job("groups.remove", "Remove a group", "The people stay", 1, "remove a group", "delete group {group}"),
        ], [
            job("groups.folders", "Folders a group can reach", "", 0, "folders of group {group}",
                "which folders can group {group} reach"),
            job("groups.rename", "Rename a group", "", 1, "rename a group", "rename group {group}"),
        ]),
        sub("Admin rights", "Who are admins \u00b7 Give \u00b7 Take away", [
            job("admin.list", "Who are admins", "", 0, "show admins", "who are the admins", "who is admin", "who can use sudo"),
            job("admin.give", "Make someone an admin", "", 1, "make someone an admin", "make {person} an admin",
                "give {person} admin rights", "give admin rights to {person}", "add {person} to admins", "give {person} sudo"),
            job("admin.take", "Take admin rights away", "", 1, "take admin rights away", "take admin rights from {person}",
                "remove admin rights of {person}", "remove {person} from admins"),
            job("admin.one", "Allow just one admin command", "Like restarting nginx", 1, "allow one admin command",
                "let {person} run one command as admin", "let {person} restart {service}"),
            job("admin.rules", "All admin rules", "From the sudo files", 0, "show admin rules", "sudo rules", "show sudoers"),
            job("admin.log", "What admins did", "", 0, "what did admins do", "sudo log", "admin log"),
        ], [
            job("admin.can", "What a person may do as admin", "", 0, "what may {person} do",
                "what can {person} do as admin"),
        ]),
        sub("Passwords", "Reset \u00b7 Rules \u00b7 Too old", [
            job("pass.reset", "Reset a password", "", 1, "reset a password", "reset {person} password",
                "reset password of {person}", "change password of {person}", "change {person} password", "new password for {person}",
                "forgot password"),
            job("pass.mine", "Change my own password", "", 0, "change my password", "my password"),
            job("pass.force", "New password at next login", "", 1, "new password at next login",
                "make {person} change password", "expire password of {person}"),
            job("pass.age", "How long a password lasts", "For one person", 1, "password expiry", "how long a password lasts",
                "password of {person} never expires"),
            job("pass.rules", "Password rules", "Length and characters", 1, "password rules", "minimum password length",
                "strong passwords"),
            job("pass.tries", "Lock after wrong passwords", "", 1, "lock after wrong passwords", "lock after failed logins"),
            job("pass.check", "Who has no password", "Or an old one", 0, "who has no password", "old passwords",
                "check passwords"),
        ]),
        sub("Login keys", "Add a key \u00b7 Show \u00b7 Password login off", [
            job("keys.list", "Whose keys are here", "", 0, "show login keys", "show keys of {person}", "list ssh keys", "login keys"),
            job("keys.add", "Add a key", "So no password is needed", 1, "add a login key", "add a key for {person}", "add ssh key",
                "add key to {person}"),
            job("keys.remove", "Remove a key", "", 1, "remove a login key", "remove key of {person}"),
            job("keys.make", "Make my own key", "To log in to other servers", 0, "make a login key", "create ssh key", "make a key"),
            job("ssh.password", "Password login on or off", "Only keys, or passwords too", 1, "turn off ssh passwords", "turn off password login",
                "turn on password login", "password login", "only allow login keys"),
        ], [
            job("keys.whose", "Who a login key is for", "And when it was used last", 0, "whose key is it",
                "when was the key of {person} used"),
            job("keys.finger", "Fingerprint of a login key", "", 0, "fingerprint of a login key",
                "key fingerprint of {person}"),
        ]),
        sub("Company login", "Join a domain \u00b7 Who may log in \u00b7 Test", [
            job("ldap.status", "Is it connected?", "", 0, "company login status", "is this server joined to the domain",
                "domain status", "ldap status"),
            job("ldap.join", "Join Active Directory", "Windows domain logins", 1, "join active directory", "join the company domain",
                "join domain {domain}", "connect to active directory", "set up company login"),
            job("ldap.connect", "Connect to an LDAP server", "OpenLDAP and others", 1, "connect to ldap", "set up ldap",
                "ldap login"),
            job("ldap.allow", "Who may log in", "People or groups", 1, "who from the company may log in",
                "allow company group {group}", "let company people log in"),
            job("ldap.test", "Test a person", "Does the directory know them?", 0, "test company login", "test company user {person}",
                "look up company user {person}"),
            job("ldap.refresh", "Get changes now", "Forgets what it remembered", 0, "refresh company logins", "clear login cache"),
            job("ldap.leave", "Leave the domain", "", 1, "leave the domain", "disconnect ldap", "leave active directory"),
        ], [
            *DIRECTORY,
        ]),
        sub("Roles", "Who may do what \u00b7 Give a role", [
            job("roles.list", "Who has which role", "", 0, "who has which role", "show roles", "list roles"),
            job("roles.give", "Give a role", "To a person or a group", 1, "let group {group} only look", "let {group} group only look", "give a role", "give {person} role {role}",
                "make {person} an operator", "make {person} a viewer", "give a role to a group",
                "give group {group} role {role}", "give role {role} to {person}", "give role {role} to group {group}"),
            job("roles.take", "Take a role away", "", 1, "take a role away", "remove role of {person}"),
            job("roles.about", "What each role may do", "", 0, "what may each role do", "about roles"),
        ], [
            job("roles.who", "Who has a role", "", 0, "who has role {role}"),
        ]),
        LIMITS,
    ],
    "more": [],
}

CONTAINERS = {
    "name": "Containers",
    "items": "Running apps \u00b7 Start and stop \u00b7 App logs \u00b7 Images \u00b7 App groups \u00b7 App data \u00b7 Swarm",
    "top": ["apps.restart", "apps.logs", "apps.new", "apps.update", "apps.use"],
    "subs": [
        sub("Running apps", "All apps \u00b7 Start a new app \u00b7 Details", [
            job("apps.list", "All apps", "Running or not", 0, "show apps", "which apps are running", "list containers",
                "show containers", "running containers"),
            job("apps.new", "Start a new app", "Image \u00b7 Port \u00b7 Folder", 1, "start a new app", "run a new container",
                "new container", "run container from {image}", "start a new app from {image}"),
            job("apps.details", "Details of an app", "Ports, folders, address", 0, "app details", "details of app {app}",
                "show app {app}"),
            job("apps.use", "Memory and processor per app", "", 0, "which app uses the most memory", "app memory",
                "container stats", "how busy are the apps", "how much memory do my apps use", "an app uses too much memory"),
            job("apps.shell", "Go inside an app", "Type exit to come back", 0, "open a shell in an app", "go inside app {app}",
                "shell in container {app}"),
            job("apps.files", "Copy a file in or out", "", 0, "copy a file into an app", "copy a file out of an app"),
            job("apps.remove", "Remove an app", "Its image and data stay", 1, "remove an app", "remove app {app}", "delete app {app}",
                "remove container {app}"),
            job("apps.install", "Install Docker or Podman", "", 1, "install docker", "install podman", "install containers"),
        ], [
            job("apps.ports", "Ports of an app", "", 0, "ports of app {app}", "which ports does app {app} use"),
        ]),
        sub("Start and stop", "Restart \u00b7 Stop \u00b7 Start \u00b7 With the server", [
            job("apps.restart", "Restart an app", "", 0, "restart an app", "restart app {app}", "restart {app} app",
                "restart container {app}"),
            job("apps.stop", "Stop an app", "", 1, "stop an app", "stop app {app}", "stop {app} app", "stop container {app}"),
            job("apps.start", "Start an app", "", 0, "start an app", "start app {app}", "start {app} app", "start container {app}"),
            job("apps.boot", "Start with the server on or off", "", 1, "start app at boot", "start app {app} at boot",
                "restart app automatically"),
            job("apps.why", "Why did an app stop?", "", 0, "why did an app stop", "why did app {app} stop", "app crashed"),
            job("apps.docker", "Restart Docker itself", "All apps stop for a moment", 1, "restart docker"),
            job("apps.state", "Running and stopped", "Services and containers", 0, "what is stopped", "stopped apps", "show stopped apps", "which apps are stopped", "which apps have stopped"),
        ]),
        sub("App logs", "Recent \u00b7 Live \u00b7 Errors \u00b7 Search", [
            job("apps.logs", "Recent", "", 0, "app logs", "show logs of app {app}", "show logs for {app} app",
                "logs of container {app}"),
            job("apps.live", "Live", "New lines as they come", 0, "live app log", "follow logs of app {app}"),
            job("apps.errors", "Only errors", "", 0, "app errors", "show errors of app {app}", "show app errors"),
            job("apps.search", "Search", "", 0, "search app logs", "search app logs for {text}"),
            job("apps.events", "What happened today", "Starts, stops and crashes", 0, "app events", "what happened to the apps today"),
        ]),
        sub("Images", "Update an app \u00b7 Download \u00b7 Clean up", [
            job("images.list", "All images", "With their size", 0, "show images", "list images"),
            job("images.pull", "Download an image", "", 0, "download an image", "download image {image}", "download {image} image",
                "pull {image}"),
            job("apps.update", "Update an app", "New image, same settings", 1, "update an app", "update app {app}", "update {app} app",
                "update container {app}", "update mongodb"),
            job("images.remove", "Remove an image", "", 1, "remove an image", "delete image {image}"),
            job("images.clean", "Clean up unused images", "", 1, "clean up images", "clean up old images", "remove unused images"),
            job("images.build", "Make an image from a folder", "With a Dockerfile", 1, "build an image", "build image from {path}"),
            job("images.save", "Save an image to a file", "For a server without internet", 0, "save an image", "export an image"),
            job("images.load", "Load an image from a file", "", 0, "load an image", "import an image"),
        ], [
            job("images.apps", "Apps that use an image", "", 0, "which apps use image {image}",
                "apps of image {image}"),
            job("images.size", "Size of an image", "", 0, "size of image {image}", "how big is image {image}"),
        ]),
        sub("App groups", "All \u00b7 Start \u00b7 Stop \u00b7 Update", [
            job("compose.list", "All app groups", "From compose files", 0, "show app groups", "docker compose projects",
                "list compose"),
            job("compose.up", "Start a group", "", 1, "start an app group", "docker compose up", "start compose {path}"),
            job("compose.down", "Stop a group", "Data stays", 1, "stop an app group", "docker compose down"),
            job("compose.update", "Update a group", "New images, then restart", 1, "update an app group", "docker compose pull"),
            job("compose.logs", "Logs of a group", "", 0, "app group logs", "docker compose logs"),
            job("compose.edit", "Edit a compose file", "Checked before saving", 1, "edit a compose file"),
        ], [
            job("compose.restart", "Restart a group", "All its apps", 1, "restart an app group",
                "restart compose group {name}"),
        ]),
        sub("App data", "All \u00b7 Back up \u00b7 Networks", [
            job("volumes.list", "All app data", "Volumes and their size", 0, "show app data", "show volumes", "docker volumes"),
            job("volumes.backup", "Back up app data", "To a file", 0, "back up app data", "back up volume {volume}"),
            job("volumes.restore", "Put app data back", "From a backup", 2, "restore app data", "restore volume {volume}"),
            job("volumes.remove", "Delete app data", "", 2, "delete app data", "delete volume {volume}"),
            job("appnet.list", "App networks", "Which apps can talk", 0, "app networks", "docker networks"),
            job("appnet.add", "Make an app network", "", 1, "create an app network", "create a docker network", "create docker network {name}"),
            job("apps.space", "Room used by apps", "", 0, "how much space do apps use", "docker disk use"),
        ], [
            job("volumes.size", "Size of app data", "", 0, "size of volume {volume}", "how big is volume {volume}"),
            job("volumes.apps", "Apps that use app data", "", 0, "which apps use volume {volume}"),
        ]),
        sub("Kubernetes", "Install \u00b7 Apps \u00b7 Servers", [
            job("kube.status", "Servers and state", "", 0, "kubernetes status", "show kubernetes", "show kubernetes servers", "k3s status", "kubernetes nodes"),
            job("kube.apps", "Apps in Kubernetes", "", 0, "show apps in kubernetes", "kubernetes apps", "list deployments", "show pods"),
            job("kube.run", "Run an app in Kubernetes", "Image \u00b7 Port \u00b7 Copies", 1, "run an app in kubernetes", "start an app in kubernetes", "run {image} in kubernetes", "deploy an app to kubernetes"),
            job("kube.scale", "More or fewer copies", "", 1, "scale an app in kubernetes", "scale {name} in kubernetes", "more copies of an app in kubernetes"),
            job("kube.logs", "Log of an app", "", 0, "log of an app in kubernetes", "logs of {name} in kubernetes", "kubernetes logs"),
            job("kube.events", "What's wrong in Kubernetes", "", 0, "what is wrong in kubernetes", "kubernetes problems", "kubernetes events"),
            job("kube.setup", "Install Kubernetes", "k3s, on this server", 1, "install kubernetes", "set up kubernetes", "install k3s", "set up a kubernetes cluster"),
            job("kube.invite", "Add a server", "", 1, "add a server to kubernetes", "add {server} to kubernetes", "add a node to kubernetes"),
        ], [
            job("kube.apply", "Use a file (YAML)", "", 1, "apply a file in kubernetes", "use a yaml file in kubernetes", "apply {path} in kubernetes", "kubectl apply"),
            job("kube.update", "New version of an app", "", 1, "update an app in kubernetes", "update {name} in kubernetes"),
            job("kube.back", "Go back to the version before", "", 1, "go back to the version before in kubernetes", "roll back an app in kubernetes"),
            job("kube.restart", "Restart an app in it", "", 1, "restart an app in kubernetes", "restart {name} in kubernetes"),
            job("kube.shell", "Go inside an app in it", "", 0, "go inside an app in kubernetes", "open a shell in {name} in kubernetes"),
            job("kube.remove", "Remove an app from it", "", 1, "remove an app from kubernetes", "delete {name} from kubernetes", "delete an app in kubernetes"),
            job("kube.pause", "Pause a server, or go on", "Its apps move away", 1, "pause a server of kubernetes", "drain a kubernetes node", "drain a server of kubernetes"),
            job("kube.drop", "Take a server out", "", 2, "take a server out of kubernetes", "remove a server from kubernetes", "remove a node from kubernetes"),
            job("kube.join", "Work for another Kubernetes", "With its address and token", 1, "join kubernetes", "join a kubernetes cluster", "work for another kubernetes"),
            job("kube.uninstall", "Remove Kubernetes", "", 2, "remove kubernetes", "uninstall kubernetes", "uninstall k3s"),
        ]),
        sub("Swarm", "Docker on several servers as one", [
            job("swarm.status", "Servers and state of the swarm", "", 0, "swarm status", "show the swarm", "docker swarm status", "show the servers of the swarm"),
            job("swarm.apps", "Apps in the swarm", "", 0, "show apps in the swarm", "swarm apps", "docker services"),
            job("swarm.run", "Run an app in the swarm", "Image \u00b7 Port \u00b7 Copies", 1, "run an app in the swarm", "start an app in the swarm", "run {image} in the swarm"),
            job("swarm.scale", "How many copies of an app", "", 1, "scale an app in the swarm", "scale {name} in the swarm", "more copies of an app in the swarm"),
            job("swarm.logs", "Log of an app in the swarm", "", 0, "log of an app in the swarm", "logs of {name} in the swarm"),
            job("swarm.update", "New version of an app in the swarm", "", 1, "update an app in the swarm", "update {name} in the swarm"),
            job("swarm.setup", "Set up a swarm", "Starts with this server", 1, "set up a swarm", "install docker swarm", "start a swarm", "create a swarm"),
            job("swarm.invite", "Add a server to the swarm", "", 1, "add a server to the swarm", "add {server} to the swarm"),
        ], [
            job("swarm.restart", "Restart an app in the swarm", "", 1, "restart an app in the swarm", "restart {name} in the swarm"),
            job("swarm.stack", "Run a compose file in it", "", 1, "run a compose file in the swarm", "run {path} in the swarm", "deploy a stack"),
            job("swarm.unstack", "Remove a compose file from it", "", 1, "remove a compose file from the swarm", "remove a stack"),
            job("swarm.remove", "Remove an app from the swarm", "", 1, "remove an app from the swarm", "delete {name} from the swarm"),
            job("swarm.pause", "Pause a server of the swarm", "Its apps move away", 1, "pause a server of the swarm", "drain a server of the swarm"),
            job("swarm.drop", "Take a server out of the swarm", "", 1, "take a server out of the swarm", "remove a server from the swarm"),
            job("swarm.join", "Join a swarm", "With its address and token", 1, "join a swarm", "join the swarm of another server"),
            job("swarm.leave", "Leave the swarm", "", 2, "leave the swarm", "end the swarm", "remove the swarm"),
        ]),
    ],
    "more": [],
}

NETWORKING = {
    "name": "Networking",
    "items": "IP address \u00b7 Server name \u00b7 DNS \u00b7 Ports \u00b7 Test a connection \u00b7 Many servers",
    "top": ["net.port", "net.ip", "net.ping", "net.fixed", "servers.run"],
    "subs": [
        sub("IP address", "Current \u00b7 Fixed or automatic \u00b7 Gateway", [
            job("net.ip", "Current addresses", "", 0, "what is my ip", "my ip", "show ip", "ip address", "show ip address"),
            job("net.fixed", "Fixed or automatic address", "Goes back by itself if it fails", 1, "fixed ip address",
                "static ip", "set a fixed ip", "change ip address to {ip}", "change my ip address", "automatic ip address",
                "use dhcp"),
            job("net.links", "Network cards", "On or off, connected or not", 0, "network cards", "show network cards",
                "is the cable connected"),
            job("net.routes", "Gateway", "The way to other networks", 0, "gateway", "show routes", "what is my gateway"),
            job("net.public", "Public address", "How the internet sees it", 0, "public ip", "what is my public ip"),
            job("net.card", "Turn a card on or off", "", 1, "turn off network card", "turn on network card",
                "restart network card"),
            job("net.restart", "Restart the network", "", 1, "restart the network", "restart networking"),
        ], [
            job("net.cardip", "Addresses of one card", "", 0, "addresses of a network card"),
            job("net.cardspeed", "Speed and errors of a card", "", 0, "speed of the network card",
                "network card errors", "is the network cable ok"),
            job("net.owner", "Who owns an address", "Asks the registry of all addresses", 0, "who owns {ip}",
                "whois {ip}", "who is {ip}"),
        ]),
        sub("Server name", "Current \u00b7 Change \u00b7 Known names", [
            job("net.hostname", "Current name", "", 0, "server name", "what is the server name", "hostname"),
            job("net.rename", "Change the server name", "", 1, "rename the server", "rename server to {host}",
                "change server name to {host}", "change hostname", "set hostname to {host}"),
            job("hosts.list", "Names this server knows", "The hosts file", 0, "show hosts file", "known names", "show known names"),
            job("hosts.add", "Add a name for an address", "", 1, "add a host name", "add host {host} with address {ip}",
                "add to hosts file"),
            job("hosts.remove", "Remove a name", "", 1, "remove a host name", "remove host {host}"),
        ]),
        sub("DNS", "Look up \u00b7 Servers \u00b7 Change", [
            job("net.dns", "DNS servers in use", "", 0, "dns servers", "show dns", "which dns servers are used"),
            job("net.lookup", "Look up a name", "", 0, "look up a name", "look up {host}", "lookup {host}", "dns lookup",
                "what is the address of {host}"),
            job("net.setdns", "Change the DNS servers", "", 1, "change dns servers", "use dns server {ip}", "set dns to {ip}"),
            job("net.testdns", "Test the DNS servers", "Do they answer, how fast", 0, "test dns", "is dns working"),
            job("net.flushdns", "Forget old answers", "", 0, "clear dns cache", "flush dns"),
        ], [
            job("net.lookupat", "Look up with one DNS server", "", 0, "look up {host} with dns server {ip}",
                "ask dns server {ip}"),
            job("net.dropdns", "Stop using a DNS server", "", 1, "remove a dns server", "remove dns server {ip}"),
        ]),
        sub("Ports", "Which app uses it \u00b7 Open ports \u00b7 Test one", [
            job("net.ports", "Open ports", "And which app listens", 0, "show open ports", "show ports", "which ports are open",
                "what is listening"),
            job("net.port", "Which app uses a port", "", 0, "what is using port", "what is using port {port}",
                "which app uses port {port}", "who uses port {port}", "is port {port} in use"),
            job("net.testport", "Test a port elsewhere", "Can this server reach it?", 0, "test a port",
                "test port {port} on {host}", "is port {port} open on {host}", "can i reach {host} on port {port}"),
            job("net.freeport", "Free a port", "Stops the app that uses it", 1, "free a port", "free port {port}",
                "stop app on port {port}"),
            job("net.connected", "Who is connected now", "By address", 0, "who is connected", "show connections",
                "network connections"),
        ], [
            job("net.porthere", "Test a port of this server", "", 0, "does port {port} answer",
                "test port {port} here", "test my port {port}"),
        ]),
        sub("Test a connection", "Ping \u00b7 Route \u00b7 Speed", [
            job("net.ping", "Ping", "Does it answer?", 0, "ping", "ping {host}", "check connection", "check connection to {host}",
                "can i reach {host}"),
            job("net.route", "The way to a server", "Where does it stop?", 0, "trace route", "traceroute {host}",
                "show the way to {host}"),
            job("sites.test", "Test a website", ""),
            job("net.speed", "Download speed", "", 0, "how fast is the internet", "speed test", "download speed", "test speed"),
            job("net.use", "Traffic per card", "Since the last start", 0, "network traffic", "how much traffic", "network use"),
            job("net.all", "Check everything at once", "Card, gateway, DNS, internet", 0, "check my network",
                "check the network", "is the internet working"),
        ]),
        sub("Many servers", "Run on all \u00b7 Check all \u00b7 Update all \u00b7 Add", [
            job("servers.list", "All servers", "", 0, "show my servers", "list servers", "all servers"),
            job("servers.add", "Add a server", "", 1, "add a server", "add server {host}"),
            job("servers.check", "Check all", "Disk, memory, services, updates", 0, "check all servers", "health of all servers", "check server {server}",
                "are all servers ok"),
            job("servers.run", "Run a command on many", "", 1, "run a command on all servers", "run {text} on all servers",
                "run {text} on servers", "run {text} on every server", "run {text} on {server}", "run {text} on (server) {server} (servers)"),
            job("servers.update", "Install updates on many", "", 1, "patch every server", "update every server", "update all servers", "install updates on all servers",
                "patch all servers", "update server {server}", "install updates on {server}", "update {server} servers"),
            job("servers.schedule", "Updates by themselves", "On all servers, at a fixed time", 1, "schedule updates on all servers",
                "automatic updates on all servers"),
            job("servers.copy", "Copy a file to many", "", 1, "copy a file to all servers", "copy {path} to all servers", "copy {path} to {server}",
                "copy {path} to server {server}"),
            job("servers.service", "Restart a service on many", "", 1, "restart a service on all servers",
                "restart {service} on all servers", "restart {service} on {server}"),
        ], [
            job("servers.login", "Log in to one", "", 0, "log in to a server", "log in to {host}", "connect to server {host}"),
            job("servers.key", "Set up login without password", "", 1, "login without password to a server",
                "send my key to {host}"),
            job("servers.groups", "Put servers in groups", "Like web or test", 0, "server groups", "group servers"),
            job("servers.past", "Earlier runs", "What happened on each server", 0, "earlier server runs", "server run history"),
            job("servers.remove", "Remove a server from the list", "", 1, "remove a server", "remove server {host}"),
            job("servers.waiting", "Updates waiting on one", "", 0, "updates waiting on {server}",
                "which updates does server {server} need"),
        ]),
    ],
    "more": [],
}

SECURITY = {
    "name": "Security",
    "items": "Firewall \u00b7 Remote login \u00b7 Who logged in \u00b7 Break-in protection \u00b7 Security updates \u00b7 History \u00b7 Checks",
    "top": ["fw.open", "sec.failed", "fw.block", "updates.security", "audit.show"],
    "subs": [
        sub("Firewall", "Open or close a port \u00b7 Block an address \u00b7 On or off", [
            job("fw.show", "What the firewall lets in", "", 0, "show the firewall", "firewall status", "firewall rules",
                "which ports are open in the firewall", "is the firewall on"),
            job("fw.open", "Open a port", "Like 443, or: website", 1, "open port {port} in the firewall", "allow {port} through the firewall", "allow port {port} in the firewall", "open a port", "open port {port}", "allow port {port}",
                "open website port", "open firewall for {port}", "open port {port} for {ip}"),
            job("fw.close", "Close a port", "Never your SSH port", 1, "close a port", "close port {port}", "block port {port}"),
            job("fw.block", "Block an address", "", 1, "block an address", "block {ip}", "block ip {ip}", "ban {ip}"),
            job("fw.allow", "Always allow an address", "", 1, "allow an address", "allow {ip}", "allow ip {ip}", "trust {ip}", "always allow {ip}", "let {ip} in"),
            job("fw.delete", "Delete a rule", "", 1, "delete a firewall rule", "remove firewall rule",
                "unblock {ip}"),
            job("fw.toggle", "Turn the firewall on or off", "Remote login stays open", 1, "turn on the firewall",
                "turn off the firewall", "enable firewall", "disable firewall", "firewall on or off"),
            job("fw.log", "What was blocked", "", 0, "what did the firewall block", "firewall log", "blocked connections"),
        ], [
            job("fw.words", "What a rule does", "In plain words", 0, "what does a firewall rule do",
                "explain a firewall rule"),
            job("fw.pause", "Turn a rule on or off", "It stays in the list", 1, "turn off a firewall rule",
                "turn on a firewall rule", "pause a firewall rule"),
            job("fw.edit", "Change a rule", "", 1, "change a firewall rule", "edit a firewall rule"),
        ]),
        sub("Remote login", "Status \u00b7 Password login \u00b7 Who may log in", [
            job("sec.ssh", "Status", "And what is allowed", 0, "ssh status", "remote login status", "is ssh safe", "ssh settings"),
            job("ssh.password", "Password login on or off", "", 1),
            job("ssh.root", "Login as root on or off", "", 1, "turn off root login", "turn on root login", "root login"),
            job("ssh.who", "Who may log in", "Only some people or groups", 1, "who may log in", "limit remote login",
                "only let {person} log in"),
            job("ssh.port", "Change the port", "The old one stays until you say so", 1, "change ssh port", "change ssh port to {port}"),
            job("ssh.idle", "Log out people who do nothing", "", 1, "log out idle people", "ssh timeout", "automatic logout"),
            job("ssh.restart", "Restart remote login", "You stay connected", 0, "restart ssh", "restart remote login"),
            job("ssh.finger", "Fingerprint of this server", "To check it is the right one", 0, "ssh fingerprint",
                "server fingerprint"),
        ]),
        sub("Who logged in", "Now \u00b7 Recent \u00b7 Failed", [
            job("users.who", "Logged in now", ""),
            job("sec.last", "Recent logins", "", 0, "show last logins", "who logged in", "recent logins", "who logged in yesterday",
                "who logged in today", "login history", "last logins"),
            job("sec.failed", "Failed logins", "", 0, "who tried to log in", "failed logins", "wrong passwords", "who failed to log in"),
            job("sec.person", "Logins of one person", "", 0, "logins of {person}", "when did {person} log in",
                "last login of {person}"),
            job("sec.attackers", "Who tries to break in", "By address", 0, "who tried to break in", "break in attempts",
                "attacks"),
        ], [
            job("sec.address", "Logins from an address", "Good ones and failed ones", 0, "logins from {ip}",
                "who logged in from {ip}", "login attempts of {ip}"),
        ]),
        sub("Break-in protection", "Status \u00b7 Blocked \u00b7 Unblock", [
            job("ban.status", "Status", "", 0, "break-in protection status", "fail2ban status", "is fail2ban running"),
            job("ban.install", "Turn it on", "Blocks after wrong passwords", 1, "protect against break-ins", "install fail2ban",
                "turn on break-in protection", "block break-ins", "stop break-ins"),
            job("ban.list", "Blocked addresses", "", 0, "who is blocked", "blocked addresses", "banned addresses"),
            job("ban.free", "Unblock an address", "", 0, "unban an address", "unban {ip}", "let {ip} in again"),
            job("ban.rules", "How strict", "Tries and how long", 1, "how strict is break-in protection", "fail2ban settings"),
            job("ban.trust", "Never block an address", "Like your office", 1, "never block an address", "never block {ip}"),
        ], [
            job("ban.why", "Why an address is blocked", "", 0, "why is {ip} blocked"),
            job("ban.longer", "Block an address for longer", "", 1, "block {ip} for longer", "ban {ip} longer"),
        ]),
        sub("Security updates", "Install now \u00b7 Automatic \u00b7 Waiting", [
            job("updates.secwait", "Security updates waiting", "", 0, "are there security updates", "security updates waiting",
                "show security updates"),
            job("updates.security", "Install security updates now", "", 1, "install security updates", "security updates"),
            job("updates.auto", "Install them automatically", "On or off", 1, "automatic updates", "automatic security updates",
                "turn on automatic updates", "turn off automatic updates", "install updates every night", "install updates automatically",
                "update by itself"),
            job("updates.history", "What was installed when", "", 0, "update history", "what was installed", "recently installed updates"),
            job("updates.reboot", "Is a restart needed?", "", 0, "is a restart needed", "do i need to reboot"),
        ], [
            job("updates.what", "What an update changes", "And which holes it closes", 0,
                "what does update {package} change", "what changes in {package}", "changelog of {package}"),
            job("updates.one", "Install one update", "", 1, "update only {package}", "update package {package}",
                "install only update {package}"),
        ]),
        sub("History", "What was done \u00b7 By whom \u00b7 Undo", [
            job("history.show", "What I did in j++", "With the real commands", 0, "show history", "history", "what did i do"),
            job("history.undo", "Undo the last change", "", 1, "undo", "undo the last change"),
            job("history.pick", "Undo an older change", "", 1, "undo an older change", "undo something else"),
            job("audit.show", "Who changed what", "Everybody, for this server", 0, "who did what", "who changed the settings", "who changed what", "audit log", "show audit log",
                "who did this"),
            job("audit.person", "Changes by one person", "", 0, "changes by {person}", "what did {person} do",
                "what did {person} change"),
            job("audit.save", "Save the log to a file", "For a report", 0, "save the audit log", "export audit log"),
            job("audit.send", "Send logs to a log server", "", 1, "send logs to a log server", "send logs to another server", "stop sending logs", "central logging", "syslog server"),
        ]),
        sub("Checks", "Security check \u00b7 Open to everybody", [
            job("check.all", "Security check", "The common weak spots", 0, "security check", "is my server safe", "check security"),
            job("check.open", "Files everybody can change", "", 0, "files everybody can change", "world writable files"),
            job("check.root", "Programs that run as admin", "For anybody (setuid)", 0, "setuid programs", "programs that run as admin"),
            job("check.changed", "Changed program files", "Different from the package", 0, "changed program files",
                "check system files", "were system files changed"),
        ]),
    ],
    "more": [
    ],
}

UPKEEP = {
    "name": "Upkeep",
    "items": "Services \u00b7 Processes \u00b7 Disks and swap \u00b7 Updates and sources \u00b7 Scheduled jobs \u00b7 Backups and snapshots "
             "\u00b7 Logs \u00b7 Alerts",
    "top": ["services.restart", "services.wrong", "disks.free", "updates.install", "backup.now"],
    "subs": [
        sub("Services", "Restart \u00b7 What's wrong? \u00b7 Logs \u00b7 All", [
            job("services.all", "All services", "Pick one for its actions", 0, "show services", "list services", "all services",
                "show service {service}"),
            job("services.restart", "Restart", "", 0, "restart a service", "restart {service}", "restart service {service}"),
            job("services.stop", "Stop", "Until you start it again", 1, "stop a service", "stop {service}", "stop service {service}", "turn off {service}"),
            job("services.start", "Start", "", 0, "start a service", "start {service}", "start service {service}", "turn on {service}"),
            job("services.boot", "Start with the server on or off", "", 1, "start at boot", "start {service} at boot",
                "start service at boot", "do not start {service} at boot"),
            job("services.logs", "Service logs", "", 0, "service logs", "show logs for {service}", "logs of {service}",
                "show log for service {service}"),
            job("services.failed", "Failed services", "", 0, "failed services", "which services have failed", "show failed services"),
            job("services.wrong", "What's wrong?", "Finds the cause and offers a fix", 0, "what's wrong", "what is wrong",
                "find problems", "something is broken", "help me fix it", "fix problems", "show errors"),
        ], [
            job("services.reload", "Reload settings", "Without stopping", 0, "reload a service", "reload {service}"),
            job("services.make", "Make a service of a program", "Runs by itself, also after a restart", 1, "make a service",
                "run a program at boot", "create a service", "keep a program running"),
            job("services.settings", "See or edit a service", "With undo", 1, "edit a service", "edit service {service}"),
            job("services.slowboot", "What makes starting slow", "", 0, "why is starting slow", "slow boot", "boot time"),
            job("services.unmake", "Remove a service you made", "", 1, "remove a service", "remove service {service}"),
            job("services.status", "Status of a service", "Since when, memory, last lines", 0, "status of {service}",
                "status of service {service}", "is {service} running", "{service} status"),
            job("services.check", "Test the settings of a service", "Nothing changes", 0,
                "test settings of {service}", "check settings of {service}", "check config of {service}"),
            job("services.clear", "Clear the failed mark", "", 0, "clear the failed mark",
                "clear failed mark of {service}"),
        ]),
        sub("Processes", "Top by memory \u00b7 Top by CPU \u00b7 Close one", [
            job("proc.cpu", "Top by CPU", "", 0, "what is using the most cpu", "top cpu", "show processes by cpu", "cpu"),
            job("proc.mem", "Top by memory", "", 0, "what is using the most memory", "show memory", "top memory", "memory status",
                "memory", "why is the memory full"),
            job("proc.find", "Find a program", "", 0, "find a process", "find process {name}"),
            job("proc.close", "Close a program", "One that hangs, or isn't needed", 1, "close a process", "end task {name}", "end a task", "close program {name}", "stop process {name}",
                "kill process {name}"),
            job("proc.kill", "Force close", "Unsaved work is lost", 1, "force close process", "force kill", "force close {name}"),
            job("proc.person", "Programs of one person", "", 0, "programs of {person}", "what is {person} running"),
            job("proc.nice", "Give a program less priority", "", 1, "slow down a process", "lower priority", "less priority"),
        ], [
            job("proc.files", "Files a program has open", "", 0, "open files of a program", "which program uses {path}",
                "who uses file {path}"),
            job("proc.tree", "Which program started which", "", 0, "process tree"),
            job("proc.about", "Details of a program", "", 0, "details of program {name}", "details of a program"),
        ]),
        sub("Disks and swap", "Free space \u00b7 Biggest folders \u00b7 Add a disk", [
            job("disks.free", "Free space per disk", "", 0, "how much space is left", "is there enough free space", "disk space", "free space", "show disk", "how much disk space is free",
                "disk use"),
            job("disks.biggest", "Biggest folders", ""),
            job("disks.clean", "Make room", "Old packages, logs and caches", 1, "make room on the disk", "free up space",
                "clean up the disk", "clean up"),
            job("disks.list", "Disks and partitions", "", 0, "show disks", "partitions", "disks and partitions", "list disks"),
            job("disks.add", "Add a new disk", "Everything on it is erased", 2, "add a new disk", "format a disk", "add disk"),
            job("disks.mount", "Connect or disconnect a disk", "", 1, "connect a disk", "disconnect a disk", "mount a disk",
                "unmount a disk", "remove a usb disk"),
            job("disks.grow", "Use a bigger disk fully", "After you made the VM's disk bigger", 1, "make the disk bigger",
                "resize the disk", "grow the disk", "extend the disk", "use the whole disk", "use the bigger disk", "i made the disk bigger", "grow the root partition"),
            job("disks.health", "Disk health", "", 0, "disk health", "is my disk ok", "check disk health"),
        ], [
            job("disks.swap", "Swap size and use", "", 0, "swap", "show swap"),
            job("disks.setswap", "Add or resize swap", "", 1, "increase swap", "more swap", "add swap", "resize swap", "change swap size"),
            job("disks.busy", "How busy the disks are", "", 0, "how busy is the disk", "disk speed", "disk activity"),
            job("disks.inodes", "Room for more files", "Too many small files", 0, "too many files", "inodes"),
            job("disks.fsck", "Check a disk for errors", "And repair them", 1, "check a disk for errors",
                "repair a disk", "check file system"),
            job("disks.format", "Erase a disk or partition", "", 2, "erase a disk", "erase a partition",
                "make a usb disk empty"),
            job("disks.swaptoggle", "Turn swap on or off", "Until the next restart", 1, "turn off swap",
                "turn on swap"),
        ]),
        sub("Updates and sources", "Install all \u00b7 Waiting \u00b7 Add software", [
            job("updates.check", "Updates waiting", "Looks for new ones first", 0, "check updates", "show updates", "updates waiting",
                "any updates", "are there updates"),
            job("updates.install", "Install all updates", "", 1, "install updates", "install all updates", "update everything",
                "update the server"),
            job("updates.add", "Install software", "", 0, "install software", "install package", "install {package}",
                "install package {package}"),
            job("updates.remove", "Remove software", "", 1, "remove software", "uninstall {package}", "remove package {package}",
                "remove software {package}"),
            job("updates.find", "Find software", "", 0, "find software", "search software", "search package {name}",
                "find software for {text}"),
            job("updates.installed", "What's installed", "", 0, "installed software", "what's installed", "show installed",
                "is {package} installed"),
            job("updates.sources", "Software sources", "", 0, "software sources", "show sources"),
            job("updates.clean", "Clean up old packages", "", 1, "clean up packages", "clean up old packages", "autoremove"),
        ], [
            job("updates.addsource", "Add a software source", "", 1, "add a software source", "add a repository"),
            job("updates.dropsource", "Turn a source on or off", "", 1, "turn off a software source", "turn on a software source"),
            job("updates.hold", "Keep one version", "No updates for one package", 1, "hold a package", "keep version of {package}",
                "do not update {package}", "do not update {package}"),
            job("updates.about", "About a package", "", 0, "about package {package}", "package details", "version of {package}"),
            job("updates.owner", "Which package a file is from", "", 0, "which package is {path} from", "which package has {path}", "package of a file"),
            job("updates.repair", "Repair broken packages", "", 1, "repair packages", "fix broken packages"),
            job("updates.testsource", "Test a software source", "", 0, "test a software source",
                "does the software source work"),
            job("updates.removesource", "Remove a software source", "", 1, "remove a software source", "delete a software source"),
            job("updates.files", "Files of a package", "", 0, "files of package {package}",
                "what did package {package} install"),
            job("updates.service", "Service of a package", "", 0, "service of package {package}"),
        ]),
        sub("Scheduled jobs", "Add \u00b7 Run now \u00b7 Last result", [
            job("jobs.list", "All jobs", "With the next and last run", 0, "show jobs", "show scheduled jobs", "scheduled jobs", "cron jobs", "timers",
                "list cron jobs"),
            job("jobs.add", "Add a job", "What and when", 1, "add a job", "schedule a job", "add a cron job", "run {text} every night",
                "run {text} every day", "run {text} every hour", "run {text} every week"),
            job("jobs.run", "Run a job now", "", 0, "run a job now", "run job {job} now", "run job {job}"),
            job("jobs.toggle", "Turn a job on or off", "", 1, "turn off a job", "turn on a job", "pause job {job}",
                "turn off job {job}", "turn on job {job}"),
            job("jobs.result", "Last result of a job", "", 0, "job result", "did job {job} work", "log of job {job}"),
            job("jobs.failed", "Jobs that failed", "", 0, "failed jobs", "which jobs failed"),
            job("jobs.edit", "Change when a job runs", "", 1, "change a job", "change when job {job} runs"),
            job("jobs.remove", "Remove a job", "", 1, "remove a job", "delete job {job}"),
        ]),
        sub("Backups and snapshots", "Back up now \u00b7 Restore \u00b7 Every night", [
            job("backup.new", "Set up a backup", "Folders \u00b7 When \u00b7 Where", 1, "set up a backup", "add a backup",
                "back up every night", "back up {path} every night"),
            job("backup.now", "Back up now", "", 0, "back up now", "run a backup", "back up {path}", "back up the server"),
            job("backup.list", "All backups", "With date and size", 0, "show my backups", "list backups", "when was the last backup", "did the backup work last night", "how big are the backups"),
            job("backup.restore", "Restore", "Everything or one file", 1, "restore a backup", "restore from backup",
                "restore {path} from backup"),
            job("backup.away", "Also copy to another server", "", 1, "copy backups to another server", "offsite backup",
                "remote backup"),
            job("backup.check", "Test a backup", "Can it be read back?", 0, "test a backup", "check backups", "is my backup ok"),
            job("snap.make", "Take a snapshot", "Before a risky change", 0, "take a snapshot", "make a snapshot",
                "take a snapshot before updating"),
            job("snap.back", "Go back to a snapshot", "", 1, "go back to a snapshot", "restore snapshot", "show snapshots"),
        ], [
            job("backup.fetch", "Get backups from another server", "For a new server, when the old one is gone", 1, "get backups from another server",
                "get backups from {host}", "restore from another server"),
            job("backup.remove", "Stop a backup", "Old files stay", 1, "remove a backup", "stop a backup"),
            job("backup.old", "Delete old backups", "", 2, "delete old backups", "clean up backups"),
            job("backup.copies", "Kept copies of a backup", "And all snapshots", 0, "show kept copies",
                "all snapshots", "which copies are kept"),
            job("backup.size", "Size and date of a backup", "", 0, "size of a backup", "how big is my backup"),
            job("backup.export", "Copy a backup elsewhere", "To another disk", 1, "copy a backup to another disk",
                "copy backup to a usb disk"),
            job("backup.unfile", "Restore a file made by hand", "", 1, "restore a backup made by hand"),
            job("backup.delete", "Delete one backup", "", 2, "delete one backup", "delete a snapshot"),
        ]),
        sub("Logs", "Errors today \u00b7 Search \u00b7 Live \u00b7 Report", [
            job("logs.errors", "Recent errors", "Without the harmless ones", 0, "recent errors", "show errors from today", "errors today",
                "show error log"),
            job("logs.live", "Live log", "New lines as they come", 0, "live logs", "live log", "follow the log"),
            job("services.logs", "Logs for one service", ""),
            job("logs.search", "Search logs", "", 0, "search the logs", "search logs for {text}", "find {text} in the logs"),
            job("logs.boot", "Logs since the last start", "", 0, "logs since boot", "boot log", "logs since last start"),
            job("logs.kernel", "Kernel and hardware messages", "", 0, "kernel messages", "hardware messages"),
            job("logs.time", "Logs around a time", "What happened at 14:30?", 0, "what happened at {time}", "logs around a time"),
            job("report.create", "Create a report", "One file with the logs an expert needs", 0, "create a report", "make a report",
                "report for an expert", "error report", "collect logs"),
        ], [
            job("logs.size", "Room used by logs", "And how long they stay", 1, "delete old logs", "log size", "how big are the logs", "clean up logs",
                "how long are logs kept"),
            job("logs.around", "Logs around one line", "A minute before and after", 0, "log lines around a moment"),
        ]),
        sub("Alerts", "Set up \u00b7 Now \u00b7 The last day", [
            job("alerts.current", "Alerts now", "", 0, "show alerts", "alerts", "current alerts"),
            job("alerts.setup", "Warn me when something is wrong", "By mail or in a chat", 1, "email me when the disk is full", "mail me when a service stops", "send me a mail when something is wrong", "tell me when something is wrong", "email me when a service stops", "set up alerts", "send alerts to telegram", "send alerts to slack", "send alerts to teams", "send alerts to a chat", "warn me",
                "send me alerts", "alert me when the disk is full", "turn on monitoring", "alert me when a service stops"),
            job("alerts.rules", "What to watch", "Limits, websites, services", 0, "alert rules", "change alert limits",
                "watch website {url}", "watch {url}", "what is watched", "tell me when replication stops", "tell me when a query takes too long", "tell me when the database has too many connections", "tell me when a backup fails", "tell me when {service} stops", "tell me when the disk is full"),
            job("alerts.test", "Send a test alert", "", 0, "test alert", "send a test alert"),
            job("alerts.past", "Earlier alerts", "", 0, "earlier alerts", "alert history", "past alerts"),
            job("alerts.day", "The last day in a picture", "Disk, memory and CPU", 0, "how was the server last night",
                "last day", "show monitoring", "cpu history", "memory history"),
            job("alerts.pause", "Pause alerts", "While you work on it", 0, "pause alerts", "stop alerts for {n} hours",
                "turn alerts on again", "no alerts for {n} hours"),
            job("services.wrong", "What's wrong?", "Finds common problems and offers a fix"),
        ], [
            job("alerts.seen", "Mark as seen", "The box isn't red for it any more", 0, "mark as seen",
                "mark alert as seen", "i saw the alert"),
            job("alerts.mute", "Mute for an hour", "", 1, "mute alert", "mute for an hour", "mute the alert"),
        ]),
    ],
    "more": [
        job("sys.time", "Date and time", "", 0, "check time", "time", "date and time", "what time is it", "time zone"),
        job("sys.zone", "Change the time zone", "", 1, "change time zone", "set time zone to {zone}"),
        job("sys.sync", "Set the clock by itself", "On or off", 1, "sync the clock", "clock is wrong", "time sync"),
        job("sys.syncnow", "Set the clock right now", "", 0, "set the clock now", "sync the clock now"),
        job("sys.timeservers", "Time servers used", "", 0, "time servers", "which time servers are used"),
        job("sys.reboot", "Restart the server", "Now or later", 1, "reboot", "reboot tonight", "reboot at {time}", "restart the computer", "restart server", "reboot server", "reboot the server",
            "restart the server at {time}"),
        job("sys.poweroff", "Shut down the server", "", 1, "shut down server", "turn off server", "power off"),
        job("sys.cancel", "Cancel a planned restart", "", 0, "cancel restart", "cancel shutdown"),
        job("sys.hardware", "Hardware", "", 0, "hardware", "show hardware", "how much memory does it have"),
        job("sys.kernel", "System version", "Debian and kernel", 0, "kernel version", "debian version", "which linux is this",
            "system version"),
        job("sys.language", "Language of the server", "", 1, "change language", "locale", "language"),
        job("sys.message", "Message at login", "What people read when they log in", 1, "login message", "message of the day",
            "change login message"),
    ],
}

for _area, _subs in ((CONTAINERS, APPS), (NETWORKING, NET), (SECURITY, SAFETY), (UPKEEP, KEEP), (MONITOR, HEAT)):
    _area["subs"] += _subs
for _area, _screen, _jobs in ((NETWORKING, "DNS", DNS_MORE), (SECURITY, "Firewall", FIREWALL_MORE), (UPKEEP, "Services", SERVICES_MORE), (UPKEEP, "Scheduled jobs", JOBS_MORE), (UPKEEP, "Logs", LOGS_MORE)):
    next(s for s in _area["subs"] if s["name"] == _screen)["more"] += _jobs
for _screen, _jobs in DB.MORE.items():
    next(s for s in DATABASES["subs"] if s["name"] == _screen)["more"] += _jobs
next(s for s in FILES["subs"] if s["name"] == "Browse files")["more"] += DB.FILE_JOBS
for _screen, _jobs in (("Disks and swap", DB.DISK), ("Updates and sources", [DB.DEB_FILE, USUAL_PROGRAMS]), ("Kernel and Debian", START_MORE)):
    next(s for s in UPKEEP["subs"] if s["name"] == _screen)["more"] += _jobs
next(s for s in NETWORKING["subs"] if s["name"] == "Test a connection")["more"].append(DB.HEADERS)
next(s for s in NETWORKING["subs"] if s["name"] == "IP address")["more"] += WAY_OUT
NETWORKING["more"] += NET_MORE
UPKEEP["more"] += KEEP_MORE


# ---------- the home screen: seven boxes, and Favorites (favorites.py) ----------
# A box holds screens and topics. A topic is an area with screens of its own, like Websites in "Apps and websites".

def pull(area, *names):
    """Take these screens out of a list, to put them in a box."""
    found = [next(s for s in area["subs"] if s["name"] == n) for n in names]
    area["subs"] = [s for s in area["subs"] if s not in found]
    return found


def loose(area, *actions):
    """Take these jobs out of the More of an area."""
    found = [next(o for o in area["more"] if o["action"] == a) for a in actions]
    area["more"] = [o for o in area["more"] if o not in found]
    return found


def box(name, items, top, cards, more=()):
    """cards: screens and topics, in the order of the screen."""
    for topic in cards:
        if "subs" in topic:
            topic["inside"] = name
    return {"name": name, "items": items, "top": top, "cards": cards, "subs": [c for c in cards if "options" in c], "more": list(more)}


next(s for s in WEBSITES["subs"] if s["name"] == "Web server")["more"] += loose(WEBSITES, "php.versions", "php.install")
MAIL["subs"].append(sub("Sending only", "Let this server send mail \u00b7 Test \u00b7 Waiting", loose(WEBSITES, "mail.setup", "mail.test", "mail.queue", "mail.retry", "mail.clear")))
next(s for s in DATABASES["subs"] if s["name"] == "Database server")["options"] += loose(DATABASES, "db.remove")
BASICS = sub("Server basics", "Restart \u00b7 Shut down \u00b7 Time \u00b7 Language",
             loose(UPKEEP, "sys.reboot", "sys.poweroff", "sys.cancel", "sys.time", "sys.zone", "sys.hardware", "sys.kernel", "sys.language"), UPKEEP["more"])
UPKEEP["more"] = []
BASICS["more"] += [DB.RESTARTS, DB.REPORT, *DB.SHELL_JOBS]

BASICS["more"].insert(0, job("sys.uptime", "Uptime", "How long the server has been running", 0, "uptime", "how long has the server been running", "how long is the server on", "since when is the server running", "show the uptime", "when was the server started"))
BROWSER = sub("Browser", "Open a website, in this window", [
    job("browser.open", "Browser", "Open a website, in this window", 0, "browser", "open the browser", "open a browser", "start the browser", "open a website in the browser", "browse the internet", "surf the web", "open {url}", "browse {url}", "browse to {url}", "browser {url}", "visit {url}",
        "open website {url}", "go to website {url}", "show {url} in the browser")])
BROWSER["direct"] = True        # the card starts its job, there is no screen in between

LIVE = sub("Live view", "What uses the server right now \u00b7 End a task", [
    job("proc.top", "Live view", "CPU, memory and disk of every program, right now", 0, "live view", "live health", "live processes", "live data", "task manager", "open the task manager", "what is using the server right now",
        "what takes the most cpu right now", "live cpu usage", "watch the processes")])
LIVE["direct"] = True

BOXES = [
    box("Keep it running", "Live view \u00b7 Services \u00b7 Logs \u00b7 Updates \u00b7 Jobs \u00b7 Alerts \u00b7 Monitoring",
        ["logs.errors", "services.restart", "services.wrong", "updates.install", "sys.reboot"],
        [LIVE] + pull(UPKEEP, "Services", "Logs", "Processes", "Updates and sources", "Scheduled jobs", "Alerts") + [MONITOR, BASICS] + pull(UPKEEP, "Kernel and Debian")),
    box("People and access", "People \u00b7 Groups \u00b7 Admin rights \u00b7 Passwords \u00b7 Login keys \u00b7 Roles", USERS["top"], USERS["subs"], USERS["more"]),
    box("Apps and websites", "Websites \u00b7 Databases \u00b7 Containers \u00b7 Kubernetes \u00b7 Mail \u00b7 Browser", ["sites.add", "db.create", "apps.new", "web.restart", "db.backupall"],
        [WEBSITES, DATABASES, CONTAINERS] + pull(CONTAINERS, "Kubernetes") + [MAIL, BROWSER]),
    box("Files and storage", "Files \u00b7 Shares \u00b7 Disks \u00b7 Backups \u00b7 Snapshots", ["files.open", "disks.free", "backup.now", "shares.add", "files.find"],
        pull(FILES, "Browse files", "Permissions", "Trash", "Network shares", "Compress", "Sync and cloud") + pull(UPKEEP, "Disks and swap", "Backups and snapshots", "Encrypted backups", "RAID and volumes") + FILES["subs"], FILES["more"]),
    box("Network", "Address \u00b7 DNS \u00b7 Ports \u00b7 Wi-Fi \u00b7 VPN \u00b7 Local network", NETWORKING["top"],
        pull(NETWORKING, "IP address", "Server name", "DNS", "Ports", "Test a connection", "Wi-Fi", "Cards and routes", "Traffic") + pull(SERVICES, "VPN") + [SERVICES], NETWORKING["more"]),
    box("Security", SECURITY["items"], SECURITY["top"], SECURITY["subs"], SECURITY["more"]),
    box("Machines", "Virtual machines \u00b7 Small Linux systems \u00b7 Many servers", MACHINES["top"], MACHINES["subs"] + pull(NETWORKING, "Many servers"), MACHINES["more"]),
]
assert not UPKEEP["subs"] + NETWORKING["subs"], "every screen has a box"

AREAS = []                      # the boxes, each with its topics after it
for _box in BOXES:
    AREAS.append(_box)
    for _topic in _box["cards"]:
        if "subs" in _topic:
            _topic["cards"] = _topic["subs"]
            AREAS.append(_topic)
for _area in AREAS:
    _area.setdefault("inside", "")
    for _screen in _area["subs"]:
        for _new in (DAILY, ONE):
            _screen["options"] += _new.ON.get(_screen["name"], [])
            _screen["more"] += _new.MORE.get(_screen["name"], [])
BY_NAME = {a["name"]: a for a in AREAS}


def belongs(area, name):
    """Is this area the one with that name, or a topic in that box?"""
    return name in (area["name"], area["inside"])


def every():
    """(area, screen name, job) for every job on every screen, in order."""
    for a in AREAS:
        for s in a["subs"]:
            for o in s["options"] + s["more"]:
                yield a, s["name"], o
        for o in a["more"]:
            yield a, "More", o


JOBS, PHRASES = {}, {}
for _area, _screen, _job in every():
    if _job["action"] not in JOBS or _job["say"]:
        JOBS[_job["action"]] = _job
    if _job["say"]:
        PHRASES[_job["action"]] = [*_job["say"], *(p for more in (DB.SAYINGS, DAILY.SAYINGS, ONE.SAYINGS) for p in more.get(_job["action"], ()) if p not in _job["say"] and p not in ONE.MOVED.get(_job["action"], ()))]


# ---------- Settings: the icon in the line at the top ----------
# No box of its own on the home screen. Every job in it also has its place in a box, here they stand together like in the
# settings of any computer, with how it is set now on the card (settings.py).

def group(name, line, jobs):
    """jobs: "sys.zone=Time zone; ...": the jobs of a screen, with a shorter name where it needs one."""
    pairs = [j.partition("=") for j in jobs.split(";")]
    return sub(name, " \u00b7 ".join(line.split("|")), [{**JOBS[a], "label": called or JOBS[a]["label"]} for a, _, called in pairs])


SETTINGS = {"name": "Settings", "items": "System \u00b7 Network \u00b7 People \u00b7 Time \u00b7 Power \u00b7 Updates", "top": ["set.about", "sys.zone", "net.fixed", "updates.auto", "sys.reboot"], "more": [], "inside": "", "subs": [
    group("System", "About|Processor|Memory|Version|Name", "set.about;sys.hardware=Processor and memory;sys.kernel=Debian and kernel;net.rename=Server name;sys.uptime=Running for;temp.show;sys.message;debian.upgrade=Next Debian version"),
    group("Devices", "Disks|USB|Printers|Graphics", "set.devices;usb.list;disks.list=Disks;net.links;gpu.show;printer.list=Printers;ups.show;modules.list=Drivers;usb.block"),
    group("Network and internet", "Address|DNS|Wi-Fi|Proxy|VPN", "net.ip=IP address;net.fixed=Fixed or automatic;net.setdns=DNS servers;wifi.connect=Wi-Fi;net.card=Cards on or off;proxy.use=Proxy;net.ipv6=IPv6;vpn.join=VPN;hosts.list=Known names"),
    group("People and login", "People|Admins|Passwords|Keys", "users.list=People;admin.list=Admins;pass.mine=My password;pass.rules;pass.tries;keys.list=Login keys;ssh.password=Login with a password;twostep.on;ssh.idle"),
    group("Time and language", "Time zone|Clock|Language|Keyboard", "sys.time;sys.zone=Time zone;sys.sync;sys.timeservers=Time server;sys.language=Language;sys.formats;sys.keyboard=Keyboard"),
    group("Power and start", "Restart|Shut down|Sleep|Power button", "sys.reboot=Restart;sys.poweroff=Shut down;sys.cancel=Planned restart;power.button=Power button;power.lid;power.sleep=Sleep;boot.target=Text or desktop;boot.wait=Start menu waits;kernel.choose=Kernel"),
    group("Storage", "Free space|Make room|Swap|Logs", "disks.free=Free space;disks.clean;disks.setswap=Swap;logs.size;trash.old=Old files in the Trash;disks.mount;quota.set;backup.new=Backups"),
    group("Programs", "Installed|Add|Remove|Usual programs", "updates.installed=Installed;updates.add;updates.remove;default.programs;services.boot=Start by themselves;updates.sources;updates.hold;updates.clean"),
    group("Updates", "Waiting|By themselves|History", "updates.check;updates.install;updates.auto=Install by themselves;updates.reboot;updates.history=Last updates;own.update=Update j++;own.version=About j++"),
    group("Notifications", "Mail or chat|What to watch|Pause", "alerts.setup=Alerts by mail or chat;alerts.rules;alerts.pause;alerts.test;alerts.past;report.daily"),
    group("Protection", "Firewall|Remote login|Break-ins", "fw.toggle=Firewall;sec.ssh=Remote login;ssh.root=Login as root;ssh.port=Port of remote login;ban.status=Break-in protection;ban.rules=How strict it is;virus.auto=Look for viruses;look.toggle=Look-only mode;check.all"),
    group("Advanced", "Kernel|Variables|Limits", "kernel.settings;env.list;shell.path;shell.umask;limits.set=Limits of a person;services.limit=Limits of a service;logrot.list;own.send=j++ settings to another server"),
]}
SETTINGS["cards"] = SETTINGS["subs"]
AREAS.append(SETTINGS)
BY_NAME["Settings"] = SETTINGS

# Words that mean the same thing when typed. The first word is the one j++ uses.
SYNONYMS = {
    "stop": ["stop", "pause", "halt", "end", "turnoff", "disable"],
    "start": ["start", "run", "launch", "begin", "turnon", "enable"],
    "restart": ["restart", "bounce"],
    "show": ["show", "list", "display", "see", "view", "what", "whats", "which", "tell"],
    "remove": ["remove", "delete", "uninstall", "erase", "drop", "rid"],
    "add": ["add", "create", "new", "make", "register"],
    "change": ["change", "modify", "adjust", "set"],
    "allow": ["allow", "permit", "let"],
    "folder": ["folder", "folders", "directory", "directories", "dir"],
    "file": ["file", "files", "document", "documents"],
    "install": ["install", "setup"],
    "site": ["site", "sites", "website", "websites", "web", "webpage"],
    "service": ["service", "services", "daemon", "daemons"],
    "memory": ["memory", "ram", "mem"],
    "disk": ["disk", "disks", "storage", "drive", "drives"],
    "log": ["log", "logs", "journal"],
    "error": ["error", "errors", "failures", "problem", "problems", "wrong"],
    "failed": ["failed", "fail", "failing"],
    "update": ["update", "updates", "upgrade", "upgrades", "patch", "patches"],
    "process": ["process", "processes", "program", "programs"],
    "job": ["job", "jobs", "task", "tasks", "cron", "cronjob", "cronjobs"],
    "schedule": ["schedule", "scheduled", "plan", "planned"],
    "user": ["user", "users", "people", "person", "account", "accounts", "someone", "somebody", "employee", "colleague"],
    "group": ["group", "groups", "team", "teams"],
    "admin": ["admin", "admins", "administrator", "administrators", "sudo"],
    "password": ["password", "passwords", "passphrase"],
    "key": ["key", "keys"],
    "login": ["login", "logins", "logon"],
    "port": ["port", "ports"],
    "ip": ["ip", "address", "addresses"],
    "database": ["database", "databases", "db", "schema"],
    "app": ["app", "apps", "application", "applications", "container", "containers"],
    "image": ["image", "images"],
    "server": ["server", "servers", "machine", "machines"],
    "certificate": ["certificate", "certificates", "cert", "certs", "https", "ssl", "tls"],
    "firewall": ["firewall", "ufw"],
    "backup": ["backup", "backups"],
    "alert": ["alert", "alerts", "notification", "notifications", "notify", "warn"],
    "biggest": ["biggest", "largest", "big", "large", "bigger", "huge"],
    "automatic": ["automatic", "automatically", "auto"],
    "share": ["share", "shares", "shared", "sharing", "samba", "smb"],
    "compress": ["compress", "zip"],
    "extract": ["extract", "unzip", "unpack", "untar"],
    "visit": ["visit", "visits", "visited", "visitor", "visitors"],
    "cpu": ["cpu", "processor"],
    "mail": ["mail", "mails", "email", "emails", "e-mail"],
    "use": ["use", "using", "uses", "used", "usage"],
    "network": ["network", "networking", "networks"],
    "ssh": ["ssh", "sshd"],
    "block": ["block", "ban", "deny"],
    "clean": ["clean", "cleanup", "tidy"],
    "restore": ["restore", "recover"],
    "copy": ["copy", "duplicate", "clone"],
}
