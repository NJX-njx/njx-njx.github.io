#!/usr/bin/env python3
"""Validate bilingual Hugo sources and, optionally, their published HTML.

Usage: python3 scripts/check_posts.py [content] [--clock ISO_TIMESTAMP]
       python3 scripts/check_posts.py --public public --hugo /path/to/hugo

Defaults cover all of <source>/content; a positional content/posts still works.
Requires PyYAML and markdown-it-py. Future nondraft publication is an error unless
front matter explicitly declares scheduled: true. This exemption permits an
intentional schedule; it does not require Hugo to build future content.

Integration API: validate_content(root, clock, content_root=None) returns
(pages, errors), where pages maps absolute source paths to ContentPage objects.
parse_hugo_csv(text) and publication_errors(pages, rows, public, source, clock)
are pure checks; hugo_rows(executable, source, clock) obtains native CSV metadata.
All diagnostics omit source values (including URLs, YAML snippets and code).
"""
import argparse
import csv
import io
import pathlib
import re
import subprocess
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import unquote, urlsplit, urlunsplit

import yaml
from markdown_it import MarkdownIt
from markdown_it.rules_inline import text as markdown_text

TRANSLATED_KEYS = {"title", "summary", "description", "placeholder"}
# Chinese about was rewritten before its English pair. Until content/about.en.md
# is brought back into parity, this page may differ in body structure and in
# ShowToc. Language-direction checks still apply. Remove both constants then.
UNPAIRED_BODY_PAGES = {"about.md"}
UNPAIRED_FRONT_MATTER = {"showtoc"}
SUMMARY_WIDTH = 160
SITE = "https://njx-njx.github.io/"
ZERO_DATE = datetime.min.replace(tzinfo=timezone.utc)


class ValidationError(ValueError):
    """An actionable error whose message is safe to print."""


class UniqueSafeLoader(yaml.SafeLoader):
    pass


# Match Hugo's YAML booleans: unquoted on/off/yes/no remain ordinary strings.
# Copy the resolver tables so this does not mutate PyYAML's global SafeLoader.
UniqueSafeLoader.yaml_implicit_resolvers = {
    key: [(tag, pattern) for tag, pattern in resolvers
          if tag != "tag:yaml.org,2002:bool"]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
UniqueSafeLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool",
    re.compile(r"^(?:true|false|True|False|TRUE|FALSE)$"),
    list("tTfF"),
)


def _unique_mapping(loader, node, deep=False):
    seen = set()
    # Check before flattening: an explicit YAML merge override is valid, but
    # duplicate keys written in the same mapping (even nested) are not.
    for key_node, _ in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            continue
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str):
            raise ValidationError("YAML mapping keys must be strings")
        if key.casefold() in seen:
            raise ValidationError("duplicate YAML key at line {}".format(key_node.start_mark.line + 2))
        seen.add(key.casefold())
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


UniqueSafeLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def parse_front_matter(text):
    """Return a case-normalized YAML mapping and untouched Markdown body."""
    lines = text.lstrip("\ufeff").splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise ValidationError("missing YAML front matter (start with ---)")
    # A delimiter inside an indented YAML block scalar belongs to its value.
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip("\r\n \t") in ("---", "...")), None)
    if end is None:
        raise ValidationError("unclosed YAML front matter")
    try:
        front = yaml.load("".join(lines[1:end]), Loader=UniqueSafeLoader)
    except ValidationError:
        raise
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        location = " at line {}".format(mark.line + 2) if mark else ""
        raise ValidationError("invalid or unsafe YAML" + location) from None
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise ValidationError("invalid YAML value or timestamp") from None
    if not isinstance(front, dict):
        raise ValidationError("front matter must be a YAML mapping")
    return {key.casefold(): value for key, value in front.items()}, "".join(lines[end + 1:])


def split(path):
    return parse_front_matter(pathlib.Path(path).read_text(encoding="utf-8"))


def parse_timestamp(value):
    """Require a real ISO datetime with an explicit UTC offset (Python 3.9)."""
    try:
        result = value if isinstance(value, datetime) else datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError
        return result
    except (ValueError, TypeError, AttributeError, OverflowError):
        raise ValidationError("must be a valid ISO timestamp with a timezone (e.g. 2026-11-30T12:00:00+08:00)") from None


def display_width(text):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def summary_errors(path, front):
    summary = front.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        return [f"{path}: missing nonempty text summary"]
    width = display_width(summary)
    return [f"{path}: summary width {width} > {SUMMARY_WIDTH}"] if width > SUMMARY_WIDTH else []


def validate_front_matter(path, front, is_post, clock, content_root, check_future=True):
    errors = []
    if not isinstance(front.get("title"), str) or not front["title"].strip():
        errors.append(f"{path}: title must be nonempty text")
    if "url" in front:
        errors.append(f"{path}: fixed front matter url is prohibited; use Hugo's language paths")
    if is_post:
        errors.extend(summary_errors(path, front))
        if "date" not in front:
            errors.append(f"{path}: posts require an explicit date with a timezone")
    dates = {}
    for key in ("date", "publishdate", "expirydate", "lastmod"):
        if key in front:
            try:
                dates[key] = parse_timestamp(front[key])
            except ValidationError as exc:
                errors.append(f"{path}: {key} {exc}")
    for key in ("draft", "scheduled"):
        if key in front and type(front[key]) is not bool:
            errors.append(f"{path}: {key} must be a YAML boolean")
    publish = dates.get("publishdate", dates.get("date"))
    if check_future and publish and publish > clock and front.get("draft") is not True and front.get("scheduled") is not True:
        errors.append(f"{path}: future nondraft publication; set draft: true or explicitly scheduled: true")
    for key in ("tags", "series", "aliases"):
        if key not in front:
            continue
        values = front[key]
        if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
            errors.append(f"{path}: {key} must be a list of nonempty strings")
            continue
        if len(values) != len(set(values)):
            errors.append(f"{path}: {key} must be duplicate-free")
        if key == "tags" and any(v != v.lower() for v in values):
            errors.append(f"{path}: tags must be lowercase")
        if key == "series":
            for value in values:
                # No traversal or absolute paths masquerading as taxonomy keys.
                if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", value) or not all(
                    (content_root / "series" / value / name).is_file()
                    for name in ("_index.md", "_index.en.md")
                ):
                    errors.append(f"{path}: series requires defined bilingual content/series/<key>/_index pages")
    return errors


def _escaped(text, pos):
    start = pos
    while start and text[start - 1] == "\\":
        start -= 1
    return (pos - start) % 2 == 1


def _math_end(text, start, closing):
    pos = start
    while True:
        pos = text.find(closing, pos)
        if pos < 0:
            return None
        if not _escaped(text, pos):
            return pos
        pos += len(closing)


def _inline_math(state, silent):
    for opening, closing in (("$$", "$$"), ("\\[", "\\]"), ("\\(", "\\)"), ("$", "$")):
        if not state.src.startswith(opening, state.pos):
            continue
        end = _math_end(state.src, state.pos + len(opening), closing)
        if end is None or end == state.pos + len(opening):
            return False
        if not silent:
            token = state.push("hugo_math", "math", 0)
            token.markup = opening
            token.content = state.src[state.pos + len(opening):end]
        state.pos = end + len(closing)
        return True
    return False


def _math_text(state, silent):
    # Reuse CommonMark's text rule, adding '$' as a terminator locally. Inline
    # code is still handled by the parser's backtick rule before math is read.
    start = state.pos
    if not markdown_text(state, True):
        return False
    dollar = state.src.find("$", start, state.pos)
    if dollar >= 0:
        state.pos = dollar
    if state.pos == start:
        return False
    if not silent:
        state.pending += state.src[start:state.pos]
    return True


def _block_math(state, start_line, end_line, silent):
    if state.is_code_block(start_line):
        return False
    start = state.bMarks[start_line] + state.tShift[start_line]
    opening = next((d for d in ("$$", "\\[") if state.src.startswith(d, start)), None)
    if opening is None:
        return False
    closing = "$$" if opening == "$$" else "\\]"
    # Use the parser's de-indented lines so quoted/list math and blank lines
    # remain one expression and Markdown never interprets TeX as links/code.
    body = state.getLines(start_line, end_line, state.blkIndent, False)
    body = body.lstrip(" \t")
    end = _math_end(body, len(opening), closing)
    if end is None:
        return False
    used = body[:end + len(closing)].count("\n") + 1
    if body[end + len(closing):].split("\n", 1)[0].strip():
        return False  # A formula followed by prose is parsed inline instead.
    if silent:
        return True
    token = state.push("hugo_math", "math", 0)
    token.markup = opening
    token.content = body[len(opening):end]
    state.line = start_line + used
    token.map = [start_line, state.line]
    return True


def normalize_math(text):
    """Permit translated \\text{labels}; preserve all other source TeX."""
    # Balanced braces permit formatting inside a translated label. Commands
    # such as \\texttt and \\text without braces are kept intact.
    def replace(match):
        start = match.end()
        depth, pos = 1, start
        while pos < len(text) and depth:
            if not _escaped(text, pos):
                depth += (text[pos] == "{") - (text[pos] == "}")
            pos += 1
        return pos if depth == 0 else None
    result, pos = [], 0
    for match in re.finditer(r"\\text\s*\{", text):
        if match.start() < pos or _escaped(text, match.start()):
            continue
        end = replace(match)
        if end is not None:
            result.extend((text[pos:match.start()], r"\text{}"))
            pos = end
    return "".join(result) + text[pos:]


@dataclass
class MarkdownStructure:
    headings: list
    code_blocks: list
    inline_code: Counter
    math: list
    links: list


def parse_markdown(body):
    """Read headings, code, math and resolved link/image destinations via AST."""
    md = MarkdownIt("commonmark")
    md.inline.ruler.before("escape", "hugo_math", _inline_math)
    md.inline.ruler.at("text", _math_text)
    md.block.ruler.before("fence", "hugo_math", _block_math, {"alt": ["paragraph", "reference", "blockquote", "list"]})
    result = MarkdownStructure([], [], Counter(), [], [])
    def visit(tokens):
        for token in tokens:
            if token.type == "heading_open":
                result.headings.append(token.tag)
            elif token.type in ("fence", "code_block"):
                language = token.info.strip().split(None, 1)[0] if token.info.strip() else ""
                result.code_blocks.append((language, token.content))
            elif token.type == "code_inline":
                result.inline_code[token.content] += 1
            elif token.type == "hugo_math":
                result.math.append((token.markup, normalize_math(token.content)))
            elif token.type in ("link_open", "image"):
                result.links.append(("image" if token.type == "image" else "link", token.attrGet("src" if token.type == "image" else "href")))
            if token.children:
                visit(token.children)
    visit(md.parse(body))
    return result


def _local_parts(destination):
    try:
        parts = urlsplit(destination)
    except ValueError:
        return None
    if parts.netloc and parts.netloc.casefold() != urlsplit(SITE).netloc:
        return None
    if parts.scheme and parts.scheme not in ("http", "https"):
        return None
    return parts


def normalize_destination(destination):
    parts = _local_parts(destination)
    if parts is None:
        return destination
    path = unquote(parts.path)
    if path == "/en":
        path = "/"
    elif path.startswith("/en/"):
        path = path[3:]
    if path.endswith(".en.md"):
        path = path[:-6] + ".md"
    # Heading fragments translate along with prose. Preserve external anchors
    # and all queries, but compare local pages/assets independent of fragments.
    return urlunsplit(("", "", path, parts.query, ""))


def routing_errors(path, language, destinations):
    errors = []
    for kind, destination in destinations:
        if kind == "image":  # Static image assets are shared across languages.
            continue
        parts = _local_parts(destination)
        if parts is None:
            continue
        route = unquote(parts.path)
        if language == "zh" and (route == "/en" or route.startswith("/en/") or route.endswith(".en.md")):
            errors.append(f"{path}: Chinese page links to an English page")
        elif language == "en":
            shared_report = route.startswith("/reports/") and route != "/reports/"
            translated_route = route == "/" or any(route == "/" + name or route.startswith("/" + name + "/") for name in ("posts", "about", "archives", "search", "series", "tags", "reports", "faq"))
            if (translated_route and not shared_report) or (route.endswith(".md") and not route.endswith(".en.md")):
                errors.append(f"{path}: English page links to a Chinese page")
    return errors


def _metadata(front):
    result = {key: value for key, value in front.items() if key not in TRANSLATED_KEYS}
    for key in ("draft", "scheduled"):
        result.setdefault(key, False)
    if isinstance(result.get("aliases"), list) and all(isinstance(v, str) for v in result["aliases"]):
        result["aliases"] = sorted(normalize_destination(v) for v in result["aliases"])
    for key in ("date", "publishdate", "expirydate", "lastmod"):
        if key in result:
            try:
                result[key] = parse_timestamp(result[key])
            except ValidationError:
                pass  # Individual validation reports the invalid value.
    return result


@dataclass
class ContentPage:
    path: pathlib.Path
    front: dict
    body: str
    is_post: bool


def _body_unpaired(path):
    return path.name in UNPAIRED_BODY_PAGES and path.parent.name == "content"


def compare_documents(zh, en):
    errors = []
    unpaired = _body_unpaired(zh.path)
    zmeta, emeta = _metadata(zh.front), _metadata(en.front)
    if unpaired:
        for key in UNPAIRED_FRONT_MATTER:
            zmeta.pop(key, None)
            emeta.pop(key, None)
    try:
        for key in sorted(zmeta.keys() | emeta.keys()):
            if key not in zmeta or key not in emeta or zmeta[key] != emeta[key]:
                errors.append(f"{zh.path}: front matter field '{key}' differs between languages")
    except RecursionError:
        errors.append(f"{zh.path}: recursive YAML metadata cannot be compared")
    z, e = parse_markdown(zh.body), parse_markdown(en.body)
    if not unpaired:
        for field, diagnostic in (("headings", "heading structure"), ("code_blocks", "code block language/content"), ("inline_code", "inline code content"), ("math", "math source")):
            if getattr(z, field) != getattr(e, field):
                errors.append(f"{zh.path}: {diagnostic} differs between languages")
        if Counter((kind, normalize_destination(url)) for kind, url in z.links) != Counter((kind, normalize_destination(url)) for kind, url in e.links):
            errors.append(f"{zh.path}: resolved link/image destinations differ between languages")
    errors.extend(routing_errors(zh.path, "zh", z.links))
    errors.extend(routing_errors(en.path, "en", e.links))
    return errors


def compare(zh, en):
    """Compatibility helper for callers comparing two source files."""
    paths = [pathlib.Path(p).resolve() for p in (zh, en)]
    root = next((p for p in paths[0].parents if p.name == "content"), paths[0].parent.parent)
    pages = [ContentPage(p, *split(p), "posts" in p.relative_to(root).parts[:-1] and not p.name.startswith("_index")) for p in paths]
    clock = datetime.now(timezone.utc)
    return [error for page in pages for error in validate_front_matter(page.path, page.front, page.is_post, clock, root)] + compare_documents(*pages)


def validate_content(root, clock, content_root=None, check_future=True):
    root = pathlib.Path(root).resolve()
    clock = parse_timestamp(clock)
    if content_root is None:
        content_root = next((p for p in (root, *root.parents) if p.name == "content"), root)
    content_root = pathlib.Path(content_root).resolve()
    errors, pages, pairs = [], {}, {}
    if not root.is_dir():
        return {}, [f"{root}: content directory does not exist"]
    paths = sorted(root.rglob("*.md"))
    if not paths:
        return {}, [f"{root}: no Markdown content found"]
    for path in paths:
        english = path.name.endswith(".en.md")
        zh = path.with_name(path.name[:-6] + ".md") if english else path
        pairs.setdefault(zh, {})["en" if english else "zh"] = path
        try:
            front, body = split(path)
            is_post = path.relative_to(content_root).parts[0] == "posts" and not path.name.startswith("_index.")
            page = ContentPage(path, front, body, is_post)
            pages[path] = page
            errors.extend(validate_front_matter(path, front, is_post, clock, content_root, check_future))
        except (ValidationError, OSError, UnicodeError) as exc:
            message = str(exc) if isinstance(exc, ValidationError) else "cannot read UTF-8 content"
            errors.append(f"{path}: {message}")
    for zh, pair in pairs.items():
        if len(pair) != 2:
            missing = zh if "zh" not in pair else zh.with_name(zh.stem + ".en.md")
            errors.append(f"{missing}: missing translated pair")
        elif all(path in pages for path in pair.values()):
            errors.extend(compare_documents(pages[pair["zh"]], pages[pair["en"]]))
    return pages, errors


def parse_hugo_csv(text):
    reader = csv.DictReader(io.StringIO(text))
    required = {"path", "date", "publishDate", "expiryDate", "draft", "permalink"}
    if not reader.fieldnames or not required.issubset(reader.fieldnames):
        raise ValidationError("Hugo list all did not return the required CSV columns")
    rows = list(reader)
    if any(None in row or any(row.get(key) is None for key in required) for row in rows):
        raise ValidationError("Hugo list all returned malformed CSV rows")
    return rows


def hugo_rows(executable, source, clock):
    command = [str(executable), "list", "all", "--source",
               str(pathlib.Path(source).resolve()), "--clock",
               parse_timestamp(clock).isoformat()]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except (OSError, UnicodeError):
        raise ValidationError("cannot execute Hugo; provide its executable with --hugo") from None
    if result.returncode:
        raise ValidationError(f"Hugo list all failed (exit {result.returncode}); inspect the build locally")
    return parse_hugo_csv(result.stdout)


def publication_errors(pages, rows, public, source, clock):
    """Verify native eligibility/permalinks against HTML without guessing slugs."""
    public, source = pathlib.Path(public).resolve(), pathlib.Path(source).resolve()
    clock = parse_timestamp(clock)
    errors, native, urls = [], {}, {}
    for row in rows:
        path = pathlib.Path(row["path"])
        path = (source / path).resolve() if not path.is_absolute() else path.resolve()
        if path in native:
            errors.append(f"{path}: duplicate source row in Hugo list all")
        native[path] = row
    for path, page in pages.items():
        row = native.get(path)
        if row is None:
            errors.append(f"{path}: source missing from Hugo list all; check content discovery/build settings")
            continue
        try:
            publish = parse_timestamp(row["publishDate"])
            expiry = parse_timestamp(row["expiryDate"])
            if row["draft"] not in ("true", "false"):
                raise ValidationError("native draft must be true or false")
            if page.is_post and publish == ZERO_DATE:
                raise ValidationError("post has no effective publishDate")
        except ValidationError as exc:
            errors.append(f"{path}: invalid native publication metadata: {exc}")
            continue
        if row["draft"] == "false" and publish > clock and page.front.get("scheduled") is not True:
            errors.append(f"{path}: native effective publishDate is future; set draft: true or explicitly scheduled: true")
        if row["draft"] == "true" or publish > clock or (expiry != ZERO_DATE and expiry <= clock):
            continue
        try:
            parts = urlsplit(row["permalink"])
            if not parts.path.startswith("/"):
                raise ValueError
            target = (public / unquote(parts.path).lstrip("/")).resolve()
            if not target.is_relative_to(public):
                raise ValueError
        except ValueError:
            errors.append(f"{path}: invalid native permalink")
            continue
        if parts.path.endswith("/") or target.is_dir():
            target /= "index.html"
        if target in urls:
            errors.append(f"{path}: native publication URL collides with {urls[target]}")
        urls[target] = path
        if target.suffix != ".html" or not target.is_file():
            errors.append(f"{path}: missing published HTML at {target.relative_to(public)}")
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", nargs="?", help="content tree (default: <source>/content)")
    parser.add_argument("--clock", help="fixed aware ISO timestamp; defaults to current UTC time")
    parser.add_argument("--public", type=pathlib.Path, help="built HTML directory; enables native publication checks")
    parser.add_argument("--hugo", default="hugo", help="Hugo executable (used with --public)")
    parser.add_argument("--source", type=pathlib.Path, default=pathlib.Path.cwd(), help="Hugo repository root")
    args = parser.parse_args(argv)
    try:
        clock = parse_timestamp(args.clock) if args.clock else datetime.now(timezone.utc)
        root = pathlib.Path(args.root) if args.root else args.source / "content"
        # With --public, effective dates/drafts (including cascade) come from
        # Hugo below. Do not reject an inherited draft using only local fields.
        pages, errors = validate_content(root, clock, check_future=args.public is None)
        if args.public is not None and not errors:
            errors.extend(publication_errors(pages, hugo_rows(args.hugo, args.source, clock), args.public, args.source, clock))
    except (ValidationError, csv.Error) as exc:
        errors = [str(exc)]
    if errors:
        for error in errors:
            print("FAIL " + error)
        return 1
    suffix = ", native publication HTML present and URLs unique" if args.public is not None else ""
    print(f"OK   {len(pages) // 2} pairs: source metadata and structure valid{suffix}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
