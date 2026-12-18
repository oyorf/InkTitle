# 项目标识在两种视图中的效果

「商城」和「博客」各有一条「修复登录」，「商城」还有一条「优化搜索」。两种视图使用同一批标题。右列只展开「商城」，方便观察项目名重复的情况。

| 标识设置 | 最近 | 项目分组 |
| --- | --- | --- |
| 简称 | ![最近显示项目简称](../../plugins/ink-title/ui/guide/zh-recent.png) | ![商城组中项目简称重复](../../plugins/ink-title/ui/guide/zh-grouped.png) |
| 不显示 | ![两条修复登录同名](without-markers/zh-recent.png) | ![商城组内只显示任务](without-markers/zh-grouped.png) |

常用「最近」时，简称能区分同名任务。按项目分组时，选择「不显示」可以留出更多标题空间。

## 复现

在工具根目录运行以下命令。需要本机 Codex CLI、Node.js 和带 Chromium 的 Playwright。

```sh
node tests/marker-views/capture.cjs
node tests/ui.cjs
```

第一条命令读取两个目录中的虚构任务，用临时 HOME 和 CODEX_HOME 隔离运行 Codex app-server。InkTitle 根据目录生成中英文标题，测试写入并重新读取标题，检查同名和重复情况。Playwright 将回读结果按测试顺序和目录分别排版，截取两种侧栏示意图。时间为演示数据。截图来自隔离的测试页面，未截取用户桌面。

启用简称的截图写入插件 ui/guide，关闭标识的截图写入本目录的 without-markers。第二条命令检查设置面板中的图片、语言切换、折叠和标识操作。两条命令均不需要模型请求，也不会改动日常会话或分组。
