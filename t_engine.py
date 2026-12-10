import sys, json, threading, time
sys.path.insert(0,'.')
from engine import Engine
E = Engine()
def call(ev):
    return E.handle(json.dumps(ev).encode())
CUST = {"id":"C-1","segment":"SALARIED","age_band":"26-35","avg_monthly_out":30000,"home_geo":"Dhaka","account_age_days":900,"last_active_days":1}
import datetime
def ts(m, s=0):
    d = datetime.datetime(2026,12,10,22,0,0)+datetime.timedelta(minutes=m, seconds=s)
    return d.strftime("%Y-%m-%dT%H:%M:%S+06:00")
def ev(sid, seq, typ, m, **kw):
    d = {"session_id":sid,"seq":seq,"type":typ,"ts":ts(m),"received_at":ts(m)}; d.update(kw); return d
def tr(sid, seq, m, amt, cp="X-1", rail="NPSB", first=None, memo=None):
    return ev(sid, seq, "TRANSFER", m, customer=CUST, account_id="A-1", amount=amt, rail=rail, device_id="D-1", geo="Dhaka",
              counterparty={"account_id":cp,"bank":"B","name":"N","first_seen":first}, memo=memo)
RULES = {"version":"R","default":{"decision":"APPROVE","reason":"NONE"},"rules":[
 {"id":"R1","priority":1,"enabled":True,"text":"If the amount is at least 20000 Taka, hold it as a social engineering scam and keep checking the rest."},
 {"id":"R2","priority":2,"enabled":True,"text":"Decline it as an account takeover, freeze the account, and don't check any further rules when the amount is 90000 Taka or more."},
 {"id":"R3","priority":3,"enabled":False,"text":"Decline it as mule activity and keep checking the rest when the amount is at least 1 Taka."}]}
cfg = {"night_start":ts(0),"night_end":ts(300),"hold_capacity_per_hour":2,"gap_timeout_ms":1500,
       "accounts":[{"account_id":"A-1","customer_id":"C-1","balance":100000},{"account_id":"A-2","customer_id":"C-2","balance":500}],"rules":RULES}
S="S1"
print(call(ev(S,1,"SESSION_START",0,config=cfg)))
r = call(tr(S,2,1,25000)); print("hold", r[1]["decision"], r[1]["reason_codes"], r[1]["balance_after"])
r = call(tr(S,3,2,25000)); print("hold", r[1]["decision"], r[1]["balance_after"])
r = call(tr(S,4,3,25000)); print("cap exceeded", r[1]["decision"], r[1]["reason_codes"], r[1]["matched_rules"], r[1]["balance_after"])
print("dup", call(tr(S,4,3,25000))[1]["decision"])
print("mismatch", call(tr(S,4,3,25001)))
r = call(ev(S,5,"ANALYST_VERDICT",4,ref_seq=2,verdict="FRAUD")); print(r)
r = call(tr(S,6,5,1000, cp="X-1")); print("confirmed?", r[1]["balance_after"])   # balance 100000-25000(hold3? no)...
r = call(tr(S,7,6,99000)); print("big", r[1]["decision"], r[1]["reason_codes"], r[1]["actions"], r[1]["balance_after"])
r = call(tr(S,8,7,10)); print("frozen", r[1]["decision"], r[1]["reason_codes"])
r = call(ev(S,9,"SALARY_CREDIT",8,customer=CUST,account_id="A-1",amount=1000,source="X")); print("credit", r[1]["decision"], r[1]["balance_after"])
r = call(tr(S,10,9,5000,cp="A-2",rail="INTERNAL")); print("internal frozen", r[1]["decision"])
print("unknown acct", call(ev(S,11,"TRANSFER",10,customer=CUST,account_id="A-9",amount=5,rail="NPSB",device_id="d",geo="g",counterparty={"account_id":"X","bank":"b","name":"n","first_seen":None})))
print("unknown sess", call(ev("NOPE",1,"SESSION_END",1)))
print("unknown type", call(ev(S,11,"WAT",1)))
print("bad amount", call(tr(S,11,10,-5)))
bad = tr(S,11,10,5); del bad["rail"]; print("missing", call(bad))
print("malformed", E.handle(b"{nope"), E.handle(b"[1]"))
# gap timeout: seq 11 never arrives; send 12
t0=time.time(); r = call(ev(S,12,"SESSION_END",12)); print("gap", r, round(time.time()-t0,2))
print("stale", call(ev(S,11,"LOGIN",11,customer=CUST,device_id="d",geo="g",success=True)))
# ooo
S2="S2"; call(ev(S2,1,"SESSION_START",0,config=cfg))
res={}
def run(e): res[e["seq"]] = call(e)
a = threading.Thread(target=run,args=(ev(S2,3,"LOGIN",3,customer=CUST,device_id="d",geo="g",success=False),)); a.start(); time.sleep(0.05)
b = threading.Thread(target=run,args=(ev(S2,2,"SIM_SWAP",2,customer=CUST),)); b.start(); a.join(); b.join(); print("ooo", res)
# internal transfer credit & hold verdict
S3="S3"; call(ev(S3,1,"SESSION_START",0,config=cfg))
r=call(tr(S3,2,1,30000,cp="A-2",rail="INTERNAL")); print("int hold", r[1]["decision"], r[1]["balance_after"])
call(ev(S3,3,"ANALYST_VERDICT",2,ref_seq=2,verdict="LEGIT"))
r=call(tr(S3,4,3,100,cp="A-2",rail="INTERNAL")); print("A-2 balance via next? sender", r[1]["balance_after"])
