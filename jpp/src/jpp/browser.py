"""The Browser in Apps and websites: w3m, a small web browser that works inside this window. It is installed when somebody
opens it for the first time."""
import os
import re

from .form import guided
from .steps import action, need, q

ENDS = set("com org net io dev app info eu de fr uk nl be ch at it es pt pl in us ca au nz jp cn kr br mx co me tv biz gov edu ai cloud online site shop store blog tech xyz se no dk fi ie cz ru tr za sg hk id my th ph ae sa il gr hu ro ua".split())
ADDRESS = re.compile(r"(?i)(?:https?://)?(?:[\w-]+(?:\.[\w-]+)*|\d+(?:\.\d+){3}|\[[0-9a-f:]+\])(?::\d+)?(?:[/?#]\S*)?")


def is_address(text):
    """Something that was typed where a sentence can stand: is it surely a web address? A file like notes.txt isn't."""
    if re.fullmatch(r"(?i)(https?://|www\.)[^\s/]+\.?\S*", text):
        return True
    m = re.fullmatch(r"(?i)((?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+)([a-z]{2,})(?::\d+)?(?:/\S*)?", text)
    return bool(m) and m.group(2).lower() in ENDS and not os.path.exists(text)


def whole(text):
    """What w3m gets: with https in front, and http for what is here or in the own network."""
    if re.match(r"(?i)https?://", text):
        return text
    host = re.split(r"[:/?#]", text, maxsplit=1)[0]
    near = "." not in host or re.fullmatch(r"(127|10|192\.168|172\.(1[6-9]|2\d|3[01]))\.[\d.]+", host)
    return ("http://" if near else "https://") + text


def wrong(text):
    if not ADDRESS.fullmatch(text.strip()):
        return "That isn't a web address. It looks like this: debian.org"


@action("browser.open")
@guided("Browser", "Web address")
def browse(ui, w, target=None, **said):
    last = ui.settings.get("browser", "debian.org")
    url = whole(w.ask("Web address", "Which website do you want to open? Like: debian.org", last, given=said.get("url") or said.get("domain") or target, check=wrong).strip())
    if not need(ui, "w3m", "w3m is a small web browser that works inside this window. It shows the text of a website, without pictures and videos."):
        return
    from .app import save_settings
    ui.settings["browser"] = re.sub(r"^https?://", "", url)
    save_settings(ui.settings)
    code = ui.interactive(f"w3m -o confirm_qq=false -o use_mouse=true {q(url)}", wait=False, note="In the browser: the arrows move, Enter opens a link, B goes back, U asks for another address, and Q comes back to j++.")
    if code:
        ui.say(f"{url} didn't open. Is the address right, and is the server online? To check, type: check my network", bad=True)
