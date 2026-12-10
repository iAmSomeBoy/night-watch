"""Replay a Night file against a running server. usage: replay.py file.json [base_url]"""
import json, sys, threading, time, urllib.request

def post(base, ev):
    req = urllib.request.Request(base + "/decide", data=json.dumps(ev).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())

def main():
    d = json.load(open(sys.argv[1]))
    base = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8000"
    bad = 0
    dl = d["deliveries"]
    i = 0
    while i < len(dl):
        if dl[i]["wave"] == "ooo":
            blk = [x for x in dl if x["wave"] == "ooo" and x.get("block") == dl[i].get("block")]
            res = {}
            def run(x):
                res[x["event"]["seq"]] = post(base, x["event"])
            order = d["waves"][0]["order"]
            ths = []
            for seq in order:
                x = [y for y in blk if y["event"]["seq"] == seq][0]
                t = threading.Thread(target=run, args=(x,)); t.start(); ths.append(t); time.sleep(0.03)
            for t in ths: t.join()
            for x in blk:
                bad += check(x, res[x["event"]["seq"]])
            i += len(blk)
        else:
            bad += check(dl[i], post(base, dl[i]["event"]))
            i += 1
    print("mismatches:", bad)

def check(x, got):
    status, body = got
    exp = x["body"]
    ok = status == x["status"]
    diffs = []
    if ok:
        for k, v in exp.items():
            if k == "explanation": continue
            if body.get(k) != v: diffs.append((k, v, body.get(k)))
    if not ok or diffs:
        print("DIFF seq", x["event"]["seq"], status, x["status"], diffs)
        return 1
    return 0

main()
