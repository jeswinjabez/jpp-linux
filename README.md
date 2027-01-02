# j++

**The plain-English management layer for Debian servers, right in the terminal.**

![The home screen of j++](jpp/docs/home-dot.png)

j++ stands between you and the Linux commands. IT teams look after their Debian servers with it without knowing those commands by heart: type what you need ("add a user called anita", "back up the database every night", "why is the disk full"), or click on something with the right mouse button and pick what to do with it. j++ walks you through the steps and shows exactly what will happen before anything changes. Most changes can be undone.

- **Not an operating system.** j++ is one small package on top of the Debian that you already have. Remove it, and the server goes on with everything that you set up.
- **Only a terminal is needed.** It is made for PuTTY, and works in every other terminal over SSH too. It needs no web page and opens no port.
- **Plain English takes the place of the Linux commands, and of nothing else.** What is inside a database, in Redis or in another program goes only with its own real command, after you opened it there. Any Linux command still runs as it is.
- **No AI.** j++ matches words, so it works offline and gives the same answer every time.

## Install

On Debian 12 or 13, copy this line into the terminal:

```
sudo apt update && sudo apt install -y wget && wget -nv -O- https://raw.githubusercontent.com/jeswinjabez/jplusplus/main/install.sh | sh
```

Then type `j++`. It is free, and it gets the newest release. Later, `update j++` inside j++ brings the newest one, or the same line again.

- **Windows:** j++ runs in WSL, the Linux inside Windows. Open PowerShell, type `wsl --install -d Debian`, restart Windows if it asks you to, open Debian from the Start menu, and paste the line there.
- **Mac:** use a virtual machine with Debian 13, for example with the free app UTM. Paste the line there.
- **Ubuntu:** 24.04 or newer can install it with the same line. j++ is made for Debian and only tested there, so some jobs may not work.
- **"sudo: command not found":** type `su -` and the password of root. Then paste the line without the two words `sudo`.
- **By hand:** download the `.deb` file from the [newest release](https://github.com/jeswinjabez/jplusplus/releases/latest), then `sudo apt install ./` and the name of the file.

j++ looks after the Linux that it is installed in. In WSL or a virtual machine that is not Windows or macOS itself. [install.sh](install.sh) shows what the line does.

Open j++ on every login (optional):

```
sudo mkdir -p /etc/jpp && sudo touch /etc/jpp/autostart
```

Remove it: type `remove j++` in j++, or `sudo apt remove jpp`. Websites, databases, people, rules and everything else that you set up goes on without it. `sudo apt purge jpp` also removes the settings of j++, but never keys, encrypted backups or your own scripts: it lists what stays.

## What it can do

The home screen has seven boxes, and Favorites as the eighth. Each box shows live numbers of the server. Type `A` and Enter for the whole list in plain English: pick a line, and j++ shows everything that job needs to know in one short form. Or click with the right mouse button on a site, a person, a file or a service, and pick from what you can do with it.

| Box | For example |
|---|---|
| **Keep it running** | **Live view:** what uses the processor, the memory, the disks and the network right now, and End task with the right mouse button. Services and their limits, processes, logs, updates (also by themselves), jobs on a schedule or when a file changes, alerts by mail or chat, a newer Debian, kernels, clock, language, restart, what a service depends on, what a program does, programs that crashed, every change in /etc, a stress test, a script that runs when a webhook comes, new firmware for the hardware. **Monitoring:** graphs over months for this and other servers, your own alert rules, are the websites up and how fast, how much downtime is left, routers and switches (SNMP), Grafana, the logs of all servers in one place, temperature, battery (UPS) |
| **People and access** | People, groups, admins, roles (admin, operator, viewer), login keys, password rules, who logged in, two-step login, login hours, limits, a message to everybody who is logged in, company login (LDAP and Active Directory), a directory of your own, a domain controller for Windows computers (Samba), and a desktop on this server that Remote Desktop opens |
| **Apps and websites** | **Browser:** every website right in the terminal, with the mouse: search, fill in forms, read. **Websites:** add, copy, pause and remove sites, HTTPS certificates that renew themselves, passwords, redirects, an app behind a site, PHP, who visits. WordPress and Nextcloud in one step, sites from Git, fast copies of pages, how many visitors a site takes, two versions of a site at once, a status page. nginx and Apache. **Databases:** MariaDB, PostgreSQL and Redis: install, start and stop, back up, restore, go back to a minute, copy, move to another server, sizes, slow questions, health and advice, every setting in plain words, encryption, live copies on other servers, swapping the main server and its copy, and clusters where another server goes on by itself (Galera, Patroni). Moving from MariaDB to PostgreSQL, from SQL Server and into the cloud. MongoDB, CouchDB and others in Docker. **Containers and Kubernetes:** Docker apps: start, update (also by themselves), logs, data and its backups, several apps together. Ready-made apps from a list. Change the ports, folders and limits of an app, health checks, private images, a registry of your own, a search for known security holes. Kubernetes and Docker Swarm, for apps on several servers; in Kubernetes also settings and secrets, jobs at fixed times, storage, copies that follow the work, ready-made apps (Helm) and a copy of the whole cluster. **For DevOps:** playbooks of Ansible, Terraform, runners for GitHub and GitLab, images for several kinds of processors, and the names of a domain at Cloudflare. **Mail server:** mailboxes, more addresses, spam, mail in the browser, what was sent and received, and what to enter at your domain so that others take your mail |
| **Files and storage** | Folders as small boxes to click, a page to read and write texts, copy, move, rename, trash, search, compare, zip, rename many at once, split and join, who may read what, shared folders for Windows and Linux, disk room, new and bigger disks, RAID, volumes, Btrfs, ZFS, locked files, two folders that stay the same, storage in the cloud, network disks, backups and restore, encrypted backups to another server or the cloud, a copy of the whole server, snapshots |
| **Network** | Fixed or automatic address, second addresses, IPv6, Wi-Fi, a Wi-Fi network made by this server, VLAN, joined cards, bridges, routes, DNS, a name for a changing address, server name, tests, speed, which program uses the network, capture traffic, ports in use, and wake a computer. VPN for phones and laptops (WireGuard, OpenVPN). **Local network:** giving out addresses and names (DHCP, DNS), blocking websites, sharing the internet, sending ports on, web proxy, time, printers, sharing visits between servers, and a second server that takes over |
| **Security** | Firewall (also for what goes out, and by country), remote login, break-in protection, who changed what, look-only mode, a security check, encrypted disks, viruses and rootkits, an alarm when important files change, certificates of your own, a safe for passwords, AppArmor, USB devices, a password at the start |
| **Machines** | Whole computers inside this server: make one with Debian or from a disc, its screen, memory, disks, snapshots. Also small Linux systems (LXC). A list of your servers with their live numbers, all boxes for any of them, one job on many of them at once, and a new server like this one |
| **Favorites** | What you pin: any job, screen or area, a double click away |

A job that changes something important asks at the moment you start it, and not before.

## Features

- **Made for PuTTY:** everything is text, orange and white on pitch black with pictures made of dots, and fits PuTTY's standard 80 x 24 window. A bigger window shows bigger pictures. The number pad, Home and End work. Without UTF-8 or colours j++ falls back to plain characters.
- **Where you are:** the line at the top shows the whole address, like Home › Security › Security updates, also when you came from a search. One click on a name in it goes there. With the arrows: up, past the box at the top, then left or right, and Enter.
- **A live home screen:** the bars fill up to the real value and move every one or two seconds: processor, memory, disks, network in and out, apps that run and apps that stopped (in red), visits, the firewall. Over 80% is red. One click on a box only chooses it. A double click on a number or a line opens its own place, and on the picture the whole box: the 5 updates open Updates, the ports open Ports, a stopped app opens the ones that stopped. In People and access, the figures are your accounts: orange is logged in now, white is not.
- **How busy are the websites?** Apps and websites shows the requests of each minute as bars that move. Half the height is the average of the last two hours, so the bars go up when there is more to do than usual, and down when there is less. The numbers for now, the average and the volume stand below. Without a website, it shows what goes through the network.
- **Several servers:** the box Machines lists your other servers with their own small bars. One click on a server, and all boxes show that one (the only thing in the boxes that needs just one click). A click on the name of the server at the top does the same. A double click works on it. What you turn on or off there changes only that server. The other servers need nothing but SSH and your login key.
- **Folders to click:** files, the Trash, the logs, backups and everything else that you open or pick are small boxes with their real names, their size and the date. A double click opens, the box Up goes one folder up. Ctrl and a click, or the button "Select several", takes more than one, and Delete takes them all to the Trash. The right mouse button next to the boxes has: new text file, new folder, the biggest or the newest first, and the classic list.
- **A page for texts:** a text file or a log opens on a calm page with room around it. The mouse wheel, the arrows and PgUp and PgDn move it. Type, mark with the mouse, cut, copy, paste, undo, find, replace and save, with the right mouse button and the keys that Notepad has. What you type is saved exactly like that. In a log the time, the program and what is bad stand out, long lines go on under their text, and errors have a red mark. Ctrl+F finds a word: type it between the quotes, and `"fail"` finds only fail, not failed. The whole text stays there and the page goes to the word. When it is there more than once, two small arrows go from one to the next. The file itself stays as it is.
- **Logs in one place:** Keep it running › Logs shows the folders with logs and your older reports, and the log that comes in right now.
- **Browser:** type a web address like `debian.org`, or open Browser in Apps and websites. Every website works, also the ones with programs in them, like google.com. Links, buttons and fields work with the mouse. Back and Close are at the top, and Close takes you back to where you opened it. It runs Debian's Chromium without a window, which j++ offers to install the first time.
- **Mouse:** one click chooses, a double click opens, and the right button shows a short menu with only the jobs that fit what is under it: a service that is stopped has Start, not Stop. Next to things, it shows the jobs of that screen. The last line, "More jobs", is the whole list. The wheel scrolls everywhere. Everything works with the keyboard alone too.
- **One form per job:** a job shows all its questions together, suggests an answer where it can, and keeps what you typed when you go back with Esc. Passwords are always hidden. Then you see all your answers once more, what will run, and which files change, before you say yes.
- **All or nothing:** when a step fails, j++ puts back what the earlier steps did.
- **Favorites:** open box 8, type a word and click on what you want to have there. Or type "pin mailboxes" anywhere. A double click on it takes you there. Remove it with the right mouse button, with `A`, or by typing "remove mailboxes from favorites". They belong to your account and stay after an update, and after removing and installing j++ again.
- **Alerts:** only when something is wrong, it stands in red at the top. One click on it opens a page with every alert in plain words, and the right mouse button on one shows what can be done: what's wrong, restart, the logs, snooze.
- **Settings:** the small wheel at the top opens what other computers have as settings, in groups, each with what is set now: system, devices, network, people and login, time and language, power, storage, programs, updates, alerts, protection and more. Type `settings` to get there.
- **Back:** every screen has an orange Back at the top. Esc does the same.
- **Undo:** `undo` takes back the last change, and Security › History the ones before. Before something is deleted for good, j++ asks twice. Press Y, or click.
- **Plain English:** synonyms ("stop", "pause", "turn off"), typos and partial words all work. Every sentence gives a list: the best job on top, and up to eight close ones. Enter takes the best. Places, numbers, `undo`, `help` and Linux commands work at once, without a list.
- **Search where you are:** the home screen searches everything. Inside an area, what you type is searched only there, and inside a section, like IP address, only in the options of that section, so one word is enough: "backup" in Databases is about its backups. Five looks at the server work everywhere: "ip address", "disk space", "who's logged in", "uptime" and "open ports". The names of the areas and sections work everywhere too: "databases", "logs", "open vpn" or "go to firewall" takes you there at once.
- **Everything you find opens:** the home screen also finds the names of what is on your server. Type `anita`, `shop` or `shopdb` and that person, website or database opens. A single word, like `docker`, `ssh` or `printer`, opens the section for it. After you only looked at something the list is there again, so nothing you found gets lost. After a change the list closes.
- **SQL, if you like it:** ask the server itself, on any screen: `select name from people where admin = yes`, `files from /var/log where size is over 100 MB`, `processes where memory > 500 order by memory`. Broken SQL works too: `select users where permission = 'admin'`, `select process where runtime > 2 mins` or `display services where (select service status like 'off')`. What j++ made of it stands above the answer, and a filter that it can't understand is never left out: it says so instead. It only reads, and it never looks into your databases. `delete` deletes nothing: j++ says so and shows the normal job for it. `select * from tables` shows what you can ask.
- **Databases, outside and inside:** plain English and the right mouse button stand for Linux commands: `install mariadb`, `restart the database`, `back up shop`, `restore shop`, `move shop to another server`, `most connections`. What is inside a database, in Redis or in another program goes only with its own real command: tables, rows, database users and their rights (also saving, copying and bringing them back), the keys of Redis, and also emptying a database. Type `add a column to orders`, and the top line is "Open database shop", because that is the one with a table called orders (j++ reads only the names of databases, tables and users for that, never what is in them). It opens and shows how the real command looks. There you type the real `ALTER TABLE ...`, and it goes to that database exactly as you typed it. What only reads runs at once. What changes something is asked first, and a copy of the database is saved before it. Real SQL typed outside runs nowhere: j++ says that SQL runs inside a database, and shows the ones you can pick. A Linux command that sends SQL into a database, like `createuser anna` or `mysql -e "..."`, isn't run on the line of j++ either: press L for the Linux shell and type it there.
- **Two admins at once:** before a job changes a file, j++ looks whether somebody else changed it since the job read it. Then it stops and says so, instead of writing over the work of the other one.
- **Looks after itself:** `update j++` shows what is new and installs it after its checksum is compared. `copy my j++ settings to another server` takes the list of servers, Favorites and looks along. `read the manual`, or `man j++` in Linux.
- **Honest:** when you ask for something that j++ can't do yet, it says so, and names the Linux tools that people use for it, instead of starting something else.
- **Linux passthrough:** any real Linux command runs directly. A program's name alone, like `nginx` or `docker`, is a search; `docker ps` is a command. Only clearly destructive ones (like `rm -r` or `mkfs`) ask first, and then once more.
- **What's wrong?** Type "nginx won't start", "what's wrong", or paste an error message. j++ looks at the machine, explains the cause in plain words and offers a fix. It knows about 30 common problems: disk full, port in use, permission denied, out of memory, DNS, certificates, broken installs and more. Messages that every healthy server writes are left out.
- **Changing the network address is safe:** if nobody says "keep it" within 3 minutes, the old address comes back by itself.
- **Create report:** when nothing matches, j++ puts the relevant logs in one file (`~/jpp-reports/`) for somebody who knows Linux. Passwords and keys it recognises are taken out. Nothing is sent anywhere.
- **Look-only mode:** everybody can look around, and changes ask for an admin's password. Type `read only mode`. How long it stays unlocked is up to you: 5 minutes, 15, 30 or longer.
- **Lock-out guard:** j++ refuses commands that would block remote login (SSH) or remove the last admin.
- **Linux shell:** `L` and Enter opens the normal shell, in the folder that is open in Files, or in the one you were in last. Everything you did in j++ stands above it as the matching Linux command: a folder you opened (`cd /etc/nginx`), a file you read, the ports you looked at (`ss -tulnp`), a service you restarted. The Up arrow brings them back, to run again or to change. Passwords are never in them, and they don't go to your `.bash_history`. Type `exit` or `j++` to come back.
- **Linux right in a folder:** open a folder and type any command: it runs there. `./hello.sh` starts that program, `sh hello.sh` and `python3 tell.py` too, and what they say stays until you press Enter.
- **Window:** j++ is made for a window of 124 x 42 letters. It asks PuTTY and the Windows command prompt for that when it opens, and gives the old size back when it closes. Where the window doesn't follow, the same screen is drawn smaller.
- **Theme:** type `theme` to choose round or square corners, big or small dots, simple colours, or a window that keeps its size. j++ asks once whether you see the small dots, because only you can. The font Cascadia Mono has them; without them j++ draws with big dots.

## Status

Version 1.1.0 shows everything you do in j++ as Linux commands in the Linux shell, runs Linux commands right in a folder, and opens things on the home screen only with a double click. 1.0.1 repaired the mistakes that a full check of 1.0.0 found. 1.0.0 was the first full version. It brought, after 0.14.0: j++ updates itself, tells what is new and takes its settings to another server. Much more for Kubernetes (namespaces, secrets, jobs at fixed times, storage, Helm, a copy of the whole cluster). Ansible, Terraform, runners for GitHub and GitLab, images for several processors, and names at Cloudflare. A domain controller for Windows computers, a desktop on the server for Remote Desktop, own alert rules, a Wi-Fi network made by the server, new firmware, and volumes that can get smaller. There are 1164 jobs now. `jpp/CHANGELOG.md` has the older versions, and `jpp/TESTING.md` says what was tested where, and what wasn't yet.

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

## Tests and releases on GitHub

- Every change runs the workflow `tests`: the unit tests, and the package built, installed and removed on Debian 13 and 12.
- A new release is one button: Actions, `release`, Run workflow. It builds the package from `main`, tries it, and publishes it with the text of `CHANGELOG.md`. It never starts by itself.

## Project layout

- `src/jpp/app.py`: what happens with everything you type or pick, Linux passthrough, L shell, and the one gate every command goes through
- `src/jpp/ui.py`: how every screen is drawn, and the keys and mouse
- `src/jpp/menus.py`: the menus of the right mouse button, one for each kind of thing
- `src/jpp/things.py`: what a line on the screen is about: a site, a person, a service
- `src/jpp/theme.py`: colours, characters, and finding out which terminal this is
- `src/jpp/spec.py`: the areas, their options and plain-English phrases (the newer areas in `spec_machines.py`, `spec_services.py`, `spec_mail.py`, `spec_monitor.py`, `spec_extra.py`, `spec_deep.py`, `spec_databases.py`, `spec_daily.py` and `spec_one.py`)
- `src/jpp/match.py`: plain-English matching
- `src/jpp/form.py`: finding all questions of a job, for its form
- `src/jpp/steps.py`: checks for answers, and carrying out a plan with undo
- `src/jpp/websites.py`, `databases.py`, `shares.py`, `rights.py`, `people.py`, `roles.py`, `directory.py`, `containers.py`, `network.py`, `servers.py`, `security.py`, `upkeep.py`, `jobs.py`, `backup.py`, `watch.py`, `machines.py`, `systems.py`, `vpn.py`, `router.py`, `netserver.py`, `printers.py`, `balance.py`, `standby.py`, `mailserver.py`, `monitor.py`, `loghost.py`, `kube.py`, `swarm.py`, `webapps.py`, `sitetools.py`, `apache.py`, `dbserver.py`, `dbopen.py`, `dblook.py`, `dbsafe.py`, `dbmove.py`, `dbsettings.py`, `dbguard.py`, `dbcopy.py`, `dbcluster.py`, `otherdb.py`, `filetools.py`, `sync.py`, `iscsi.py`, `limits.py`, `quotas.py`, `twostep.py`, `ldapserver.py`, `units.py`, `appmore.py`, `kubemore.py`, `cicd.py`, `desktop.py`, `windomain.py`, `firmware.py`, `chores.py`, `sitemore.py`, `registry.py`, `appshop.py`, `netmore.py`, `wifi.py`, `nettools.py`, `storage.py`, `crypt.py`, `virus.py`, `ca.py`, `safe.py`, `locks.py`, `fwmore.py`, `kernel.py`, `vault.py`, `power.py`, `whole.py`, `upmore.py`: the jobs of the areas
- `src/jpp/own.py`: j++ itself: update, settings for another server, remove. `manual.py`: the manual, here and for `man j++`
- `src/jpp/inside.py`: what a sentence says about a database, and what belongs inside it
- `src/jpp/missing.py`: what j++ can't do yet, for an honest answer
- `src/jpp/actions.py`: the jobs that were there first (services, sites, software)
- `src/jpp/doctor.py`: What's wrong?
- `src/jpp/report.py`: Create report
- `src/jpp/configs.py`: checks settings files and keeps the last copy that worked
- `src/jpp/guard.py`: which commands only look, delete data, or lock you out
- `src/jpp/lookonly.py`: look-only mode
- `src/jpp/folders.py`: the window with small boxes. `places.py`: what it shows: folders, the Trash, logs, packed files, backups
- `src/jpp/files.py`: copy, cut, paste, rename, the Trash
- `src/jpp/notepad.py`: the page for texts. `loglines.py`: what stands where in a line of a log
- `src/jpp/browser.py`: the Browser. `chrome.py`: its engine, Debian's Chromium. `nss.py`: tells it which authorities this server trusts
- `src/jpp/homeboxes.py`: the boxes of the home screen. `dots.py`: pictures made of dots
- `src/jpp/settings.py`: the Settings page
- `src/jpp/liveview.py`: the Live view. `window.py`: the window that grows
- `src/jpp/pulse.py`: the live numbers of this and other servers. `live.py`: the counts in the areas
- `src/jpp/system.py`: health, services, nginx sites
- `src/jpp/history.py`: history and undo
- `packaging/`: Debian package files and the j++ launcher
- `src/jpp/favorites.py`: what somebody pinned
- `repo/`: makes the page for `apt install j++`. `repo/SETUP.md` says how to set it up once
- `tests/`: `cd tests && python3 -m unittest` (`machine_test.py`, `areas_test.py` with the other `areas_*.py`, and `menus_test.py` change and break a throwaway machine on purpose, see the top of those files)
- `TESTING.md`: how to test in a Debian virtual machine

## Help with j++

[CONTRIBUTING.md](CONTRIBUTING.md) says how to report a bug, suggest something and change the code. Security problems go to us privately: [SECURITY.md](SECURITY.md).

## License

Copyright 2026 Jeswin Jabez J. Apache License 2.0, see [LICENSE](LICENSE). What was published before under the MIT license stays so.
