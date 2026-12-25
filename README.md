<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="previews/banner-compact.svg">
    <img src="previews/banner.svg" width="100%" alt="InkTitle · 让 Codex 会话标题跟着任务变">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/oyorf/InkTitle/releases/latest"><img src="https://img.shields.io/github/v/release/oyorf/InkTitle?label=Release&color=7433dd" alt="Latest Release"></a>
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

对话聊着聊着换了方向，Codex 侧栏里的会话标题却还停留在第一句话？

**InkTitle** 是一款本地运行的 Codex 桌面插件，能根据当前任务自动更新侧栏会话标题，并提供可视化面板来定制标题格式与批量整理旧会话。

- **随任务演进**：主线变化时自动更新标题，同题追问保持稳定。
- **五套预设 + 格式积木**：内置 5 套常用策略，支持自由组合图标、模块、类型、分支和日期，兼容中英文。
- **批量整理旧会话**：按目录筛选历史对话，先预览、微调建议标题，确认后再写入。
- **多项目标识**：在「最近」视图中自动附加项目简称，区分不同仓库的同名任务。
- **尊重手动修改**：你亲手改过的标题自动受保护，绝不被覆盖。

## 标题格式

默认使用 **按模块聚焦**。以「修复验证码失效」为例，五套内置预设效果如下：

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

<sub>以上为模拟数据示意；更多界面预览见 <a href="docs/guide.md">使用指南</a>。</sub>

</details>

## 快速安装

**环境要求**：Codex 桌面端 + Python 3.9+。支持 macOS 与原生 Windows（Windows 已通过模拟测试，尚未实机验证，详见 [Windows 使用说明](WINDOWS.md)）。

### 方式一：发给 Codex 安装或升级（推荐）

直接把下面这句话发给 Codex 桌面端即可：

```text
请从 https://github.com/oyorf/InkTitle 安装或升级最新版 InkTitle，按仓库中的 docs/install.md 完成环境检查与对应平台的安装步骤。
```

> [!NOTE]
> Codex 会按 [docs/install.md](docs/install.md) 先检查系统、脚本和钩子，升级时自动保留个人配置，遇到冲突会停下询问，且不会代你信任钩子。

### 方式二：命令行手动安装

<details>
<summary>展开查看 macOS / Windows 手动安装命令</summary>

**macOS**（克隆到固定目录并保留该目录作为本地插件市场）：

```sh
git clone https://github.com/oyorf/InkTitle.git
cd InkTitle
zsh ./install.sh --check && zsh ./install.sh
```

**原生 Windows（PowerShell）**：

```powershell
git clone https://github.com/oyorf/InkTitle.git
cd InkTitle
py -3 -B -X utf8 install_windows.py --launcher "py -3" --check
py -3 -B -X utf8 install_windows.py --launcher "py -3"
```

也可以在下载仓库后直接双击根目录的 `Install InkTitle.command`（macOS）或 `Install InkTitle.cmd`（Windows）。更多细节见 [docs/install.md](docs/install.md)。

</details>

### 完成启用

1. **重启并审核钩子**：安装或升级完成后，保留注册为本地插件市场的目录；完全退出并重新打开 Codex，在 **设置 → 钩子** 中审核并信任 InkTitle 的 `UserPromptSubmit` 和 `Stop`。
2. **打开设置面板**：新建对话并发送 **「打开 InkTitle 设置」**，即可选择策略、切换模型或随时开关自动命名。

## 核心功能

### 批量整理旧会话

即使关掉右上角的 **自动命名**，也可以随时做一次性的历史整理：

1. 在面板中切换到 **整理**，选择项目目录并勾选需要整理的会话。
2. 点击 **生成建议标题**，对照原名直接编辑建议，或取消勾选不想改动的条目。
3. 点击 **应用**，仅写入已勾选且确有变化的标题。

### 多项目标识

习惯在侧栏 **最近** 视图跨仓库切换时，可在 **标识** 页为常用文件夹设置简称（如 `商城｜修复登录`、`博客｜修复登录`）；习惯按项目分组浏览时保持关闭即可，避免重复显示文件夹名。[查看两种视图对比](tests/marker-views/README.md)

### 手动修改保护

只要你手动修改过某条会话的标题，InkTitle 会自动暂停该会话的自动命名。需要恢复时，在面板右上角打开 **已暂停会话** 一键恢复即可，当前标题保持不变。

## 隐私与用量

InkTitle 完全在本机运行，仅通过你本地的 Codex 接口生成和更新标题，不向第三方服务上传对话。可在 **通用 → 命名模式** 中切换工作方式：

| 命名模式 | 工作方式 | 用量说明 |
| --- | --- | --- |
| **并行模式**（默认） | 发消息时在后台独立请求模型生成标题，与主回答并行 | 单独计入模型用量；可单独选轻量模型与推理强度，不影响当前对话 |
| **跟随模式** | 在当前消息中附加命名指令，由正在对话的模型顺带处理 | 不发起额外独立起名请求 |

> [!TIP]
> - **批量整理**在点击「生成建议标题」时就会发送所选会话摘要给模型并产生用量，即使最终没有点「应用」。
> - 导出的配置 JSON 可能包含本地路径与个人规则，分享前请检查脱敏。
> - 源码完全透明，可直接审查：[钩子定义](plugins/ink-title/hooks/hooks.json) · [标题处理代码](plugins/ink-title/titles.py)。

## 常见问题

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

- 默认「更新时机」为 **主题变化**：同一任务的追问沿用原名，切换新问题时才会换题；只想起一次名可改为 **仅首次**。
- 短消息同样会按所选格式规范命名；带附件时只提取你写的正文说明，避免把文件路径变成标题。

详细行为说明见 [使用指南 · 标题何时更新](docs/guide.md#标题何时更新)。

</details>

<details>
<summary>如何卸载 InkTitle？</summary>

在终端依次运行：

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
