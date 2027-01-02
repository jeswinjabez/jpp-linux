# What is new in j++

## 1.1.0

**Every step as a Linux command**

- `L` opens the Linux shell, and above it stands everything you did in j++ as the matching Linux command: folders, files, lists you looked at, changes, undo. The Up arrow brings each one back, to run it again or to change it
- Live view and other screens that refresh by themselves stand there once
- Passwords, keys and tokens are never in them. A command that had one is only a note (`#`), so that Enter runs nothing wrong
- j++ keeps them only while it is open. They don't go to History, to the log of the server or to your `.bash_history`

**Linux right in a folder**

- `L` and Enter in a folder opens the Linux shell in that folder
- `./hello.sh` and Enter runs that program. Before, it only chose the file
- What `sh`, `bash` and `python3` say with a file stays on the screen until you press Enter

**Home screen**

- One click only chooses a box, everywhere in it, also in Favorites. A double click opens: the picture the box itself, a number, a line or a favorite its own place
- The name of a server is the only exception: one click, and all boxes show that one. The line at the top and the keys at the bottom need one click, as before
- Repaired: with more servers than fit in the box Machines, the line "5 more >" lay on top of the last one, and a click there switched to a server that couldn't be seen

## 1.0.1

A full check of 1.0.0 with 18,050 different checks found 20 mistakes. All of them are repaired here, and so are the ones that the check of this version found.

**Home screen**

- A click on the picture of a box, once or twice, only chooses the box. Only the numbers and words at the bottom open something, and in Security also the firewall and the failed logins. Names of machines and favorites work as before
- The certificates of all sites count, not only the ones from Let's Encrypt, however the line in the settings is written

**Search**

- "Please restart nginx" and "can you show me the logs" find the same as without the polite words
- A typing mistake in the name of a job is understood, also when it turns into another real word
- "Port", "certificate", "status", "search" and "move to trash" offer what you would expect on top

**Doing and undoing**

- Undo of the first firewall setup works. j++ stopped it before, to keep you from locking yourself out
- Undo takes away the empty folders, groups, certificates and services that came with a job, and brings back a timer that was there before
- Undo of "log in with a code" no longer needs a second try
- Turning on the list of slow questions no longer keeps PostgreSQL from starting after it is turned off again
- A database cluster that takes over by itself (Patroni): other servers can be allowed to connect, on all its servers at once
- When the main server of such a cluster fails, no program hangs any more. The shared address asks at once who is in charge, and a copy that only waits is not called broken
- Updates on other servers wait for updates that are already running there
- A printer that the network announces by name can be added on a fresh server too
- Changing the settings of Docker starts the apps again that ran before
- Open files of a database: j++ looks what the database really got, and says so when it is less

**Trouble**

- When an installation was cut off halfway, j++ offers to finish it before the next one
- A full disk no longer stops the alerts and the report. The report is shown even when it can't be saved
- People without admin rights read one plain sentence, and not "Permission denied". j++ no longer tells them "No errors" or "Nobody" when it wasn't allowed to look
- Files with a line break or a blank at the end of their name can be moved, copied and deleted
- The Browser says in one plain sentence why a website didn't open, without the technical page below it
- Wrong answers are refused where you type them: addresses like 300.1.1.1, ports that don't exist, two lines in a field for one
- A damaged history or list of servers no longer stops j++ from starting

**Screens**

- Emoji, Chinese and Japanese letters keep the boxes straight
- Very old terminals (vt100, ansi, xterm-mono) work
- The package says how much room it needs

## 1.0.0

The first full version of j++. You look after a Debian server in plain English or with the mouse, without knowing the Linux commands. It can do 1164 jobs, on Debian 12 and 13.

**A new address**

- j++ is at https://github.com/jeswinjabez/jplusplus now. The command stays `j++`, and the package stays `jpp`. An install line with the old address still works

**New**

- **A real browser:** every website opens, also the ones with programs in them, like google.com. Links, buttons and fields work with the mouse, and what you type is easy to read. Back and Close are always there. It starts with the search of DuckDuckGo
- **Home screen:** the clock runs every second and follows the time zone. Only the numbers and the lines can be clicked, and not the pictures. There is no question at the start, and Back goes to the screen you came from
- **Favorites** stay after an update and after a new installation
- **Live view** sorts by every column. A second click turns it round
- **Machines:** your virtual machines show up by themselves. After a click on a machine, every box is about that one. A machine that is down shows after about 20 seconds
- **Nothing to type before something is deleted:** press Y or click, and then once more
- **Waiting never stops the screen:** Esc and Back work at once. A change that began is finished, also when the connection breaks, and Ctrl+C puts everything back
- **Folders:** Back goes to where you came from, and the box Up is the folder above
- **j++ looks after itself:** update j++, see what is new, copy your settings to another server, read the manual (also `man j++`), remove j++
- **Kubernetes:** namespaces, settings and secrets, jobs at fixed times, storage, copies that follow the work, ready-made apps with Helm, and a copy of the whole cluster
- **For DevOps:** playbooks of Ansible, Terraform, runners for GitHub and GitLab, images for several kinds of processors, names at Cloudflare
- **Windows computers:** one login for all of them (a domain controller), and a desktop on this server that Remote Desktop opens
- **Also new:** your own alert rules, a Wi-Fi network made by this server, new firmware, and volumes that can get smaller

**Better**

- **Safer:** two admins at the same time don't undo each other's work. Removing j++ never locks anybody out and never takes keys away
- **Quick on very big servers:** with 3000 people, 1500 services and 120 apps, every job opens within a few seconds. Some needed up to a minute before. j++ itself starts three times as fast
- **Debian 12:** one file out of a backup, the pool of connections for PostgreSQL, encrypted backups, the settings of Docker and the break-in protection work there as well

**Repaired**

- A ZFS pool stays after the next update of the Linux kernel
- PostgreSQL's port is changed in the real line, not in an example in a comment
- j++ waits until Debian's own daily updates are really done
- A program that belongs to another one that is there already (like postfix beside dovecot) is installed too
- The search for security holes never shows an older result
- A recorded session stays with the person it belongs to, even when a new account gets the number of a deleted one
- A change of the network waits until the undo of the one before is through
- j++ waits for the print service while it is busy, and "What's wrong?" finds and repairs printing that hangs 25 seconds at a time
- A service that was restarted many times in a few seconds can be restarted on other servers too

**Also new if you come from 0.13.0** (0.14.0 had no release of its own)

- A click on a number on the home screen opens its own place. A click on the server's name shows another server in all boxes
- Visits of each minute against the average of the last two hours
- A page with all alerts in plain words, Settings at the top, and an orange Back on every screen
- Eight more ready-made apps, and about 400 more sentences that j++ understands

**Not tested yet**

These should work, but they were not tried on the real thing before this release:

- **A real Windows PC:** PuTTY on Windows, a Windows computer in the domain, and Remote Desktop from Windows. All three were tried from Linux
- **Real accounts:** runners that sign in at GitHub or GitLab, and names at Cloudflare
- **Real hardware:** a real Wi-Fi card, and new firmware. Wi-Fi was tried with cards that Linux only pretends to have, and firmware not at all, because virtual machines have none

The whole list: https://github.com/jeswinjabez/jplusplus/blob/main/jpp/TESTING.md

Something doesn't work? Tell us: https://github.com/jeswinjabez/jplusplus/issues/new

## 0.14.0

- Everything on the home screen that is a number or a picture opens its own place with one click. A click on the server's name shows another server in all boxes
- Visits of each minute against the average of the last two hours
- A page with all alerts in plain words, Settings at the top, and an orange Back on every screen
- 30 new jobs, eight more ready-made apps, and about 400 more sentences that j++ understands

## 0.13.0

- The home screen with live numbers in seven boxes, in orange and white dots. The window grows when j++ opens
- Live view: what uses the processor, the memory, the disks and the network right now
- Ctrl+F in texts and logs. The license is now the Apache License 2.0

## 0.12.0

- Folders and texts to click: copy, cut, paste and the Trash, and a clean page to read and write texts
- Several servers on one home screen

## 0.11.0

- Plain English stands for Linux commands only. What is inside a database goes with SQL, after the database is opened
- Every setting of the databases in plain words, going back to any minute, and databases on several servers

## 0.10.0

- Questions about the server in SQL, which only read: `select users where permission = 'admin'`

## 0.9.0

- The home screen with boxes and Favorites. `L` opens the Linux shell

## 0.5.0 to 0.8.0

- VPN, virtual machines, mail server, monitoring, printers, Kubernetes, Docker Swarm, load balancing, RAID and encrypted disks

## 0.4.0

- Menus on the right mouse button, and one form for every job

## 0.1.0 to 0.3.0

- The first versions: plain English in the terminal, with the real commands shown before anything changes
