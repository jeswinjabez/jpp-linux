# Helping with j++

Thank you for helping. You don't need to be a programmer: a clear report about something that doesn't work helps just as much.

Found a security problem? Please don't open an issue for it. [SECURITY.md](SECURITY.md) says what to do.

## Report a bug

Open an [issue](https://github.com/jeswinjabez/jplusplus/issues/new) and tell us:

1. What did you type or click?
2. What happened?
3. What should have happened?
4. Which version of j++ and Debian is it, and which terminal (PuTTY, Windows Terminal ...)?

In j++ itself, type `report a bug`. That page shows the versions, and the last mistake that j++ noticed, ready to copy. j++ sends nothing by itself.

**Everybody can read an issue.** Take out names, addresses, passwords and keys first. This also goes for a file from Create report: j++ takes out the passwords and keys that it recognises, but please look through it yourself.

## Suggest something new

Open an issue and tell us what you want to get done on your server, and which Linux commands you use for it today. For a bigger change, please ask in an issue before you build it, so that no work is lost.

What fits into j++:

- **It takes the place of Linux commands, and of nothing else.** What is inside a database, in Redis or in another program goes only with its own real command
- **Simple English** on every screen, without technical words where a plain one will do
- **Debian 12 and 13**
- **Only the terminal:** no web page, and no open port
- **No AI, and nothing is sent anywhere**

## Change the code

j++ is written in Python, with nothing but Python's own library. It must run with Python 3.11, the one of Debian 12.

    git clone https://github.com/jeswinjabez/jplusplus
    cd jplusplus/jpp
    python3 src/run.py           starts j++ from the source
    sh build.sh                  makes dist/jpp_<version>_all.deb

Careful: also when it is started like this, j++ really changes the computer it runs on. Use a virtual machine.

Then:

1. Make a fork and a branch.
2. Change one thing at a time, and add a test for it in `jpp/tests`. **A new job or feature comes together with its QA case:** a check that does it for real (`areas_*.py` or `qa/gaps/*.py`), its line in `qa/JOBS.md` (run `python3 qa/jobs.py`), and for something on a screen a question in one of the lists `qa/s_*.py`. Without the check of a new job, the unit tests fail.
3. Run the tests (see below).
4. Open a pull request. Say what was wrong or missing, what is different now, and where you tried it.

Please keep to these:

- Everything that changes the server is shown first, and can be undone where that is possible. Before something is deleted for good, j++ asks twice
- What people type never goes into a command without quoting, and passwords never stand on a command line
- Every job also works with the mouse alone
- If people will notice the change, `jpp/CHANGELOG.md` gets a line

"Project layout" in the [README](README.md#project-layout) says what is in which file.

## Run the tests

The unit tests change nothing on your computer. They take about three minutes:

    cd jpp/tests
    python3 -m unittest

GitHub runs them for every pull request on Debian 13 and 12. It also builds the package, installs it and removes it.

There are more tests, which do the jobs of j++ for real: they add people, change disks and break services on purpose. **Run them only on a machine that you throw away afterwards.** [TESTING.md](jpp/TESTING.md#tests-for-developers) says how.

## License

j++ is under the [Apache License 2.0](LICENSE). What you send in for j++ comes under the same license (section 5 of it). You keep the copyright of your work, and there is nothing extra to sign. Please send in only what you wrote yourself, or what you are allowed to pass on under this license.
