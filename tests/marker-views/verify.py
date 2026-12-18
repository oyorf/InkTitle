"""Read synthetic titles back from an isolated Codex app-server, never the user's chats."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[1] / "plugins/ink-title"))


def seed(home, folder, task):
    tid = str(uuid4())
    now = datetime.now(timezone.utc)
    stamp = now.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    file = home / "sessions" / now.strftime("%Y/%m/%d") / (now.strftime("rollout-%Y-%m-%dT%H-%M-%S-") + tid + ".jsonl")
    file.parent.mkdir(parents=True, exist_ok=True)
    events = [
        ("session_meta", dict(id=tid, timestamp=stamp, cwd=str(folder), originator="Codex Desktop",
                              source="vscode", thread_source="user", cli_version="0.178.0", model_provider="openai")),
        ("event_msg", dict(type="user_message", message=task["zh"], images=[], local_images=[], text_elements=[])),
    ]
    with file.open("x") as output:
        for kind, payload in events:
            print(json.dumps(dict(type=kind, payload=payload, timestamp=stamp)), file=output)
    return task["order"], tid, file, folder, task


with tempfile.TemporaryDirectory(prefix="ink-marker-") as location:
    home = Path(location).resolve()
    os.environ.update(HOME=str(home), CODEX_HOME=str(home))
    import titles
    assert titles.HOME == home
    folders = [here / "商城", here / "博客"]
    chats = sorted(seed(home, folder, task) for folder in folders
                   for task in json.loads((folder / "tasks.json").read_text()))
    result = {}
    for lang, names in [("zh", ["商城", "博客"]), ("en", ["Shop", "Blog"])]:
        projects = dict(zip(map(str, folders), names))
        result[lang] = {}
        for mode in ("off", "name"):
            rules = titles.rules(dict(strategy="minimal", template="{topic}", projects=projects,
                                       marker_mode=mode, title_lang=lang))
            with titles.Server() as server:
                for _, tid, file, folder, task in chats:
                    assert Path(server.thread(tid)["path"]).resolve() == file
                    name = titles.render(rules, dict(marker_key=titles.marker_key(rules, str(folder)), topic=task[lang]))
                    server.call("thread/name/set", threadId=tid, name=name)
            with titles.Server() as server:
                rows = [server.thread(tid) for _, tid, *_ in chats]
            recent = [row["name"] for row in rows]
            grouped = [row["name"] for row in rows if row["cwd"] == str(folders[0])]
            assert grouped == recent[::2] and len(grouped) == 2
            assert (recent[0] == recent[1]) == (mode == "off")
            for title, (_, _, _, folder, task) in zip(recent, chats):
                prefix = projects[str(folder)] + ("｜" if lang == "zh" else " | ") if mode == "name" else ""
                assert title == prefix + task[lang]
            result[lang][mode] = dict(recent=recent, grouped=grouped, folder=names[0])
    print(json.dumps(result, ensure_ascii=False))
