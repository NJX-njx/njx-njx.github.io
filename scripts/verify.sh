#!/usr/bin/env bash
set -euo pipefail

if [[ $# -gt 1 || ( $# -eq 1 && $1 != --browser ) ]]; then
    echo "Usage: bash scripts/verify.sh [--browser]" >&2
    exit 2
fi

cd "$(dirname "${BASH_SOURCE[0]}")/.."
python_bin="${BLOG_CHECK_PYTHON:-python3}"
build_dir="$(mktemp -d)"
trap 'rm -rf -- "$build_dir"' EXIT
clock="${SITE_BUILD_CLOCK:-$(date -u '+%Y-%m-%dT%H:%M:%SZ')}"

"$python_bin" -m unittest discover -s tests
"$python_bin" scripts/check_repo.py
hugo --environment production --gc --minify --clock "$clock" --destination "$build_dir"
"$python_bin" scripts/check_posts.py --source . --public "$build_dir" --clock "$clock"
"$python_bin" scripts/check_site.py "$build_dir" --source . --clock "$clock"
node scripts/search_quality.mjs "$build_dir"

if [[ ${1:-} == --browser ]]; then
    node scripts/browser_checks.mjs "$build_dir"
fi
