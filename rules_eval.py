"""Rule evaluation: facts, features, operators."""
import re
import unicodedata
from datetime import datetime, timezone, timedelta

TZ = timezone(timedelta(hours=6))
TS_RE = re.compile(r"^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)\+06:00$")
DATE_RE = re.compile(r"^(\d{4})-(\d\d)-(\d\d)$")

OUT_TYPES = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")
IN_TYPES = ("SALARY_CREDIT", "REMITTANCE_IN")


def parse_ts(s):
    """Return epoch seconds or None."""
    if not isinstance(s, str):
        return None
    m = TS_RE.match(s)
    if not m:
        return None
    try:
        dt = datetime(*map(int, m.groups()), tzinfo=TZ)
    except ValueError:
        return None
    return int(dt.timestamp())


def parse_date(s):
    if not isinstance(s, str):
        return None
    m = DATE_RE.match(s)
    if not m:
        return None
    try:
        return datetime(*map(int, m.groups())).date()
    except ValueError:
        return None


def local_dt(epoch):
    return datetime.fromtimestamp(epoch, TZ)


def get_path(ev, path):
    cur = ev
    for p in path.split("."):
        if isinstance(cur, dict) and p in cur:
            cur = cur[p]
        else:
            return None
    if isinstance(cur, (list, dict)):
        return None
    return cur


# ---------------------------------------------------------------- catalog
KEYS = {
    "account": "account_id",
    "customer": "customer.id",
    "card": "card_id",
    "device": "device_id",
    "payee": "counterparty.account_id",
}
OUT4 = ["TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"]


def F(agg, types, key, W=None, inc=False, flt=None, field=None):
    return dict(agg=agg, types=types, key=key, W=W, inc=inc, flt=flt, field=field)


CATALOG = {}
CATALOG["f.agents_90m"] = F("distinct", ["MFS_CASHOUT"], "account", 90, True, field="agent_id")
CATALOG["f.bills_20m"] = F("count", ["BILL_PAY"], "account", 20)
CATALOG["f.card_30m"] = F("count", ["CARD_TXN"], "card", 30)
CATALOG["f.card_cnt_5m"] = F("count", ["CARD_TXN"], "card", 5)
CATALOG["f.card_count_10m"] = F("count", ["CARD_TXN"], "card", 10)
CATALOG["f.card_txn_15m"] = F("count", ["CARD_TXN"], "card", 15)
CATALOG["f.card_max_120m"] = F("max", ["CARD_TXN"], "card", 120, True)
CATALOG["f.card_max_30m"] = F("max", ["CARD_TXN"], "card", 30)
CATALOG["f.cash_count_60m"] = F("count", ["MFS_CASHOUT"], "customer", 60)
CATALOG["f.cash_max_45m"] = F("max", ["MFS_CASHOUT"], "account", 45)
CATALOG["f.cashouts_10m"] = F("count", ["MFS_CASHOUT"], "account", 10)
CATALOG["f.cp_senders_30m"] = F("distinct", ["TRANSFER"], "payee", 30, True, field="account_id")
CATALOG["f.cust_amt_60m"] = F("sum", ["TRANSFER", "LOGIN"], "customer", 60)
CATALOG["f.dev_big_60m"] = F("count", ["TRANSFER", "MFS_CASHOUT"], "device", 60, flt="big")
CATALOG["f.dev_fail_30m"] = F("count", ["LOGIN"], "device", 30, flt="failed")
CATALOG["f.dev_people_60m"] = F("distinct", ["LOGIN", "TRANSFER"], "device", 60, field="customer.id")
CATALOG["f.devices_60m"] = F("distinct", ["LOGIN"], "customer", 60, field="device_id")
CATALOG["f.failed_25m"] = F("count", ["LOGIN"], "customer", 25, flt="failed")
for _n in (20, 30, 45, 60):
    CATALOG["f.failed_logins_%dm" % _n] = F("count", ["LOGIN"], "customer", _n, flt="failed")
CATALOG["f.last_memo"] = F("last", ["TRANSFER"], "account", field="memo")
CATALOG["f.last_out_memo"] = F("last", ["TRANSFER", "MFS_CASHOUT"], "account", field="memo")
CATALOG["f.last_reset_method"] = F("last", ["PASSWORD_RESET"], "customer", field="method")
CATALOG["f.mins_since_device_change"] = F("mins", ["DEVICE_CHANGE"], "customer")
CATALOG["f.mins_since_fail"] = F("mins", ["LOGIN"], "customer", flt="failed")
CATALOG["f.mins_since_login"] = F("mins", ["LOGIN"], "customer", flt="success")
CATALOG["f.mins_since_out"] = F("mins", OUT4, "account")
CATALOG["f.mins_since_reset"] = F("mins", ["PASSWORD_RESET"], "customer")
CATALOG["f.mins_since_sim_swap"] = F("mins", ["SIM_SWAP"], "customer")
CATALOG["f.new_device"] = F("last", ["DEVICE_CHANGE"], "customer", field="new_device_id")
CATALOG["f.out_cnt_60m"] = F("count", OUT4, "account", 60)
for _n in (10, 15, 20, 25, 30):
    CATALOG["f.out_count_%dm" % _n] = F("count", OUT4, "account", _n)
CATALOG["f.out_new_sum_90m"] = F("sum", ["TRANSFER"], "account", 90, flt="newpayee")
CATALOG["f.out_sum_30m_inc"] = F("sum", OUT4, "account", 30, True)
for _n in (15, 30, 60, 90):
    CATALOG["f.out_sum_%dm" % _n] = F("sum", OUT4, "account", _n)
CATALOG["f.payers_60m"] = F("distinct", ["TRANSFER"], "payee", 60, field="account_id")
CATALOG["f.senders_15m"] = F("distinct", ["TRANSFER"], "payee", 15, True, field="account_id")
CATALOG["f.senders_to_cp_60m"] = F("distinct", ["TRANSFER"], "payee", 60, True, field="account_id")
CATALOG["f.small_card_10m"] = F("count", ["CARD_TXN"], "card", 10, flt="small")
CATALOG["f.tr_max_60m"] = F("max", ["TRANSFER"], "account", 60)

BUILTINS = {
    "account.balance", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new", "counterparty.first_seen_days", "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add",
}


def _flt_ok(flt, h):
    if flt is None:
        return True
    if flt == "failed":
        return h.get("success") is False
    if flt == "success":
        return h.get("success") is True
    a = h.get("amount")
    isnum = isinstance(a, int) and not isinstance(a, bool)
    if flt == "big":
        return isnum and a >= 10000
    if flt == "small":
        return isnum and a <= 100
    if flt == "newpayee":
        return get_path(h, "counterparty.first_seen") is None
    return True


def _vkey(v):
    return (type(v).__name__, v)


def compute_feature(name, spec, cur, cur_ts, history):
    keyval = get_path(cur, KEYS[spec["key"]])
    if keyval is None:
        return None
    kp = KEYS[spec["key"]]
    agg = spec["agg"]
    types = spec["types"]
    flt = spec["flt"]
    W = spec["W"]
    cands = []
    if agg in ("mins", "last"):
        for h, hts in reversed(history):
            if h.get("type") in types and get_path(h, kp) == keyval and _flt_ok(flt, h):
                cands = [(h, hts)]
                break
        if not cands:
            return None
        h, hts = cands[0]
        if agg == "mins":
            return (cur_ts - hts) // 60
        return get_path(h, spec["field"])
    lo = cur_ts - W * 60
    for h, hts in history:
        if lo <= hts <= cur_ts and h.get("type") in types and get_path(h, kp) == keyval and _flt_ok(flt, h):
            cands.append((h, hts))
    if spec["inc"] and cur.get("type") in types and _flt_ok(flt, cur):
        cands.append((cur, cur_ts))
    if agg == "count":
        return len(cands)
    if agg in ("sum", "max"):
        amts = [h["amount"] for h, _ in cands
                if isinstance(h.get("amount"), int) and not isinstance(h.get("amount"), bool)]
        if agg == "sum":
            return sum(amts)
        return max(amts) if amts else None
    if agg == "distinct":
        vals = set()
        for h, _ in cands:
            v = get_path(h, spec["field"])
            if v is not None:
                vals.add(_vkey(v))
        return len(vals)
    return None


# ---------------------------------------------------------------- facts
def fact_value(name, ctx):
    """ctx: dict with ev, ts, history, balance, confirmed_fraud(set), benef(list)."""
    ev = ctx["ev"]
    if name.startswith("event."):
        return get_path(ev, name[6:])
    if name in CATALOG:
        return compute_feature(name, CATALOG[name], ev, ctx["ts"], ctx["history"])
    t = ev.get("type")
    if name == "account.balance":
        return ctx["balance"]
    if name == "txn.hour":
        return local_dt(ctx["ts"]).hour
    if name == "txn.geo_is_home":
        geo = get_path(ev, "geo")
        if geo is None:
            return None
        return geo == get_path(ev, "customer.home_geo")
    if name == "txn.amount_pct_of_monthly_avg":
        a = ev.get("amount")
        avg = get_path(ev, "customer.avg_monthly_out")
        if a is None or avg is None:
            return None
        return (a * 100) // max(1, avg)
    if t != "TRANSFER":
        if name in BUILTINS:
            return None
    if name == "counterparty.is_new":
        if "counterparty" not in ev:
            return None
        return get_path(ev, "counterparty.first_seen") is None
    if name == "counterparty.first_seen_days":
        d = parse_date(get_path(ev, "counterparty.first_seen"))
        if d is None:
            return None
        return (local_dt(ctx["ts"]).date() - d).days
    if name == "counterparty.confirmed_fraud":
        return get_path(ev, "counterparty.account_id") in ctx["confirmed_fraud"]
    if name == "counterparty.mins_since_beneficiary_add":
        cid = get_path(ev, "customer.id")
        pid = get_path(ev, "counterparty.account_id")
        for h, hts in reversed(ctx["history"]):
            if (h.get("type") == "BENEFICIARY_ADD" and get_path(h, "customer.id") == cid
                    and get_path(h, "beneficiary.account_id") == pid):
                return (ctx["ts"] - hts) // 60
        return None
    return None


# ---------------------------------------------------------------- operators
def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def same_type(a, b):
    if is_num(a) and is_num(b):
        return True
    return type(a) is type(b)


def nfc_lower(s):
    return unicodedata.normalize("NFC", s).lower()


def leaf(fv, op, val):
    if op == "is_missing":
        return fv is None
    if fv is None:
        return False
    if op in ("eq", "neq"):
        if not same_type(fv, val):
            return False
        return (fv == val) if op == "eq" else (fv != val)
    if op in ("gt", "gte", "lt", "lte"):
        if not is_num(fv) or not is_num(val):
            return False
        return {"gt": fv > val, "gte": fv >= val, "lt": fv < val, "lte": fv <= val}[op]
    if op in ("in", "not_in"):
        if not isinstance(val, list):
            return False
        found = any(same_type(fv, x) and fv == x for x in val)
        return found if op == "in" else (not found)
    if op == "contains_any":
        if not isinstance(fv, str) or not isinstance(val, list):
            return False
        a = nfc_lower(fv)
        return any(isinstance(x, str) and nfc_lower(x) in a for x in val)
    return False


def eval_cond(c, ctx, cache):
    if "all" in c:
        return all(eval_cond(x, ctx, cache) for x in c["all"])
    if "any" in c:
        return any(eval_cond(x, ctx, cache) for x in c["any"])
    if "not" in c:
        return not eval_cond(c["not"], ctx, cache)
    f = c["fact"]
    if f not in cache:
        cache[f] = fact_value(f, ctx)
    return leaf(cache[f], c["op"], c.get("value"))


def cond_facts(c, out):
    if "all" in c:
        for x in c["all"]:
            cond_facts(x, out)
    elif "any" in c:
        for x in c["any"]:
            cond_facts(x, out)
    elif "not" in c:
        cond_facts(c["not"], out)
    else:
        out.append(c["fact"])
