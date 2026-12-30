"""Broken SQL that query.py can't read as it stands: this puts the pieces where they belong. "display services where
(select service status like 'off')" becomes "select ... from services where status like off". Proper SQL never comes
here, and what was made of a broken one stands above the answer. A filter is never left out: when nobody can tell what
it means, the answer is a sentence that says so."""
import re

from . import query
from .query import FIRST, FUNCTIONS, ORDER, Token, Wrong, is_place, is_word, near, operator_at, word_token as word

VERBS = ("select", "display", "show", "list", "get", "find", "give", "fetch", "print", "view", "search", "see", "return", "read", "query", "pick", "choose", "tell", "bring", "filter")
CHATTER = ("i", "we", "want", "need", "to", "me", "us", "please", "can", "could", "you", "the", "a", "an", "any", "my", "just", "would", "like", "there", "for")
LIGHT = ("the", "a", "an", "my", "any", "only", "there", "their", "its")
WHERE = ("where", "whose", "with", "having", "which", "that", "when", "if", "wich", "were")
COUNTS = {"count": "count", "sum": "sum", "avg": "avg", "average": "avg", "min": "min", "minimum": "min", "max": "max", "maximum": "max", "total": "total"}
SAYS = ("=", "==", "<", ">", "<=", ">=", "<>", "!=")
NEEDS = "A question looks like: select name from people where admin = yes"


def signs(tokens):
    """Typing mistakes that need no knowledge of tables: => && a quote too many, words that stand twice."""
    out = []
    for t in tokens:
        if t.kind == "odd":                                         # a quote without its other half, or a sign that means nothing here
            continue
        if t.raw in ("&&", "&", "||"):
            t = word("or" if t.raw == "||" else "and")
        if re.fullmatch(r"\[.+\]", t.low):
            t = word(t.text[1:-1])
        glued = re.fullmatch(r"(top|first|limit)(\d+)", t.low)
        out += [word(glued.group(1)), word(glued.group(2))] if glued else [t]
        if len(out) > 1 and out[-2].kind == "op" and t.kind == "op":
            both = {"=": {">": ">=", "<": "<=", "=": "="}, "==": {"=": "="}, ">": {"=": ">="}, "<": {"=": "<=", ">": "<>"}}.get(out[-2].raw, {}).get(t.raw)
            if both:
                out[-2:] = [Token("op", both, both)]
        elif len(out) > 1 and t.low and t.low == out[-2].low and t.low in ("select", "from", "where", "and", "or", "order", "by", "group", "limit", "like", "is"):
            out.pop()
    while out and (out[-1].raw in (";", ",") or out[-1].low in ("and", "or", "where", "by", "order", "not", "from")):
        out.pop()
    while out and out[0].raw in (";", ","):
        out.pop(0)
    while len(out) > 2 and out[0].raw == "(" and closing(out, 0) == len(out) - 1:
        out = out[1:-1]
    return out


def closing(tokens, at):
    """Where the bracket at this place closes. Without its other half: behind the end."""
    depth = 0
    for n in range(at, len(tokens)):
        depth += (tokens[n].raw == "(") - (tokens[n].raw == ")")
        if not depth:
            return n
    return len(tokens)


def start(tokens):
    """Without "display", "show me", "i want": what it is about comes first."""
    n = 0
    while n < len(tokens) - 1 and (tokens[n].low in VERBS + CHATTER or tokens[n].raw == "," or n == 0 and is_verb(tokens[n])):
        n += 1
    return tokens[n:]


def is_verb(token):
    from .tables import table_called
    return token.low in VERBS or not table_called(token.low) and is_word(token, *VERBS[:8])


class Mender:
    def __init__(self, tokens):
        self.table, self.folder, self.left, self.names = None, None, [], set()
        self.tokens = tokens
        self.most = []                  # "the biggest files": how that is sorted

    def exact(self, token):
        from .tables import SAID
        return SAID.get(token.low) if token.low else None

    def column(self, token, exact=False):
        """The column this word means, also written as users.name."""
        if token.kind not in ("word", "text") or token.kind == "text" and token.raw[0] == "'":
            return None
        text = token.text.lower()
        return self.table.column(text, exact) or ("." in text and self.table.column(text.rsplit(".", 1)[1], True)) or None

    # ---------- which table ----------
    def find_table(self, t):
        """Take the table, and what belongs to it, out of the words. The rest goes back."""
        from .tables import TABLES, table_called
        depth, unknown = 0, None
        flat = [n for n, k in enumerate(t) if (depth := depth + (k.raw == "(") - (k.raw == ")")) == 0 and k.raw != ")"]
        for n in flat:
            if not (is_word(t[n], "from") or t[n].low in ("form", "in", "of", "into", "under")) or n + 1 >= len(t):
                continue
            to = n + 1
            while to < len(t) - 1 and t[to].low in LIGHT + ("table", "all"):
                to += 1
            if is_place(t[to].text) and (t[n].low != "in" or not self.table) and (not self.table or self.table.name == "files"):
                self.table, self.folder = TABLES["files"], t[to].text
                t = t[:n] + [HERE] + t[to + 1:]
                return [k for i, k in enumerate(t) if not (self.exact(k) is self.table and not self.is_name(t, i))]
            if table_called(t[to].low) and (is_word(t[n], "from") or self.exact(t[to])):
                self.table = table_called(t[to].low)
                rest = t[:n] + t[to + 1:]
                if self.table.name == "files":
                    at = next((i for i, k in enumerate(rest[:-1]) if k.low in ("from", "in", "under", "of") and is_place(rest[i + 1].text)), None)
                    if at is not None:
                        self.folder, rest = rest[at + 1].text, rest[:at] + rest[at + 2:]
                        n -= 2 if at < n else 0
                rest = self.no_alias(rest, n)
                return rest[:n] + [HERE] + rest[n:]
            if is_word(t[n], "from") and t[to].kind == "word" and unknown is None:
                unknown = n, to
        where = next((n for n in flat if t[n].low in WHERE or is_word(t[n], "where")), len(t))
        at = next((n for n in flat if n < where and self.exact(t[n])), None)
        if at is None:
            at = next((n for n in flat if n < where and len(t[n].low) > 3 and table_called(t[n].low)), None)
        after = next((n for n in flat if at is not None and at < n < where), None)
        if after and self.exact(t[after]) and self.exact(t[after]).column(t[at].low, True):         # user process, service logs
            at = after
        if at is None:                                              # count(users), users.name
            hidden = next((k for k in t if self.exact(k)), None) or next((word(k.low.split(".")[0]) for k in t if "." in k.low and self.exact(word(k.low.split(".")[0]))), None)
            if hidden:
                self.table = self.exact(hidden)
                return t
        if at is None and unknown:
            raise Wrong(f"There is no table \"{t[unknown[1]].text}\" here.", table=t[unknown[1]].text)
        if at is None:
            return self.guess_table(t)
        self.table = table_called(t[at].low)
        if unknown:                                                 # logs from ssh, files from ben
            origin = "service" if self.table.name == "logs" else "person" if "person" in self.table.types else None
            said = t[unknown[1]]
            t = [k for n, k in enumerate(t) if n not in unknown]
            at -= sum(n < at for n in unknown)
            if origin:
                t = t[:at + 1] + [word(origin), Token("op", "=", "="), said, word("and")] + t[at + 1:]
            else:
                self.left.append(said.text)
        rest = t[:at] + [HERE] + t[at + 1:]
        for i, k in enumerate(rest[:-1]):                           # select files larger than 1 gb in /var
            if self.table.name == "files" and k.low in ("from", "in", "under", "of") and is_place(rest[i + 1].text):
                self.folder = rest[i + 1].text
                return rest[:i] + rest[i + 2:]
        return rest

    def no_alias(self, t, n):
        """"from users u" or "from users users": the short name goes."""
        if n < len(t) and t[n].low and (re.fullmatch(r"[a-z]", t[n].low) or self.exact(t[n]) is self.table) and not self.is_name(t, n):
            return t[:n] + t[n + 1:]
        return t

    def is_name(self, t, n):
        """"user" is a table and a column. It is the column in "user = ben", and not in "user name" or "user permission"."""
        if not self.table.column(t[n].low, True):
            return False
        after = t[n + 1] if n + 1 < len(t) else None
        return not (after and (self.column(after, True) or after.low in self.table.known or after.raw == "*"))

    def guess_table(self, t):
        """No table at all: the columns say which one it can be."""
        from .tables import TABLES
        words = [k.low for n, k in enumerate(t) if k.low and (n + 1 < len(t) and operator_at(t, n + 1)[0] or not n or t[n - 1].raw == ",")]
        fits = [tb for tb in TABLES.values() if words and all(tb.column(w, True) or w in VERBS + WHERE or w == "*" for w in words)]
        if len(fits) > 1:                                           # permission = admin: only people have such a permission
            sure = [tb for tb in fits if any((c := tb.column(k.low, True)) in tb.meanings and any(v.text.lower() in tb.meanings[c] for v in t[n + 1:n + 4]) for n, k in enumerate(t) if k.low)]
            fits = sure if len(sure) == 1 else fits
        if len(fits) != 1:
            raise Wrong("From which table?", table="", fits=[tb.name for tb in fits] or None)
        self.table = fits[0]
        return t

    # ---------- the pieces ----------
    def mend(self, inside=False):
        t = self.tokens
        at = next((n for n, k in enumerate(t[:-1]) if k.raw == "(" and is_verb(t[n + 1]) and (not n or is_word(t[n - 1], "from"))), None)
        if at is not None:                                          # from (select ...): the filters of both count
            end = closing(t, at)
            other = Mender(t[at + 1:end])
            made = other.mend()
            if any(k.low in ("group", "limit", "having", "distinct") for k in made):
                raise Wrong("A question inside FROM is too much for this search. Ask the table itself.")
            where = next((n for n, k in enumerate(made) if k.low == "where"), len(made))
            order = next((n for n, k in enumerate(made) if k.low == "order"), len(made))
            extra = made[where + 1:order]
            rest = t[end + 1:]
            if rest and rest[0].low == "as":
                rest = rest[2:]
            elif rest and rest[0].low and not is_word(rest[0], *WHERE, "order", "group", "limit", "sort"):
                rest = rest[1:]
            before = t[:at] if t[:at] and is_word(t[at - 1], "from") else t[:at] + [word("from")]
            has = next((n for n, k in enumerate(rest) if is_word(k, "where")), None)
            t = before + [word(other.table.name)] + ([word(other.folder)] if other.folder else []) + (rest[:has] if has is not None else rest)
            if extra:
                more = rest[has + 1:] if has is not None else []
                tail = next((n for n, k in enumerate(more) if is_word(k, "order", "group", "limit", "sort")), len(more))
                t = before + [word(other.table.name)] + [word("where"), mark("("), *extra, mark(")")] + ([word("and"), mark("("), *more[:tail], mark(")")] if more[:tail] else []) + more[tail:] + (rest if has is None else [])
            elif has is not None:
                t += rest[has:]
            self.folder = other.folder
        t = start(t) if not inside else start(t)
        t = self.find_table(t)
        cols, conds, group, order, limit, down = self.parts(t)
        out = [word("select")]
        if any(k.low == "distinct" or k.low == "unique" for k in cols):
            cols = [k for k in cols if k.low not in ("distinct", "unique")]
            out.append(word("distinct"))
        cols, early = self.columns(cols)
        conds = early + ([word("and")] if early and conds else []) + conds
        if group and cols:                                          # select count(*) from processes group by person
            shown = [k for k in group if self.column(k) and self.column(k) not in [self.column(c) for c in cols]]
            cols = [k for g in shown for k in (g, mark(","))] + cols
        out += cols
        out += [word("from"), word(self.table.name)] + ([word("from"), Token("text", self.folder, f"'{self.folder}'")] if self.folder else [])
        conds, having = self.split_having(conds)
        made = self.conditions(conds)
        out += [word("where"), *made] if made else []
        if group:
            out += [word("group"), word("by"), *self.by(group)]
        order = order or self.most
        made = self.conditions(having)
        out += [word("having"), *made] if made else []
        if order:
            out += [word("order"), word("by"), *self.by(order, down)]
        return out + ([word("limit"), word(limit)] if limit else [])

    def split_having(self, conds):
        at = next((n for n, k in enumerate(conds) if k.low == "having"), None)
        return (conds, []) if at is None else (conds[:at], conds[at + 1:])

    def parts(self, t):
        """(columns, conditions, group by, order by, limit, is it "top 5"?)"""
        cols, conds, group, order, limit, down, now = [], [], [], [], None, False, "cols"
        n, depth = 0, 0
        while n < len(t):
            k, after = t[n], t[n + 1] if n + 1 < len(t) else word("")
            depth += (k.raw == "(") - (k.raw == ")")
            value = n and (t[n - 1].kind == "op" or t[n - 1].low == "like")                # name = order
            if depth > 0 and k.raw != "(" or value or k.kind == "text":
                pass
            elif k.low == "select":
                n, now = n + 1, "cols"
                continue
            elif k.low in ("limit", "top", "first") or is_word(k, "limit") and after.text.isdigit():
                more = t[n + 2] if n + 2 < len(t) else word("")
                number = after if after.text.isdigit() else more if after.raw == "=" and more.text.isdigit() else None
                if number or k.low == "limit":
                    limit, down = number.text if number else None, down or k.low == "top"
                    n += 1 if not number else 2 if number is after else 3
                    continue
            elif (k.low in ("order", "sort", "ordered", "sorted") or is_word(k, "order", "sort") and (after.low == "by" or self.column(after, True))) and not self.column(k, True):
                n, now = n + 1 + (after.low == "by" or is_word(after, "by")), "order"
                continue
            elif (is_word(k, "group") or k.low == "grouped") and (after.low in ("by", "bt", "y") or now != "cols"):
                n, now = n + 1 + (after.low in ("by", "bt", "y")), "group"
                continue
            elif k.low == "by" and now == "cols":
                n, now = n + 1, "order"
                continue
            elif k.low == "having":
                now = "conds"
            elif (k.low in WHERE or is_word(k, "where")) and not self.column(k, True):
                n, now = n + 1, "conds"
                if conds and conds[-1].low not in ("and", "or", "not"):
                    conds.append(word("and"))
                continue
            elif k is HERE and now != "cols":
                n += 1
                continue
            {"cols": cols, "conds": conds, "group": group, "order": order}[now].append(k)
            n += 1
        return cols, conds, group, order, limit, down

    def columns(self, t):
        """What comes out, and the conditions that stand there without a WHERE: (tokens, tokens)."""
        out, n, behind = [], 0, False                               # behind the name of the table a word is more likely a filter

        def add(*tokens):
            if out:
                out.append(mark(","))
            out.extend(tokens)
        while n < len(t):
            k, after = t[n], t[n + 1] if n + 1 < len(t) else word("")
            if k is HERE:
                behind, n = True, n + 1
                continue
            sort = next((c for c in self.table.types if self.table.types[c] == ("time" if k.low in ("newest", "latest", "oldest") else "size")), None) if k.low in FIRST else None
            if sort:
                self.most, n = [word(sort), word(FIRST[k.low].lower())], n + 1
                continue
            column = self.column(k, k.low in self.table.known)
            kind = self.table.types.get(column)
            if behind and column and after.raw != "," and (n and t[n - 1].raw != ",") and (kind == "yes" or kind == "time" and after.low in ("today", "yesterday", "last") or after.low in self.table.meanings.get(column, ())):
                return out, t[n:]
            says = k.low in self.table.known or k.low in ("today", "yesterday", "last", "past") and self.usual("time") or k.kind == "text" and k.raw[0] == "'" and not self.table.column(k.low or k.text, True)
            if k.raw == "," or k.low in ("and", "of", "from", "as", "in", "is", "are", "all", "every", "columns", "column", "fields", "field", "*", "everything") + LIGHT:
                if k.low in ("*", "all", "everything") and (k.low != "all" or not out) and "*" not in [o.raw for o in out] and not (k.low == "all" and len(t) > 1):
                    add(mark("*"))
                if k.low == "as" and out and after.kind in ("word", "text"):
                    out.extend([k, after])
                    self.names.add(after.text.lower())
                    n += 1
                n += 1
            elif self.exact(k) is self.table and not self.is_name(t, n):
                n += 1
            elif k.low in ("number", "how", "amount") and after.low in ("of", "many") or k.low in COUNTS or near(k.low, COUNTS) and after.raw == "(":
                name = COUNTS.get(k.low) or near(k.low, COUNTS) or "count"
                n += 2 if k.low in ("number", "how", "amount") else 1
                end = closing(t, n) if n < len(t) and t[n].raw == "(" else None
                inner = [w for w in (t[n + 1:end] if end else t[n:n + 2] if n < len(t) and t[n].low in ("of", "the") else t[n:n + 1]) if w.low not in ("of", "the", "distinct")]
                what = next((c for c in (self.column(w) for w in inner if self.exact(w) is not self.table) if c), None) if inner else None
                add(word(name), mark("("), word(what) if what and not (name == "count" and not end) else mark("*"), mark(")"))
                if not what and name != "count":
                    raise Wrong(f"Which number should {name} take? Like: {name}({next((c for c, kind in self.table.types.items() if kind not in ('text', 'yes', 'time')), self.table.usual[0])})")
                n = end + 1 if end else n + (len(inner) if what and name != "count" else 0)
            elif column and not (operator_at(t, n + 1)[0] or after.kind == "text" or after.text.isdigit() or after.low in self.table.known and not self.column(after, True)):
                if "*" not in [o.raw for o in out]:                 # * has it already
                    add(self.typed(k))
                n += 1
            elif k.low in FUNCTIONS and after.raw == "(":
                end = closing(t, n + 1)
                add(k, *t[n + 1:end], mark(")"))
                n = end + 1
            elif column or operator_at(t, n)[0] or k.raw == "(" or k.low == "not" or says or behind and k.text.strip():
                return out, t[n:]
            elif operator_at(t, n + 1)[0] or not k.text.strip():
                return out, t[n:]                                   # no column, but it is compared: conditions() says so
            else:
                self.left.append(k.text)
                n += 1
        return out, []

    def by(self, t, down=False):
        """The columns after ORDER BY and GROUP BY."""
        out, n = [], 0
        while n < len(t):
            k = t[n]
            way = ORDER.get(k.low) or FIRST.get(k.low) or ("DESC" if is_word(k, "descending", "desc") else "ASC" if is_word(k, "ascending") else None)
            if k.low in COUNTS and n + 1 < len(t) and t[n + 1].raw == "(" or k.low in FUNCTIONS and n + 1 < len(t) and t[n + 1].raw == "(":
                end = closing(t, n + 1)
                inner = [word(self.column(w) or w.text) if w.low and w.raw != "*" else w for w in t[n + 2:end]]
                out += ([mark(",")] if out else []) + [word(COUNTS.get(k.low, k.low)), mark("("), *inner, mark(")")]
                n = end
            elif k.low == "count" and not self.column(k, True) and "count" not in self.names:
                out += ([mark(",")] if out else []) + [word("count"), mark("("), mark("*"), mark(")")]
            elif way and out and not self.column(k, True):
                out.append(word(way.lower()))
            elif k.low in self.names or k.text.isdigit():
                out += ([mark(",")] if out else []) + [k]
            elif self.exact(k) is self.table and not self.is_name(t, n) or k.raw in (",", "(", ")") or k.low in LIGHT + ("first", "and", "by", "then", "in", "order", "of"):
                pass
            elif self.column(k):
                out += ([mark(",")] if out else []) + [self.typed(k)]
            elif k.low:
                raise Wrong(self.no_column(k))
            n += 1
        if out and down and out[-1].low not in ("asc", "desc"):
            out.append(word("desc"))
        if not out:
            raise Wrong(f"By which column? Like: order by {self.table.usual[0]}")
        return out

    def typed(self, token):
        """The word as it was typed, so that the reader tells what it corrected. Only users.name becomes name."""
        return token if self.table.column(token.text.lower()) else word(self.column(token))

    def no_column(self, token):
        return f"{self.table.name} has no \"{token.text}\". It has: {', '.join(self.table.types)}."

    # ---------- conditions ----------
    def begins(self, t, n):
        """Does a new condition start here? For a forgotten AND."""
        if n >= len(t):
            return False
        return bool(self.column(t[n], True)) and bool(operator_at(t, n + 1)[0])

    def usual(self, kind):
        return next((c for c, k in self.table.types.items() if k == kind), None)

    def by_value(self, t, n):
        """"bigger than 100 MB", "older than 2 days", "> 80%": the column that goes with such a value."""
        text = " ".join(k.text for k in t[n:n + 3]).lower()
        if re.match(r"[\d.]+ ?(%|percent)", text):
            return self.usual("percent")
        if re.match(r"[\d.]+ ?([kmgt]i?b|bytes?|[kmgt])\b", text) and self.usual("size"):
            return self.usual("size")
        if re.match(r"(an? |[\d.]+ ?)[a-z]", text) and self.usual("span"):
            return self.usual("span")
        return self.usual("time") if re.match(r"(an? |[\d.]+ ?)(s|m|h|d|w|y)|today|yesterday|\d{4}-", text) else self.usual("size")

    def conditions(self, t):
        t = [k for k in t if k is not HERE]
        out, n, depth, last = [], 0, 0, None

        def joined():
            """An AND that nobody typed."""
            if out and out[-1].low not in ("and", "or", "not") and out[-1].raw != "(":
                out.append(word("and"))
        while n < len(t):
            k, after = t[n], t[n + 1] if n + 1 < len(t) else word("")
            if k.raw == "(" and is_verb(after):                     # where (select service status like 'off'): only a filter
                end = closing(t, n)
                inner = t[n + 2:end]
                at = next((i for i, w in enumerate(inner) if is_word(w, "where")), None)
                cut = next((i for i, w in enumerate(inner) if is_word(w, "from")), None)
                inner = inner[at + 1:] if at is not None else inner[:cut] + inner[cut + 2:] if cut is not None else inner
                t = t[:n + 1] + inner + [mark(")")] + t[end + 1:]
                continue
            if k.raw == "(":
                joined()
                out.append(k)
                n, depth = n + 1, depth + 1
                continue
            if k.raw == ")":
                while out and out[-1].low in ("and", "or", "not"):
                    out.pop()
                if depth and out and out[-1].raw == "(":
                    out.pop()
                    depth -= 1
                elif depth:
                    out.append(k)
                    depth -= 1
                n += 1
                continue
            if k.raw == "," or k.raw == ";" or is_word(k, "and", "or") and not self.column(k, True):
                if out and out[-1].low not in ("and", "or", "not") and out[-1].raw != "(":
                    out.append(word("or" if k.low == "or" else "and"))
                n += 1
                continue
            if k.low in LIGHT + WHERE + ("select", "is", "are", "all", "it", "they") and not self.column(k, True) and not (k.low in ("is", "are") and operator_at(t, n)[1] > 1):
                n += 1
                continue
            if k.low == "not":
                joined()
                out.append(k)
                n += 1
                continue
            if self.exact(k) is self.table and not self.is_name(t, n) and n + 1 < len(t):       # service status, user name
                n += 1
                continue
            if k.low in COUNTS and after.raw == "(":
                end = closing(t, n + 1)
                joined()
                out += [word(COUNTS[k.low]), *[word(self.column(w)) if w.low and self.column(w) else w for w in t[n + 1:end]], mark(")")]
                n, last = self.compare(t, end + 1, out, "number"), None
                continue
            if k.low in self.names:
                joined()
                out.append(k)
                n = self.compare(t, n + 1, out, "number")
                continue
            known = self.table.known.get(k.low)
            swapped = self.column(after, True)                      # with admin permission
            if swapped and k.low in self.table.meanings.get(swapped, ()) and not operator_at(t, n + 2)[0]:
                joined()
                out += [word(swapped), Token("op", "=", "="), k]
                last, n = swapped, n + 2
                continue
            since = query.re.match(r"(last|past) (\d+ ?)?[a-z]+", " ".join(w.low for w in t[n:n + 3])) if self.usual("time") else None
            long = 3 if since and since.group(2) and re.fullmatch(r"\d+", after.low) else 2
            if since and re.fullmatch(query.ONE_SPAN, " ".join(w.low for w in t[n + 1:n + long]) if long == 3 or after.low[:1].isdigit() else "a " + after.low):
                joined()
                out += [word(self.usual("time")), word("in"), word("last"), *(t[n + 1:n + long] if long == 3 or after.low[:1].isdigit() else [word("1"), after])]
                n += long
                continue
            column = self.column(k, bool(known))
            if column and not (known and not operator_at(t, n + 1)[0] and self.table.types[column] != "yes"):
                joined()
                op, long = operator_at(t, n + 1)
                if op == "=" and n + 1 + long < len(t) and t[n + 1 + long].low in FIRST:       # cpu is highest
                    self.most, n = [word(column), word(FIRST[t[n + 1 + long].low].lower())], n + 2 + long
                    continue
                out.append(self.typed(k))
                last = column
                n = self.compare(t, n + 1, out, self.table.types[column])
                continue
            if known:
                joined()
                out += [word(known[0]), Token("op", "=", "="), word(known[1])]
                last, n = known[0], n + 1
                continue
            op, long = operator_at(t, n)
            if op and op not in ("in", "="):
                pick = self.by_value(t, n + long) if op in ("<", ">", "<=", ">=", "older", "newer", "between") else self.name()
                if op in ("older", "newer") and self.usual("time"):
                    pick = self.usual("time")
                pick = last if last and op not in ("older", "newer") else pick
                if not pick:
                    raise Wrong(f"What should be compared? Write it like: {self.table.usual[0]} = something")
                joined()
                out.append(word(pick))
                n, last = self.compare(t, n, out, self.table.types[pick]), pick
                continue
            if k.low in ("today", "yesterday") and self.usual("time"):
                joined()
                out += [word(self.usual("time")), Token("op", "=", "="), k]
                n += 1
                continue
            if op == "=" and k.kind == "op" and not last:
                raise Wrong(f"What should be {after.text}? Write it like: {self.table.usual[0]} = {after.text}")
            if last and out and out[-1].low == "or":                # is failed or stopped
                out += [word(last), Token("op", "=", "=")]
                n = self.value(t, n, out)
                continue
            if (operator_at(t, n + 1)[0] or not self.name()) and k.kind != "text":
                raise Wrong(self.no_column(k))
            number = self.usual("number")
            if k.text.isdigit() and number:                         # select port 22
                joined()
                out += [word(number), Token("op", "=", "="), k]
                n += 1
                continue
            joined()                                                # select services nginx: a part of its name
            out += [word(self.name()), word("contains")]
            n, last = self.value(t, n, out), None
        while out and (out[-1].low in ("and", "or", "not") or out[-1].raw == "("):
            depth -= out.pop().raw == "("
        return out + [mark(")")] * depth

    def name(self):
        return next((c for c in ("name", "text", "what", "program", "person", "folder") if self.table.types.get(c) == "text"), None)

    def compare(self, t, n, out, kind):
        """What comes after a column: the operator, also a forgotten one, and the value. Gives where it ends."""
        while n < len(t) and t[n].low in ("the", "a", "an", "value", "status", "state") and operator_at(t, n + 1)[0]:
            n += 1
        op, long = operator_at(t, n)
        k = t[n] if n < len(t) else word("")
        if not op:
            if k.kind == "end" or not k.raw or k.raw in (")", ",", ";") or is_word(k, "and", "or") or kind == "yes" and (self.begins(t, n) or k.low in ("where", "order")):
                return n                                            # a yes or no column alone; for others the reader says what is missing
            out.append(Token("op", "=", "=") if kind in ("text", "yes", "number", "time") else Token("op", ">", ">"))
            return self.value(t, n, out)
        out += t[n:n + long]
        n += long
        if op == "=" and n < len(t) and t[n].low == "not":
            out.append(t[n])
            n += 1
        if op in ("in", "not in"):
            return self.many(t, n, out)
        if op in ("between", "not between"):
            n = self.value(t, n, out, ("and", "to", "-", ",", "or"))
            out.append(word("and"))
            return self.value(t, n + 1, out)
        if n < len(t) and t[n].raw == "(":
            end = closing(t, n)
            if end > n + 1 and is_verb(t[n + 1]):
                out += [mark("("), *Mender(t[n + 1:end]).mend(True), mark(")")]
                return end + 1
            if op == "=" and any(k.raw == "," for k in t[n:end]):                      # state = (failed, off)
                del out[-long:]
                out.append(word("in"))
                return self.many(t, n, out)
            out += [k for k in t[n + 1:end]]
            return end + 1
        return self.value(t, n, out)

    def value(self, t, n, out, stop=()):
        """The words of one value. A forgotten AND ends it too."""
        some = False
        while n < len(t):
            k = t[n]
            if k.raw in (")", ",", ";", "(") or stop and k.low in stop and some or not stop and some and is_word(k, "and", "or") or some and not stop and self.begins(t, n):
                break
            if some and (k.kind == "text" or out[-1].kind == "text"):
                break
            if k.low in ("the", "an") and not some and n + 1 < len(t) and t[n + 1].low:
                n += 1
                continue
            out.append(k)
            some, n = True, n + 1
        return n

    def many(self, t, n, out):
        """The list after IN, also without its brackets."""
        end = closing(t, n) if n < len(t) and t[n].raw == "(" else None
        if end and is_verb(t[n + 1]) and end > n + 2:
            out += [mark("("), *Mender(t[n + 1:end]).mend(True), mark(")")]
            return end + 1
        n, stop, some = n + 1 if end else n, end if end is not None else len(t), []
        while n < stop and not (end is None and (is_word(t[n], "and") or t[n].raw == ")" or self.begins(t, n))):
            if t[n].raw != "," and t[n].low not in ("or", "and"):
                some.append(t[n])
            n += 1
        if not some:
            raise Wrong("After \"in\" comes a list, like: in (one, two)")
        out += [mark("("), *[w for k in some for w in (mark(","), k)][1:], mark(")")]
        return n + 1 if end is not None else n


def mark(raw):
    return Token("mark" if raw != "*" else "word", raw, raw)


HERE = mark("|")                        # where the name of the table stood


def read(tokens, first):
    """Make sense of a broken question. first: what the strict reader said. Gives a Question, or raises Wrong."""
    tokens = signs(tokens)
    if any(k.raw == ";" for k in tokens[:-1]):
        raise first
    try:
        return query.strict(tokens)                                 # often a sign or a quote was all
    except Wrong:
        pass
    if any(is_word(k, "join") or k.low == "union" for k in tokens):
        raise first
    m = Mender(tokens)
    q = query.strict(m.mend())
    q.left = m.left
    return q


def is_broken_query(tokens):
    """Is this a question for the server, only badly written? For lines that don't start like SQL."""
    from .tables import table_called
    tokens = signs(tokens)
    t = start(tokens)
    if len(t) == 2 and t[0].low == "count":                         # count users
        return bool(table_called(t[1].low))
    if len(t) < 2:
        return False
    if t[0].low == "from" and len(t) > 2:
        return bool(table_called(t[1].low)) and any(is_word(k, "select", "where") for k in t[2:])
    counts = t[0].low in COUNTS
    t = t[1:] if counts else t
    by = next((n for n, k in enumerate(t) if n and k.low == "by"), None)
    if by and t[0].low == "top" and t[1].text.isdigit() and by + 1 < len(t):        # top 5 processes by memory
        table = next((table_called(k.low) for k in t[2:by] if table_called(k.low)), None)
        return bool(table and table.column(t[by + 1].low))
    where = next((n for n, k in enumerate(t) if is_word(k, "where") or k.low == "were"), None)
    if where is None:                                               # users with admin permission, users whose name is ben
        with_ = next((n for n, k in enumerate(t) if n and k.low in ("with", "whose")), None)
        table = table_called(t[0].low) if with_ == 1 else None
        rest = t[2:] if table else []
        for a, b in (rest[:2], rest[1::-1]) if len(rest) == 2 else ():
            column = table.column(a.low, True)
            if column and b.low in table.meanings.get(column, ()):
                return True
        return len(rest) > 2 and bool(table.column(rest[0].low, True)) and bool(operator_at(rest, 1)[0])
    upto = where if where is not None else len(t)
    table = next((table_called(k.low) for k in t[:min(upto, 8)] if table_called(k.low)), None)
    if not table:
        return False
    if where is None:                                               # users permission = admin
        return table_called(t[0].low) is table and len(t) > 3 and any(k.kind == "op" and table.column(t[n - 1].low, True) for n, k in enumerate(t) if n > 1)
    if any(not (table_called(k.low) or table.column(k.low) or k.raw in (",", "(", ")", "*") or k.low in LIGHT + ("from", "in", "and", "of", "under", "top", "first", "all", "by", "order", "sort") or k.low.isdigit() or is_place(k.low)) for k in t[:where]):
        return False
    if len(t) > where + 3 and t[where + 1].raw == "(" and is_verb(t[where + 2]):     # services where (select status from service ...)
        return any(table.column(k.low, True) for k in t[where + 3:])
    rest = [k for k in t[where + 1:] if k.low not in LIGHT + ("not", "select", "where") and k.raw != "("]
    if rest and table_called(rest[0].low) is table and len(rest) > 1 and not operator_at(rest, 1)[0]:
        rest = rest[1:]
    if not rest:
        return False
    column = table.column(rest[0].low, len(rest[0].low) < 4)
    if column and len(rest) > 1:
        return bool(operator_at(rest, 1)[0]) or rest[1].kind == "text" or rest[1].text[:1].isdigit() or is_word(rest[1], "and", "or") or rest[1].low in table.known or rest[1].low in table.said_values()
    return bool(column) or rest[0].low in table.known or any(k.kind == "op" for k in rest[1:3])
