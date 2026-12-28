"""Works out names for buttons, links, images and boxes from clues in the page. Rules only, no AI.

A name found this way is a guess, so whoever uses it must say so. No reliable clue means no name.
"""
import re

EMOJI = {
    "📞": "Call", "☎": "Call", "📱": "Call", "🔍": "Search", "🔎": "Search", "🛒": "Cart", "🛍": "Shop",
    "❌": "Close", "✖": "Close", "✕": "Close", "✗": "Close", "×": "Close", "📤": "Share", "🔗": "Copy link",
    "✉": "Email", "📧": "Email", "📩": "Email", "🏠": "Home", "☰": "Menu", "🍔": "Menu", "⚙": "Settings",
    "👤": "Account", "🔔": "Notifications", "🗑": "Delete", "✏": "Edit", "📝": "Edit", "🖨": "Print",
    "📅": "Calendar", "📍": "Map", "🗺": "Map", "▶": "Play", "⏸": "Pause", "⬇": "Download", "💬": "Chat",
    "❓": "Help", "ℹ": "Information", "➕": "Add", "🎁": "Donate", "🌐": "Language",
}

# Words used by icon sets, and in ids and file names, for a control with one usual meaning.
WORDS = {
    "phone": "Call", "phone alt": "Call", "telephone": "Call", "call": "Call", "search": "Search",
    "magnifying glass": "Search", "cart": "Cart", "shopping cart": "Cart", "cart shopping": "Cart",
    "basket": "Basket", "shopping basket": "Basket", "bag": "Shopping bag", "times": "Close", "xmark": "Close",
    "close": "Close", "x": "Close", "share": "Share", "share alt": "Share", "share nodes": "Share",
    "envelope": "Email", "mail": "Email", "email": "Email", "home": "Home", "house": "Home", "bars": "Menu",
    "menu": "Menu", "hamburger": "Menu", "gear": "Settings", "cog": "Settings", "settings": "Settings",
    "user": "Account", "person": "Account", "bell": "Notifications", "trash": "Delete", "trash alt": "Delete",
    "delete": "Delete", "pencil": "Edit", "pen": "Edit", "edit": "Edit", "print": "Print", "printer": "Print",
    "calendar": "Calendar", "map": "Map", "location": "Map", "location dot": "Map", "map marker": "Map",
    "map pin": "Map", "play": "Play", "pause": "Pause", "download": "Download", "upload": "Upload",
    "comment": "Chat", "chat": "Chat", "question": "Help", "help": "Help", "info": "Information",
    "circle info": "Information", "plus": "Add", "add": "Add", "globe": "Language", "donate": "Donate",
    "facebook": "Facebook", "facebook f": "Facebook", "twitter": "Twitter", "x twitter": "X",
    "instagram": "Instagram", "youtube": "YouTube", "linkedin": "LinkedIn", "linkedin in": "LinkedIn",
    "whatsapp": "WhatsApp", "github": "GitHub", "tiktok": "TikTok",
}
ICON_CLASS = re.compile(r"(?:fa|bi|icon|mdi|ti|ph|lucide|glyphicon|feather|ri)-(.+)")
# Words that say what kind of thing it is, or which copy of a file, but not what it is for.
EMPTY = {"btn", "button", "icon", "ico", "link", "img", "image", "images", "el", "elem", "element", "item", "id",
         "wrapper", "container", "box", "div", "span", "input", "field", "txt", "text", "textbox", "pic", "picture",
         "photo", "screenshot", "scan", "dsc", "dscn", "pxl", "untitled", "unnamed", "copy", "final", "new", "old",
         "temp", "tmp", "test", "small", "large", "thumb", "thumbnail", "min", "svg", "png", "jpg", "jpeg", "webp",
         "gif", "asset", "file", "download", "default", "placeholder", "main", "the", "my", "js", "ctrl", "control",
         "action", "primary", "secondary", "left", "right", "top", "bottom", "first", "last", "foo", "bar"}


def words_in(code):
    code = re.sub(r"([a-z])([A-Z])", r"\1 \2", code or "")
    return [word.lower() for word in re.split(r"[^A-Za-z]+", code) if word]


def from_words(code):
    """A name from an id or file name, or None if it doesn't clearly say anything."""
    if " ".join(words_in(code)) in WORDS:
        return WORDS[" ".join(words_in(code))]
    if re.search(r"\d[a-z]+\d|[a-z]\d+[a-z]", code or "", re.IGNORECASE):
        return None  # letters and numbers mixed together: made by a computer
    words = [word for word in words_in(code) if word not in EMPTY]
    if " ".join(words) in WORDS:
        return WORDS[" ".join(words)]
    if not 1 <= len(words) <= 6 or not any(len(word) > 2 for word in words):
        return None
    if any(len(word) > 2 and not re.search("[aeiouy]", word) or len(word) > 14 for word in words):
        return None
    return " ".join(words).capitalize()


def from_emoji(text):
    text = (text or "").replace("\ufe0f", "").strip()
    return EMOJI.get(text)


def from_classes(classes):
    for name in classes or []:
        icon = ICON_CLASS.fullmatch(name.lower())
        if icon:
            words = [word for word in words_in(icon[1]) if word not in ("fill", "solid", "outline", "o", "regular")]
            if " ".join(words) in WORDS:
                return WORDS[" ".join(words)]
    return None


def from_file(address):
    address = address or ""
    if address.startswith(("data:", "blob:")):
        return None
    return from_words(re.sub(r"\.\w+$", "", re.split(r"[?#]", address)[0].rsplit("/", 1)[-1]))


def _says_something(text):
    return " ".join(text.split())[:80] if text and re.search(r"[^\W\d_]{2}", text) else None


def guess(clues):
    """(name, where it came from), or (None, None). The clearest clues are tried first."""
    tries = [("the picture’s <title>", _says_something(clues.get("svgTitle"))),
             ("its title", _says_something(clues.get("title"))),
             ("its emoji", from_emoji(clues.get("text"))),
             ("its icon class", from_classes(clues.get("classes"))),
             ("its id", from_words(clues.get("id"))),
             ("its name in the code", from_words(clues.get("name"))),
             ("its file name", from_file(clues.get("src")))]
    return next(((name, source) for source, name in tries if name), (None, None))
