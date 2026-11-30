#!/usr/bin/env python3
"""Check tracked build artifacts, the theme gitlink, and this site's CI contract.

Usage: python3 scripts/check_repo.py [--source .]

YAML is parsed as strings, rejecting duplicate keys. Action versions, job IDs,
step names, and the concrete Hugo release are not pinned by this check.

This is a deliberately bounded static check, not a shell/GitHub interpreter.
Required commands must be direct Bash invocations, separated by newlines, `;`
or a final `&&` list, in unconditional steps without continue-on-error. Wrappers, control
flow, pipes, redirects and `||` do not count as checks. The clock producer is
an echo of SITE_BUILD_CLOCK from UTC `date`, appended to GITHUB_ENV. Gates
support ref/event comparisons, boolean operators, parentheses and success().
Refactors outside that subset must update the contract and its fixtures.
Diagnostics never include YAML scalar values or subprocess stderr.
"""
import argparse
import ast
import fnmatch
import itertools
import pathlib
import re
import shlex
import subprocess

import yaml


class UniqueKeyLoader(yaml.BaseLoader):
    def construct_mapping(self, node, deep=False):
        mapping = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in mapping:
                raise ValueError("duplicate or invalid YAML key at line %d" %
                                 (key_node.start_mark.line + 1))
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


def load_workflow(text):
    try:
        workflow = yaml.load(text, Loader=UniqueKeyLoader)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        location = " at line %d" % (mark.line + 1) if mark else ""
        raise ValueError("invalid workflow YAML" + location) from None
    if not isinstance(workflow, dict):
        raise ValueError("workflow must be a YAML mapping")
    return workflow


def inventory_errors(source):
    result = subprocess.run(["git", "-C", str(source), "ls-files", "--stage", "-z"],
                            capture_output=True, check=False)
    if result.returncode:
        return ["cannot read Git index"]
    errors = []
    theme = []
    for record in result.stdout.split(b"\0"):
        if not record:
            continue
        metadata, path = record.split(b"\t", 1)
        mode, _oid, stage = metadata.split()
        if (path in (b".hugo_build.lock", b"assets/jsconfig.json") or
                any(path == prefix or path.startswith(prefix + b"/")
                    for prefix in (b"public", b"resources/_gen"))):
            errors.append("tracked generated artifact: %r" %
                          path.decode("utf-8", errors="replace"))
        if path.startswith(b"static/reports/") and path.endswith(b"/index.html"):
            errors.append("report detail belongs in a Hugo content bundle: %r" %
                          path.decode("utf-8", errors="replace"))
        if path == b"themes/PaperMod":
            theme.append((mode, stage))
    if theme != [(b"160000", b"0")]:
        errors.append("themes/PaperMod must be a stage-0 Git gitlink (mode 160000)")
    return errors


def action(step, name):
    uses = step.get("uses", "")
    return isinstance(uses, str) and uses.partition("@")[0].lower() == name


def unconditional(item):
    gate = item.get("if", "true").strip()
    if gate.startswith("${{") and gate.endswith("}}"):
        gate = gate[3:-2].strip()
    return gate in ("true", "success()") and item.get("continue-on-error", "false") == "false"


def main_only(gate):
    """Evaluate a small expression grammar over all mentioned ref/event values."""
    if not isinstance(gate, str):
        return False
    gate = gate.strip()
    if gate.startswith("${{") and gate.endswith("}}"):
        gate = gate[3:-2]
    token = re.compile(r"github\.(?:ref|event_name)|'(?:[^']|'')*'|\"[^\"]*\"|"
                       r"&&|\|\||==|!=|!|\(|\)|\btrue\b|\bfalse\b|success\(\)")
    translated = []
    literals = {"refs/heads/main", "refs/heads/other", "refs/pull/1/merge",
                "push", "pull_request", "workflow_dispatch", "other"}
    cursor = 0
    for match in token.finditer(gate):
        if gate[cursor:match.start()].strip():
            return False
        word = match.group()
        if word[0] in "\"'":
            value = word[1:-1].replace("''", "'")
            literals.add(value)
            translated.append(repr(value))
        else:
            translated.append({"github.ref": "ref", "github.event_name": "event",
                               "&&": "and", "||": "or", "!": "not",
                               "true": "True", "false": "False",
                               "success()": "success"}.get(word, word))
        cursor = match.end()
    if gate[cursor:].strip():
        return False

    def evaluate(node, ref, event, success=True):
        if isinstance(node, ast.Constant) and isinstance(node.value, (str, bool)):
            return node.value
        if isinstance(node, ast.Name) and node.id in ("ref", "event", "success"):
            return {"ref": ref, "event": event, "success": success}[node.id]
        if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
            values = [evaluate(value, ref, event, success) for value in node.values]
            if not all(isinstance(value, bool) for value in values):
                raise ValueError
            return all(values) if isinstance(node.op, ast.And) else any(values)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            value = evaluate(node.operand, ref, event, success)
            if not isinstance(value, bool):
                raise ValueError
            return not value
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            left = evaluate(node.left, ref, event, success)
            right = evaluate(node.comparators[0], ref, event, success)
            if isinstance(node.ops[0], ast.Eq):
                return left == right
            if isinstance(node.ops[0], ast.NotEq):
                return left != right
        raise ValueError

    try:
        expression = ast.parse(" ".join(translated), mode="eval").body
        if evaluate(expression, "refs/heads/main", "push") is not True:
            return False
        for ref, event in itertools.product(literals, repeat=2):
            value = evaluate(expression, ref, event)
            if not isinstance(value, bool):
                return False
            if value and (ref != "refs/heads/main" or event == "pull_request"):
                return False
            # Naming a status function disables GitHub's implicit success gate.
            if "success" in translated and evaluate(expression, ref, event, False):
                return False
        return True
    except (SyntaxError, ValueError):
        return False


def direct_commands(step, shell):
    if not unconditional(step) or step.get("shell", shell) != "bash":
        return []
    run = step.get("run", "")
    if not isinstance(run, str):
        return []
    try:
        lexer = shlex.shlex(run, posix=True, punctuation_chars="\n;&|()<>")
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return []
    groups, group, current = [], [], []
    for word in tokens + ["\n"]:
        if word and all(char in "\n;&|()<>" for char in word):
            if word.strip() not in ("", ";", "&&"):
                return []
            if current:
                group.append(current)
                current = []
            if word.strip() != "&&" and group:
                groups.append(group)
                group = []
        else:
            current.append(word)
    # Reject the whole step if it uses shell constructs we cannot establish run.
    control = {"if", "then", "else", "elif", "fi", "for", "while", "until", "do",
               "done", "case", "esac", "function", "exit", "return", "exec", "set"}
    commands = [cmd for item in groups for cmd in item]
    if any(cmd[0] in control or cmd[0].startswith("!") for cmd in commands):
        return []
    # A failed nonfinal && list can be masked by a later successful command.
    # Standalone commands retain Bash -e behavior; a final list retains status.
    return [cmd for i, item in enumerate(groups)
            if len(item) == 1 or i == len(groups) - 1 for cmd in item]


def options(args):
    """Parse the small CLI shared by the site checks, independent of flag order."""
    positional, values = [], {}
    index = 0
    while index < len(args):
        word = args[index]
        if word.startswith("--"):
            flag, equals, value = word.partition("=")
            if flag not in ("--clock", "--source", "--public") or flag in values:
                return None, {}
            if not equals:
                index += 1
                if index == len(args):
                    return None, {}
                value = args[index]
            values[flag] = value
        elif word.startswith("-"):
            return None, {}
        else:
            positional.append(word)
        index += 1
    return positional, values


def path_is(value, expected):
    return isinstance(value, str) and str(pathlib.PurePosixPath(value)) == expected


def command_kind(cmd):
    clock = {"$SITE_BUILD_CLOCK", "${SITE_BUILD_CLOCK}"}
    if cmd[0] == "hugo" and "--gc" in cmd and "--minify" in cmd:
        if any(flag in cmd for flag in ("--help", "-h", "version", "server")):
            return None
        values = [cmd[i + 1] if i + 1 < len(cmd) else ""
                  for i, arg in enumerate(cmd) if arg == "--clock"]
        values.extend(arg[8:] for arg in cmd if arg.startswith("--clock="))
        if len(values) == 1 and values[0] in clock:
            return "hugo"
    if (cmd[0] == "node" and len(cmd) == 3 and
            path_is(cmd[1], "scripts/search_quality.mjs") and path_is(cmd[2], "public")):
        return "search"
    if (cmd[0] == "bash" and len(cmd) == 3 and
            path_is(cmd[1], "scripts/verify_browser.sh") and path_is(cmd[2], "public")):
        return "browser"
    if cmd[0] not in ("python", "python3", "python3.11"):
        return None
    args = cmd[1:]
    if args[:3] == ["-m", "pip", "install"] and len(args) == 5:
        if args[3] in ("-r", "--requirement") and path_is(args[4], "scripts/requirements-checks.txt"):
            return "dependencies"
    if args[:3] == ["-m", "unittest", "discover"]:
        rest = args[3:]
        verbose = [arg for arg in rest if arg in ("-v", "--verbose")]
        rest = [arg for arg in rest if arg not in ("-v", "--verbose")]
        if verbose and len(rest) == 2 and rest[0] in ("-s", "--start-directory") and path_is(rest[1], "tests"):
            return "tests"
    if not args:
        return None
    script = str(pathlib.PurePosixPath(args[0]))
    positional, flags = options(args[1:])
    if script == "scripts/check_repo.py" and positional == [] and (not flags or flags == {"--source": "."}):
        return "repo"
    if flags.get("--clock") not in clock or not path_is(flags.get("--source"), "."):
        return None
    if script == "scripts/check_posts.py" and positional == [] and path_is(flags.get("--public"), "public"):
        return "posts"
    if script == "scripts/check_site.py" and len(positional or []) == 1 and path_is(positional[0], "public") and "--public" not in flags:
        return "site"
    return None


def clock_producer(step):
    if not unconditional(step):
        return False
    try:
        cmd = shlex.split(step.get("run", ""), comments=True)
        if len(cmd) != 4 or cmd[0] != "echo" or cmd[2] != ">>" or cmd[3] not in ("$GITHUB_ENV", "${GITHUB_ENV}"):
            return False
        prefix = "SITE_BUILD_CLOCK=$("
        if not cmd[1].startswith(prefix) or not cmd[1].endswith(")"):
            return False
        date = shlex.split(cmd[1][len(prefix):-1])
        return len(date) == 3 and date[0] == "date" and set(date[1:]) == {"-u", "+%Y-%m-%dT%H:%M:%SZ"}
    except ValueError:
        return False


def workflow_errors(workflow):
    errors = []

    def require(ok, message):
        if not ok:
            errors.append(message)

    triggers = workflow.get("on", {})
    require(isinstance(triggers, dict) and "pull_request" in triggers,
            "workflow must build pull requests")
    push = triggers.get("push") if isinstance(triggers, dict) else None
    branches = push.get("branches", ["main"]) if isinstance(push, dict) else ["main"]
    includes_main = False
    if isinstance(branches, list):
        for pattern in branches:
            if isinstance(pattern, str) and fnmatch.fnmatchcase("main", pattern.lstrip("!")):
                includes_main = not pattern.startswith("!")
    require(isinstance(triggers, dict) and "push" in triggers and
            includes_main and
            (not isinstance(push, dict) or not any(key in push for key in ("branches-ignore", "paths", "paths-ignore"))) and
            (not isinstance(push, dict) or "tags" not in push or "branches" in push),
            "workflow must build every main push")
    pr = triggers.get("pull_request") if isinstance(triggers, dict) else None
    require(not isinstance(pr, dict) or not any(key in pr for key in ("branches", "branches-ignore", "paths", "paths-ignore", "types")),
            "pull-request builds must not be filtered")

    jobs = workflow.get("jobs", {})
    if not isinstance(jobs, dict) or any(not isinstance(job, dict) for job in jobs.values()):
        return errors + ["workflow jobs must be mappings"]
    for job in jobs.values():
        if not isinstance(job.get("steps", []), list) or any(not isinstance(step, dict) for step in job.get("steps", [])):
            return errors + ["workflow steps must be mappings"]
    builds = [(key, job) for key, job in jobs.items()
              if any(action(step, "peaceiris/actions-hugo") for step in job.get("steps", []))]
    deploys = [(key, job) for key, job in jobs.items()
               if any(action(step, "actions/deploy-pages") for step in job.get("steps", []))]
    if len(builds) != 1 or len(deploys) != 1:
        return errors + ["workflow needs one Hugo build job and one Pages deploy job"]
    build_id, build = builds[0]
    _deploy_id, deploy = deploys[0]
    steps = build["steps"]
    require(unconditional(build), "build job must run on PRs and main pushes without continue-on-error")

    checked, active = set(), set()
    def check_prerequisites(identity):
        if identity in active:
            require(False, "build prerequisites must not contain a cycle")
            return
        if identity in checked:
            return
        active.add(identity)
        needs = jobs[identity].get("needs", [])
        needs = [needs] if isinstance(needs, str) else needs
        if not isinstance(needs, list) or any(not isinstance(key, str) for key in needs):
            require(False, "build prerequisites must be job names")
            needs = []
        for key in needs:
            if key not in jobs:
                require(False, "build prerequisite job does not exist")
            else:
                require(unconditional(jobs[key]), "build prerequisites must run on PRs and main without conditional gates")
                check_prerequisites(key)
        active.remove(identity)
        checked.add(identity)
    check_prerequisites(build_id)

    envs = [workflow.get("env", {})]
    for job in jobs.values():
        envs.append(job.get("env", {}))
        envs.extend(step.get("env", {}) for step in job.get("steps", []))
    if any(not isinstance(env, dict) for env in envs):
        return errors + ["workflow env values must be mappings"]
    pins = [env["HUGO_VERSION"] for env in envs if "HUGO_VERSION" in env]
    semver = r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    require(len(pins) == 1 and isinstance(pins[0], str) and re.fullmatch(semver, pins[0]) is not None,
            "define one concrete semver HUGO_VERSION")
    require(not any("SITE_BUILD_CLOCK" in env for env in envs),
            "SITE_BUILD_CLOCK must come from the single GITHUB_ENV clock producer")

    def setup(name):
        found = [(i, step) for i, step in enumerate(steps) if action(step, name)]
        require(len(found) == 1, "build needs one " + name + " step")
        if len(found) != 1:
            return -1, {}, {}
        index, step = found[0]
        require(unconditional(step), name + " must run unconditionally without continue-on-error")
        inputs = step.get("with", {})
        return index, step, inputs if isinstance(inputs, dict) else {}

    checkout_i, _checkout, checkout = setup("actions/checkout")
    hugo_i, hugo_step, hugo = setup("peaceiris/actions-hugo")
    node_i, _node_step, node = setup("actions/setup-node")
    python_i, _python_step, python = setup("actions/setup-python")
    require(checkout.get("submodules") == "recursive" and checkout.get("fetch-depth") == "0",
            "checkout needs recursive submodules and complete history (fetch-depth 0)")
    require(str(hugo.get("extended", "")).lower() == "true", "Hugo setup must enable Extended")
    effective_env = dict(workflow.get("env", {}), **build.get("env", {}))
    effective_env.update(hugo_step.get("env", {}))
    version = hugo.get("hugo-version", "")
    require(isinstance(version, str) and re.fullmatch(r"\$\{\{\s*env\.HUGO_VERSION\s*\}\}", version) is not None and
            effective_env.get("HUGO_VERSION") in pins,
            "Hugo setup must consume the HUGO_VERSION pin from its effective env")
    require(re.fullmatch(r"22(?:\.(?:x|\d+)(?:\.(?:x|\d+))?)?", str(node.get("node-version", ""))) is not None,
            "build must set up Node 22")
    python_version = re.fullmatch(r"3\.(\d+)(?:\.(?:x|\d+))?", str(python.get("python-version", "")))
    require(python_version is not None and int(python_version.group(1)) >= 9,
            "build must pin a supported Python 3.9+ minor version")

    shell = build.get("defaults", workflow.get("defaults", {})).get("run", {}).get("shell", "bash")
    commands = [(i, j, command_kind(cmd)) for i, step in enumerate(steps)
                for j, cmd in enumerate(direct_commands(step, shell))]
    required = ("dependencies", "tests", "repo", "hugo", "posts", "site", "search", "browser")
    positions = {}
    for kind in required:
        found = [(i, j) for i, j, name in commands if name == kind]
        require(bool(found), "build must run " + kind + " command with the supported contract")
        if found:
            positions[kind] = found[0]
            require(checkout_i < found[0][0], "checkout must precede " + kind)
    clocks = [i for i, step in enumerate(steps) if clock_producer(step) and step.get("shell", shell) == "bash"]
    require(len(clocks) == 1, "build must compute one UTC ISO SITE_BUILD_CLOCK into GITHUB_ENV")
    if "hugo" in positions:
        require(checkout_i < positions["hugo"][0] and hugo_i < positions["hugo"][0] and
                len(clocks) == 1 and clocks[0] < positions["hugo"][0],
                "checkout, Hugo setup and clock must precede the Hugo build")
        for kind in ("posts", "site", "search", "browser"):
            if kind in positions:
                require(positions["hugo"] < positions[kind], kind + " check must follow the Hugo build")
    if "dependencies" in positions:
        require(python_i < positions["dependencies"][0], "Python setup must precede dependency installation")
        for kind in ("tests", "repo", "posts", "site"):
            if kind in positions:
                require(positions["dependencies"] < positions[kind], "install dependencies before " + kind)
    if "search" in positions:
        require(node_i < positions["search"][0], "Node setup must precede search checks")
    if "browser" in positions:
        require(node_i < positions["browser"][0], "Node setup must precede browser checks")

    uploads = [(key, i, step) for key, job in jobs.items()
               for i, step in enumerate(job.get("steps", [])) if action(step, "actions/upload-pages-artifact")]
    require(len(uploads) == 1, "workflow needs one Pages artifact upload")
    for key, i, upload in uploads:
        require(key == build_id and all(kind in positions and positions[kind][0] < i for kind in required),
                "all build checks must precede Pages artifact upload in the build job")
        require(main_only(upload.get("if")), "Pages artifact upload must be main-only and exclude PRs")
        require(upload.get("continue-on-error", "false") == "false", "Pages artifact upload must not continue on error")
        inputs = upload.get("with", {})
        require(isinstance(inputs, dict) and path_is(inputs.get("path"), "public"), "Pages artifact must upload public/")
    needs = deploy.get("needs", [])
    require(build_id in (needs if isinstance(needs, list) else [needs]), "deploy must need the build job")
    require(main_only(deploy.get("if")), "deploy must be main-only and exclude PRs")
    require(deploy.get("continue-on-error", "false") == "false", "deploy must not continue on error")
    concurrency = deploy.get("concurrency", workflow.get("concurrency", {}))
    require(isinstance(concurrency, dict) and bool(concurrency.get("group")) and concurrency.get("cancel-in-progress") == "false",
            "deployment concurrency must queue runs without cancellation")
    return errors


def check(source):
    errors = inventory_errors(source)
    search_renderer = source / "assets/js/site-search.js"
    if search_renderer.is_file():
        search_source = search_renderer.read_text(encoding="utf-8")
        if re.search(r'\b(?:innerHTML|outerHTML)\s*=(?!=)|\binsertAdjacentHTML\s*\(', search_source):
            errors.append("assets/js/site-search.js: render index data with DOM nodes and textContent")
    try:
        workflow = load_workflow((source / ".github/workflows/hugo.yaml").read_text(encoding="utf-8"))
        errors.extend(workflow_errors(workflow))
    except OSError:
        errors.append("cannot read .github/workflows/hugo.yaml")
    except (ValueError, TypeError, AttributeError):
        # Malformed structures must fail closed, without echoing their contents.
        errors.append("invalid workflow YAML or unsupported workflow structure")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=pathlib.Path, default=pathlib.Path("."))
    args = parser.parse_args()
    errors = check(args.source)
    if errors:
        for error in errors:
            print("FAIL " + error)
        return 1
    print("OK   Git inventory and CI contracts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
