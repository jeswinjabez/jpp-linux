"""The engine of the Browser: Debian's own Chromium, without a window of its own.

Chromium does everything that a website needs: programs in the page, cookies, encryption. j++ gives every letter of the page
the size of one letter of the terminal, asks where the words, the fields and the pictures are, and draws that itself. They talk
over two pipes, so no port is opened. Chromium never runs as root, and its sandbox always stays on.
"""
import base64
import collections
import fcntl
import glob
import hashlib
import json
import os
import pwd
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib

from . import nss

PROGRAMS = ("chromium-headless-shell", "chromium", "google-chrome-stable", "google-chrome")
CELL, LINE = 8, 16                  # one letter of the terminal, in the dots that a website counts in
NOBODY = 65534

# Every letter gets the same size, so the words stand where they stand on the screen of the terminal.
STYLE = """*,*::before,*::after{font-family:"DejaVu Sans Mono","Liberation Mono",monospace!important;font-size:13.2877px!important;
line-height:16px!important;letter-spacing:0!important;word-spacing:0!important;font-stretch:normal!important;font-variant:normal!important;
animation-duration:0s!important;transition-duration:0s!important;scroll-behavior:auto!important;hyphens:none!important}
sub,sup{vertical-align:baseline!important}
input[type=checkbox],input[type=radio]{width:24px!important;height:16px!important;margin:0 8px 0 0!important}"""

DRESS = "(()=>{const k='jppSheet';if(!globalThis[k]){globalThis[k]=new CSSStyleSheet();globalThis[k].replaceSync(" + json.dumps(STYLE) + ")}" \
        "globalThis.jppDress=r=>{if(r&&r.adoptedStyleSheets&&!r.adoptedStyleSheets.includes(globalThis[k]))r.adoptedStyleSheets=[...r.adoptedStyleSheets,globalThis[k]]};" \
        "globalThis.jppDress(document)})()"

# What a page shows right now: words, fields, pictures, other pages in it. All places in dots, from the corner of the window.
LOOK = r"""(() => {
  if (!globalThis.jppDress) return null;
  jppDress(document);
  const W = innerWidth, H = innerHeight, words = [], fields = [], pictures = [], inner = [], labels = [], rules = [];
  const styles = new Map(), visible = new Map(), els = [], range = document.createRange();
  const style = e => styles.get(e) || (styles.set(e, getComputedStyle(e)), styles.get(e));
  const shown = e => { if (!visible.has(e)) visible.set(e, e.checkVisibility({opacityProperty: true, visibilityProperty: true, contentVisibilityAuto: true})); return visible.get(e); };
  const up = e => e.parentNode || e.host;
  const within = (e, t) => { for (let p = e; p; p = up(p)) if (p === t) return true; return false; };
  const solid = e => { if (/^(IMG|VIDEO|CANVAS|IFRAME|OBJECT|EMBED|INPUT|TEXTAREA|SELECT)$/.test(e.tagName)) return true;
    const s = style(e); if (s.backgroundImage !== 'none') return true;
    const c = s.backgroundColor.match(/[\d.]+/g) || []; return c.length < 4 ? c.length === 3 : +c[3] > 0.5; };
  const onTop = (e, x, y) => {
    if (x < 0 || y < 0 || x >= W || y >= H) return false;
    let t = document.elementFromPoint(x, y);
    for (let n = 0; t && t.shadowRoot && n < 20; n++) { const u = t.shadowRoot.elementFromPoint(x, y); if (!u || u === t) break; t = u; }
    if (!t) return false;
    if (t === e || within(t, e)) return true;
    if (style(e).pointerEvents === 'none') return true;
    for (const u of (e.getRootNode().elementsFromPoint || document.elementsFromPoint).call(e.getRootNode().elementsFromPoint ? e.getRootNode() : document, x, y)) {
      if (u === e || within(u, e)) return true;
      if (within(e, u)) return false;
      if (solid(u)) return false;
    }
    return false;
  };
  const active = (() => { let a = document.activeElement; while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement; return document.hasFocus() ? a : null; })();
  const LINK = 'a[href],area[href],[role=link],summary', PRESS = 'button,[role=button],[role=tab],[role=menuitem],[role=option],label[for]';
  const near = (e, what) => { for (let p = e; p; p = up(p)) if (p.matches && p.matches(what)) return p; return null; };
  const kinds = new Map();
  const kind = e => {
    if (kinds.has(e)) return kinds.get(e);
    const link = near(e, LINK), press = link ? null : near(e, PRESS), s = style(e);
    let k = link ? 'l' : press && !/^LABEL$/.test(press.tagName) ? 'b' : near(e, 'h1,h2,h3,h4') ? 'h' : +s.fontWeight >= 600 ? 's' : near(e, 'mark') ? 'm' : 't';
    if ((link || press) && active && (link || press) === active) k = k.toUpperCase();
    kinds.set(e, k); return k;
  };
  const drawn = new Set(), later = [];
  const say = (x, y, w, text, k, e) => {
    if (k === 'l' || k === 'L' || k === 'b' || k === 'B') drawn.add(near(e, LINK + ',' + PRESS));
    const last = words[words.length - 1];
    if (last && last[4] === k && Math.abs(last[1] - y) < 1 && Math.abs(last[0] + last[2] + 8 - x) < 1.5) { last[3] += ' ' + text; last[2] = x + w - last[0]; }
    else words.push([x, y, w, text, k]);
  };
  const read = (n, e) => {
    const s = n.data;
    if (!/\S/.test(s)) return;
    range.selectNodeContents(n);
    const b = range.getBoundingClientRect();
    if (b.bottom <= 0 || b.top >= H || b.right <= 0 || b.left >= W || !b.height || !shown(e)) return;
    const k = kind(e), t = style(e).textTransform;
    const turn = w => t === 'uppercase' ? w.toUpperCase() : t === 'lowercase' ? w.toLowerCase() : t === 'capitalize' ? w.replace(/^\p{L}/u, c => c.toUpperCase()) : w;
    let from = 0;
    if (s.length > 4000 && b.top < -200) {                           // a very long text: where does what can be seen begin?
      let a = 0, z = s.length;
      while (z - a > 200) { const m = (a + z) >> 1; range.setStart(n, m); range.setEnd(n, Math.min(s.length, m + 1)); range.getBoundingClientRect().bottom < 0 ? a = m : z = m; }
      from = a;
    }
    const find = /\S+/g; find.lastIndex = from;
    for (let m; (m = find.exec(s));) {
      range.setStart(n, m.index); range.setEnd(n, m.index + m[0].length);
      const rects = range.getClientRects();
      if (!rects.length) continue;
      if (rects[0].top >= H && rects[0].left <= b.left + 1) { if (s.length > 4000) break; continue; }
      if (rects.length === 1) {
        const r = rects[0], y = r.top + r.height / 2;
        if (r.width < 2 || r.height < 2 || y < 0 || y >= H || !onTop(e, Math.min(W - 1, Math.max(0, r.left + r.width / 2)), y) && !onTop(e, r.left + 3, y)) continue;
        say(r.left, y, r.width, turn(m[0]), k, e);
      } else {                                                       // a word that goes on in the next line, like Chinese
        let at = m.index, piece = '', x = 0, y = 0, w = 0;
        const done = () => { if (piece && y >= 0 && y < H && onTop(e, x + 3, y)) say(x, y, w, turn(piece), k, e); piece = ''; };
        for (const c of m[0]) {
          range.setStart(n, at); range.setEnd(n, at += c.length);
          const r = range.getBoundingClientRect(), mid = r.top + r.height / 2;
          if (piece && Math.abs(mid - y) > 4) done();
          if (!piece) { x = r.left; y = mid; w = 0; }
          piece += c; w = r.right - x;
        }
        done();
      }
    }
  };
  const label = e => (e.getAttribute('aria-label') || e.title || (e.querySelector('img[alt]') || {}).alt || (e.querySelector('svg title') || {}).textContent || '').trim();
  const field = e => {
    const r = e.getBoundingClientRect(), type = e.tagName === 'INPUT' ? e.type : e.tagName.toLowerCase();
    if (type === 'hidden' || r.bottom <= 0 || r.top >= H || r.right <= 0 || r.left >= W || r.width < 4 || r.height < 4) return;
    const box = type === 'checkbox' || type === 'radio';
    if (box && !shown(e)) {                                          // a website that draws its own: a switch for a menu, or a box with words next to it
      const says = (e.getAttribute('aria-label') || '').trim();
      if (says && /button|switch/.test(e.getAttribute('role') || '')) { labels.push([r.left, r.top + r.height / 2, r.width, says, e === active ? 'B' : 'b', 0]); return; }
      if (![...(e.labels || [])].some(l => shown(l) && l.innerText.trim() && l.getBoundingClientRect().width > 12)) return;
    }
    if (!box && !shown(e) || e.closest('[aria-hidden=true]') && !box) return;
    if (!onTop(e, Math.min(W - 1, Math.max(0, r.left + Math.min(r.width / 2, 20))), Math.min(H - 1, Math.max(0, r.top + r.height / 2))) && !(box && shown(e))) return;
    const s = style(e); let at = null;
    try { at = e.selectionStart; } catch (x) {}
    const value = type === 'select' ? [...e.selectedOptions].map(o => o.label).join(', ') : type === 'file' ? [...e.files].map(f => f.name).join(', ') : type === 'password' ? '\u2022'.repeat(e.value.length) : e.value;
    fields.push({x: r.left, y: r.top, w: r.width, h: r.height, left: parseFloat(s.paddingLeft) + parseFloat(s.borderLeftWidth) || 0, type, value: value === undefined ? e.innerText : value, hint: e.placeholder || (value ? '' : e.getAttribute('aria-label') || ''),
      on: e === active, at: at === null ? value.length : at, off: !!(e.disabled || e.readOnly), checked: !!e.checked, n: els.push(e) - 1});
  };
  const picture = e => {
    const r = e.getBoundingClientRect();
    if (r.bottom <= 0 || r.top >= H || r.right <= 0 || r.left >= W || !r.width || !r.height || !shown(e)) return;
    const x = Math.max(0, r.left), y = Math.max(0, r.top), w = Math.min(W, r.right) - x, h = Math.min(H, r.bottom) - y;
    if (r.width < 24 || r.height < 24) return;
    if (!onTop(e, x + w / 2, y + h / 2) && !onTop(e, x + w / 4, y + h / 4)) return;
    pictures.push([x, y, w, h, e.tagName === 'IMG' ? e.alt || '' : e.tagName === 'VIDEO' ? 'Video' : '']);
  };
  const walk = root => {
    jppDress(root);
    const tree = document.createTreeWalker(root, 5);
    for (let n = tree.nextNode(); n;) {
      let skip = false;
      if (n.nodeType === 3) read(n, n.parentElement || root.host);
      else {
        const t = n.tagName;
        if (/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|HEAD)$/.test(t)) skip = true;
        else if (/^(P|LI|TR|PRE|H[1-6]|DT|DD|BLOCKQUOTE|TBODY|FIGURE|ARTICLE)$/.test(t) && (q => q.height && (q.bottom < -300 || q.top > H + 300))(n.getBoundingClientRect())) skip = true;      // far away: a long page stays quick
        else if (/^(INPUT|TEXTAREA|SELECT)$/.test(t)) { field(n); skip = true; }
        else if (/^(IMG|CANVAS|VIDEO)$/.test(t) || t === 'svg') { picture(n); skip = t === 'svg'; }
        else if (t === 'IFRAME' || t === 'FRAME') {
          const r = n.getBoundingClientRect();
          if (r.width > 20 && r.height > 12 && r.bottom > 0 && r.top < H && r.right > 0 && r.left < W && shown(n)) {
            const a = Math.max(0, r.left), z = Math.min(W, r.right), c = Math.max(0, r.top), d = Math.min(H, r.bottom), x = (a + z) / 2, y = (c + d) / 2;
            inner.push([r.left + n.clientLeft, r.top + n.clientTop, n.clientWidth, n.clientHeight, onTop(n, x, y) || onTop(n, a + 5, c + 5) || onTop(n, z - 5, d - 5)]);
          }
        } else if (t === 'HR') { const r = n.getBoundingClientRect(); if (r.width > 16 && r.top >= 0 && r.top < H && shown(n)) rules.push([r.left, r.top, r.width]); }
        else if (t === 'LI') {
          const r = n.getBoundingClientRect();
          if (r.height && r.top > -8 && r.top < H && r.left >= 16 && style(n).display === 'list-item' && style(n).listStyleType !== 'none' && shown(n) && onTop(n, r.left + 2, r.top + 8)) labels.push([r.left - 16, r.top + 8, 8, '\u2022', 't', 1]);
        } else if (n.matches('a[href],button,[role=button]') && !n.querySelector('input,textarea,select')) later.push(n);
        if (n.isContentEditable && n === active) fields.push({x: n.getBoundingClientRect().left, y: 0, w: 0, h: 0, type: 'free', value: '', on: true, n: els.push(n) - 1,
          cursor: (() => { const q = getSelection(); if (!q.rangeCount) return null; const r = q.getRangeAt(0).getClientRects()[0] || n.getBoundingClientRect(); return [r.left, r.top + Math.min(8, r.height / 2)]; })()});
        if (n.shadowRoot) walk(n.shadowRoot);
      }
      if (skip) { let m = n; while (m && !(n = tree.nextSibling())) m = tree.parentNode(); if (!m && !n) break; }
      else n = tree.nextNode();
    }
  };
  if (document.body) walk(document.body);
  for (const n of later) {                                           // only a picture, or words that the website hides: what is it for?
    if (drawn.has(n)) continue;
    const r = n.getBoundingClientRect(), own = (n.innerText || '').trim().replace(/\s+/g, ' '), says = label(n) || own, x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (!says || r.width <= 3 || r.height <= 3 || r.bottom <= 0 || r.top >= H || r.right <= 0 || r.left >= W || own && r.height > 80 || !shown(n) || !onTop(n, x, y)) continue;
    if (own && (words.some(w => w[0] < r.right && w[0] + w[2] > r.left && w[1] > r.top && w[1] < r.bottom) || [...drawn].some(d => n.contains(d)))) continue;
    labels.push([r.left, y, r.width, says, n === active ? 'B' : 'b', 0]);
  }
  globalThis.jppFields = els;
  const s = document.scrollingElement || document.documentElement;
  return {title: document.title, url: location.href, ready: document.readyState, words, fields, pictures, inner, labels, rules, at: s ? s.scrollTop : 0, high: s ? s.scrollHeight : H, left: s ? s.scrollLeft : 0};
})()"""


class Gone(Exception):
    """Chromium has ended, or it doesn't answer."""


def program():
    return next((p for p in map(shutil.which, PROGRAMS) if p), None)


def whose():
    """(home folder, user, group) that Chromium runs as. Root's browser runs as nobody, and remembers nothing."""
    from . import mine
    if mine.UID:
        return mine.HOME, mine.UID, mine.GID
    return None, NOBODY, NOBODY


class Talk(Exception):
    """A page opened a small window and waits for an answer. Until then it does nothing else."""

    def __init__(self, session, said):
        super().__init__(said.get("message", ""))
        self.session, self.said = session, said


class Chrome:
    """One Chromium, with all its pages."""

    closing = None                      # the last one, while it still writes down what it knows

    def __init__(self, path, language=""):
        if Chrome.closing:
            Chrome.closing.join(5)
        home, uid, gid = whose()
        self.folder = self.lock = None
        if home:
            profile = os.path.join(home, ".local/share/jpp/browser")
            self._own("mkdir", "-p", "-m", "700", profile, uid=uid, gid=gid)
            try:
                self.lock = os.open(profile, os.O_RDONLY | os.O_DIRECTORY)
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:                                 # open in another window already. Two can't write in the same folder
                profile = None
        if not home or not profile:
            for old in glob.glob("/var/tmp/jpp-browser-*"):  # left over when the computer was switched off while it was open
                try:
                    if os.lstat(old).st_uid in (uid, os.geteuid()) and time.time() - os.lstat(old).st_mtime > 86400:
                        shutil.rmtree(old, ignore_errors=True)
                except OSError:
                    pass
            profile = self.folder = tempfile.mkdtemp(prefix="jpp-browser-", dir="/var/tmp")
            if os.geteuid() == 0:
                os.chown(profile, uid, gid)
        self.uid, self.gid, self.home = uid, gid, home or profile
        self._trust(profile)
        to_child, self._write = os.pipe()
        self._read, from_child = os.pipe()
        words = [path, *([] if path.endswith("headless-shell") else ["--headless=new"]), "--remote-debugging-pipe", f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", "--disable-gpu",
                 "--mute-audio", "--hide-scrollbars", "--disable-smooth-scrolling", "--disable-dev-shm-usage", "--disable-extensions", "--disable-sync", "--disable-background-networking", "--disable-component-update",
                 "--disable-default-apps", "--no-pings", "--password-store=basic", "--force-prefers-reduced-motion", "--process-per-site", "--disable-features=Translate,MediaRouter,OptimizationHints,PaintHolding",
                 "--autoplay-policy=user-gesture-required", "--disk-cache-size=50000000", *([f"--lang={language}"] if language else []), *os.environ.get("JPP_BROWSER_FLAGS", "").split(), "about:blank"]
        env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "SUDO_COMMAND", "SUDO_USER", "SUDO_UID", "SUDO_GID", "MAIL")}
        env.update(HOME=self.home, TMPDIR=self.folder or "/tmp", XDG_CONFIG_HOME=os.path.join(self.home, ".config"), XDG_CACHE_HOME=os.path.join(self.home, ".cache"))
        self.noise = tempfile.TemporaryFile()
        try:
            self.child = subprocess.Popen(["bash", "-c", 'r=$1 w=$2; shift 2; exec 3<&"$r" 4>&"$w" "$@"', "j++", str(to_child), str(from_child), *words], pass_fds=(to_child, from_child), stdin=subprocess.DEVNULL,
                                          stdout=self.noise, stderr=self.noise, start_new_session=True, env=env, cwd="/", **self._as(uid, gid))
        finally:
            os.close(to_child)
            os.close(from_child)
        self._number, self._answers, self._lock, self._talk = 0, {}, threading.Condition(), None
        self.events, self.news, self.gone = collections.deque(), threading.Event(), False
        threading.Thread(target=self._listen, daemon=True).start()

    @staticmethod
    def _as(uid, gid):
        return dict(user=uid, group=gid, extra_groups=[]) if os.geteuid() == 0 and uid else {}

    def _own(self, *cmd, uid, gid):
        subprocess.run(cmd, timeout=10, capture_output=True, **self._as(uid, gid))

    def _trust(self, profile):
        """Chromium also trusts the authorities that somebody added to this server. They stand in a folder of its own, and what
        this person told Chromium before (~/.pki) goes along. The folder is made new when something changed."""
        added = nss.own()
        if not added:
            return
        folder, mine = os.path.join(profile, "trust"), os.path.join(self.home, ".pki/nssdb")
        stamp = hashlib.sha256("\n".join([*added, *(f"{f}:{os.stat(f).st_mtime_ns}" for f in sorted(glob.glob(mine + "/*.db")))]).encode()).hexdigest()
        known = os.path.join(folder, "known")
        try:
            with open(known, encoding="ascii") as f:
                same = f.read() == stamp
        except OSError:
            same = False
        if not same:
            try:
                script = 'umask 077; rm -rf "$1"; mkdir -p "$1/.pki" && if [ -d "$2" ]; then cp -r "$2" "$1/.pki/nssdb"; fi && "$3" -I "$4" "$1/.pki/nssdb" && printf %s "$5" > "$1/known"'
                subprocess.run(["sh", "-c", script, "j++", folder, mine, sys.executable, nss.__file__, stamp], input="\n".join(added), text=True, timeout=30, capture_output=True, check=True, **self._as(self.uid, self.gid))
            except (OSError, subprocess.SubprocessError):
                return                                      # then the question about the certificate comes, as before
        self.home = folder

    # ---------- talking ----------
    def _listen(self):
        rest = []
        while True:
            try:
                piece = os.read(self._read, 1 << 20)
            except OSError:
                piece = b""
            if not piece:
                break
            first, *more = piece.split(b"\0")
            rest.append(first)
            if not more:
                continue
            whole, rest = [b"".join(rest), *more[:-1]], [more[-1]]
            for text in whole:
                said = json.loads(text)
                if "id" in said:
                    with self._lock:
                        self._answers[said["id"]] = said
                        self._lock.notify_all()
                elif said["method"] == "Page.javascriptDialogOpening":
                    with self._lock:
                        self._talk = said.get("sessionId"), said["params"]
                        self._lock.notify_all()
                    self.news.set()
                else:
                    self.events.append(said)
                    self.news.set()
        with self._lock:
            self.gone = True
            self._lock.notify_all()
        self.news.set()

    def send(self, method, session=None, **params):
        """Say something, without waiting for the answer. Gives its number."""
        with self._lock:
            self._number += 1
            number = self._number
        text = {"id": number, "method": method, "params": params}
        if session:
            text["sessionId"] = session
        try:
            data = json.dumps(text).encode() + b"\0"
            while data:
                data = data[os.write(self._write, data):]
        except OSError as e:
            raise Gone(self.last_words()) from e
        return number

    def wait(self, number, timeout=20):
        end = time.monotonic() + timeout
        with self._lock:
            while number not in self._answers:
                left = end - time.monotonic()
                if self._talk:
                    raise Talk(*self._talk)
                if self.gone:
                    raise Gone(self.last_words())
                if left <= 0:
                    raise TimeoutError
                self._lock.wait(left)
            return self._answers.pop(number)

    def ask(self, method, session=None, timeout=20, **params):
        """(result, error text)"""
        said = self.wait(self.send(method, session, **params), timeout)
        for old in [n for n in list(self._answers) if n < self._number - 500]:      # answers that nobody waited for
            self._answers.pop(old, None)
        return said.get("result") or {}, (said.get("error") or {}).get("message", "")

    def take(self, number):
        """The answer, when it is there already."""
        with self._lock:
            return self._answers.pop(number, None)

    def hush(self):
        """The question of the page is answered."""
        self._talk = None

    def last_words(self):
        try:
            self.noise.seek(0)
            return self.noise.read()[-4000:].decode("utf-8", "replace")
        except (OSError, ValueError):
            return ""

    def close(self):
        """Nobody has to wait for it: it writes down its cookies while j++ goes on."""
        Chrome.closing = threading.Thread(target=self._close)
        Chrome.closing.start()

    def _close(self):
        try:
            self.send("Browser.close")
            self.child.wait(3)
        except (Gone, subprocess.TimeoutExpired):
            pass
        try:
            os.killpg(self.child.pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass
        for fd in (self._write, self._read):
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            self.child.wait(3)
        except subprocess.TimeoutExpired:
            pass
        if self.lock is not None:
            os.close(self.lock)
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)


class Job:
    """A few questions to the page, one after the other, while the window goes on and every key still works. steps: a generator that
    gives (number of the question, seconds to wait), and gets (result, error text) or None when no answer came."""

    def __init__(self, chrome, steps):
        self.chrome, self.steps, self.done, self.result = chrome, steps, False, None
        self._next(None)

    def _next(self, answer):
        try:
            self.number, seconds = self.steps.send(answer)
            self.until = time.monotonic() + seconds
        except StopIteration as e:
            self.done, self.result = True, e.value

    def go_on(self):
        """As far as the answers that are there. True when it is finished."""
        while not self.done:
            said = self.chrome.take(self.number)
            if said is None and time.monotonic() < self.until:
                return False
            self._next(None if said is None else (said.get("result") or {}, (said.get("error") or {}).get("message", "")))
        return True


class Page:
    """One page that is open: what it shows, and what somebody does in it."""

    def __init__(self, chrome, target):
        self.chrome, self.target = chrome, target
        self.sessions, self.worlds, self.size = {}, {}, None
        self.stale, self.loading, self.moved = True, False, 0
        found, error = chrome.ask("Target.attachToTarget", targetId=target, flatten=True)
        if error:
            raise Gone(error)
        self.session = found["sessionId"]
        self.sessions[self.session] = None
        self.dress(self.session)
        chrome.ask("Emulation.setFocusEmulationEnabled", self.session, enabled=True)
        chrome.send("Page.setInterceptFileChooserDialog", self.session, enabled=True)

    def dress(self, session):
        ask = self.chrome.send
        ask("Page.enable", session)
        ask("Runtime.enable", session)
        ask("Emulation.setUserAgentOverride", session, **AGENT) if AGENT else None
        ask("Page.addScriptToEvaluateOnNewDocument", session, source=DRESS, worldName="jpp", runImmediately=True)
        ask("Target.setAutoAttach", session, autoAttach=True, waitForDebuggerOnStart=False, flatten=True)

    # ---------- what happens by itself ----------
    def hear(self, event):
        """One event of Chromium. True when it was about this page."""
        session, name, said = event.get("sessionId"), event["method"], event.get("params", {})
        if session not in self.sessions:
            return False
        if name == "Target.attachedToTarget":
            new = said["sessionId"]
            if said["targetInfo"]["type"] == "iframe":
                self.sessions[new] = session, said["targetInfo"]["targetId"]
                self.dress(new)
        elif name == "Target.detachedFromTarget":
            self.sessions.pop(said["sessionId"], None)
        elif name == "Runtime.executionContextCreated":
            c = said["context"]
            if c["name"] == "jpp":
                self.worlds[session, c["auxData"]["frameId"]] = c["id"]
        elif name == "Runtime.executionContextDestroyed":
            for key in [k for k, v in self.worlds.items() if k[0] == session and v == said["executionContextId"]]:
                del self.worlds[key]
        elif name == "Runtime.executionContextsCleared":
            for key in [k for k in self.worlds if k[0] == session]:
                del self.worlds[key]
        elif name == "Page.screencastFrame":
            self.chrome.send("Page.screencastFrameAck", session, sessionId=said["sessionId"])
        elif name == "Page.frameStartedLoading" and session == self.session and said["frameId"] == self.target:
            self.loading = True
        elif name == "Page.frameStoppedLoading" and session == self.session and said["frameId"] == self.target:
            self.loading = False
        if name.startswith("Page."):
            self.stale = True
        return True

    # ---------- asking the page (see Job) ----------
    def _ask(self, method, session, seconds=3, **params):
        answer = yield self.chrome.send(method, session, **params), seconds
        return answer or ({}, "no answer")

    def frames(self):
        """All pages in it, as (session, frame, who they stand in)."""
        found = []

        def add(session, tree, parent):
            me = session, tree["frame"]["id"], parent
            found.append(me)
            for t in tree.get("childFrames", []):
                add(session, t, me)
        for session, where in list(self.sessions.items()):
            tree = (yield from self._ask("Page.getFrameTree", session))[0].get("frameTree")
            if tree:
                outer = next((f for f in found if where and f[0] == where[0]), None) if where else None
                add(session, tree, (where[0], None, outer) if where else None)
        return found

    def asking(self, session, frame, code, seconds=15):
        """Run a script in the own corner of j++ in a page. What the page itself does can't get in its way."""
        for _ in range(2):
            world = self.worlds.get((session, frame))
            if world is None:
                made, error = yield from self._ask("Page.createIsolatedWorld", session, frameId=frame, worldName="jpp")
                world = made.get("executionContextId")
                if not world:
                    return None
                self.worlds[session, frame] = world
                yield from self._ask("Runtime.evaluate", session, expression=DRESS, contextId=world)
            said, error = yield from self._ask("Runtime.evaluate", session, seconds, expression=code, contextId=world, returnByValue=True)
            if not error:
                return said.get("result", {}).get("value")
            self.worlds.pop((session, frame), None)
        return None

    def run(self, session, frame, code, seconds=5):
        """The same, and wait for it. Only for what somebody just clicked."""
        job = Job(self.chrome, self.asking(session, frame, code, seconds))
        while not job.go_on():
            if self.chrome._talk:
                raise Talk(*self.chrome._talk)
            if self.chrome.gone:
                raise Gone(self.chrome.last_words())
            time.sleep(0.005)
        return job.result

    def looking(self, cols, rows, pictures):
        """Everything that can be seen now, and its pictures: (what LOOK gives, photo). All pages in the page are put together.
        pictures: 2 for two times four dots in each letter, 1 for one, 0 for none."""
        if self.size != (cols, rows):
            self.size = cols, rows
            self.chrome.send("Emulation.setDeviceMetricsOverride", self.session, width=cols * CELL, height=rows * LINE, deviceScaleFactor=1, mobile=False)
            self.chrome.send("Page.startScreencast", self.session, format="jpeg", quality=1, maxWidth=64, maxHeight=64)
        self.stale = False
        whole = yield from self.asking(self.session, self.target, LOOK)
        if not whole:
            return None
        for f in whole["fields"]:
            f["frame"] = self.session, self.target
        if whole["inner"]:
            yield from self.inside(whole, cols, rows)
        photo = []
        if pictures and whole["pictures"]:                  # one second and no longer: no picture comes while the page changes into another one
            said, _ = yield from self._ask("Page.captureScreenshot", self.session, 1, format="png", clip=dict(x=0, y=0, width=cols * CELL, height=rows * LINE, scale=1 / 4 if pictures == 2 else 1 / CELL),
                                           captureBeyondViewport=False, optimizeForSpeed=True)
            if said.get("data"):
                photo = png(base64.b64decode(said["data"]))
                photo = photo if pictures == 2 else photo[::2]          # a letter is twice as high as it is wide
        return whole, photo

    def inside(self, whole, cols, rows):
        """Put what stands in the other pages at its place."""
        corners = {(self.session, self.target): (0, 0, cols * CELL, rows * LINE, whole["inner"])}
        for session, frame, parent in (yield from self.frames()):
            if not parent or (session, frame) in corners:
                continue
            outside = parent[0]                             # the session that the element <iframe> is in
            owner = (yield from self._ask("DOM.getFrameOwner", outside, frameId=frame))[0].get("backendNodeId")
            box = (yield from self._ask("DOM.getBoxModel", outside, backendNodeId=owner))[0].get("model") if owner else None
            above = next((c for k, c in corners.items() if k[0] == outside and (parent[1] is None or k[1] == parent[1])), None)
            if not box or not above:
                continue
            x, y = box["content"][0], box["content"][1]
            wide, high = box["content"][2] - x, box["content"][5] - y
            there = min(above[4], key=lambda i: abs(i[0] - x) + abs(i[1] - y), default=None)
            if not there or abs(there[0] - x) + abs(there[1] - y) > 12 or not there[4]:
                continue
            x, y = above[0] + there[0], above[1] + there[1]
            found = yield from self.asking(session, frame, LOOK, 4)
            if not found:
                continue
            corners[session, frame] = x, y, wide, high, found["inner"]
            for kind in ("words", "pictures", "labels", "rules"):
                for item in found[kind]:
                    item[0], item[1] = item[0] + x, item[1] + y
                    whole[kind].append(item)
            for f in found["fields"]:
                f["x"], f["y"], f["frame"] = f["x"] + x, f["y"] + y, (session, frame)
                if f.get("cursor"):
                    f["cursor"] = [f["cursor"][0] + x, f["cursor"][1] + y]
                whole["fields"].append(f)

    # ---------- what somebody does ----------
    def go(self, url):
        """Open an address. Gives what went wrong, as Chromium calls it, or ""."""
        self.loading = self.stale = True
        number = self.chrome.send("Page.navigate", self.session, url=url)
        return number

    def steps(self, by):
        """Back (-1) or forward (1). False when there is nothing."""
        said, _ = self.chrome.ask("Page.getNavigationHistory", self.session)
        entries, at = said.get("entries", []), said.get("currentIndex", 0) + by
        if not 0 <= at < len(entries) or entries[at]["url"] == "about:blank":
            return False
        self.chrome.ask("Page.navigateToHistoryEntry", self.session, entryId=entries[at]["id"])
        self.stale = True
        return True

    def reload(self):
        self.chrome.send("Page.reload", self.session)
        self.stale = self.loading = True

    def click(self, x, y, count=1, button="left"):
        where = dict(x=x, y=y, button=button)
        self.chrome.send("Input.dispatchMouseEvent", self.session, type="mouseMoved", x=x, y=y)
        self.chrome.send("Input.dispatchMouseEvent", self.session, type="mousePressed", clickCount=count, **where)
        self.chrome.send("Input.dispatchMouseEvent", self.session, type="mouseReleased", clickCount=count, **where)
        self.stale = True

    def wheel(self, x, y, by):
        self.chrome.send("Input.dispatchMouseEvent", self.session, type="mouseWheel", x=x, y=y, deltaX=0, deltaY=by)
        self.stale = True

    def text(self, text):
        self.chrome.send("Input.insertText", self.session, text=text)
        self.stale = True

    KEYS = {"enter": ("Enter", 13, "\r"), "backspace": ("Backspace", 8, ""), "tab": ("Tab", 9, ""), "btab": ("Tab", 9, ""), "left": ("ArrowLeft", 37, ""), "up": ("ArrowUp", 38, ""), "right": ("ArrowRight", 39, ""),
            "down": ("ArrowDown", 40, ""), "home": ("Home", 36, ""), "end": ("End", 35, ""), "pgup": ("PageUp", 33, ""), "pgdn": ("PageDown", 34, ""), "delete": ("Delete", 46, ""), "^a": ("a", 65, "")}

    def key(self, k):
        name, code, text = self.KEYS[k]
        says = dict(key=name, code="KeyA" if k == "^a" else name, windowsVirtualKeyCode=code, nativeVirtualKeyCode=code, modifiers=8 if k == "btab" else 2 if k == "^a" else 0)
        if k == "^a":
            says["commands"] = ["selectAll"]
        self.chrome.send("Input.dispatchKeyEvent", self.session, type="keyDown" if text else "rawKeyDown", **says, **({"text": text} if text else {}))
        says.pop("commands", None)
        self.chrome.send("Input.dispatchKeyEvent", self.session, type="keyUp", **says)
        self.stale = True

    def close(self):
        self.chrome.send("Target.closeTarget", targetId=self.target)


AGENT = {}


def introduce(chrome):
    """What websites are told: a normal Chromium on Linux. Without a window it calls itself HeadlessChrome, and many sites have no page for that."""
    said, _ = chrome.ask("Browser.getVersion")
    agent = said.get("userAgent", "").replace("HeadlessChrome", "Chrome")
    version = said.get("product", "/").split("/")[-1]
    first = version.split(".")[0]
    brands = [{"brand": "Chromium", "version": first}, {"brand": "Not.A/Brand", "version": "99"}]
    AGENT.clear()
    if agent:
        AGENT.update(userAgent=agent, platform="Linux x86_64", userAgentMetadata=dict(brands=brands, fullVersionList=[dict(b, version=version if b["brand"] == "Chromium" else "99.0.0.0") for b in brands], platform="Linux", platformVersion="", architecture="arm" if os.uname().machine.startswith(("arm", "aarch")) else "x86",
                                                                                      model="", mobile=False, bitness="64", wow64=False))


def png(data):
    """A picture file as rows of (red, green, blue). Only what Chromium makes: 8 bits, red, green, blue and maybe how clear it is."""
    at, wide, high, kind, packed = 8, 0, 0, 2, b""
    while at < len(data):
        size, name = struct.unpack(">I4s", data[at:at + 8])
        part = data[at + 8:at + 8 + size]
        if name == b"IHDR":
            wide, high, _, kind = struct.unpack(">IIBB", part[:10])
        elif name == b"IDAT":
            packed += part
        at += size + 12
    each = {2: 3, 6: 4}.get(kind)
    if not each:
        return []
    raw, rows, before, step = zlib.decompress(packed), [], bytearray(wide * each), wide * each
    for y in range(high):
        how, row = raw[y * (step + 1)], bytearray(raw[y * (step + 1) + 1:(y + 1) * (step + 1)])
        for i in range(step) if how else ():
            a = row[i - each] if i >= each else 0
            b, c = before[i], before[i - each] if i >= each else 0
            if how == 1:
                add = a
            elif how == 2:
                add = b
            elif how == 3:
                add = (a + b) // 2
            else:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                add = a if pa <= pb and pa <= pc else b if pb <= pc else c
            row[i] = (row[i] + add) & 255
        rows.append([tuple(row[n:n + 3]) for n in range(0, step, each)])
        before = row
    return rows


def account():
    """The name that Chromium runs as, for texts."""
    try:
        return pwd.getpwuid(whose()[1]).pw_name
    except KeyError:
        return str(whose()[1])
