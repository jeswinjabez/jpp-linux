# j++

A plain-English home screen for Debian servers, right in the terminal.

j++ puts a numbered menu on top of Debian. Pick an area by number, type what you need in plain English ("restart ssh", "what is filling the disk"), or type any Linux command and it runs as is. No AI, just keyword matching, so it works offline and gives the same answer every time.

![The j++ home screen in PuTTY at 80 x 24](docs/home.png)

## Features

- **Made for PuTTY:** everything is text, in 256 soft colours, and fits PuTTY's standard 80 x 24 window. The number pad, Home, End and the mouse work. Without UTF-8 or colours j++ falls back to plain characters.
- **Eight areas:** Websites, Databases, Shared files, Users, Containers, Networking, Security and Upkeep, with bars for disk, memory and processor on top.
- **Numbered cards:** press the number or move with the arrows. Options 1 to 8 hold the common jobs, 9 is More.
- **Capital letters, then Enter:** L Linux shell, A everything you can do in the chosen area, U undo, Q exit. `/` searches and `?` helps. Tab fills in a suggestion.
- **Theme:** type `theme` to choose round or square corners, or simple colours. j++ asks once in PuTTY, because only you can see which corners your font draws well.
- **Plain English:** synonyms ("stop", "pause", "turn off"), typos and partial words ("mem", "serv") all work. When a word fits several things, j++ shows a short numbered choice.
- **Linux passthrough:** any real Linux command runs directly. Only clearly destructive ones (like `rm -r` or `mkfs`) ask you to type yes.
- **What's wrong?** Type "nginx won't start", "what's wrong", or paste an error message. j++ looks at the machine, explains the cause in plain words and offers a fix. Nothing changes before you say yes. It knows about 30 common problems: disk full, port in use, permission denied, out of memory, DNS, certificates, broken installs and more. For a mistake in a settings file it shows the line, and offers the last copy that worked if it has one.
- **Create report:** when nothing matches, j++ puts the relevant logs in one file (`~/jpp-reports/`) for somebody who knows Linux. Passwords and keys it recognises are taken out. Nothing is sent anywhere.
- **Look-only mode:** everybody can look around, and changes ask for an admin's password. Turn it on under Security › More, or type `lock`.
- **Lock-out guard:** j++ refuses commands that would block remote login (SSH) or remove the last admin.
- **Live counts:** the home boxes show what is going on ("2 running", "4 updates", "62 GB free").
- **Files:** Shared files › Browse files, with Ctrl+C, Ctrl+X and Ctrl+V. Pasting never overwrites without asking, and undo takes it back.
- **Linux shell:** capital L and Enter opens the normal shell. Type `exit` or `j++` to come back.
- **Undo:** changes to services, sites, config files, files and installs can be undone.
- **Mouse:** single click selects, double click opens.

## Install (Debian 12 or 13)

Download `jpp_0.2.1_all.deb` from the Releases page, then:

```
sudo apt install ./jpp_0.2.1_all.deb
j++
```

Open j++ on every login (optional):

```
sudo mkdir -p /etc/jpp && sudo touch /etc/jpp/autostart
```

Remove it: `sudo apt remove jpp`

## Status

Version 0.2.1 is a test version. Browsing files and most of Upkeep and Websites (nginx) work. Networking, Users and Security mostly show information. Databases, Containers and the other options marked "soon" come later and show the matching Linux command meanwhile.

Good to know:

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
- `src/jpp/theme.py`: colours, characters, and finding out which terminal this is
- `src/jpp/spec.py`: the eight areas, their options and plain-English phrases
- `src/jpp/match.py`: plain-English matching
- `src/jpp/actions.py`: what each option does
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
- `tests/`: `cd tests && python3 -m unittest` (`machine_test.py` breaks a throwaway machine on purpose, see the top of that file)
- `TESTING.md`: how to test in a Debian virtual machine

## License

MIT. See [LICENSE](LICENSE).
