"""Measure Stop with a matching, pending ticket and no running inkd or model."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

import isolated
from report import stats


def run():
    with TemporaryDirectory(prefix="ink-cold-stop-") as tmp:
        home = Path(tmp).resolve()
        os.environ.update(HOME=str(home),CODEX_HOME=str(home))
        sys.path.insert(0,str(isolated.PLUGIN))
        import titles as m
        assert m.HOME==home
        m.save(m.CONFIG,dict(naming_mode="parallel",wait_for_title=False))
        rev = m.naming_revision(m.rules())
        tid,turn = str(uuid4()),str(uuid4())
        data = json.dumps(dict(session_id=tid,turn_id=turn,hook_event_name="Stop")).encode()
        samples = []
        for i in range(123):
            ticket = str(uuid4())
            m.save(m.state_path(tid),dict(ticket=ticket,turn=turn,track="early",config_revision=rev))
            duration, response = isolated.elapsed([*isolated.COMMAND, "stop"],data)
            assert json.loads(response)=={} and m.read(m.ending_path(ticket)) is None
            assert not (m.DATA/"inkd.sockpath").exists() and not (m.DATA/"inkd-v2.json").exists()
            if i>=3:
                samples.append(round(duration,3))
        return dict(summary=stats(samples),ms=samples)


if __name__=="__main__":
    print(json.dumps(run()))
