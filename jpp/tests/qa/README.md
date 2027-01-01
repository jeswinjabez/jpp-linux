# The QA checks of j++

More than 1000 questions, like "Does a click on Back lead Home when the last screen was Home?". `QUESTIONS.md` is the whole list, by area.

About 720 of them are answered here: j++ runs on test servers in a real terminal, and a program types and clicks like a person and reads the screen. The others are the real jobs in `areas_*.py` and `menus_*.py` one folder up. They change a throwaway server and look with ordinary Linux commands whether the result is right.

What it needs: Docker, `pip install pyte pillow`, and these servers:

| Server | What it is |
|---|---|
| `h1`, `h2` | Debian 13 with systemd and j++, with nginx, MariaDB, PostgreSQL and Docker in them. root of `h1` may log in on `h2` |
| `f1` | the same, for the checks that change Favorites, look and search |
| `br1` | the same, with Chromium and the person `anita` |
| `p13`, `p12` | made by `s_install.py` itself: Debian 13 and 12 with nothing in them |
| a whole virtual machine | Debian 13, for everything about virtual machines. `where.py` says how to name it |

Run one list, a part of it, or only what wasn't right the last time:

    python3 s_home.py h1
    python3 s_live.py f1 "sort by"
    python3 s_browser.py br1 again

`s_machines.py` stops `h2` for a moment, so nothing else may use it then. On a busy computer a click can come too early, and a check fails for no reason: run `again`.

`stall_run.py` takes the place of `/usr/lib/jpp/run.py` on a test server and writes down every moment in which j++ didn't answer for more than 1.2 seconds, and what it was doing.
