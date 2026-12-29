"""Plain text transformation shared by both releases."""
import unicodedata
from html.parser import HTMLParser


def clean(value):
    """Keep punctuation and case, collapse whitespace to one physical CSV line."""
    return " ".join(unicodedata.normalize("NFC", value or "").split())


class MuseumText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in {"br", "p", "div", "li"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"p", "div", "li"}:
            self.parts.append(" ")


def plain_text(value):
    if not value:
        return ""
    parser = MuseumText()
    parser.feed(value)
    parser.close()
    return clean("".join(parser.parts))
