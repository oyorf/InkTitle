# InkTitle 性能基准 · 协议 1

本套件针对 macOS 和原生 Codex 插件。所有命令在对应版本的仓库根目录执行。运行记录放在 Git 忽略的 `.local/`，请勿提交或分发。脚本不安装插件，不修改钩子信任和全局规则。

## 先选测量范围

| 范围 | 真实运行的环节 | 不可据此判断的项目 |
| --- | --- | --- |
| 桌面控制组 | Codex 应用创建独立测试会话，再发送一轮跨会话消息 | 跨会话消息在测试版本中保存为工具结果，不能代替输入框的用户提交 |
| 真实命名 | 在同一桌面会话上通过 Codex 自带的 app-server 提交 13 条用户消息。宿主执行已安装的钩子，主回答和标题生成使用真实模型 | 原生窗口手输的全程延迟、屏幕实际绘制时间、其他平台表现 |
| 进程对照 | 隔离 HOME 和 CODEX_HOME，启动实际 Python 和 Codex CLI，构造会话、待处理任务和索引 | 真实联网生成速度和并行模式提交的 P99 |
| 故障注入 | 调用原版读索引、推理解析、模板和接管逻辑，注入可控文件、时钟和响应 | 自然故障率 |

## 只复核已完成的基准

有完整证据的目录可重复生成结果。此命令不连接 Codex，不发出模型请求。

```sh
python3 -B tests/bench/report.py .local/baseline
python3 -B -m unittest discover -s tests/bench -v
```

真实运行的固定输入在 [cases.json](cases.json)。先锁定输入和预期，再看输出。顺序为首次接管、同题追问、确认、算术换题、确认、CSV 乱码、同题改述、确认、长日志末尾的 PNG 问题、简化回答、DNS 换题、确认、外部改名保护。最后一轮通过 Codex 的 thread/name/set 模拟一次外部手改，只改测试会话。

## 从头复跑

### 1. 准备可识别的独立测试会话

这部分使用 Codex 桌面端的应用工具。只在获得新建和测试会话的授权后执行。每次运行单独建一条，不向工作会话投递。模型会消耗真实额度。新会话会出现在侧栏，结束时保留手改保护测试标题。

1. 先核对正在运行的桌面客户端、CLI、插件、模型和规则。基准使用并行、主题变化、等待开启、自动模型、推理关闭、模板 `{icon} {scope}｜{topic}`。脚本会比对实际钩子来源下的文件和当前工作区。只切 Git 分支不会切换已加载插件。
2. 在同一项目、同一主目录下调用 Codex 的 `create_thread`，使用本地环境且不传标题，原样发送 cases.json 第 1 条 prompt。用 `wait_threads` 等待完成。等桌面初始标题出现，再通过 `send_message_to_thread` 向此 ID 原样发送第 2 条 prompt，再等完成。两条消息只作入口对照。不要把更多对话混进此会话。
3. 当桌面端还持有该测试会话的写入权时，在空闲状态下用 Codex 的 `set_thread_archived` 仅将本次新建的测试会话归档并立即恢复，释放原连接。保持会话未打开。不要修改数据库或锁文件。若 `already has an active writer` 仍存在，停止该次运行，另用新的记录目录重试。使用默认标题的控制会话若缺少可验证的来源，保留原题并记录该异常，不能强制解锁。
4. 把此次测试的 ID 传给下方命令。脚本核验两条控制消息、会话类型、钩子权限和版本。首个正式样本、后续 11 轮、手改样本各用一条主 app-server 连接。重连和独立回读在测量窗口外完成。

```sh
run_dir=".local/run-$(date +%Y%m%d-%H%M%S)"
python3 -B tests/bench/live.py "$run_dir" --live --thread "$test_thread_id"
```

只在本机受信任的插件上运行。保持稳定网络，尽量避开同时运行的其他 Codex 任务。脚本固定主模型为 GPT-6.1 Terra / low，保留实际命名模型。它以只读沙箱提交问题。观察器只记录进程类型、时间和 RSS，仅读取测试会话的标题、状态及桌面缓存。它不记录进程命令行。全局 last-error 仅是旁证，可能来自其他线程。

### 2. 串行运行隔离对照与故障用例

不必为此切换日用设置。下列命令也可单独在新目录中执行。第一条使用临时合成会话，120 次计时前另做 3 次预热。第二条需要 Node.js。

```sh
python3 -B tests/bench/isolated.py "$run_dir"
python3 -B tests/bench/probes.py > "$run_dir/probes.json"
python3 -B -m unittest discover -s tests -v
python3 -B tests/smoke.py
node tests/ui.cjs
```

UI 回归依赖 Playwright 和 Chromium，见[开发与验证](../../docs/guide.md#开发与验证)。它使用模拟宿主。smoke 会在临时目录安装待测插件，以真实 CLI 验证 MCP、写入与回读，慢模型由脚本模拟。不要和真实计时并跑。

### 3. 冻结并对比

第一条命令从 Codex 逐轮确认输入和时长，仅读取目标会话，生成一次 `host.json`。若还有写入未完成，先等其完成。已有快照后只使用离线命令。保留旧目录，用新目录比较。示例中 `.local/baseline` 是首次实测，位于准备好的 worktree 中。

```sh
python3 -B tests/bench/report.py "$run_dir" --snapshot
python3 -B tests/bench/report.py "$run_dir" --compare .local/baseline/results.json
```

输出有 `results.json`、`明细.md` 和比较时的 `对比.md`。完整的应用控制记录、配置和系统标识只在本机保留。测试集、平台、CLI、Python、主模型和推理强度、命名模型、规则指纹不同会拒绝直接对比。若同一版本在不同时间段的结果分散，按 A/B、B/A 的顺序交替复测，按用例分组报告。阈值通过与否应另用足量样本判定。

## 指标约定

- 提交与 Stop 取 Codex 的 `hook/completed.durationMs`，按插件来源和 turn ID 匹配。整轮取 `turn/completed.durationMs`。回答收尾取最后一条代理消息完成到客户端收到轮次结束的差。模型生成、宿主调度和其他钩子可能并行，不能直接把钩子耗时相加当作净加速。
- 只统计前 12 轮的自动命名时延。写入延迟从发出 `turn/start` 到 `session_index.jsonl` 的目标记录，另用新连接回读。插件处理结束取该轮 issued 文件修改时间。job 至 issued 包含生成、校验和可能的写入，不单指模型推理。
- 变题需恰好写入一次、回读匹配并命中固定主题词。保持需无写入且标题不变。前一轮语义出错时，保持判定不代表内容正确。手改需保留外部标题且没有后续写入。监测写入后 5 秒的 `local_thread_catalog`，数据不足显示未知。桌面窗口没有连接至同一 app-server 时，缓存同步结果需单列。
- 两条控制消息不纳入分位数。P50 取中位数。P95、P99 取排序后向上取整的秩，分别至少 20、100 个样本。小样本同时看最大值、漏改、误改和失败次数。超时和运行中断另列，禁止丢掉失败样本后声称全通过。
- v1.3.7 的命名调用由 job → issued 与原版并行路径共同推断，不能直接折算费用。进程观察按约 10 毫秒采样，RSS 只统计父子关系完整的轮次，可能漏报很短的进程或峰值。
- 新版若改动内部接口，要为旧的 `m.Server`、状态文件、待处理信号和故障探针补适配。新版本的调用数应使用可核验的模型请求事件填入每轮的 `naming_calls`，缺少证据时保留未知。不要用零替代缺失数据。保持原始输入、计时起止、正确性规则和宿主事件不变。

## V2.1 专项

13 轮正式输入和主版本的分组顺序保持不变。把 5 次首次接管或换题、7 次同题、1 次手改保护分开统计。不要用 12 轮混合中位数代替真正需要命名时的延迟。每版使用新建的隔离目录，实际加载的插件必须和源码一致。

```sh
python3 -B tests/bench/realistic.py
python3 -B tests/bench/cold_stop.py
python3 -B tests/bench/idle_cliff.py "$idle_dir" --live --thread "$test_thread_id"
python3 -B tests/bench/three_way.py "$v1_dir" "$v2_dir" "$v21_dir" --out "$report_dir"
```

- `realistic.py` 按 [工作流样本](realistic_cases.json) 逐项调用本地判别器。可用 `--plugin` 指定另一版本的插件源码。无此能力的旧版本会把所有输入传给命名模型。样本是预标注的工作流场景，不涉及私人会话采集。
- `cold_stop.py` 单测没有服务的 Stop。保留原 `isolated.py` 的三项整进程对照，均预热 3 次再计时 120 次。跟随模式现会启动服务，所以两种 Stop 要分开看。
- `idle_cliff.py` 使用仅有两条原始控制消息的临时测试会话，先完成一次真实命名，确认受管状态，再不发保活地静置至少 95 秒。之后发送原组的简短改述和独立算术问题，分别核对原生钩子耗时。使用全新的临时 CODEX_HOME，不能复用正式 13 轮的结果目录。该测试会调用真实模型。
- `three_way.py` 使用原始事件重新计算并比对冻结结果、环境、输入指纹和起始索引大小。顺序是 v1.3.7、bb034d7、V2.1。服务 RSS 由外部采样，客户端耗时使用 Codex 的 hook/completed。
