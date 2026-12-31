"""Run the real macOS Stop executable against a blocked, isolated T1 worker."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from uuid import uuid4
from unittest.mock import patch

import isolated


def check(home):
    os.environ["CODEX_HOME"] = str(home)
    sys.path.insert(0,str(isolated.PLUGIN))
    import inkd
    import ipc
    import engine_core as m
    assert home==m.HOME and Path(ipc.DATA)==m.DATA
    m.save(m.CONFIG,dict(naming_mode="parallel", wait_for_title=False))
    engine = inkd.Engine()
    engine.warm = lambda: None
    engine.connection = lambda rules: None
    service = threading.Thread(target=engine.serve,daemon=True)
    service.start()
    try:
        deadline = time.monotonic()+3
        while not ipc.exchange("ping",{}):
            assert time.monotonic()<deadline
            time.sleep(.01)
        for case in ("M1","M2","M8","M9"):
            tid,turn = str(uuid4()),str(uuid4())
            state = (dict(awaiting_answer=True,awaiting_turn=turn) if case=="M9"
                     else dict(provisional=True,provisional_turn=turn,issued=True))
            m.save(m.state_path(tid),dict(state,turn=turn))
            event = dict(session_id=tid,turn_id=turn,hook_event_name="Stop",
                         last_assistant_message="合成测试回复")
            entered,release = threading.Event(),threading.Event()
            def blocked(*args,**kwargs):
                entered.set()
                release.wait(3)
            with patch.object(m,"refine_turn",side_effect=blocked) as task:
                try:
                    elapsed,reply = isolated.elapsed([*isolated.COMMAND,"stop"],m.dump(event).encode())
                    assert json.loads(reply)=={} and entered.wait(1)
                    done, = [job[0] for job in engine.tasks.copy().values()]
                    assert not done.is_set() and elapsed<55,(case,elapsed)
                finally:
                    release.set()
                assert done.wait(1)
                task.assert_called_once()
                print(json.dumps(dict(case=case,stop_ms=elapsed,wait_for_title=False)))
    finally:
        engine.shutdown.set()
        service.join(2)
        assert not service.is_alive()


if __name__=="__main__":
    if sys.platform!="darwin":
        raise SystemExit("This timing check needs the macOS hook executable.")
    # Engine.serve sets the process umask. Run only in this standalone process.
    with tempfile.TemporaryDirectory(prefix="ink-no-wait-") as tmp:
        check(Path(tmp).resolve())
