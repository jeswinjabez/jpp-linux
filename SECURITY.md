# Security

j++ changes servers, often with the rights of root. So please tell us about every security problem, also a small one.

## Which versions get repairs

| Version | Repairs |
|---|---|
| The newest release | Yes |
| Older ones | No. Please update |

To update, type `update j++` in j++. In versions before 1.0.0, use the install line in the [README](README.md#install) once more.

## Report a problem privately

**Please don't write about it in an issue or a pull request.** Everybody can read those.

1. Open the [Security page](https://github.com/jeswinjabez/jplusplus/security) of this repository.
2. Choose **Report a vulnerability**. Only you and the makers of j++ can read what you write there.

Is that button missing? Then open an [issue](https://github.com/jeswinjabez/jplusplus/issues/new) that only says: "I found a security problem. How can I reach you privately?" Write nothing about the problem itself there.

This helps:

- the version of j++ (`j++ --version`) and of Debian
- what somebody can do with it, and which rights they need before
- the steps to see it, best on a fresh server
- your idea for a repair, if you have one

Please leave out real passwords, keys, and data of other people.

## What happens then

We look at the report and tell you what we found. When it is a security problem, the repair comes in a new release, and its notes say what it was about. We name you there if you like. There is no fixed time for an answer, and no reward in money. Please don't make the problem public before the repair is out.

## What is a security problem here

For example:

- something that somebody types, or a name of a file, a person or a website, runs as a command
- somebody does more than their account or their role (operator, viewer) allows
- a password or a key shows up in a log, in the history, in a report or on a command line
- something is changed or deleted without the question before it
- an update or a download is taken without its checksum being right
- a website opened in the Browser of j++ gets at the server

What is known, and meant to be so:

- **Look-only mode** protects against mistakes in j++. It is no lock: whoever can log in can still use Linux next to j++, with the rights of their account
- **The Linux shell (L)** is the plain shell. j++ checks nothing there
- **An admin** with all rights can do everything, with j++ and without it

A problem in another program, like nginx, Docker or Chromium, belongs to its makers or to the [security team of Debian](https://www.debian.org/security/). If j++ sets that program up in an unsafe way, it belongs here.
