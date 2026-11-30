"""Small executable workflow and Git-index fixtures, independent of production YAML."""
import copy
import importlib.util
import pathlib
import subprocess
import sys
import tempfile
import unittest


SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts/check_repo.py"
SPEC = importlib.util.spec_from_file_location("check_repo", SCRIPT)
repo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(repo)


WORKFLOW = """
on:
  pull_request:
  push:
    branches: [main]
env:
  HUGO_VERSION: 0.123.4
jobs:
  compile:
    steps:
      - uses: actions/checkout@v4
        with: {submodules: recursive, fetch-depth: 0}
      - uses: peaceiris/actions-hugo@v3
        with: {hugo-version: '${{ env.HUGO_VERSION }}', extended: true}
      - uses: actions/setup-node@v4
        with: {node-version: 22}
      - uses: actions/setup-python@v5
        with: {python-version: '3.11'}
      - run: python3 -m pip install -r scripts/requirements-checks.txt
      - run: python3 -m unittest discover -s tests -v
      - run: python3 scripts/check_repo.py
      - run: echo "SITE_BUILD_CLOCK=$(date -u +'%Y-%m-%dT%H:%M:%SZ')" >> "$GITHUB_ENV"
      - run: hugo --gc --minify --clock "$SITE_BUILD_CLOCK"
      - run: python3 scripts/check_posts.py --clock "$SITE_BUILD_CLOCK" --public public --source .
      - run: python3 scripts/check_site.py public --source . --clock "$SITE_BUILD_CLOCK"
      - run: node scripts/search_quality.mjs public
      - run: bash scripts/verify_browser.sh public
      - uses: actions/upload-pages-artifact@v3
        if: github.ref == 'refs/heads/main' && github.event_name != 'pull_request'
        with: {path: ./public}
  publish:
    needs: [compile]
    if: github.event_name != 'pull_request' && github.ref == 'refs/heads/main'
    concurrency: {group: pages, cancel-in-progress: false}
    steps:
      - uses: actions/deploy-pages@v4
"""


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.workflow = repo.load_workflow(WORKFLOW)
        self.build = self.workflow["jobs"]["compile"]
        self.deploy = self.workflow["jobs"]["publish"]
        self.steps = self.build["steps"]

    def step(self, needle):
        return next(step for step in self.steps
                    if needle in step.get("uses", "") or needle in step.get("run", ""))

    def assert_error(self, fragment):
        errors = repo.workflow_errors(self.workflow)
        self.assertTrue(any(fragment in error for error in errors), errors)

    def test_minimal_workflow_and_yaml_on_key(self):
        self.assertIn("on", self.workflow)
        self.assertNotIn(True, self.workflow)
        self.assertEqual(repo.workflow_errors(self.workflow), [])

    def test_names_action_versions_and_hugo_releases_can_change(self):
        self.workflow["env"]["HUGO_VERSION"] = "0.200.10"
        for index, step in enumerate(self.steps):
            step["name"] = "Renamed step %d" % index
            if "uses" in step:
                step["uses"] = step["uses"].partition("@")[0] + "@v9"
        self.workflow["jobs"]["verify"] = self.workflow["jobs"].pop("compile")
        self.workflow["jobs"]["release"] = self.workflow["jobs"].pop("publish")
        self.deploy["needs"] = "verify"
        self.assertEqual(repo.workflow_errors(self.workflow), [])

    def test_pin_can_live_in_the_build_env(self):
        self.build["env"] = self.workflow.pop("env")
        self.assertEqual(repo.workflow_errors(self.workflow), [])

    def test_toolchain_patch_versions_are_allowed(self):
        self.step("setup-node")["with"]["node-version"] = "22.x"
        self.step("setup-python")["with"]["python-version"] = "3.11.11"
        self.step("actions-hugo")["with"]["extended"] = "True"
        self.assertEqual(repo.workflow_errors(self.workflow), [])

    def test_supported_python_minor_upgrades_are_allowed(self):
        for version in ("3.9", "3.11", "3.12.1", "3.13"):
            with self.subTest(version=version):
                self.step("setup-python")["with"]["python-version"] = version
                self.assertEqual(repo.workflow_errors(self.workflow), [])

    def test_equivalent_gate_syntax_and_flag_order(self):
        self.deploy["if"] = "${{ success() && !(github.event_name == 'pull_request') && (github.ref == 'refs/heads/main') }}"
        self.step("upload-pages-artifact")["if"] = "github.event_name == 'push' && github.ref == 'refs/heads/main'"
        self.step("check_posts.py")["run"] = "python scripts/check_posts.py --source=./ --public=./public --clock=${SITE_BUILD_CLOCK}"
        self.step("unittest")["run"] = "python -m unittest discover --verbose --start-directory ./tests"
        self.assertEqual(repo.workflow_errors(self.workflow), [])

    def test_direct_commands_can_share_a_step(self):
        checks = [self.step(needle) for needle in ("check_posts.py", "check_site.py", "search_quality.mjs")]
        self.steps[self.steps.index(checks[0])] = {"run": " &&\n".join(step["run"] for step in checks)}
        self.steps.remove(checks[1])
        self.steps.remove(checks[2])
        self.assertEqual(repo.workflow_errors(self.workflow), [])

    def test_nonfinal_and_list_cannot_mask_a_check_failure(self):
        step = self.step("check_repo.py")
        step["run"] += " && echo checked\necho step-complete"
        self.assert_error("must run repo")

    def test_build_prerequisites_must_not_skip_pr_checks(self):
        self.build["needs"] = ["prepare"]
        prepare = {"if": "github.ref == 'refs/heads/main'", "steps": [{"run": "echo prepare"}]}
        self.workflow["jobs"]["prepare"] = prepare
        self.assert_error("prerequisites must run")
        del prepare["if"]
        self.assertEqual([], repo.workflow_errors(self.workflow))
        prepare["needs"] = ["gated"]
        self.workflow["jobs"]["gated"] = {"if": "false", "steps": [{"run": "echo skip"}]}
        self.assert_error("prerequisites must run")
        del self.workflow["jobs"]["gated"]
        prepare["needs"] = ["compile"]
        self.assert_error("must not contain a cycle")

    def test_duplicate_yaml_keys_rejected_at_all_levels_without_values(self):
        for text in ("on: {}\non: {}\n", "jobs:\n  build:\n    env:\n      TOKEN: sentinel-value\n      TOKEN: another-value\n"):
            with self.subTest(text=text[:10]):
                with self.assertRaises(ValueError) as caught:
                    repo.load_workflow(text)
                self.assertNotIn("sentinel-value", str(caught.exception))
                self.assertNotIn("another-value", str(caught.exception))

    def test_yaml_parse_errors_do_not_echo_scalar_values(self):
        with self.assertRaises(ValueError) as caught:
            repo.load_workflow("env: [sentinel-secret-value\n")
        self.assertNotIn("sentinel-secret-value", str(caught.exception))

    def test_missing_latest_and_duplicate_pin(self):
        original = copy.deepcopy(self.workflow)
        for value in (None, "latest", "0.161", "${{ vars.HUGO_VERSION }}"):
            with self.subTest(value=value):
                self.workflow = copy.deepcopy(original)
                if value is None:
                    del self.workflow["env"]["HUGO_VERSION"]
                else:
                    self.workflow["env"]["HUGO_VERSION"] = value
                self.assert_error("one concrete semver")
        self.workflow = copy.deepcopy(original)
        self.workflow["jobs"]["compile"]["env"] = {"HUGO_VERSION": "0.200.1"}
        self.assert_error("one concrete semver")

    def test_unused_pin_and_version_wiring_loss(self):
        for version in ("0.123.4", "latest", "${{ env.OTHER_VERSION }}", ""):
            with self.subTest(version=version):
                self.step("actions-hugo")["with"]["hugo-version"] = version
                self.assert_error("must consume")
        self.step("actions-hugo")["with"]["hugo-version"] = "${{ env.HUGO_VERSION }}"
        self.deploy["env"] = self.workflow.pop("env")
        self.assert_error("must consume")

    def test_toolchain_input_regressions(self):
        for needle, key, value, error in (
            ("actions-hugo", "extended", "false", "enable Extended"),
            ("checkout", "submodules", "true", "recursive submodules"),
            ("checkout", "fetch-depth", "1", "complete history"),
            ("setup-node", "node-version", "20", "Node 22"),
            ("setup-python", "python-version", "3.8", "Python 3.9+"),
        ):
            with self.subTest(key=key):
                step = self.step(needle)
                old = step["with"][key]
                step["with"][key] = value
                self.assert_error(error)
                step["with"][key] = old

    def test_missing_dependency_tests_or_checks(self):
        for needle, error in (("pip install", "dependencies"), ("unittest", "tests"),
                              ("check_repo.py", "repo"), ("check_posts.py", "posts"),
                              ("check_site.py", "site"), ("search_quality.mjs", "search"),
                              ("verify_browser.sh", "browser")):
            with self.subTest(needle=needle):
                step = self.step(needle)
                index = self.steps.index(step)
                self.steps.pop(index)
                self.assert_error("must run " + error)
                self.steps.insert(index, step)

    def test_skipped_and_failure_suppressed_checks_do_not_count(self):
        step = self.step("check_repo.py")
        original = step["run"]
        for run in ("echo " + original, original + " || true", "if false; then\n" + original + "\nfi",
                    "bash -c '" + original + "'", original + " | cat", original + " --help"):
            with self.subTest(run=run):
                step["run"] = run
                self.assert_error("must run repo")
        step["run"] = original
        for key, value in (("if", "false"), ("continue-on-error", "true"), ("shell", "bash {0}")):
            with self.subTest(key=key):
                step[key] = value
                self.assert_error("must run repo")
                del step[key]

    def test_clock_must_be_shared_and_computed_once(self):
        for needle in ("hugo --gc", "check_posts.py", "check_site.py"):
            with self.subTest(needle=needle):
                step = self.step(needle)
                original = step["run"]
                step["run"] = original.replace("$SITE_BUILD_CLOCK", "2026-01-01T00:00:00Z")
                self.assert_error("must run")
                step["run"] = original
        producer = self.step("GITHUB_ENV")
        self.steps.insert(self.steps.index(producer), copy.deepcopy(producer))
        self.assert_error("one UTC ISO")
        self.steps.remove(producer)
        self.build["env"] = {"SITE_BUILD_CLOCK": "2026-01-01T00:00:00Z"}
        self.assert_error("single GITHUB_ENV")

    def test_duplicate_hugo_clock_flag_is_rejected(self):
        self.step("hugo --gc")["run"] += " --clock 2026-01-01T00:00:00Z"
        self.assert_error("must run hugo")

    def test_local_time_or_unexported_clock_is_rejected(self):
        producer = self.step("GITHUB_ENV")
        original = producer["run"]
        for run in (original.replace("date -u", "date"), original.replace(">>", ">"),
                    original.replace("$GITHUB_ENV", "clock.txt")):
            with self.subTest(run=run):
                producer["run"] = run
                self.assert_error("one UTC ISO")

    def test_build_audience_and_trigger_regressions(self):
        original = copy.deepcopy(self.workflow["on"])
        for triggers in ({"push": {"branches": ["main"]}}, {"pull_request": ""},
                         {"pull_request": "", "push": {"branches": ["dev"]}},
                         {"pull_request": "", "push": {"branches": ["*", "!main"]}},
                         {"pull_request": {"paths": ["content/**"]}, "push": {}},
                         {"pull_request": "", "push": {"branches": ["main"], "paths": ["content/**"]}}):
            with self.subTest(triggers=triggers):
                self.workflow["on"] = triggers
                self.assertTrue(repo.workflow_errors(self.workflow))
        self.workflow["on"] = original
        self.build["if"] = "github.event_name != 'pull_request'"
        self.assert_error("build job must run on PRs")

    def test_all_checks_must_precede_upload(self):
        upload = self.step("upload-pages-artifact")
        self.steps.remove(upload)
        self.steps.insert(self.steps.index(self.step("verify_browser.sh")), upload)
        self.assert_error("all build checks must precede")

    def test_dependencies_and_clock_order(self):
        dependencies = self.step("pip install")
        self.steps.remove(dependencies)
        self.steps.insert(self.steps.index(self.step("hugo --gc")), dependencies)
        self.assert_error("install dependencies before tests")
        clock = self.step("GITHUB_ENV")
        self.steps.remove(clock)
        self.steps.append(clock)
        self.assert_error("clock must precede")

    def test_unsafe_upload_and_deploy_gates(self):
        gates = (None, "true", "github.ref == 'refs/heads/main'",
                 "github.event_name != 'pull_request'",
                 "github.ref == 'refs/heads/main' || github.event_name == 'push'",
                 "always() && github.ref == 'refs/heads/main' && github.event_name != 'pull_request'",
                 "(success() || true) && github.ref == 'refs/heads/main' && github.event_name != 'pull_request'",
                 "(github.ref == 'refs/heads/main' && github.event_name != 'pull_request') || github.ref == 'refs/heads/hidden-branch'")
        for item, error in ((self.step("upload-pages-artifact"), "artifact upload must be main-only"),
                            (self.deploy, "deploy must be main-only")):
            original = item["if"]
            for gate in gates:
                with self.subTest(error=error, gate=gate):
                    if gate is None:
                        item.pop("if", None)
                    else:
                        item["if"] = gate
                    self.assert_error(error)
            item["if"] = original

    def test_deploy_dependency_and_noncancelling_concurrency(self):
        self.deploy["needs"] = ["other-job"]
        self.assert_error("deploy must need")
        self.deploy["needs"] = ["compile"]
        for concurrency in (None, "pages", {"group": "pages", "cancel-in-progress": "true"}, {"group": "pages"}):
            with self.subTest(concurrency=concurrency):
                self.deploy["concurrency"] = concurrency
                self.assert_error("queue runs without cancellation")


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.git("init", "--quiet")
        self.git("update-index", "--add", "--cacheinfo", "160000", "a" * 40, "themes/PaperMod")

    def git(self, *args):
        result = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True)
        self.assertEqual(result.returncode, 0, "fixture Git command failed")

    def write(self, path, text="generated"):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def test_ignored_artifacts_on_disk_are_allowed(self):
        self.write(".gitignore", "public/\nresources/_gen/\n.hugo_build.lock\nassets/jsconfig.json\n")
        for path in ("public/index.html", "resources/_gen/image.png", ".hugo_build.lock", "assets/jsconfig.json"):
            self.write(path)
        self.git("add", ".gitignore")
        self.assertEqual(repo.inventory_errors(self.root), [])

    def test_forced_tracking_is_rejected_using_nul_paths(self):
        self.write(".gitignore", "public/\nresources/_gen/\n.hugo_build.lock\nassets/jsconfig.json\n")
        for path in ("public/space and\nnewline.html", "resources/_gen/cache.txt", ".hugo_build.lock", "assets/jsconfig.json"):
            with self.subTest(path=path):
                self.write(path)
                self.git("add", "--force", "--", path)
                errors = repo.inventory_errors(self.root)
                self.assertTrue(any("tracked generated artifact" in error for error in errors), errors)
                self.git("rm", "--cached", "--quiet", "--", path)

    def test_theme_gitlink_upgrades_are_allowed(self):
        self.git("update-index", "--cacheinfo", "160000", "b" * 40, "themes/PaperMod")
        self.assertEqual(repo.inventory_errors(self.root), [])

    def test_similarly_named_source_paths_are_allowed(self):
        for path in ("publications/post.md", "resources/_generated.txt", "assets/jsconfig-source.json"):
            self.write(path, "source")
            self.git("add", "--", path)
        self.assertEqual(repo.inventory_errors(self.root), [])

    def test_report_bundles_cannot_be_overwritten_by_static_details(self):
        self.write("static/reports/sample/index.html")
        self.git("add", "static/reports/sample/index.html")
        self.assertIn("report detail belongs in a Hugo content bundle", "\n".join(repo.inventory_errors(self.root)))

    def test_search_renderer_uses_dom_nodes_for_index_data(self):
        path = "assets/js/site-search.js"
        self.write(".github/workflows/hugo.yaml", WORKFLOW)
        self.write(path, "element.textContent = row.title;")
        self.assertEqual([], repo.check(self.root))
        self.write(path, "element.innerHTML = row.title;")
        self.assertIn("render index data with DOM nodes and textContent", "\n".join(repo.check(self.root)))

    def test_missing_or_vendored_theme_is_rejected(self):
        self.git("update-index", "--force-remove", "themes/PaperMod")
        self.assertTrue(any("gitlink" in error for error in repo.inventory_errors(self.root)))
        self.write("themes/PaperMod/theme.toml", "name = 'PaperMod'")
        self.git("add", "themes/PaperMod/theme.toml")
        self.assertTrue(any("gitlink" in error for error in repo.inventory_errors(self.root)))

    def test_cli_errors_do_not_echo_yaml_credentials(self):
        self.write(".github/workflows/hugo.yaml", "env: [sentinel-secret-value\n")
        result = subprocess.run([sys.executable, str(SCRIPT), "--source", str(self.root)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("sentinel-secret-value", result.stdout + result.stderr)
        self.assertIn("invalid workflow YAML", result.stdout)


if __name__ == "__main__":
    unittest.main()
