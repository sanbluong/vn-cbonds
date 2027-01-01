"""The market dashboard (Vietnam private corporate bonds, HNX): data object and page (pure; the step is
src/steps/build_dashboard.py, the page template and Chart.js are in src/report/).

Reads the tables built from HNX only:
  private_bond_month.parquet   bond x month stock and flows        private_bond_master.csv   issue rate, tenor, issuer, group
  payment_ledger.csv           dates of every credit event (via the step: src/transform/ledger.credit_event_dates)
  news_classified      late-payment notices: titles (principal, coupon or both; via the step)

Everything is by calendar quarter (Q1 2021 .. the as-of quarter): stocks at the quarter end, flows summed over
the quarter. The page picks a period (quarter or year) and shows that period; deltas are qoq, ytd, yoy.

Decisions applied (2026-12-13 and 2026-12-17):
  - time series start 2021-01 (bond list lacks bonds matured before 2020, buyback table starts 01/2021)
  - three kinds of credit event: extension, late payment, payment-method change (payment in kind or a
    rescheduled payment plan); a partial early repayment is not an event. A bond counts from its first
    event until it is repaid (the "Credit record" filter)
  - state of a bond at a month end (decided 2026-12-21), the worst of: late payment (in a late spell of
    ledger.late_spells: a principal late at maturity until a payment notice, a coupon until the next payment with no
    late notice; or bond_month overdue_unpaid, still owed after the maturity in the HNX buyback table), payment-
    method change (from its first notice), extension (bond_month extended, or from its first extension).
    "Under credit events" and an issuer's status use it; an issuer's status is the worst among its bonds. A bond HNX
    ends at its maturity while its principal is late stays under events at its last outstanding (cube column lx,
    not in the outstanding): the value of a late payment is the principal outstanding when it occurred
  - headline card: 12-month rate of new late payments, the same number as the chart (event_rate_12m['late'], decided 2026-12-22)
  - credit events are counted by value (outstanding when the event hits): the overdue amounts are only in the notices
  - issue rates HNX lists above 25 (5 VietBank codes: 520..800) are read as /100; 0 or blank stays out
  - every HNX sector is shown (no "Other" lumping); tables by issuer, with its group as a column
  - VND only; foreign-currency bonds are reported beside the totals, not converted
"""
import bisect
import json
from html import escape

import numpy as np
import pandas as pd

from src.text import norm_code

START = "2021-01"
# HNX "Lĩnh vực khác" and a blank / unknown sector are one group, shown last (decided 2026-12-18)
SECT = {"Tổ chức tín dụng": 0, "Bất động sản": 1, "Sản xuất": 2, "Thương mại, dịch vụ": 3, "Xây dựng": 4,
        "Kinh doanh chứng khoán": 5, "Năng lượng": 6}      # anything else ("Lĩnh vực khác", "Không rõ"): 7
SECTORS = ["Banks", "Real estate", "Manufacturing", "Trade & services", "Construction", "Securities", "Energy",
           "Other activities"]
RATE = {"Cố định": 0, "Kết hợp": 1, "Thả nổi": 2}
RATES = ["Fixed", "Mixed", "Floating", "Not stated"]
TENORS = ["Up to 3y", "3-5y", "5-10y", "Over 10y"]                       # original tenor of new issues
REMAINING = {"overdue": 0, "<1y": 0, "1-3y": 1, "3-5y": 2, ">5y": 3}
REMAINING_LABELS = ["Under 1y", "1-3y", "3-5y", "Over 5y"]
STATUS = ["Performing", "Extended", "Late payment", "Payment-method change"]
KIND = {"ext": 1, "late": 2, "pay": 3}
SEVERITY = {1: 1, 3: 2, 2: 3}        # state codes ranked: extension < payment-method change < late payment
B = 1e9   # values in bn VND
# who built the page, shown in its footer
AUTHOR = {"name": "San Luong", "link": "https://github.com/sanbluong"}
AUTHOR_TAG = "<!-- author -->"
CDN_TAG = '<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.js"></script>'


def qidx(month):
    """'YYYY-MM' -> quarter index from Q1 2021 (0)."""
    return (int(month[:4]) - 2021) * 4 + (int(month[5:7]) - 1) // 3


def tenor_bucket(years):
    return 0 if years <= 3 else 1 if years <= 5 else 2 if years <= 10 else 3


def late_what(title):
    """Late-payment notice title -> 'both', 'coupon', 'principal' or '' (what the title says is late;
    the name of the form 'thanh toán gốc lãi khác (Mẫu 3.2 C,D)' says nothing)."""
    t = str(title).lower()
    if "(mẫu" in t:
        return ""
    g, i = "gốc" in t, "lãi" in t
    return "both" if g and i else "coupon" if i else "principal" if g else ""


def _by_code(df, *cols):
    """{code: one list per column}, in the row order of df (much faster than one small frame per bond)."""
    out = {}
    for code, *vals in zip(df["code"], *(df[c].tolist() for c in cols)):
        lists = out.setdefault(code, tuple([] for _ in cols))
        for x, v in zip(lists, vals):
            x.append(v)
    return out


def _r(x, d=2):
    return round(float(x) / B, d)


def last_owed(bm):
    """{code: (months, values)}: closing value of every month a bond was outstanding, the last one less what was bought
    back after it (VISSAINB-BOND2017: 264 bn at 2023-07-31, 64 bn bought back 15/08, 200 bn left at the maturity
    18/08). bm = bond_month with code."""
    live = bm[bm["closing_value"].gt(0)].sort_values("month")
    out = _by_code(live, "month", "closing_value")
    last = bm["code"].map(live.groupby("code")["month"].last()).astype(object).fillna("9999").astype(str)
    for c, v in bm[bm["month"].gt(last)].groupby("code")["bought_value"].sum().items():
        if v > 0:
            out[c][1][-1] = max(out[c][1][-1] - v, 0)
    return out


def latest(series, code, month):
    """Last value of {code: (months, values)} at or before `month`; 0 when there is none."""
    ms, vs = series.get(code, ([], []))
    j = bisect.bisect_right(ms, month) - 1
    return vs[j] if j >= 0 else 0


def prepare_bonds(m):
    """bond_master with the columns the page works on (code, rate, margin, tenor, s = sector, i = issuer number)
    -> (table, issuer names by number, {issuer number: sector of most of its issued value})."""
    m = m.copy()
    from src.transform.bond_master import contract_maturity
    m["contract_maturity"] = contract_maturity(m)
    m["code"] = m["bond_code"].map(norm_code)
    for c in ("issued_value", "outstanding_value", "face_value"):
        m[c] = m[c].astype("int64")
    r = pd.to_numeric(m["initial_issued_rate"], errors="coerce")
    m["rate"] = r.where((r > 0) & (r <= 25))
    m["margin"] = pd.to_numeric(m["rate_margin"], errors="coerce") if "rate_margin" in m else float("nan")
    m["tenor"] = pd.to_numeric(m["tenor_original"], errors="coerce")
    m["s"] = m["sector"].map(SECT).fillna(7).astype(int)

    names = sorted(m["issuer"].unique())
    ii = {n: i for i, n in enumerate(names)}
    m["i"] = m["issuer"].map(ii)
    isec = m.groupby(["i", "s"])["issued_value"].sum().reset_index().sort_values("issued_value") \
        .drop_duplicates("i", keep="last").set_index("i")["s"]
    return m, names, isec


def in_spell(df, sp, am, private_asof, kinds=("principal", "coupon")):
    """df (code, month) -> bool per row: a late spell (sp) of those kinds covers the month end (HNX date in the
    as-of month)."""
    me = (pd.to_datetime(df["month"] + "-01") + pd.offsets.MonthEnd(0)).where(df["month"].ne(am), pd.Timestamp(private_asof))
    x = df.assign(me=me.values, _r=range(len(df)))[["code", "me", "_r"]].merge(sp[sp["kind"].isin(kinds)], on="code")
    hit = set(x.loc[x["start"].le(x["me"]) & (x["end"].isna() | x["end"].gt(x["me"])), "_r"])
    return pd.Series([r in hit for r in range(len(df))], index=df.index)


def prepare_months(bm, info, events, sp, no_events, am, private_asof):
    """bond_month in VND with the columns the page works on (s, i, r = rate type, e = ever had an event, st = state at the
    month end) -> (table, credit events per bond: code, kind, month, k)."""
    # extended / overdue status in bond_month counts too
    bm = bm[bm["currency"].eq("VND")].copy()
    codes = {c: norm_code(c) for c in bm["bond_code"].unique()}
    bm["code"] = bm["bond_code"].map(codes)
    bm["s"] = bm["bond_code"].map(info["s"])
    bm["i"] = bm["bond_code"].map(info["i"])
    bm["x"] = bm["bond_code"].isin(no_events).astype(int)
    bm["r"] = bm["rate_type"].map(RATE).fillna(3).astype(int)
    ev = events[["code", "kind", "date"]].copy()
    ev["month"] = ev["date"].str[:7]
    st = bm[bm["status"].isin(["extended", "overdue_unpaid"])]
    st = st.assign(kind=st["status"].map({"extended": "ext", "overdue_unpaid": "late"})) \
        .groupby(["code", "kind"])["month"].min().reset_index()
    ev = pd.concat([ev[["code", "kind", "month"]], st], ignore_index=True)
    ev = ev[ev["month"].le(am) & ev["code"].isin(set(bm["code"]))].drop_duplicates()
    ev["k"] = ev["kind"].map(KIND)
    ever = set(ev["code"])
    bm["e"] = bm["code"].isin(ever).astype(int)

    # state of each build-bond-month end (0 = performing): the worst of late (a late spell, or still owed after the
    # maturity) > payment-method change (from its first notice) > extension (extended terms, or from its first)
    bm["t"] = pd.to_datetime(bm["month"] + "-01")
    ev["t"] = pd.to_datetime(ev["month"] + "-01").astype(bm["t"].dtype)   # same unit also when ev is empty
    since = ev.groupby(["code", "kind"])["t"].min()
    def from_first(kind):
        d = since.xs(kind, level="kind").to_dict() if kind in since.index.get_level_values("kind") else {}
        first = pd.to_datetime(bm["code"].map(d)).astype(bm["t"].dtype)
        return first.notna() & bm["t"].ge(first)
    bm["st"] = np.select([bm["status"].eq("overdue_unpaid") | in_spell(bm, sp, am, private_asof), from_first("pay"),
                          bm["status"].eq("extended") | from_first("ext")],
                         [KIND["late"], KIND["pay"], KIND["ext"]], 0)
    bm.loc[bm["closing_value"].eq(0) & bm["opening_value"].eq(0), "st"] = 0
    bm = bm.sort_values("t")
    return bm, ev


def late_after_end(qe, bm, sp, owed, am, private_asof):
    """Principal late at maturity, bond ended by HNX: under events at its last outstanding (lx) until a notice that it
    was paid in full. One row per bond and quarter."""
    qm = qe[["q", "month"]].drop_duplicates()
    pc = sorted(set(sp.loc[sp["kind"].eq("principal"), "code"]) & set(bm["code"]))
    xs = qm.merge(pd.DataFrame({"code": pc}), how="cross")
    xs = xs.merge(qe[["code", "q", "closing_value"]], on=["code", "q"], how="left")
    xs = xs[xs["closing_value"].fillna(0).eq(0)].drop(columns="closing_value")
    xs = xs[in_spell(xs, sp, am, private_asof, ("principal",)).values] if len(xs) else xs
    lastv = last_owed(bm[bm["code"].isin(pc)])
    xs = xs.assign(lx=[owed[c] if c in owed else latest(lastv, c, mo) for c, mo in zip(xs["code"], xs["month"])])
    one = bm.drop_duplicates("code").set_index("code")
    xs = xs[xs["lx"].gt(0)].assign(s=lambda d: d["code"].map(one["s"]), i=lambda d: d["code"].map(one["i"]),
                                   e=lambda d: d["code"].map(one["e"]))
    return xs


def new_issues(bm, v, no_events, am):
    """New issues by tranche -> (tranches, sums by quarter / sector / record / tenor, sums by quarter / issuer / record)."""
    agg = dict(v=("issued_value", "sum"), rw=("rw", "sum"), rv=("rv", "sum"), tw=("tw", "sum"), tv=("tv", "sum"),
               nb=("bond_code", "size"), nt=("bond_code", "size"))
    # by tranche: a bond issued in several months counts each tranche in its month (bond_month issued_value,
    # summing to the bond's issued value), at the bond's rate and tenor; the bond is counted once, at its first
    # tranche (decided 2026-12-19)
    tr = bm[bm["issued_value"].gt(0) & bm["month"].ge(START) & bm["month"].le(am)][["bond_code", "month", "issued_value"]]
    tr = tr.merge(v.drop(columns="issued_value"), on="bond_code").sort_values(["bond_code", "month"])
    tr["q"] = tr["month"].map(qidx)
    tr["rw"] = (tr["rate"] * tr["issued_value"]).fillna(0)
    tr["rv"] = tr["issued_value"].where(tr["rate"].notna(), 0)
    tr["tw"] = (tr["tenor"] * tr["issued_value"]).fillna(0)
    tr["tv"] = tr["issued_value"].where(tr["tenor"].notna(), 0)
    tr["one"] = (~tr["bond_code"].duplicated()).astype(int)
    tr["onex"] = tr["one"] * tr["bond_code"].isin(no_events)
    agg["nb"] = ("one", "sum")             # new bonds (first tranche in the quarter); nt = tranches
    iss = tr.groupby(["q", "s", "e", "tb"]).agg(**agg, nx=("onex", "sum")).reset_index()
    by_issuer = tr.groupby(["q", "i", "e"]).agg(**agg).reset_index()
    return tr, iss, by_issuer


def issue_cohorts(bm, v, info, am):
    """What became of each year's issues, by value (as of the as-of date)."""
    fate = bm.groupby("bond_code").agg(iss=("issued_value", "sum"), mat=("matured_value", "sum"),
                                       buy=("bought_value", "sum"))
    fate["out"] = bm[bm["month"].eq(am)].set_index("bond_code")["closing_value"].reindex(fate.index).fillna(0)
    c = v[["bond_code", "s", "e", "issue_date"]].join(fate, on="bond_code")
    c["y"] = c["issue_date"].str[:4].astype(int)
    c = c.fillna(0)
    c["iss"] = c["iss"].where(c["iss"].gt(0), c["bond_code"].map(info["issued_value"]))
    c["gap"] = c["iss"] - c["mat"] - c["buy"] - c["out"]
    return c.groupby(["y", "s", "e"]).agg(iss=("iss", "sum"), mat=("mat", "sum"), buy=("buy", "sum"),
                                          out=("out", "sum"), gap=("gap", "sum")).reset_index()


def event_bonds(ev, events, late_titles, bm, qe, tr, info):
    """One entry per bond with a credit event: first month of each kind, value then, trailing-rate quarters."""
    key = bm.set_index(["code", "month"])[["closing_value", "opening_value"]]
    kv = key["closing_value"].where(key["closing_value"].gt(0), key["opening_value"]).to_dict()
    # an event after the bond left the HNX list (BCLCH2124001: matured 2026-03-31 in HNX, principal late notice
    # 2026-08-21): its value is the last outstanding, the value the event is on (decided 2026-12-21)
    pos = bm[bm["closing_value"].gt(0)].sort_values("month")
    last_pos = _by_code(pos, "month", "closing_value")

    def value_at(code, mo):
        return kv.get((code, mo), 0) or latest(last_pos, code, mo)

    lt = late_titles.copy()
    lt["d"] = lt["posted"].astype(str).str[:10]
    lt["w"] = lt["title_clean"].map(late_what)
    late_w = lt[lt["w"].ne("")].groupby(["code", "d"])["w"].first().to_dict()
    mcol = "replaced_maturity" if "replaced_maturity" in events else "date"
    old_mat = events[events["source"].eq("extended")].groupby("code")[mcol].min().to_dict() \
        if "source" in events else {}
    first_late = events[events["kind"].eq("late")].groupby("code")["date"].min().to_dict()
    first_src = {}
    if "notice_id" in events:
        for t in events.sort_values("date").itertuples(index=False):
            if (t.code, t.kind) not in first_src:
                first_src[(t.code, t.kind)] = (str(t.date)[:10], t.notice_date if t.notice_id else "")
    bcode = bm.drop_duplicates("code").set_index("code")
    # for the 12-month event rates (bonds at risk): quarter ends at which the bond is outstanding (-1 = the opening
    # stock of Jan 2021), and the quarter of its first tranche when that is a new issue counted in "iss" (nb)
    live_q = {c: sorted(set(x)) for c, (x,) in _by_code(qe[qe["closing_value"].gt(0)], "q").items()}
    open_live = set(bm.loc[bm["month"].eq(START) & bm["opening_value"].gt(0), "code"])
    first_tr = tr.drop_duplicates("bond_code").set_index("bond_code")["q"].to_dict()
    ev_bonds = []
    for code, g in ev.groupby("code"):
        b = bcode.loc[code]
        row = {"c": b["bond_code"], "i": int(b["i"]), "s": int(b["s"]), "q": {}, "f": {},
               "lq": ([-1] if code in open_live else []) + live_q.get(code, [])}
        if b["bond_code"] in first_tr:
            row["iq"] = int(first_tr[b["bond_code"]])
        for kind, gk in g.groupby("kind"):
            mo = gk["month"].min()
            row["q"][kind] = sorted({qidx(x) for x in gk["month"] if x >= START})
            row["f"][kind] = [mo, _r(value_at(code, mo))]
            # d = day of the first event of that kind (none when only the bond_month status shows it: the page then has
            # its month); n = posted date of its notice, when there is one (the notice id is in payment_ledger.csv)
            day, posted = first_src.get((code, kind), ("", ""))
            if day[:7] == mo:
                row.setdefault("d", {})[kind] = day
                if posted:
                    row.setdefault("n", {})[kind] = posted
        if code in first_late:
            row.setdefault("d", {})["late"] = first_late[code]
            row["w"] = late_w.get((code, first_late[code]), "")
        if "ext" in row["f"]:   # maturity before and after: the replaced maturity (ledger) and today's maturity
            mi = info.loc[b["bond_code"]]
            row["mo"] = old_mat.get(code, "")
            row["mn"] = mi["new_maturity_date"] or mi["maturity_date"]
        ev_bonds.append(row)
    return ev_bonds


def issuer_rows(qe, xs, v, m, names, isec, nq):
    """Quarterly series of every issuer with stock, new issues or a late principal -> (issuer numbers, entries)."""
    act = sorted(set(qe.loc[qe["closing_value"].gt(0), "i"]) | set(v["i"]) | set(xs["i"]))
    gname = m.drop_duplicates("i").set_index("i")["group_name"]
    stock_i = qe.groupby(["i", "q", "e"])["closing_value"].sum().to_dict()
    evb_i = qe[qe["st"].gt(0)].groupby(["i", "q"])["closing_value"].sum() \
        .add(xs.groupby(["i", "q"])["lx"].sum(), fill_value=0).to_dict()
    n_i = qe.groupby(["i", "q"])["n"].sum().to_dict()
    # issuer status at a quarter: the worst state among its live bonds (late > payment-method change > extension)
    qe2 = pd.concat([qe.loc[qe["st"].gt(0) & qe["closing_value"].gt(0), ["i", "q", "st"]],
                     xs[["i", "q"]].assign(st=KIND["late"])])
    st_i = qe2.assign(r=qe2["st"].map(SEVERITY)).sort_values("r").groupby(["i", "q"])["st"].last().to_dict()
    lastb = m[m["currency"].eq("VND") & (m["rate"].notna() | m["margin"].notna())].sort_values(["issue_date", "bond_code"])
    lastb = {i: list(zip(g["issue_date"], g["rate"], g["margin"])) for i, g in lastb.groupby("i")}
    issuers = []
    for i in act:
        o0, o1, eb, nn, ss, lc, lm = ([0.0] * nq, [0.0] * nq, [0.0] * nq, [0] * nq, [0] * nq, [None] * nq, [None] * nq)
        for q in range(nq):
            o0[q] = _r(stock_i.get((i, q, 0), 0), 1)
            o1[q] = _r(stock_i.get((i, q, 1), 0), 1)
            eb[q] = _r(evb_i.get((i, q), 0), 1)
            nn[q] = int(n_i.get((i, q), 0))
            ss[q] = int(st_i.get((i, q), 0))
        for d, rate, mg in lastb.get(i, ()):
            q0 = max(qidx(d[:7]), 0) if d[:7] >= START else 0
            for q in range(q0, nq):      # latest bond floating with no initial coupon: lc blank, lm = its margin
                lc[q] = None if pd.isna(rate) else round(float(rate), 2)
                lm[q] = round(float(mg), 2) if pd.isna(rate) else None
        row = {"n": names[i], "g": gname.get(i, ""), "s": int(isec[i]), "o0": o0, "o1": o1, "ev": eb,
               "nb": nn, "st": ss, "lc": lc}
        if any(x is not None for x in lm):
            row["lm"] = lm
        issuers.append(row)
    return act, issuers


def build(m, bm, events, late_titles, asof, spells=None, no_events=(), owed=None, private_asof=None):
    """bond_master (as text), bond_month (parquet), credit-event dates (code, kind, date: from the ledger),
    late-payment notices (code, posted, title_clean), as-of date 'YYYY-MM-DD', late-payment spells (code, kind,
    start, end: src/transform/ledger.late_spells) -> the JSON object of the page.
    owed = {code: VND} still owed on a principal past its maturity, checked by hand (data/manual/late_status.csv).
    no_events = bond codes with no credit-event data (public bonds): counted apart in the cube (nx, ox), the opening
    stock (nx) and the new issues (nx), and left out of every credit-event ratio.
    m may carry rate_margin (public floating bonds: the margin over the reference rate, no initial coupon).
    private_asof = date of the HNX data when asof is the later VSDC date (whole market, same month): what is read at a
    day (late spells, new issues) is read at it for the private bonds, so that they count as in the private view."""
    am = asof[:7]
    private_asof = private_asof or asof
    assert private_asof[:7] == am, "one page view covers one as-of month"
    last_q = qidx(am)
    quarters = [f"Q{q % 4 + 1} {2021 + q // 4}" for q in range(last_q + 1)]
    m, names, isec = prepare_bonds(m)
    info = m.set_index("bond_code")

    no_events = set(no_events)
    sp = spells if spells is not None and len(spells) else pd.DataFrame(columns=["code", "kind", "start", "end"])
    sp = sp.assign(start=pd.to_datetime(sp["start"]), end=pd.to_datetime(sp["end"]))
    bm, ev = prepare_months(bm, info, events, sp, no_events, am, private_asof)
    ever = set(ev["code"])

    h = bm[bm["month"].ge(START)].copy()
    h["q"] = h["month"].map(qidx)
    qe = h[h["month"].str[5:7].isin(["03", "06", "09", "12"]) | h["month"].eq(am)].copy()
    qe = qe[qe["q"].le(last_q) & qe.groupby("q")["month"].transform("max").eq(qe["month"])]

    # ---------- main cube: quarter x sector x credit record
    qe["n"] = qe["closing_value"].gt(0).astype(int)
    for k, j in KIND.items():
        qe[k] = qe["closing_value"].where(qe["st"].eq(j), 0)
    qe["nx"], qe["ox"] = qe["n"] * qe["x"], qe["closing_value"] * qe["x"]
    stock = qe.groupby(["q", "s", "e"]).agg(out=("closing_value", "sum"), ext=("ext", "sum"), late=("late", "sum"),
                                            pay=("pay", "sum"), n=("n", "sum"), nx=("nx", "sum"), ox=("ox", "sum"))
    xs = late_after_end(qe, bm, sp, owed or {}, am, private_asof)
    stock = stock.join(xs.groupby(["q", "s", "e"])["lx"].sum(), how="outer").fillna(0)
    flows = h.groupby(["q", "s", "e"]).agg(iss=("issued_value", "sum"), buy=("bought_value", "sum"),
                                           mat=("matured_value", "sum"), gap=("break_value", "sum"))
    cube = stock.join(flows, how="outer").fillna(0).reset_index()
    first = bm[bm["month"].eq(START)].assign(n=lambda d: d["opening_value"].gt(0).astype(int), nx=lambda d: d["n"] * d["x"]) \
        .groupby(["s", "e"]).agg(opening_value=("opening_value", "sum"), n=("n", "sum"), nx=("nx", "sum")).reset_index()

    # composition of the stock: rate type and remaining tenor (status is in the cube)
    qe["rt"] = qe["remaining_tenor"].map(REMAINING).fillna(0).astype(int)
    comp = pd.concat([qe.groupby(["q", "s", "e", "r"])["closing_value"].sum().reset_index()
                      .rename(columns={"r": "c"}).assign(d=0),
                      qe.groupby(["q", "s", "e", "rt"])["closing_value"].sum().reset_index()
                      .rename(columns={"rt": "c"}).assign(d=1)])
    comp = comp[comp["closing_value"].gt(0)]

    # ---------- new issues (bond list): rate and original tenor, weighted by issued value
    seen_until = np.where(m["bond_code"].isin(no_events), asof, private_asof)
    v = m[m["currency"].eq("VND") & m["issue_date"].ge(START) & m["issue_date"].le(seen_until)].copy()
    v["e"] = v["code"].isin(ever).astype(int)
    v["tb"] = v["tenor"].fillna(0).map(tenor_bucket)
    tr, iss, by_issuer = new_issues(bm, v, no_events, am)

    # ---------- issue cohorts: what became of each year's issues, by value (as of the as-of date)
    cohorts = issue_cohorts(bm, v, info, am)

    # ---------- maturities still ahead: today's stock at its maturity date, by status and issuer
    live = bm[bm["month"].eq(am) & bm["closing_value"].gt(0)].copy()
    live["mm"] = live["bond_code"].map(info["contract_maturity"]).str[:7]
    live.loc[live["mm"].isna() | (live["mm"] <= am), "mm"] = am   # due on the as-of date
    fut = live.groupby(["mm", "s", "e", "st", "i"])["closing_value"].sum().reset_index()

    # ---------- every bond with a credit event: first month of each kind, value then, trailing-rate quarters
    ev_bonds = event_bonds(ev, events, late_titles, bm, qe, tr, info)

    # ---------- issuers: quarterly series (stock by credit record, under events, live bonds, status, coupon)
    act, issuers = issuer_rows(qe, xs, v, m, names, isec, last_q + 1)
    pos = {i: k for k, i in enumerate(act)}
    by_issuer["i"] = by_issuer["i"].map(pos)
    fut["i"] = fut["i"].map(pos).fillna(-1).astype(int)
    for row in ev_bonds:
        row["i"] = pos.get(row["i"], -1)

    # a bond with no credit-event data reads "Performing" too; the page's notes say so (decided 2026-12-28)
    codes = set(bm["bond_code"])
    has_event_data = not (no_events and codes <= no_events)

    fx = m[m["outstanding_value"].gt(0) & m["currency"].ne("VND")].groupby("currency")["outstanding_value"].agg(["sum", "count"])
    out = {
        "asof": asof, "last_month": am, "n_bonds": len(m), "quarters": quarters, "sectors": SECTORS, "rates": RATES,
        "tenors": TENORS, "remaining": REMAINING_LABELS,
        "status": STATUS, "credit_event_data_available": has_event_data,
        "cube_cols": ["q", "s", "e", "out", "ext", "late", "pay", "n", "iss", "buy", "mat", "gap", "lx",
                      "nx", "ox"],
        "cube": [[int(t.q), int(t.s), int(t.e), _r(t.out), _r(t.ext), _r(t.late), _r(t.pay), int(t.n), _r(t.iss),
                  _r(t.buy), _r(t.mat), _r(t.gap), _r(t.lx), int(t.nx), _r(t.ox)] for t in cube.itertuples(index=False)],
        "open_cols": ["s", "e", "v", "n", "nx"],
        "open": [[int(t.s), int(t.e), _r(t.opening_value), int(t.n), int(t.nx)] for t in first.itertuples(index=False)],
        "comp_cols": ["q", "s", "e", "dim", "class", "v"],
        "comp": [[int(t.q), int(t.s), int(t.e), int(t.d), int(t.c), _r(t.closing_value)]
                 for t in comp.itertuples(index=False)],
        "iss_cols": ["q", "s", "e", "tenor", "v", "rw", "rv", "tw", "tv", "nb", "nt", "nx"],
        "iss": [[int(t.q), int(t.s), int(t.e), int(t.tb), _r(t.v), _r(t.rw, 3), _r(t.rv), _r(t.tw, 3), _r(t.tv),
                 int(t.nb), int(t.nt), int(t.nx)] for t in iss.itertuples(index=False)],
        "iss_by_cols": ["q", "issuer", "e", "v", "rw", "rv", "tw", "tv", "nb"],
        "iss_by": [[int(t.q), int(t.i), int(t.e), _r(t.v), _r(t.rw, 3), _r(t.rv), _r(t.tw, 3), _r(t.tv), int(t.nb)]
                   for t in by_issuer.itertuples(index=False)],
        "cohort_cols": ["year", "s", "e", "iss", "mat", "buy", "out", "gap"],
        "cohorts": [[int(t.y), int(t.s), int(t.e), _r(t.iss), _r(t.mat), _r(t.buy), _r(t.out), _r(t.gap)]
                    for t in cohorts.itertuples(index=False)],
        "fut_cols": ["month", "s", "e", "status", "issuer", "v"],
        "fut": [[t.mm, int(t.s), int(t.e), int(t.st), int(t.i), _r(t.closing_value)] for t in fut.itertuples(index=False)],
        "events": ev_bonds,
        "issuers": issuers,
        "fx": [{"ccy": c, "bn": round(float(s) / 1e9, 2), "n": int(n)} for c, (s, n) in fx.iterrows()],
        "notes": {"rate_excluded_since_2021": int(v["rate"].isna().sum()),
                  "issuers_listed": len(issuers)},
    }
    out["kpi_check"] = kpis(out)      # the page computes these again and warns if they differ (page self-check)
    return out


def check(out, m, bm):
    """Cross-check of the page against the final tables -> list of errors (empty = fine): VND outstanding and
    number of live bonds in the as-of month (bond_month) vs bond_master, and the page's last quarter."""
    errors = []
    mo = out["asof"][:7]
    live = bm[bm["currency"].eq("VND") & bm["month"].eq(mo)]
    v = m[m["currency"].eq("VND")]["outstanding_value"].astype("int64")
    if int(live["closing_value"].sum()) != int(v.sum()):
        errors.append(f"outstanding {mo}: bond_month {int(live['closing_value'].sum())} != bond_master {int(v.sum())}")
    if int(live["closing_value"].gt(0).sum()) != int(v.gt(0).sum()):
        errors.append(f"live bonds {mo}: bond_month {int(live['closing_value'].gt(0).sum())} != bond_master {int(v.gt(0).sum())}")
    k = summary(out)
    if abs(k["outstanding_bn"] - float(v.sum()) / B) > 1:
        errors.append(f"page outstanding {k['outstanding_bn']} bn != bond_master {float(v.sum()) / B:.1f} bn")
    return errors


def event_errors(events, spells, codes, out, whole=None):
    """Credit-event rules that must agree with each other -> list of errors (empty = fine): every bond of codes with a
    late spell (its state) has a late-payment event (the rate); the whole market (whole; public bonds have no event
    data) has the same value under events as the private part (out)."""
    late = set(events.loc[events["kind"].eq("late"), "code"])
    miss = sorted((set(spells["code"]) & set(codes)) - late)
    errors = [f"late state without a late-payment event: {', '.join(miss[:10])}"] if miss else []
    if whole is not None:
        a, b = summary(out)["outstanding_credit_event_bn"], summary(whole)["outstanding_credit_event_bn"]
        if abs(a - b) > 1:
            errors.append(f"under credit events: whole market {b} bn != private placements {a} bn")
    return errors


def summary(out):
    """Headline numbers of the page (for the self-test)."""
    last = len(out["quarters"]) - 1
    cols = out["cube_cols"]
    rows = [dict(zip(cols, r)) for r in out["cube"] if r[0] == last]
    ev = {}
    for b in out["events"]:
        first = min(f[0] for f in b["f"].values())
        if first >= START:
            ev[first[:4]] = ev.get(first[:4], 0) + 1
    return {"asof": out["asof"], "last_month": out["last_month"],
            "outstanding_bn": round(sum(r["out"] for r in rows), 1),
            "outstanding_credit_event_bn": round(sum(r["ext"] + r["late"] + r["pay"] + r["lx"] for r in rows), 1),
            "past_due_off_list_bn": round(sum(r["lx"] for r in rows), 1),
            "bonds_outstanding": int(sum(r["n"] for r in rows)),
            "credit_event_bonds_by_year": dict(sorted(ev.items())), **out["notes"],
            # the headline indicators, rounded: the last quarter, and the first one (the 12-month windows of 2021
            # start in Q1 2021: no earlier events, every new bond issued in the window)
            "kpis_last_q": _round_kpis(kpis(out)), "kpis_first_q": _round_kpis(kpis(out, 0))}


def _round_kpis(k):
    """kpis() with values rounded for the self-test: bn to 0.1, coupon and tenor to 1e-4, ratios to 1e-6."""
    def r(key, v):
        if not isinstance(v, float):
            return v
        return round(v, 1 if key.endswith("_bn") else 4 if key in ("avg_coupon", "avg_tenor") else 6)
    def walk(key, v):
        return {kk: walk(kk, vv) for kk, vv in sorted(v.items())} if isinstance(v, dict) else r(key, v)
    return {key: walk(key, v) for key, v in k.items()}


def kpis(out, q=None):
    """Headline indicators of the page for quarter q (default: the last one), every sector, every credit record:
    the same definitions as pulseKpis() in dashboard_template.html, written again from the page data so that the two
    can be compared (decided 2026-12-20):
      avg_coupon, avg_tenor   initial coupon / original tenor of the quarter's new tranches, weighted by value
      due_12m_bn              maturities of the 4 calendar quarters after quarter q (past quarters: actual
                              maturities; later ones: today's outstanding at its contractual maturity); at the last
                              quarter the 12 months from the as-of month on, as the Largest maturities table
      refinancing_x           due_12m_bn / issuance of the last 4 quarters
      buyback_rate_12m        buybacks of the last 4 quarters / average outstanding at those quarter ends
                              (windows before Q4 2021 start in Q1 2021: flows scaled to a year, x 4 / quarters)
      top10_share             outstanding of the 10 largest issuers (legal entities, not groups) / outstanding
      event_rate_12m[k]       incidence of a first event of kind k in the last 4 quarters: bonds whose first k
                              falls in the window / bonds at risk (at_risk = stock_start - earlier + new_bonds:
                              outstanding at the window start, less those with an earlier k, plus new bonds issued
                              in the window; bonds with no event data, nx, left out); windows before Q4 2021 start in Q1 2021, not scaled
    A quarter that runs only to the as-of date is used as it is (not scaled)."""
    nq = len(out["quarters"])
    q = nq - 1 if q is None else q
    cube = [dict(zip(out["cube_cols"], r)) for r in out["cube"]]
    iss = [dict(zip(out["iss_cols"], r)) for r in out["iss"]]

    def at(k, x):
        return 0.0 if x < 0 or x >= nq else sum(r[k] for r in cube if r["q"] == x)

    def ssum(rows, k, a, b):
        return sum(r[k] for r in rows if max(a, 0) <= r["q"] <= min(b, nq - 1))

    def stock(x):
        return at("out", x) if x >= 0 else sum(r[2] for r in out["open"])

    def ttm(k, x):
        return ssum(cube, k, x - 3, x) * (4 / (x + 1) if x < 3 else 1)

    rv, tv = ssum(iss, "rv", q, q), ssum(iss, "tv", q, q)
    due = {}
    for r in cube:
        due[r["q"]] = due.get(r["q"], 0.0) + r["mat"]
    for m, *_, v in out["fut"]:
        due[qidx(m)] = due.get(qidx(m), 0.0) + v
    due12 = sum(due.get(i, 0.0) for i in range(q + 1, q + 5))
    if q == nq - 1:
        end = (pd.Period(out["last_month"], "M") + 11).strftime("%Y-%m")
        due12 = sum(r[-1] for r in out["fut"] if out["last_month"] <= r[0] <= end)
    win = range(max(q - 3, 0), q + 1)
    avg_out = sum(stock(i) for i in win) / len(win)
    tot = at("out", q)
    top = sorted((i["o0"][q] + i["o1"][q] for i in out["issuers"]), reverse=True)[:10]

    a, s0 = max(q - 3, 0), max(q - 3, 0) - 1        # first quarter of the window, the quarter end before it
    stock_n = at("n", s0) - at("nx", s0) if s0 >= 0 else sum(r[3] - r[4] for r in out["open"])
    new_bonds = ssum(iss, "nb", a, q) - ssum(iss, "nx", a, q)
    rates = {}
    for k in KIND:
        prior = sum(1 for e in out["events"] if k in e["f"] and qidx(e["f"][k][0]) < a and s0 in e["lq"])
        hit = sum(1 for e in out["events"] if k in e["f"] and a <= qidx(e["f"][k][0]) <= q
                  and (s0 in e["lq"] or a <= e.get("iq", -99) <= q))
        risk = stock_n - prior + new_bonds
        rates[k] = {"rate": hit / risk if risk else None, "bonds": hit, "at_risk": risk,
                    "stock_start": stock_n, "earlier": prior, "new_bonds": new_bonds}
    return {"quarter": out["quarters"][q],
            "avg_coupon": ssum(iss, "rw", q, q) / rv if rv else None,
            "avg_tenor": ssum(iss, "tw", q, q) / tv if tv else None,
            "due_12m_bn": due12,
            "refinancing_x": due12 / ttm("iss", q) if ttm("iss", q) else None,
            "buyback_rate_12m": ttm("buy", q) / avg_out if avg_out else None,
            "top10_share": sum(top) / tot if tot else 0,
            "event_rate_12m": rates}


def author_line(author):
    """The footer's 'By <name>' with its contact link, or nothing when AUTHOR is empty."""
    if not (author["name"] and author["link"]):
        return ""
    return (f'By <a id="author" href="{escape(author["link"])}" target="_blank" rel="noopener noreferrer">'
            f'{escape(author["name"])}</a>. ')


def render(page, chart_js, out, markets=None, author=AUTHOR):
    """Page template + Chart.js + data object -> one self-contained HTML file. markets = {"public": out,
    "all": out} (optional): more data objects of the same shape, in <script id="pulse-data-<name>">, that the
    page's Market selector switches to; the private object stays in id="pulse-data" as before. Every "<" of the data
    is written \\u003c, so no text from a source can end the data block or open a comment."""
    def blob(o):
        return json.dumps(o, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    assert page.count(CDN_TAG) == 1, "page template: Chart.js script tag not found"
    more = "".join(f'<script type="application/json" id="pulse-data-{k}">{blob(o)}</script>\n'
                   for k, o in (markets or {}).items())
    page = page.replace(AUTHOR_TAG, author_line(author))
    return page.replace(CDN_TAG, f'<script type="application/json" id="pulse-data">{blob(out)}</script>\n'
                                 f"{more}<script>{chart_js}</script>")
