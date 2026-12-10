import json, threading, time, urllib.request, random, datetime
BASE="http://127.0.0.1:8000"
def post(ev):
    req=urllib.request.Request(BASE+"/decide",data=json.dumps(ev).encode(),headers={"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req,timeout=10) as r: return r.status,json.loads(r.read())
    except urllib.error.HTTPError as e: return e.code,json.loads(e.read())
CUST={"id":"C-1","segment":"SALARIED","age_band":"26-35","avg_monthly_out":30000,"home_geo":"Dhaka","account_age_days":900,"last_active_days":1}
def ts(m): return (datetime.datetime(2026,12,10,22,0,0)+datetime.timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%S+06:00")
RULES={"version":"R","default":{"decision":"APPROVE","reason":"NONE"},"rules":[
 {"id":"R2","priority":2,"enabled":True,"text":"Decline it as an account takeover, freeze the account, and don't check any further rules when the amount is 90000 Taka or more."}]}
def night(i, out):
    sid="L%d"%i
    cfg={"night_start":ts(0),"night_end":ts(300),"hold_capacity_per_hour":2,"gap_timeout_ms":1500,"accounts":[{"account_id":"A-1","customer_id":"C-1","balance":1000}],"rules":RULES}
    s,b=post({"session_id":sid,"seq":1,"type":"SESSION_START","ts":ts(0),"received_at":ts(0),"config":cfg})
    evs=[]
    for k in range(2,32):
        evs.append({"session_id":sid,"seq":k,"type":"BILL_PAY","ts":ts(k),"received_at":ts(k),"customer":CUST,"account_id":"A-1","amount":100,"biller_category":"ELECTRICITY"})
    random.shuffle(evs)
    res={}
    def run(e): res[e["seq"]]=post(e)
    th=[threading.Thread(target=run,args=(e,)) for e in evs]
    [t.start() for t in th]; [t.join() for t in th]
    appr=sum(1 for k,(s,b) in res.items() if b.get("decision")=="APPROVE")
    dec=sum(1 for k,(s,b) in res.items() if b.get("reason_codes")==["INSUFFICIENT_FUNDS"])
    bal=[b["balance_after"] for k,(s,b) in sorted(res.items())]
    out[i]=(appr,dec,bal==sorted(bal,reverse=True),min(bal))
out={}
t0=time.time()
ths=[threading.Thread(target=night,args=(i,out)) for i in range(20)]
[t.start() for t in ths]; [t.join() for t in ths]
print(round(time.time()-t0,2),"s", set(out.values()))
