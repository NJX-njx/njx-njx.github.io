# 报告模板

报告详情使用 `layouts/reports/single.html`。模板生成页面元信息、站点页头、封面和正文容器、来源区、下钻卡，并按顺序加载样式和脚本。文章有自己的内容和布局入口。

## 添加或更新报告

在 `content/reports/<slug>/` 下维护一个中文内容包，目录名与配套的中英文文章使用同一个 slug。两篇文章都链接到 `/reports/<slug>/`。中英文报告列表会使用配套文章对应语言的标题、摘要和日期，指向同一个中文报告详情页。

- `index.html` 提供 YAML front matter 中的 `title`、`description` 和正文 HTML。正文各章节使用稳定的 ID，供跳转和交互使用。
- `cover.html` 和 `sources.html` 分别提供封面与来源区的内部内容，外层由模板生成。
- `navigation.html` 与 `sidebar.html` 按需提供报告自己的章节导航和侧边面板。
- `styles.css` 提供本篇的图表和布局样式。公共样式由 `assets/css/report.css` 负责。
- `interactions.html` 按需提供本篇数据和脚本，按文件中的顺序执行。共享 `/reports/report.js` 会先同步加载。现有主题辅助函数包括 `RC("--token")`、`RD("#hex")` 和 `RA(color, alpha)`。

上述 HTML 文件使用页面片段。模板负责 `html`、`head`、`body` 和 `main` 等外层元素。报告详情由报告列表和文章链接进入，文章搜索和 RSS 继续提供文章阅读入口。

构建后运行 `scripts/check_site.py`，并在浏览器验证章节跳转、控件、下钻和主题切换。覆盖桌面、窄屏和两种主题。图表颜色在加载时计算，主题切换会重载页面并保留章节锚点。站点存储不可用时，由 `report-theme` 参数保留本页配色。
