"""Small publishable fixtures and failures that the original checker missed."""
from pathlib import Path
import json
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import adapt_report
from check_site import (SITE, RSS_CONTENT, check_site, inspect_html, javascript_errors,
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
                    '<link rel="stylesheet" href="https://cdn.example.com/katex.min.css"></head>'
                    f'<body id="top"><ul class="lang-menu"><li><a hreflang="{other}" href="{other_url}">'
                    'Translation</a></li></ul><ul id="menu"><li><a href="/reports/">Reports</a></li></ul>'
                    '<h2 id="intro">Intro</h2><math><mi>x</mi></math>'
                    '<a href="#intro">Jump</a><a href="/reports/example/">Report</a></body></html>')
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
        self.write("reports/report.css", ":root { --paper: white; }")
        self.write("reports/report.js", "window.RC = function () { return 'white'; };")
        self.write("reports/example/index.html", self.report())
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
        return ('<html><head><title>Example</title><meta name="viewport" content="width=device-width">'
                '<!-- njx-report-theme -->'
                f'<meta property="og:url" content="{SITE}/reports/example/">'
                '<link rel="stylesheet" href="/reports/report.css">'
                '<script src="/reports/report.js"></script><!-- njx-report-theme --></head>'
                '<body><header id="njx-bar"></header><section id="plot"></section>'
                '<button data-goto="#plot">Plot</button><a href="/posts/example/">Article</a>'
                '<script type="application/json">{"color":"#ffffff"}</script>'
                '<script type="text/javascript">const example = 1;</script></body></html>')

    def test_valid_complete_fixture(self):
        self.assertEqual([], self.errors())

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
        self.assert_error("must precede executable inline")

    def test_duplicate_report_assets_and_header(self):
        self.replace("reports/example/index.html", "</head>",
                     '<link rel="stylesheet" href="/reports/report.css"></head>')
        self.assert_error("shared CSS and JS exactly once")
        self.replace("reports/example/index.html", "</body>", '<header id="njx-bar"></header></body>')
        self.assert_error("expected one report site header")

    def test_report_markers_are_comments_not_script_text(self):
        self.replace("reports/example/index.html", "<!-- njx-report-theme -->", "")
        self.replace("reports/example/index.html", "</body>",
                     '<script>const marker = "<!-- njx-report-theme -->";</script></body>')
        self.assert_error("bounded report adaptation block")

    def test_report_viewport_and_metadata(self):
        self.replace("reports/example/index.html", "width=device-width", "width=1200")
        self.assert_error("device-width viewport")
        self.replace("reports/example/index.html", f'content="{SITE}/reports/example/"',
                     f'content="{SITE}/reports/other/"')
        self.assert_error("og:url")

    def test_report_collection_and_article_backlinks(self):
        self.replace("en/reports/index.html", 'class="entry-link"', 'class="other"')
        self.assert_error("report cards do not match")
        self.replace("en/posts/example/index.html", 'href="/reports/example/"', 'href="/reports/"')
        self.assert_error("companion article does not link")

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


class ReportAdapterTests(unittest.TestCase):
    def test_classic_script_attributes_and_data_exclusion(self):
        script = 'ctx.fillStyle = "#ffffff";'
        for attrs in ('', ' type="text/javascript"', ' TYPE="application/javascript" data-note="a>b"'):
            with self.subTest(attrs=attrs):
                result = adapt_report.theme_scripts("<script" + attrs + ">" + script + "</script>", {})
                self.assertIn('RC("--paper")', result)
        for attrs in (' type="application/json"', ' type="module"', ' src="/external.js"'):
            source = "<script" + attrs + ">" + script + "</script>"
            self.assertEqual(source, adapt_report.theme_scripts(source, {}))

    def test_adaptation_is_stable_and_preserves_prose_and_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            file = Path(temporary) / "example/index.html"
            file.parent.mkdir()
            file.write_text('<html><head><title>Example</title><style type="text/css">'
                            ':root{--paper:#ffffff;--ink:#111111;}</style></head><body>'
                            '<h1>Keep this prose</h1><script type="text/javascript">'
                            'const dataset = [1,2,3]; ctx.fillStyle="#ffffff";</script></body></html>')
            adapt_report.adapt(file)
            once = file.read_text()
            adapt_report.adapt(file)
            self.assertEqual(once, file.read_text())
            self.assertIn("Keep this prose", once)
            self.assertIn("const dataset = [1,2,3];", once)
            self.assertIn('RC("--paper")', once)
            self.assertEqual(1, Document(once).ids["njx-bar"])


if __name__ == "__main__":
    unittest.main()
