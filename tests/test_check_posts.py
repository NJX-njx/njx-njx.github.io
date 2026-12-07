"""Behavioral fixtures for source validation and Hugo-native publication checks."""
import contextlib
import csv
import io
import pathlib
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import yaml

from scripts import check_posts as checks

CLOCK = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
PAST = "2026-08-26T14:30:00+08:00"
FUTURE = "2026-12-01T14:30:00+08:00"
ZERO = "0001-01-01T00:00:00Z"


class FixtureMixin:
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.repo = pathlib.Path(self.temporary.name)
        self.content = self.repo / "content"
        self.content.mkdir()

    def write(self, relative, front, body=""):
        path = self.content / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("---\n" + front + "\n---\n" + body, encoding="utf-8")
        return path

    def pair(self, relative="posts/example.md", zh=None, en=None, zbody="", ebody=None):
        zh = zh if zh is not None else f'title: "中文文章"\ndate: {PAST}\nsummary: "简短摘要"\ndraft: false\ntags: ["rl", "grpo"]'
        en = en if en is not None else f'title: "Post"\ndate: {PAST}\nsummary: "Short summary"\ndraft: false\ntags: ["rl", "grpo"]'
        zpath = self.write(relative, zh, zbody)
        epath = self.write(str(pathlib.Path(relative).with_suffix(".en.md")), en, zbody if ebody is None else ebody)
        return zpath, epath

    def validate(self, root=None):
        return checks.validate_content(root or self.content, CLOCK)

    def assert_fails(self, diagnostic):
        _, errors = self.validate()
        self.assertTrue(any(diagnostic in e for e in errors), errors)
        return errors


class SourceFixtures(FixtureMixin, unittest.TestCase):
    @unittest.skipUnless(shutil.which("hugo"), "Hugo is required for the scaffold fixture")
    def test_new_bilingual_draft_with_filled_summaries(self):
        source = pathlib.Path(__file__).resolve().parents[1]
        shutil.copytree(source / "archetypes", self.repo / "archetypes")
        (self.repo / "hugo.yaml").write_text("defaultContentLanguage: zh\nlanguages: {zh: {}, en: {}}\n")
        (self.content / "posts").mkdir()
        result = subprocess.run(
            ["hugo", "new", "content", "posts/example.md", "--source", str(self.repo)],
            capture_output=True, text=True,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        zh = self.content / "posts/example.md"
        en = zh.with_name("example.en.md")
        shutil.copyfile(zh, en)

        for path, summary in ((zh, "草稿摘要"), (en, "Draft summary")):
            with self.subTest(path=path.name):
                text = path.read_text(encoding="utf-8")
                front, body = checks.parse_front_matter(text)
                self.assertIs(front["draft"], True)
                self.assertEqual("", front["summary"])
                front["summary"] = summary
                yaml_text = yaml.safe_dump(front, allow_unicode=True)
                path.write_text(f"---\n{yaml_text}---\n{body}", encoding="utf-8")
        self.assertEqual([], self.validate()[1])

    def test_hugo_boolean_spelling_does_not_turn_tags_into_booleans(self):
        front = f"title: Post\ndate: {PAST}\nsummary: Short\ndraft: false\ntags: [on, off, yes, no]"
        self.pair(zh=front, en=front)
        self.assertEqual([], self.validate()[1])
        self.pair(zh=front.replace("draft: false", "draft: yes"),
                  en=front.replace("draft: false", "draft: yes"))
        self.assert_fails("draft must be a YAML boolean")

    def test_current_style_pair_and_full_tree(self):
        self.pair(zbody="# 章节\n\n$x=1$\n\n```python\nx = 1\n```\n", ebody="# Section\n\n$x=1$\n\n```python\nx = 1\n```\n")
        self.pair("about.md", "title: 关于\naliases: [/faq/]", "aliases: [/en/faq/]\ntitle: About\ndescription: Translated metadata")
        self.pair("search.md", 'title: 搜索\nplaceholder: 搜索文章\nlayout: site-search', 'layout: site-search\ntitle: Search\nplaceholder: Search posts')
        self.pair("tags/_index.md", "title: 标签", "title: Tags")
        pages, errors = self.validate()
        self.assertEqual(errors, [])
        self.assertEqual(len(pages), 8)
        self.assertEqual(sum(p.is_post for p in pages.values()), 2)

    def test_yaml_order_multiline_quotes_and_types(self):
        self.pair(zh=f'''title: '中文: 标题'
summary: >-
  多行
  ---
  摘要
date: {PAST}
weight: 3
params:
  enabled: true
  values: [1, 2]
''', en=f'''params: {{values: [1, 2], enabled: true}}
weight: 3
date: "{PAST}"
summary: |-
  Line one
  ---
  line two
title: 'A "quoted": title'
''')
        self.assertEqual(self.validate()[1], [])

    def test_valid_yaml_merge_override(self):
        front, _ = checks.parse_front_matter('---\ncommon: &common {weight: 1}\nparams:\n  <<: *common\n  weight: 2\ntitle: Page\n---\n')
        self.assertEqual(front["params"]["weight"], 2)

    def test_duplicate_keys_rejected_in_both_versions(self):
        for which in ("zh", "en"):
            for extra in ("title: Second", "DATE: " + PAST, "params: {x: 1, x: 2}"):
                with self.subTest(which=which, extra=extra):
                    paths = self.pair()
                    path = paths[0 if which == "zh" else 1]
                    original = path.read_text()
                    path.write_text(original.replace("\n---\n", "\n" + extra + "\n---\n", 1))
                    self.assert_fails("duplicate YAML key")

    def test_yaml_invalid_nonstring_keys_and_unsafe_tags(self):
        for fragment in ("[unhashable]: value", "false: value", "bad: [", "bad: !!python/object:module.Class {}", "bad: 2026-99-99"):
            with self.subTest(fragment=fragment):
                self.pair(zh="title: Post\nsummary: Summary\n" + fragment)
                self.assertTrue(self.validate()[1])

    def test_english_only_invalid_metadata_is_checked(self):
        self.pair(en=f'title: ""\nsummary: ""\ndate: {PAST}\ndraft: "false"\ntags: ["RL", "rl", "rl"]\nurl: /pinned/')
        errors = self.validate()[1]
        for diagnostic in ("title must be nonempty", "missing nonempty text summary", "draft must be", "lowercase", "duplicate-free", "url is prohibited"):
            self.assertTrue(any(diagnostic in e for e in errors), errors)

    def test_posts_require_dates_but_helpers_do_not(self):
        self.pair(zh="title: Post\nsummary: Summary", en="title: Post\nsummary: Summary")
        self.assert_fails("explicit date")
        self.pair("search.md", "title: 搜索", "title: Search")
        _, errors = self.validate(self.content.parent / "content" / "posts")
        self.assertTrue(errors)
        _, helper_errors = checks.validate_content(self.content, CLOCK)
        self.assertFalse(any("search" in e for e in helper_errors))

    def test_bad_dates_and_offsets_diagnose_without_traceback(self):
        for key in ("date", "publishDate", "expiryDate"):
            for value in ("2026-08-26", "2026-08-26T12:00:00", '"2026-08-26T12:00:00+99:00"', '"not-a-date"', "null"):
                with self.subTest(key=key, value=value):
                    front = f'title: Post\nsummary: Summary\ndate: {PAST}'
                    if key == "date":
                        front = front.replace(PAST, value)
                    else:
                        front += f"\n{key}: {value}"
                    self.pair(zh=front, en=front)
                    self.assert_fails("timestamp with a timezone")

    def test_summary_width_counts_cjk_and_entire_multiline_value(self):
        for summary, valid in (("中" * 80, True), ("中" * 81, False), ("a" * 160, True), ("a" * 161, False)):
            with self.subTest(width=len(summary), valid=valid):
                front = f'title: Post\ndate: {PAST}\nsummary: "{summary}"'
                self.pair(zh=front, en=front)
                self.assertEqual(not self.validate()[1], valid)
        front = f'title: Post\ndate: {PAST}\nsummary: >-\n  ' + "中" * 50 + "\n  " + "中" * 50
        self.pair(zh=front, en=front)
        self.assert_fails("summary width")

    def test_future_nondraft_requires_explicit_intent(self):
        for suffix, valid in (("", False), ("\ndraft: true", True), ("\nscheduled: true", True), ('\nscheduled: "true"', False), ("\nscheduled: false", False)):
            with self.subTest(suffix=suffix):
                front = f'title: Post\nsummary: Summary\ndate: {FUTURE}' + suffix
                self.pair(zh=front, en=front)
                self.assertEqual(not self.validate()[1], valid)

    def test_effective_publish_date_controls_future_policy(self):
        for date, publish, valid in ((PAST, FUTURE, False), (FUTURE, PAST, True)):
            with self.subTest(date=date, publish=publish):
                front = f'title: Post\nsummary: Summary\ndate: {date}\npublishDate: {publish}'
                self.pair(zh=front, en=front)
                self.assertEqual(not self.validate()[1], valid)

    def test_nested_pair_and_section_pair_are_required(self):
        self.pair("posts/nested/index.md")
        self.write("posts/nested/missing.en.md", f'title: Post\nsummary: Summary\ndate: {PAST}')
        self.write("posts/_index.md", "title: Posts")
        errors = self.assert_fails("missing translated pair")
        self.assertTrue(any("nested/missing.md" in e for e in errors))
        self.assertTrue(any("_index.en.md" in e for e in errors))

    def test_bilingual_series_definition_required(self):
        front = f'title: Post\nsummary: Summary\ndate: {PAST}\nseries: [grpo]'
        self.pair(zh=front, en=front)
        self.assert_fails("defined bilingual")
        self.pair("series/grpo/_index.md", "title: 系列", "title: Series")
        self.assertEqual(self.validate()[1], [])

    def test_about_page_body_may_diverge_until_english_is_rewritten(self):
        self.pair(
            "about.md",
            "title: 关于\nsummary: 关于\nShowToc: false\naliases: [/faq/]",
            "title: About\nsummary: About\nShowToc: true\naliases: [/faq/]",
            zbody="## 甲\n\n\\(G\\)\n\n[报告](/reports/)\n",
            ebody="## A\n\n## B\n\n[Reports](/en/reports/) [Hugo](https://gohugo.io/)\n",
        )
        self.assertEqual(self.validate()[1], [])
        self.pair(
            "about.md",
            "title: 关于",
            "title: About",
            zbody="[英文](/en/about/)\n",
            ebody="Still English.\n",
        )
        self.assert_fails("Chinese page links to an English")
        self.pair(
            "about.md",
            "title: 关于\naliases: [/faq/]",
            "title: About\naliases: [/other/]",
            zbody="## 甲\n",
            ebody="## A\n\n## B\n",
        )
        self.assert_fails("front matter field 'aliases' differs")
        self.pair(zbody="## 甲\n\n\\(G\\)\n", ebody="## A\n\n## B\n")
        self.assert_fails("heading structure")

    def test_nested_about_keeps_body_pairing(self):
        self.pair("notes/about.md", "title: 关于", "title: About", zbody="## 甲\n", ebody="## A\n\n## B\n")
        self.assert_fails("heading structure")

    def test_metadata_mismatch_and_optional_defaults(self):
        self.pair(zh=f'title: Post\nsummary: Summary\ndate: {PAST}', en=f'title: Post\nsummary: Summary\ndate: {PAST}\ndraft: false\nscheduled: false\ndescription: Extra translated prose')
        self.assertEqual(self.validate()[1], [])
        self.pair(en=f'title: Post\nsummary: Summary\ndate: {PAST}\nweight: 9')
        self.assert_fails("front matter field 'weight' differs")

    def test_headings_from_ast_include_setext_and_exclude_code(self):
        self.pair(zbody="章节\n====\n\n~~~\n## fake\n~~~\n", ebody="# Section\n\n~~~\n## fake\n~~~\n")
        self.assertEqual(self.validate()[1], [])
        self.pair(zbody="章节\n====\n", ebody="Section\n----\n")
        self.assert_fails("heading structure")

    def test_fenced_and_indented_code_source_and_language_must_match(self):
        for zbody, ebody in (("```python\nx = 1\n```", "```python\nx = 2\n```"), ("~~~python\nx = 1\n~~~", "~~~javascript\nx = 1\n~~~"), ("    x = 1\n", "    x = 2\n")):
            with self.subTest(zbody=zbody):
                self.pair(zbody=zbody, ebody=ebody)
                self.assert_fails("code block language/content")

    def test_inline_code_can_reorder_but_cannot_change_values(self):
        self.pair(zbody="用 `a` 调用 `b`", ebody="Use `b` with `a`.")
        self.assertEqual(self.validate()[1], [])
        self.pair(zbody="`a` `b`", ebody="`a` `c`")
        self.assert_fails("inline code content")

    def test_all_math_delimiters_and_translated_text_labels(self):
        for opening, closing in (("$", "$"), ("$$", "$$"), (r"\(", r"\)"), (r"\[", r"\]")):
            with self.subTest(opening=opening):
                self.pair(zbody=opening + r'x=1+\text{中文{标签}}' + closing, ebody=opening + r'x=1+\text{English label}' + closing)
                self.assertEqual(self.validate()[1], [])
                self.pair(zbody=opening + "x=1" + closing, ebody=opening + "x=2" + closing)
                self.assert_fails("math source")

    def test_math_blank_lines_and_tex_are_not_markdown(self):
        self.pair(zbody="$$\nx_1 + \\text{中文}\n\ny_2\n$$\n", ebody="$$\nx_1 + \\text{English}\n\ny_2\n$$\n")
        self.assertEqual(self.validate()[1], [])
        self.assertEqual(checks.parse_markdown(r"$\texttt{same} + x$").math[0][1], r"\texttt{same} + x")

    def test_math_and_heading_detection_exclude_all_code_forms(self):
        body = "`$inline$` ``\\( inline \\)``\n\n~~~python\n$$fenced$$\n# fake\n~~~\n\n    \\[ indented \\]\n\n$real$ and \\( actual \\)\n"
        structure = checks.parse_markdown(body)
        self.assertEqual([value for _, value in structure.math], ["real", " actual "])
        self.assertEqual(structure.headings, [])
        self.assertEqual(checks.parse_markdown(r"Escaped \$money\$ and \\(escaped\\)").math, [])

    def test_resolved_reference_links_autolinks_and_images(self):
        self.pair(zbody="[文章][post] ![图][img] <https://example.org/a>\n\n[post]: /posts/a/\n[img]: /image.png\n", ebody="[Post](/en/posts/a/) ![Image](/image.png) [Site](https://example.org/a)\n")
        self.assertEqual(self.validate()[1], [])
        for change in ("/posts/b/", "/image-b.png", "https://example.org/b"):
            with self.subTest(change=change):
                old = "/posts/a/" if change.startswith("/posts/") else "/image.png" if change.startswith("/image") else "https://example.org/a"
                z = "[a][p] ![b][i] <https://example.org/a>\n\n[p]: /posts/a/\n[i]: /image.png\n"
                e = z.replace("/posts/a/", "/en/posts/a/").replace(old.replace("/posts/", "/en/posts/"), change.replace("/posts/", "/en/posts/"))
                self.pair(zbody=z, ebody=e)
                self.assert_fails("resolved link/image")

    def test_links_in_code_do_not_count(self):
        structure = checks.parse_markdown("`[fake](/en/posts/a/)`\n\n~~~\n<https://example.org/a>\n~~~\n\n    [fake][ref]\n\n[ref]: /posts/b/\n")
        self.assertEqual(structure.links, [])

    def test_language_routes_and_chinese_report_exception(self):
        for route in ("posts/a/", "about/", "search/", "reports/", "series/grpo/"):
            with self.subTest(route=route):
                self.pair(zbody=f"[页](/{route})", ebody=f"[Page](/en/{route})")
                self.assertEqual(self.validate()[1], [])
                self.pair(zbody=f"[页](/{route})", ebody=f"[Page](/{route})")
                self.assert_fails("English page links to a Chinese")
        self.pair(zbody="[报告](/reports/example/) [文章](https://njx-njx.github.io/posts/a/#章节)", ebody="[Report](/reports/example/) [Post](https://njx-njx.github.io/en/posts/a/#section)")
        self.assertEqual(self.validate()[1], [])
        self.pair(zbody="[文章][ref]\n\n[ref]: /en/posts/a/", ebody="[Post](/en/posts/a/)")
        self.assert_fails("Chinese page links to an English")

    def test_diagnostics_omit_invalid_source_values(self):
        sentinel = "PRIVATE_TEST_VALUE"
        self.pair(zh='title: Post\nsummary: "' + sentinel + '\ninvalid: [')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = checks.main([str(self.content), "--clock", CLOCK.isoformat()])
        self.assertEqual(result, 1)
        self.assertNotIn(sentinel, output.getvalue())
        self.assertNotIn("Traceback", output.getvalue())

    def test_cli_default_full_content_and_positional_posts(self):
        self.pair()
        self.pair("about.md", "title: About", "title: About")
        for args, count in ((["--source", str(self.repo)], "2 pairs"), ([str(self.content / "posts")], "1 pairs")):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = checks.main(args + ["--clock", CLOCK.isoformat()])
            self.assertEqual(result, 0, output.getvalue())
            self.assertIn(count, output.getvalue())

    def test_invalid_clock_is_an_actionable_cli_failure(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = checks.main(["--clock", "2026-11-30"])
        self.assertEqual(result, 1)
        self.assertIn("timezone", output.getvalue())
        self.assertNotIn("Traceback", output.getvalue())


class PublicationFixtures(FixtureMixin, unittest.TestCase):
    def test_public_mode_defers_draft_intent_to_native_metadata(self):
        from unittest.mock import patch
        front = f"title: Post\ndate: {FUTURE}\nsummary: Short"
        paths = self.pair(zh=front, en=front)
        rows = [self.row(path, checks.SITE + ("en/" if path.name.endswith(".en.md") else "") + "posts/example/")
                for path in paths]
        for row in rows:
            row.update(date=FUTURE, publishDate=FUTURE, draft="true")
        with patch.object(checks, "hugo_rows", return_value=rows), contextlib.redirect_stdout(io.StringIO()):
            result = checks.main(["--source", str(self.repo), "--public", str(self.repo / "public"),
                                  "--clock", CLOCK.isoformat()])
        self.assertEqual(0, result)
        for row in rows:
            row["draft"] = "false"
        with patch.object(checks, "hugo_rows", return_value=rows), contextlib.redirect_stdout(io.StringIO()):
            result = checks.main(["--source", str(self.repo), "--public", str(self.repo / "public"),
                                  "--clock", CLOCK.isoformat()])
        self.assertEqual(1, result)

    def test_real_hugo_inherited_draft_publication(self):
        executable = shutil.which("hugo")
        if not executable:
            self.skipTest("Hugo is required for the native cascade fixture")
        self.pair("posts/_index.md", "title: Posts\ncascade:\n  draft: true",
                  "title: Posts\ncascade:\n  draft: true")
        front = f"title: Post\ndate: {FUTURE}\nsummary: Short"
        self.pair(zh=front, en=front)
        (self.repo / "hugo.yaml").write_text(
            "baseURL: https://njx-njx.github.io/\ndefaultContentLanguage: zh\n"
            "languages:\n  zh: {}\n  en: {}\n")
        layout = self.repo / "layouts/_default/list.html"
        layout.parent.mkdir(parents=True)
        layout.write_text("<!doctype html><title>{{ .Title }}</title>")
        result = subprocess.run([executable, "--source", str(self.repo), "--clock", CLOCK.isoformat(),
                                 "--cacheDir", str(self.repo / "cache")], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = checks.main(["--source", str(self.repo), "--public", str(self.repo / "public"),
                                  "--hugo", executable, "--clock", CLOCK.isoformat()])
        self.assertEqual(0, status, output.getvalue())

    def row(self, path, permalink):
        return dict(path=str(path.relative_to(self.repo)), date=PAST, publishDate=PAST, expiryDate=ZERO, draft="false", permalink=permalink)

    def html(self, relative):
        path = self.repo / "public" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("<!doctype html><title>Fixture</title>")
        return path

    def publication(self, rows):
        pages, errors = self.validate()
        self.assertEqual(errors, [])
        return checks.publication_errors(pages, rows, self.repo / "public", self.repo, CLOCK)

    def test_bundle_uses_native_permalink_and_detects_missing_html(self):
        zh, en = self.pair("posts/nested/bundle/index.md")
        rows = [self.row(zh, "https://njx-njx.github.io/custom-route/"), self.row(en, "https://njx-njx.github.io/en/custom-route/")]
        self.html("custom-route/index.html")
        self.html("en/custom-route/index.html")
        self.assertEqual(self.publication(rows), [])
        (self.repo / "public/en/custom-route/index.html").unlink()
        self.assertTrue(any("missing published HTML at en/custom-route/index.html" in e for e in self.publication(rows)))

    def test_helper_and_section_html_are_required_without_dates(self):
        zh, en = self.pair("posts/_index.md", "title: Posts", "title: Posts")
        rows = [self.row(zh, "https://njx-njx.github.io/posts/"), self.row(en, "https://njx-njx.github.io/en/posts/")]
        for row in rows:
            row.update(date=ZERO, publishDate=ZERO)
        self.assertEqual(len(self.publication(rows)), 2)
        self.html("posts/index.html")
        self.html("en/posts/index.html")
        self.assertEqual(self.publication(rows), [])

    def test_drafts_scheduled_and_expired_native_pages_need_no_html(self):
        for suffix, native in (("\ndraft: true", {"draft": "true"}), ("\nscheduled: true", {"publishDate": FUTURE}), ("\nexpiryDate: 2026-09-01T00:00:00Z", {"expiryDate": "2026-09-01T00:00:00Z"})):
            with self.subTest(suffix=suffix):
                front = f'title: Post\nsummary: Summary\ndate: {PAST}' + suffix
                paths = self.pair(zh=front, en=front)
                rows = [self.row(p, "https://njx-njx.github.io/not-built/") for p in paths]
                for row in rows:
                    row.update(native)
                self.assertEqual(self.publication(rows), [])

    def test_native_effective_date_overrides_source_fallback(self):
        paths = self.pair()
        rows = [self.row(p, "https://njx-njx.github.io/future/") for p in paths]
        for row in rows:
            row["publishDate"] = FUTURE
        self.assertTrue(any("native effective publishDate is future" in e for e in self.publication(rows)))
        front = f'title: Post\nsummary: Summary\ndate: {PAST}\nscheduled: true'
        self.pair(zh=front, en=front)
        self.assertEqual(self.publication(rows), [])

    def test_native_publication_clock_boundaries(self):
        paths = self.pair()
        rows = [self.row(p, "https://njx-njx.github.io/p/") for p in paths]
        # Hugo includes publishDate == clock, and excludes expiryDate == clock.
        for row in rows:
            row["publishDate"] = CLOCK.isoformat()
        self.assertTrue(any("missing published HTML" in e for e in self.publication(rows)))
        for row in rows:
            row["expiryDate"] = CLOCK.isoformat()
        self.assertEqual(self.publication(rows), [])

    def test_duplicate_urls_missing_rows_and_zero_post_dates(self):
        zh, en = self.pair()
        rows = [self.row(p, "https://njx-njx.github.io/collision/") for p in (zh, en)]
        self.html("collision/index.html")
        self.assertTrue(any("collides" in e for e in self.publication(rows)))
        self.assertTrue(any("source missing from Hugo list all" in e for e in self.publication(rows[:1])))
        rows[0]["publishDate"] = ZERO
        self.assertTrue(any("no effective publishDate" in e for e in self.publication(rows)))

    def test_invalid_native_metadata_and_permalinks(self):
        paths = self.pair()
        for value in ("", "relative/", "https://[invalid", "https://njx-njx.github.io/%2e%2e/outside/"):
            with self.subTest(value=value):
                rows = [self.row(p, value) for p in paths]
                self.assertTrue(any("invalid native permalink" in e for e in self.publication(rows)))
        rows = [self.row(p, "https://njx-njx.github.io/p/") for p in paths]
        rows[0]["draft"] = "maybe"
        self.assertTrue(any("invalid native publication metadata" in e for e in self.publication(rows)))

    def test_csv_parser_and_hugo_invocation(self):
        zh, en = self.pair()
        rows = [self.row(p, "https://njx-njx.github.io/p/") for p in (zh, en)]
        data = io.StringIO()
        writer = csv.DictWriter(data, fieldnames=list(rows[0]) + ["title"])
        writer.writeheader()
        for row in rows:
            writer.writerow(dict(row, title="Title, with comma"))
        self.assertEqual(len(checks.parse_hugo_csv(data.getvalue())), 2)
        result = subprocess.CompletedProcess([], 0, data.getvalue(), "ignored diagnostics")
        with patch.object(checks.subprocess, "run", return_value=result) as run:
            self.assertEqual(len(checks.hugo_rows("/custom/hugo", self.repo, CLOCK)), 2)
        self.assertEqual(run.call_args.args[0], ["/custom/hugo", "list", "all", "--source", str(self.repo.resolve()), "--clock", CLOCK.isoformat()])
        for data in ("not csv", "path,date,publishDate,expiryDate,draft,permalink\na,b\n"):
            with self.subTest(data=data), self.assertRaises(checks.ValidationError):
                checks.parse_hugo_csv(data)

    def test_public_cli_and_failed_hugo_do_not_leak_stderr(self):
        paths = self.pair()
        rows = [self.row(p, "https://njx-njx.github.io/p/") for p in paths]
        with patch.object(checks, "hugo_rows", return_value=rows):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = checks.main(["--source", str(self.repo), "--public", str(self.repo / "public"), "--clock", CLOCK.isoformat()])
        self.assertEqual(result, 1)
        self.assertIn("missing published HTML", output.getvalue())
        result = subprocess.CompletedProcess([], 1, "", "PRIVATE_TEST_VALUE")
        with patch.object(checks.subprocess, "run", return_value=result), self.assertRaises(checks.ValidationError) as error:
            checks.hugo_rows("hugo", self.repo, CLOCK)
        self.assertNotIn("PRIVATE_TEST_VALUE", str(error.exception))


if __name__ == "__main__":
    unittest.main()
