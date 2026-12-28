"""Changes small parts of an HTML file and leaves every other character as it was."""
import re
from collections import Counter
from html import escape
from html.parser import HTMLParser

MARK = "data-od-source"
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
ATTRIBUTE = re.compile(r"""\s*/?\s*([^\s=>/"']+)(\s*=\s*("[^"]*"|'[^']*'|[^\s>]+))?""")


class Tag:
    def __init__(self, name, start, end):
        self.name, self.start, self.end = name, start, end  # where the start tag is
        self.close = self.close_end = None  # where the end tag is, if there is one


class Source(HTMLParser):
    """Where each tag and piece of text is. tags[n] is the element marked n in marked()."""

    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.text, self.tags, self.tokens, self.open = text, [], [], []
        self.names = Counter()  # how many of each tag are open, so a page of stray end tags isn't slow
        self.lines = [0] + [found.end() for found in re.finditer("\n", text)]
        self.feed(text)
        self.close()

    def here(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, name, attrs):
        start = self.here()
        tag = Tag(name, start, start + len(self.get_starttag_text()))
        self.tags.append(tag)
        self.tokens.append(("start", tag, tag.start, tag.end))
        if name not in VOID and not self.get_starttag_text().endswith("/>"):
            self.open.append(tag)
            self.names[name] += 1

    def handle_startendtag(self, name, attrs):
        self.handle_starttag(name, attrs)

    def handle_endtag(self, name):
        start = self.here()
        end = self.text.find(">", start) + 1 or len(self.text)
        tag = next((tag for tag in reversed(self.open) if tag.name == name), None) if self.names[name] else None
        if tag:
            while (last := self.open.pop()) is not tag:
                self.names[last.name] -= 1
            self.names[name] -= 1
            tag.close, tag.close_end = start, end
        self.tokens.append(("end", tag, start, end))

    def _words(self, length):
        start = self.here()
        if self.tokens and self.tokens[-1][0] == "text" and self.tokens[-1][3] == start:
            start = self.tokens.pop()[2]  # “Tom &amp; Jo” arrives in pieces
        self.tokens.append(("text", None, start, self.here() + length))

    def handle_data(self, data):
        self._words(len(data))

    def _reference(self, sign, name):
        end = self.here() + len(sign + name)
        self._words(len(sign + name) + (self.text[end:end + 1] == ";"))

    def handle_entityref(self, name):
        self._reference("&", name)

    def handle_charref(self, name):
        self._reference("&#", name)

    def marked(self):
        """The same page, with a number on every element so the browser can point back here."""
        edits = [(tag.start + 1 + len(tag.name),) * 2 + (f' {MARK}="{n}"',) for n, tag in enumerate(self.tags)]
        return apply(self.text, edits)

    def range_of(self, tag):
        return tag.start, tag.close_end or tag.end

    def start_tag(self, tag):
        return self.text[tag.start:tag.end]


def apply(text, edits):
    """edits are (start, end, new text). Two edits at the same place keep their order."""
    parts, place = [], 0
    for start, end, new in sorted(edits, key=lambda edit: edit[:2]):
        if start < place:
            raise ValueError("Two fixes touch the same code")
        parts += [text[place:start], new]
        place = end
    return "".join(parts) + text[place:]


def attribute(tag_text, name):
    """(start, end, value) of an attribute in a start tag, or None."""
    begin = re.match(r"<[^\s/>]+", tag_text).end()
    for found in ATTRIBUTE.finditer(tag_text, begin, len(tag_text) - 1):
        if found[1].lower() == name:
            return found.start(), found.end(), (found[3] or "").strip("\"'")
    return None


def change_tag(tag_text, changes, rename=None):
    """A start tag with attributes set, or removed if their new value is None."""
    for name, value in changes.items():
        now = attribute(tag_text, name)
        new = "" if value is None else f' {name}="{escape(value)}"'
        if now:
            tag_text = tag_text[:now[0]] + new + tag_text[now[1]:]
        elif new:
            end = re.search(r"\s*/?>$", tag_text).start()
            tag_text = tag_text[:end] + new + tag_text[end:]
    return re.sub(r"^<[^\s/>]+", f"<{rename}", tag_text) if rename else tag_text


def without_marks(text):
    return re.sub(rf' {MARK}="\d*"', "", text or "")
