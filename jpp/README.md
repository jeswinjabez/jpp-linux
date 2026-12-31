# j++

A plain-English home screen for Debian servers, right in the terminal.

Say what you need in plain English ("add a user called anita", "back up the database every night", "why is the disk full") and j++ walks you through the steps. It shows exactly what will happen before anything changes, and most changes can be undone. Any Linux command still runs as it is. No AI, just matching of words, so it works offline and gives the same answer every time.

## Install

On Debian 12 or 13, copy this line into the terminal:

```
sudo apt update && sudo apt install -y wget && wget -nv -O- https://raw.githubusercontent.com/jeswinjabez/jpp-linux/main/install.sh | sh
```

Then type `j++`. It is free, and it gets the newest release. The same line later brings j++ up to date.

- **Windows:** j++ runs in WSL, the Linux inside Windows. Open PowerShell, type `wsl --install -d Debian`, restart Windows if it asks you to, open Debian from the Start menu, and paste the line there.
- **Mac:** use a virtual machine with Debian 13, for example with the free app UTM. Paste the line there.
- **Ubuntu:** 24.04 or newer can install it with the same line. j++ is made for Debian and only tested there, so some jobs may not work.
- **"sudo: command not found":** type `su -` and the password of root. Then paste the line without the two words `sudo`.
- **By hand:** download the `.deb` file from the [newest release](https://github.com/jeswinjabez/jpp-linux/releases/latest), then `sudo apt install ./` and the name of the file.

j++ looks after the Linux that it is installed in. In WSL or a virtual machine that is not Windows or macOS itself. [install.sh](../install.sh) shows what the line does.

Open j++ on every login (optional):

```
sudo mkdir -p /etc/jpp && sudo touch /etc/jpp/autostart
```

Remove it: `sudo apt remove jpp`

![The home screen of j++ in PuTTY](docs/home.png)

## What it can do

The home screen has seven boxes, and Favorites as the eighth. Type `A` and Enter for the whole list in plain English: pick a line, and j++ shows everything that job needs to know in one short form. Or click with the right mouse button on a site, a person, a file or a service, and pick from what you can do with it.

| Box | For example |
|---|---|
| **Keep it running** | Services and their limits, processes, logs, updates (also by themselves), jobs on a schedule or when a file changes, alerts by mail or chat, a newer Debian, kernels, clock, language, restart. **Monitoring:** graphs over months for this and other servers, are the websites up and how fast, routers and switches (SNMP), Grafana, the logs of all servers in one place, temperature, battery (UPS) |
| **People and access** | People, groups, admins, roles (admin, operator, viewer), login keys, password rules, who logged in, two-step login, login hours, limits, company login (LDAP and Active Directory), and a directory of your own |
| **Apps and websites** | **Websites:** add, copy, pause and remove sites, HTTPS certificates that renew themselves, passwords, redirects, an app behind a site, PHP, who visits. WordPress and Nextcloud in one step, sites from Git, fast copies of pages. nginx and Apache. **Databases:** MariaDB, PostgreSQL and Redis: install, start and stop, back up, restore, go back to a minute, copy, move to another server, sizes, slow questions, health and advice, every setting in plain words, encryption, live copies on other servers, swapping the main server and its copy, and clusters where another server goes on by itself (Galera, Patroni). Moving from MariaDB to PostgreSQL, from SQL Server and into the cloud. MongoDB, CouchDB and others in Docker. **Containers and Kubernetes:** Docker apps: start, update (also by themselves), logs, data and its backups, several apps together. Ready-made apps from a list. Change the ports, folders and limits of an app, health checks, private images, a registry of your own, a search for known security holes. Kubernetes and Docker Swarm, for apps on several servers. **Mail server:** mailboxes, more addresses, spam, mail in the browser, what was sent and received, and what to enter at your domain so that others take your mail |
| **Files and storage** | Browse, copy, move, rename, trash, search, compare, zip, who may read what, shared folders for Windows and Linux, disk room, new and bigger disks, RAID, volumes, Btrfs, ZFS, locked files, two folders that stay the same, storage in the cloud, network disks, backups and restore, encrypted backups to another server or the cloud, a copy of the whole server, snapshots |
| **Network** | Fixed or automatic address, second addresses, IPv6, Wi-Fi, VLAN, joined cards, bridges, routes, DNS, a name for a changing address, server name, tests, speed, which program uses the network, capture traffic, ports in use, and wake a computer. VPN for phones and laptops (WireGuard, OpenVPN). **Local network:** giving out addresses and names (DHCP, DNS), blocking websites, sharing the internet, sending ports on, web proxy, time, printers, sharing visits between servers, and a second server that takes over |
| **Security** | Firewall (also for what goes out, and by country), remote login, break-in protection, who changed what, look-only mode, a security check, encrypted disks, viruses and rootkits, an alarm when important files change, certificates of your own, a safe for passwords, AppArmor, USB devices, a password at the start |
| **Machines** | Whole computers inside this server: make one with Debian or from a disc, its screen, memory, disks, snapshots. Also small Linux systems (LXC). A list of your servers, and one job on many of them at once |
| **Favorites** | What you pin: any job, screen or area, one click away |

![The menu of the right mouse button, on a website](docs/menu.png)

In that menu, `†` means that j++ asks "Are you sure?" first. `‡` means that it can't be undone, so j++ asks you to type the name.

## Features

- **Made for PuTTY:** everything is text, in soft colours on pitch black, and fits PuTTY's standard 80 x 24 window. The number pad, Home and End work. Without UTF-8 or colours j++ falls back to plain characters.
- **Where you are:** the line at the top shows the whole address, like Home › Security › Security updates, also when you came from a search. One click on a name in it goes there. With the arrows: up, past the box at the top, then left or right, and Enter.
- **Mouse:** one click chooses, a double click opens, and the right button shows a short menu with only the jobs that fit what is under it: a service that is stopped has Start, not Stop. Next to things, it shows the jobs of that screen. The last line, "More jobs", is the whole list. Everything works with the keyboard alone too.
- **One form per job:** a job shows all its questions together, suggests an answer where it can, and keeps what you typed when you go back with Esc. Passwords are always hidden. Then you see all your answers once more, what will run, and which files change, before you say yes.
- **All or nothing:** when a step fails, j++ puts back what the earlier steps did.
- **Favorites:** open box 8, type a word and click on what you want to have there. Or type "pin mailboxes" anywhere. A click on it takes you there. Remove it with the right mouse button, with `A`, or by typing "remove mailboxes from favorites".
- **Alerts:** the box at the top says "Everything looks good", or in red what is wrong. Then `fix` takes you to the repair. The disk, the memory and the processor turn red above 80%.
- **Undo:** `undo` takes back the last change, and Security › History the ones before. If something can't be undone, j++ says so first and you type its name to go ahead.
- **Plain English:** synonyms ("stop", "pause", "turn off"), typos and partial words all work. Every sentence gives a list: the best job on top, and up to eight close ones. Enter takes the best. Places, numbers, `undo`, `help` and Linux commands work at once, without a list.
- **Search where you are:** the home screen searches everything. Inside an area, what you type is searched only there, and inside a section, like IP address, only in the options of that section, so one word is enough: "backup" in Databases is about its backups. The names of the areas and sections work everywhere: "databases", "logs", "open vpn" or "go to firewall" takes you there at once.
- **Everything you find opens:** the home screen also finds the names of what is on your server. Type `anita`, `shop` or `shopdb` and that person, website or database opens. A single word, like `docker`, `ssh` or `printer`, opens the section for it. After you only looked at something the list is there again, so nothing you found gets lost. After a change the list closes.
- **SQL, if you like it:** ask the server itself, on any screen: `select name from people where admin = yes`, `files from /var/log where size is over 100 MB`, `processes where memory > 500 order by memory`. Broken SQL works too: `select users where permission = 'admin'`, `select process where runtime > 2 mins` or `display services where (select service status like 'off')`. What j++ made of it stands above the answer, and a filter that it can't understand is never left out: it says so instead. It only reads, and it never looks into your databases. `delete` deletes nothing: j++ says so and shows the normal job for it. `select * from tables` shows what you can ask.
- **Databases, outside and inside:** plain English and the right mouse button stand for Linux commands: `install mariadb`, `restart the database`, `back up shop`, `restore shop`, `move shop to another server`, `most connections`. What is inside a database, in Redis or in another program goes only with its own real command: tables, rows, database users and their rights (also saving, copying and bringing them back), the keys of Redis, and also emptying a database. Type `add a column to orders`, and the top line is "Open database shop", because that is the one with a table called orders (j++ reads only the names of databases, tables and users for that, never what is in them). It opens and shows how the real command looks. There you type the real `ALTER TABLE ...`, and it goes to that database exactly as you typed it. What only reads runs at once. What changes something is asked first, and a copy of the database is saved before it. Real SQL typed outside runs nowhere: j++ says that SQL runs inside a database, and shows the ones you can pick. A Linux command that sends SQL into a database, like `createuser anna` or `mysql -e "..."`, isn't run on the line of j++ either: press L for the Linux shell and type it there.
- **Honest:** when you ask for something that j++ can't do yet, it says so, and names the Linux tools that people use for it, instead of starting something else.
- **Linux passthrough:** any real Linux command runs directly. A program's name alone, like `nginx` or `docker`, is a search; `docker ps` is a command. Only clearly destructive ones (like `rm -r` or `mkfs`) ask you to type yes.
- **What's wrong?** Type "nginx won't start", "what's wrong", or paste an error message. j++ looks at the machine, explains the cause in plain words and offers a fix. It knows about 30 common problems: disk full, port in use, permission denied, out of memory, DNS, certificates, broken installs and more. Messages that every healthy server writes are left out.
- **Changing the network address is safe:** if nobody says "keep it" within 3 minutes, the old address comes back by itself.
- **Create report:** when nothing matches, j++ puts the relevant logs in one file (`~/jpp-reports/`) for somebody who knows Linux. Passwords and keys it recognises are taken out. Nothing is sent anywhere.
- **Look-only mode:** everybody can look around, and changes ask for an admin's password. Type `read only mode`. How long it stays unlocked is up to you: 5 minutes, 15, 30 or longer.
- **Lock-out guard:** j++ refuses commands that would block remote login (SSH) or remove the last admin.
- **Linux shell:** `L` and Enter opens the normal shell. It shows the Linux commands that j++ ran, and starts in the folder you opened last. Type `exit` or `j++` to come back.
- **Theme:** type `theme` to choose round or square corners, or simple colours. j++ asks once in PuTTY, because only you can see which corners your font draws well.

## Status

Version 0.11.0 is a test version. New since 0.10.2: a list on every search, with the best job on top; plain English for what a Linux command does, and the real SQL or Redis command for what is inside a database; one screen with all database settings; more than 130 new jobs, nearly all for databases: going back to a minute, live copies, swapping and clusters, moving between servers and kinds of databases, health, security and advice. j++ also ends now when its window or connection is closed; 0.10.2 could keep running then and use the processor. There are 1048 jobs now. `TESTING.md` says what was tested where, and what wasn't yet.

Good to know:

- Some jobs need extra software, like nginx, Docker or MariaDB. j++ says what is missing and offers to install it.
- An operator or viewer (roles) is limited by Linux itself (sudo). Look-only mode is not: see the next line.
- Look-only mode protects j++, not the whole server. Somebody who can log in can still use Linux outside j++ with whatever rights their account has.
- The lock-out guard checks what is typed or picked in j++. The Linux shell (L) is the plain shell, so nothing is checked there.
- "The last copy that worked" exists for nginx, SSH and other services j++ knows, from the first time j++ has seen them run with those settings.

## Build from source

```
sh build.sh
```

This makes `dist/jpp_<version>_all.deb`. The package is named `jpp` because apt doesn't allow `+` at the end of a name, but the command is `j++`.

## Project layout

- `src/jpp/app.py`: what happens with everything you type or pick, Linux passthrough, L shell, and the one gate every command goes through
- `src/jpp/ui.py`: how every screen is drawn, and the keys and mouse
- `src/jpp/menus.py`: the menus of the right mouse button, one for each kind of thing
- `src/jpp/things.py`: what a line on the screen is about: a site, a person, a service
- `src/jpp/theme.py`: colours, characters, and finding out which terminal this is
- `src/jpp/spec.py`: the areas, their options and plain-English phrases (the newer areas in `spec_machines.py`, `spec_services.py`, `spec_mail.py`, `spec_monitor.py`, `spec_extra.py`, `spec_deep.py` and `spec_databases.py`)
- `src/jpp/match.py`: plain-English matching
- `src/jpp/form.py`: finding all questions of a job, for its form
- `src/jpp/steps.py`: checks for answers, and carrying out a plan with undo
- `src/jpp/websites.py`, `databases.py`, `shares.py`, `rights.py`, `people.py`, `roles.py`, `directory.py`, `containers.py`, `network.py`, `servers.py`, `security.py`, `upkeep.py`, `jobs.py`, `backup.py`, `watch.py`, `machines.py`, `systems.py`, `vpn.py`, `router.py`, `netserver.py`, `printers.py`, `balance.py`, `standby.py`, `mailserver.py`, `monitor.py`, `loghost.py`, `kube.py`, `swarm.py`, `webapps.py`, `sitetools.py`, `apache.py`, `dbserver.py`, `dbopen.py`, `dblook.py`, `dbsafe.py`, `dbmove.py`, `dbsettings.py`, `dbguard.py`, `dbcopy.py`, `dbcluster.py`, `otherdb.py`, `filetools.py`, `sync.py`, `iscsi.py`, `limits.py`, `quotas.py`, `twostep.py`, `ldapserver.py`, `units.py`, `appmore.py`, `registry.py`, `appshop.py`, `netmore.py`, `wifi.py`, `nettools.py`, `storage.py`, `crypt.py`, `virus.py`, `ca.py`, `safe.py`, `locks.py`, `fwmore.py`, `kernel.py`, `vault.py`, `power.py`, `whole.py`, `upmore.py`: the jobs of the areas
- `src/jpp/inside.py`: what a sentence says about a database, and what belongs inside it
- `src/jpp/missing.py`: what j++ can't do yet, for an honest answer
- `src/jpp/actions.py`: the jobs that were there first (services, sites, software)
- `src/jpp/doctor.py`: What's wrong?
- `src/jpp/report.py`: Create report
- `src/jpp/configs.py`: checks settings files and keeps the last copy that worked
- `src/jpp/guard.py`: which commands only look, delete data, or lock you out
- `src/jpp/lookonly.py`: look-only mode
- `src/jpp/files.py`: browsing files, copy, cut and paste
- `src/jpp/live.py`: the counts on the boxes
- `src/jpp/system.py`: health, services, nginx sites
- `src/jpp/history.py`: history and undo
- `packaging/`: Debian package files and the j++ launcher
- `src/jpp/favorites.py`: what somebody pinned
- `repo/`: makes the page for `apt install j++`. `repo/SETUP.md` says how to set it up once
- `tests/`: `cd tests && python3 -m unittest` (`machine_test.py`, `areas_test.py` with the other `areas_*.py`, and `menus_test.py` change and break a throwaway machine on purpose, see the top of those files)
- `TESTING.md`: how to test in a Debian virtual machine

## License

MIT. See [LICENSE](LICENSE).
