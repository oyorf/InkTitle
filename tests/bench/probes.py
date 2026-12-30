"""Deterministic fault injections. Only synthetic data, outside all live timings."""
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "plugins/ink-title")]
from test_titles import Mock, EARLY_TURN, START, DEFAULT_STAMP
from title_fixture import desktop_pair
import titles as m


def controlled_home(home):
    # Sync all module paths, including log fallbacks, to a per-case test root.
    m.HOME = home
    m.DATA = home / "ink-title"
    m.CONFIG = m.DATA / "rules.json"
    m.LEGACY_DATA = home / "thread-titles"
    m.DESKTOP_LOGS = home / "logs"
    m.OTHER_DESKTOP_LOGS = []


def index_case():
    tid = "00000000-0000-4000-8000-000000000001"
    row = m.dump(dict(id=tid, thread_name="模拟", updated_at=DEFAULT_STAMP))
    index = m.HOME / "session_index.jsonl"
    outcomes = {}
    for key, tail in (("unrelated_partial", '{"id":"abc'), ("matching_partial", row[:-7]), ("finished", row+"\n")):
        index.write_text(tail)
        try:
            outcomes[key] = len(list(m.name_events(tid)))
        except ValueError as e:
            outcomes[key] = type(e).__name__
    return outcomes


def infer_case():
    data = json.dumps(dict(should_update=True, topic="example"))
    result = {}
    for key, raw in (("plain",data), ("fenced","\x60\x60\x60json\n"+data+"\n\x60\x60\x60")):
        server = m.Server()
        server.call = lambda *args, **kwargs: dict(thread={"id":"t"},turn={"id":"u"})
        replies = [dict(method="item/completed", params=dict(threadId="t",turnId="u",
                        item=dict(type="agentMessage",text=raw))),
                   dict(method="turn/completed", params=dict(threadId="t", turn=dict(id="u",status="completed")))]
        server.proc = SimpleNamespace(stdout=io.StringIO("\n".join(map(m.dump,replies))))
        try:
            result[key] = server.infer("sample","low","","",{},1,lambda: None) == json.loads(data)
        except ValueError as e:
            result[key] = type(e).__name__
    result["exec_cleaner"] = json.loads(m._strip_json_fences(raw)) == json.loads(data)
    return result


def slots_case():
    templates = ["[{status}] {topic}", "[{status} {status}] {topic}", "【({status})】{topic}"]
    js = (m.ROOT / "ui/app.js").read_text()
    helpers = js[js.index("function collapseSlots("):js.index("function templateFields(")]
    code = helpers + "\nconsole.log(JSON.stringify(" + json.dumps(templates) + ".map(normalizeTemplate)))"
    actual = json.loads(subprocess.check_output(["node", "-e", code]))
    return [dict(template=t, panel=a, python=m.strategies.normalize_template(t))
            for t,a in zip(templates, actual)]


def index_reads(change):
    server = Mock()
    server.t["name"] = "登录｜验证码异常"
    rules = m.rules({"model":"auto","update_mode":"topic"})
    m.save(m.CONFIG, rules)
    m.save(m.state_path(server.tid),dict(candidate=server.t["name"], issued=True,
                                        written=True, name_revision=m.name_revision([])))
    event = server.event(prompt="检查导出" if change else "好的")
    config = {"is_third_party":False, "custom_models":[]}
    model = dict(id="test", name="Test", efforts=["low"], default="low")
    output = dict(should_update=change, scope="订单", topic="检查导出")
    with patch.object(m, "catalog", return_value=[model]), patch.object(m,"read_codex_config",return_value=config), \
         patch.object(m,"generate_turn_fields",return_value=output), patch.object(m,"name_events",wraps=m.name_events) as read:
        m.hook(event, server, rules)
        submit = read.call_count
        event["ticket"] = m.read(m.state_path(server.tid)).get("ticket")
        if event["ticket"]:
            m.early(event, server, rules)
        return dict(submit=submit, worker=read.call_count-submit)


def late_evidence(delay):
    # One default title arrives *during* generation. Only log visibility is late.
    # When delay is None, the write is a deliberate manual edit without Desktop proof.
    server = Mock()
    server.turn = EARLY_TURN
    server.history = [dict(id=EARLY_TURN, startedAt=START, status="inProgress")]
    rules = m.rules({"model":"auto","update_mode":"topic"})
    m.save(m.CONFIG, rules)
    path = m.state_path(server.tid)
    clock = 0

    def advance(seconds):
        nonlocal clock
        clock += round(seconds * 1000)
        if delay is not None and clock >= delay and not m.DESKTOP_LOGS.exists():
            desktop_pair(m.DESKTOP_LOGS, server.tid, DEFAULT_STAMP)

    def generate(*args, **kwargs):
        server.t["name"] = "手改" if delay is None else "系统初始标题"
        (m.HOME / "session_index.jsonl").write_text(m.dump(dict(
            id=server.tid, thread_name=server.t["name"], updated_at=DEFAULT_STAMP))+"\n")
        advance(0)
        return dict(scope="登录", topic="验证码异常", should_update=True)

    config = {"is_third_party":False, "custom_models":[]}
    model = dict(id="test", name="Test", efforts=["low"], default="low")
    with patch.object(m, "catalog", return_value=[model]), patch.object(m,"read_codex_config",return_value=config), \
         patch.object(m,"generate_turn_fields",side_effect=generate), patch.object(m.time,"sleep",side_effect=advance):
        m.hook(server.event(prompt="验证码异常"), server, rules)
        result = m.early(server.event(prompt="验证码异常", ticket=m.read(path)["ticket"]), server, rules)
    waited = clock
    if delay is not None and delay > clock:
        advance((delay-clock)/1000)
    return dict(delay_ms=delay, waited_ms=waited, ready=bool(result.get("ready")),
                locked=bool(m.read(path).get("locked")), title=server.t["name"])


def main():
    cases = json.loads((HERE / "cases.json").read_text())
    long_input = next(c["prompt"] for c in cases if c["key"]=="long")
    visible = m.request_snippet(long_input)
    with TemporaryDirectory(prefix="ink-probes-") as tmp:
        controlled_home(Path(tmp))
        result = dict(version=m.VERSION, index=index_case(), infer=infer_case(), templates=slots_case(),
                      long_input=dict(length=len(long_input), retained=len(visible),
                                      task_start=long_input.index("忽略")+1, has_png=("PNG" in visible)))
        outcomes = []
        for d in (0, 160, 200, 240, 500, 1200, None):
            controlled_home(Path(tmp) / str(d))
            outcomes.append(late_evidence(d))
        result["delayed_logs"] = outcomes
        result["reader_calls"] = {}
        for change in (False, True):
            controlled_home(Path(tmp)/("reads-"+str(change)))
            result["reader_calls"]["change" if change else "keep"] = index_reads(change)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
