# j++

A plain-English home screen for Debian servers, right in the terminal.

j++ puts a numbered menu on top of Debian. Pick an area by number, type what you need in plain English ("restart ssh", "what is filling the disk"), or type any Linux command and it runs as is. No AI, just keyword matching, so it works offline and gives the same answer every time.

## Features

- **Eight areas:** Websites, Databases, Shared files, Users, Containers, Networking, Security and Upkeep, with a status bar showing health at a glance.
- **Numbered menus:** options 1 to 8 hold the common jobs, 9 is More.
- **Plain English:** synonyms ("stop", "pause", "turn off"), typos and partial words ("mem", "serv") all work. When a word fits several things, j++ shows a short numbered choice.
- **Linux passthrough:** any real Linux command runs directly. Only clearly destructive ones (like `rm -r` or `mkfs`) ask you to type yes.
- **Linux shell:** capital L and Enter opens the normal shell. Type `exit` or `j++` to come back.
- **Undo:** changes to services, sites, config files and installs can be undone.
- **Mouse:** single click selects, double click opens.

## Install (Debian 12 or 13)

Download `jpp_0.1.0_all.deb` from the Releases page, then:

```
sudo apt install ./jpp_0.1.0_all.deb
j++
```

Open j++ on every login (optional):

```
sudo mkdir -p /etc/jpp && sudo touch /etc/jpp/autostart
```

Remove it: `sudo apt remove jpp`

## Status

Version 0.1.0 is an early test version. Upkeep and Websites (nginx) work fully. Networking, Users and Security show information. The other areas are coming soon and show the matching Linux command meanwhile.

## Build from source

```
sh build.sh
```

This makes `dist/jpp_<version>_all.deb`. The package is named `jpp` because apt doesn't allow `+` at the end of a name, but the command is `j++`.

## Project layout

- `src/jpp/app.py`: screens, input, Linux passthrough, L shell
- `src/jpp/spec.py`: the eight areas, their options and plain-English phrases
- `src/jpp/match.py`: plain-English matching
- `src/jpp/actions.py`: what each option does
- `src/jpp/system.py`: health, services, nginx sites
- `src/jpp/history.py`: history and undo
- `packaging/`: Debian package files and the j++ launcher
- `TESTING.md`: how to test in a Debian virtual machine

## License

MIT. See [LICENSE](LICENSE).
