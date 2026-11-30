"""Small publishable fixtures and failures that the original checker missed."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_site import (SITE, RSS_CONTENT, article_reader_errors, check_site, inspect_html, javascript_errors,
                        page_contract_errors, report_errors, rss_errors, search_errors)
from site_html import Document


class SiteFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "public"
        self.root.mkdir()
        self.pages = []
        for language, prefix, other in (("zh", "", "en"), ("en", "en/", "zh")):
            url = SITE + f"/{prefix}posts/example/"
            other_url = SITE + ("/en/posts/example/" if other == "en" else "/posts/example/")
            post = (f'<html lang="{language}"><head><link rel="canonical" href="{url}">'
                    '<link rel="stylesheet" href="https://cdn.example.com/katex.min.css">'
                    '<link rel="stylesheet" href="/css/article-reader.min.fixture.css">'
                    '<script src="/js/article-reader.fixture.js" defer></script></head>'
                    f'<body id="top"><ul class="lang-menu"><li><a hreflang="{other}" href="{other_url}">'
                    'Translation</a></li></ul><ul id="menu"><li><a href="/reports/">Reports</a></li></ul>'
                    '<div data-article-reader><div class="post-content" data-article-content>'
                    '<h2 id="intro">Intro</h2><math><mi>x</mi></math>'
                    '<a href="#intro">Jump</a><a href="/reports/example/">Report</a>'
                    '</div></div></body></html>')
            self.write(f"{prefix}posts/example/index.html", post)
            self.write(f"{prefix}reports/index.html",
                       '<html><body><a class="entry-link" href="/reports/example/">Example</a></body></html>')
            self.write(f"{prefix}search/index.html",
                       f'<html><body><div id="searchbox" data-index="/{prefix}index.json"></div>'
                       '<script src="/js/site-search.fixture.js" defer></script></body></html>')
            self.write(f"{prefix}index.html", f'<html lang="{language}"><body id="top"></body></html>')
            self.write(f"{prefix}index.json", json.dumps([{
                "title": "Example", "section": "Intro", "summary": "Example",
                "content": "Example text", "tags": ["example"], "date": "2026-11-30",
                "permalink": url, "anchor": "intro",
            }]))
            self.pages.append({"url": url, "lang": language, "key": "content/posts/example.md",
                               "section": "posts", "kind": "page", "front": {},
                               "body": "## Intro\n$x=1$\n"})
            self.write(f"{prefix}index.xml", self.feed(language, url))
        self.write("js/site-search.fixture.js", "const fixture = 1;")
        self.write("css/article-reader.min.fixture.css", "/* reader fixture */")
        self.write("js/article-reader.fixture.js", "/* reader fixture */")
        self.write("reports/report.css", ":root { --paper: white; }")
        self.write("reports/report.js", "window.RC = function () { return 'white'; };")
        self.write("reports/example/index.html", self.report())
        self.pages.append({"url": SITE + "/reports/example/", "lang": "zh",
                           "key": "content/reports/example/index.html", "section": "reports",
                           "kind": "page", "front": {}, "body": "<section>Report</section>"})
        self.write("favicon-32x32.png", "fixture")
        self.write("apple-touch-icon.png", "fixture")

    def write(self, name, content):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")
        return file

    def replace(self, name, old, new):
        file = self.root / name
        self.assertIn(old, file.read_text())
        file.write_text(file.read_text().replace(old, new))

    def append(self, fragment):
        self.replace("index.html", "</body>", fragment + "</body>")

    def errors(self, syntax=False):
        return check_site(self.root, pages=self.pages, syntax=syntax)

    def assert_error(self, text, syntax=False):
        self.assertIn(text, "\n".join(self.errors(syntax)))

    @staticmethod
    def feed(language, url, encoded="<math><mi>x</mi></math>"):
        return (f'<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>'
                f'<language>{language}</language><item><title>Example</title><link>{url}</link>'
                f'<guid>{url}</guid><pubDate>Mon, 30 Nov 2026 00:00:00 +0000</pubDate>'
                f'<content:encoded><![CDATA[{encoded}]]></content:encoded></item></channel></rss>')

    @staticmethod
    def report():
        return ('<html lang="zh"><head><title>Example</title><meta name="viewport" content="width=device-width">'
                f'<link rel="canonical" href="{SITE}/reports/example/">'
                f'<meta property="og:url" content="{SITE}/reports/example/">'
                '<link rel="stylesheet" href="/reports/report.css">'
                '<script src="/reports/report.js"></script></head>'
                '<body><header id="njx-bar"><a href="/posts/example/">Article</a>'
                '<a href="/en/posts/example/" hreflang="en">English</a>'
                '<a href="/reports/">Reports</a></header>'
                '<main><section id="plot"></section><button data-goto="#plot">Plot</button></main>'
                '<script type="application/json">{"color":"#ffffff"}</script>'
                '<script type="text/javascript">const example = 1;</script></body></html>')

    def test_valid_complete_fixture(self):
        self.assertEqual([], self.errors())

    def test_reader_contract_runs_through_the_site_check(self):
        self.replace("posts/example/index.html", "data-article-content", "data-other-content")
        self.assert_error("expected one article content container inside the reader")

    def test_regional_language_tags_and_empty_canonical_override(self):
        self.replace("posts/example/index.html", 'lang="zh"', 'lang="zh-CN"')
        self.replace("en/posts/example/index.html", 'lang="en"', 'lang="en-GB"')
        self.replace("index.xml", "<language>zh</language>", "<language>zh-CN</language>")
        self.replace("en/index.xml", "<language>en</language>", "<language>en-GB</language>")
        self.pages[0]["front"]["canonicalurl"] = None
        self.assertEqual([], self.errors())

    def test_relative_and_local_fragment_failures(self):
        for fragment in ('<a href="absent/">Broken</a>', '<a href="#absent">Broken</a>'):
            with self.subTest(fragment=fragment):
                original = (self.root / "index.html").read_text()
                self.append(fragment)
                self.assert_error("missing")
                self.write("index.html", original)

    def test_missing_resource_attributes(self):
        for fragment in ('<img src="/absent.png">', '<script src="/absent.js"></script>',
                         '<video poster="/absent.png"></video>',
                         '<img srcset="/favicon-32x32.png 1x, /absent.png 2x">'):
            with self.subTest(fragment=fragment):
                original = (self.root / "index.html").read_text()
                self.append(fragment)
                self.assert_error("missing target")
                self.write("index.html", original)

    def test_data_urls_and_external_origins_are_not_local_files(self):
        self.append('<img srcset="data:image/png;base64,AAAA 1x, /favicon-32x32.png 2x">'
                    '<a href="https://njx-njx.github.io.example.com/absent/">External</a>')
        self.assertEqual([], self.errors())

    def test_css_relative_resources_and_comments(self):
        self.write("css/local.css", "/* url('ignored.png') */ .x { background:url('../absent.png'); }")
        self.assert_error("CSS: missing target")
        self.write("absent.png", "fixture")
        self.assertEqual([], self.errors())

    def test_css_strings_and_escapes_follow_css_token_semantics(self):
        self.write("css/local.css",
                   r'''.x::before {content:"url(/not-a-resource.png)";}
                   .x {background:url("../favicon\2d 32x32.png");}''')
        self.assertEqual([], self.errors())
        self.write("css/imported.css", '@import "absent.css";')
        self.assert_error("CSS: missing target")

    def test_redirect_target_is_checked(self):
        self.write("old/index.html", '<meta http-equiv="refresh" content="0; url=/absent/">')
        self.assert_error("refresh: missing target")

    def test_duplicate_ids_fail(self):
        self.append('<div id="top"></div>')
        self.assert_error("duplicate id")

    def test_script_strings_comments_and_templates_are_not_live_ids(self):
        self.append('<script>const markup = \'<div id="top">not DOM</div>\';</script>'
                    '<!-- <div id="top"></div> --><template><div id="top"></div></template>')
        self.assertEqual([], self.errors())

    def test_data_id_cannot_satisfy_an_anchor(self):
        self.append('<div data-id="fake"></div><a href="#fake">Broken</a>')
        self.assert_error("missing anchor")

    def test_static_goto_and_toc_controls(self):
        self.append('<button data-goto="#absent">Jump</button>'
                    '<button class="toc-toggle" aria-controls="absent">TOC</button>')
        self.assert_error("data-goto target missing")
        self.assert_error("TOC aria-controls target missing")

    def test_empty_anchor_still_requires_a_search_target(self):
        file = self.root / "index.json"
        records = json.loads(file.read_text())
        records[0].update(permalink=SITE + "/posts/absent/", anchor="")
        self.write("index.json", json.dumps(records))
        self.assert_error("index.json[0]: missing target")

    def test_search_schema_origin_language_and_duplicates(self):
        original = json.loads((self.root / "index.json").read_text())
        cases = [
            ([dict(original[0], content=1)], "required fields"),
            ([dict(original[0], tags="example")], "tags must"),
            ([dict(original[0], permalink="https://example.com/posts/example/")], "site origin"),
            ([dict(original[0], permalink=SITE + "/en/posts/example/")], "another language"),
            (original + original, "duplicate page/anchor"),
        ]
        for records, error in cases:
            with self.subTest(error=error):
                self.write("index.json", json.dumps(records))
                self.assert_error(error)
        self.write("index.json", json.dumps(original))

    def test_published_search_coverage_and_explicit_hidden_exception(self):
        self.write("index.json", "[]")
        self.assert_error("published article missing from index")
        self.pages[0]["front"]["searchhidden"] = True
        self.assertEqual([], self.errors())

    def test_wrong_language_search_script_binding(self):
        self.replace("en/search/index.html", 'data-index="/en/index.json"', 'data-index="/index.json"')
        self.assert_error("incorrect language search index")
        self.write("js/fastsearch.js", "const oldSearch = 1;")
        self.replace("search/index.html", "</body>", '<script src="/js/fastsearch.js"></script></body>')
        self.assert_error("expected only one custom search script")

    def test_missing_and_async_report_bootstrap(self):
        original = (self.root / "reports/example/index.html").read_text()
        for replacement in ("", '<script src="/reports/report.js" async></script>',
                            '<script src="/reports/report.js" defer></script>'):
            with self.subTest(replacement=replacement):
                self.write("reports/example/index.html",
                           original.replace('<script src="/reports/report.js"></script>', replacement))
                self.assert_error("report.js" if replacement else "shared CSS and JS")
        self.write("reports/example/index.html", original)

    def test_inline_script_cannot_run_before_theme_bootstrap(self):
        self.replace("reports/example/index.html", '<script src="/reports/report.js">',
                     '<script>const early = 1;</script><script src="/reports/report.js">')
        self.assert_error("must precede executable report scripts")

    def test_duplicate_report_assets_and_header(self):
        self.replace("reports/example/index.html", "</head>",
                     '<link rel="stylesheet" href="/reports/report.css"></head>')
        self.assert_error("shared CSS and JS exactly once")
        self.replace("reports/example/index.html", "</body>", '<header id="njx-bar"></header></body>')
        self.assert_error("expected one report site header")

    def test_report_collection_uses_native_pages(self):
        self.write("reports/unregistered/index.html", "<html><body>Extra report</body></html>")
        self.assert_error("published report has no Hugo source page")
        (self.root / "reports/example/index.html").unlink()
        self.assert_error("missing published report")

    def test_report_viewport_and_metadata(self):
        self.replace("reports/example/index.html", "width=device-width", "width=1200")
        self.assert_error("device-width viewport")
        self.replace("reports/example/index.html", f'content="{SITE}/reports/example/"',
                     f'content="{SITE}/reports/other/"')
        self.assert_error("og:url")

    def test_report_requires_main_and_chinese_permalink(self):
        self.replace("reports/example/index.html", "<main>", "<div>")
        self.replace("reports/example/index.html", "</main>", "</div>")
        self.assert_error("expected one report main element")
        self.pages[-1]["url"] = SITE + "/en/reports/example/"
        self.pages[-1]["lang"] = "en"
        self.assert_error("report detail must use its Chinese /reports/<slug>/ permalink")

    def test_report_collection_and_article_backlinks(self):
        self.replace("reports/example/index.html", 'href="/reports/"', 'href="/"')
        self.assert_error("missing report listing link in site header")
        self.replace("reports/example/index.html", 'href="/en/posts/example/"', 'href="/en/"')
        self.assert_error("missing companion article link in site header")
        self.replace("en/reports/index.html", 'class="entry-link"', 'class="other"')
        self.assert_error("report cards do not match")
        self.replace("en/posts/example/index.html", 'href="/reports/example/"', 'href="/reports/"')
        self.assert_error("companion article does not link")

    def test_report_detail_is_not_an_rss_item(self):
        self.write("index.xml", self.feed("zh", SITE + "/reports/example/"))
        self.assert_error("report details must not be in RSS")

    def test_report_companion_permalinks_come_from_hugo(self):
        for page, prefix in zip(self.pages[:2], ("", "en/")):
            old_path = f"{prefix}posts/example/"
            new_path = f"{prefix}posts/renamed/"
            self.write(new_path + "index.html", (self.root / (old_path + "index.html")).read_text())
            self.write(old_path + "index.html", f'<link rel="canonical" href="/{new_path}">')
            self.replace("reports/example/index.html", f'href="/{old_path}"', f'href="/{new_path}"')
            page["url"] = SITE + "/" + new_path
        documents, _ = inspect_html(self.root, SITE)
        self.assertEqual([], report_errors(self.root, documents, SITE, self.pages, syntax=False))

    @unittest.skipUnless(shutil.which("node"), "Node is required for syntax validation")
    def test_script_syntax_and_non_executable_data(self):
        self.assertEqual([], self.errors(syntax=True))
        self.replace("reports/example/index.html", "const example = 1;", "const example = ;")
        self.assert_error("invalid JavaScript", syntax=True)
        self.assertEqual([], javascript_errors("export const value = 1;", "module", module=True))

    @unittest.skipUnless(shutil.which("node"), "Node is required for syntax validation")
    def test_classic_script_uses_script_grammar_without_execution(self):
        self.assertIn("invalid JavaScript", "\n".join(javascript_errors("return;", "classic")))
        self.assertEqual([], javascript_errors("throw new Error('must not execute');", "classic"))
        self.assertEqual([], javascript_errors("document.getElementById('browser');", "classic"))

    def test_translation_switch_cannot_silently_return_home(self):
        self.replace("posts/example/index.html", 'href="' + SITE + '/en/posts/example/"',
                     'href="' + SITE + '/en/"')
        self.assert_error("language switch must point to the paired page")

    def test_raw_html_body_links_obey_page_language(self):
        self.replace("posts/example/index.html", "</body>",
                     f'<div class="post-content"><a href="{SITE}/en/posts/example/">Wrong</a></div></body>')
        self.assert_error("body link points to another language")

    def test_source_contact_link_must_survive_markdown_rendering(self):
        self.pages[0]["body"] += "\n[X](https://x.com/example)\n"
        self.assert_error("source link missing from rendered body")
        self.replace("posts/example/index.html", "</body>",
                     '<div class="post-content"><a href="https://x.com/example">X</a></div></body>')
        self.assertEqual([], self.errors())

    def test_math_output_and_stylesheet_are_required(self):
        self.replace("posts/example/index.html", "<math><mi>x</mi></math>", "<span>x</span>")
        self.assert_error("expected build-time MathML")
        self.replace("en/posts/example/index.html", "https://cdn.example.com/katex.min.css",
                     "https://cdn.example.com/other.css")
        self.assert_error("expected one KaTeX stylesheet")

    def test_code_examples_do_not_require_math_rendering(self):
        self.pages[0]["body"] = chr(96) + "$x=1$" + chr(96)
        self.replace("posts/example/index.html", "<math><mi>x</mi></math>", "<code>$x=1$</code>")
        self.assertEqual([], self.errors())

    def test_section_pages_are_not_articles(self):
        section = dict(self.pages[0], url=SITE + "/posts/", key="content/posts/_index.md",
                       kind="section", body="", front={})
        documents, _ = inspect_html(self.root, SITE)
        self.assertEqual([], rss_errors(self.root, documents, SITE, self.pages + [section]))

    def test_empty_navigation_labels_fail(self):
        self.replace("posts/example/index.html", '>Reports</a>', '></a>')
        self.assert_error("empty navigation label")

    def test_rss_auxiliary_pages_and_relative_article_links(self):
        self.write("index.xml", self.feed("zh", SITE + "/search/", ""))
        self.assert_error("must not be in RSS")
        self.write("index.xml", self.feed("zh", self.pages[0]["url"],
                                        '<math><mi>x</mi></math><a href="/reports/example/">Report</a>'))
        self.assert_error("site links must be absolute")

    def test_rss_xml_language_math_and_identity(self):
        self.write("index.xml", self.feed("en", self.pages[0]["url"], "<p>Math lost</p>"))
        self.assert_error("incorrect feed language")
        self.assert_error("article MathML missing")
        self.replace("en/index.xml", "<guid>", "<guid>wrong-")
        self.assert_error("inconsistent item identity")
        self.write("index.xml", "<rss>")
        self.assert_error("invalid RSS")

    def test_explicit_rss_limit_and_hidden_articles(self):
        self.write("index.xml", '<rss><channel><language>zh</language></channel></rss>')
        documents, _ = inspect_html(self.root, SITE)
        self.assertIn("missing from feed", "\n".join(rss_errors(self.root, documents, SITE, self.pages)))
        self.assertEqual([], rss_errors(self.root, documents, SITE, self.pages, limit=1))
        self.pages[0]["front"]["hiddeninrss"] = True
        self.assertEqual([], rss_errors(self.root, documents, SITE, self.pages))


class ArticleReaderChecks(unittest.TestCase):
    """Small DOM relationships, without snapshots of article prose or styling."""
    assets = ('<link rel="stylesheet" href="/css/article-reader.min.fixture.css">'
              '<script src="/js/article-reader.fixture.js" defer></script>')
    toc = ('<details data-article-toc><summary>Contents</summary><div data-reader-scroll>'
           '<div data-reader-list><nav><ol><li><a href="#intro">Intro</a>'
           '<ol><li><a href="#detail">Detail</a></li></ol></li></ol></nav>'
           '</div></div></details>')

    def setUp(self):
        self.public = Path("/reader-fixture/public")
        self.file = self.public / "posts/example/index.html"
        self.pages = [{"url": SITE + "/posts/example/", "section": "posts", "kind": "page"}]
        self.html = ('<html><head>' + self.assets + '</head><body><h2 id="outside">Outside</h2>'
                     '<div data-article-reader data-has-toc>' + self.toc +
                     '<article><div class="post-content" data-article-content>'
                     '<h2 id="intro">Intro</h2><h3 id="detail">Detail</h3>'
                     '<p id="explanation">An explicit non-anchor reference.</p>'
                     '</div></article></div></body></html>')

    def errors(self, html=None, pages=None, extra=None):
        documents = {self.file: Document(self.html if html is None else html)}
        documents.update({self.public / name: Document(text) for name, text in (extra or {}).items()})
        return article_reader_errors(self.public, documents, self.pages if pages is None else pages)

    def assert_failure(self, html, message):
        self.assertIn(message, "\n".join(self.errors(html)))

    def with_note(self, reference="explanation", backlink=None):
        backlink = reference if backlink is None else backlink
        note = (f'<aside class="article-note" id="note" data-article-note-ref="{reference}"><p id="note-text">A note.</p>'
                f'<a class="article-note-back" href="#{backlink}">Return</a></aside>')
        return self.html.replace('</div></article>', note + '</div></article>')

    def test_valid_nested_toc_and_non_anchor_sidenote_reference(self):
        self.assertEqual([], self.errors(self.with_note()))
        encoded = self.with_note().replace('id="detail"', 'id="细节"').replace('href="#detail"', 'href="#%E7%BB%86%E8%8A%82"')
        self.assertEqual([], self.errors(encoded))

    def test_no_toc_and_empty_articles_remain_valid(self):
        no_toc = self.html.replace(self.toc, "").replace(" data-has-toc", "")
        self.assertEqual([], self.errors(no_toc))
        empty = '<html><head>' + self.assets + '</head><body><div data-article-reader></div></body></html>'
        self.assertEqual([], self.errors(empty))

    def test_existing_wrong_toc_targets_fail(self):
        for target in ("outside", "explanation"):
            with self.subTest(target=target):
                self.assertIn(target, Document(self.html).ids)
                self.assert_failure(self.html.replace('href="#intro"', f'href="#{target}"'),
                                    "TOC target must be an H2–H4 heading inside article content")
        self.assert_failure(self.html.replace('<h2 id="intro">Intro</h2>', '<h1 id="intro">Intro</h1>'),
                            "TOC target must be an H2–H4 heading inside article content")

    def test_toc_requires_local_fragments_and_list_items(self):
        for href in ("#", SITE + "/posts/example/#intro", "/other/#intro"):
            with self.subTest(href=href):
                self.assert_failure(self.html.replace('href="#intro"', f'href="{href}"'),
                                    "TOC links must use nonempty local heading fragments")
        self.assert_failure(self.html.replace('<li><a href="#detail">Detail</a></li>', '<a href="#detail">Detail</a>'),
                            "TOC heading links must belong to ordered list items")

    def test_toc_requires_only_its_functional_containers(self):
        for old, new in (("data-reader-list", "data-other-list"), ("data-reader-scroll", "data-other-scroll"),
                         ("<summary>Contents</summary>", "<p>Contents</p>"),
                         ("details", "section")):
            with self.subTest(old=old):
                self.assert_failure(self.html.replace(old, new), "TOC needs details/summary")
        self.assert_failure(self.html.replace('<a href="#intro">Intro</a>', '').replace('<a href="#detail">Detail</a>', ''),
                            "TOC must contain heading links")

    def test_toc_flag_and_reader_containers_must_match(self):
        self.assert_failure(self.html.replace(" data-has-toc", ""), "TOC presence must match data-has-toc")
        self.assert_failure(self.html.replace(self.toc, ""), "TOC presence must match data-has-toc")
        self.assert_failure(self.html.replace(self.toc, self.toc * 2), "TOC presence must match data-has-toc")
        self.assert_failure(self.html.replace("data-article-content", "data-other-content"),
                            "expected one article content container inside the reader")
        self.assert_failure(self.html.replace("data-article-reader", "data-other-reader"),
                            "expected one article reader root")

    def test_sidenote_reference_must_be_in_content_outside_its_note(self):
        for reference in ("absent", "outside", "note", "note-text", ""):
            with self.subTest(reference=reference):
                self.assert_failure(self.with_note(reference), "sidenote reference must identify an element in article content outside the note")
        self.assert_failure(self.with_note().replace('data-article-note-ref="explanation"', ''),
                            "sidenote reference must identify an element in article content outside the note")

    def test_sidenote_return_must_match_even_when_both_ids_exist(self):
        wrong = self.with_note(backlink="intro")
        self.assertIn("intro", Document(wrong).ids)
        self.assert_failure(wrong, "sidenote return link must match its declared reference")
        self.assert_failure(self.with_note().replace('<a class="article-note-back" href="#explanation">Return</a>', ''),
                            "sidenote return link must match its declared reference")

    def test_reader_assets_load_once_and_head_scripts_wait_for_dom(self):
        for asset in ('<link rel="stylesheet" href="/css/article-reader.min.fixture.css">',
                      '<script src="/js/article-reader.fixture.js" defer></script>'):
            with self.subTest(asset=asset):
                self.assert_failure(self.html.replace(asset, ''), "stylesheet and script exactly once")
                self.assert_failure(self.html.replace(asset, asset * 2), "stylesheet and script exactly once")
        for change in ('', ' async'):
            with self.subTest(change=change):
                self.assert_failure(self.html.replace(' defer', change), "script in head must wait for the document")
        self.assertEqual([], self.errors(self.html.replace(' defer', ' type="module"')))

    def test_reader_leaks_fail_on_non_articles_including_posts_section(self):
        for path, fragment in (("index.html", self.assets), ("about/index.html", '<div data-article-reader></div>'),
                               ("search/index.html", self.assets), ("reports/example/index.html", self.assets),
                               ("posts/index.html", self.assets)):
            with self.subTest(path=path):
                section = {"url": SITE + "/posts/", "section": "posts", "kind": "section"}
                errors = self.errors(pages=self.pages + [section], extra={path: fragment})
                self.assertIn("only allowed on regular post pages", "\n".join(errors))

    def test_native_permalink_and_inert_examples_do_not_create_false_alarms(self):
        self.file = self.public / "journal/renamed/index.html"
        self.pages[0]["url"] = SITE + "/journal/renamed/"
        self.assertEqual([], self.errors(extra={"index.html": '<template>' + self.html + '</template>'
                                              '<script>const example = "data-article-reader";</script>'}))


class SearchIndexBuildTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("hugo"), "Hugo is required for the search index fixture")
    def test_search_chunks_follow_rendered_headings(self):
        source = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temporary:
            site = Path(temporary)
            shutil.copyfile(source / "hugo.yaml", site / "hugo.yaml")
            shutil.copytree(source / "assets", site / "assets")
            for directory in ("i18n", "layouts", "themes"):
                (site / directory).symlink_to(source / directory, target_is_directory=True)
            posts = site / "content/posts"
            posts.mkdir(parents=True)
            content = '''---
title: Search fixture
summary: Search fixture summary
---

Intro text.

## Repeated

Only in the first section.

## Repeated

Only in the second section.

## **Custom** heading {class="example" id="explicit%2F"}

One TeX source: \\(x<3\\).

```markdown
## Code example heading
<h2 id="code-example">Literal HTML</h2>
```

{{< rawhtml >}}<script>const example = '<h2 id="script-example">Ignore this</h2>';</script>{{< /rawhtml >}}

下划线标题
----------

The final chunk.
'''
            for name in ("fixture.md", "fixture.en.md"):
                (posts / name).write_text(content, encoding="utf-8")
            result = subprocess.run(
                ["hugo", "--source", str(site), "--enableGitInfo=false", "--minify"],
                capture_output=True, text=True,
            )
            self.assertEqual(0, result.returncode, result.stderr)

            public = site / "public"
            for prefix in ("", "en/"):
                with self.subTest(prefix=prefix):
                    output = public / prefix
                    rows = json.loads((output / "index.json").read_text(encoding="utf-8"))
                    html = Document((output / "posts/fixture/index.html").read_text(encoding="utf-8"))
                    headings = [n.attrs["id"] for n in html.nodes if n.tag == "h2" and
                                n.within(lambda p: "data-article-content" in p.attrs)]
                    self.assertEqual(["repeated", "repeated-1", "explicit%2F", "下划线标题"], headings)
                    self.assertEqual([""] + headings, [row["anchor"] for row in rows])
                    self.assertEqual("Only in the first section.", rows[1]["content"])
                    self.assertEqual("Only in the second section.", rows[2]["content"])
                    self.assertEqual("Custom heading", rows[3]["section"])
                    self.assertEqual(1, rows[3]["content"].count("x<3"))
                    self.assertIn('## Code example heading', rows[3]["content"])
                    self.assertEqual("The final chunk.", rows[4]["content"])
                    self.assertTrue(any(n.tag == "math" for n in html.nodes))
            self.assertEqual([], search_errors(public, {}, SITE))


if __name__ == "__main__":
    unittest.main()
