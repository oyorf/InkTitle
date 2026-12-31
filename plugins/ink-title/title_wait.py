"""Wait for the first title or Stop. A timer is never permission to commit."""
from contextlib import ExitStack, contextmanager
import os
import sys
import threading


@contextmanager
def _mac(paths, stack):
    import select
    queue = select.kqueue()
    stack.callback(queue.close)
    reader, writer = os.pipe()
    stack.callback(os.close, reader)
    stack.callback(os.close, writer)
    flags = select.KQ_EV_ADD | select.KQ_EV_CLEAR
    mask = (select.KQ_NOTE_WRITE | select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME |
            select.KQ_NOTE_EXTEND)
    changes = [select.kevent(reader, filter=select.KQ_FILTER_READ, flags=flags)]
    for path in paths:
        try:
            fd = os.open(path, getattr(os,"O_EVTONLY",os.O_RDONLY) | os.O_NONBLOCK)
        except FileNotFoundError:
            continue  # The parent directory will report creation.
        stack.callback(os.close, fd)
        changes.append(select.kevent(fd, filter=select.KQ_FILTER_VNODE, flags=flags, fflags=mask))
    queue.control(changes, 0, 0)
    yield lambda: os.write(writer,b"x"), lambda: queue.control(None,1,None)


@contextmanager
def _windows(paths, stack):
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32",use_last_error=True)
    def api(name, result, *args):
        fn = getattr(kernel,name)
        fn.restype,fn.argtypes = result,args
        return fn
    handle,word,flag = wintypes.HANDLE,wintypes.DWORD,wintypes.BOOL
    create = api("CreateEventW",handle,ctypes.c_void_p,flag,flag,wintypes.LPCWSTR)
    signal = api("SetEvent",flag,handle)
    watch = api("FindFirstChangeNotificationW",handle,wintypes.LPCWSTR,flag,word)
    wait = api("WaitForMultipleObjects",word,word,ctypes.POINTER(handle),flag,word)
    end = create(None,True,False,None)
    if not end:
        raise ctypes.WinError(ctypes.get_last_error())
    stack.callback(api("CloseHandle",flag,handle),end)
    handles = [end]
    for folder in {p if p.is_dir() else p.parent for p in paths}:
        change = watch(str(folder),False,0x1 | 0x2 | 0x8 | 0x10)
        if change == handle(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        stack.callback(api("FindCloseChangeNotification",flag,handle),change)
        handles.append(change)
    array = (handle*len(handles))(*handles)
    def receive():
        if wait(len(handles),array,False,0xffffffff)==0xffffffff:
            raise ctypes.WinError(ctypes.get_last_error())
    yield lambda: signal(end),receive


def until_changed(paths, wake, ready, interval):
    """Arm before rechecking so neither an index append nor Stop can be lost."""
    watch = {"darwin":_mac,"win32":_windows}.get(sys.platform)
    if watch and (wake is None or hasattr(wake,"subscribe")):
        while True:
            with ExitStack() as stack:
                try:
                    notify,receive = stack.enter_context(watch(paths(),stack))
                except OSError:
                    break
                if wake is not None:
                    stack.enter_context(wake.subscribe(notify))
                if ready():
                    return
                try:
                    receive()
                except OSError:
                    break
    # Unsupported filesystems and standalone callers still require a real
    # event. Back off metadata probes without imposing a title deadline.
    signal = wake if wake is not None else threading.Event()
    delay = interval
    while not ready():
        signal.wait(delay)
        delay = min(delay*1.6,interval*10)
