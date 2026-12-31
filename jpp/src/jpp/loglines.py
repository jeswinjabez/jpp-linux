"""What stands where in a line of a log: the time, the program, how bad it is. So the screen can set these apart, and errors
and warnings are easy to find. The text itself stays as it is.

Knows the system log, nginx, Apache, MariaDB, PostgreSQL, Redis, dpkg and everything else that starts with a time."""
import re
import unicodedata
from functools import lru_cache

MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
CLOCK = r"\d{1,2}:\d\d:\d\d(?:[.,]\d+)?"
TIME = re.compile(r"\[?(?:"
                  rf"\d{{4}}[-/]\d\d[-/]\d\d[T ]+{CLOCK}(?: ?(?:Z|[+-]\d\d:?\d\d|(?!INFO|WARN|CRIT|NOTE|ERR)[A-Z]{{3,4}}\b))?"          # 2026-12-31T14:30:05+01:00
                  rf"|{MONTH} [ \d]\d {CLOCK}"                                                                # Dec 31 14:30:05
                  rf"|(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),? {MONTH} [ \d]\d {CLOCK}(?: \d{{4}})?"                 # Thu Dec 31 14:30:05.123 2026
                  rf"|\d\d? {MONTH} \d{{4}} {CLOCK}"                                                          # 31 Dec 2026 14:30:05.123
                  r"| *\d+\.\d{6})\]?")                                                                       # [   12.345678]
REDIS = re.compile(r"\d+:[A-Z] (?=\d\d? " + MONTH + ")")
VISIT = re.compile(r'(\S+) \S+ (\S+) (\[[^\]]+\]) "([A-Z]+ )?([^"]*?)( HTTP/[\d.]+)?" (\d{3}) (\S+)')
SENDER = re.compile(r"\s+(?:(?P<host>[\w.-]+)\s+)?(?P<who>[\w@./()-]*[A-Za-z][\w@./()-]*)(?P<pid>\[\d+\])?:(?=\s|$)")
LEVEL = re.compile(r"(?i)(?:^|[\s\[(<:|])(emerg(?:ency)?|alert|crit(?:ical)?|panic|fatal|error|err|severe|warn(?:ing)?|notice|note|info|debug|trace|system|log|statement|hint|detail)(?=[\])>:|]|\s*:)")
ALONE = re.compile(r"\s+[\[(<|]?\s*(EMERG|EMERGENCY|ALERT|CRIT|CRITICAL|PANIC|FATAL|ERROR|ERR|SEVERE|WARN|WARNING|NOTICE|NOTE|INFO|DEBUG|TRACE)\b(?:\s*[\])>|:])?(?=\s|$)")    # 14:30:05 ERROR shop: ...
INNAME = re.compile(r"\.(EMERGENCY|ALERT|CRITICAL|ERROR|WARNING|NOTICE|INFO|DEBUG)$")                                                                          # production.ERROR: ...
SAID = re.compile(r"(?i)\blevel(?:name)?\"?\s*[=:]\s*\"?(\w+)")
BAD = re.compile(r"(?i)\b(error|errors|fail(?:ed|ure|s)?|fatal|panic|emerg|critical|denied|refused|segfault|out of memory|oom-kill\w*|corrupt(?:ed|ion)?|can't|cannot|unable to|killed process|traceback|exception|timed out)\b")
WARN = re.compile(r"(?i)\b(warn(?:ing)?s?|deprecated|retry(?:ing)?|slow|expired?|invalid|not found|missing)\b")
NONE = re.compile(r"(?i)\b(?:no|0|without|zero)\s+(?:\w+\s+)?(?:errors?|failures?|warnings?)\b|\b(?:errors?|failed|failures?|warnings?)[=:]\s*0\b")
WORST = {"emerg", "emergency", "alert", "crit", "critical", "panic", "fatal", "error", "err", "severe"}


class Line:
    """spans: [(from, to, what it is, bold)]. level: "bad", "warn" or "". starts: does it begin with a time? message: where the text itself begins."""

    __slots__ = ("spans", "level", "starts", "message")

    def __init__(self, spans=(), level="", starts=False, message=0):
        self.spans, self.level, self.starts, self.message = spans, level, starts, message


@lru_cache(8000)
def read(line, log=True):
    """What is where in this line. log=False: it may be any text, so only a line that starts with a time is one of a log."""
    line = line[:4000]
    visit = VISIT.match(line)
    if visit:
        code = visit.group(7)
        level = "bad" if code[0] == "5" else "warn" if code[0] == "4" else ""
        spans = [(*visit.span(1), "name", False), (*visit.span(3), "time", False), (*visit.span(5), "strong", False), (*visit.span(7), level or "good", True)]
        return Line(spans + [(visit.end(), len(line), "faint", False)], level, True, visit.start(4) if visit.group(4) else visit.start(5))
    first = REDIS.match(line)
    at = first.end() if first else 0
    when = TIME.match(line, at)
    if not when and not log:
        return Line()
    spans = [(0, when.end(), "time", False)] if when else []
    at = when.end() if when else 0
    alone = ALONE.match(line, at) if when else None
    at = alone.end() if alone else at
    who = SENDER.match(line, at) if when else None
    if alone and who and who.group("host"):
        who = None                                      # the first words of a sentence, not a server and a program
    level = alone or LEVEL.search(line, at, at + 90)
    if who and INNAME.search(who.group("who")):
        level = re.compile("([A-Z]+)").match(line, who.start("who") + INNAME.search(who.group("who")).start(1))
        spans.append((who.start("who"), level.start() - 1, "name", True))
        at = who.end()
    elif who and not (level and level.start(1) <= who.start("who") and who.group("who").lower() == level.group(1).lower()):
        if who.group("host"):
            spans.append((*who.span("host"), "faint", False))
        spans.append((*who.span("who"), "name", True))
        if who.group("pid"):
            spans.append((*who.span("pid"), "faint", False))
        at = who.end()
        level = alone or LEVEL.search(line, at, at + 60)
    word = level or SAID.search(line, at)
    said, tone, span = word.group(1).lower() if word else "", "", word.span(1) if word else None
    if said in WORST:
        tone = "bad"
    elif said.startswith("warn"):
        tone = "warn"
    elif not said or said in ("log", "system", "statement", "note"):
        text = NONE.sub(lambda m: " " * len(m.group()), line)
        found = BAD.search(text, at)
        tone = "bad" if found else ""
        if not found:
            found = WARN.search(text, at) if when or log else None
            tone = "warn" if found else ""
        span = found.span() if found else span
    if tone:
        from .doctor import harmless
        if harmless(line):
            tone = ""
    if span:
        spans.append((*span, tone or "faint", bool(tone)))
    while at < len(line) and line[at] == " ":
        at += 1
    return Line(sorted(spans), tone, bool(when), at)


def is_log(name, lines):
    """Is this a log? By its name, or because most of its lines start with a time."""
    if re.search(r"(?i)(^|[./_-])(log|logs|syslog|messages|journal|dmesg)([./_-]|$)", name.rsplit("/", 1)[-1]) or name.startswith("/var/log/"):
        return True
    some = [ln for ln in lines[:200] if ln.strip()][:60]
    return len(some) > 2 and sum(bool(TIME.match(ln) or VISIT.match(ln)) for ln in some) >= 0.6 * len(some)


# ---------- letters on the screen ----------

HIDDEN = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\r|\x00")

def widths(line):
    """How wide every letter is on the screen, or None when all of them are one wide."""
    if line.isascii() and line.isprintable():
        return None
    hidden = {n for m in HIDDEN.finditer(line) for n in range(*m.span())}
    out, at = [], 0
    for n, ch in enumerate(line):
        w = 0 if n in hidden or unicodedata.combining(ch) else 4 - at % 4 if ch == "\t" else 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        out.append(w)
        at += w
    return out


def fold(line, width, indent=0):
    """The pieces of a line that stand under each other: [(from, to)]. All but the first start further to the right."""
    wide, out, at, n, room = widths(line), [], 0, len(line), width
    while True:
        if wide is None:
            end = min(n, at + room)
        else:
            end, used = at, 0
            while end < n and used + wide[end] <= room:
                used += wide[end]
                end += 1
            end = max(end, min(n, at + 1))
        if end >= n:
            return out + [(at, n)]
        cut = line.rfind(" ", at + 1, end + 1) + 1          # a space at the end may stand in the margin
        if cut - at < room // 3:
            cut = end
        out.append((at, cut))
        at, room = cut, width - indent
