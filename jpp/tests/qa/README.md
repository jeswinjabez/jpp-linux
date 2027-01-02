# The QA checks of j++

The full check of a version is all of this together:

| Part | Where | About how many checks |
|---|---|---|
| Every job: opened by mouse and keys, and done for real | `JOBS.md` is the list, `areas_*.py`, `menus_*.py` and `gaps/` do it | every job that j++ has |
| Questions like "Does a click on Back lead Home when the last screen was Home?" | `QUESTIONS.md` is the list, by area | 1,148 |
| Every job opened and left in odd surroundings: nothing installed, no internet, no admin rights, German, a full disk | `../robot.py` | 2,300 for each |
| Wrong and dangerous answers in every field | `../hostile.py` | 24,000 |
| A very big server | `../big.py` | |
| The unit tests | `../test_*.py` | 540 |

**A new feature always comes with its QA case, in the same change.** For a new job: a check that does it for real, and then `python3 jobs.py`, which writes `JOBS.md`. Without that the unit tests fail. For something new on a screen: a question in the list `s_*.py` it belongs to, and in `QUESTIONS.md`.

817 of the questions are answered here: j++ runs on test servers in a real terminal, and a program types and clicks like a person and reads the screen. The others are the real jobs in `areas_*.py` and `menus_*.py` one folder up. They change a throwaway server and look with ordinary Linux commands whether the result is right.

What it needs: Docker, `pip install pyte pillow`, and these servers:

| Server | What it is |
|---|---|
| `h1`, `h2` | Debian 13 with systemd and j++, with nginx, MariaDB, PostgreSQL and Docker in them. root of `h1` may log in on `h2` |
| `f1`, `h3` | the same, for the checks that change Favorites, look and search, and for commands in a folder (`s_folder.py`, with the people `anita` and `jo`, who may use sudo) |
| `br1` | the same, with Chromium and the person `anita` |
| `p13`, `p12` | made by `s_install.py` itself: Debian 13 and 12 with nothing in them |
| a whole virtual machine | Debian 13, for everything about virtual machines. `where.py` says how to name it |

Run one list, a part of it, or only what wasn't right the last time:

    python3 s_home.py h1
    python3 s_live.py f1 "sort by"
    python3 s_folder.py h3
    python3 s_commands.py h2
    python3 s_browser.py br1 again

`s_machines.py` stops `h2` for a moment, so nothing else may use it then. On a busy computer a click can come too early, and a check fails for no reason: run `again`.

`gaps/` holds checks of single jobs, one line each. They need only a throwaway server with the tests on it, and the ones with `two_servers` or `three_servers` in their name the others too (`JPP_PEER`, `JPP_CLUSTER`):

    JPP_BREAK_THIS_MACHINE=yes python3 gaps/database_settings.py

`stall_run.py` takes the place of `/usr/lib/jpp/run.py` on a test server and writes down every moment in which j++ didn't answer for more than 1.2 seconds, and what it was doing.
