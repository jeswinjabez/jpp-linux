"""The Browser in Apps and websites: every website, inside this window.

Debian's own Chromium opens the page (chrome.py), and this file draws it in the look of j++: links orange, headings white, and
what somebody types always dark on light. Pictures are made of dots. A click goes to the page at exactly that place.
"""
import os
import re
import shutil
import subprocess
import time
import unicodedata
import urllib.parse

from . import chrome, daytime, theme
from .steps import action, need
from .theme import S
from .ui import Here, shorten

ENDS = set("com org net io dev app info eu de fr uk nl be ch at it es pt pl in us ca au nz jp cn kr br mx co me tv biz gov edu ai cloud online site shop store blog tech xyz se no dk fi ie cz ru tr za sg hk id my th ph ae sa il gr hu ro ua ac ad ag al ar bg by cl co cr cy do ec ee eg fm ge gg gl gt hr im ir is je ke kz la lb li lk lt lu lv ly ma mc mn mt mu my na ng "
           "om pa pe pk pm pr pt qa sc si sk sm sr st su tf tl tn to tt uy uz ve vg vn ws ye za "
           "academy agency art bar bike blue build cafe camp care chat city click clinic club codes community company design digital directory earth education email energy events express family farm fashion finance fit foundation fun games "
           "global group guide guru health help hosting house how institute land life link live love ltd management market marketing media moe name network news ninja page partners photo photos pics place plus press pro red rocks school "
           "science services social software solutions space studio support systems team technology tips today tools top tours town training travel university video watch website wiki win wine work works world wtf zone mobi aero asia cat coop int "
           "jobs mil museum post tel travel bank icu vip dad day foo nexus new google".split())
ADDRESS = re.compile(r"(?i)(?:https?://)?(?:[\w-]+(?:\.[\w-]+)*|\d+(?:\.\d+){3}|\[[0-9a-f:]+\])(?::\d+)?(?:[/?#]\S*)?")
START = "https://lite.duckduckgo.com/lite/"                 # a search page that is small, quick, and made for windows like this one
SEARCH = START + "?q="
TITLE = "Browser"
CELL, LINE = chrome.CELL, chrome.LINE
QUICK = 2.5                     # so many seconds after the last key, the page is looked at often

WHY = {"ERR_NAME_NOT_RESOLVED": "There is no website with this name. Is it spelled right?", "ERR_INTERNET_DISCONNECTED": "This server has no internet right now. To check, type: check my network", "ERR_NETWORK_CHANGED": "The network changed. Open it again.",
       "ERR_CONNECTION_REFUSED": "The server is there, but no website runs on it at this address.", "ERR_CONNECTION_TIMED_OUT": "The website doesn't answer.", "ERR_TIMED_OUT": "The website doesn't answer.", "ERR_CONNECTION_RESET": "The website ended the connection.",
       "ERR_CONNECTION_CLOSED": "The website ended the connection.", "ERR_ADDRESS_UNREACHABLE": "This address can't be reached from here.", "ERR_EMPTY_RESPONSE": "The website answered with nothing.", "ERR_TOO_MANY_REDIRECTS": "The website sends this page round in a circle.",
       "ERR_SSL_PROTOCOL_ERROR": "This website has no working encryption (https).", "ERR_TUNNEL_CONNECTION_FAILED": "The proxy of this network doesn't let this website through.", "ERR_PROXY_CONNECTION_FAILED": "The proxy of this network doesn't answer.",
       "ERR_BLOCKED_BY_RESPONSE": "The website doesn't want to be shown like this.", "ERR_UNSAFE_PORT": "Browsers never open this port.", "ERR_INVALID_URL": "That isn't a web address.", "ERR_HTTP_RESPONSE_CODE_FAILURE": "The website answered with an error and no page."}


def is_address(text):
    """Something that was typed where a sentence can stand: is it surely a web address? A file like notes.txt isn't."""
    if re.fullmatch(r"(?i)(https?://|www\.)[^\s/]+\.?\S*", text):
        return True
    m = re.fullmatch(r"(?i)((?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+)([a-z]{2,})(?::\d+)?(?:/\S*)?", text)
    return bool(m) and m.group(2).lower() in ENDS and not os.path.exists(text)


def whole(text):
    """A web address with https in front, and http for what is here or in the own network."""
    if re.match(r"(?i)https?://", text):
        return text
    host = re.split(r"[:/?#]", text, maxsplit=1)[0]
    near = "." not in host or re.fullmatch(r"(127|10|192\.168|172\.(1[6-9]|2\d|3[01]))\.[\d.]+", host)
    return ("http://" if near else "https://") + text


def meant(text):
    """What was typed in the browser: an address, or words to search for."""
    text = text.strip()
    if ADDRESS.fullmatch(text) and (re.match(r"(?i)https?://", text) or re.search(r"[.:]", re.split(r"[/?#]", text)[0]) and not text.endswith(".") or re.fullmatch(r"(?i)localhost(/\S*)?", text)):
        return whole(text)
    return SEARCH + urllib.parse.quote_plus(text)


def spread(ch):
    """How many places a letter takes on the screen."""
    return 0 if unicodedata.combining(ch) or ch in "\u200b\u200c\u200d\ufe0e\ufe0f\u2060\ufeff" else 2 if unicodedata.east_asian_width(ch) in "WF" else 1


def drawable(text):
    """Without what a terminal can't show: letters that only the website's own font has, and signs for the direction."""
    return "".join(ch for ch in text if (ch.isprintable() or ch == " ") and not 0xE000 <= ord(ch) <= 0xF8FF and not ord(ch) >= 0xF0000 and ch not in "\u00ad")


class Sheet:
    """What the page looks like, letter by letter. cells: {(row, column): (letter, colour)}"""

    def __init__(self, ui, cols, rows):
        self.ui, self.cols, self.rows, self.cells, self.cursor = ui, cols, rows, {}, None
        self.places = {}                                    # {(row, column): (x, y)} where a click has to go in the page
        self.at = ui.at

    def put(self, row, col, text, tone, place=None, over=True, most=None):
        """Letters in a row. place: (x, y) of the first one in the page. over: also where something stands already. Gives the column after it."""
        end = self.cols if most is None else min(self.cols, col + most)
        if not 0 <= row < self.rows:
            return col
        first = col
        taken = set() if over else {c for r, c in self.cells if r == row}
        for ch in drawable(text):
            wide = spread(ch)
            if not wide:
                if (row, col - 1) in self.cells:
                    self.cells[row, col - 1] = self.cells[row, col - 1][0] + ch, tone
                continue
            if col + wide > end or not taken.isdisjoint(range(col - 1, col + wide + 1)):
                break
            if col >= 0:
                self.cells[row, col] = ch, tone
                if wide == 2:
                    self.cells[row, col + 1] = "", tone
                if place:
                    self.places[row, col] = place[0] + (col - first) * CELL + 4, place[1]
            col += wide
        return col

    def rows_of(self):
        """The rows that the frame draws: [(text, colour)]"""
        empty, out = self.at("text"), []
        for r in range(self.rows):
            row, text, was = [], "", None
            for c in range(self.cols):
                ch, tone = self.cells.get((r, c), (" ", empty))
                if tone != was and text:
                    row.append((text, was))
                    text = ""
                text, was = text + ch, tone
            out.append(row + [(text, was)])
        return out


def near(rgb):
    """The number of the closest one of the 216 colours that every terminal with 256 colours has."""
    r, g, b = (0 if v < 48 else 1 if v < 115 else int(v - 35) // 40 for v in rgb)
    return 16 + 36 * r + 6 * g + b


# In which order the eight dots of a letter light up when a picture gets brighter, so that grey looks like grey.
ORDER = ((0.06, 0.56, 0.19, 0.69), (0.81, 0.31, 0.94, 0.44))
DOT = {(0, 0): 1, (0, 1): 2, (0, 2): 4, (1, 0): 8, (1, 1): 16, (1, 2): 32, (0, 3): 64, (1, 3): 128}


def paint(sheet, photo, boxes, finer):
    """Draw the pictures of the page. photo: rows of (red, green, blue). finer: with the small dots, 2 x 4 in each letter, else one colour for each letter."""
    colours = sheet.ui.colours
    if colours.depth != 256 or not photo:
        return
    pairs = {}

    def light(p):
        return (p[0] * 3 + p[1] * 6 + p[2]) / 2550
    for x, y, w, h, _ in boxes:
        left, top = round(x / CELL), int(y // LINE)
        right, under = min(sheet.cols, max(left + 1, round((x + w) / CELL))), min(sheet.rows, max(top + 1, round((y + h) / LINE)))
        if right - left < 2 or not finer and (right - left) * (under - top) < 4:
            continue
        wide, high = (2, 4) if finer else (1, 1)
        corners = [photo[min(len(photo) - 1, r * high + (high - 1) * (r > top))][min(len(photo[0]) - 1, c * wide + (wide - 1) * (c > left))] for r in (top, under - 1) for c in (left, right - 1)]
        even = all(max(abs(a - b) for a, b in zip(c, corners[0])) < 24 for c in corners)
        paper = corners[0] if all(light(c) > 0.85 for c in corners) else None        # a drawing on white paper: only the drawing counts
        night = corners[0] if even and light(corners[0]) < 0.3 else None             # the same on a dark ground, which would be a pattern of single dots
        for r in range(max(0, top), under):
            for c in range(max(0, left), right):
                if (r, c) in sheet.cells:
                    continue
                bits, on = 0, []
                for dx in range(wide):
                    for dy in range(high):
                        if r * high + dy >= len(photo) or c * wide + dx >= len(photo[0]):
                            continue
                        p = photo[r * high + dy][c * wide + dx]
                        if paper:
                            strong = 1.0 if max(abs(a - b) for a, b in zip(p, paper)) > 60 else 0.0
                            p = tuple(max(v, 90) for v in p) if max(p) < 120 else p       # black ink would be lost on a black screen
                        else:
                            strong = 0.0 if night and max(abs(a - b) for a, b in zip(p, night)) < 24 else light(p) * 1.15 + 0.03
                        if strong > (ORDER[dx][dy] if finer else 0.02):
                            bits |= DOT[dx, dy]
                            on.append(p)
                if not on:
                    continue
                rgb = [sum(p[i] for p in on) / len(on) for i in range(3)]
                if finer:
                    lift = 1 if max(rgb) > 150 else 150 / max(1, max(rgb))              # the dots say how bright it is, so the colour can be clear
                    rgb = [min(255, v * lift) for v in rgb]
                number = near(rgb)
                if number not in pairs:
                    pairs[number] = colours.free(number, 16) if finer else colours.free(16, number)
                sheet.cells[r, c] = (chr(0x2800 + bits) if finer else " "), pairs[number]


def rows_for(look):
    """{height in the page: row on the screen}. A word, a field and a button next to each other are rarely on exactly the same height, and
    still belong in one row. So what stands a little lower goes up to its neighbour, but only when its place there is free."""
    spans = {}
    for x, y, w in [i[:3] for i in look["words"] + look["labels"]] + [(f["x"], f["y"] + f["h"] / 2, f["w"]) for f in look["fields"] if f["h"] < 3 * LINE and f["type"] != "free"]:
        spans.setdefault(round(y), []).append((round(x / CELL) - 1, round((x + w) / CELL) + 1))
    found, full = {}, {}
    for y in sorted(spans):
        row = y // LINE
        beside = any(found.get(n) == row - 1 for n in range(y - 7, y))
        if beside and not any(a < d and c < b for a, b in spans[y] for c, d in full.get(row - 1, ())):
            row -= 1
        found[y] = row
        full.setdefault(row, []).extend(spans[y])
    return found


def draw(ui, look, photo, cols, rows):
    """The whole page as a Sheet."""
    sheet, at = Sheet(ui, cols, rows), ui.at
    tones = {"t": at("text"), "l": at("orange"), "h": at("white", bold=True), "s": at("white", bold=True), "m": at("dark", "yellow"), "b": at("text", "chip", True),
             "L": at("dark", "orange", True), "B": at("dark", "orange", True)}

    heights = rows_for(look)

    def row_of(y):
        row = next((heights[n] for n in (round(y), round(y) - 1, round(y) + 1) if n in heights), int(y // LINE))
        return min(rows - 1, max(0, row))
    for x, y, w in look["rules"]:
        for c in range(max(0, round(x / CELL)), min(cols, round((x + w) / CELL))):
            sheet.cells[row_of(y), c] = S["h"], at("line")
    last = {}                                               # {row: the column after the last word}, so that two words never stand on each other
    for x, y, w, text, kind in sorted(look["words"], key=lambda i: (row_of(i[1]), i[0])):
        r, c = row_of(y), round(x / CELL)
        if r in last and c < last[r] <= c + 6:
            c = last[r]
        last[r] = sheet.put(r, c, text, tones.get(kind, tones["t"]), (x, y))
        if kind in "bB":                                    # a button is a bit wider than its words
            for side in (c - 1, last[r]):
                if 0 <= side < cols and (r, side) not in sheet.cells:
                    sheet.cells[r, side] = " ", tones[kind]
                    sheet.places[r, side] = x + 4, y
    for f in look["fields"]:
        field(sheet, f, row_of)
    signs = [[row_of(y), round(x / CELL), *rest, x, y] for x, y, *rest in look["labels"]]
    for i, (r, c, w, text, kind, sign, x, y) in enumerate(signs := sorted(signs, key=lambda i: (i[0], -i[1]))):         # from the right: who has too little room begins further left
        if sign:
            sheet.put(r, c, text if theme.UTF8 else "*", at("orange"), over=False)
            continue
        most, end = max(20, round(w / CELL)), round((x + w) / CELL)          # a button with only a picture: what it is for, in words
        first = c
        while c < cols and (r, c) in sheet.cells and c < end:
            c += 1
        if (r, c) in sheet.cells:                           # its own place is taken, perhaps by the name of the next one: then on the left of that
            c = next((n for n in range(first - 1, max(-1, first - 12), -1) if (r, n) not in sheet.cells), c)
        room = next((n for n in range(min(most + 1, cols - c)) if (r, c + n) in sheet.cells), min(most + 1, cols - c)) - 1
        gap = c
        while gap > 0 and (r, gap - 1) not in sheet.cells:
            gap -= 1
        others = sum(len(o[3]) + 1 for o in signs[i + 1:] if o[0] == r and gap <= o[1] < c)      # the ones on its left need their room too
        move = max(0, min(min(len(text), most) - room, len(text), c - max(1, gap + (gap > 0)) - others))
        c, room = c - move, room + move
        if room >= min(3, len(text)):
            for n in range(c, sheet.put(r, c, shorten(text, room), tones[kind], over=False)):
                sheet.places[r, n] = x + w / 2, y           # the words can be wider than the picture: each letter is the button
    for box in look["pictures"]:
        if box[4] and (not photo or ui.colours.depth != 256):
            sheet.put(row_of(box[1] + box[3] / 2), round(box[0] / CELL), f"[{box[4]}]", at("faint"), (box[0], box[1] + box[3] / 2), over=False, most=max(4, round(box[2] / CELL)))
    if photo and look["pictures"]:
        paint(sheet, photo, look["pictures"], theme.fine_dots())
    return sheet


def field(sheet, f, row_of):
    """Something to fill in. Always dark letters on a light ground, whatever colours the website wants."""
    at, kind, on, cols = sheet.at, f["type"], f["on"], sheet.cols
    if kind == "free":
        if f.get("cursor"):
            sheet.cursor = row_of(f["cursor"][1]), min(cols - 1, max(0, round(f["cursor"][0] / CELL)))
        return
    left, mid = max(0, round(f["x"] / CELL)), row_of(f["y"] + f["h"] / 2)
    wide = max(1, min(cols, round((f["x"] + f["w"]) / CELL)) - left)
    place = f["x"], f["y"] + f["h"] / 2
    if kind in ("checkbox", "radio"):
        sign = ("[x]" if f["checked"] else "[ ]") if kind == "checkbox" else "(*)" if f["checked"] else "( )"
        for n, ch in enumerate(sign):
            if left + n < cols and (mid, left + n) not in sheet.cells:
                sheet.cells[mid, left + n] = ch, at("dark", "orange", True) if on else at("white", bold=True)
                sheet.places[mid, left + n] = f["x"] + f["w"] / 2, place[1]
        return
    if kind in ("submit", "button", "reset", "image", "file", "color", "range"):
        says = f["value"] or f["hint"] or {"file": "Choose a file", "submit": "Send", "reset": "Empty it", "color": "Choose a colour"}.get(kind, "")
        says = f" {says} "
        sheet.put(mid, left, says.center(max(wide, min(len(says), wide + 2))), at("dark", "orange", True) if on else at("text", "chip", True), place, most=max(wide, len(says) if kind == "file" else wide))
        return
    if kind == "select":
        says = f" {f['value']}"
        tone = at("dark", "orange", True) if on else at("ink", "paper")
        sheet.put(mid, left, shorten(says, max(1, wide - 2)).ljust(max(1, wide - 2)) + S["below"][:1] + " ", tone, place, most=wide)
        return
    ground, text = at("ink", "paper") if not f["off"] else at("soft", "chip"), f["value"]
    pad = max(0, min(2, round(f["left"] / CELL)))
    room = max(1, wide - 2 * pad)
    if kind == "textarea":
        first, last = row_of(f["y"] + 2), row_of(f["y"] + f["h"] - 3)
        lines, n, at_row, at_col = [], 0, 0, 0
        for part in text.split("\n"):
            pieces = [part[i:i + room] for i in range(0, len(part), room)] or [""]
            for i, piece in enumerate(pieces):
                if n + i * room <= f["at"] <= n + i * room + len(piece):
                    at_row, at_col = len(lines), f["at"] - n - i * room
                lines.append(piece)
            n += len(part) + 1
        top = max(0, at_row - (last - first)) if on else 0
        for r in range(first, last + 1):
            sheet.put(r, left, (" " * pad + (lines[top + r - first] if top + r - first < len(lines) else "")).ljust(wide), ground, (f["x"], r * LINE + 8), most=wide)
        if on:
            sheet.cursor = first + at_row - top, min(cols - 1, left + pad + at_col)
    else:
        start = max(0, min(f["at"], len(text)) - room + 1) if on else 0
        says = text[start:start + room]
        sheet.put(mid, left, (" " * pad + says).ljust(wide), ground, place, most=wide)
        if not text and f["hint"]:
            sheet.put(mid, left + pad, shorten(f["hint"], room), at("ink_soft", "paper"), (place[0] + pad * CELL, place[1]), most=room)
        if on:
            sheet.cursor = mid, min(cols - 1, left + pad + min(f["at"], len(text)) - start)
    if on and left:
        sheet.cells[mid, left - 1] = S["sel"][:1], at("orange", bold=True)


class Window:
    """The browser while it is open."""

    def __init__(self, ui, engine):
        self.ui, self.engine, self.pages, self.buf = ui, engine, [], ""
        self.cols, self.rows, self.sheet, self.look, self.body = 0, 0, None, None, []
        self.job, self.about, self.asked_at = None, None, 0                # the question to the page that waits for its answer
        self.touched, self.looked, self.took = time.monotonic(), 0, 0.1
        self.note, self.bad, self.opening, self.asked, self.leave, self.saving = "", False, None, "", False, {}
        self.finding, self.here = False, False                            # here: the keys go into the box at the bottom, and not into the page

    @property
    def page(self):
        return self.pages[-1]

    def start(self, url):
        chrome.introduce(self.engine)
        folder = os.path.join(self.engine.folder or os.path.join(self.engine.home, ".local/share/jpp/browser"), "downloads")
        self.engine._own("mkdir", "-p", folder, uid=self.engine.uid, gid=self.engine.gid)
        self.inbox = folder
        self.engine.ask("Browser.setDownloadBehavior", behavior="allowAndName", downloadPath=folder, eventsEnabled=True)
        first = next(t for t in self.engine.ask("Target.getTargets")[0]["targetInfos"] if t["type"] == "page")
        self.pages.append(chrome.Page(self.engine, first["targetId"]))
        self.engine.ask("Target.setDiscoverTargets", discover=True)
        self.go(url)

    def go(self, url):
        self.say(f"Opening {shorten(re.sub(r'^https?://(www[.])?', '', url), 60)}{S['dots']}")
        self.here = False
        self.asked, self.opening, self.touched = url, self.page.go(url), time.monotonic()
        self.forget()

    def say(self, text="", bad=False):
        self.note, self.bad = text, bad

    # ---------- what happens by itself ----------
    def hear(self):
        """Everything that Chromium told since the last time."""
        said = self.engine
        said.news.clear()
        while said.events:
            e = said.events.popleft()
            name, more = e["method"], e.get("params", {})
            if name == "Target.targetCreated":
                t = more["targetInfo"]
                if t["type"] == "page" and not any(p.target == t["targetId"] for p in self.pages):
                    if t.get("openerId") and time.monotonic() - self.touched < 5:       # a link that opens in a new window. Back closes that again
                        new = chrome.Page(said, t["targetId"])
                        self.pages.append(new)
                        self.forget()
                    else:                                   # an advertisement that nobody asked for
                        said.send("Target.closeTarget", targetId=t["targetId"])
            elif name == "Target.targetDestroyed":
                gone = [p for p in self.pages if p.target == more["targetId"]]
                if gone and len(self.pages) > 1:
                    self.pages.remove(gone[0])
                    self.page.size = None
                    self.forget()
            elif name == "Browser.downloadWillBegin":
                self.saving[more["guid"]] = os.path.basename(more.get("suggestedFilename") or "") or "download"
                self.say(f"Downloading {self.saving[more['guid']]}{S['dots']}")
            elif name == "Browser.downloadProgress":
                self.saved(more)
            elif name == "Page.fileChooserOpened":
                self.choose_file(e.get("sessionId"), more)
            else:
                for p in self.pages:
                    if p.hear(e):
                        break
                if name == "Page.frameNavigated" and e.get("sessionId") == self.page.session and not more["frame"].get("parentId"):
                    self.job = None                         # it asked the page before, and that one never answers
                    bad = more["frame"].get("unreachableUrl")
                    if bad and self.opening is None:        # a link that leads nowhere: ask again, to hear why
                        self.go(bad)
                    elif not bad and self.opening is None and not self.bad:
                        self.say()
        if self.opening is not None:
            answer = said.take(self.opening)
            if answer:
                self.opening = None
                self.opened((answer.get("result") or {}).get("errorText", "") or (answer.get("error") or {}).get("message", ""))

    def opened(self, error):
        if not error or "ERR_ABORTED" in error:             # aborted: it became a download
            if not self.bad and self.note.startswith("Opening"):
                self.say()
            return
        code = error.replace("net::", "")
        if self.asked.startswith("https://") and code in ("ERR_CONNECTION_REFUSED", "ERR_SSL_PROTOCOL_ERROR", "ERR_CONNECTION_RESET") and self.typed_plain:
            self.typed_plain = False
            self.go("http://" + self.asked[8:])
        elif code.startswith("ERR_CERT"):
            self.ui.msg, self.ui.details = "", None
            host = urllib.parse.urlsplit(self.asked).netloc
            if self.ui.sure(f"Open {host} without a right certificate?", ["The website can't prove that it is the one it says it is." + {"ERR_CERT_DATE_INVALID": " Its certificate is too old, or the clock of this server is wrong.", "ERR_CERT_AUTHORITY_INVALID": " It made its certificate itself. That is usual for a router, or for your own server."}.get(code, ""),
                                                                                    "On a website that you don't know, don't type a password."], 1, yes="Open it"):
                self.engine.ask("Security.setIgnoreCertificateErrors", self.page.session, ignore=True)
                self.go(self.asked)
            else:
                self.say(f"{host} was not opened.")
                self.ui.msg = ""
        else:
            self.say(WHY.get(code, f"It didn't open: {code.removeprefix('ERR_').replace('_', ' ').lower()}"), True)

    typed_plain = False

    def saved(self, more):
        """A download: put it into the folder Downloads when it is there."""
        name = self.saving.get(more["guid"])
        if not name:
            return
        if more["state"] == "inProgress":
            whole_, got = more.get("totalBytes") or 0, more.get("receivedBytes") or 0
            self.say(f"Downloading {name}: " + (f"{100 * got / whole_:.0f}%" if whole_ else f"{got / 1e6:.1f} MB"))
            return
        self.saving.pop(more["guid"])
        if more["state"] != "completed":
            self.say(f"The download of {name} stopped.", True)
            return
        try:
            where = self.keep_file(os.path.join(self.inbox, more["guid"]), name)
            self.say(f"Saved: {where}")
        except OSError as e:
            self.say(f"{name} couldn't be saved: {e.strerror or e}", True)

    def keep_file(self, path, name):
        from . import mine
        folder = os.path.join(mine.HOME, "Downloads")
        name = re.sub(r"[/\0]", "_", name).lstrip(".") or "download"
        base, end = os.path.splitext(name)
        as_them = os.geteuid() != mine.UID
        if as_them:
            subprocess.run(["mkdir", "-p", folder], user=mine.UID, group=mine.GID, extra_groups=[], check=False, cwd="/")
        else:
            os.makedirs(folder, exist_ok=True)
        to, n = os.path.join(folder, name), 2
        while os.path.lexists(to):
            to, n = os.path.join(folder, f"{base} ({n}){end}"), n + 1
        if as_them:                                         # opened with sudo: the file is theirs, and is moved with their rights
            code = subprocess.run(["mv", "-n", path, to], user=mine.UID, group=mine.GID, extra_groups=[], cwd="/").returncode
            if code:
                raise OSError(code, f"no room, or no right to write in {folder}")
        else:
            shutil.move(path, to)
            if os.geteuid() == 0:
                os.chown(to, 0, 0)
            os.chmod(to, 0o644)
        return to.replace(mine.HOME, "~", 1)

    def choose_file(self, session, more):
        """The page wants a file."""
        from . import files, mine
        was = os.getcwd()
        try:
            os.chdir(mine.HOME)
            path = files.pick(self.ui, "file")
        finally:
            os.chdir(was)
            self.cols = 0                                   # everything is drawn again
        if not path:
            return
        if self.engine.folder:                              # Chromium isn't root, so it gets a copy
            copy = os.path.join(self.engine.folder, os.path.basename(path))
            shutil.copyfile(path, copy)
            os.chown(copy, self.engine.uid, self.engine.gid)
            path = copy
        self.engine.ask("DOM.setFileInputFiles", session, files=[path], backendNodeId=more["backendNodeId"])
        self.page.stale = True

    def dialog(self, talk):
        """A page opened a small window of its own: it says something, or asks yes or no."""
        ui, said, lines = self.ui, talk.said, []
        session, kind = talk.session, said["type"]
        host = urllib.parse.urlsplit(said.get("url", "")).netloc or "This page"
        for ln in said.get("message", "").split("\n"):
            lines += ui.wrap(ln, 60) or [""]
        yes, word = True, ""
        if kind == "prompt":
            word = ui.ask(f"{host}: {' '.join(lines)}", default=said.get("defaultPrompt") or None)
            yes = word is not None
        elif kind != "beforeunload":
            choices = ["OK"] if kind == "alert" else ["Yes", "No"]
            H, W = ui.scr.getmaxyx()
            while True:
                i = ui.popup(max(1, H // 3), max(1, W // 2 - 32), f"{host} says", [(ln, "") for ln in lines] + [("", "")] * bool(lines) + [(c, "") for c in choices], start=len(lines) + bool(lines))
                if i is None or kind == "alert" or i >= len(lines) + bool(lines):
                    break
            yes = kind == "alert" or i is not None and i == len(lines) + bool(lines)
        self.engine.hush()
        self.engine.send("Page.handleJavaScriptDialog", session, accept=yes, **({"promptText": word} if word else {}))
        self.page.stale = True

    # ---------- the picture of the page ----------
    def refresh(self, cols, rows):
        """Look at the page again when something happened, without waiting for it. What is slow isn't done more often than the computer can do it."""
        now = time.monotonic()
        if self.job and not self.job.go_on():
            if now - self.asked_at > 4 and not self.bad:
                self.say("The page is busy. Back and Close always work.")
            return
        if self.job:
            found, self.job = self.job.result, None
            self.took, self.looked = min(3, now - self.asked_at), now
            if found and self.about == (self.page, cols, rows):
                if self.note.startswith("The page is busy"):
                    self.say()
                self.look, photo = found
                if self.look["url"].startswith("chrome-error:"):    # Chromium's own page about a website that didn't open, with words like ERR_...: the line on top says it already
                    self.look.update(words=[], rules=[], labels=[], fields=[], pictures=[])
                    photo = []
                self.sheet = draw(self.ui, self.look, photo, cols, rows)
                self.body = self.sheet.rows_of()
        busy = now - self.touched < QUICK or self.page.loading
        if (self.cols, self.rows, self.about) != (cols, rows, (self.page, cols, rows)) or not self.look or self.page.stale and now - self.looked > (0.5 if busy else 5) * self.took or busy and now - self.looked > 0.5:
            self.cols, self.rows, self.about, self.asked_at = cols, rows, (self.page, cols, rows), now
            self.job = chrome.Job(self.engine, self.page.looking(cols, rows, 0 if self.ui.colours.depth != 256 else 2 if theme.fine_dots() else 1))

    def forget(self):
        """Another page comes: what is on the screen counts no more."""
        self.look, self.job = None, None

    def field(self):
        """The field of the page that somebody types in, or None."""
        return next((f for f in (self.look or {}).get("fields", []) if f["on"] and f["type"] not in ("submit", "button", "reset", "image", "file", "checkbox", "radio", "color", "range", "select")), None)

    def in_page(self):
        """Do the keys go into a field of the page?"""
        return bool(self.field()) and not (self.here or self.finding or self.buf)

    def draw(self):
        ui, look = self.ui, self.look or {}
        url = look.get("url", self.asked)
        url = self.asked if url.startswith("chrome-error:") else url
        title = look.get("title") or re.sub(r"^https?://(www\.)?", "", url)
        status = [(self.note, "bad" if self.bad else "plain")] if self.note else [(title + (S["dots"] if self.page.loading else ""), "plain")]
        tools = [(f"{S['back']} Back", "go-back", True), ("Forward", "go-forward", False), ("Reload", "go-again", False), ("Start page", "go-start", False), ("Close", "close", True)]
        into = self.in_page()
        keys = [("Enter", "go" if self.buf else "open"), ("PgUp PgDn", "scroll"), ("Tab", "next link or field", "tab"), ("^L", "address", "address"), ("^F", "find"), ("Esc", "close the browser", "close")]

        def body(w, view):
            self.refresh(w, view)
            return self.body, None
        cursor = (lambda: self.sheet and self.sheet.cursor) if into else None
        hint = "You are typing in the page. To open another address, click here" if into else "An address, or words to search for"
        _, top, _ = ui.frame(ui._crumbs(TITLE), body, url, status, prompt="Find in this page" if self.finding else "", buf=self.buf, keys=keys, tools=tools, hint=hint, cursor=cursor, right=self.how_far(look))
        ui.backdrop = ui._crumbs(TITLE), list(self.body), status, None, {"lead": url, "keys": keys, "tools": tools}
        return top

    def how_far(self, look):
        high, room = look.get("high", 0), self.rows * LINE
        if not room or high <= room + LINE:
            return [""]
        return [f"{min(100, round(100 * (look['at'] + room) / high))}% of the page", ""]

    # ---------- one round after the other ----------
    def run(self):
        ui = self.ui
        was, drawn, top = (ui.backdrop, ui.tick), None, 0
        try:
            while not self.leave:
                try:
                    self.hear()
                    if self.leave:
                        break
                    if self.engine._talk:
                        raise chrome.Talk(*self.engine._talk)
                    if self.engine.gone:
                        raise chrome.Gone(self.engine.last_words())
                    busy = self.page.loading or self.page.stale or self.opening is not None or time.monotonic() - self.touched < QUICK
                    ui.tick = 25 if self.job else 100 if busy else 500
                    ui.scr.timeout(ui.tick)
                    if self.cols:
                        self.refresh(self.cols, self.rows)
                    now = self.note, self.page.loading, id(self.sheet), daytime.text(), ui.msg
                    if now != drawn:                        # nothing is sent to the terminal while nothing changes
                        top, drawn = self.draw(), now
                    key = ui.getkey()
                    drawn = drawn if key is None else None
                    k, y, what = ui._mouse_key(key)
                    if k in (None, "", "resize"):
                        continue
                    self.touched = time.monotonic()
                    if (self.mouse(y - top, ui.pointer[1] - ui.left, what) if k == "mouse" else self.press(k)):
                        return
                    if ui.pending:
                        return
                except chrome.Talk as talk:
                    self.dialog(talk)
                except TimeoutError:
                    self.say("The page is busy. Back and Close always work.")
        finally:
            ui.backdrop, ui.tick = was
            ui.scr.timeout(ui.tick)

    def back(self):
        """The page before. On the first one the browser closes, and j++ is there again where it was."""
        if self.page.steps(-1):
            self.say()
            return False
        if len(self.pages) > 1:
            self.pages.pop().close()
            self.page.size = None
            self.forget()
            return False
        return True

    def press(self, k):
        """One key. True: close."""
        ui, page = self.ui, self.page
        if k in ("esc", "^c") and (self.buf or self.finding or self.here and self.field()) and not ui.on_back:
            self.buf, self.finding, self.here = "", False, False
        elif k in ("esc", "^c", "close", "place"):
            return True
        elif k == "go-back":
            return self.back()
        elif k == "go-forward":
            if not page.steps(1):
                self.say("There is no page after this one.")
        elif k == "go-again":
            self.say()
            page.reload()
        elif k == "go-start":
            self.buf = ""
            self.go(START)
        elif k == "enter" and self.buf.strip():
            text, self.buf = self.buf, ""
            if self.finding:
                self.find(text)
            elif re.fullmatch(r"(?i)close|exit|quit|back", text.strip()):
                return True if text.strip().lower() != "back" else self.back()
            else:
                url = meant(text)
                self.typed_plain = url.startswith("https://") and not re.match(r"(?i)https?://", text.strip())
                self.go(url)
        elif k == "^f":
            self.finding, self.here, self.buf = True, True, ""
        elif k in ("^l", "address"):
            self.finding, self.here, self.buf = False, True, ""
        elif k in ("pgup", "pgdn", "up", "down") and not (self.in_page() and self.field()["type"] in ("textarea", "free")):
            self.scroll({"pgup": -max(1, self.rows - 2), "pgdn": max(1, self.rows - 2), "up": -3, "down": 3}[k])
        elif k in ("home", "end") and not self.in_page() and not self.buf:
            self.scroll(-10 ** 5 if k == "home" else 10 ** 5)
        elif k == "pasted":
            text = ui.pasted.replace("\r\n", "\n").replace("\r", "\n")
            if self.in_page():
                page.text(text)
            else:
                self.buf += " ".join(text.split())
        elif self.buf or not self.in_page() and k != " " and (len(k) == 1 or k in ("backspace", "left", "right", "delete")):
            self.buf = ui.after_key(k, self.buf)
        elif len(k) == 1:
            page.text(k) if self.in_page() else self.scroll(self.rows - 2)
        elif k in page.KEYS:
            page.key(k)
        return False

    def scroll(self, lines):
        row = self.rows // 2
        self.page.wheel(self.cols * CELL // 2, row * LINE, lines * LINE)

    def find(self, text):
        import json
        found = self.page.run(self.page.session, self.page.target, f"(()=>{{const f=window.find({json.dumps(text)},false,false,true);const q=getSelection();if(f&&q.rangeCount){{const e=q.getRangeAt(0).startContainer.parentElement;e&&e.scrollIntoView({{block:'center'}})}}return f}})()")
        self.page.stale = True
        self.say(f'"{text}" is here. Enter the same word again for the next place.' if found else f'"{text}" isn\'t on this page.', not found)
        self.finding, self.here, self.buf = bool(found), bool(found), text if found else ""

    # ---------- the mouse ----------
    def mouse(self, row, col, what):
        if what in ("up", "down"):
            self.page.wheel(min(self.cols - 1, max(0, col)) * CELL + 4, min(self.rows - 1, max(0, row)) * LINE + 8, (3 if what == "down" else -3) * LINE)
            return False
        if not (0 <= row < self.rows and 0 <= col < self.cols):
            if row >= self.rows or row < -3:                # the box at the bottom, or the address at the top
                self.here, self.finding, self.buf = True, False, self.buf if row >= self.rows else ""
            return False
        x, y = self.place(row, col)
        if what == "right":
            return self.menu(x, y)
        self.buf, self.finding, self.here = "", False, False
        box = next((f for f in (self.look or {}).get("fields", []) if f["type"] == "select" and f["x"] <= x <= f["x"] + f["w"] and f["y"] <= y <= f["y"] + f["h"] and not f["off"]), None)
        if box:
            self.select(box)
        else:
            self.say()
            self.page.click(x, y, 2 if what == "double" else 1)
        return False

    def place(self, row, col):
        """Where in the page this place on the screen is. A little next to a word counts as the word."""
        if self.sheet:
            for c in (col, col - 1, col + 1):
                if (row, c) in self.sheet.places:
                    return self.sheet.places[row, c]
        return col * CELL + 4, row * LINE + 8

    def select(self, f):
        """A list to choose from. Chromium would open a window of its own for it."""
        session, frame = f["frame"]
        names = self.page.run(session, frame, f"[...jppFields[{f['n']}].options].map(o => [o.label, o.selected, o.disabled])") or []
        i = self.ui.popup(*self.ui.pointer, "Choose", [(name or "-", S["ok"] if on else "") for name, on, _ in names], start=next((n for n, o in enumerate(names) if o[1]), 0)) if names else None
        if i is not None and not names[i][2]:
            self.page.run(session, frame, f"(()=>{{const e=jppFields[{f['n']}];e.focus();e.selectedIndex={i};e.dispatchEvent(new Event('input',{{bubbles:true}}));e.dispatchEvent(new Event('change',{{bubbles:true}}))}})()")
        self.page.stale = True

    def menu(self, x, y):
        """The right mouse button."""
        ui, page = self.ui, self.page
        link = page.run(page.session, page.target, f"(()=>{{const e=document.elementFromPoint({x},{y});const a=e&&e.closest('a[href]');return a?a.href:''}})()") or ""
        entries = [("Open this link", "link"), ("Copy the address of this link", "copy-link")] if link else []
        entries += [("Back", "go-back"), ("Forward", "go-forward"), ("Reload", "go-again"), ("Start page", "go-start"), ("Find in this page", "^f"), ("Copy the address of this page", "copy"), ("Read only the text", "read"), ("Close the browser", "close")]
        i = ui.popup(*ui.pointer, TITLE, [(name, "") for name, _ in entries])
        does = entries[i][1] if i is not None else ""
        if does == "link":
            self.go(link)
        elif does in ("copy", "copy-link"):
            text = link if does == "copy-link" else (self.look or {}).get("url", "")
            ui.hand_out(text)
            self.say(f"Copied: {text}")
        elif does == "read":
            text = page.run(page.session, page.target, "document.body ? document.body.innerText : ''") or ""
            ui.page((self.look or {}).get("title") or TITLE, re.sub(r"\n{3,}", "\n\n", text).strip() or "There is no text on this page.")
            return bool(ui.pending)
        elif does:
            return self.press(does)
        return False


def enough_memory():
    """Chromium needs some room. None when nobody knows."""
    try:
        with open("/proc/meminfo") as f:
            said = dict(re.findall(r"(?m)^(\w+):\s+(\d+)", f.read()))
        return (int(said["MemAvailable"]) + int(said.get("SwapFree", 0))) // 1024
    except (OSError, KeyError, ValueError):
        return None


@action("browser.open")
def browse(ui, target=None, **said):
    given = (said.get("url") or said.get("domain") or target or "").strip()
    if not chrome.program() and not need(ui, f"{chrome.PROGRAMS[0]} fonts-dejavu-core", "This is Chromium from Debian, made for windows without a desktop. With it every website opens here, also the ones with programs in them, like google.com. "
                                         "It takes about 130 MB to download, and Debian keeps it safe with its updates.", lean=True):
        return
    path, free = chrome.program(), enough_memory()
    if not path:
        ui.say("Chromium isn't there after the installation. To see why, type: what's wrong", bad=True)
        return
    if free is not None and free < 250 and not ui.sure("Open the browser with this little memory?", [f"Only {free} MB of memory is free. The browser needs about 300 MB, and other programs can stop when there is none left."], 1):
        return
    ui.say("Opening the browser" + S["dots"])
    engine = None
    try:
        engine = chrome.Chrome(path, os.environ.get("LANG", "").split(".")[0].replace("_", "-") if os.environ.get("LANG", "").startswith(tuple("abcdefghijklmnopqrstuvwxyz")) else "")
        window = Window(ui, engine)
        window.start(meant(given) if given else START)
        window.typed_plain = bool(given) and not re.match(r"(?i)https?://", given)
        ui.say("")
        window.run()
    except (chrome.Gone, TimeoutError) as e:
        why = str(e)
        if "sandbox" in why.lower():
            if not os.path.exists("/usr/lib/chromium/chrome-sandbox") and need(ui, "chromium-sandbox", "On this server Chromium needs this helper, to lock up every website for itself.", "/usr/lib/chromium/chrome-sandbox", lean=True):
                engine.close()
                engine = None
                return browse(ui, target, **said)
        if "Failed to move to new namespace" in why:
            ui.fail("The browser can't open here", "j++ runs inside a container that doesn't let the browser lock up websites. Without that, a bad website could reach this server, so j++ doesn't open it. "
                                                   "On a normal server, in a virtual machine and in WSL it works.\n\nWith Docker, the container needs these options: --cap-add SYS_ADMIN --security-opt seccomp=unconfined")
            return
        ui.fail("The browser closed by itself", why.strip()[-1500:] or "Chromium gave no reason. Is there enough memory?")
    finally:
        if engine:
            engine.close()
    if isinstance(ui.pending, Here):
        ui.pending = None
