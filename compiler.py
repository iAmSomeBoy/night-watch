"""English rule text -> compiled rule (deterministic, keyword-table based)."""
import re
import unicodedata

from rules_eval import CATALOG, OUT4

Q = "\x01"      # quoted string placeholder delimiter
P0, P1 = "\x02", "\x03"   # protected span delimiters

NEVER = {"fact": "x.undefined", "op": "eq", "value": True}
ALWAYS = {"all": []}

TYPE_WORDS = [
    ("LOGIN", r"\blog ?ins?\b|\blog in\b|\blogged in\b|\blogins\b"),
    ("SIM_SWAP", r"sim swap|sim card|\bsim\b"),
    ("DEVICE_CHANGE", r"device changes?|changed (?:the |their )?device|moved the account"),
    ("PASSWORD_RESET", r"password resets?|password was reset|reset"),
    ("BENEFICIARY_ADD", r"beneficiary add|beneficiar"),
    ("TRANSFER", r"\btransfers?\b"),
    ("MFS_CASHOUT", r"\bmfs\b|cash-?outs?"),
    ("CARD_TXN", r"card payments?|card transactions?|card txns?"),
    ("BILL_PAY", r"bill payments?"),
    ("SALARY_CREDIT", r"salary credit"),
    ("REMITTANCE_IN", r"incoming remittance|remittance"),
    ("ANALYST_VERDICT", r"analyst verdict"),
]
PLAIN_TYPE = {
    "login": "LOGIN", "device change": "DEVICE_CHANGE", "sim swap": "SIM_SWAP",
    "password reset": "PASSWORD_RESET", "beneficiary add": "BENEFICIARY_ADD",
    "transfer": "TRANSFER", "mfs cash-out": "MFS_CASHOUT", "mfs cashout": "MFS_CASHOUT",
    "card payment": "CARD_TXN", "bill payment": "BILL_PAY", "salary credit": "SALARY_CREDIT",
    "incoming remittance": "REMITTANCE_IN", "analyst verdict": "ANALYST_VERDICT",
}

# ---------------------------------------------------------------- outcome
REASONS = [
    ("ACCOUNT_TAKEOVER", r"account takeover"),
    ("MULE_ACTIVITY", r"mule activity"),
    ("SOCIAL_ENGINEERING_SCAM", r"social engineering scam"),
    ("CARD_TESTING", r"card testing"),
    ("DORMANT_REACTIVATION", r"dormant reactivation"),
    ("NONE", r"no fraud reason"),
]


def _norm(text):
    t = unicodedata.normalize("NFC", text)
    for a in ("“", "”", "„", "«", "»"):
        t = t.replace(a, '"')
    for a in ("’", "‘", "`", "´"):
        t = t.replace(a, "'")
    t = t.replace("\u2014", ", ").replace("\u2013", ", ").replace(" -- ", ", ")
    return re.sub(r"\s+", " ", t).strip()


def extract_outcome(t):
    """t has quotes already replaced by placeholders. Returns (cond_text, outcome, found)."""
    out = {"decision": None, "reason": "NONE", "freeze": False, "stop": False}
    spans = []
    m = re.search(r"\b(approve|hold|decline)\s+it\b", t, re.I) or re.search(r"\b(approve|hold|decline)\b", t, re.I)
    if m:
        out["decision"] = m.group(1).upper() if False else {"approve": "APPROVE", "hold": "HOLD", "decline": "DECLINE"}[m.group(1).lower()]
        spans.append(m.span())
    for code, pat in REASONS:
        mm = re.search(r"(?:\b(?:as|with|for)\s+(?:an?\s+)?)?" + pat, t, re.I)
        if mm:
            out["reason"] = code
            spans.append(mm.span())
            break
    mm = re.search(r"\bfor the analysts\b", t, re.I)
    if mm:
        spans.append(mm.span())
    mm = re.search(r"\band\s+freeze the account|\bfreeze the account", t, re.I)
    if mm:
        out["freeze"] = True
        spans.append(mm.span())
    mm = re.search(r"(?:\band\s+)?(?:don'?t|do not|never)\s+check any further rules|(?:\band\s+)?stop (?:checking|here)", t, re.I)
    if mm:
        out["stop"] = True
        spans.append(mm.span())
    else:
        mm = re.search(r"(?:\band\s+)?keep checking the rest", t, re.I)
        if mm:
            spans.append(mm.span())
    # remove spans
    s = list(t)
    for a, b in spans:
        for i in range(a, b):
            s[i] = "\x00"
    t2 = "".join(s).replace("\x00", " ")
    return t2, out


def clean_sentences(t2):
    parts = re.split(r"(?<=[.!?])\s+", t2)
    keep = []
    for p in parts:
        q = re.sub(r"\b(?:once|when|if) (?:that|it|this) (?:matches|happens|is true|applies)\b", " ", p, flags=re.I)
        q = re.sub(r"\b(?:then|so|also|too|in that case)\b", " ", q, flags=re.I)
        q = re.sub(r"\band\b(?=\s*[,.]?\s*$)", " ", q.strip(), flags=re.I)
        core = re.sub(r"[^A-Za-z0-9\x01]+", "", q)
        if len(core) < 3:
            continue
        keep.append(q.strip())
    return " ".join(keep)


def strip_lead(c):
    c = c.strip(" ,;.")
    for _ in range(4):
        c2 = re.sub(r"^(?:and\s+|,\s*)?(?:if|when|whenever|once|in case|provided that|where|after|should|whether)\b[\s,]*", "", c, flags=re.I)
        c2 = re.sub(r"^(?:and|but)\s+", "", c2, flags=re.I)
        c2 = c2.strip(" ,;.")
        if c2 == c:
            break
        c = c2
    c = re.sub(r"\s*,?\s*(?:and\s*)?$", "", c).strip(" ,;.")
    return c


# ---------------------------------------------------------------- condition parser
GROUP_WORDS = re.compile(r"\b(?:both|either|all of these|any one of these|things|not the case)\b", re.I)
KINDS = r"(?:transfers?|mfs cash-?outs?|card payments?|bill payments?|logins?)"
TOK = re.compile(
    r"(?P<NOTCASE>it is not the case that)"
    r"|(?P<BOTH>\bboth\b(?! of (?:those|these|them)))"
    r"|(?P<EITHER>\beither\b)"
    r"|(?P<ALL>\ball of these(?: \w+)?\b)"
    r"|(?P<ANY>\bany one of these(?: \w+)?\b)"
    r"|(?P<THINGS>\b(?:two|three|four|five|six|seven|eight|nine|ten|\d+) (?:things|conditions|checks)(?: all)?(?: come together| hold| are true| are all true| apply)?)"
    r"|(?P<AND>\band\b)|(?P<OR>\bor\b)|(?P<COMMA>,)|(?P<SEMI>;)|(?P<COLON>:)",
    re.I)


class Ctx:
    def __init__(self):
        self.quotes = []
        self.prot = []

    def protect(self, s):
        self.prot.append(s)
        return P0 + str(len(self.prot) - 1) + P1

    def restore(self, s):
        while P0 in s:
            s = re.sub(P0 + r"(\d+)" + P1, lambda m: self.prot[int(m.group(1))], s)
        return s


ITEM = r"(?:\x01\d+\x01|-?\d+|true|false|null)"
LISTRE = r"(?:%s(?:\s*,\s*(?:and\s+|or\s+)?%s)*)" % (ITEM, ITEM)


def protect_all(cond, ctx):
    # lists after operators
    def plist(m):
        return ctx.protect(m.group(0))
    cond = re.sub(r"(?:is one of|is none of|contains any of these(?:,? ignoring case)?)\s*:?\s*(?:these\s*:?\s*)?" + LISTRE,
                  plist, cond, flags=re.I)
    cond = re.sub(r"(?:is one of|is none of|contains any of)\s+an empty (?:list|group)(?: of (?:values|strings))?(?:,? which is (?:never|always) true)?",
                  plist, cond, flags=re.I)
    cond = re.sub(r"(?:all|any)(?: one)? of an empty [^.;:]*?(?:always|never) true", plist, cond, flags=re.I)
    cond = re.sub(r",?\s*(?:and\s+)?(?:counting|including)\s+(?:this|the current)\s+(?:one|event|transfer|payment|cash-?out)\s*,?",
                  lambda m: ctx.protect(" counting this one "), cond, flags=re.I)
    cond = re.sub(r",?\s*(?:and\s+)?the current (?:event|one) (?:also )?counts\s*,?",
                  lambda m: ctx.protect(" counting this one "), cond, flags=re.I)
    # kinds lists
    cond = re.sub(r"\b" + KINDS + r"(?:\s*(?:,|\bor\b|\band\b)\s*" + KINDS + r")+", plist, cond, flags=re.I)

    def paren(m):
        inner = m.group(1)
        if GROUP_WORDS.search(inner):
            return " " + inner + " "
        return ctx.protect(m.group(0))
    for _ in range(3):
        cond = re.sub(r"\(([^()]*)\)", paren, cond)
    cond = re.sub(r"\bor (?:more|less)\b", plist, cond, flags=re.I)
    cond = re.sub(r"\bmissing or null\b", plist, cond, flags=re.I)
    return cond


def tokenize(cond):
    toks = []
    pos = 0
    for m in TOK.finditer(cond):
        pre = cond[pos:m.start()]
        if pre.strip(" ,;:."):
            toks.append(("TXT", pre.strip(" ,;:.")))
        kind = m.lastgroup
        txt = m.group(0).lower()
        if kind == "THINGS" and re.search(r"\bany\b", cond[max(0, m.start() - 6):m.start()], re.I):
            kind = "ANYTHINGS"
        toks.append((kind, txt))
        pos = m.end()
    pre = cond[pos:]
    if pre.strip(" ,;:."):
        toks.append(("TXT", pre.strip(" ,;:.")))
    return toks


class Parser:
    def __init__(self, toks, leaf_fn):
        self.t = toks
        self.i = 0
        self.leaf = leaf_fn

    def peek(self):
        return self.t[self.i][0] if self.i < len(self.t) else None

    def skip(self, *kinds):
        n = 0
        while self.peek() in kinds:
            self.i += 1
            n += 1
        return n

    def expr(self):
        k = self.peek()
        if k is None:
            return {"all": []}
        if k == "BOTH":
            self.i += 1
            a = self.expr()
            self.skip("COMMA")
            self.skip("AND")
            b = self.expr()
            return {"all": [a, b]}
        if k == "EITHER":
            self.i += 1
            a = self.expr()
            self.skip("COMMA")
            self.skip("OR")
            b = self.expr()
            return {"any": [a, b]}
        if k in ("ALL", "ANY", "THINGS", "ANYTHINGS"):
            self.i += 1
            self.skip("COLON")
            items = self.items()
            return {"any": items} if k in ("ANY", "ANYTHINGS") else {"all": items}
        if k == "NOTCASE":
            self.i += 1
            return {"not": self.expr()}
        if k == "TXT":
            txt = self.t[self.i][1]
            self.i += 1
            return self.leaf(txt)
        # stray separator
        self.i += 1
        return self.expr()

    def items(self):
        items = []
        if self.peek() is None:
            return items
        items.append(self.expr())
        while self.peek() in ("COMMA", "AND", "OR", "SEMI"):
            self.skip("COMMA", "AND", "OR", "SEMI")
            if self.peek() is None:
                break
            items.append(self.expr())
        return items


def parse_condition(cond, ctx):
    cond = re.sub(r"\bon top of (?:both|all) of (?:those|these|them)\b", " and ", cond, flags=re.I)
    cond = protect_all(cond, ctx)
    toks = tokenize(cond)
    if not toks:
        return {"all": []}

    def leaf_fn(txt):
        return parse_leaf(ctx.restore(txt), ctx)
    p = Parser(toks, leaf_fn)
    items = [p.expr()]
    seps = []
    while p.i < len(p.t):
        n0 = p.i
        s = []
        while p.peek() in ("COMMA", "AND", "OR", "SEMI", "COLON"):
            s.append(p.t[p.i][0])
            p.i += 1
        seps.extend(s)
        if p.i < len(p.t):
            items.append(p.expr())
        if p.i == n0:
            break
    if len(items) == 1:
        return items[0]
    if seps and all(x in ("OR", "COMMA") for x in seps) and "OR" in seps:
        return {"any": items}
    return {"all": items}


# ---------------------------------------------------------------- leaf
NUM = r"-?\d+"
VALUE_RE = r"(?:the number\s+(?P<n1>-?\d+)|the string\s+\x01(?P<q1>\d+)\x01|\x01(?P<q2>\d+)\x01|(?P<b>true|false|null)\b|(?P<n2>-?\d+)\b)"


def parse_value_token(s, ctx):
    s = s.strip()
    m = re.fullmatch(r"\x01(\d+)\x01", s)
    if m:
        return ctx.quotes[int(m.group(1))]
    m = re.fullmatch(r"the string\s+\x01(\d+)\x01", s)
    if m:
        return ctx.quotes[int(m.group(1))]
    m = re.fullmatch(r"(?:the number\s+)?(-?\d+)", s)
    if m:
        return int(m.group(1))
    if s == "true":
        return True
    if s == "false":
        return False
    if s == "null":
        return None
    return s


def parse_list_body(s, ctx):
    if re.search(r"empty", s, re.I):
        return []
    items = re.findall(r"\x01\d+\x01|-?\d+|\btrue\b|\bfalse\b|\bnull\b", s)
    return [parse_value_token(i, ctx) for i in items]


def find_window(L):
    m = re.search(r"(\d+)\s*(?:whole )?minutes?\s+(?:before|prior to|preceding|leading up to)", L)
    if m:
        return int(m.group(1)), m.span()
    m = re.search(r"(?:last|past|previous|preceding)\s+(\d+)\s*minutes?", L)
    if m:
        return int(m.group(1)), m.span()
    m = re.search(r"within\s+(?:the\s+)?(?:last\s+)?(\d+)\s*minutes?", L)
    if m:
        return int(m.group(1)), m.span()
    return None, None


def detect_types(L):
    ts = set()
    if re.search(r"outgoing payments?", L):
        ts |= set(OUT4)
    for code, pat in TYPE_WORDS:
        if code in ("SIM_SWAP", "BENEFICIARY_ADD", "SALARY_CREDIT", "REMITTANCE_IN", "ANALYST_VERDICT"):
            if re.search(pat, L):
                ts.add(code)
            continue
        if re.search(pat, L):
            ts.add(code)
    return ts


def resolve_feature(L, W, op_span_removed):
    """Return keyword or None."""
    types = detect_types(L)
    agg = None
    if re.search(r"\b(?:largest|biggest|highest|greatest|maximum)\b", L):
        agg = "max"
    elif re.search(r"\b(?:sum|total|combined)\b", L):
        agg = "sum"
    elif re.search(r"\b(?:different|distinct|separate|unique)\b", L):
        agg = "distinct"
    elif re.search(r"\b(?:latest|last|most recent)\b", L) and re.search(r"memo|method|new device", L):
        agg = "last"
    elif W is None and re.search(r"minutes? ago|whole minutes|minutes (?:have )?(?:passed|elapsed)|\bsince\b|\bago\b", L):
        agg = "mins"
    elif W is not None:
        agg = "count"
    if agg is None:
        return None
    if agg in ("mins", "last") and not types:
        return None
    # filter
    flt = None
    if re.search(r"fail|unsuccessful|did not succeed|didn't succeed|not succeed", L):
        flt = "failed"
    elif re.search(r"successful|succeeded|success", L) and agg in ("mins", "count"):
        flt = "success"
    if op_span_removed.get("big"):
        flt = "big"
    if op_span_removed.get("small"):
        flt = "small"
    if agg == "sum" and re.search(r"never paid|new payee|first.seen|not paid before|payees? (?:that|who|they) (?:are|were) new|new payees", L):
        flt = "newpayee"
    inc = bool(re.search(r"includ|counting this|plus this|also counts|as well|this (?:one|event|transfer|payment|cash-?out) (?:also )?counts|counts? (?:the )?(?:current|this)", L))
    hint = None
    if re.search(r"same device|\bdevice\b", L) and "device change" not in L and "new device" not in L:
        hint = "device"
    elif re.search(r"same payee|payee'?s? account|\bpayee\b|counterparty", L):
        hint = "payee"
    elif re.search(r"same card|\bcard\b", L) and not re.search(r"card payments?", L.replace("same card", "")) :
        hint = "card"
    elif re.search(r"same card", L):
        hint = "card"
    elif re.search(r"same account|this account|the account|account'?s|from the account", L):
        hint = "account"
    elif re.search(r"same customer|this customer|the customer", L):
        hint = "customer"
    field = None
    if agg == "distinct":
        if re.search(r"agents?", L):
            field = "agent_id"
        elif re.search(r"devices", L):
            field = "device_id"
        elif re.search(r"customers|people|users", L):
            field = "customer.id"
        elif re.search(r"accounts|senders|payers", L):
            field = "account_id"
    best, bscore = None, -1
    for name, sp in CATALOG.items():
        if sp["agg"] != agg:
            continue
        if sp["agg"] not in ("mins", "last") and sp["W"] != W:
            continue
        if types and set(sp["types"]) != types:
            # allow text mentioning extra generic words
            continue
        if not types and agg != "count":
            pass
        if sp["flt"] != flt:
            continue
        if field and sp["field"] != field:
            continue
        if agg == "last" and "memo" in L:
            pass
        score = 0
        if hint:
            score += 2 if sp["key"] == hint else -2
        if sp["inc"] == inc:
            score += 1
        if score > bscore:
            best, bscore = name, score
    if best is None and not types:
        # types missing: relax
        for name, sp in CATALOG.items():
            if sp["agg"] == agg and (sp["agg"] in ("mins", "last") or sp["W"] == W) and sp["flt"] == flt:
                if best is None:
                    best = name
    return best


EVENT_FIELDS = [
    (r"average monthly|avg monthly|monthly outgoing", "event.customer.avg_monthly_out"),
    (r"account age|days since the account was opened|account (?:was|has been) open|account is \d+ days|account (?:is|was) opened", "event.customer.account_age_days"),
    (r"last active|days since the customer was last active|inactive", "event.customer.last_active_days"),
    (r"age band|age group", "event.customer.age_band"),
    (r"segment", "event.customer.segment"),
    (r"home (?:geo|city|district|location)|usual (?:city|district|location|place)", "event.customer.home_geo"),
    (r"customer id|customer is", "event.customer.id"),
    (r"merchant'?s? category|merchant category|what the merchant sells|merchant sells", "event.merchant.category"),
    (r"merchant'?s? country|merchant country", "event.merchant.country"),
    (r"merchant", "event.merchant.id"),
    (r"biller|kind of bill|bill category|type of bill", "event.biller_category"),
    (r"entry mode|how the card was used", "event.entry_mode"),
    (r"source country|remittance came from|country the remittance|remittance (?:was )?sent from", "event.source_country"),
    (r"who paid the salary|\bsource\b|salary (?:came|was paid) from|paid the salary", "event.source"),
    (r"reset method|method|how the password was reset|reset by", "event.method"),
    (r"\bagent\b|agent id", "event.agent_id"),
    (r"card id|card used|\bcard\b", "event.card_id"),
    (r"old device", "event.old_device_id"),
    (r"new device", "event.new_device_id"),
    (r"beneficiary'?s? (?:bank)", "event.beneficiary.bank"),
    (r"beneficiary'?s? name|saved payee'?s? name", "event.beneficiary.name"),
    (r"beneficiary|saved payee|saved as a payee", "event.beneficiary.account_id"),
    (r"counterparty bank|payee'?s? bank|bank of the payee|payee bank", "event.counterparty.bank"),
    (r"counterparty name|payee'?s? name|name of the payee|payee name", "event.counterparty.name"),
    (r"first paid|first seen|first_seen", "event.counterparty.first_seen"),
    (r"payee'?s? account|counterparty account|account of the payee|payee account|payee is", "event.counterparty.account_id"),
    (r"\bmemo\b|note the customer wrote|free text", "event.memo"),
    (r"\brail\b|sent (?:by|over|via)", "event.rail"),
    (r"ref seq|earlier event|refers to|verdict is about", "event.ref_seq"),
    (r"verdict", "event.verdict"),
    (r"\bgeo\b|where (?:this|the) event|\bcity\b|\bdistrict\b|\blocation\b|\bplace\b|made from", "event.geo"),
    (r"\bdevice\b", "event.device_id"),
    (r"\bamount\b|\btaka\b|\bworth\b", "event.amount"),
    (r"login (?:succeeded|worked|was successful)|succeeded|successful", "event.success"),
]


def remove_span(s, span):
    return s[:span[0]] + " " + s[span[1]:]


def parse_leaf(text, ctx):
    try:
        return _parse_leaf(text, ctx)
    except Exception:
        return dict(NEVER)


def _parse_leaf(text, ctx):
    L = _norm(text).lower()
    # preserve original-case quoted strings via placeholders already in text (\x01N\x01)
    L = L.strip(" ,;.")
    m = re.search(r"(all|any)(?: one)? of an empty", L)
    if m:
        return {"all": []} if m.group(1) == "all" else {"any": []}

    op = None
    val = None
    flags = {}
    work = L

    # --- big / small filters of aggregates
    W, wspan = find_window(work)
    if W is not None:
        mm = re.search(r"(?:of\s+)?(?:at least\s+10000(?:\s+taka)?|10000(?:\s+taka)?\s+or more)", work)
        if mm and re.search(r"transfers?|cash-?outs?", work):
            flags["big"] = True
            work = remove_span(work, mm.span())
        mm = re.search(r"(?:of\s+)?(?:no more than\s+100(?:\s+taka)?|100(?:\s+taka)?\s+or less)", work)
        if mm and re.search(r"card", work):
            flags["small"] = True
            work = remove_span(work, mm.span())

    # --- operators
    mm = re.search(r"contains any of(?: these)?(?:,? ignoring case)?\s*:?\s*(.*)$", work)
    if mm:
        op = "contains_any"
        val = parse_list_body(mm.group(1), ctx)
        work = work[:mm.start()]
    if op is None:
        mm = re.search(r"is (one|none) of(?: these)?\s*:?\s*(.*)$", work)
        if mm:
            op = "in" if mm.group(1) == "one" else "not_in"
            val = parse_list_body(mm.group(2), ctx)
            work = work[:mm.start()]
    if op is None and re.search(r"\bis (?:missing|absent)\b|\bis null\b|\bmissing or null\b", work):
        op = "is_missing"
        work = re.sub(r"\bis (?:missing|absent)(?: or null)?\b|\bis null\b|\bmissing or null\b", " ", work)
    if op is None:
        mm = re.search(r"(?:is not equal to|is something other than)\s+(.*)$", work)
        if mm:
            op = "neq"
            val = parse_value_token(mm.group(1).strip(" ,."), ctx)
            work = work[:mm.start()]

    # --- enum predicates (set field/value directly)
    forced = None   # (fact, op, value)
    if op is None:
        forced = enum_predicate(work, ctx)
        if forced:
            return {"fact": forced[0], "op": forced[1], "value": forced[2]}

    if op is None:
        # numeric boundaries
        found = None
        mm = re.search(r"\bno more than\s+(-?\d+)", work)
        if mm:
            found = ("lte", int(mm.group(1)), mm.span())
        if not found:
            mm = re.search(r"\bat least\s+(-?\d+)", work)
            if mm:
                found = ("gte", int(mm.group(1)), mm.span())
        if not found:
            mm = re.search(r"(?<!no )\bmore than\s+(-?\d+)", work)
            if mm:
                found = ("gt", int(mm.group(1)), mm.span())
        if not found:
            mm = re.search(r"\bless than\s+(-?\d+)", work)
            if mm:
                found = ("lt", int(mm.group(1)), mm.span())
        if not found:
            for mm in re.finditer(r"(-?\d+)((?:\s+[a-z\-']+){0,3}?)\s+or (more|less)\b", work):
                mid = mm.group(2)
                if re.search(r"before|prior", mid):
                    continue
                found = ("gte" if mm.group(3) == "more" else "lte", int(mm.group(1)), mm.span(), mid)
                break
        if found:
            op, val, sp = found[0], found[1], found[2]
            work = work[:sp[0]] + " " + (found[3] if len(found) > 3 else "") + " " + work[sp[1]:]
    if op is None:
        mm = re.search(r"\b(?:is exactly|is equal to|equals|is|was|are)\s+" + VALUE_RE + r"\s*$", work)
        if mm:
            op = "eq"
            if mm.group("n1") is not None:
                val = int(mm.group("n1"))
            elif mm.group("q1") is not None:
                val = ctx.quotes[int(mm.group("q1"))]
            elif mm.group("q2") is not None:
                val = ctx.quotes[int(mm.group("q2"))]
            elif mm.group("b") is not None:
                val = {"true": True, "false": False, "null": None}[mm.group("b")]
            else:
                val = int(mm.group("n2"))
            work = work[:mm.start()]

    # --- fact resolution
    fact = resolve_fact(work, W, flags, op, val)
    if op is None:
        # boolean predicate
        if fact in ("counterparty.is_new", "txn.geo_is_home", "counterparty.confirmed_fraud", "event.success"):
            neg = bool(re.search(r"\bnot\b|\bnever\b", work)) and fact != "counterparty.is_new"
            if fact == "event.success" and re.search(r"fail|unsuccessful|did not|didn't", work):
                return {"fact": fact, "op": "eq", "value": False}
            return {"fact": fact, "op": "eq", "value": (not neg)}
        return dict(NEVER)
    if fact is None:
        return {"fact": "x.undefined", "op": op, "value": val} if op != "is_missing" else {"fact": "x.undefined", "op": "is_missing", "value": None}
    out = {"fact": fact, "op": op}
    if op != "is_missing":
        out["value"] = val
    return out


def enum_predicate(work, ctx):
    w = work
    # event type: "it is a transfer"
    m = re.search(r"(?:\bit(?:'s| is)|\bthis (?:event )?is|\bthe event is|\bevent type is)\s+(?:an?|the)?\s*(login|device change|sim swap|password reset|beneficiary add|transfer|mfs cash-?out|card payment|bill payment|salary credit|incoming remittance|analyst verdict)\s*$", w)
    if m and not re.search(r"payee|never paid", w):
        return ("event.type", "eq", PLAIN_TYPE[m.group(1).replace("cashout", "cash-out") if False else m.group(1).replace("cash-out", "cash-out")] if m.group(1) in PLAIN_TYPE else PLAIN_TYPE.get(m.group(1).replace("mfs cashout", "mfs cash-out")))
    m = re.search(r"\b(npsb|beftn|rtgs)\b", w)
    if m:
        return ("event.rail", "eq", m.group(1).upper())
    if re.search(r"\binternal\b", w) and re.search(r"transfer|rail|sent", w):
        return ("event.rail", "eq", "INTERNAL")
    m = re.search(r"\b(student|salaried|business|elderly|expat[ -]family|general)\s+customers?|segment (?:is )?(student|salaried|business|elderly|expat[ -]family|general)", w)
    if m:
        seg = (m.group(1) or m.group(2)).replace(" ", "_").replace("-", "_").upper()
        return ("event.customer.segment", "eq", seg)
    m = re.search(r"aged\s+(\d\d)\s*(?:-|to|and)\s*(\d\d)", w)
    if m:
        return ("event.customer.age_band", "eq", "%s-%s" % (m.group(1), m.group(2)))
    if re.search(r"aged\s+60\s*(?:or more|\+)|\b60\+", w):
        return ("event.customer.age_band", "eq", "60+")
    m = re.search(r"\b(18-25|26-35|36-45|46-59)\b", w)
    if m and re.search(r"age|aged", w):
        return ("event.customer.age_band", "eq", m.group(1))
    if re.search(r"card payment|card", w) and re.search(r"\bonline\b", w) and not re.search(r"\bnot\b", w):
        return ("event.entry_mode", "eq", "ONLINE")
    if re.search(r"point of sale|\bpos\b|in person|in-person", w) and re.search(r"card|payment", w):
        return ("event.entry_mode", "eq", "POS")
    m = re.search(r"verdict (?:is|was)\s+(fraud|legit)|(?:fraud|legit) verdict", w)
    if m:
        return ("event.verdict", "eq", (m.group(1) or ("fraud" if "fraud" in w else "legit")).upper())
    return None


def resolve_fact(work, W, flags, op, val):
    L = work
    # built-ins
    if re.search(r"beneficiar", L) and re.search(r"added|add\b|saved", L) and re.search(r"minutes?|since|ago", L) and "transfer" not in L.replace("transfer to", ""):
        return "counterparty.mins_since_beneficiary_add"
    if re.search(r"payee", L) and re.search(r"never paid|new payee|first time|not paid before|not been paid|has not paid|have never paid|hasn't paid|haven't paid|never been paid", L):
        return "counterparty.is_new"
    if re.search(r"payee .*\bnew\b|\bnew\b .*payee", L) and W is None:
        return "counterparty.is_new"
    if re.search(r"first paid|days ago", L) and re.search(r"payee|first", L) and re.search(r"\bdays?\b", L):
        return "counterparty.first_seen_days"
    if re.search(r"confirm", L) and re.search(r"fraud", L):
        return "counterparty.confirmed_fraud"
    if re.search(r"percent|per cent|%", L) or (re.search(r"monthly average|average monthly", L) and re.search(r"x 100|share|portion|times|percent", L)):
        return "txn.amount_pct_of_monthly_avg"
    if re.search(r"\bbalance\b|could still spend|still spend|available (?:to spend|funds)", L):
        return "account.balance"
    if re.search(r"\bhour\b|o'clock|clock", L) and not re.search(r"minutes", L):
        return "txn.hour"
    if re.search(r"\bhome\b", L) and re.search(r"geo|city|district|location|usual|made|place", L) and not re.search(r"home_geo", L):
        if W is None:
            return "txn.geo_is_home"
    if re.search(r"last active|was last active|inactive for", L):
        return "event.customer.last_active_days"
    if re.search(r"account age|account (?:is|was|has been) (?:open|opened)|days since the account was opened|account is .*days old", L):
        return "event.customer.account_age_days"
    if re.search(r"average monthly|avg monthly", L):
        return "event.customer.avg_monthly_out"
    # features
    f = resolve_feature(L, W, flags)
    if f:
        return f
    if W is not None or re.search(r"minutes? ago|whole minutes|\bsince\b", L):
        # recognised as a feature shape but not in the table -> undefined
        return None
    for pat, path in EVENT_FIELDS:
        if re.search(pat, L):
            return path
    return None


# ---------------------------------------------------------------- rules
def compile_rule(rule):
    text = _norm(rule["text"])
    ctx = Ctx()

    def q(m):
        ctx.quotes.append(m.group(1))
        return Q + str(len(ctx.quotes) - 1) + Q
    t = re.sub(r'"([^"]*)"', q, text)
    t2, out = extract_outcome(t)
    cond_text = strip_lead(clean_sentences(t2))
    if out["decision"] is None:
        when = dict(NEVER)
        out["decision"] = "APPROVE"
    elif not cond_text:
        when = {"all": []}
    else:
        when = parse_condition(cond_text, ctx)
    then = {"decision": out["decision"], "reason": out["reason"]}
    if out["decision"] == "DECLINE":
        then["freeze"] = out["freeze"]
    return {"id": rule["id"], "priority": rule["priority"], "enabled": rule["enabled"],
            "when": when, "then": then, "stop": out["stop"]}


def compile_ruleset(rs):
    out = []
    for r in rs["rules"]:
        try:
            out.append(compile_rule(r))
        except Exception:
            out.append({"id": r["id"], "priority": r["priority"], "enabled": r["enabled"],
                        "when": dict(NEVER), "then": {"decision": "APPROVE", "reason": "NONE"},
                        "stop": False})
    return out
