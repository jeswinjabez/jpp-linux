# What is new in j++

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
