"""The manual of j++: one text, for "read the manual" inside j++ and, written for man, for "man j++" in Linux."""
from . import __version__

PARTS = [
    ("NAME", ["j++ - a plain-English home screen for Debian servers"]),
    ("SYNOPSIS", ["j++ [WORDS...]", "j++ --check | --version | --help"]),
    ("DESCRIPTION", [
        "j++ opens a home screen in the terminal. It replaces the commands of Linux by simple English words and by things to click. The commands of databases and other programs stay as they are: those you type inside the program.",
        "Before j++ changes something, it shows the real Linux commands and asks. Most changes can be taken back: type undo.",
        "With WORDS, j++ opens and does that right away, like: j++ show the disks",
    ]),
    ("WHAT YOU CAN TYPE", [
        "A number opens the option with that number.",
        "Plain English does a job, like: add a person, open port 443, why is the server slow",
        "Any Linux command runs as it is, like: ls -l /etc",
        "The key L opens the Linux shell. Type j++ there to come back.",
    ]),
    ("KEYS AND MOUSE", [
        "Esc goes one step back. A click on Back does the same.",
        "The arrows move the mark or the pointer, Enter opens.",
        "Ctrl+F searches in the window that is open. On the home screen it searches everything.",
        "One click chooses a line, a double click opens it, the right mouse button shows what can be done with it. Where the mouse has no right button, the key F10 does the same.",
        "In a list of files Ctrl+C, Ctrl+X and Ctrl+V copy, cut and paste. Del moves to the Trash.",
    ]),
    ("OPTIONS", ["--check    prints how the server is in one line. The result is 1 when something is wrong.", "--version  prints the version.", "--help     prints a short help."]),
    ("FILES", [
        "/etc/jpp                     what j++ set up on this server, like the list of servers, backups and jobs",
        "~/.config/jpp/settings.json  the settings of one person",
        "~/.local/share/jpp           the history of one person, for undo, and the Trash",
        "/etc/jpp/autostart           when this file is there, j++ opens at every login",
        "/etc/jpp/look-only           when this file is there, nobody can change anything with j++",
    ]),
    ("REMOVE IT", ["sudo apt remove jpp   takes j++ away. What it set up goes on: backups and other jobs that need j++ itself rest until it is back.",
                   "sudo apt purge jpp    also takes away its lists and settings, and the jobs that only work with it. Keys and passwords that other programs use stay in /etc/jpp."]),
    ("HELP", ["https://github.com/jeswinjabez/jplusplus"]),
]


def text():
    """For the screen. The names of the parts are headings there."""
    return "\n\n".join(f"## {title.capitalize()}\n\n" + ("\n" if title in ("SYNOPSIS", "OPTIONS", "FILES", "REMOVE IT") else "\n\n").join(lines) for title, lines in PARTS)


def roff():
    """The same for man."""
    def safe(line):
        line = line.replace("\\", "\\e").replace("-", "\\-")
        return "\\&" + line if line.startswith((".", "'")) else line
    out = [f'.TH "J++" "1" "" "j++ {__version__}" "j++"']
    for title, lines in PARTS:
        out.append(f'.SH "{title}"')
        if title in ("SYNOPSIS", "OPTIONS", "FILES", "REMOVE IT"):
            out += [".nf", *map(safe, lines), ".fi"]
        else:
            out.append("\n.PP\n".join(map(safe, lines)))
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    print(roff(), end="")
