<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="previews/banner-compact.svg">
    <img src="previews/banner.svg" width="100%" alt="InkTitle · 让 Codex 会话标题跟着任务变">
  </picture>
</p>

<p align="center">
  <a href="plugins/ink-title/plugin.json"><img src="https://img.shields.io/badge/main-v2.2.2-7433dd" alt="源码 v2.2.2"></a>
  <a href="https://github.com/oyorf/InkTitle/releases/latest"><img src="https://img.shields.io/github/v/release/oyorf/InkTitle?label=Release&color=534968" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/Platform-macOS%20%7C%20Windows-534968" alt="Platform">
  <img src="https://img.shields.io/badge/Codex-Desktop%20Plugin-292331" alt="Codex Desktop Plugin">
</p>

<p align="center">
  <strong>简体中文</strong> · <a href="README.en.md">English</a>
</p>

<p align="center">
  <a href="#标题格式">标题格式</a> ·
  <a href="#快速安装"><strong>快速安装</strong></a> ·
  <a href="#核心功能">核心功能</a> ·
  <a href="#隐私与用量">隐私与用量</a> ·
  <a href="#常见问题">常见问题</a> ·
  <a href="docs/guide.md">使用指南</a>
</p>

---

**InkTitle** 是一款 Codex 桌面插件，会随当前任务更新侧栏里的会话标题。比如，发一张 DNS 报错截图，标题可以是 `🌐 网络｜DNS 查询失败`。接着问「怎么修」会沿用这个标题，换个问题查数据库锁超时，标题就会跟着换。

- **自定义格式**　从五套预设开始，按需组合图标、模块、类型、项目简称、分支和日期，支持中英文。
- **整理旧会话**　按目录筛选，对照原名修改建议，确认后批量应用。改名记录可以在本机搜索和撤销。
- **保护手动改名**　检测到你手改的标题后，InkTitle 会暂停该会话的自动命名。

**v2.2.2** 改进了[截图和文件命名](#截图和文件命名)。新对话里，给截图配上文字说明时，InkTitle 会等 Codex 写入默认标题或回答结束，再写入正式标题。如果系统标题随后又覆盖了它，InkTitle 会核对桌面日志和改名记录。确认来源后，插件会恢复刚生成的标题，无需再次调用模型。

## 标题格式

默认使用 **按模块聚焦**。同一个任务可以用五种格式显示。

| 命名策略 | 标题示例 |
| --- | --- |
| 按模块聚焦（默认） | `登录页｜修复验证码失效` |
| 图标 + 任务 | `🔑 修复验证码失效` |
| 按任务性质 | `[修Bug] 修复验证码失效` |
| 按 Git 分支 | `fix/login · 修复验证码失效` |
| 极简最新主线 | `修复验证码失效` |

也可以通过 **格式积木** 或自定义模板自由拼接字段，例如组合「图标 + 模块 + 任务」生成 `🎨 设置页｜暗色主题与双栏预览`。

![InkTitle 设置面板：五套预设、实时标题预览与格式积木](previews/dark-918.png)

<details>
<summary>查看更多界面截图（批量整理、多项目标识）</summary>

<br>

| 批量整理：对照原名编辑建议标题 | 多项目标识：在「最近」视图区分项目 |
| :---: | :---: |
| <img src="previews/organize.png" alt="批量整理建议标题核对界面（模拟数据）" width="380"> | <img src="previews/markers-dark.png" alt="项目标识设置与视图对比（模拟数据）" width="380"> |

<sub>以上界面使用模拟数据。更多界面预览见 <a href="docs/guide.md">使用指南</a>。</sub>

</details>

## 快速安装

需要 Codex 桌面端、可用的 Codex CLI 和 Python 3.9 或更高版本。macOS 已实测，原生 Windows 已通过模拟测试，尚未在 Windows 实机验证。详见 [Windows 使用说明](WINDOWS.md)。

### 让 Codex 安装或升级

把下面这段话发给 Codex 桌面端。首次安装和升级都使用 [GitHub 最新正式版](https://github.com/oyorf/InkTitle/releases/latest)。

```text
请从 https://github.com/oyorf/InkTitle 安装或升级 InkTitle。
先查找 GitHub Releases 中标记为 Latest 的正式版，使用该版本标签对应的源码。
按该版本的 docs/install.md 检查环境并安装，保留我的个人配置，钩子由我自行审核。
完成后核对已安装版本与发布标签是否一致。
```

> [!NOTE]
> 如需指定版本，请在提示词里写明标签。想体验尚未发布的改动，可以明确指定 `main` 分支。

### 手动安装

<details>
<summary>展开查看 macOS / Windows 手动安装命令</summary>

从[最新正式版](https://github.com/oyorf/InkTitle/releases/latest)下载 **Source code (zip)**，解压到固定目录，确认包含 `.agents/plugins/marketplace.json`。在解压后的仓库根目录打开终端，按平台执行以下命令。

**macOS**

```sh
zsh ./install.sh --check && zsh ./install.sh
```

**原生 Windows（PowerShell）**

```powershell
py -3 -B -X utf8 install_windows.py --launcher "py -3" --check
if ($LASTEXITCODE -ne 0) { throw "InkTitle check failed" }
py -3 -B -X utf8 install_windows.py --launcher "py -3"
```

也可以在下载仓库后直接双击根目录的 `Install InkTitle.command`（macOS）或 `Install InkTitle.cmd`（Windows）。更多细节见 [docs/install.md](docs/install.md)。

</details>

### 完成启用

1. 保留注册为本地插件市场的目录，完全退出并重新打开 Codex。
2. 在 **设置 → 钩子** 逐项审核 InkTitle 的 `SessionStart`、`UserPromptSubmit` 和 `Stop`。确认内容后再信任。升级后可能需要重新审核。
3. 新建对话并发送 **「打开 InkTitle 设置」**。确认面板顶部显示的版本号与所安装的发布标签一致。

## 核心功能

### 截图和文件命名

默认的并行模式会在你发送消息时分析本轮材料。只发一张报错截图，或者直接拖入一份日志，只要信息足够，InkTitle 就会写入标题。图片附有明确指令时，标题会结合你的要求，比如 `🔑 登录页｜验证码按钮圆角与禁用态`。

如果文件名或画面不足以说明主题，InkTitle 可以在回答结束时结合最终回复定名或修正初名。工具执行期间的进度消息不会触发命名请求。

### 标题历史与撤销

在 **通用 → 标题历史与撤销** 搜索新旧标题，勾选记录，点击 **撤销选中**。InkTitle 会复核当前标题和写入记录，跳过已被手改或仍在进行的会话。**运行记录** 可以查看最近的命名请求、沿用原名的次数和异常。

### 批量整理旧会话

关掉右上角的 **自动命名** 后，仍然可以整理旧会话。

1. 在面板中切换到 **整理**，选择项目目录并勾选需要整理的会话。
2. 点击 **生成建议标题**，对照原名直接编辑建议，或取消勾选不想改动的条目。
3. 点击 **应用**，仅写入已勾选且确有变化的标题。

### 多项目标识

习惯在侧栏 **最近** 视图跨仓库切换时，可在 **标识** 页为常用文件夹设置简称（如 `商城｜修复登录`、`博客｜修复登录`）。习惯按项目分组浏览时保持关闭即可，避免重复显示文件夹名。[查看两种视图对比](tests/marker-views/README.md)

### 手动修改保护

只要你手动修改过某条会话的标题，InkTitle 会自动暂停该会话的自动命名。需要恢复时，在面板右上角打开 **已暂停会话** 一键恢复即可，当前标题保持不变。

## 隐私与用量

InkTitle 的后台服务在本机运行。需要模型时，Codex 会把命名材料发给你配置的模型服务。你可以在 **通用 → 命名模式** 中选择工作方式。

| 命名模式 | 工作方式 | 用量说明 |
| --- | --- | --- |
| **并行模式**（默认） | 明确的同题确认和简短改述可在本机沿用原名。其他请求在后台与主回答并行处理 | 单独计算命名用量，可以独立选择模型和推理强度。附件收尾精修可能额外调用模型 |
| **跟随模式** | 在当前消息中附加命名指令，由正在对话的模型处理 | 不发起独立命名请求 |

- **附件**　并行模式最多向支持视觉的命名模型发送两张本地图片，每张不超过 20 MiB，使用低细节模式。还可能发送配文、文本摘录、文件名或最终回复摘要。自定义模型只接收文本。低细节图片和过滤后的文本仍可能包含敏感信息。
- **批量整理**　点击「生成建议标题」就会把所选会话的标题、片段和项目信息发给模型，即使不应用也会产生用量。
- **本地数据**　个人规则、改名前后的标题和运行记录保存在 `$CODEX_HOME/ink-title/`，默认目录为 `~/.codex/ink-title/`。分享导出的配置前，请检查个人规则和本地路径。

[钩子定义](plugins/ink-title/hooks/hooks.json) · [命名逻辑](plugins/ink-title/engine_core.py) · [附件处理](plugins/ink-title/attachments.py)

## 常见问题

<details>
<summary>为什么回答结束时有时会多等一会儿？</summary>

并行模式默认开启 **通用 → 回答结束时等待标题**。如果标题还没写好，InkTitle 最多再等 5 秒，便于 Codex 刷新侧栏。关闭后回答立即结束，标题可能稍后显示。超时后，附件精修和已提取文本的命名仍可在后台完成。

</details>

<details>
<summary>侧栏还显示旧标题怎么办？</summary>

打开 InkTitle 设置，点击右上角的 **补刷异常标题**。该按钮只统计已确认写入但本机侧栏仍显示旧名的会话（无异常时置灰），点击后会通过当前 Codex 对话重新应用已保存的标题（可能消耗模型用量）。详见 [使用指南 · 补刷异常标题](docs/guide.md#补刷异常标题)。

</details>

<details>
<summary>升级版本会影响我已有的历史会话吗？</summary>

不会。升级不会批量改动旧会话标题，也会保留你的个人配置和手动改名保护记录。

</details>

<details>
<summary>短消息、追问、带附件的消息会怎么命名？</summary>

- 「更新时机」默认为 **主题变化**，同一任务的追问沿用原名，切换新问题时才会换题。只想起一次名可改为 **仅首次**。
- 短消息同样会按所选格式命名。附件会结合配文和可用的图片或文本信息命名。

详细行为说明见 [使用指南 · 标题何时更新](docs/guide.md#标题何时更新)。

</details>

<details>
<summary>如何卸载 InkTitle？</summary>

在终端依次运行以下两条命令。

```sh
codex plugin remove ink-title@ink-title
codex plugin marketplace remove ink-title
```

卸载会保留已修改过的会话标题和本地配置文件（默认位于 `~/.codex/ink-title/rules.json`）。

</details>

## 更多文档

- [使用指南](docs/guide.md) — 策略模板语法、模型与推理设置、补刷机制、本地配置与开发测试
- [安装检查说明](docs/install.md) — macOS 与 Windows 的完整安装核对流程
- [Windows 使用说明](WINDOWS.md) — 原生 Windows 运行环境与实机验证清单
- [性能与回归测试](tests/bench/README.md) — 宿主首读、附件命名与纯文本对照
