#!/usr/bin/env bash
set -euo pipefail

production_build="$(cd "${1:-public}" && pwd)"
cd "$(dirname "${BASH_SOURCE[0]}")/.."
fixture_build="$(mktemp -d)"
trap 'rm -rf -- "$fixture_build"' EXIT
clock="${SITE_BUILD_CLOCK:-$(date -u '+%Y-%m-%dT%H:%M:%SZ')}"

hugo --environment production --gc --minify --clock "$clock" \
    --config hugo.yaml,tests/fixtures/browser/hugo.yaml --destination "$fixture_build"
node scripts/browser_checks.mjs "$production_build" "$fixture_build"
