"""Stop when no service is listening. Never start a model or claim a ticket."""
import json, os, time

def valid(s):
    return isinstance(s,str) and len(s)==36 and all(c in "0123456789abcdef-" for c in s)

def read(path):
    with open(path,"rb") as f:
        return json.load(f)

def signal(root, raw):
    e = json.loads(raw)
    tid, turn = e.get("session_id"), e.get("turn_id")
    if (e.get("hook_event_name")!="Stop" or e.get("agent_id") or e.get("agent_type")
            or e.get("stop_hook_active") or not valid(tid) or not valid(turn)):
        return
    config = os.path.join(root,"rules.json")
    rules = read(config) if os.path.isfile(config) else {}
    if not rules.get("enabled",True) or rules.get("naming_mode","parallel")!="parallel" or rules.get("model")=="":
        return
    path = os.path.join(root,"threads",tid+".json")
    state = read(path) if os.path.isfile(path) else {}
    ticket = state.get("ticket")
    if (not valid(ticket) or state.get("track")!="early" or state.get("turn")!=turn
            or any(state.get(k) for k in ("locked","issued","attempted"))):
        return
    clock = (lambda:time.clock_gettime(time.CLOCK_MONOTONIC)) if hasattr(time,"CLOCK_MONOTONIC") else time.monotonic
    limit = clock()+5 if rules.get("wait_for_title",True) and not state.get("owner") else None
    path_out = os.path.join(root,"threads",ticket+".ending")
    tmp = path_out+"."+os.urandom(8).hex()
    try:
        with os.fdopen(os.open(tmp,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"w") as f:
            json.dump(limit,f)
        if read(path).get("ticket")==ticket and not os.path.exists(path_out):
            os.replace(tmp,path_out)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    while limit and clock()<limit and read(path).get("ticket")==ticket:
        time.sleep(.02)
