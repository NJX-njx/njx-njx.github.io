#!/usr/bin/env python3
"""Validate generated HTML, resources, search, reports, translations and RSS."""
import argparse
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import quote, unquote, urljoin, urlsplit
import xml.etree.ElementTree as ET

import yaml

from check_posts import hugo_rows, parse_front_matter, parse_markdown, parse_timestamp
from site_html import Document, css_urls

SITE = "https://njx-njx.github.io"
RSS_CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
SEARCH_FIELDS = {"title", "section", "summary", "content", "permalink", "anchor", "date"}


def fold_keys(value):
    """Hugo treats configuration and front-matter parameter names case-insensitively."""
    if isinstance(value, dict):
        return {str(key).lower(): fold_keys(item) for key, item in value.items()}
    if isinstance(value, list):
        return [fold_keys(item) for item in value]
    return value


def page_url(public, file, site):
    path = file.relative_to(public).as_posix()
    if path.endswith("index.html"):
        path = path[:-len("index.html")]
    return urljoin(site.rstrip("/") + "/", path)


def local_target(public, address):
    path = unquote(urlsplit(address).path)
    target = public / path.lstrip("/")
    if path.endswith("/") or target.is_dir():
        target = target / "index.html"
    if not target.resolve().is_relative_to(public.resolve()):
        raise ValueError("address escapes the build directory")
    return target


def normalized_url(value, base):
    parsed = urlsplit(urljoin(base, value))
    return parsed._replace(fragment="", query="").geturl()


def reference_errors(public, documents, base, reference, site, fragments=True):
    if not reference or reference == "#":
        return []
    address = urljoin(base, reference)
    parts = urlsplit(address)
    origin = urlsplit(site)
    if parts.scheme not in ("http", "https") or (parts.scheme, parts.netloc) != (origin.scheme, origin.netloc):
        return []
    try:
        target = local_target(public, address)
    except ValueError as error:
        return [str(error) + ": " + reference]
    if not target.is_file():
        return ["missing target " + reference]
    if fragments and parts.fragment and target.suffix == ".html":
        doc = documents.get(target)
        if doc is None:
            doc = Document(target.read_text(encoding="utf-8"))
        if unquote(parts.fragment) not in doc.ids:
            return ["missing anchor " + reference]
    return []


def inspect_html(public, site):
    documents = {}
    errors = []
    for file in sorted(public.rglob("*.html")):
        documents[file] = Document(file.read_text(encoding="utf-8"))
    if not documents:
        return {}, ["no generated HTML; run Hugo first"]
    for file, doc in documents.items():
        label = file.relative_to(public).as_posix()
        base = page_url(public, file, site)
        for identity, count in doc.ids.items():
            if count > 1:
                errors.append(f"{label}: duplicate id {identity!r} ({count})")
        for _, attr, reference in doc.references():
            errors.extend(f"{label}: {attr}: {error}" for error in
                          reference_errors(public, documents, base, reference, site))
        for node in doc.live_nodes:
            goto = node.attrs.get("data-goto", "")
            if re.fullmatch(r"#[\w-]+", goto) and goto[1:] not in doc.ids:
                errors.append(f"{label}: data-goto target missing: {goto}")
            if node.has_class("toc-toggle") and node.attrs.get("aria-controls") not in doc.ids:
                errors.append(f"{label}: TOC aria-controls target missing")
        if "post-toc" in doc.ids:
            tocs = [n for n in doc.live_nodes if n.has_class("toc")]
            toggles = [n for n in doc.live_nodes if n.has_class("toc-toggle")]
            if len(tocs) != 1 or len(toggles) != 1:
                errors.append(f"{label}: expected one TOC and one toggle")
    for file in sorted(public.rglob("*.css")):
        base = page_url(public, file, site)
        for url in css_urls(file.read_text(encoding="utf-8")):
            errors.extend(f"{file.relative_to(public)}: CSS: {error}" for error in
                          reference_errors(public, documents, base, url, site, fragments=False))
    return documents, errors


def search_errors(public, documents, site, pages=()):
    errors = []
    for language, index_name in (("zh", "index.json"), ("en", "en/index.json")):
        file = public / index_name
        try:
            records = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            errors.append(f"{index_name}: cannot read index: {error}")
            continue
        if not isinstance(records, list):
            errors.append(f"{index_name}: expected an array")
            continue
        seen = set()
        indexed = set()
        for number, record in enumerate(records):
            label = f"{index_name}[{number}]"
            if not isinstance(record, dict) or any(not isinstance(record.get(k), str) for k in SEARCH_FIELDS):
                errors.append(f"{label}: required fields must be strings")
                continue
            if not isinstance(record.get("tags"), list) or any(not isinstance(t, str) for t in record["tags"]):
                errors.append(f"{label}: tags must be a list of strings")
            url = record["permalink"]
            parts = urlsplit(url)
            origin = urlsplit(site)
            if (parts.scheme, parts.netloc) != (origin.scheme, origin.netloc):
                errors.append(f"{label}: permalink must use the site origin")
                continue
            if (parts.path.startswith("/en/")) != (language == "en"):
                errors.append(f"{label}: permalink belongs to another language")
            key = (url, record["anchor"])
            if key in seen:
                errors.append(f"{label}: duplicate page/anchor record")
            seen.add(key)
            indexed.add(normalized_url(url, site))
            address = url + ("#" + quote(record["anchor"], safe="") if record["anchor"] else "")
            errors.extend(f"{label}: {error}" for error in
                          reference_errors(public, documents, site + "/", address, site))
        for page in pages:
            if (page["lang"] == language and page["section"] == "posts" and page["kind"] == "page"
                    and not page["front"].get("searchhidden", False)):
                if page["body"].strip() and page["url"] not in indexed:
                    errors.append(f"{index_name}: published article missing from index: {page['url']}")
    for file, doc in documents.items():
        for box in (n for n in doc.nodes if n.attrs.get("id") == "searchbox"):
            language = "en" if urlsplit(page_url(public, file, site)).path.startswith("/en/") else "zh"
            expected = "/en/index.json" if language == "en" else "/index.json"
            if normalized_url(box.attrs.get("data-index", ""), page_url(public, file, site)) != urljoin(site + "/", expected):
                errors.append(f"{file.relative_to(public)}: incorrect language search index")
            scripts = [urlsplit(n.attrs.get("src", "")).path for n in doc.scripts if n.attrs.get("src")]
            if sum("site-search." in p for p in scripts) != 1 or any("fastsearch" in p.lower() for p in scripts):
                errors.append(f"{file.relative_to(public)}: expected only one custom search script")
    return errors


def javascript_errors(code, label, module=False, node="node"):
    if module:
        command = [node, "--check", "--input-type=module"]
    else:
        # Compile browser classic Script grammar, without executing code.
        # Node --check alone uses CommonJS and accepts top-level return.
        compiler = ("const fs=require('node:fs'),vm=require('node:vm');"
                    "try{new vm.Script(fs.readFileSync(0,'utf8'));}"
                    "catch(e){console.error(e.name+': '+e.message);process.exitCode=1;}")
        command = [node, "-e", compiler]
    result = subprocess.run(command, input=code, capture_output=True, text=True)
    if result.returncode:
        return [f"{label}: invalid JavaScript\n{result.stderr.strip()}"]
    return []


def report_errors(public, documents, site, pages, syntax=True):
    errors = []
    reports = {local_target(public, p["url"]): p for p in pages
               if p["section"] == "reports" and p["kind"] == "page"}
    published = set(public.glob("reports/*/index.html")) | set(public.glob("en/reports/*/index.html"))
    articles = {(p["key"], p["lang"]): p for p in pages if p["section"] == "posts" and p["kind"] == "page"}
    for unexpected in sorted(published - reports.keys()):
        errors.append(f"{unexpected.relative_to(public)}: published report has no Hugo source page")
    for asset in ("reports/report.css", "reports/report.js"):
        if reports and not (public / asset).is_file():
            errors.append(f"missing {asset}")
    for report, page in reports.items():
        slug = Path(page["key"]).parent.name
        label = report.relative_to(public).as_posix()
        url = page["url"]
        if page["lang"] != "zh" or urlsplit(url).path != f"/reports/{slug}/":
            errors.append(f"{label}: report detail must use its Chinese /reports/<slug>/ permalink")
        if report not in documents:
            errors.append(f"{label}: missing published report")
            continue
        doc = documents[report]
        nodes = doc.live_nodes
        css = [n for n in doc.nodes if n.tag == "link" and "stylesheet" in n.attrs.get("rel", "").split()
               and normalized_url(n.attrs.get("href", ""), url) == site + "/reports/report.css"]
        boot = [n for n in doc.scripts if normalized_url(n.attrs.get("src", ""), url) == site + "/reports/report.js"]
        if len(css) != 1 or len(boot) != 1:
            errors.append(f"{label}: must load shared CSS and JS exactly once")
        elif (css[0].order > boot[0].order or any(k in boot[0].attrs for k in ("async", "defer"))
              or not boot[0].classic_script or not boot[0].within(lambda n: n.tag == "head")):
            errors.append(f"{label}: shared CSS must precede synchronous classic report.js in head")
        elif any(n.order < boot[0].order for n in doc.scripts):
            errors.append(f"{label}: report.js must precede executable report scripts")
        headers = [n for n in nodes if n.tag == "header" and n.attrs.get("id") == "njx-bar"]
        if len(headers) != 1 or doc.ids.get("njx-bar") != 1:
            errors.append(f"{label}: expected one report site header")
        if sum(n.tag == "main" for n in nodes) != 1:
            errors.append(f"{label}: expected one report main element")
        if not any(n.tag == "meta" and n.attrs.get("name") == "viewport"
                   and "width=device-width" in n.attrs.get("content", "") for n in doc.nodes):
            errors.append(f"{label}: missing device-width viewport")
        og = [n.attrs.get("content", "") for n in doc.nodes if n.tag == "meta" and n.attrs.get("property") == "og:url"]
        if og != [url]:
            errors.append(f"{label}: og:url must identify this report")
        if headers:
            links = {normalized_url(n.attrs.get("href", ""), url) for n in nodes
                     if n.tag == "a" and n.within(lambda parent: parent is headers[0])}
            if site + "/reports/" not in links:
                errors.append(f"{label}: missing report listing link in site header")
        for language in ("zh", "en"):
            article = (articles.get((f"content/posts/{slug}.md", language)) or
                       articles.get((f"content/posts/{slug}/index.md", language)))
            post = local_target(public, article["url"]) if article else None
            if post not in documents:
                errors.append(f"{label}: no companion article for {language}")
                continue
            post_url = article["url"]
            if headers and post_url not in links:
                errors.append(f"{label}: missing companion article link in site header: {post.relative_to(public)}")
            post_links = {normalized_url(value, post_url) for _, attr, value in documents[post].references() if attr == "href"}
            if url not in post_links:
                errors.append(f"{label}: companion article does not link to report: {post.relative_to(public)}")
        if syntax:
            for number, script in enumerate(doc.scripts):
                if not script.attrs.get("src"):
                    errors.extend(javascript_errors(script.text, f"{label} script {number + 1}",
                                                     script.attrs.get("type", "").strip().lower() == "module"))
    report_urls = {p["url"] for p in reports.values()}
    for language in ("", "en/"):
        listing = public / f"{language}reports/index.html"
        if listing not in documents:
            errors.append(f"missing {listing.relative_to(public)}")
            continue
        links = [normalized_url(n.attrs.get("href", ""), page_url(public, listing, site))
                 for n in documents[listing].nodes if n.tag == "a" and n.has_class("entry-link")]
        if len(links) != len(set(links)) or set(links) != report_urls:
            errors.append(f"{listing.relative_to(public)}: report cards do not match the report collection")
    if syntax and (public / "reports/report.js").is_file():
        errors.extend(javascript_errors((public / "reports/report.js").read_text(), "reports/report.js"))
    return errors


def read_pages(source, hugo, clock):
    """Read effective paths/dates from Hugo instead of guessing bundle routes."""
    pages = []
    now = parse_timestamp(clock)
    for row in hugo_rows(hugo, source, now):
        published = parse_timestamp(row["publishDate"])
        expired = parse_timestamp(row["expiryDate"])
        if row["draft"] == "true" or published > now or (expired.year != 1 and expired <= now):
            continue
        file = source / row["path"]
        text = file.read_text(encoding="utf-8")
        front, body = parse_front_matter(text)
        pages.append({"url": normalized_url(row["permalink"], row["permalink"]),
                      "lang": "en" if file.stem.endswith(".en") else "zh",
                      "key": re.sub(r"\.en(\.(?:md|html))$", r"\1", row["path"]),
                      "section": row["section"], "kind": row["kind"],
                      "front": front, "body": body})
    return pages


def article_reader_errors(public, documents, pages):
    """Check reader wiring; generic HTML checks already own IDs and broken links."""
    articles = {local_target(public, p["url"]) for p in pages
                if p["section"] == "posts" and p["kind"] == "page"}
    errors = []
    for file, doc in documents.items():
        label = file.relative_to(public).as_posix()
        nodes = doc.live_nodes
        roots = [n for n in nodes if "data-article-reader" in n.attrs]
        contents = [n for n in nodes if "data-article-content" in n.attrs]
        tocs = [n for n in nodes if "data-article-toc" in n.attrs]
        notes = [n for n in nodes if n.has_class("article-note") or "data-article-note-ref" in n.attrs]
        styles = [n for n in nodes if n.tag == "link" and "stylesheet" in n.attrs.get("rel", "").split()
                  and re.fullmatch(r"article-reader(?:\.[^.]+)*\.css", Path(urlsplit(n.attrs.get("href", "")).path).name)]
        scripts = [n for n in doc.scripts
                   if re.fullmatch(r"article-reader(?:\.[^.]+)*\.js", Path(urlsplit(n.attrs.get("src", "")).path).name)]
        if file not in articles:
            if roots or contents or tocs or notes or styles or scripts:
                errors.append(f"{label}: article reader components/assets are only allowed on regular post pages")
            continue
        if len(styles) != 1 or len(scripts) != 1:
            errors.append(f"{label}: article reader must load its stylesheet and script exactly once")
        if any(n.within(lambda p: p.tag == "head") and
               ("async" in n.attrs or (n.classic_script and "defer" not in n.attrs)) for n in scripts):
            errors.append(f"{label}: article reader script in head must wait for the document to be parsed")
        if len(roots) != 1:
            errors.append(f"{label}: expected one article reader root")
            continue
        root = roots[0]
        # The native template omits the content container for an empty article.
        rendered = any(n.has_class("post-content") and n.within(lambda p: p is root) for n in nodes)
        if len(contents) > 1 or (not contents and (rendered or tocs or notes)) or any(
                not n.within(lambda p: p is root) for n in contents):
            errors.append(f"{label}: expected one article content container inside the reader")
            continue
        content = contents[0] if contents else None
        if len(tocs) > 1 or bool(tocs) != ("data-has-toc" in root.attrs):
            errors.append(f"{label}: article reader TOC presence must match data-has-toc")
        ids = {n.attrs["id"]: n for n in nodes if n.attrs.get("id")}
        for toc in tocs:
            lists = [n for n in nodes if "data-reader-list" in n.attrs and n.within(lambda p: p is toc)]
            scrolls = [n for n in nodes if "data-reader-scroll" in n.attrs and n.within(lambda p: p is toc)]
            summary = [n for n in nodes if n.tag == "summary" and n.parent is toc]
            if (not toc.within(lambda p: p is root) or toc.tag != "details" or len(summary) != 1
                    or len(lists) != 1 or len(scrolls) != 1
                    or not lists[0].within(lambda p: p is scrolls[0])):
                errors.append(f"{label}: article TOC needs details/summary and a list inside its scroll container")
            links = [n for n in nodes if n.tag == "a" and n.within(lambda p: p is toc)]
            if not links:
                errors.append(f"{label}: article TOC must contain heading links")
            for link in links:
                href = link.attrs.get("href", "")
                if not href.startswith("#") or not href[1:]:
                    errors.append(f"{label}: article TOC links must use nonempty local heading fragments: {href!r}")
                    continue
                target = ids.get(unquote(href[1:]))
                if target is not None and (target.tag not in {"h2", "h3", "h4"}
                                          or not target.within(lambda p: p is content)):
                    errors.append(f"{label}: article TOC target must be an H2–H4 heading inside article content: {href}")
                item = link.parent
                if len(lists) == 1 and (item is None or item.tag != "li" or item.parent is None
                                       or item.parent.tag != "ol" or not item.within(lambda p: p is lists[0])):
                    errors.append(f"{label}: article TOC heading links must belong to ordered list items")
        for note in notes:
            reference = note.attrs.get("data-article-note-ref", "")
            target = ids.get(reference)
            if (not note.within(lambda p: p is content) or target is None
                    or not target.within(lambda p: p is content) or target is note
                    or target.within(lambda p: p is note)):
                errors.append(f"{label}: sidenote reference must identify an element in article content outside the note: {reference!r}")
            backs = [n for n in nodes if n.tag == "a" and n.has_class("article-note-back")
                     and n.within(lambda p: p is note)]
            if not backs or any(not n.attrs.get("href", "").startswith("#")
                                or unquote(n.attrs["href"][1:]) != reference for n in backs):
                errors.append(f"{label}: sidenote return link must match its declared reference: {reference!r}")
    return errors


def page_contract_errors(public, documents, site, pages, config):
    errors = []
    pairs = {(p["key"], p["lang"]): p for p in pages}
    # Both article languages link to the same Chinese report detail.
    languages = {p["url"]: p["lang"] for p in pages
                 if not (p["section"] == "reports" and p["kind"] == "page")}
    for page in pages:
        target = local_target(public, page["url"])
        if target not in documents:
            errors.append("missing published page " + page["url"])
            continue
        doc = documents[target]
        label = target.relative_to(public).as_posix()
        html = [n for n in doc.nodes if n.tag == "html"]
        if len(html) != 1 or html[0].attrs.get("lang", "").lower().split("-")[0] != page["lang"]:
            errors.append(f"{label}: incorrect document language")
        other_language = "en" if page["lang"] == "zh" else "zh"
        other = pairs.get((page["key"], other_language))
        if other:
            links = [n for n in doc.nodes if n.tag == "a" and n.attrs.get("hreflang") == other_language
                     and n.within(lambda p: p.has_class("lang-menu"))]
            if len(links) != 1 or normalized_url(links[0].attrs.get("href", ""), page["url"]) != other["url"]:
                errors.append(f"{label}: language switch must point to the paired page")
        canonical = [n.attrs.get("href", "") for n in doc.nodes if n.tag == "link" and "canonical" in n.attrs.get("rel", "").split()]
        expected = page["front"].get("canonicalurl") or page["url"]
        if canonical != [expected]:
            errors.append(f"{label}: canonical URL does not match the page")
        if page["section"] == "reports" and page["kind"] == "page":
            continue  # The report body is HTML and has its own checks.
        structure = parse_markdown(page["body"])
        rendered_links = {unquote(n.attrs.get("href", "")) for n in doc.nodes
                          if n.tag == "a" and n.within(lambda p: p.has_class("post-content"))}
        for kind, destination in structure.links:
            if kind == "link" and urlsplit(destination).scheme in ("http", "https", "mailto"):
                if unquote(destination) not in rendered_links:
                    errors.append(f"{label}: source link missing from rendered body")
        if page["section"] == "posts" and page["kind"] == "page":
            has_math = bool(structure.math)
            if has_math:
                if not any(n.tag == "math" for n in doc.nodes):
                    errors.append(f"{label}: expected build-time MathML")
                styles = [n for n in doc.nodes if n.tag == "link" and "katex" in n.attrs.get("href", "")
                          and "stylesheet" in n.attrs.get("rel", "").split()]
                if len(styles) != 1:
                    errors.append(f"{label}: expected one KaTeX stylesheet")
            if any("katex" in n.attrs.get("src", "") or "auto-render" in n.attrs.get("src", "") for n in doc.scripts):
                errors.append(f"{label}: unexpected client-side math renderer")
        for node in doc.nodes:
            if node.tag == "a" and node.within(lambda p: p.attrs.get("id") == "menu") and not node.text.strip():
                errors.append(f"{label}: empty navigation label")
            if node.tag == "a" and node.within(lambda p: p.has_class("post-content")):
                linked = normalized_url(node.attrs.get("href", ""), page["url"])
                if linked in languages and languages[linked] != page["lang"]:
                    errors.append(f"{label}: body link points to another language")
    if config:
        if config.get("defaultcontentlanguage") != "zh" or config.get("defaultcontentlanguageinsubdir", False):
            errors.append("site config must keep Chinese at / and English at /en/")
        if not {"zh", "en"}.issubset(config.get("languages", {})):
            errors.append("site config must define zh and en")
    return errors


def rss_errors(public, documents, site, pages=(), limit=-1):
    errors = []
    for lang, name in (("zh", "index.xml"), ("en", "en/index.xml")):
        try:
            feed = ET.parse(public / name).getroot()
        except (OSError, ET.ParseError) as error:
            errors.append(f"{name}: invalid RSS: {error}")
            continue
        if (feed.findtext("./channel/language") or "").lower().split("-")[0] != lang:
            errors.append(f"{name}: incorrect feed language")
        seen = set()
        for item in feed.findall("./channel/item"):
            link = item.findtext("link") or ""
            parts = urlsplit(link)
            origin = urlsplit(site)
            if (parts.scheme, parts.netloc) != (origin.scheme, origin.netloc):
                errors.append(f"{name}: item must use the site origin: {link}")
                continue
            if (parts.path.startswith("/en/")) != (lang == "en"):
                errors.append(f"{name}: item language mismatch: {link}")
            if link in seen or item.findtext("guid") != link:
                errors.append(f"{name}: duplicate or inconsistent item identity: {link}")
            seen.add(link)
            errors.extend(f"{name}: {error}" for error in reference_errors(public, documents, site + "/", link, site))
            if parts.path in ("/search/", "/en/search/", "/archives/", "/en/archives/"):
                errors.append(f"{name}: auxiliary Search/Archive page must not be in RSS")
            if re.match(r"^/(?:en/)?reports/.+", parts.path):
                errors.append(f"{name}: report details must not be in RSS")
            encoded = item.findtext(RSS_CONTENT) or ""
            if "/posts/" in parts.path:
                try:
                    date = parsedate_to_datetime(item.findtext("pubDate") or "")
                    if date.tzinfo is None:
                        raise ValueError("missing timezone")
                except (TypeError, ValueError):
                    errors.append(f"{name}: invalid article pubDate: {link}")
                if not encoded.strip():
                    errors.append(f"{name}: missing full article content: {link}")
                target = local_target(public, link)
                if target in documents and any(n.tag == "math" for n in documents[target].nodes):
                    if not any(n.tag == "math" for n in Document(encoded).nodes):
                        errors.append(f"{name}: article MathML missing: {link}")
            for _, attr, ref in Document(encoded).references():
                if attr != "href":
                    continue
                address = urljoin(link, ref)
                parsed = urlsplit(address)
                if (parsed.scheme, parsed.netloc) == (origin.scheme, origin.netloc):
                    if not urlsplit(ref).scheme:
                        errors.append(f"{name}: article site links must be absolute: {ref}")
                    errors.extend(f"{name}: {error}" for error in reference_errors(public, documents, link, ref, site))
        if limit < 1:
            for page in pages:
                if (page["lang"] == lang and page["section"] == "posts" and page["kind"] == "page"
                        and not page["front"].get("hiddeninrss", False)):
                    if page["url"] not in seen:
                        errors.append(f"{name}: published article missing from feed: {page['url']}")
    return errors


def check_site(public, site=SITE, pages=(), config=None, syntax=True):
    public = Path(public).resolve()
    site = site.rstrip("/")
    config = fold_keys(config or {})
    documents, errors = inspect_html(public, site)
    if not documents:
        return errors
    errors += search_errors(public, documents, site, pages)
    errors += report_errors(public, documents, site, pages, syntax)
    errors += article_reader_errors(public, documents, pages)
    errors += page_contract_errors(public, documents, site, pages, config)
    limit = config.get("services", {}).get("rss", {}).get("limit", -1)
    errors += rss_errors(public, documents, site, pages, limit)
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("public", nargs="?", default="public")
    parser.add_argument("--source", default=".")
    parser.add_argument("--clock", default=datetime.now(timezone.utc).isoformat())
    parser.add_argument("--hugo", default="hugo")
    args = parser.parse_args()
    try:
        source = Path(args.source).resolve()
        config = fold_keys(yaml.safe_load((source / "hugo.yaml").read_text(encoding="utf-8")))
        pages = read_pages(source, args.hugo, args.clock)
        errors = check_site(args.public, config["baseurl"], pages, config)
    except (OSError, ValueError, KeyError, yaml.YAMLError) as error:
        errors = [str(error)]
    if errors:
        print("\n".join(errors))
        return 1
    print("OK   HTML, resources, article reader, search, reports, translations and RSS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
