# Njx'Log

Personal technical blog on the engineering side of LLM training, built with
[Hugo](https://gohugo.io/) and the
[PaperMod](https://github.com/adityatelange/hugo-PaperMod) theme and hosted on
GitHub Pages。中文为默认语言，文章提供 `/en/` 下的英文版本；交互报告正文保持中文。

Production: <https://njx-njx.github.io/>

## Local setup

Requires Hugo Extended (the version pinned in `.github/workflows/hugo.yaml`),
Node 22 and Python 3.9+ (CI uses Python 3.11).

```bash
brew install hugo                         # other platforms: https://gohugo.io/installation/
git submodule update --init --recursive   # PaperMod theme
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r scripts/requirements-checks.txt
hugo server -D                            # http://localhost:1313, drafts included
```

## Checks

From the repository root, run the build and static checks:

```bash
bash scripts/verify.sh
```

CI also runs Chromium checks for search, reports and article navigation before
uploading the Pages artifact. To run those locally:

```bash
npm ci --prefix scripts
npm exec --prefix scripts --no -- playwright install --only-shell chromium
bash scripts/verify.sh --browser
```

The article fixture is mounted from `tests/fixtures/browser/` into a separate
temporary Hugo build. Set `BLOG_PLAYWRIGHT_MODULE` to use an existing Playwright
installation or `BLOG_CHROME_PATH` to use a local Chrome executable. Run
`hugo server` to open the site in DevTools for interactive debugging.

## Writing

- Posts live in `content/posts/` as `<slug>.md` (Chinese) and `<slug>.en.md`
  (English).
- 中文交互报告放在 `content/reports/<slug>/`，与配套文章同名。
  Hugo 使用报告专用模板生成 `/reports/<slug>/`，中英文报告列表指向同一个详情页。
  报告文件结构见 [报告模板](docs/report-template.md)。
- Conventions, layout overrides and gotchas are in [AGENTS.md](AGENTS.md).

The content checker scans all bilingual content, including helper pages and
nested posts. It compares parsed metadata, headings, code, math and resolved
links; translated prose and metadata may differ. Published HTML paths come
from `hugo list all`, so bundles use Hugo's actual routes.
With `--public`, effective dates and inherited draft settings also come from
Hugo. Source-only mode checks directly declared dates and draft intent.

Future nondraft publication fails unless `scheduled: true` explicitly records
an intentional schedule. That flag only exempts the future page from this
check: Pages still needs a later build to publish it. Drafts and expired
content need no production HTML.

The generated-site check covers local links/resources/anchors, report listings
and startup dependencies, translation switches, search-index coverage,
and RSS identity/full text/MathML. Search and Archive helper pages stay out of
RSS; `searchHidden`, `hiddenInRss` and an explicit RSS limit remain respected.
Browser layout, focus, theme contrast and scientific correctness need separate
review. The CI check supports direct Bash check commands and the documented
main/PR gates; larger workflow refactors must update its fixtures.

## Deployment

Pushing to `main` builds, checks and deploys the site through
`.github/workflows/hugo.yaml`.
