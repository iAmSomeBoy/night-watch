"""Night Watch engine: validation, ordering, ledger, pipeline."""
import json
import re
import threading
import time

from rules_eval import (parse_ts, parse_date, local_dt, get_path, eval_cond, cond_facts,
                        fact_value, OUT_TYPES, IN_TYPES)
import compiler

SEGMENTS = {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
AGE_BANDS = {"18-25", "26-35", "36-45", "46-59", "60+"}
RAILS = {"NPSB", "BEFTN", "RTGS", "INTERNAL"}
ENTRY = {"ONLINE", "POS"}
VERDICTS = {"FRAUD", "LEGIT"}
DECISIONS = {"APPROVE", "HOLD", "DECLINE"}
SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}

# field name -> kind. kinds: s string, i int, p positive int, b bool, ts, rail, seg, age, entry, verdict
TYPE_FIELDS = {
    "LOGIN": [("customer", "customer"), ("device_id", "s"), ("geo", "s"), ("success", "b")],
    "SIM_SWAP": [("customer", "customer")],
    "DEVICE_CHANGE": [("customer", "customer"), ("old_device_id", "s"), ("new_device_id", "s")],
    "PASSWORD_RESET": [("customer", "customer"), ("device_id", "s"), ("method", "s")],
    "BENEFICIARY_ADD": [("customer", "customer"), ("beneficiary", "beneficiary")],
    "TRANSFER": [("customer", "customer"), ("account_id", "s"), ("amount", "p"), ("rail", "rail"),
                 ("device_id", "s"), ("geo", "s"), ("counterparty", "counterparty")],
    "MFS_CASHOUT": [("customer", "customer"), ("account_id", "s"), ("amount", "p"),
                    ("agent_id", "s"), ("geo", "s")],
    "CARD_TXN": [("customer", "customer"), ("account_id", "s"), ("amount", "p"), ("card_id", "s"),
                 ("merchant", "merchant"), ("entry_mode", "entry")],
    "BILL_PAY": [("customer", "customer"), ("account_id", "s"), ("amount", "p"),
                 ("biller_category", "s")],
    "SALARY_CREDIT": [("customer", "customer"), ("account_id", "s"), ("amount", "p"), ("source", "s")],
    "REMITTANCE_IN": [("customer", "customer"), ("account_id", "s"), ("amount", "p"),
                      ("source_country", "s")],
    "ANALYST_VERDICT": [("ref_seq", "i"), ("verdict", "verdict")],
    "RULES_UPDATE": [("rules", "rules")],
    "SESSION_START": [("config", "config")],
    "SESSION_END": [],
}
BLOCKS = {
    "customer": [("id", "s"), ("segment", "seg"), ("age_band", "age"), ("account_age_days", "i"),
                 ("last_active_days", "i"), ("avg_monthly_out", "i"), ("home_geo", "s")],
    "beneficiary": [("account_id", "s"), ("bank", "s"), ("name", "s")],
    "counterparty": [("account_id", "s"), ("bank", "s"), ("name", "s"), ("first_seen", "fs")],
    "merchant": [("id", "s"), ("category", "s"), ("country", "s")],
}


class Bad(Exception):
    def __init__(self, status, code):
        self.status = status
        self.code = code


def _isint(v):
    return isinstance(v, int) and not isinstance(v, bool)


def check_kind(v, kind, absent_ok_null=False):
    """Raise Bad for wrong value. v is present and not None unless kind allows."""
    if kind == "s":
        ok = isinstance(v, str)
    elif kind == "i":
        ok = _isint(v)
    elif kind == "p":
        ok = _isint(v) and v > 0
    elif kind == "b":
        ok = isinstance(v, bool)
    elif kind == "ts":
        ok = parse_ts(v) is not None
    elif kind == "rail":
        ok = v in RAILS if isinstance(v, str) else False
    elif kind == "seg":
        ok = isinstance(v, str) and v in SEGMENTS
    elif kind == "age":
        ok = isinstance(v, str) and v in AGE_BANDS
    elif kind == "entry":
        ok = isinstance(v, str) and v in ENTRY
    elif kind == "verdict":
        ok = isinstance(v, str) and v in VERDICTS
    else:
        ok = True
    if not ok:
        raise Bad(400, "INVALID_FIELD")


def validate_block(v, fields):
    if not isinstance(v, dict):
        raise Bad(400, "INVALID_FIELD")
    # missing first, then invalid
    for name, kind in fields:
        if kind == "fs":
            if name not in v:
                raise Bad(400, "MISSING_FIELD")
        elif name not in v or v[name] is None:
            raise Bad(400, "MISSING_FIELD")
    for name, kind in fields:
        if kind == "fs":
            if v[name] is not None and parse_date(v[name]) is None:
                raise Bad(400, "INVALID_FIELD")
        else:
            check_kind(v[name], kind)


def validate_ruleset(r):
    if not isinstance(r, dict):
        raise Bad(400, "INVALID_FIELD")
    for k in ("version", "default", "rules"):
        if k not in r or r[k] is None:
            raise Bad(400, "MISSING_FIELD")
    if not isinstance(r["default"], dict) or not isinstance(r["rules"], list):
        raise Bad(400, "INVALID_FIELD")
    d = r["default"]
    for k in ("decision", "reason"):
        if k not in d or d[k] is None:
            raise Bad(400, "MISSING_FIELD")
    for rule in r["rules"]:
        if not isinstance(rule, dict):
            raise Bad(400, "INVALID_FIELD")
        for k in ("id", "priority", "enabled", "text"):
            if k not in rule or rule[k] is None:
                raise Bad(400, "MISSING_FIELD")
    # type problems
    if not isinstance(r["version"], str) or not isinstance(d["decision"], str) \
            or not isinstance(d["reason"], str):
        raise Bad(400, "INVALID_FIELD")
    for rule in r["rules"]:
        if (not isinstance(rule["id"], str) or not _isint(rule["priority"])
                or not isinstance(rule["enabled"], bool) or not isinstance(rule["text"], str)):
            raise Bad(400, "INVALID_FIELD")


def validate_config(c):
    if not isinstance(c, dict):
        raise Bad(400, "INVALID_FIELD")
    for k in ("night_start", "night_end", "hold_capacity_per_hour", "gap_timeout_ms",
              "accounts", "rules"):
        if k not in c or c[k] is None:
            raise Bad(400, "MISSING_FIELD")
    check_kind(c["night_start"], "ts")
    check_kind(c["night_end"], "ts")
    if not _isint(c["hold_capacity_per_hour"]) or c["hold_capacity_per_hour"] < 0:
        raise Bad(400, "INVALID_FIELD")
    if not _isint(c["gap_timeout_ms"]) or c["gap_timeout_ms"] < 0:
        raise Bad(400, "INVALID_FIELD")
    if not isinstance(c["accounts"], list):
        raise Bad(400, "INVALID_FIELD")
    for a in c["accounts"]:
        if not isinstance(a, dict):
            raise Bad(400, "INVALID_FIELD")
        for k in ("account_id", "customer_id", "balance"):
            if k not in a or a[k] is None:
                raise Bad(400, "MISSING_FIELD")
        if (not isinstance(a["account_id"], str) or not isinstance(a["customer_id"], str)
                or not _isint(a["balance"])):
            raise Bad(400, "INVALID_FIELD")
    validate_ruleset(c["rules"])


def validate_event(ev):
    """Static validation (session independent except accounts). Returns type."""
    for k in ("session_id", "seq", "type", "ts", "received_at"):
        if k not in ev or ev[k] is None:
            raise Bad(400, "MISSING_FIELD")
    if not isinstance(ev["session_id"], str) or not _isint(ev["seq"]) or ev["seq"] < 1 \
            or not isinstance(ev["type"], str):
        raise Bad(400, "INVALID_FIELD")
    t = ev["type"]
    if t not in TYPE_FIELDS:
        raise Bad(400, "UNKNOWN_TYPE")
    return t


def validate_fields(ev, t):
    if parse_ts(ev["ts"]) is None or parse_ts(ev["received_at"]) is None:
        raise Bad(400, "INVALID_FIELD")
    fields = TYPE_FIELDS[t]
    for name, kind in fields:
        if name not in ev or ev[name] is None:
            raise Bad(400, "MISSING_FIELD")
    # nested missing before invalid
    for name, kind in fields:
        v = ev[name]
        if kind in BLOCKS:
            validate_block(v, BLOCKS[kind])
        elif kind == "rules":
            validate_ruleset(v)
        elif kind == "config":
            validate_config(v)
        else:
            check_kind(v, kind)
    if t in ("TRANSFER", "MFS_CASHOUT"):
        m = ev.get("memo")
        if m is not None and not isinstance(m, str):
            raise Bad(400, "INVALID_FIELD")


class Session:
    def __init__(self):
        self.cond = threading.Condition()
        self.config = None
        self.balances = {}
        self.frozen = set()
        self.history = []          # (event, ts)
        self.responses = {}        # seq -> (status, body)
        self.payloads = {}         # seq -> normalized event
        self.pending = {}          # seq -> event (waiting)
        self.stored = {}           # seq -> dict(type, decision, amount, account, ...)
        self.holds = {}            # seq -> dict
        self.hold_used = {}        # hour -> count
        self.confirmed_fraud = set()
        self.next_seq = 1
        self.gap_start = {}
        self.rules = []            # compiled
        self.default = {"decision": "APPROVE", "reason": "NONE"}
        self.gap_ms = 1500
        self.started = False


class Engine:
    def __init__(self):
        self.sessions = {}
        self.glock = threading.Lock()

    # -------------------------------------------------------------- entry
    def handle(self, raw):
        """raw: bytes. Returns (status, dict)."""
        try:
            ev = json.loads(raw)
        except Exception:
            return 400, {"error": "MALFORMED_JSON"}
        if not isinstance(ev, dict):
            return 400, {"error": "MALFORMED_JSON"}
        try:
            return self._handle(ev)
        except Bad as b:
            return b.status, {"error": b.code}

    def _handle(self, ev):
        t = validate_event(ev)
        sid = ev["session_id"]
        with self.glock:
            sess = self.sessions.get(sid)
            if sess is None and t == "SESSION_START":
                sess = Session()
                self.sessions[sid] = sess
        if sess is None:
            validate_fields(ev, t)  # report field errors? only one problem per event
            raise Bad(400, "UNKNOWN_SESSION")
        validate_fields(ev, t)
        seq = ev["seq"]
        norm = {k: v for k, v in ev.items() if k != "received_at"}
        with sess.cond:
            if t != "SESSION_START" and not sess.started:
                # session object exists only when started; defensive
                raise Bad(400, "UNKNOWN_SESSION")
            self._check_accounts(sess, ev, t)
            return self._sequence(sess, ev, t, seq, norm)

    def _check_accounts(self, sess, ev, t):
        if not sess.started:
            return
        if t in OUT_TYPES or t in IN_TYPES:
            if ev["account_id"] not in sess.balances:
                raise Bad(400, "UNKNOWN_ACCOUNT")
            if t == "TRANSFER" and ev["rail"] == "INTERNAL":
                if ev["counterparty"]["account_id"] not in sess.balances:
                    raise Bad(400, "UNKNOWN_ACCOUNT")

    # -------------------------------------------------------------- ordering
    def _sequence(self, sess, ev, t, seq, norm):
        # duplicates
        if seq in sess.payloads:
            if sess.payloads[seq] != norm:
                raise Bad(409, "PAYLOAD_MISMATCH")
            return sess.responses[seq] if seq in sess.responses else (200, plain_ack())
        if seq in sess.pending:
            if sess.pending[seq][1] != norm:
                raise Bad(409, "PAYLOAD_MISMATCH")
            while seq not in sess.responses and seq in sess.pending:
                sess.cond.wait(0.05)
            if seq in sess.responses:
                return sess.responses[seq]
        if seq < sess.next_seq:
            raise Bad(409, "STALE_SEQ")
        sess.pending[seq] = (ev, norm)
        gap = sess.gap_ms / 1000.0
        try:
            while True:
                if seq in sess.responses:
                    return sess.responses[seq]
                if seq < sess.next_seq:
                    raise Bad(409, "STALE_SEQ")
                if seq == sess.next_seq:
                    try:
                        resp = self._process(sess, ev, t, seq)
                    except Exception:
                        resp = (200, plain_ack())
                    sess.payloads[seq] = norm
                    sess.responses[seq] = resp
                    sess.pending.pop(seq, None)
                    sess.next_seq = seq + 1
                    sess.gap_start.pop(seq, None)
                    sess.cond.notify_all()
                    return resp
                # blocked: head slot missing
                head = sess.next_seq
                if head in sess.pending:
                    sess.cond.wait(0.02)
                    continue
                now = time.monotonic()
                gs = sess.gap_start.setdefault(head, now)
                remaining = gs + gap - now
                if remaining <= 0:
                    sess.next_seq = head + 1
                    sess.cond.notify_all()
                    continue
                sess.cond.wait(min(remaining, 0.05))
        finally:
            if seq not in sess.responses:
                sess.pending.pop(seq, None)

    # -------------------------------------------------------------- processing
    def _process(self, sess, ev, t, seq):
        ts = parse_ts(ev["ts"])
        if t == "SESSION_START":
            return self._session_start(sess, ev, ts)
        resp = None
        if t == "RULES_UPDATE":
            resp = self._rules_update(sess, ev)
        elif t == "ANALYST_VERDICT":
            self._verdict(sess, ev)
            resp = (200, plain_ack())
        elif t in OUT_TYPES or t in IN_TYPES:
            resp = self._money(sess, ev, t, seq, ts)
        else:
            resp = (200, plain_ack())
        if resp[0] != 422 or t not in ("RULES_UPDATE",):
            pass
        sess.history.append((ev, ts))
        return resp

    def _compile(self, rs):
        return compiler.compile_ruleset(rs)

    def _session_start(self, sess, ev, ts):
        cfg = ev["config"]
        sess.config = cfg
        sess.started = True
        sess.balances = {a["account_id"]: a["balance"] for a in cfg["accounts"]}
        sess.gap_ms = cfg["gap_timeout_ms"]
        sess.default = {"decision": cfg["rules"]["default"]["decision"],
                        "reason": cfg["rules"]["default"]["reason"]}
        sess.hold_cap = cfg["hold_capacity_per_hour"]
        try:
            sess.rules = self._compile(cfg["rules"])
        except Exception:
            sess.rules = []
            sess.history.append((ev, ts))
            return (422, {"error": "COMPILATION_FAILED"})
        sess.history.append((ev, ts))
        return (200, plain_ack())

    def _rules_update(self, sess, ev):
        rs = ev["rules"]
        try:
            rules = self._compile(rs)
        except Exception:
            return (422, {"error": "COMPILATION_FAILED"})
        sess.rules = rules
        sess.default = {"decision": rs["default"]["decision"], "reason": rs["default"]["reason"]}
        return (200, plain_ack())

    # -------------------------------------------------------------- money
    def _money(self, sess, ev, t, seq, ts):
        acct = ev["account_id"]
        amount = ev["amount"]
        if t in IN_TYPES:
            sess.balances[acct] += amount
            sess.stored[seq] = dict(type=t, decision="APPROVE", resolved=True)
            return (200, {"decision": "APPROVE", "reason_codes": ["NONE"], "matched_rules": [],
                          "actions": [], "balance_after": sess.balances[acct],
                          "facts": {}, "explanation": "Money coming in: credited %d Taka." % amount})
        rec = dict(type=t, ev=ev, decision=None, account=acct, amount=amount)
        sess.stored[seq] = rec
        if acct in sess.frozen:
            rec["decision"] = "DECLINE"
            return (200, {"decision": "DECLINE", "reason_codes": ["ACCOUNT_FROZEN"],
                          "matched_rules": [], "actions": [], "balance_after": sess.balances[acct],
                          "facts": {}, "explanation": "DECLINE: the source account is frozen."})
        if sess.balances[acct] < amount:
            rec["decision"] = "DECLINE"
            return (200, {"decision": "DECLINE", "reason_codes": ["INSUFFICIENT_FUNDS"],
                          "matched_rules": [], "actions": [], "balance_after": sess.balances[acct],
                          "facts": {}, "explanation": "DECLINE: available balance is lower than the amount."})
        ctx = dict(ev=ev, ts=ts, history=sess.history, balance=sess.balances[acct],
                   confirmed_fraud=sess.confirmed_fraud)
        cache = {}
        matched = []
        decs = []
        reasons = []
        freeze = False
        rules = sorted([r for r in sess.rules if r["enabled"]], key=lambda r: (r["priority"], r["id"]))
        facts_names = []
        for r in rules:
            cond_facts(r["when"], facts_names)
        for r in rules:
            ok = False
            try:
                ok = eval_cond(r["when"], ctx, cache)
            except Exception:
                ok = False
            if ok:
                matched.append(r["id"])
                th = r["then"]
                decs.append(th["decision"])
                reasons.append(th["reason"])
                if th["decision"] == "DECLINE" and th.get("freeze"):
                    freeze = True
                if r["stop"]:
                    break
        if matched:
            decision = max(decs, key=lambda d: SEVERITY[d])
            rc = []
            for x in reasons:
                if x != "NONE" and x not in rc:
                    rc.append(x)
            if not rc:
                rc = ["NONE"]
        else:
            decision = sess.default["decision"]
            rc = [sess.default["reason"]]
        # facts
        facts = {}
        for fn in facts_names:
            if fn.startswith("event."):
                continue
            if fn not in cache:
                cache[fn] = fact_value(fn, ctx)
            facts[fn] = cache[fn]
        # hold capacity
        hour = (ts + 6 * 3600) // 3600
        if decision == "HOLD":
            if sess.hold_used.get(hour, 0) >= sess.hold_cap:
                decision = "APPROVE"
                rc = ["HOLD_CAPACITY_EXCEEDED"]
            else:
                sess.hold_used[hour] = sess.hold_used.get(hour, 0) + 1
        actions = []
        if decision == "DECLINE" and freeze:
            actions = [{"type": "FREEZE", "account_id": acct}]
            sess.frozen.add(acct)
        # apply
        rec["decision"] = decision
        if decision == "APPROVE":
            sess.balances[acct] -= amount
            self._credit_internal(sess, ev)
        elif decision == "HOLD":
            sess.balances[acct] -= amount
            sess.holds[seq] = dict(open=True)
        resp = {"decision": decision, "reason_codes": rc, "matched_rules": matched,
                "actions": actions, "balance_after": sess.balances[acct], "facts": facts,
                "explanation": "%s%s; facts: %s." % (
                    decision,
                    (" by " + ", ".join(matched) + " (" + ", ".join(rc) + ")") if matched else
                    " by default (" + ", ".join(rc) + ")",
                    ", ".join("%s=%s" % (k, json.dumps(v)) for k, v in facts.items()) or "none")}
        return (200, resp)

    def _credit_internal(self, sess, ev):
        if ev.get("type") == "TRANSFER" and ev.get("rail") == "INTERNAL":
            cp = ev["counterparty"]["account_id"]
            if cp in sess.balances:
                sess.balances[cp] += ev["amount"]

    def _verdict(self, sess, ev):
        ref = ev["ref_seq"]
        v = ev["verdict"]
        rec = sess.stored.get(ref)
        if rec is None or ref not in sess.responses and ref != -1:
            # never processed (or in the future / given up)
            if rec is None:
                return
        if rec["type"] not in OUT_TYPES:
            return
        orig = rec["ev"]
        if v == "FRAUD" and rec["type"] == "TRANSFER":
            sess.confirmed_fraud.add(orig["counterparty"]["account_id"])
        h = sess.holds.get(ref)
        if h and h["open"] and rec["decision"] == "HOLD":
            h["open"] = False
            if v == "FRAUD":
                sess.balances[rec["account"]] += rec["amount"]
            else:
                self._credit_internal(sess, orig)


def plain_ack():
    return {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
