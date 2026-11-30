# AGENTS.md 中文版

本文是 [AGENTS.md](AGENTS.md) 的中文译本，供阅读和对照。命令、路径和配置键保留原文形式。

面向参与 **Njx'Log**（`njx-njx.github.io`）项目的 AI 编程代理。

## 项目介绍

这是一个个人技术博客，使用 Hugo + PaperMod 构建，并部署到 GitHub Pages。
内容聚焦 LLM 训练的工程实践，包括 harness 与 rollout 系统、模型架构、
中期训练与后训练、评测与基准、推理 RL 与 agentic RL、RSI，以及数据合成。

站点支持双语：中文默认位于 `/`，英文位于 `/en/`。Hugo 内容页使用
`<name>.md`（中文）与 `<name>.en.md`（英文）配对，页面头部的语言切换链接跳转到当前页的译文。
`static/reports/` 中的交互报告保持中文，两种语言的报告目录链接到同一份报告。

线上地址：<https://njx-njx.github.io/>

## 基本信息

- 必须使用 Hugo **Extended**；配置文件是 `hugo.yaml`，不能改用 `hugo.toml`。
- 主题通过 Git 子模块放在 `themes/PaperMod/` 中，**禁止直接修改**。
- 每个 Pull Request 都会触发 GitHub Actions 构建并运行全部检查；推送到 `main`
  后，同一工作流还会部署到 Pages，通常约需 1 分钟。
- Hugo 版本只在 `.github/workflows/hugo.yaml` 的 `HUGO_VERSION` 中固定一次。
  Cloud Agent 环境的安装脚本也固定同一版本，升级时必须同步修改。
- 使用 `gh run list` 检查部署状态，使用 `curl` 核验线上 CSS／HTML。

## 仓库结构

```text
content/posts/              博客文章：<slug>.md（zh）+ <slug>.en.md（en）
content/about(.en).md       关于页，包含 FAQ
content/search(.en).md      搜索页（layout: site-search）
content/archives(.en).md    归档页（layout: archives）
content/reports(.en).md     报告目录（layout: reports）
content/series/<key>/       系列标题（_index.md / _index.en.md）；tags/ 和
                            posts/ 存放普通的 _index(.en).md 栏目页
hugo.yaml                   站点配置；按语言设置菜单和参数
i18n/zh.yaml, i18n/en.yaml  自定义模板使用的翻译文本
layouts/_default/           模板覆盖：
  reports.html              报告卡片：列出存在 static/reports/<slug>/ 的文章
  site-search.html          基于内容分块的搜索界面，加载下方的 site-search.css
  index.json                基于内容分块的搜索索引，按标题章节生成记录
  single.html               主题的单页模板，加上侧边目录和抽屉
  _markup/render-passthrough.html      构建时渲染公式（KaTeX）
  _markup/render-passthrough.rss.xml   为 RSS 渲染同样的公式（MathML）
  _markup/render-link.rss.xml          将 RSS 中的站内链接改为绝对地址
layouts/posts/single.html   文章布局，包含独立的目录与旁注（见 docs/article-reader.md）
layouts/partials/           header.html（主题头部和当前页面的语言切换）、
                            social_icons.html（X 图标）、toc.html、
                            extend_head.html（含公式页面的 KaTeX CSS）、
                            extend_post_content.html（系列导航框）
assets/css/extended/        在主题样式之后自动加载：
  pagination.css            分页按钮样式覆盖
  side-toc.css              侧边目录布局和抽屉，适用于桌面端与移动端
  math.css                  窄屏上的块级公式可横向滚动
  series.css                系列导航框样式
assets/css/site-search.css  搜索页样式，仅由 site-search.html 加载
assets/js/                  site-search.js（搜索页脚本，由 js.Build 打包）、
                            search-core.js（排序逻辑，与测试共用）、
                            toc-drawer.js、report.js（报告主题辅助脚本）
assets/css/report.css       报告样式；与 report.js 一起发布到 /reports/
scripts/                    search_quality.mjs（搜索排序测试）、
                            check_posts.py（解析双语源文件并检查 Hugo 原生发布结果）、
                            check_site.py（HTML／资源、报告、搜索、语言和 RSS 检查）、
                            check_repo.py（Git 索引和 CI 约束检查）、
                            site_html.py（共用的 HTML 检查工具）、
                            requirements-checks.txt（固定版本的检查依赖）、
                            adapt_report.py（将报告接入博客主题）
tests/                      源文件、构建产物和 CI 的正确／错误样例
static/reports/<slug>/      中文交互报告 HTML，依赖共享的 report.css／report.js
static/blog-icon.png        站点标志和 favicon 的源图，取自封面中的头像
static/favicon-16x16.png, favicon-32x32.png, apple-touch-icon.png,
  safari-pinned-tab.svg     主题头部按默认命名约定引用 mask-icon
static/blog-cover.jpg       OG 分享图片
.github/workflows/hugo.yaml 部署工作流
.github/copilot-instructions.md  指向 AGENTS.md 的入口，不要在其中重复维护规则
```

## 项目内 Skills

项目内的创作 skills 放在 `.agents/skills/` 中，与本仓库一起进行版本管理：

- `njx-writing`：文章起草、修改、翻译与内容结构组织。
- `njx-figure`：技术示意图、科学图表、图注和导出质量。
- `njx-interactive`：图形动效、参数控件和交互演示。

这些是持续调整的创作指导。结构按内容需要选择，文章和报告保留各自的模板及组织方式。

## 常用命令

```bash
# 安装环境（macOS）
brew install hugo
git submodule update --init --recursive
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r scripts/requirements-checks.txt

# 本地开发
hugo server -D                      # 显示草稿
hugo server                         # 仅显示正式发布内容

# 构建和检查；每个 Pull Request 的 CI 都运行同样的步骤
python -m unittest discover -s tests -v
python scripts/check_repo.py
SITE_BUILD_CLOCK="$(date -u +'%Y-%m-%dT%H:%M:%SZ')"
hugo --gc --minify --clock "$SITE_BUILD_CLOCK"
python scripts/check_posts.py --clock "$SITE_BUILD_CLOCK" --public public
python scripts/check_site.py public --clock "$SITE_BUILD_CLOCK"
node scripts/search_quality.mjs public

# 推送到 main 即触发部署，随后查看运行状态
gh run list --limit 3
```

## 工作流程

### 维护检查

- 检查依赖的版本固定在 `scripts/requirements-checks.txt` 中；支持 Python 3.9+，
  CI 使用 3.11。Hugo 构建、源文件检查和构建产物检查必须使用同一个 `SITE_BUILD_CLOCK`。
- 每条新增规则都要有一个正确样例和一个会失败的回归样例。按 YAML 和 Markdown
  的实际语义解析，不固定键的顺序、翻译后的正文或完整 HTML／CSS 输出快照。
- 双语配对检查覆盖整个内容目录。标题结构、代码、公式和链接保持等价；
  title、summary、description 和 placeholder 可以翻译，别名使用对应语言的路径。
  行内代码词项可以调整顺序。
- 发布日期在未来的非草稿文章必须显式设置 `scheduled: true`。这项豁免不会安排构建任务。
  草稿和已过期页面依据 Hugo 原生元数据及统一时钟排除。
- 报告启动时，必须在页面头部同步加载一次经典脚本 `/reports/report.js`，
  位置在共享 CSS 之后、绘图脚本之前。适配器接受经典脚本的属性，跳过 JSON、模块和外部脚本的正文。
  使用临时副本验证；CI 不得改写已纳入 Git 跟踪的报告。
- 构建产物检查只检查静态 DOM 和引用，不检查运行时生成的组件。
  布局、键盘焦点、存储不可用及明暗主题行为仍需浏览器验证。
- 检查 Git 是否跟踪了构建产物，不要仅因磁盘上存在已忽略的构建目录而报错。
  工作流验证不应依赖步骤名称或具体 Hugo 版本；超出已支持的直接命令／门禁语法范围的重构必须补充样例。

### 添加博客文章

1. 运行 `hugo new content posts/<kebab-case-slug>.md`，再复制草稿为
   `<kebab-case-slug>.en.md`，让两份文件使用同一个日期。
2. `date` 使用 `+08:00` 时区，`tags` 使用小写。运行检查前在两份草稿里各填写一行
   `summary`。准备发布之前保持 `draft: true`。
3. `title` 应简短，让列表卡片中的标题能显示在一行内。
   建议约 46 个显示单位：中日韩字符约计 2，ASCII 字符约计 1。
4. 中文版使用 `.md`，英文版使用 `.en.md`。
   `date`、`tags` 和标题结构保持一致，翻译 `title` 与 `summary`。
   指向其他文章的链接使用相同语言的路径：中文为 `/posts/...`，英文为 `/en/posts/...`。
   报告链接统一保持 `/reports/<slug>/`，因为报告正文只有中文。
5. 引用其他文章时使用文章名称和链接，不使用“昨天那篇”“本周的文章”“今天的文章”等时间说法。
   文章的使用寿命长于发布当周。
6. 多篇组成的系列，在每篇文章的两种语言版本中都添加 `series: ["<key>"]`。
   系列标题位于 `content/series/<key>/_index.md` 和 `_index.en.md`。
   每篇文章末尾的系列导航框由 `layouts/partials/extend_post_content.html` 生成，按日期列出各篇文章。
7. 本地构建，并确认两种语言的文章卡片都正常显示。

### 添加交互报告

1. 将中文报告放在 `static/reports/<slug>/index.html`，`<slug>` 与
   `content/posts/<slug>.md` 对应。报告依赖共享资源，并非完全自包含文件。
2. 运行 `python3 scripts/adapt_report.py static/reports/<slug>/index.html`。
   该操作是幂等的：移除报告自己的字体，引用 `/reports/report.css` 和 `/reports/report.js`，
   添加站点头部及 OG 标签，并将报告脚本中的颜色统一接入博客的明暗主题。
   中性色使用 `RC("--token")`，固定颜色使用 `RD("#hex")`，在深色背景上会提亮；
   rgba() 颜色使用 `RA(color, alpha)`。
3. 完成上述步骤即完成登记：`/reports/` 自动列出所有存在对应报告目录的文章，
   使用文章本身的标题、摘要和日期，并按日期从新到旧排列，无须维护额外的登记表。
4. 检查桌面、320/390px 窄屏和两种主题，包括章节跳转、滑杆、下钻卡与刷新保留。
   图表在加载时解析配色，因此切换主题会重载页面；存储不可用时使用页面参数
   `report-theme` 保持本页配色，链接和 hash 不受影响，不保证跨页保存。
5. 共享层只有 `assets/css/report.css` 和 `assets/js/report.js`，经 Hugo 发布到
   `/reports/`。不要叠加另一套头部或 Canvas/SVG 反色滤镜。
   `adapt_report.py` 应幂等，重新运行不得修改正文、数据或产生重复引用。

### 修改样式

- 博客 CSS 覆盖放在 `assets/css/extended/*.css`，报告共享样式放在
  `assets/css/report.css`；不要编辑主题子模块。
- 站点遵循读者的明暗主题偏好。颜色必须使用 PaperMod 的主题变量：
  `--theme`、`--entry`、`--code-bg`、`--border`、`--primary`、`--secondary` 和 `--tertiary`，
  不使用写死的浅色或深色值。视觉约定为：背景表面使用 `var(--entry)`，
  边框使用 1px 的 `var(--border)`，圆角从 `var(--radius)` 到 12px；
  文字默认使用 `--secondary`，悬停时切换为 `--primary`。

## 配置注意事项

- 中文语言键和 `defaultContentLanguage` 必须为 `"zh"`。主题只提供 `zh.yaml`，
  使用 `zh-cn` 会静默丢失所有翻译，例如“下一页”按钮文字会变为空白。
- 不要在内容的 front matter 中设置 `url:`。默认路径已能生成 `/about/` 和 `/en/about/`；
  显式设置 `url:` 会把两种语言固定到同一条路径。
- `layouts/partials/header.html` 是主题头部模板的副本，只有一处改动：
  语言链接指向当前页的译文，如果没有译文则回退到另一种语言的首页，并使用 `.Language.Label`。
  如果重新同步主题头部模板，必须重新应用这段逻辑。
  `layouts/_default/single.html` 是主题单页模板加上侧边目录，同步时也要保留这项改动。
- 构建时会出现两条来自 PaperMod 模板的弃用警告：`LanguageDirection` 和 `LanguageCode`。
  它们不影响输出；不要为了消除警告而把主题文件复制到 `layouts/`。
- `disableAnchoredHeadings: true` 是有意设置的，用于去掉标题旁的 `#` 锚点图标。
- 公式使用 `$...$`／`$$...$$` 编写，在构建时通过 Goldmark passthrough 和 `transform.ToMath`
  渲染为 HTML，Markdown 解析不会处理其中的 TeX。无效 TeX 会让构建失败，并给出文件位置。
  含公式的页面自动加载 KaTeX 样式表，无须添加 `math:` front matter，也不使用客户端 KaTeX 脚本。
- 搜索页必须保持 `layout: "site-search"`，不能改成 `search`，
  否则 PaperMod 内置的 fastsearch 脚本会重复绑定输入框。
- `hugo.yaml` 中有意关闭了 Goldmark 的任务列表扩展：`taskList: false`。
  该扩展会将以 `[X]`／`[ ]` 开头的列表项解析成复选框，即使后面没有空格，
  曾导致关于页的 X 链接被静默吞掉。目前没有内容使用任务列表，重新启用时需谨慎。
- 社交图标在 `layouts/partials/social_icons.html` 中自定义，
  `x`／`twitter` 名称会显示当前的 X 标志。
- Favicon、站点标志和 OG 图片由封面图片生成。重新生成时使用 Pillow 脚本：
  在 1312×1792 的源图上居中截取正方形，顶部偏移 60px，不要手工修改图片。

## 必须遵守的规则

1. 禁止修改 `themes/PaperMod/`；通过仓库根目录的 `layouts/` 和
   `assets/css/extended/` 覆盖主题行为。
2. 禁止提交秘密信息或凭据。
3. 禁止将站点配置改成 `hugo.toml`，也禁止更换主题。
4. 构建产物不得纳入 Git 跟踪。`public/` 已被 gitignore 忽略，不要强制添加。
5. 每次修改后，`hugo --gc --minify` 必须成功；在提交之前，任何关于 HTML／CSS 的结论
   都必须对照 `public/` 中的构建产物验证。
6. 只有用户明确授权后才可推送；不得强制覆盖远端已有提交。
