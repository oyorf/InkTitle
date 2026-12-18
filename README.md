<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="previews/banner-compact.svg">
    <img src="previews/banner.svg" width="100%" alt="InkTitle · 让 Codex 会话标题跟着任务变">
  </picture>
</p>

<p align="center">
  <strong>简体中文</strong> · <a href="README.en.md">English</a>
</p>

<p align="center">
  <a href="#快速安装"><strong>快速安装</strong></a> · <a href="#标题格式">标题格式</a> · <a href="#隐私与用量">隐私</a> · <a href="docs/guide.md">使用指南</a>
</p>

**InkTitle** 是一款 Codex 桌面插件，会根据当前任务自动更新侧栏里的会话标题。它提供六套预设，支持自定义标题格式和批量整理旧会话。你手动改过的标题会保留。

## 快速安装

macOS 和 Windows 安装步骤相同。复制下面这段话，粘贴到 Codex 桌面端的对话框里发送。

```text
请从这个仓库安装 InkTitle。
https://github.com/oyorf/InkTitle

请识别系统，检查依赖、脚本和钩子。
按 docs/install.md 安装并验证。
保留现有配置，有冲突先问我。
钩子由我自己审核和信任。
```

安装完成后，完全退出并重新打开 Codex。在「设置 → 钩子」里审核 InkTitle 的 `UserPromptSubmit` 和 `Stop`，确认并信任这两项后即可自动命名。

在新对话里发送 **「打开 InkTitle 设置」**，可以更改命名规则、选择模型或关闭自动命名。[查看隐私与用量](#隐私与用量)

## 标题格式

默认按模块命名。以修复验证码失效为例，六套预设的效果如下。

| 命名策略 | 标题示例 |
| --- | --- |
| 按模块聚焦 | 登录页｜修复验证码失效 |
| 图标 + 任务 | 🔑 修复验证码失效 |
| 任务 + 进度 | 修复验证码失效 · 待验证 |
| 按任务性质 | [修Bug] 修复验证码失效 |
| 按 Git 分支 | fix/login · 修复验证码失效 |
| 极简最新主线 | 修复验证码失效 |

还可以在「格式积木」里自己搭配。比如选中图标、模块和任务，标题就可以是 **🎨 设置页｜暗色主题与双栏预览**。标题支持中文和英文。

![InkTitle 设置面板，包含六套预设、标题预览和自定义格式积木](previews/dark-918.png)

### 项目简称

在「最近」里查看多个项目的会话时，可以给标题加上项目简称，例如 **商城｜修复登录** 和 **博客｜修复登录**。按项目分组时，文件夹名已经可见，可以省去简称。

在「标识」里设置文件夹的简称。切换侧栏视图不会自动改变标题。[查看两种视图的对比](tests/marker-views/README.md)

## 整理旧会话

只想整理一次，可以先关掉「自动命名」。

1. 打开「整理」，选一个目录，勾选想改的会话。
2. 点击「生成建议标题」，对照原名检查。可以直接编辑建议，也可以取消勾选。
3. 点击「应用」，只写入你勾选且有变化的标题。

[选择会话](previews/organize-select.png) · [核对建议](previews/organize.png) · [查看结果](previews/organize-done.png)（均为模拟数据）

## 隐私与用量

InkTitle 在本机运行，通过 Codex 接口更新标题。「通用」里的模型设置默认为「自动」。使用 OpenAI 服务时默认调用独立模型，检测到第三方模型服务时默认跟随当前会话。

- **跟随当前会话**会在发消息时附加命名提示，由正在对话的模型处理，不单独发起起名请求。
- **独立模型**会在回答结束时，把选取的对话片段交给所选模型生成标题，消耗额外用量。生成失败或超时会跳过本轮。
- **批量整理**在点击「生成建议标题」时就会发送所选会话的标题、对话片段和项目等信息。即使最后没有点「应用」，也会消耗模型用量。

导出的配置可能含本地路径和个人规则，分享前请检查。[钩子定义](plugins/ink-title/hooks/hooks.json) · [标题处理代码](plugins/ink-title/titles.py)

## 卸载

```sh
codex plugin remove ink-title@ink-title
codex plugin marketplace remove ink-title
```

卸载会保留已改过的标题和本地配置。查看[配置位置与开发测试](docs/guide.md#本地配置与调试)。
