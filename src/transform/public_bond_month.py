"""Bond x month table of the public bonds (same columns as data/final/private_bond_month.parquet, plus end_basis).

From public_bond_master (one row per bond), the VSDC registration history and the VSDC notices:
  issued   issue month: issued_value (VSDC first registration x face value; VBMA value for VBMA-only bonds)
  bought   each later registration row (negative quantity: repurchase before maturity, conversion), in the
           month of its date; and the rest of the bond when it was redeemed in full before its maturity
  matured  the rest, in the maturity month, when the bond ended at its maturity
  closing  opening + issued - bought - matured (break_value 0: the VSDC rows add up, selftest checks it)
How each bond ends (end_basis, one value per bond):
  vsdc_active        VSDC status 'Hiệu lực': outstanding at the as-of date (= the registered quantity)
  maturity           cancelled at VSDC, the maturity date is the earliest end date known
  vsdc_notice        cancelled at VSDC before its maturity: ends in the month of the first VSDC notice that says
                     the whole bond is cancelled or bought back (vsdc_news.signal), its update date
  corrected_buyback        VBMA-only bond that the corrected copy of the VBMA file dates earlier than its maturity (import-vbma
                     --corrected, vbma_corrections.csv change = earlier): bought back in full on the corrected date
  vbma_maturity      VBMA-only bond, maturity on or before the as-of date: assumed repaid at maturity
  vbma_assumed_live  VBMA-only bond maturing later: assumed outstanding (VSDC does not list it; no data on
                     early redemption)
Values in VND (face value x quantity). Months from the issue month to the end month, or the as-of month.
Pure: DataFrames in (as text), DataFrame out.
"""
import pandas as pd

from src.transform.bond_month import tenor_bucket

COLUMNS = ["month", "bond_code", "issue_source", "offer_type", "terms_version", "maturity_date", "status",
           "remaining_tenor", "opening_value", "issued_value", "bought_value", "matured_value", "closing_value",
           "break_value", "end_basis"]
CANCELLED = "Hủy đăng ký"


def end_of(row, first_signal, asof, corrected_end=None):
    """(end date or None = still outstanding at the as-of date, how it ends: 'matured' / 'bought', end_basis).
    corrected_end: VBMA row number -> buyback date from the corrected copy of the VBMA file (VBMA-only bonds; VSDC wins)."""
    mat = pd.Timestamp(row["maturity_date"]) if row["maturity_date"] else None
    early = (corrected_end or {}).get(str(row.get("vbma_row", "")))
    if not row["vsdc_code"] and early is not None and early <= asof and (mat is None or early < mat):
        return early, "bought", "corrected_buyback"
    if row["vsdc_code"]:
        if row["vsdc_status"] != CANCELLED:
            return None, "", "vsdc_active"
        sig = first_signal.get(row["vsdc_code"])
        if sig is not None and (mat is None or sig < mat):
            return sig, "bought", "vsdc_notice"
        return mat, "matured", "maturity"
    if mat is not None and mat <= asof:
        return mat, "matured", "vbma_maturity"
    return None, "", "vbma_assumed_live"


def corrected_ends(changes):
    """vbma_corrections (as text) -> {VBMA row number: buyback date} for the rows the corrected copy dates earlier."""
    e = changes[changes["change"].eq("earlier")] if len(changes) else changes
    return {str(r): pd.Timestamp(d) for r, d in zip(e.get("row", []), e.get("corrected_maturity_date", []))}


def build(master, regs, news, asof, corrected_end=None):
    """master: public_bond_master; regs: vsdc_registrations; news: vsdc_news (all as text); asof 'YYYY-MM-DD';
    corrected_end: corrected_ends(vbma_corrections) or None."""
    asof = pd.Timestamp(asof)
    am = asof.to_period("M")
    sig = news[news["signal"].ne("")]
    first_signal = pd.to_datetime(sig.groupby("vsdc_code")["updated"].min()).to_dict()
    later = regs[regs["seq"].astype(int) > 1]
    cuts = {c: [(pd.Timestamp(pd.to_datetime(d, dayfirst=True)), -int(q)) for d, q in zip(g["date"], g["quantity"])]
            for c, g in later.groupby("vsdc_code")}
    rows = []
    for r in master.fillna("").to_dict("records"):
        if not r["issue_date"] or not r["issued_value"]:
            continue
        issue = pd.Timestamp(r["issue_date"])
        if issue > asof:
            continue
        face = int(r["face_value"]) if r["face_value"] else 0
        end, how, basis = end_of(r, first_signal, asof, corrected_end)
        last = min(end.to_period("M"), am) if end is not None else am
        flows = {}
        def add(p, k, v):
            flows.setdefault(p, {"issued": 0, "bought": 0, "matured": 0})[k] += v
        add(issue.to_period("M"), "issued", int(r["issued_value"]))
        for d, q in cuts.get(r["vsdc_code"], []):
            add(min(max(d.to_period("M"), issue.to_period("M")), last), "bought", q * face)
        mat = pd.Timestamp(r["maturity_date"]) if r["maturity_date"] else None
        level = 0
        for p in pd.period_range(issue.to_period("M"), last, freq="M"):
            f = flows.get(p, {"issued": 0, "bought": 0, "matured": 0})
            opening = level
            level = opening + f["issued"] - f["bought"]
            ends_here = end is not None and p == last
            if ends_here:
                f[how] += level
                level = 0
            t = asof if p == am else p.to_timestamp(how="end").normalize()
            rows.append([str(p), r["code"], "vsdc" if r["vsdc_code"] else "vbma", "public", 0, r["maturity_date"],
                         "settled" if level == 0 and ends_here else "outstanding",
                         "" if level == 0 or mat is None else tenor_bucket(t, mat),
                         opening, f["issued"], f["bought"], f["matured"], level, 0, basis])
    out = pd.DataFrame(rows, columns=COLUMNS)
    for c in COLUMNS[8:14]:
        out[c] = out[c].astype("int64")
    return out.sort_values(["bond_code", "month"], kind="stable").reset_index(drop=True)


def check(month, master):
    """Errors (empty = fine): every VSDC bond active at VSDC ends the as-of month at its registered value, every
    other VSDC bond at 0; opening = previous closing; the identity holds."""
    errors = []
    am = month["month"].max()
    last = month[month["month"].eq(am)].set_index("bond_code")["closing_value"]
    v = master[master["vsdc_code"].ne("")]
    want = v.set_index("code").apply(lambda r: int(r["registered_value"]) if r["vsdc_status"] != CANCELLED else 0,
                                     axis=1)
    got = last.reindex(want.index).fillna(0).astype("int64")
    bad = want[got.ne(want)]
    if len(bad):
        errors.append(f"{len(bad)} VSDC bond(s) whose as-of value differs from VSDC: {list(bad.index[:5])}")
    m = month.sort_values(["bond_code", "month"])
    prev = m.groupby("bond_code")["closing_value"].shift().fillna(0).astype("int64")
    if not m["opening_value"].eq(prev).all():
        errors.append("opening differs from the previous closing")
    ident = m["opening_value"] + m["issued_value"] - m["bought_value"] - m["matured_value"] - m["closing_value"]
    if not ident.eq(0).all() or (m["closing_value"] < 0).any():
        errors.append("roll-forward identity broken or a negative closing")
    return errors


def vbma_compare(master, monthly, heads):
    """Issuance by report month: what the VBMA monthly report says (headline, Appendix 2 public rows) against
    this table (VSDC rows by VSDC issue date; paired rows by the VBMA file's own date and value). VSDC registers
    what was sold, often weeks after VBMA's date, so the two do not have to agree; this is the only independent
    check of the public part (plan, section 6)."""
    pub = monthly[monthly["method"].eq("CÔNG CHÚNG")]
    ms = master.copy()
    ms["iv"] = pd.to_numeric(ms["issued_value"], errors="coerce").fillna(0)
    ms["bv"] = pd.to_numeric(ms["vbma_value"], errors="coerce").fillna(0)
    rows = []
    for h in heads.sort_values("report_month").to_dict("records"):
        mo = h["report_month"]
        a = pub[pub["report_month"].eq(mo)]
        v = ms[ms["vsdc_code"].ne("") & ms["issue_date"].str[:7].eq(mo)]
        b = ms[ms["vbma_row"].ne("") & ms["vbma_issue_date"].str[:7].eq(mo)] if "vbma_issue_date" in ms else ms.iloc[:0]
        rows.append({"month": mo, "vbma_headline_issues": h["public_issues"], "vbma_headline_bn": h["public_value_bn"],
                     "vbma_appendix_issues": len(a),
                     "vbma_appendix_bn": round(pd.to_numeric(a["value_bn"]).sum(), 1),
                     "vsdc_issues_by_vsdc_date": len(v), "vsdc_bn_by_vsdc_date": round(v["iv"].sum() / 1e9, 1),
                     "vbma_file_issues": len(b), "vbma_file_bn": round(b["bv"].sum() / 1e9, 1)})
    return pd.DataFrame(rows)


def date_check(master, monthly, vbma_file):
    """Each public Appendix 2 row: its date as read (date_read says how) against the VBMA file's date for the same
    code and the VSDC issue date of the bond it is paired with. A late-disclosed bond read in the wrong order
    shows here as 'differs'."""
    pub = monthly[monthly["method"].eq("CÔNG CHÚNG")][["report_month", "code", "issue_date_text", "issue_date",
                                                        "date_read", "value_bn"]]
    f = vbma_file.drop_duplicates("code").set_index("code")["issue_date"]
    vs = master[master["vbma_code"].ne("")].drop_duplicates("vbma_code").set_index("vbma_code")
    out = pub.assign(vbma_file_date=pub["code"].map(f).fillna(""),
                     vsdc_code=pub["code"].map(vs["vsdc_code"]).fillna(""),
                     vsdc_date=pub["code"].map(vs["issue_date"].where(vs["vsdc_code"].ne(""), "")).fillna(""))
    def verdict(r):
        if not r["issue_date"]:
            return "unread"
        if not r["vbma_file_date"]:
            return "not_in_vbma_file"
        return "same" if r["issue_date"] == r["vbma_file_date"] else "differs"
    out["check"] = out.apply(verdict, axis=1)
    return out.reset_index(drop=True)
