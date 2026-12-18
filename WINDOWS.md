# InkTitle · Windows 兼容性与验证

安装请使用 InkTitle 仓库首页的「快速安装」提示词。

适用于 Windows 原生 Codex 桌面端和 CLI。已在 macOS 上做隔离测试和 Windows 路径模拟，尚未在 Windows 实机验证。暂不覆盖 WSL、远程工作区或混用两套 Codex 配置的环境。

## 运行环境

- 需要 [Codex 桌面端和原生 CLI](https://developers.openai.com/codex/windows) 以及 [Python 3.9 或更高版本](https://www.python.org/downloads/windows/)。确保桌面端也能通过 PATH 找到 CLI 和 Python。
- 安装前的自检在临时目录注册测试插件，用模拟会话检查设置服务、钩子发现、改名和手动改名保护。它不调用模型，不修改日用 Codex 配置或真实标题。
- 安装器将插件复制到 `%LOCALAPPDATA%\InkTitle\marketplace`，并调用本机 Codex CLI 注册本地市场、安装和核对文件。请保留该市场目录。个人配置默认保存在 `%USERPROFILE%\.codex\ink-title`，设置过 `CODEX_HOME` 时以该目录为准。

## 实机验证

- 在测试目录 `C:\工作 区\Web App` 中新建会话。打开「标识」，选择该目录或粘贴路径，修改简称并重开设置检查自动保存。若 Python 缺少 Tk 组件，可直接粘贴路径。共享路径如 `\\NAS\团队\项目` 可匹配标识，整理时跳过共享目录的 Git 分支探测。
- 在「策略」启用图标，检查中文、英文和 Emoji 保存后能否正常显示。图标是 Unicode Emoji，外观取决于系统字体和 Codex 的渲染。
- 在测试会话完成一轮对话，查看侧栏标题。手动改名后再聊一轮，确认手写标题保留。仅使用测试会话验证批量整理，确认应用会写回标题。如果侧栏没有刷新，重启 Codex 查看。
- 若设置服务正常但自动命名没有生效，检查全局开关、Hooks 信任、CLI 登录状态和模型可用性。若无法从桌面日志确认已有标题由系统生成，插件会保留原名。Windows 的日志路径及格式差异仍需实机验证。

## 卸载

在 PowerShell 依次运行 `codex plugin remove ink-title@ink-title` 和 `codex plugin marketplace remove ink-title`。卸载不会还原已写入的标题，也不会清空个人规则。

## 兼容依据

钩子使用 [Codex 的 commandWindows 覆盖机制](https://learn.chatgpt.com/docs/hooks)，参考了 [微软 TokenEconomizer 插件](https://github.com/microsoft/TokenEconomizer/blob/main/plugin/README.md)。CLI 查找参考 [Codex 启动器](https://github.com/openai/codex/blob/main/codex-cli/bin/codex.js)，兼顾独立安装和 npm 自带的原生可执行文件。日志候选目录参考 [Windows 客户端问题记录](https://github.com/openai/codex/issues/61147)，不假定每个客户端都有相同的日志。
