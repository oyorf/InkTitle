"""Isolated Codex fixtures. No real conversation data."""
from datetime import datetime, timedelta
from uuid import uuid4


def mock_server(titles):
    """Populate the connection's startup snapshot using each test's patched catalog."""
    from unittest.mock import MagicMock, PropertyMock, patch
    connection = MagicMock()
    server = connection.__enter__.return_value
    type(server).config = PropertyMock(side_effect=lambda: titles.read_codex_config(server))
    type(server).models = PropertyMock(side_effect=lambda: titles.catalog(server))
    return patch.object(titles, "Server", return_value=connection)


def _log(root, when, run, pid, msg):
    folder = root / when.strftime('%Y/%m/%d')
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'codex-desktop-{run}-{pid}-t0-i1-000001-0.log'
    with path.open('a') as f:
        print(when.isoformat(timespec='milliseconds').replace('+00:00','Z'), 'info', msg, file=f)


def _stamp(stamp):
    return datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%S.%f%z' if '.' in stamp else '%Y-%m-%dT%H:%M:%S%z')


def desktop_pair(root, tid, stamp, *, delay_ms=6, other_launch=False, launch=None):
    ts = _stamp(stamp)
    launch = launch or uuid4()
    _log(root, ts - timedelta(milliseconds=delay_ms), launch, 11,
        '[ephemeral-generation] ephemeral_generation_token_usage feature=thread_title status=success')
    _log(root, ts, uuid4() if other_launch else launch, 12,
        f'[AppServerConnection] response_routed conversationId={tid} errorCode=null method=thread/name/set durationMs=1')
    return launch


def creation_logs(root, tid, stamp, parent, *, launch=None, return_ms=5, other_launch=False):
    ts = _stamp(stamp)
    launch = launch or uuid4()
    _log(root, ts - timedelta(milliseconds=110), launch, 11,
         f'[host-app-server-manager] Conversation created conversationId={tid} threadId={tid}')
    for method, offset in (('turn/start', -30), ('thread/name/set', 0)):
        _log(root, ts + timedelta(milliseconds=offset), launch, 12,
             f'[AppServerConnection] response_routed conversationId={tid} errorCode=null method={method} durationMs=1')
    _log(root, ts + timedelta(milliseconds=return_ms), uuid4() if other_launch else launch, 11,
         f'[electron-message-handler] Sending server response success=true tool=create_thread turnId={parent}')
    return launch
