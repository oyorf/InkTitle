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

## V2.2 原生附件与纯文本验证

在 macOS 工作树根目录串行执行。准备已登录的 Codex CLI、Terra 额度、Node 和已有的 Playwright 运行环境。使用独立的输出目录，保留全部失败样本。以下命令使用真实模型额度。两个联网测试只在临时 CODEX_HOME 安装待测源码、验证钩子及复制临时登录快照，结束后删除临时目录。测试宿主的 HOME 也指向临时目录。未继承 CODEX_HOME 的 MCP 面板回退到单独的空目录并关闭预热，避免碰到日常服务。受测钩子仍使用启用命名和等待的正式测试规则。不要将登录快照、个人配置或私人历史放进报告。

```sh
run_dir=".local/rev2-$(date +%Y%m%d-%H%M%S)"
python3 -B tests/bench/rev2_checks.py --out "$run_dir/checks"
python3 -B tests/bench/t1_no_wait.py > "$run_dir/no_wait.jsonl"
python3 -B tests/bench/rev2_controls.py --live --out "$run_dir/text"
python3 -B tests/bench/multimodal.py --live --m11 "$run_dir/text" "$run_dir/checks" --out "$run_dir/mm"
```

M11 依赖本机保留的原始桌面控制组和 6fc3b19 的冻结对照。默认控制组在 `.local/baseline`，版本对照在 `.local/release-v21`。复用原来的两条合成控制消息，读取其原索引行，仅将索引时间附近的原始标题与创建事件复制到临时日志目录供接管校验，补充合成行至原始索引字节数，核对输入、规则指纹、安装版本和钩子。所有写入只发生在隔离副本。13 轮之后执行 isolated.py 和 report.py。合并时会复算原生事件，与 SQLite 请求计数、插件源码哈希和回归日志交叉核对。没有该控制组的机器可单独跑 `multimodal.py --live --first-image --out "$run_dir/cold"` 独立核对双冷首图。

### 测量方法

- M0_cold 和 M0 分别使用全新临时安装、独立服务和零历史会话。第一条输入都是空正文的 DNS 纯图。提交前核验没有用户轮次、标题或命名调用。M0_cold 还要求没有后台服务或预建槽。原生 SessionStart 与第一条提交一起触发时，要求观察到真实的 T0 中断、视觉槽销毁、一次有效生成和仅一次标题写入。从服务登记 Stop 到 T1 发出请求（wire）的 preempt_dispatch_ms 上限为 50 ms，从同一 Stop 到精炼退出的 background_ms 上限为 3800 ms。计时起点取服务入口 stop_received，stop 记录的是服务返回时刻。
- M0 验证提前触发 SessionStart 后的首图。若当前 CLI 直到提交才派发 SessionStart，测试在窗口打开时显式调用 hooks/list 返回的已信任命令，模拟该生命周期事件。before.json 的 startup 字段区分直接调用和原生派发。留出 4 秒的输入准备时间，不提前发送对话、图片或任何模型请求。核对预建槽与首个视觉槽的标识一致。可用线程 ID 不能单独证明远端 WebSocket 已就绪。
- host_before_hook_ms 从 turn/start 到 UserPromptSubmit 的 hook/started。plugin_initial_ms 从该事件到首次验证写入并记录历史，M0 上限为 2800 ms。first_write_ms 始终保留完整发送至写入时间。若 T0 被中断，initial_ms 留空，首次成功写入来自 T1。背景精炼另列 T1 时长。
- M1 至 M10 延续 M0 同一会话。完整报错图由视觉模型一次定稿，M1 的校准首次建立文字槽，M2 的精炼及 M5 必须复用该槽。中断的请求同样计入调用数。在 turn/completed 后，原宿主立即执行一次 thread/read，记录 observed_at_turn_end。M0_cold、M0～M9 的首读必须命中主题正则并等于独立连接最终回读的标题。M11 也核对首读与终名。后续收集日志的等待不能补救首读失败。
- 输入与正确性条件见 [multimodal_cases.json](multimodal_cases.json)。[mm_fixtures.py](mm_fixtures.py) 创建合成截图、含示例配置的 25 KiB 粘贴文本、UTF-16LE BOM 的 5 MiB 日志、XLSX 和两个 PDF。仅回答模型预先获得置顶列表的产品名和 PDF 主题，命名模型通过主回答摘要读取这些线索。M10 在宿主等待回答期间由独立观察线程检测 T1 阶段和随后的 request，用另一条 app-server 连接手改标题。核对手改早于生成结束、加锁且插件没有写入，精炼退出早于 Stop 返回。
- 视觉请求必须发送 low 细节的本地图片。SQLite 的 wire 记录只保留槽标识摘要、图片细节级别和脱敏标记的存在性。assessment 记录模型返回的两个布尔值。校验视觉槽仅用一次、销毁、与文字槽分离及 M5 实际复用之前的文字槽。标题取独立连接回读。
- 开启等待时，M3～M7 与 M11 同题组分别要求宿主 Stop 中位数不超过 55 ms，每轮服务 Stop 严格小于 2 ms。M1、M2、M8、M9 同步精修，单轮宿主 Stop 不超过 4500 ms。关闭等待的专项测试使用真实钩子进程、隔离服务与暂挂的精修任务，四轮均须小于 55 ms。仅当本轮有图片或未拆包附件且 T0 未落盘时，Stop 可用有效主回答抢占。纯文字、仅有粘贴文本或文件摘录的轮次保留原任务。已由插件命名的会话若在 Stop 到达时已有附件判定流式输出，开启等待时最多再给这条流 650 ms 完成，计入原有 Stop 预算。首图与关闭等待不走此路径。收尾耗时从 Stop 入口到精炼退出。M6 和 M7 实际解析严格小于 5 ms，另做 3 次预热后各测 120 次，P99 取排序后第 119 项，严格小于 0.5 ms。
- 由 observe.py 对 inkd 独立采样，全程及每轮峰值均须小于 24 MiB。约 10 ms 一次，可能漏掉更短的峰值。M11 的热提交排除冷启动和手改，要求 P50 不超过 45 ms，同题 Stop P50 不超过 55 ms 且无命名请求。5 次首命名或换题必须各调用一次，手改轮零调用，首写 P50 不得超过 V2.1 冻结基线。
- 每批目录保留 before.json、environment.json、turns.jsonl、hooks.jsonl、events.jsonl、state.sqlite3、results.json 和报告。Desktop 晚到的默认标题在 test_v22.py 用隔离日志与真实格式索引验证，独立于真实模型计时。

### V2.2.2 首轮竞态

- `test_v22.py` 的首轮时间线使用真实时间调度模拟宿主。命名在 1.5 秒返回，桌面默认标题及日志在 3.5 秒写入，6 秒触发 Stop，返回后立即回读。另测手动改名、日志迟到、无文字附件、Stop 先到、首写复原和复原过程中再次改名。
- `sim_chaos.py` 增加 10,000 次首轮模拟，使用虚拟时钟注入同样的先后顺序，区分有日志、迟到日志与手改。两组原有 10,000 次故障注入继续保留。
- 多模态各轮在读取遥测时检查阶段，汇总时复查独立的冷启动、连续会话与 M11 数据库。出现中途进度事件或 T1 以外的精修阶段时验收失败。
