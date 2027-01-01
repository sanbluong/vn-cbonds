"""Bond x month roll-forward built from HNX events, with every break recorded.

Inputs (HNX tables only; nothing borrowed from other bonds):
  data/final/private_bond_master.csv  bond list fields: sector, group_name, currency, face value,
                                      issue date, issued and outstanding value at the as-of date
  data/staging/release.csv            issuance results: quantity issued, rate type (rate_type)
  data/staging/repurchase(_intl).csv  buybacks: date, quantity bought, quantity left after it
  data/final/terms_history.csv        maturity versions seen in the HNX tables (extensions)
  data/staging/bond_list.csv          investor_type (offer type) and the as-of quantity

Outputs:
  data/final/private_bond_month.parquet       one row per bond x month, from the issue month to the month
                                      the bond is settled, or the as-of month
  data/qa/rollforward_breaks.csv      every row whose identity needed a break, with the reason

One bond, one month (measured at month end; the as-of month at the bond_list fetch date):
  opening   = closing of the previous month (0 in the issue month)
  issued    = quantity issued in the month: one event per tranche of release.csv (a code can be
              issued in several tranches); bonds not in release.csv: issued_quantity of bond_list
              at its issue date; when the earliest tranches are missing from release.csv, the
              bond_list remainder at the bond_list issue date (issue_source release+bond_list)
  bought    = sum of quantity_bought_back of the buybacks dated in the month
  matured   = in the month of the last known maturity date (or of bond_master's new_maturity_date when the
              bond was bought back / converted in full with no repurchase row left at 0 that month: a
              conversion, a date filled by hand), when HNX shows the bond as no longer
              outstanding at the as-of date: what is left just before that date
  closing   = the quantity HNX reports: quantity_after_buyback of the month's last
              buyback, or bond_list outstanding_quantity in the as-of month; if HNX reports nothing
              that month, opening + issued - bought - matured
  break     = opening + issued - bought - matured - closing (0 when HNX's own numbers add up)
Values are face value x quantity, in the bond's own currency.

Terms in force: version 0 (first maturity seen) applies from the issue date; each later version
(an extension, or a shortening) applies from the first date an HNX table shows it, or from the
previous maturity date if that comes first (HNX often shows an extension only after the old date
has passed). A possible_typo version and the one before it are one version dated as the one in force
(typo_pairs_resolved; terms_history itself is not changed).
status:  outstanding     closing > 0, the first maturity still in force
         extended        closing > 0, a later maturity version in force
         overdue_unpaid  closing > 0 after the last known maturity date: HNX shows it (a buyback row dated
                         after the maturity still leaves something, e.g. FLCH2123003 995,959 bonds on
                         2024-01-23 after 2023-12-28), or bond_list still shows it outstanding. A bond HNX shows
                         as no longer outstanding with no row after its maturity is repaid at the maturity
         settled         closing = 0 after the last issue (last row of the bond)
         ended_unverified  last row of a bond overdue_unpaid when HNX's last buyback row was posted and no later
                         event says it was paid; bond_list shows 0 at the as-of date: closing 0, the rest is a
                         break (ended_unverified_after_maturity), not a payment
         not_yet_issued  only when a buyback row is dated before the first issue event
remaining_tenor: years from the measurement date to the maturity in force: <1y, 1-3y, 3-5y, >5y,
                 overdue; blank once settled
sector, group_name, currency, rate_type: not stored here (one value per bond): with_master(bm, m) joins
            them from bond_master
offer_type: private when bond_list names the investors it was offered to ("Đối tượng chào
            bán"); blank otherwise (HNX has no field for public offers)

Break reasons:
  issue_qty_release_vs_bond_list   release quantity differs from bond_list issued_quantity and the
                                   next HNX report follows the other number
  buybacks_before_table_coverage   the bond's first buyback row reports less outstanding before it
                                   than was issued: earlier buybacks are not in the HNX table
                                   (mostly bonds issued 2016-2020; the table is thin before 2021)
  earlier_buyback_missing          same, at a later buyback row
  buyback_before_above_level       a buyback row reports more outstanding before it than the level
                                   built from the earlier events (an issue event is missing)
  buyback_left_differs             the quantity left differs from the next row in the same month
  settled_without_event            bond_list shows 0 at the as-of date, the maturity is later and
                                   no buyback row brings the bond to 0
  as_of_differs_from_events        bond_list as-of quantity differs from the events otherwise
  ended_unverified_after_maturity  what was still owed after the last buyback row past the maturity
                                   (status ended_unverified)
Check (the step stops if it fails): the as-of month equals bond_master per bond; opening of each
month equals the previous closing; the identity holds once the break is included.

(pure: the step src/steps/build_bond_month.py reads and writes)
Usage:  python run.py build-bond-month
"""
import numpy as np
import pandas as pd

from src.text import norm_code

DF = "%d-%m-%Y"
FLOWS = ["opening", "issued", "bought", "matured", "closing", "brk"]


def tenor_bucket(t, maturity):
    y = (maturity - t).days / 365.25
    return "overdue" if y < 0 else "<1y" if y < 1 else "1-3y" if y < 3 else "3-5y" if y < 5 else ">5y"


def typo_pairs_resolved(th):
    """terms_history (as text) -> its versions with each possible_typo pair made one version, read in memory
    only (the file is not changed). A possible_typo version and the version before it are the same terms
    with one date mistyped in one HNX table: the date of the pair is the one in force (bond_list's), e.g.
    GHICB2124001 2024-03-20 (release.csv wrote 2024-04-15); a possible_typo version not in force is dropped
    (INTRACOM_BOND 2022-02-14 in 3 buyback rows)."""
    th = th.copy()
    th["v"] = th["terms_version"].astype(int)
    th = th.sort_values(["bond_code", "v"]).reset_index(drop=True)
    typo = th["change"].eq("possible_typo")
    keep_date = typo & th["in_force"].astype(str).eq("True")
    for i in th.index[keep_date]:
        prev = i - 1                                   # the version the typo was compared with
        th.loc[prev, ["maturity", "in_force"]] = [th.loc[i, "maturity"], th.loc[i, "in_force"]]
    return th[~typo].drop(columns="v")


def prepare(m, rel, repurchases, th, bl):
    """Tables (blanks as '') -> bond master with quantities, issue tranches, rate types, buybacks,
    terms versions, offer types. repurchases = [repurchase, repurchase_intl]."""
    m = m.copy()
    for c in ["face_value", "issued_value", "outstanding_value"]:
        m[c] = m[c].astype("int64")
    m["code"] = m["bond_code"].map(norm_code)
    from src.transform.bond_master import contract_maturity
    m["contract_maturity"] = contract_maturity(m)
    ended = m["maturity_change"].str.contains("buyback|conversion")
    m["end_date"] = m["new_maturity_date"].where(ended, "")
    m["issue"] = pd.to_datetime(m["issue_date"])
    m["list_issued"] = m["issued_value"] // m["face_value"]
    m["now"] = m["outstanding_value"] // m["face_value"]

    # issuance: one event per tranche (a code can be issued in several tranches, each with its own
    # issue date); reposts of a tranche: the latest posting counts
    rel = rel[rel["status"].eq("Hiệu lực")].assign(code=lambda d: d["bond_code"].map(norm_code))
    rel["qty"] = pd.to_numeric(rel["quantity"], errors="coerce")
    rel["date"] = pd.to_datetime(rel["issue_date"], format=DF)
    rel["posted"] = pd.to_datetime(rel["posted_date"], format=DF)
    rel = rel[rel["qty"].notna()].sort_values("posted").drop_duplicates(["code", "date"], keep="last")
    tranches = {c: list(zip(g["date"], g["qty"])) for c, g in rel.sort_values("date").groupby("code")}
    rate_type = rel.sort_values("posted").groupby("code")["rate_type"].last()

    r = pd.concat(repurchases, ignore_index=True)
    r = r[r["status"].ne("Hết hiệu lực")]
    face = pd.to_numeric(r["face_value"], errors="coerce")
    r = pd.DataFrame({"code": r["bond_code"].map(norm_code),
                      "date": pd.to_datetime(r["buyback_date"], format=DF),
                      "posted": r["posted_date"],
                      "bought": pd.to_numeric(r["quantity_bought_back"], errors="coerce"),
                      "before": pd.to_numeric(r["value_before_buyback"],
                                              errors="coerce") / face,
                      "left": pd.to_numeric(r["quantity_after_buyback"],
                                            errors="coerce")})
    r = r[r["left"].ge(0)]                                  # 2 rows report a negative quantity left
    r["date_sort"] = pd.to_datetime(r["posted"], format=DF)
    r = r.sort_values(["code", "date", "date_sort"])
    bb = {c: list(zip(g["date"], g["bought"].fillna(0), g["before"], g["left"], g["posted"]))
          for c, g in r.groupby("code")}

    th = typo_pairs_resolved(th)
    th["v"] = th["terms_version"].astype(int)
    th = th.sort_values(["bond_code", "v"])
    terms = {}                                              # code -> (maturities, changes, days first seen)
    for c, *version in zip(th["bond_code"].map(norm_code), pd.to_datetime(th["maturity"]), th["change"], pd.to_datetime(th["first_seen"])):
        for values, value in zip(terms.setdefault(c, ([], [], [])), version):
            values.append(value)

    offer = dict(zip(bl["bond_code"].map(norm_code),
                     np.where(bl["investor_type"].ne(""), "private", "")))
    return m, tranches, rate_type, bb, terms, offer


def issue_events(row, tranches):
    """[(date, qty)] and the source: release tranches, bond_list, or release + the bond_list
    remainder at the bond_list issue date when the earliest tranches are not in release.csv."""
    rel = tranches.get(row["code"])
    if not rel:
        return [(row["issue"], float(row["list_issued"]))], "bond_list"
    ev = [(d, float(q)) for d, q in rel]
    rest = row["list_issued"] - sum(q for _, q in ev)
    if rest > 0 and row["issue"] < ev[0][0]:
        return [(row["issue"], float(rest))] + ev, "release+bond_list"
    return ev, "release"


def classify(level, before, row, issued_src_total, first_row):
    if row["list_issued"] != issued_src_total and abs(before - (level + row["list_issued"]
                                                               - issued_src_total)) < 1e-6:
        return "issue_qty_release_vs_bond_list"
    if before > level:
        return "buyback_before_above_level"
    return "buybacks_before_table_coverage" if first_row else "earlier_buyback_missing"


def roll(row, tranches, buys, versions, asof, months, when):
    """Rows for one bond and the breaks found."""
    face = row["face_value"]
    mats, changes, seen = versions
    final = mats[-1]
    # bought back / converted in full before the maturity (bond_master new_maturity_date): the bond ends then,
    # also when no repurchase row says so (conversion tables, a date filled by hand in hnx_corrections)
    end = pd.Timestamp(row["end_date"]) if row.get("end_date") else final
    issues, src = issue_events(row, tranches)
    total_issued = sum(q for _, q in issues)
    buys = buys or []
    settled_at_asof = row["now"] == 0
    # buyback rows dated after the last maturity: the bond was not repaid at that date (paid late, or still
    # owed when the last row was posted); it is not matured at the maturity date
    late = settled_at_asof and any(x[0] > end for x in buys)
    rows, breaks = [], []
    start = months.get_loc(min(issues[0][0], buys[0][0] if buys else issues[0][0]).to_period("M"))
    ap = months.get_loc(asof.to_period("M"))
    level, lo, ii, bi, v = 0.0, pd.Timestamp.min, 0, 0, 0
    for k in range(start, len(months)):
        t = when[k]
        opening = level
        inflow = 0.0
        while ii < len(issues) and issues[ii][0] <= t:
            inflow += issues[ii][1]
            ii += 1
        first_row = bi == 0
        b = []
        while bi < len(buys) and buys[bi][0] <= t:
            b.append(buys[bi])
            bi += 1
        bought = float(sum(x[1] for x in b))
        # several rows on the last day (one buyback posted in parts): the lowest remaining is the end state
        reported = float(min(x[3] for x in b if x[0] == b[-1][0])) if b else None
        matured = 0.0
        # after the last late row something was still owed and HNX shows 0 at the as-of date with no event:
        # the bond ends here, not verified (no evidence of when or how it was paid)
        unverified = late and not b and bi == len(buys) and opening > 0 and t > end
        if unverified:
            reported = 0.0
        if not late and settled_at_asof and lo < end <= t and not any(x[0] >= end for x in b):
            pre = [x for x in b if x[0] < end]
            matured = max(float(pre[-1][3]) if pre else opening + inflow, 0.0)
            reported = 0.0
            bought = float(sum(x[1] for x in pre))
        if k == ap:
            reported = float(row["now"])
        computed = opening + inflow - bought - matured
        closing = computed if reported is None else reported
        brk = computed - closing
        if abs(brk) > 1e-9:
            lvl = opening + inflow
            if unverified:
                reason = "ended_unverified_after_maturity"
                detail = f"left {computed:g} after the last buyback row (posted {buys[-1][4]}), maturity {end:%d-%m-%Y}"
            elif b and abs(b[0][2] - lvl) > 1e-6:
                reason = classify(lvl, b[0][2], row, total_issued, first_row)
                detail = f"level before {lvl:g}, HNX row before {b[0][2]:g} (posted {b[0][4]})"
            elif k == ap and settled_at_asof and end > asof:
                reason, detail = "settled_without_event", f"level {computed:g}, bond_list 0"
            elif k == ap:
                reason, detail = "as_of_differs_from_events", f"level {computed:g}, bond_list {closing:g}"
            else:
                reason, detail = "buyback_left_differs", f"level {computed:g}, HNX {closing:g}"
            breaks.append({"month": str(months[k]), "bond_code": row["bond_code"],
                           "currency": row["currency"], "break_qty": brk, "break_value": brk * face,
                           "reason": reason, "detail": detail})
        while v < len(mats) - 1 and (t > mats[v] or t >= seen[v + 1]):
            v += 1
        if unverified:
            status = "ended_unverified"
        elif closing <= 0 and ii == len(issues):
            status = "settled"
        elif closing <= 0:
            status = "not_yet_issued"
        elif t > final:
            status = "overdue_unpaid"
        elif v > 0 and changes[v] == "extension":
            status = "extended"
        else:
            status = "outstanding"
        rows.append((k, src, v, mats[v], status,
                     "" if status in ("settled", "not_yet_issued", "ended_unverified") else tenor_bucket(t, mats[v]),
                     opening, inflow, bought, matured, closing, brk))
        level, lo = closing, t
        if status in ("settled", "ended_unverified"):
            break
    return rows, breaks


def build(prepared, asof):
    """-> (bond x month rows with the quantity flows, breaks). prepared = prepare(...)."""
    m, tranches, rate_type, bb, terms, offer = prepared
    months = pd.period_range(min(m["issue"].min(), min(d for v in bb.values() for d, *_ in v)),
                             asof, freq="M")
    when = pd.Series(months.to_timestamp(how="end").normalize())
    when.iloc[-1] = asof
    when = list(when)
    out, breaks = [], []
    for row in m.to_dict("records"):
        versions = terms.get(row["code"]) or ([pd.Timestamp(row["contract_maturity"])],
                                              ["original_observed"], [asof])
        rows, brk = roll(row, tranches, bb.get(row["code"]), versions, asof, months, when)
        for r in rows:
            out.append((row["bond_code"],) + r)
        breaks += brk
    bm = pd.DataFrame(out, columns=["bond_code", "k", "issue_source", "terms_version",
                                    "maturity_date", "status", "remaining_tenor"] + FLOWS)
    info = m.set_index("bond_code")
    names = [str(month) for month in months]
    bm["month"] = [names[k] for k in bm["k"]]
    codes = bm["bond_code"].map(info["code"])
    bm["offer_type"] = codes.map(offer).fillna("")
    face = bm["bond_code"].map(info["face_value"]).astype("float64")
    for c in FLOWS:
        bm[c + "_value"] = (bm[c] * face).round().astype("int64")
    bm["maturity_date"] = bm["maturity_date"].dt.strftime("%Y-%m-%d")
    cols = ["month", "bond_code", "issue_source", "offer_type", "terms_version", "maturity_date", "status", "remaining_tenor",
            "opening_value", "issued_value", "bought_value", "matured_value", "closing_value",
            "brk_value"]
    bm = bm[cols + FLOWS].rename(columns={"brk_value": "break_value"})
    return bm, pd.DataFrame(breaks)


def check(m, bm, asof):
    errors = []
    last = bm[bm["month"].eq(f"{asof:%Y-%m}")].groupby("bond_code")["closing_value"].sum()
    want = m.set_index("bond_code")["outstanding_value"]
    got = last.reindex(want.index).fillna(0).astype("int64")
    if not got.equals(want):
        errors.append(f"as-of month differs from bond_master for {int((got != want).sum())} bonds")
    q = bm
    if (abs(q["opening"] + q["issued"] - q["bought"] - q["matured"] - q["closing"] - q["brk"]) > 1e-6).any():
        errors.append("identity does not hold with the break included")
    prev = q.groupby("bond_code")["closing"].shift()
    if (abs(q["opening"] - prev.fillna(0)) > 1e-6).any():
        errors.append("opening differs from the previous closing")
    return errors


MASTER_COLUMNS = ["sector", "group_name", "currency", "rate_type"]


def with_master(bm, m):
    """bond_month + the bond's sector, group_name, currency and rate_type from bond_master (as text; kept
    there only, one value per bond)."""
    info = m.set_index("bond_code")[MASTER_COLUMNS].fillna("")
    return bm.join(info, on="bond_code")
