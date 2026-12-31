"""Asking the server in SQL, or in words that look like it: "select name from people where admin = yes",
"files from /var/log where size is over 100 MB". It only reads, and only j++'s own tables (tables.py), which are
filled for one question and thrown away after it. A real database on the server is never asked here: that goes
in Databases, after opening one.

read() makes a proper question of what was typed. Small mistakes in the words, the tables and the columns are
corrected and told. What isn't SQL at all, like "select users where permission = admin", goes through mend.py first. A
value is never guessed: only words for the same thing are known, like "active" for "running", and that is told too.
answer() runs it with SQLite, in memory."""
import datetime
import os
import re
import sqlite3
import time

from . import system
from .form import Stop
from .theme import S
from .things import Thing

QUOTES = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u00ab": '"', "\u00bb": '"', "\u2264": "<=", "\u2265": ">=", "\u2260": "<>", "\u00a0": " ", "&gt;": ">", "&lt;": "<", "\u2032": "'", "\u00b4": "'"}
TOKEN = re.compile(r"""\s*(?:(?P<text>'(?:[^']|'')*'|"(?:[^"]|"")*"|`[^`]*`)|(?P<op><=|>=|<>|!=|==|=|<|>)|(?P<mark>[(),;])|(?P<word>[^\s'"`<>=!(),;]+)|(?P<odd>\S))""")
UNITS = {"b": 1, "byte": 1, "bytes": 1, "k": 1e3, "kb": 1e3, "m": 1e6, "mb": 1e6, "megabyte": 1e6, "megabytes": 1e6, "g": 1e9, "gb": 1e9,
         "gigabyte": 1e9, "gigabytes": 1e9, "t": 1e12, "tb": 1e12, "kilobyte": 1e3, "kilobytes": 1e3, "terabyte": 1e12, "terabytes": 1e12, "kib": 1024, "mib": 1024 ** 2, "gib": 1024 ** 3}
SPANS = {word: n for words, n in (("s sec second", 1), ("m min minute", 60), ("h hr hour", 3600), ("d day", 86400), ("w wk week", 7 * 86400), ("mon mth month", 30 * 86400), ("y yr year", 365 * 86400)) for word in words.split()}
ONE_SPAN = r"((?<![a-z])an?(?=\s)|\d+(?:\.\d+)?)\s*(" + "|".join(sorted(SPANS, key=len, reverse=True)) + r")s?(?![a-z])"
FUNCTIONS = ("count", "sum", "avg", "min", "max", "lower", "upper", "length", "round", "abs", "coalesce", "total", "group_concat", "trim")
SAME_TYPE = ("sum", "avg", "min", "max", "total", "round", "abs")
# What people say, and what it is. The longest first.
OPERATORS = [(tuple(said.split()), op) for op, all_ in {
    "not between": "is not between|not between", "between": "is between|between", "not in": "is not in|is not one of|not in|isn't in", "in": "is in|is one of|one of|in",
    "not like": "is not like|not like|does not contain|doesn't contain|not contains|does not have|without", "contains": "contains|contain|includes|include|has|have|with",
    "like": "is like|like|matches", "starts": "starts with|begins with|start with|starting with", "ends": "ends with|end with|ends in|ending with|ending in",
    ">=": ">=|is at least|at least|is from|or more than", "<=": "<=|is at most|at most|up to|is up to",
    "older": "is older than|older than|is older|older", "newer": "is newer than|newer than|is younger than|younger than|is newer|newer|in the last|within the last|within|in last",
    ">": ">|is >|is more than|is over|is above|is bigger than|is larger than|is greater than|is higher than|is longer than|is after|more than|over|above|bigger than|larger than|greater than|higher than|longer than|bigger|larger|greater|higher|longer|more|exceeds|after|since|is since",
    "<": "<|is <|is less than|is under|is below|is smaller than|is lower than|is shorter than|is before|less than|under|below|smaller than|lower than|shorter than|smaller|lower|shorter|less|before",
    "<>": "<>|!=|is not equal to|is not|isn't|does not equal|not equal to|not =|not", "=": "=|==|is equal to|equals|equal to|is equal|equal|is|are|was",
}.items() for said in all_.split("|")]
OPERATORS.sort(key=lambda o: -len(o[0]))
YES = ("yes", "true", "on", "1", "y", "active", "enabled", "running", "up", "ok", "good", "worked", "success", "successful")
NO = ("no", "false", "off", "0", "n", "inactive", "disabled", "stopped", "down", "failed", "bad", "paused")
DAYS = ("today", "yesterday", "last")
NOTHING = ("null", "empty", "nothing", "never", "none")
FIRST = {"biggest": "DESC", "largest": "DESC", "highest": "DESC", "newest": "DESC", "latest": "DESC", "most": "DESC", "smallest": "ASC", "lowest": "ASC", "oldest": "ASC", "least": "ASC"}
ORDER = {"asc": "ASC", "ascending": "ASC", "up": "ASC", "desc": "DESC", "descending": "DESC", "down": "DESC"}
CHANGES = {"delete": "delete", "remove": "delete", "drop": "delete", "truncate": "delete", "insert": "insert", "update": "update", "replace": "update"}
SMALL = ("the", "all", "me", "show", "list", "find", "get", "give", "please", "every")
COLUMNS = {"last_login", "last_seen", "run_time", "running_time", "start_time", "user_name", "full_name", "at_start", "made_by", "new_version", "old_version", "last_run", "next_run", "can_undo"}      # with two words
MOST = 2000                 # rows on the screen
TOO_LONG = 5                # seconds for one question


class Wrong(Exception):
    """The question can't be answered as it stands. table: the name nobody knows, when it was that."""

    def __init__(self, text, table=None, fits=None):
        super().__init__(text)
        self.table, self.fits = table, fits


class Token:
    def __init__(self, kind, text, raw):
        self.kind, self.text, self.raw = kind, text, raw
        self.low = text.lower() if kind == "word" else ""

    def __repr__(self):
        return self.raw


def word_token(text):
    return Token("word", str(text), str(text))


def split(line):
    for odd, plain in QUOTES.items():
        line = line.replace(odd, plain)
    line = re.sub(r"([<>=]\s*|\b(?:than|over|under|above|below)\s+)(\d{1,3}(?:,\d{3})+)(?![\d,])", lambda m: m.group(1) + m.group(2).replace(",", ""), line)       # > 1,000 MB
    line = re.sub(r"(\w)'(s|t)\b", "\\1\x01\\2", line)                 # anita's, isn't: no quotes
    out = []
    for m in TOKEN.finditer(line.strip()):
        kind, raw = m.lastgroup, m.group(m.lastgroup)
        text = raw[1:-1].replace(raw[0] * 2, raw[0]) if kind == "text" else raw
        out.append(Token(kind, text.replace("\x01", "'"), raw.replace("\x01", "'")))
        if len(out) > 1 and out[-1].low and out[-2].low and f"{out[-2].low}_{out[-1].low}" in COLUMNS:       # "last login"
            out[-2:] = [Token("word", f"{out[-2].text}_{out[-1].text}", f"{out[-2].raw} {out[-1].raw}")]
    return out


# ---------- small mistakes ----------

def apart(a, b, most=2):
    """How many letters are wrong, missing, too many or swapped. More than most: just more."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    old, row = None, list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        older, old, row = old, row, [i]
        for j, y in enumerate(b, 1):
            row.append(min(old[j] + 1, row[j - 1] + 1, old[j - 1] + (x != y)))
            if older and i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                row[j] = min(row[j], older[j - 2] + 1)
    return row[-1]


def near(word, names, short=4):
    """The name that was meant: {what can be typed: name}. None when it is none of them, or could be two.
    short: words with fewer letters than this have to be right."""
    word = word.lower()
    if word in names:
        return names[word]
    if len(word) < 3 or not re.fullmatch(r"[a-z_]+", word):
        return None
    for far in (1, 2) if len(word) > 5 else (1,) if len(word) >= short else ():
        found = {name for said, name in names.items() if len(said) > 2 and apart(word, said, far) <= far}
        if found:
            return found.pop() if len(found) == 1 else None
    return None


def is_word(token, *words):
    """Is this one of these SQL words, maybe with a small mistake?"""
    if token.kind != "word":
        return False
    return token.low in words or any(len(w) > 3 and len(token.low) > 2 and apart(token.low, w, 1) <= 1 for w in words)


# ---------- is it a question for the server? ----------

def is_query(line):
    """SQL, or the same in loose words. Everything else stays what it was: a job, a search or a Linux command."""
    from .tables import table_called
    from . import mend
    tokens = split(line)
    if tokens and tokens[0].raw in ("(", ","):
        tokens = mend.signs(tokens)
    if len(tokens) < 2 or re.search(r"\$\(|\s[|&]\s", line):
        return False
    sql = is_word(tokens[0], "select") or any(is_word(t, "where") for t in tokens[1:])
    if not sql and (any(t.kind == "odd" for t in tokens) or re.search(r"[|&]{2}", line)):
        return False
    return plain_query(line, tokens) or mend.is_broken_query(tokens)


def plain_query(line, tokens):
    from .tables import table_called
    first, words = tokens[0], [t for t in tokens if t.low not in SMALL]
    names = [table_called(t.low) for t in tokens]
    if first.low == "select" or first.kind == "word" and first.low[0] == "s" and len(first.low) > 3 and apart(first.low, "select") <= 2:
        after = [t for t in tokens[1:] if t.low not in SMALL and t.raw != "*"]
        names_only = [t for t in after if t.raw != "," and not t.text.isdigit() and t.low not in ("top", "first", "and")]
        table = next((table_called(t.low.split(".")[0]) for t in names_only if table_called(t.low.split(".")[0])), None)
        if table:                                                               # "select name people", "select users permission = admin"
            return True
        if any(is_word(t, "where") for t in tokens[1:-1]) and any(t.kind == "op" for t in after):
            return True
        return any(is_word(t, "from") and t.low != "form" for t in tokens[1:-1]) or any(t.low == "form" and names[n + 1] for n, t in enumerate(tokens[:-1])) or \
            bool(after and table_called(after[0].low)) and (first.low == "select" or len(after) > 1 and is_word(after[1], "where", "were", "order"))
    if change_of(tokens):
        return True
    if first.low in ("describe", "desc") and len(tokens) == 2:
        return bool(names[1])
    for n, t in enumerate(words):
        if t.low in ("where", "whre", "wher", "wehre", "hwere", "whree", "order") and n and n + 1 < len(words):
            table = next((table_called(w.low) for w in words[:n][::-1] if table_called(w.low)), None)
            if not table or n > 8:
                return False
            left = [w for w in words[:n] if w.kind == "word"]
            if any(not (table_called(w.low) or table.column(w.low) or is_word(w, "from", "in", "and", "of", "under", "top", "first") or w.low.isdigit() or is_place(w.low)) for w in left):
                return False
            if t.low == "order":
                return words[n + 1].low == "by" and n + 2 < len(words) and bool(table.column(words[n + 2].low))
            rest = [w for w in words[n + 1:] if w.low != "not" and w.raw != "("]
            column = rest and table.column(rest[0].low)
            return bool(column) and (len(rest) == 1 or bool(operator_at(rest, 1)[1]) or is_word(rest[1], "and", "or") or table.types[column] == "time" and rest[1].low in DAYS)
    at = next((n for n, t in enumerate(tokens) if t.low == "from"), 0)
    if at and at + 2 == len(tokens) and names[at + 1]:                     # "name, size from files"
        left = [t for t in tokens[:at] if t.raw != ","]
        return "," in line and all(names[at + 1].column(t.low, True) for t in left)
    return False


def table_of(word):
    """The table of the server itself with this name, or None."""
    from .tables import table_called
    return table_called(word)


def is_place(word):
    return bool(re.match(r"(/|~|\.\.?(/|$))", word))


def change_of(tokens):
    """(what it would change, the table token) of DELETE, INSERT, UPDATE and the like, or None."""
    from .tables import table_called
    first, rest = tokens[0], tokens[1:]
    if first.kind != "word" or not rest:
        return None
    word = next((w for w in ("delete", "insert", "update", "truncate", "drop", "replace") if is_word(first, w)), None)
    if not word:
        return None
    has = [t.low for t in rest]
    plainly = first.raw.isupper() or rest[-1].raw == ";"            # DELETE FROM customers: SQL, also when nobody knows the table
    rest = [t for t in rest if t.raw != ";"]
    where = next((n for n, t in enumerate(rest) if is_word(t, "where")), None)
    if where and word != "insert":                                  # delete users where ..., without FROM
        named = next((t for t in rest[:where] if table_called(t.low)), None)
        if named:
            return ("update" if word in ("update", "replace") else "delete"), named
    if word == "delete":
        at = next((n for n, t in enumerate(rest) if is_word(t, "from") or t.low == "form"), None)
        if at not in (0, 1) or at + 1 >= len(rest) or at == 1 and rest[0].raw != "*":
            return None
        return ("delete", rest[at + 1]) if len(rest) == at + 2 and (plainly or table_called(rest[at + 1].low)) or len(rest) > at + 2 and is_word(rest[at + 2], "where", "were") else None
    if word in ("insert", "replace"):
        return ("insert", rest[1]) if len(rest) > 2 and has[0] == "into" and (rest[2].raw == "(" or is_word(rest[2], "values", "set")) else None
    if word == "update":
        return ("update", rest[0]) if len(rest) > 2 and rest[0].kind == "word" and has[1] == "set" else None
    return ("delete", rest[1]) if len(rest) == 2 and has[0] == "table" and (plainly or table_called(has[1])) else None


# ---------- values ----------

def operator_at(tokens, n):
    """(what kind of comparing starts at token n, how many tokens that takes)."""
    here = [t.text.lower() if t.kind in ("word", "op") else None for t in tokens[n:n + 5]]
    for said, op in OPERATORS:
        if tuple(here[:len(said)]) == said:
            return op, len(said)
    if here and here[0] and tokens[n].kind == "word" and len(here[0]) > 3:                # "betwen", "contians", "startswith"
        for said, op in (("between", "between"), ("contains", "contains"), ("like", "like"), ("over", ">"), ("under", "<"), ("above", ">"), ("below", "<")):
            if apart(here[0], said, 1) <= 1:
                return op, 1
    return None, 0


def size_of(words):
    m = re.fullmatch(r"([\d.]+)\s*([a-z]*)", words.lower().strip())
    if not m or m.group(2) and m.group(2) not in UNITS:
        raise Wrong(f"\"{words}\" is no size. Write it like 100 MB or 2 GB.")
    try:
        n = float(m.group(1))
    except ValueError:
        raise Wrong(f"\"{words}\" is no size. Write it like 100 MB or 2 GB.") from None
    unit = m.group(2) or ("" if not n else "mb")                            # memory > 500: nobody means bytes
    return int(n * UNITS.get(unit, 1)), words if m.group(2) or not n else f"{m.group(1)} MB"


def number_of(words, name):
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(%|percent)?", words.lower().strip())
    if not m:
        raise Wrong(f"{name} is a number, and \"{words}\" isn't one.")
    n = float(m.group(1))
    return int(n) if n == int(n) else n


def time_of(words, now=None):
    """(start, end) in seconds of a day, a minute or a moment."""
    now, low = now or time.time(), words.lower().strip()
    midnight = datetime.datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    day = datetime.timedelta(days=1)
    if low in ("now",):
        return now, now
    if low in ("today", "yesterday"):
        start = midnight if low == "today" else midnight - day
        return start.timestamp(), (start + day).timestamp()
    m = re.fullmatch(r"(?:(?:the )?last )?(?:" + ONE_SPAN.replace("((", "((?<=last )|(", 1) + r")( ago)?", low)
    if m:
        n = 1 if m.group(1) in ("", "a", "an") else float(m.group(1))
        return now - n * SPANS[m.group(2)], now - n * SPANS[m.group(2)]
    m = re.fullmatch(r"(?:(\d{4})-(\d\d?)-(\d\d?))?[t ]*(?:(\d\d?):(\d\d)(?::(\d\d))?)?", low)
    if m and low:
        try:
            start = midnight.replace(year=int(m.group(1)), month=int(m.group(2)), day=int(m.group(3))) if m.group(1) else midnight
            if not m.group(4):
                return start.timestamp(), (start + day).timestamp()
            start = start.replace(hour=int(m.group(4)), minute=int(m.group(5)), second=int(m.group(6) or 0))
            return start.timestamp(), start.timestamp() + (1 if m.group(6) else 60)
        except ValueError:
            pass
    raise Wrong(f"\"{words}\" is no time. Write it like today, yesterday, 2026-12-29, 2026-12-29 14:30 or 7 days ago.")


def span_of(words):
    """(seconds, how it is said) of "2 mins", "1h30m" or "a day". A number alone: minutes."""
    low = words.lower().strip()
    if re.fullmatch(r"\d+(\.\d+)?", low):
        return float(low) * 60, f"{low} minutes"
    parts = re.findall(ONE_SPAN, low)
    if not parts or re.sub(ONE_SPAN + r"|[\s,]|\band\b", "", low):
        raise Wrong(f"\"{words}\" is no length of time. Write it like 2 minutes, 3 hours or 1 day.")
    return sum((1 if n[0] == "a" else float(n)) * SPANS[unit] for n, unit in parts), words


def lit(value):
    return "NULL" if value is None else str(value) if isinstance(value, (int, float)) else "'" + str(value).replace("'", "''") + "'"


def shown_text(value):
    return value if re.fullmatch(r"[\w./*%@:+-]+", value) and value.lower() not in ("and", "or", "order", "limit") else "'" + value.replace("'", "''") + "'"


# ---------- from what was typed to a proper question ----------

class Question:
    """sql: for SQLite. shown: the same for people. tables: {name: Table}. used: {table name: its columns that are needed}.
    heads: [(name, type)] of what comes out. whole: is every row one thing, like one person? fixed: [(typed, meant)]."""

    def __init__(self):
        self.sql, self.shown, self.tables, self.used, self.heads, self.whole, self.fixed, self.folder = "", "", {}, {}, [], True, [], None
        self.left = []                  # words of a broken question that mean nothing here
        self.short = ""                 # the same for people, without the columns that nobody typed


class Reader:
    def __init__(self, tokens):
        self.t, self.n, self.q = tokens, 0, Question()
        self.sql, self.out = [], []
        self.names = {}                 # {alias or table name: Table}
        self.around = {}                # the same of the question that this one stands in
        self.made = set()               # names given with AS
        self.top = False                # "top 10": the biggest first
        self.bare = False               # nobody typed the columns
        self.typed = ""                 # the last column, as it was typed

    # ---------- small steps ----------
    def peek(self, more=0):
        return self.t[self.n + more] if self.n + more < len(self.t) else Token("end", "", "")

    def put(self, sql, shown=None):
        self.sql.append(sql)
        self.out.append(sql if shown is None else shown)

    def fix(self, token, name):
        if token.text.lower() != name.lower() and (token.text, name) not in self.q.fixed:
            self.q.fixed.append((token.text, name))

    def keyword(self, *words):
        """Take an SQL word when it stands here."""
        t = self.peek()
        if not is_word(t, *words):
            return None
        word = next((w for w in words if w == t.low), None) or min(words, key=lambda w: apart(t.low, w))
        self.fix(t, word)
        self.n += 1
        return word

    def ends(self, inside=False):
        """Does another part of the question start here, or is it over?"""
        t = self.peek()
        if t.kind == "end" or t.raw == ";" or inside and t.raw == ")":
            return True
        follows = self.peek(1)
        return t.low in ("where", "having", "limit", "union", "group", "order") and (t.low not in ("group", "order") or follows.low == "by" or bool(self.column_name(follows, True))) or \
            is_word(t, "order", "group") and follows.low == "by" or is_word(t, "limit") and follows.text.isdigit() or is_word(t, "where") and bool(self.column_name(follows))

    # ---------- names ----------
    def column_name(self, token, exact=False):
        """(what SQLite calls it, what people see, its type) of a column of the open tables, or None."""
        if token.kind not in ("word", "text"):
            return None
        word, table = token.text.lower(), None
        if "." in word and word.split(".")[0] in {**self.around, **self.names}:
            table, word = word.split(".", 1)
        exact = exact or token.raw[0] == "'"
        found, outside = [], False
        for names in (self.names, self.around):
            for alias, t in names.items():
                name = t.column(word, exact) if table in (None, alias) else None
                if name:
                    found.append((alias, t, name))
            if found:
                break
            outside = True
        if not found:
            return None
        best = [f for f in found if f[2] == word] or found
        alias, t, name = best[0]
        self.q.used.setdefault(t.name, set())
        whole = f"{alias}.{name}" if table or outside or len(self.names) > 1 else name
        return whole, whole, t.types[name], t, name, word

    def take_column(self, exact=False):
        token = self.peek()
        found = self.column_name(token, exact)
        if not found:
            return None
        self.n += 1
        self.typed = token.text
        whole, shown, kind, t, name, word = found
        self.q.used[t.name].add(name)
        if word not in t.words:
            self.fix(Token("word", word, word), name)
        return whole, shown, kind

    def no_column(self, token):
        t = next(iter(self.names.values()), None)
        raise Wrong(f"{t.name} has no \"{token.text}\". It has: {', '.join(t.types)}." if t else f"I don't know what \"{token.text}\" is.")

    # ---------- the parts ----------
    def question(self, inside=False, union=False):
        """SELECT ... FROM ... WHERE ... : all of it, in any order that people type."""
        start = len(self.sql)
        outer, before, self.names = self.names, self.around, {}
        if inside and not union:
            self.around = {**self.around, **outer}
        if self.peek().low in SMALL:
            self.skip_small()
        self.keyword("select")
        distinct = bool(self.keyword("distinct"))
        first, limit = self.n, None
        if is_word(self.peek(), "top", "first") and self.peek(1).text.isdigit():
            self.top = not inside and self.peek().low != "first"
            limit, self.n = int(self.peek(1).text), self.n + 2
            first = self.n
        at = self.find_from(inside)
        self.n = at
        tables = self.tables_part(inside)
        behind, self.n = self.n, first
        heads, plain = self.columns_part(first, at, inside)
        self.n = behind
        body, self.sql, self.out = (self.sql[start:], self.out[start:]), self.sql[:start], self.out[:start]
        self.put("SELECT DISTINCT" if distinct else "SELECT", "select distinct" if distinct else "select")
        place = len(self.sql)
        self.sql += body[0]
        self.out += body[1]
        self.put("FROM " + tables[0], "from " + tables[1])
        grouped, bare = False, not inside and self.bare
        while not (self.peek().kind == "end" or inside and self.peek().raw == ")"):
            word = self.keyword("where", "were", "having", "group", "order", "limit", "union")
            if self.peek(-1).low == "were" and word:
                self.q.fixed = [f for f in self.q.fixed if f != ("were", "were")] + [("were", "where")]
                word = "where"
            if word in ("where", "having"):
                self.put(word.upper(), word)
                self.conditions(inside)
            elif word in ("group", "order"):
                if not self.keyword("by") and self.peek().low != "by" and not self.column_name(self.peek()):
                    raise Wrong(f"After \"{word} by\" comes a column, like: {word} by {next(iter(next(iter(self.names.values())).types))}.")
                self.put(f"{word.upper()} BY", f"{word} by")
                grouped = grouped or word == "group"
                self.by_part(word)
            elif word == "limit":
                t = self.peek()
                if not t.text.isdigit():
                    raise Wrong("After \"limit\" comes a number, like: limit 10.")
                limit, self.n = int(t.text), self.n + 1
                if is_word(self.peek(), "rows", "lines", "offset") and not self.peek(1).text.isdigit():
                    self.n += 1
                if self.peek().low == "offset" and self.peek(1).text.isdigit():
                    limit, self.n = f"{limit} OFFSET {self.peek(1).text}", self.n + 2
            elif word == "union":
                every = bool(self.keyword("all"))
                self.put("UNION ALL" if every else "UNION", "union all" if every else "union")
                self.q.whole = False
                self.question(inside, True)
                break
            else:
                t = self.peek()
                if t.raw == ";" and self.n == len(self.t) - 1:
                    break
                raise Wrong("One question at a time, please." if t.raw == ";" else f"I don't understand \"{t.raw}\" at that place. A question looks like: select name from people where admin = yes")
        if limit is not None:
            self.put(f"LIMIT {limit}", f"limit {limit}".lower())
        if bare and not grouped and len(self.names) == 1:       # nobody typed the columns: also show what was compared
            t = next(iter(self.names.values()))
            more = [c for c in t.types if c in self.q.used[t.name] and c not in t.usual]
            heads += [(c, t.types[c]) for c in more]
            self.sql[place + len(body[0]) - 1] += "".join(f", {c}" for c in more)
            self.out[place + len(body[0]) - 1] += "".join(f", {c}" for c in more)
            self.bare = "select " + self.out[place + len(body[0]) - 1] + " from "
        if not inside and self.q.whole:
            self.q.whole = plain and not distinct and not grouped and len(self.names) == 1
            if self.q.whole:                                    # which person, file or service every row is
                self.sql.insert(place + len(body[0]), ", _n")
                self.out.insert(place + len(body[0]), "")
        if not inside:
            self.q.heads = heads
        self.names, self.around = outer, before

    def skip_small(self):
        while self.peek().low in SMALL and not is_word(self.peek(1), "from"):
            self.n += 1

    def find_from(self, inside):
        """Where the tables stand. "select people where..." and "files where..." have no FROM."""
        from .tables import table_called
        depth, bare = 0, None
        for n in range(self.n, len(self.t)):
            t = self.t[n]
            depth += (t.raw == "(") - (t.raw == ")")
            if depth < 0:
                break
            if depth:
                continue
            if is_word(t, "from") or t.low in ("form", "of") and n + 1 < len(self.t) and (table_called(self.t[n + 1].low) or is_place(self.t[n + 1].low)):
                before = self.t[n - 1] if n > self.n else None
                if before and table_called(before.low) and n + 1 < len(self.t) and is_place(self.t[n + 1].low):        # "files from /var/log"
                    return n - 1
                self.fix(t, "from")
                return n
            if bare is None and table_called(t.low) and (n + 1 == len(self.t) or is_word(self.t[n + 1], "where", "were", "order", "group", "limit", "from", "in", "under") or self.t[n + 1].raw == ";"):
                bare = n
            if is_word(t, "where") and bare is not None:
                break
        if bare is None:
            if depth > 0:
                raise Wrong("There is a ) missing.")
            raise Wrong("From where? A question looks like: select name from people where admin = yes")
        return bare

    def tables_part(self, inside):
        """The tables after FROM, with JOIN. A folder is a table too: its files."""
        from .tables import TABLES, table_called
        self.keyword("from") or self.peek().low in ("form", "of") and self.step()
        sql, shown, joined = [], [], False
        while True:
            self.skip_small()
            t = self.peek()
            if t.raw == "(":
                raise Wrong("A question inside FROM is too much for this search. Ask the table itself.")
            path = is_place(t.text) and t.kind in ("word", "text")
            table = TABLES["files"] if path else table_called(t.text.strip("`\"").lower())
            if not table:
                if t.kind == "end":
                    raise Wrong("From where? A question looks like: select name from people where admin = yes")
                raise Wrong(f"There is no table \"{t.text}\" here.", table=t.text)
            self.n += 1
            if path:
                self.q.folder = t.text
            else:
                self.fix(t, table.name) if t.low not in table.said else None
            if table.name == "files" and not path and is_word(self.peek(), "from", "in", "under", "of") and is_place(self.peek(1).text):
                self.q.folder, self.n = self.peek(1).text, self.n + 2
            alias = table.name
            if self.peek().low == "as" and self.peek(1).kind == "word":
                self.n += 1
                alias, self.n = self.peek().low, self.n + 1
            elif self.peek().kind == "word" and re.fullmatch(r"[a-z]\w{0,2}", self.peek().low) and self.peek().low not in ("on", "by", "in", "or", "and", "asc") and \
                    (len(self.peek().low) == 1 or any(k.low.startswith(self.peek().low + ".") for k in self.t)):        # "people ben" is a filter, no short name
                alias, self.n = self.peek().low, self.n + 1
            self.names[alias] = self.q.tables[table.name] = table
            self.q.used.setdefault(table.name, set())
            folder = f" {shown_text(self.q.folder)}" if table.name == "files" and self.q.folder else ""
            sql.append(table.name + (f" AS {alias}" if alias != table.name else ""))
            shown.append((f"files from{folder}" if folder else table.name) + (f" {alias}" if alias != table.name else ""))
            if joined:
                if not self.keyword("on"):
                    raise Wrong("After \"join\" comes how the two fit together, like: join logins on people.name = logins.person")
                mark, self.sql, self.out = (self.sql, self.out), [], []
                self.conditions(inside, joins=True)
                sql.append("ON " + " ".join(self.sql))
                shown.append("on " + " ".join(self.out))
                self.sql, self.out = mark
                joined = False
            if self.peek().raw == ",":
                self.n += 1
                sql.append(",")
                shown.append(",")
                continue
            kind = "left" if self.peek().low == "left" else "inner" if self.peek().low == "inner" else ""
            jump = 1 if kind else 0
            jump += 1 if kind == "left" and self.peek(1).low == "outer" else 0
            if is_word(self.peek(jump), "join"):
                self.n += jump + 1
                sql.append("LEFT JOIN" if kind == "left" else "JOIN")
                shown.append("left join" if kind == "left" else "join")
                joined = True
                continue
            return " ".join(sql).replace(" ,", ","), " ".join(shown).replace(" ,", ",")

    def step(self):
        self.n += 1
        return True

    def columns_part(self, first, end, inside):
        """What comes out. Returns ([(name, type)], is every row still one line of the table?)."""
        heads, plain, sep = [], True, False
        while self.n < end:
            t = self.peek()
            if t.raw == "," or t.low in ("and", "with") or t.low in SMALL and t.low != "all":
                self.n += 1
                continue
            again = self.column_name(t, True)
            if again and sep and self.peek(-1).raw != "," and again[0].split(".")[-1] in [h[0] for h in heads]:       # "user name"
                self.n += 1
                continue
            if sep:
                self.put(",")
            sep = True
            if t.raw == "*" or t.low in ("all", "everything", "anything") or t.low.endswith(".*"):
                self.n += 1
                only = t.low[:-2] if t.low.endswith(".*") and t.raw != "*" else None
                every = [(a, tb, c) for a, tb in self.names.items() if only in (None, a) for c in tb.types]
                for a, tb, c in every:
                    self.q.used.setdefault(tb.name, set()).add(c)
                heads += [(c, tb.types[c]) for _, tb, c in every]
                self.put(", ".join(f"{a}.{c}" if len(self.names) > 1 else c for a, _, c in every), t.raw if t.raw == "*" or only else "*")
                continue
            head = self.one_value(inside)
            plain = plain and head[2]
            if self.peek().low == "as" and self.n + 1 < end:
                name = self.peek(1).text.strip("`'\"")
                self.n += 2
                self.made.add(name.lower())
                self.put(f'AS "{name}"', f"as {shown_text(name)}")
                head = (name, head[1])
            heads.append(head[:2])
        self.bare = not heads
        if not heads:                                           # "files where size > 1 MB"
            table = next(iter(self.names.values()))
            self.q.used[table.name] |= set(table.usual)
            heads = [(c, table.types[c]) for c in table.usual]
            self.put(", ".join(table.usual))
        return heads, plain

    def one_value(self, inside):
        """A column, a function or a number: (name, type, is it plain?)."""
        t = self.peek()
        if t.kind == "word" and self.peek(1).raw == "(" and (t.low in FUNCTIONS or near(t.low, {f: f for f in FUNCTIONS})):
            name = near(t.low, {f: f for f in FUNCTIONS})
            self.fix(t, name)
            self.n += 2
            self.put(name + "(")
            kind, what = None, []
            if self.keyword("distinct"):
                self.put("DISTINCT", "distinct")
            while self.peek().raw != ")":
                a = self.peek()
                if a.kind == "end":
                    raise Wrong(f"There is a ) missing after {name}(.")
                if a.raw == ",":
                    self.put(",")
                    self.n += 1
                elif a.raw == "*":
                    self.put("*")
                    self.n += 1
                else:
                    head = self.one_value(inside)
                    kind = kind or head[1]
                    what.append(head[0])
            self.n += 1
            self.put(")")
            text = name + (f" {what[0]}" if what else "")
            return text if name != "count" else "count", kind if name in SAME_TYPE else "text" if name in ("lower", "upper", "trim", "group_concat") else "number", False
        found = self.take_column()
        if found:
            self.put(found[0], found[1])
            return found[0].split(".")[-1], found[2], True
        if t.kind == "text" and t.raw[0] == "'" or re.fullmatch(r"-?\d+(\.\d+)?", t.text):
            self.n += 1
            self.put(lit(t.text) if t.kind == "text" else t.text)
            return t.text, "text", True
        if t.low in self.made:
            self.n += 1
            self.put(f'"{t.low}"', t.low)
            return t.low, "number", False
        self.no_column(t)

    def by_part(self, word):
        """The columns after GROUP BY and ORDER BY."""
        sep = False
        while not self.ends(True):
            t = self.peek()
            if t.raw == "," or t.low in ("and", "then", "the"):
                self.n += 1
                continue
            if word == "order" and sep and (t.low in ORDER or is_word(t, "ascending", "descending") or t.low in FIRST or is_word(t, "desc")):
                way = ORDER.get(t.low) or FIRST.get(t.low) or ("ASC" if apart(t.low, "ascending") < 2 else "DESC")
                self.n += 1
                if self.peek().low == "first":
                    self.n += 1
                self.put(way, way.lower())
                continue
            if sep:
                self.put(",")
            sep = True
            if t.text.isdigit():
                self.n += 1
                self.put(t.text)
            else:
                self.one_value(True)
        if word == "order" and self.top and self.sql[-1] not in ("ASC", "DESC"):
            self.put("DESC", "desc")
        if not sep:
            raise Wrong(f"After \"{word} by\" comes a column, like: {word} by {next(iter(next(iter(self.names.values())).types))}.")

    # ---------- WHERE ----------
    def conditions(self, inside, joins=False):
        last, wants, depth = None, True, 0          # last: the column and the comparing before, for "is failed or stopped"
        while True:
            t = self.peek()
            if t.raw == "(" and wants:
                self.n, depth = self.n + 1, depth + 1
                self.put("(")
                continue
            if t.raw == ")" and depth and not wants:
                self.n, depth = self.n + 1, depth - 1
                self.put(")")
                continue
            if self.ends(inside) or joins and self.next_join():
                if wants:
                    raise Wrong("Something is missing at the end. A question looks like: select name from people where admin = yes")
                if depth:
                    raise Wrong("There is a ) missing.")
                return
            if not wants:
                word = self.keyword("and", "or") or ("and" if t.raw == "," and self.step() else None)
                if not word:
                    raise Wrong(f"I don't understand \"{t.raw}\" at that place. Between two conditions comes and, or or.")
                self.put(word.upper(), word)
                wants = True
                continue
            if t.low == "not" and (self.peek(1).raw == "(" or self.column_name(self.peek(1))):
                self.n += 1
                self.put("NOT", "not")
                continue
            last = self.condition(last, inside)
            wants = False

    def next_join(self):
        t, after = self.peek(), self.peek(1)
        return t.raw == "," or is_word(t, "join") or t.low in ("left", "inner") and (is_word(after, "join") or after.low == "outer")

    def condition(self, last, inside):
        """One comparing: column, operator, value. Returns the column and the operator for the next one."""
        t, op, long = self.peek(), None, 0
        left = None
        if t.kind == "word" and self.peek(1).raw == "(" and near(t.low, {f: f for f in FUNCTIONS}):
            mark, self.sql, self.out = (self.sql, self.out), [], []
            head = self.one_value(inside)
            left = ("".join(self.sql), "".join(self.out), head[1])
            self.sql, self.out = mark
        elif last and operator_at(self.t, self.n)[0] and not self.column_name(t, True):
            left = last[0]                                          # "size > 1 MB and < 5 MB"
        elif self.column_name(t):
            left = self.take_column()
        elif t.low in self.made:
            left, self.n = (f'"{t.low}"', t.low, "number"), self.n + 1
        elif last and last[1] in ("=", "<>"):
            left, op = last                                         # "state is failed or stopped"
        else:
            self.no_column(t)
        if not op:
            op, long = operator_at(self.t, self.n)
            self.n += long
            if op == "=" and self.peek().low == "not":
                op, self.n = "<>", self.n + 1
        if not op and left[2] == "time" and (self.peek().low in DAYS or re.match(r"\d{4}-\d", self.peek().low)):
            op = "="
        if not op:
            if left[2] == "yes" and (self.ends(inside) or self.peek().raw == ")" or is_word(self.peek(), "and", "or")):
                self.put(f"{left[0]} = 'yes'", f"{left[1]} = yes")
                return left, "="
            raise Wrong(f"What about {left[1]}? Write it like: {left[1]} = something")
        self.compare(left, op, inside)
        return left, op if op in ("=", "<>") else None

    def value(self, inside, one=False):
        """The words up to the next AND, OR or part: (text, was it quoted?)."""
        words = []
        while True:
            t = self.peek()
            if t.raw in (")", ",", ";") or t.kind == "end" or words and (self.ends(inside) or self.next_join()):
                break
            if t.kind == "op" or words and t.low in ("sort", "sorted", "ordered") and (self.peek(1).low == "by" or self.column_name(self.peek(1), True)):
                raise Wrong(f"I don't understand \"{t.raw}\" at that place. Between two conditions comes and, or or.")
            if words and operator_at(self.t, self.n + 1)[0] in ("like", "not like", "contains", "between", "starts", "ends") and self.column_name(t, True):
                raise Wrong(f"Between two conditions comes and, or or: put one before \"{t.raw}\".")
            if words and t.kind == "word" and (t.low in ("and", "or") or is_word(t, "and", "or") and self.column_name(self.peek(1)) and operator_at(self.t, self.n + 2)[0]):
                break
            if t.kind == "text":
                if words:
                    break
                self.n += 1
                return t.text, True
            words.append(t.raw)
            self.n += 1
            if one:
                break
        return " ".join(words), False

    def meant(self, text, column, whole=False):
        """The value that a word stands for in a column with a few known values: "active" is "running" for a service."""
        t = next((tb for tb in self.q.tables.values() if column.split(".")[-1] in tb.meanings), None)
        known = t.meanings[column.split(".")[-1]] if t else {}
        value = known.get(text.lower()) or (None if whole else near(text, known))
        if not value or value == text.lower():
            return text
        self.fix(Token("word", text, text), value)
        return value

    def time_instead(self, column, low, op):
        """"login = never": a name is never "never", so the time of the last login is meant. The column, or None."""
        t = next((tb for tb in self.names.values() if column.split(".")[-1] in tb.types), None)
        times = [c for c, kind in t.types.items() if kind == "time"] if t else []
        if len(times) != 1 or not (low == "never" and op in ("=", "<>") or op in ("<", ">", "<=", ">=", "older", "newer") and re.fullmatch(ONE_SPAN + "( ago)?", low)):
            return None
        whole = column[:len(column) - len(column.split(".")[-1])] + times[0]
        self.q.used.setdefault(t.name, set()).add(times[0])
        typed = self.typed or column
        self.fix(Token("word", typed, typed), times[0])
        return whole, whole

    def compare(self, left, op, inside):
        name, shown, kind = left
        if op in ("in", "not in"):
            self.put(f"{name} {op.upper()} (", f"{shown} {op} (")
            if self.peek().raw != "(":
                raise Wrong(f"After \"in\" comes a list, like: {shown} in (one, two)")
            self.n += 1
            if is_word(self.peek(), "select"):
                self.question(True)
            else:
                some = False
                while self.peek().raw != ")":
                    if self.peek().kind == "end":
                        raise Wrong("There is a ) missing.")
                    if self.peek().raw == ",":
                        self.n += 1
                        continue
                    if some:
                        self.put(",")
                    sql, said = self.plain(self.value(True), kind, shown)
                    self.put(sql, said)
                    some = True
            if self.peek().raw != ")":
                raise Wrong("There is a ) missing.")
            self.n += 1
            self.put(")")
            return
        if op in ("between", "not between"):
            a = self.value(inside)
            if not self.keyword("and", "to"):
                raise Wrong(f"\"between\" needs two values, like: {shown} between 1 and 5")
            b = self.value(inside)
            if kind == "time":
                start, end = time_of(a[0])[0], time_of(b[0])[1]
                self.put(f"{name} {'NOT ' if op[0] == 'n' else ''}BETWEEN {start} AND {end}", f"{shown} {op} {a[0]} and {b[0]}")
            else:
                (x, sx), (y, sy) = self.plain(a, kind, shown), self.plain(b, kind, shown)
                self.put(f"{name} {op.upper()} {x} AND {y}", f"{shown} {op} {sx} and {sy}")
            return
        t = self.peek()
        if t.raw == "(" and is_word(self.peek(1), "select"):
            self.n += 1
            self.put(f"{name} {op} (", f"{shown} {op} (")
            self.question(True)
            self.n += 1
            self.put(")")
            return
        other = self.column_name(t, True) if op in ("=", "<>", "<", ">", "<=", ">=") and t.kind == "word" and (len(self.names) > 1 or self.around) else None
        if other:
            whole = self.take_column(True)
            self.put(f"{name} {op} {whole[0]}", f"{shown} {op} {whole[1]}")
            return
        text, quoted = self.value(inside)
        if not text and not quoted:
            raise Wrong(f"What should {shown} be? Write it like: {shown} {op if op in ('=', '<', '>', '<>', '<=', '>=', 'like', 'contains') else '='} something")
        low = text.lower()
        when = self.time_instead(name, low, op) if kind == "text" and not quoted else None
        if when:                                                # login = never, login > 7 days
            (name, shown), kind = when, "time"
        if not quoted and op in ("=", "<>") and low in NOTHING + ("not null", "not empty") and (kind != "text" or low != "none"):
            empty = (op == "=") != low.startswith("not ")
            self.put(f"({name} IS NULL OR {name} = '')" if empty else f"({name} IS NOT NULL AND {name} <> '')", f"{shown} is {'' if empty else 'not '}{'never' if kind == 'time' and 'never' in low else 'empty'}")
            return
        if kind == "text" and op in ("=", "<>", "like", "not like", "contains", "starts", "ends"):
            text = self.meant(text, name, op not in ("=", "<>"))
        said = shown_text(text) if quoted or kind in ("text", "yes") else text
        if kind == "span" and op in ("older", "newer"):
            op = ">" if op == "older" else "<"
        if op in ("contains", "like", "not like", "starts", "ends"):
            pattern = text.replace("*", "%") if op in ("like", "not like") else re.sub(r"([%_^])", r"^\1", text)
            exact = "%" in pattern and op in ("like", "not like")
            pattern = pattern if exact else (f"%{pattern}%" if op not in ("starts", "ends") else f"{pattern}%" if op == "starts" else f"%{pattern}")
            words = {"starts": "starts with", "ends": "ends with"}.get(op, op)
            self.put(f"{name} {'NOT ' if op == 'not like' else ''}LIKE {lit(pattern)}" + ("" if op in ("like", "not like") else " ESCAPE '^'"), f"{shown} {words} {said}")
            return
        if kind == "time":
            start, end = time_of(re.sub(r"^(on|at|since|from) ", "", low))
            if op in ("<", ">", "<=", ">=") and re.fullmatch(ONE_SPAN, low):        # last_login > 7 days: longer ago than that
                op = "older" if op[0] == ">" else "newer"
            if op in ("older", "newer") or op in ("=", "<") and re.match(r"(the )?last ", low):
                newer = op != "older"
                self.put(f"{name} {'>=' if newer else '<'} {start}", f"{shown} {'newer' if newer else 'older'} than {re.sub('^(the )?last ', '', text)}")
            elif op in ("=", "<>"):
                self.put(f"{name} {'NOT ' if op == '<>' else ''}BETWEEN {start} AND {max(start, end - 0.001)}", f"{shown} {op} {text}")
            else:
                self.put(f"{name} {op.replace('>', '>=') if op == '>' else op} {end if op == '<=' else start}", f"{shown} {op} {text}")
            return
        if op in ("older", "newer"):
            raise Wrong(f"{shown} is no time, so nothing is older or newer.")
        if kind == "text" and op in ("=", "<>") and "*" in text:                       # name = *.log
            self.put(f"{name} {'NOT ' if op == '<>' else ''}LIKE {lit(text.replace('*', '%'))}", f"{shown} {'like' if op == '=' else 'not like'} {said}")
            return
        sql, said = self.plain((text, quoted), kind, shown)
        self.put(f"{name} {op} {sql}", f"{shown} {op} {said}")

    def plain(self, value, kind, name):
        """(what SQLite gets, what people see) of a value."""
        text, _ = value
        if kind == "text":
            text = self.meant(text, name)
        if kind == "span":
            n, said = span_of(text)
            return lit(n), said
        if kind == "size":
            n, said = size_of(text)
            return lit(n), said
        if kind in ("number", "percent"):
            return lit(number_of(text, name)), text
        if kind == "yes":
            word = "yes" if text.lower() in YES else "no" if text.lower() in NO else None
            if not word:
                raise Wrong(f"{name} is yes or no, and not \"{text}\".")
            return lit(word), word
        if kind == "time":
            return lit(time_of(text)[0]), text
        return lit(text), shown_text(text)


def read(line):
    """What was typed, as a Question. Raises Wrong with a reason that people understand."""
    tokens = split(line)
    try:
        return strict(tokens)
    except Wrong as e:
        first = e
    from . import mend
    return mend.read(tokens, first)


def strict(tokens):
    """A question that is in the right order. Only words, tables and columns can have small mistakes."""
    odd = next((t for t in tokens if t.kind == "odd"), None)
    if odd:
        raise Wrong("There is a quote missing." if odd.raw in "'\"`" else f"I don't understand \"{odd.raw}\" here.")
    reader = Reader(tokens)
    reader.question()
    q = reader.q
    q.sql = " ".join(p for p in reader.sql if p)
    q.shown = re.sub(r"\( ", "(", re.sub(r" ([,)])", r"\1", re.sub(r"\s+", " ", " ".join(p for p in reader.out if p))))
    q.short = q.shown[len(reader.bare):] if isinstance(reader.bare, str) and q.shown.startswith(reader.bare) and re.search(r" (where|order by) ", q.shown) else q.shown
    if not is_word(tokens[0], "select"):
        q.shown = q.short
    return q


# ---------- asking ----------

def may(action, a, b, c, d):
    """SQLite asks this before everything it does. Reading the tables in memory, and nothing else."""
    if action == sqlite3.SQLITE_FUNCTION:
        return sqlite3.SQLITE_OK if (b or a or "").lower() in FUNCTIONS + ("like",) else sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ) else sqlite3.SQLITE_DENY


def answer(q, rows):
    """[(values, n)]: what comes out, and which line of the table that is. rows: {table name: [{column: value}]}."""
    con = sqlite3.connect(":memory:")
    try:
        for name, table in q.tables.items():
            columns = ", ".join(f"{c} {'TEXT COLLATE NOCASE' if k in ('text', 'yes') else 'NUMERIC'}" for c, k in table.types.items())
            con.execute(f"CREATE TABLE {name} ({columns}, _n INTEGER)")
            con.executemany(f"INSERT INTO {name} VALUES ({', '.join('?' * (len(table.types) + 1))})", ([r.get(c) for c in table.types] + [n] for n, r in enumerate(rows[name])))
        con.commit()
        con.set_authorizer(may)
        stop = time.monotonic() + TOO_LONG
        con.set_progress_handler(lambda: time.monotonic() > stop, 20000)
        try:
            found = con.execute(q.sql).fetchmany(MOST + 1)
        except sqlite3.OperationalError as e:
            raise Wrong(f"That took more than {TOO_LONG} seconds, so it was stopped. Ask for less, with where or limit." if "interrupted" in str(e) else f"That question doesn't work: {e}.") from None
        except sqlite3.Error as e:
            raise Wrong(f"That question doesn't work: {e}.") from None
        return [(r[:-1], r[-1]) if q.whole else (r, None) for r in found]
    finally:
        con.close()


def in_words(value, kind):
    """A value the way j++ shows it everywhere."""
    if value is None or value == "":
        return "never" if kind == "time" else "-"
    if kind == "size" and isinstance(value, (int, float)):
        return system.gigabytes(value)
    if kind == "time" and isinstance(value, (int, float)):
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(value))
    if kind == "span":
        left, out = int(value), []
        for name, n in (("days", 86400), ("h", 3600), ("min", 60), ("s", 1)):
            if left >= n and len(out) < 2 or name == "s" and not out:
                out.append(f"{left // n} {name if left // n != 1 or name != 'days' else 'day'}")
                left %= n
            elif out:
                break
        return " ".join(out)
    if isinstance(value, float):
        value = int(value) if value == int(value) else round(value, 1)
    return f"{value}%" if kind == "percent" else " ".join(str(value).split())


# ---------- on the screen ----------

TITLE = "Search"


def corrected(q):
    return "I read " + ", ".join(f'"{a}" as "{b}"' for a, b in q.fixed[:4]) + ". " if q.fixed else ""


def hints(q, rows):
    """When nothing fits: what there is in the columns that were compared with a text."""
    out = []
    for table, column in re.findall(r"(?:(\w+)\.)?(\w+) (?:=|IN \() '", q.sql):
        t = q.tables.get(table) or next(iter(q.tables.values()))
        there = sorted({str(r[column]) for r in rows[t.name] if r.get(column) not in (None, "")}) if column in t.types and t.types[column] == "text" else []
        if 0 < len(there) <= 12 and len(", ".join(there)) < 150:
            out.append(f"In {column} there is: {', '.join(there)}.")
    return " ".join(dict.fromkeys(out))


def ask(ui, line):
    """Answer a question on the screen, or say why not."""
    from .steps import lines_of
    from . import menus
    tokens = split(line)
    change = change_of(tokens)
    if change:
        no_change(ui, line, tokens, *change)
        return
    if len(tokens) == 2 and tokens[0].low in ("describe", "desc"):
        about_table(ui, tokens[1].low)
        return
    try:
        q = read(line)
        ui.running = next(iter(q.tables.values())).home             # so the line at the top says where these things live
        rows, things, notes = {}, {}, []
        for name, table in q.tables.items():
            rows[name], things[name] = table.load(ui, q, notes)
            if ui.leaving():
                return
        found = answer(q, rows)
    except Stop:                                                # said already, like "Docker is not running"
        return
    except Wrong as e:
        if e.table is not None:
            which_table(ui, e.table, e.fits, line)
        else:
            ui.say(str(e), bad=True)
        return
    ui.msg = ""
    note = corrected(q)
    if q.left:
        note += f"I don't know {' and '.join(chr(34) + w + chr(34) for w in q.left[:4])} here, so I left that out. "
    if not found and not any(rows.values()) and "files" not in rows:
        ui.say(f"{note}There is nothing in {' and '.join(rows)} on this server. {' '.join(notes)}".strip())
        return
    if not found:
        ui.say(f"{note}Nothing fits: {q.short}. {hints(q, rows)} {' '.join(notes)}".strip())
        return
    if len(found) == 1 and len(q.heads) == 1 and not q.whole:
        ui.say(f"{note}{q.heads[0][0]}: {in_words(found[0][0][0], q.heads[0][1])}   ({q.shown})")
        return
    more, found = len(found) > MOST, found[:MOST]
    texts = [[in_words(v, k) for v, (_, k) in zip(values, q.heads)] for values, _ in found]
    about = [things[next(iter(q.tables))][n] if n is not None else None for _, n in found]
    lines = lines_of(fitting([[h.replace("_", " ").capitalize() for h, _ in q.heads]] + texts, [h for h, _ in q.heads], ui.scr.getmaxyx()[1] - 8))
    count = f"The first {MOST} lines" if more else system.many(len(found), "line")
    start = 0
    while True:
        i = ui.choose(TITLE, lines[1:], hint=q.shown if len(q.shown) < ui.scr.getmaxyx()[1] - 2 else q.short, heads={0: "      " + lines[0]}, things=about, start=start, status=[(" ".join([f"{note}{count}{'.' if notes else ''}", *notes]), "ok")])
        if i is None:
            return
        start = i
        if about[i] and menus.OPENS.get(about[i].kind):
            ui.open_thing(about[i], TITLE, i)
        else:
            from .steps import table as columns
            ui.page("One line", columns([(h.replace("_", " ").capitalize(), t) for (h, _), t in zip(q.heads, texts[i])]), things=about[i] or None)
        if ui.pending:
            return


def fitting(rows, names, width):
    """Cells that fit on the screen next to each other: the widest columns give the room. The end of a path says most."""
    wide = [min(60 if len(names) > 1 else 300, max(len(r[n]) for r in rows)) for n in range(len(names))]
    while sum(wide) + 2 * len(wide) > width and max(wide) > 24:
        wide[wide.index(max(wide))] -= 1
    dots = S["dots"]
    return [[t if len(t) <= w else dots + t[len(dots) - w:] if name in ("path", "folder", "home") else t[:w - len(dots)] + dots for t, w, name in zip(r, wide, names)] for r in rows]


KINDS = {"text": "text", "size": "a size, like 100 MB", "number": "a number", "percent": "a number", "span": "a length of time, like 2 minutes", "time": "a time, like today or 7 days ago", "yes": "yes or no"}


def about_table(ui, name):
    """DESCRIBE: the columns of a table."""
    from .steps import table as columns
    from .tables import table_called
    t = table_called(name)
    ui.running = t.home
    ui.page(f"What {t.name} has", columns([(c, KINDS[k]) for c, k in t.types.items()], ["Name", "What it is"]) + f"\n\nAsk it like: select {t.usual[0]} from {t.name} where {t.usual[-1]} = something")


def which_table(ui, name, fits=None, line=""):
    """Nobody knows this table: show the ones there are. fits: the ones that have all the columns of this line."""
    from .steps import lines_of
    from .tables import TABLES
    from .databases import here
    every = list(TABLES.values())
    texts = lines_of([(t.name, ", ".join(t.types)) for t in every])
    said = f"The search has no table \"{name}\". These are the ones it has." if name.lower() not in ("table", "tables") else "These are the tables that you can ask."
    if not name:
        said = "Which one do you mean?"
        every = [t for t in every if t.name in fits] if fits else every
        texts = lines_of([(t.name, ", ".join(t.types)) for t in every])
    real = [(said + (" For a table in your own database, open that database first." if here() else ""), "plain")]
    i = ui.choose("Tables", texts + (["Open a database"] if here() else []), status=real)
    if i is None:
        return
    if i == len(every):
        ui.run_action("db.tables")
    elif not name and fits:
        first, _, rest = re.sub(r"\s+", " ", line.strip()).partition(re.search(r"\bwhere\b|$", line, re.I).group() or "\0")
        ask(ui, f"{first} from {every[i].name} where {rest}" if rest else f"{line} from {every[i].name}")
    else:
        ask(ui, f"select * from {every[i].name}")


def no_change(ui, line, tokens, what, token):
    """DELETE, INSERT and UPDATE change nothing here. The normal job for it, with its questions, does."""
    from . import spec
    from .tables import table_called
    table = table_called(token.low)
    if not table:
        which_table(ui, token.text)
        return
    ui.running = table.home
    jobs = [j for j in table.jobs.get(what, ()) if j in spec.JOBS]
    said = {"delete": "deleted", "insert": "added", "update": "changed"}[what]
    if not jobs:
        ui.say(f"Nothing was {said}: this search only reads.")
        return
    target = None
    where = next((n for n, t in enumerate(tokens) if is_word(t, "where")), None)
    if where and what != "insert":                              # exactly one thing: the job starts with it
        try:
            q = read(f"select {table.usual[0]} from {table.name} " + " ".join(t.raw for t in tokens[where:]))
            rows, things = table.load(ui, q, [])
            found = answer(q, {table.name: rows})
            thing = things[found[0][1]] if len(found) == 1 and found[0][1] is not None else None
            target = thing.name if isinstance(thing, Thing) else None
            if not found:
                ui.say(f"Nothing fits, so there is nothing to {'delete' if what == 'delete' else 'change'}: {q.shown}. {hints(q, {table.name: rows})}".strip())
                return
        except Wrong as e:
            ui.say(str(e), bad=True)
            return
    i = ui.choose(TITLE, [spec.JOBS[j]["label"] + (f": {target}" if target else "") for j in jobs],
                  status=[(f"Nothing was {said}: this search only reads. With {'these jobs' if len(jobs) > 1 else 'this job'} you can do it, and it asks first.", "warn")])
    if i is not None:
        ui.run_action(jobs[i], target)


def folder_of(ui, q):
    """The folder that a question about files starts in: the one it names, or the open one."""
    where = os.path.normpath(os.path.join(getattr(ui, "folder", None) or os.getcwd(), os.path.expanduser(q.folder or ".")))
    if not os.path.isdir(where):
        raise Wrong(f"There is no folder {q.folder or where}.")
    return where
