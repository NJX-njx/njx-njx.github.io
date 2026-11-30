"""HTML inspection helpers: script strings and comments are not DOM nodes."""
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
import re
from typing import Optional
import tinycss2

VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
             "meta", "param", "source", "track", "wbr"}
CLASSIC_TYPES = {"", "text/javascript", "application/javascript",
                 "text/ecmascript", "application/ecmascript"}


@dataclass
class Node:
    tag: str
    attrs: dict
    order: int
    parent: Optional["Node"] = None
    content: list = field(default_factory=list)

    def has_class(self, name):
        return name in self.attrs.get("class", "").split()

    def within(self, predicate):
        parent = self.parent
        while parent:
            if predicate(parent):
                return True
            parent = parent.parent
        return False

    @property
    def text(self):
        return "".join(item.text if isinstance(item, Node) else item for item in self.content)

    @property
    def executable_script(self):
        return self.tag == "script" and self.attrs.get("type", "").strip().lower() in CLASSIC_TYPES | {"module"}

    @property
    def classic_script(self):
        return self.tag == "script" and self.attrs.get("type", "").strip().lower() in CLASSIC_TYPES


class Document(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.nodes = []
        self.comments = []
        self.stack = []
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        parent = self.stack[-1] if self.stack else None
        node = Node(tag, {key: value or "" for key, value in attrs}, len(self.nodes), parent)
        self.nodes.append(node)
        if parent:
            parent.content.append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self.stack:
            self.stack[-1].content.append(data)

    def handle_comment(self, text):
        self.comments.append(text.strip())

    @property
    def live_nodes(self):
        # IDs in inert template content belong to its DocumentFragment.
        return [n for n in self.nodes if not n.within(lambda p: p.tag == "template")]

    @property
    def ids(self):
        return Counter(n.attrs["id"] for n in self.live_nodes if n.attrs.get("id"))

    @property
    def scripts(self):
        return [n for n in self.live_nodes if n.executable_script]

    def references(self):
        for node in self.live_nodes:
            for attr in ("href", "xlink:href", "src", "poster"):
                if node.attrs.get(attr):
                    yield node, attr, node.attrs[attr]
            for url in srcset_urls(node.attrs.get("srcset", "")):
                yield node, "srcset", url
            if node.tag == "meta" and node.attrs.get("http-equiv", "").lower() == "refresh":
                match = re.search(r"(?:^|;)\s*url\s*=\s*(.+)$", node.attrs.get("content", ""), re.I)
                if match:
                    yield node, "refresh", match.group(1).strip().strip("\"'")
            if node.tag == "meta" and node.attrs.get("property") == "og:image":
                if node.attrs.get("content"):
                    yield node, "og:image", node.attrs["content"]
            for url in css_urls(node.attrs.get("style", "")):
                yield node, "style", url
            if node.tag == "style":
                for url in css_urls(node.text):
                    yield node, "style", url


def srcset_urls(value):
    """Read URL tokens without splitting on commas inside data URLs."""
    i = 0
    while i < len(value):
        while i < len(value) and (value[i].isspace() or value[i] == ","):
            i += 1
        start = i
        while i < len(value) and not value[i].isspace():
            i += 1
        url = value[start:i]
        if not url:
            break
        yield url.rstrip(",")
        if url.endswith(","):
            continue
        depth = 0
        while i < len(value):
            char = value[i]
            i += 1
            if char == "(":
                depth += 1
            elif char == ")":
                depth = max(0, depth - 1)
            elif char == "," and depth == 0:
                break


def css_urls(text):
    def walk(tokens):
        for i, token in enumerate(tokens):
            if token.type == "url":
                yield token.value
            elif token.type == "at-keyword" and token.lower_value == "import":
                following = next((t for t in tokens[i + 1:] if t.type != "whitespace"), None)
                if following is not None and following.type == "string":
                    yield following.value
            elif token.type == "function":
                if token.lower_name == "url":
                    args = [t for t in token.arguments if t.type not in ("whitespace", "comment")]
                    if len(args) == 1 and args[0].type == "string":
                        yield args[0].value
                else:
                    yield from walk(token.arguments)
            elif token.type in ("{} block", "() block", "[] block"):
                yield from walk(token.content)
    yield from walk(tinycss2.parse_component_value_list(text, skip_comments=True))
