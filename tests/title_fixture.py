"""An isolated pair of Desktop generation and name-write logs. No real conversation data."""
from datetime import datetime, timedelta
from uuid import uuid4


def desktop_pair(root, tid, stamp, *, delay_ms=6, other_launch=False, launch=None):
    ts = datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%S.%f%z' if '.' in stamp else '%Y-%m-%dT%H:%M:%S%z')
    launch = launch or uuid4()

    def log(when, run, pid, msg):
        folder = root / when.strftime('%Y/%m/%d')
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f'codex-desktop-{run}-{pid}-t0-i1-000001-0.log'
        with path.open('a') as f:
            print(when.isoformat(timespec='milliseconds').replace('+00:00','Z'), 'info', msg, file=f)

    log(ts - timedelta(milliseconds=delay_ms), launch, 11,
        '[ephemeral-generation] ephemeral_generation_token_usage feature=thread_title status=success')
    log(ts, uuid4() if other_launch else launch, 12,
        f'[AppServerConnection] response_routed conversationId={tid} errorCode=null method=thread/name/set durationMs=1')
    return launch
