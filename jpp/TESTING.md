# Testing j++ 1.1.0 in a Debian virtual machine

1. Copy the file to the virtual machine. On your own computer:

       scp ~/Downloads/jpp_1.1.0_all.deb YOURNAME@192.168.64.5:~

   `ip -br addr` in the virtual machine shows its address. No remote login yet? `sudo apt install openssh-server`.
   If sudo says you're not allowed: `su -`, then `apt install sudo && usermod -aG sudo YOURNAME`, and log out and in.
2. Log in with PuTTY and install it:

       sudo apt install ./jpp_1.1.0_all.deb
       j++

3. The window grows to 124 x 42 letters by itself, also in the Windows command prompt (Windows Terminal may not follow: pull at its corner). j++ opens straight on the home screen and asks nothing. If the two rings in box 1 aren't drawn well, type `theme` and choose big dots, or choose the font Cascadia Mono in your window.

Make a snapshot of the virtual machine first. Then you can try everything and go back.

## The first look

- The window: `exit` and `L` give it its old size back. After `exit` in the Linux shell it is big again.
- The home screen is live. Type `L` and Enter, then `timeout 20 sh -c 'while :; do :; done' &` and `exit`: the ring for the processor fills up. Stop a service (`sudo systemctl stop nginx`): the number for STOPPED in box 3 turns orange, and the alerts at the top right count it. In a bigger window the pictures are bigger.
- Every number on the home screen is a door: double click on UPDATES in box 1, on the ports in box 5, on STOPPED in box 3, on a disk in box 4. Click on the name of the server at the top: with more than one server in your list, you choose the one that all boxes show. One click only chooses the box. A double click on a picture, like the rings, the graphs and the figures, opens the whole box. Only the name of a server needs one click.
- A click on the alerts at the top opens a page with all of them in plain words. The right mouse button on one: what's wrong, restart, the logs, snooze for 1 hour.
- The small wheel at the top right opens the Settings, in groups. Each line shows how it is set now.
- Every screen has an orange `Back` at the top. Click on it, or press Esc.
- Box 2: add a person, and one more figure turns white. Log in as that person in a second window: the figure turns orange.
- Box 3: open one of your websites a few times (`for i in $(seq 300); do curl -s localhost >/dev/null; done` in the Linux shell). The bars for this minute grow over the average.
- Every number and bar must stay inside its box. Make the window smaller and bigger and look at the edges.
- The home screen has seven boxes, and Favorites as the eighth. Open Network, then IP address, and type `address`: only the options of that section come. `create a database` isn't there, and a sentence says so. `open databases` or `vpn` takes you there at once. On the home screen, everything is searched.
- Open a folder with a script in it, like `/tmp/try`: type `L` and Enter, and the Linux shell is in that folder. `exit`, then `./hello.sh`: it runs, and what it says stays until you press Enter.
- Look at some things (`open ports`, a folder, a text file) and restart a service, then type `L`: all of it stands there as Linux commands. Press the Up arrow: they come back. Type a password in a command, like `mysql -pSECRET`, and look again: it is hidden.
- One click on a box chooses it, a double click opens it. The mouse wheel scrolls everything that is longer than the window. Only Esc, or typing `back`, goes one level up. The arrows never leave a screen. In what you typed, Left and Right move the pointer, and only Backspace deletes. `exit` leaves j++.
- `A` and Enter: the actions, which is everything j++ can do. Type a word to find something, Enter starts it.
- `?` explains the screen you are on, also in the file list.
- Click with the right mouse button on a box, on a line of a list (like a service, a person or a file), and on an empty place. Each has its own short menu. The last line, "More jobs", is the same list as `A`.
- In PuTTY, Shift and the right button still pastes. If the right button opens PuTTY's own menu instead of j++'s, choose Window > Selection > Compromise in PuTTY's settings.
- Open box 8, Favorites, and type `mailbox`: a click on a line pins it, and a check mark shows it. Nothing else opens or changes. Esc, and it is on the home screen: a double click opens it. Remove it with the right mouse button, with `A` and Enter, or type `remove mailbox from favorites`.
- Search on the home screen: type the name of a person or a website on this server, and it opens. Type `docker`, `ssh` or `printer`: the section for it opens. Every sentence gives a list, with the best job on top and up to eight close ones: Enter takes the best. Type `show disk` and open a line: after you only looked, the list is there again. After a change, the list closes. Esc goes back to the home screen.
- The first line shows where you are. Try it: type `all services` on the home screen, then click on `Services` or `Home` in that line. Or press the Up arrow until the line is lit, choose with Left and Right, and press Enter.
- SQL: type `select name from people`, `slect nme from peple where admn = yes` (the mistakes are corrected), `processes where memory > 100 order by memory desc`, `files from /var/log where size over 1 MB`, `services where state is failed`. And broken ones: `select users where permission = 'admin'`, `select process where runtime > 2 mins`, `display services where (select service status like 'off')`. The line under the title shows what was understood. Enter or a double click on a line opens it. Then `delete from people where name = anita`: nothing is deleted, and the normal job for it is offered. `select * from tables` shows everything you can ask.
- Databases, outside and inside: make a database `shop` with a table called orders. Then type `add a column to orders` on the home screen: the top line is "Open database shop", and it says why. Open it, and type `ALTER TABLE orders ADD note text;` there. `add a database user` and `empty the database shop` go the same way: the database opens, and the line at the top shows the real command, like `CREATE USER ...`. `select * from` and the name of a table works there too. `update` and `delete` ask first and save the whole database before it; `undo` puts it back.
- Real SQL outside a database, like `ALTER TABLE orders ADD note text`: nothing runs. A list comes, with one line that says SQL runs inside a database.
- `open database settings`: every setting in plain words. Each one is also found by itself, like `most connections` or `what is max_connections`.
- At the top there are only alerts, in red. Try it: `sudo systemctl kill -s KILL nginx`. The disk, the memory and the processor turn red above 80%.
- From any screen: `ip address`, `disk space`, `who's logged in`, `uptime`, `open ports`. And `go to apps and websites` or `open database` takes you there. Click on the picture at the start of the search box instead of pressing Enter.
- The right mouse button on an empty place has Refresh on screens that change by themselves (services, logs, disk space, who's logged in), and not on settings.
- `L` and Enter: the Linux shell. It shows the Linux commands that j++ ran, and starts in the folder you opened last. `j++` or `exit` comes back to where you were, also after `sudo -i`, `bash` or `su` in there.

## Folders, texts and logs

- Type `/etc`: every file is a small box with its real name, its size and the date. One click chooses, a double click opens. The box Up goes one folder up, and the button Back, like Esc, goes to where you were before. Hold Ctrl and click on some, or press "Select several" and click, then press Delete.
- Click with the right mouse button next to the boxes: New text file, New folder, Find files, Folder size, Biggest first, Newest first, and Classic view for the old list with one line for each file.
- Make a new text file, type something, press Ctrl+S and Esc. Open it again with a double click. Mark a word with a double click or by dragging, and try the right mouse button: Undo, Cut, Copy, Paste, Delete, Select all. Ctrl+F finds, Ctrl+H replaces. Leave without saving: j++ asks first.
- To copy a text out of PuTTY to your own computer, hold Shift while you mark it.
- Keep it running, Live view: the list moves by itself. In a second window run `sleep 1000`, type `sleep` here, click on it with the right mouse button, and choose End task: j++ wants a part of its name first. Restart the service shows up only for a program that belongs to one. "Hold" stops the numbers.
- Any text file: Ctrl+F puts two quotes there with the pointer between them. Type a word that is there several times: the page goes to the first one and two small arrows show up. Click them, or press Up and Down. Enter does nothing. Close the line with Esc and press Ctrl+F again: the word is still there. Take the quotes away with Backspace to find parts of words too.
- Keep it running, Logs: open `/var/log` or your older reports, and Live log. A log opens at its end. The time and the name of the program stand apart, and errors and warnings have a mark.
- Files and storage, Trash: what you deleted, with its size, when, and where it was. Right mouse button on one: Put it back.
- `debian.org` on the home screen opens the Browser. The first time, j++ asks before it installs Chromium from Debian (about 130 MB). Click on links, fields and buttons, and type into them. Back is the page before, Close or Esc goes back to where you came from.
- `open the browser` starts with the search of DuckDuckGo: type some words and press Enter. What you type always stands dark on light.
- Keep it running, Live view: a click on any head sorts, also SERVICE, PROGRAM, DISK and the owner. The same one again turns it round.
- The clock at the top runs every second. Change the time zone (`change the time zone`), and it is right at once.
- With a second server: `add a server`, then look at the box Machines. One click on its name: all boxes show that server, and Esc goes back to this one. Its firewall is only its own.

## Things to try, area by area

Type these as they are. j++ shows a short form for the rest, then all your answers and what will happen, before you say yes. After each one, `undo` takes it back.

- **Websites:** `install nginx`, `add a website`, `test a site`, `show a back soon page`, `delete a site`. `set up wordpress`, `get a site from git`, `set up php for a site`, `who visits my sites`
- **Databases:** `install a database`, `create a database`, `back up all databases`, `restore a database`. `a web page to manage databases`, `slow queries`, `live copy of a database`, `install mongodb`. New: `is the database healthy`, `why is the database slow`, `back up shop`, `save every change of the database` and then `restore shop to 5 minutes ago`, `take one table out of a backup`, `how much memory does mariadb use`, `which database settings should i change`, `is the database secure`, `who changed what in the database`. `empty redis` or `show the keys in redis` opens Redis and shows its own command, like `FLUSHALL` (saved first, and asked) or `KEYS *`. With a second server: `move shop to another server`, `is the copy the same as the main database`, `swap the main database and the copy`
- **Files and storage:** `/tmp` (opens the folder), then Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+R (rename), Del (trash). `folder size`, `share a folder`, `who can open /srv`. `keep two folders the same`, `connect a cloud drive`, `limit how much room a person has`, `give a disk over the network`
- **People and access:** `add a user called anita`, `create a group`, `give anita the role operator`, `add a login key`. `add many users from a list`, `record what a person types`, `end the account of anita on 2027-03-01`
- **Containers:** `install docker`, `start a new app`, `show my apps`, `logs of an app`. New: `ready-made apps`, `limit the memory of an app`, `change the port of an app`, `scan an image for security holes`, `update apps every night`. For several servers: `install kubernetes` or `set up a swarm`, then `run an app in kubernetes`
- **Network:** `show network cards`, `set a fixed ip address` (if you don't say "keep it" within 3 minutes, the old address comes back), `add a server`, `run uptime on all servers`. New: `connect to wifi`, `add a second ip address`, `which program uses the network`, `capture traffic`, `wake a computer`, `measure the speed to another server`
- **Security:** `turn on the firewall`, `open port 443`, `protect against break-ins`, `who changed what`, `check my security`. New: `scan for viruses`, `warn me when important files change`, `put a password in the safe`, `make my own certificate`, `block visitors from germany`, `encrypt a disk` (only an empty one)
- **Keep it running, and backups:** `make a backup every night`, `run a command every day`, `take a snapshot`, `warn me when the disk is full`, `install updates every night`, `recent errors`. New: `encrypted backup`, `copy the whole server`, `show the kernels`, `change the keyboard`, `make a raid`, `limit the memory of a service`, `run a command when a file changes`, `move to a newer debian` (make a snapshot of the virtual machine first)
- **Virtual machines:** `can this server run virtual machines`, `new virtual machine web2`, `new linux system test1` (small and quick), `take a snapshot of a virtual machine`
- **Local network:** `set up a vpn`, `add a phone to the vpn` (shows a code to scan), `share the internet`, `forward port 8080 to 192.168.1.20`, `block a website`, `add a printer`, `share visits between servers`, `let a second server take over` (needs a second server)
- **Mail server:** `set up a mail server` (needs a domain of your own), `add a mailbox`, `mail dns settings` (what to enter at the domain, and is it right), `show sent and received mail`
- **New in 0.14.0:** `what does nginx depend on`, `deleted files still using disk space`, `watch what a program does`, `stress test the cpu`, `send a message to everybody who is logged in`, `history of etc` and then `bring back a file in etc`, `find the right mtu`, `rename many files at once`, `split a big file into parts`, `write an iso to a usb stick` (it offers only sticks that are free), `change the label of a disk`, `make a python environment`, `load test my website` (only websites of this server), `send 10% of the visitors to the new version` (for a site that stands before an app), `make a status page`, `show the error budget`, `run a script when a webhook comes`, `change the docker daemon settings`, `downgrade a package`, `make a server like this one` (needs a second server)
- **New in 1.0.0:** `update j++`, `what is new in j++`, `copy my j++ settings to another server`, `read the manual`. With Kubernetes: `make a kubernetes namespace`, `keep a secret in kubernetes`, `add a job at fixed times in kubernetes`, `scale the app automatically when it is busy`, `install a helm chart`, `back up the kubernetes cluster`. `run the playbook /root/site.yml` (Ansible), `run terraform`, `install a github runner`, `change a dns record at cloudflare`. `set up a remote desktop`, then open it with Remote Desktop from Windows. On a server of its own: `set up a domain controller`, `add a person to the windows domain`. `create a prometheus alert rule`, `shrink a logical volume`, `update the firmware`, `make a wi-fi hotspot`
- **Monitoring:** `set up monitoring`, `show graphs`, `monitor website example.com`, `watch another server`, `collect the logs of all servers here`

Careful with `give out addresses`: in a network at home, your router does that already, and two at once cause trouble. j++ looks for the other one and warns.

Also try to ask for something that j++ can't do, like `telephone system` or `install a flatpak app`. It says so, instead of starting something else.

## Things that must be refused, or asked twice

- `sudo ufw deny 22` (it would lock you out): refused
- `sudo deluser YOURNAME sudo`, when you're the only admin: refused
- `rm -r /tmp/test`: a red question. It takes two steps: Y, or a click, and then once more
- `don't restart ssh`: runs nothing
- `read only mode`, then `touch x`: asks for the admin password. `unlock for 15 minutes` changes how long it stays open.

## When something is broken

    echo oops | sudo tee -a /etc/nginx/nginx.conf
    sudo systemctl restart nginx

Then type `nginx won't start` in j++. It shows the line and offers the last copy that worked (it has one after nginx was restarted in j++ once). `what's wrong` checks the whole server, and `create a report` puts the logs in one file.

## What was tested, and where

Everything was tested on Debian 13, by a program that does each job and then checks the result with ordinary Linux commands. For most jobs it presses real keys on an 80 x 24 screen. Nearly all changes were also undone again. There are 1164 jobs now. For 0.8.0, the new jobs were done for real, and every one of the 910 jobs was opened, left with Esc, and opened once more with other answers, without a crash. The lines of the table that name an older version were not done again, because nothing changed there. For 0.9, the screens, the search and Favorites are new, but the jobs themselves are the same as in 0.8.1. So 0.9 got a shorter check: the tests for developers below that change nothing, every job opened and left with Esc on Debian 13, and a walk through the new screens with real keys on Debian 13, on Debian 12 (only the first screens) and in PuTTY for Linux. The jobs were not done for real again.

For 0.10.2 the whole check ran again, on clean copies of Debian 13 in containers. 135 groups of jobs and 39 of the 53 tests of the right-click menus were done for real. Every one of the 910 jobs was opened and left with Esc on Debian 13, and opened on Debian 13 and 12, without a crash. The search was used with real keys on Debian 13, on Debian 12 and in PuTTY for Linux: more than 80 different words and SQL questions, with the results opened by Enter, by number and with a double click. Not done again this time, because a container or its network can't do it: disks, swap, snapshots, RAID, ZFS, encrypted disks, kernels, USB, Wi-Fi, WireGuard, virtual and joined network cards, folders shared with NFS, printers, virtual machines and LXC, Active Directory and other company logins, Kubernetes, the shared port of Docker Swarm, certificates from Let's Encrypt, and downloads like WordPress. For these, the table says when they were tested.

For 0.11.0, 500 daily tasks of somebody who looks after databases were typed into j++ on Debian 13 with real keys. 291 of them were carried out to the end, and the result was checked. For 201 the right screen was opened and read, but not every one was filled in and done. 8 are talks and planning, so nothing for a program. For backups, copies and moves, every row was compared before and after: MariaDB and PostgreSQL, back to a minute, one table out of a backup, encrypted backups, live copies on up to three servers, swapping the main server and its copy, clusters where another server takes over (Galera and Patroni), moving to another server, and from SQL Server. Also MongoDB on three servers, a company login (OpenLDAP) for database users, and the way from 0.10.2 to 0.11.0. Then the tests of all areas ran again, also mail, VPN (WireGuard: only its files) and monitoring, and every job was opened and left with Esc on Debian 13, without a crash. Again a container couldn't do the things that the paragraph above names. Debian 12, PuTTY and ARM: not again for 0.11.0.

After that, 36 of the 500 tasks moved inside the database or Redis: database users and their rights (also saving, copying and bringing them back), emptying a database or Redis, the keys of Redis, and looks into tables. So the jobs for them are gone, and 1048 are left. A database that is moved to another server goes without its users now, and the company login sets up only the server: who may log in is said inside the database. Both were tried with a second server and a real LDAP server. Linux commands that send SQL into a database (createuser, dropdb, mysql -e, psql -c and so on, also behind sudo, a pipe or a file) were typed too: j++ ran none of them and named the Linux shell, and there they worked. For these sentences, the commands that j++ shows were sent to a real MariaDB and a real PostgreSQL. Refused were only commands with a stand-in word like `column` or `name` in them, commands about something that isn't there, and two that the data didn't allow. With real keys: make a user, give rights, change the password, lock and delete the user; empty a database and take it back with one `undo`; look at the keys of Redis, change one and delete all. No password was found in the history or in a log afterwards. Then the tests of the databases (without MongoDB and CouchDB in Docker), every job and every menu of the right mouse button ran again. The other areas were not done for real again after this change.

For 0.13.0 the screens are new, not the jobs behind them. Everything was built first, then the whole check ran on clean copies of Debian 13 and only collected what went wrong. After the repairs, which were all in the drawing and the mouse, everything with screens ran again. All 1050 jobs were opened, left with Esc and opened again from the menus of the right mouse button, without a crash. The tests of all areas and menus were done for real, once, before the repairs; those that failed need something a container doesn't have (NFS, printers, special network cards, a whole machine, the shared port of Docker Swarm). With real keys and a real mouse, at 80 x 24 and 124 x 42: the Live view (sorting, End task, Restart the service, Lower the priority, Open logs, Hold), Ctrl+F, folders, several files at once, the Trash and what lies inside it, packed files, reading, writing and saving texts, logs, the live log, backups and the files in them, database backups, discs, captured traffic, recordings, the live home screen, a second server over SSH and one that doesn't answer, Browser with the real w3m, and a walk through every area. In PuTTY for Linux: the window that grows from 80 x 24 to 124 x 42 and back, the first question, the home screen and Keep it running. The Windows command prompt and PuTTY on Windows: not tried yet. An open home screen needs about 2 to 3% of one processor. Debian 12 and ARM: not again for 0.13.0.

For 0.14.0 the whole check ran twice on clean copies of Debian 13: once after the home screen, the alerts page, the Settings and Back were built, and once more after the 30 new jobs. Both times everything was built first, the check only collected what went wrong, and the repairs came afterwards, together. Of the 308 tests of the areas and menus in the second check, 249 were good, 36 were left out because their program isn't there, and 23 failed. (41 of the good ones had nothing to do, because they need a second server or an empty disk.) Two of the 23 were mistakes of j++: "show the mail that is waiting" found a new job instead of the mail, and one card in the Settings needed 25 seconds when nothing keeps the clock right. Eleven were mistakes in the tests. All 13 were repaired and done again, and are good now. The other ten need something that a container doesn't have: NFS, printers, special network cards, a speed limit in the kernel, a whole machine, a pool of disks, and the shared port of Docker Swarm. All 1091 jobs were opened and left with Esc, and 1074 lines in the right-click menus of 227 things were started, without a crash.

The new jobs were done for real too, with two servers for "a server like this one". Not completely real: a start option for the kernel (the test servers don't start by themselves), an ISO to a USB stick (a pretend stick), and an older version of a package (from a small shelf of our own, not from Debian's archive). Each of the eight new ready-made apps was started and tried: a login to RabbitMQ and SonarQube, a message through Kafka, a bucket in RustFS, a line in Loki, the first password of Jenkins, the keys of HashiCorp Vault, the page of Jaeger.

800 daily tasks (200 each of site reliability engineers, database administrators, DevOps engineers and Linux admins) were typed as plain sentences. For 749 the right job is on top of the list, before it was 598. 18 are not possible yet, and j++ says so. 21 are nothing for a program like this.

For 1.0.0 everything was built first. Then one full scan only collected what went wrong, the logs were read together, and the repairs came in one go. On clean copies of Debian 13, 277 groups of jobs were done for real, and 14 failed. On Debian 12, 138 groups were done for real, for the first time so many, and 13 failed. Every one of the 1164 jobs was opened, left with Esc, and opened again from the menus of the right mouse button, without a crash. After the repairs everything ran once more on fresh servers. What still fails there needs something that a container doesn't have: folders shared with NFS, printers, special network cards, and the shared port of Docker Swarm. On Debian 12 a name for a changing address is the only one left, because the test network doesn't tell a server its address on the internet.

New in this scan:

- **Dangerous answers.** 25,560 answers that try to trick a program (quotes, `;`, `$(...)`, line breaks, options that start with a minus) were given to the fields of all jobs. None of them was ever run by a shell. Passwords never stood on a command line, in the history, or in a file that everybody may read.
- **Very big servers.** With 3,000 people, 1,500 services, 120 apps in containers and many log files, every job opens within 4 seconds, where some needed up to a minute before. The one exception is the comparison of every file of the system with its package: 14 seconds.
- **Two admins at once**, changing the same file: the second one is told, and nothing is lost.
- **Removing j++:** nobody is locked out, and keys, sites and databases stay.

**The list of questions.** After that, more than 1000 questions were written down, like "Does a click on Back lead Home when the last screen was Home?", "Can I read what I type into the search field of google.com?" or "Is the number under RUNNING what the server itself says?". The whole list is in `tests/qa/QUESTIONS.md`. About 720 of them are answered by a program that sits at a real terminal, types, clicks and reads the screen: the home screen and its clock, every one of the 1164 jobs started with the mouse alone and left with a click on Back, Favorites over updates and new installations, the Live view, switching between three servers, the Browser on 25 real websites, readable colours, seven window sizes and how long everything takes. The others are the real jobs: they change a server, and Linux commands look whether the result is right. First the whole list only collected what went wrong, then the repairs came together, and then the whole list ran again. It found about 40 mistakes in j++, for example a clock that was wrong in another time zone, favorites that got lost when two windows were open, and a screen that stood still when another server broke down. The second time found one more (a service that was restarted many times in a few seconds couldn't be restarted on other servers), the third time one sentence that should have been gone. In the end all 1050 questions were answered with yes. The long jobs on whole virtual machines, like disks, kernels and virtual machines, ran twice, and all others three times.

**Virtual machines** were made, started, stopped, restarted, paused, copied, renamed, enlarged, put back to a snapshot and deleted for real on a whole machine, once by typing and once with the mouse alone.

For 1.1.0 the questions came first, before any code: for each of the three new things every way to use it, and then all the other parts of j++ that it could harm, like Files, Favorites, search, the Linux shell, History, undo and the other boxes of the home screen. The code was written to fit them. Then all unit tests ran, and every new and every changed question, on three servers with Debian 13. This was no full check: what 1.1.0 doesn't touch was tested with 1.0.1. The one question about virtual machines that changed needs a whole machine, and the one about tmux a server of its own. Both wait for the next full check.

For 1.0.1 a tester's checklist for a whole operating system was worked through first, with 1.0.0: 18,050 different checks that only collected what went wrong. 20 mistakes came out of it. They were repaired together, and then the checks of everything that had changed, and of all screens, ran again with 1.0.1 and found a few more, which are repaired too:

- **Screens, mouse and keys:** all 708 questions that a program answers at a real terminal. Every one of the 1164 jobs was started with the mouse alone, and left again. 2,274 clicks on the pictures of the home screen in six window sizes: none of them opens anything.
- **Odd surroundings:** all jobs opened and left with Esc on a server with nothing installed (Debian 13 and 12), without internet, without admin rights, in German, and with a full disk.
- **Wrong and dangerous answers:** 4,582 answers that can't be right, and 23,975 that try to trick a program. None of them was ever run.
- **Undo** of all repaired jobs, compared file by file.
- **Three servers as a cluster:** MariaDB and PostgreSQL, with a main server that fails while programs keep asking.
- **The search:** every job is found by its own name, 5,820 ways of typing it. One finds another job first.

From now on every job has its line in `tests/qa/JOBS.md`, and a new job without a check of its own makes the unit tests fail.

800 daily tasks (200 each of site reliability engineers, database administrators, DevOps engineers and Linux admins) were typed as plain sentences once more. For 766 the right job is on top of the list. One is not possible yet, and j++ says so. The others stand further down in the list, are Linux commands that j++ sends to the Linux shell, or are nothing for a program like this.

| Where | What |
|---|---|
| Debian 13 on a PC (amd64), in a container | The eight older areas and all menus, except what needs a whole machine |
| Containers and whole virtual machines (amd64) | **Virtual machines:** make, start, stop, resize, snapshots, copies, screen, disks, networks, from a disc and from a disk image, with a small test system (CirrOS). For 0.8.1 also "Debian 13, ready to use": downloaded, started, and logged in as its new admin; and the installation disc of Debian: downloaded and started, up to its first question. Linux systems (LXC) with Debian, and for 0.8.1 with Ubuntu 24.04, Alpine 3.25, Fedora 45 and Rocky Linux 9 |
| Whole virtual machines (amd64) | **Local network:** addresses, names, blocked websites, internet sharing, ports sent on, web proxy and time, each with a second computer that uses them. VPN: WireGuard and OpenVPN with a second computer, the code for phones, and joining the VPN of somebody else. Shared folders for Linux (NFS) |
| Containers (amd64), two of them as two servers | **Mail server:** sending and receiving with a second mail server, mailboxes, spam, mail in the browser, and what the domain needs, with a domain that exists only there. **Monitoring:** graphs with 40 days of numbers, websites, a second server, a switch (played by a program), Grafana, logs of a second server. **Sharing visits**, **a second server that takes over**, and **Docker Swarm** with two servers |
| A whole virtual machine (amd64) | **Kubernetes** on one server. **Printers** with a program that plays a modern network printer. **Room per person** (quota), and **network disks** (iSCSI), where the machine gave a disk and used it itself |
| Containers (amd64), two of them as two servers | The new jobs of 0.7.0. **Websites:** WordPress, Nextcloud and other ready-made apps, sites from git, several versions of PHP, Apache, statistics, a certificate for all names of a domain (with Let's Encrypt's test server and a real DNS server). **Databases:** a live copy on the second server, and the copy as the new main one, slow questions, MongoDB and CouchDB. **Shared files:** folders that stay the same on two servers, cloud drives (with a stand-in for Amazon S3), versions of files. **Users:** lists of people, recordings, an own directory (OpenLDAP) |
| Containers (amd64), some with a second server | The new jobs of 0.8.0. **Containers:** change and limit an app, health checks, an own registry, ready-made apps, updates by themselves, a scan for security holes. **Networking:** a second address, VLAN, joined cards, bridges and routes with four ways of setting up a network (Debian's own, systemd-networkd, Netplan, NetworkManager), capture traffic, wake a computer, a name for a changing address, a web proxy. **Security:** viruses (with the harmless EICAR test file), rootkits, an alarm for changed files, own certificates, the safe for passwords, rules for what goes out, and blocked countries. **Upkeep:** encrypted backups here, on a second server and in a cloud (WebDAV), log files, limits for a service, a job when a file changes, keyboard, a battery (played by a program) |
| Whole virtual machines (amd64) | The new jobs of 0.8.0 that need one: Wi-Fi (with two pretend Wi-Fi cards), which program uses the network, speed and a speed limit, encrypted disks, AppArmor, USB devices (with a pretend keyboard that was plugged in and out), kernels and their modules, RAID with a disk that breaks, volume groups, Btrfs, ZFS, and a password at the start of the server. **Copy of the whole server:** made, then brought back on an empty and bigger disk of another machine. All 37,000 files were the same, except the few that belong to the way back itself. The same with a server that starts with UEFI. The older jobs with **printers**, **network disks** and **Docker Swarm** were done once more here |
| Debian 12 | The move from Debian 12 to 13, done by j++ on a small system, three times. All 910 jobs were also opened on Debian 12, without a crash. For 0.14.0 all 1091 jobs were opened there once more, without a crash; they were not done for real. 0.6.0 and 0.7.0 don't start on Debian 12; 0.8.0 does again |
| Debian 12, for 1.0.0 | 138 groups of jobs done for real, among them backups, databases, containers, break-in protection, a remote desktop, Ansible and monitoring. All 1164 jobs opened and left with Esc |
| Containers (amd64), two of them as two servers | The new jobs of 1.0.0. **Domain controller:** set up, people and groups, and a second Linux computer that joins the domain and logs in with a name from it. **Remote desktop:** a real login with the program FreeRDP from the server itself, and somebody who may not get in. Ansible on a second server, Terraform, names at Cloudflare (a stand-in), the settings of j++ on another server, own alert rules in Prometheus, and removing j++ |
| A whole virtual machine (amd64) | The new jobs of 1.0.0 that need one. **Kubernetes:** namespaces, settings and secrets, jobs at fixed times, storage, copies that follow the work, a chart of Helm, and the whole cluster saved and brought back. **Wi-Fi hotspot** with two pretend Wi-Fi cards. A volume made smaller, with its files compared before and after. Again: the copy of the whole server, kernels, encrypted disks and printers. **ZFS after an update of the kernel:** the pool was made with one kernel and the server started with the next one, and all 527 files in it were the same |
| A clean Debian 13 with the finished package | For 1.0.0: the update from 0.14.0, where the settings stayed the same, and removing it (only what people set for themselves stays in their home folders). The first start and one job of each new area. The jobs behind the right-click menus of the older areas and all 27 repairs of "What's wrong?": for 0.4.0 |
| Debian 13 on ARM (arm64), virtual machine | What needs a whole machine: disks, swap, clock, network address, firewall, services, scheduled jobs, backups, shared folders: for 0.4.0. All areas were done here for 0.3.1. For 0.8.0: every job was opened, and 15 groups of new jobs were done for real (Debian's own network setup, VLAN and routes, which program uses the network, encrypted disks, kernels and their modules, own certificates, the safe, what goes out, the alarm for changed files, encrypted backups, log files, limits, a job when a file changes, keyboard). The copy of the whole server doesn't work on ARM, because Debian has no program for it there; j++ says so. What came with 0.5.0, 0.6.0 and 0.7.0: not on ARM. For 1.0.0, 14 groups were done for real: a remote desktop with a real login, Ansible, Terraform, names at Cloudflare (a stand-in), own alert rules with Prometheus, firmware, an own directory, own certificates, folders that stay the same, and what j++ does with itself |
| PuTTY for Linux | For 1.0.0: j++ opens straight on the home screen, and the window grows from 80 x 24 to 124 x 42. The Browser: a search at DuckDuckGo, its results, google.com, and Close with the mouse. A sentence that opens a new job, its form, and What is new in j++. For 0.14.0: home at 124 x 42 and 100 x 30, clicks on its numbers and on the name of the server, Settings, the alerts and their menu, a new job from a sentence, folders and a log. For 0.13.0: the window that grows and shrinks, the first question, home and Keep it running at 124 x 42. For 0.12.0: home, folders, menus, texts and logs at 80 x 24 and 100 x 30. Before that, the older screens at 80 x 24. The arrows, Esc and typing: for 0.4.1. One click, double click, the menus of a box, a line, a file and an empty place, and Shift with the right button: for 0.4.0 |
| Network address | For 1.0.0 with all four ways of setting up a network: Debian's own `/etc/network/interfaces`, systemd-networkd, Netplan and NetworkManager |
| Company login | For 1.0.0: OpenLDAP, and Active Directory with a Samba domain controller |
| Certificates | With Let's Encrypt's own test server: for 0.4.0 |
| Screens | From 50 x 18 to large ones |

Not tested, so please look at these first:

- The page for `apt install j++` on GitHub itself. The same page, with a key only for the test, was tried from a computer next to it: a new install on Debian 13 and an update on Debian 12
- PuTTY on Windows
- A real Windows computer in the domain, and Remote Desktop from Windows. Both were done from Linux
- Signing in a runner at the real GitHub or GitLab, and changing a name at the real Cloudflare. They need accounts
- New firmware for real hardware. Virtual machines have none
- A real Wi-Fi card, a real battery (UPS), temperature sensors, a graphics card, and USB sticks on a real computer. The test machines have none
- The lists of blocked countries, of viruses and of security holes from their real websites, because the test machines couldn't reach them. The same jobs were done with small lists of our own
- The copy of the whole server with Secure Boot turned on, and on a server with RAID or volume groups
- Virtual machines on ARM with "Debian 13, ready to use", and a virtual machine with Windows
- Kubernetes: the download of k3s and Helm, because the test machines couldn't reach its website. The program itself came from its official Docker image. Also a second server in Kubernetes
- WordPress and Nextcloud: the download from their own websites, because the test machines couldn't reach them. The same files came from their official Docker images
- Cloud drives of the real Google, Dropbox and Microsoft, and the DNS of Cloudflare, Amazon and Google for certificates. They need accounts
- A network disk (iSCSI) between two real servers
- Oracle: installing it and moving a database from it, because the test machines couldn't reach its website. A real database in the cloud (Amazon RDS, Azure): it needs an account. A company login for database users with a real Active Directory
- Moving a database to a newer version, because Debian 13 has only one version of each
- A mail server on the real internet, with a real domain and a certificate from Let's Encrypt
- A real printer on paper, a USB printer, and a real router or switch
- A real phone in the VPN, and a server behind a router at home
- The real Let's Encrypt with a real domain, and a Microsoft domain controller
- Slack, Teams and mail providers for alerts: only a stand-in on the same machine

## Tests for developers

    cd tests && python3 -m unittest                                       quick, changes nothing
    sudo JPP_BREAK_THIS_MACHINE=yes python3 areas_test.py                  does the jobs of every area for real
                                                                          (the other areas_*.py belong to it)
    sudo JPP_BREAK_THIS_MACHINE=yes python3 menus_test.py                  does the jobs of the right-click menus for real
    sudo JPP_BREAK_THIS_MACHINE=yes python3 machine_test.py                breaks things and lets j++ repair them

The last three are only for a machine you throw away afterwards. Tests for programs that aren't there are skipped. A few need something extra, and are skipped without it:

- `JPP_DISK=/dev/vdb`: an empty disk. `JPP_ADDRESS=ADDRESS/24,ADDRESS/24,GATEWAY`: two free addresses. `JPP_RESTART=yes`: may install all updates. These work only on a whole (virtual) machine.
- `/root/cirros.img`: a small disk image for the tests of virtual machines. CirrOS is good for that.
- `JPP_PEER=ADDRESS`: a second server that you can throw away too. Root of this one must be able to log in there with a key.
- `JPP_DC=yes`: may make this server a domain controller. Only on a server of its own. `JPP_JOIN=ADDRESS`: a second server that joins that domain (it gets `JPP_JOINS` by itself).
- `JPP_AD=Administrator:PASSWORD`: a machine that can find the domain `firm.test`.
- `/opt/webapps/wordpress.tar.gz` and `/opt/webapps/nextcloud.tar.bz2`, with their checksum files: for the tests of ready-made web apps, where the internet isn't reachable.
- `/opt/pebble/pebble` and `/opt/pebble/pebble-challtestsrv`: Let's Encrypt's test server, for free certificates.
- `python3 robot.py look` opens every job and never says yes. `python3 robot.py esc` presses Esc everywhere. `python3 robot.py menus` opens the right-click menu of everything it can find and starts each line, also without ever saying yes. In all three, every command that changes something is stopped.

History and undo data: `~/.local/share/jpp/`. Settings: `~/.config/jpp/settings.json`.
Rebuild the .deb: `sh build.sh` (needs dpkg-deb). Remove j++: `sudo apt remove jpp`.
