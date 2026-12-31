"""
Obligation ledger: one row per bond x scheduled payment, with the
credit events attached, plus first descriptive statistics.

Inputs:
  the payment calendar and the per-bond terms, built in the same step (src/transform/schedule_build.py)
  news_classified.csv                late-payment / cure / completion / extension notices with bond codes
  company_list.csv                   issuer sector (sector; used by the summary only)

Outputs:
  data/final/payment_ledger.csv        one row per scheduled payment (coupon / principal), in force or replaced;
                               the calendar columns, then the credit events (COLUMNS)
  output/payment_summary.md descriptive tables (by year, sector, issuer)

Credit events attached to a payment (each kept separately, never merged into one "default" flag):
  * extended        principal due on a maturity that a later terms version replaced
                    (in_force=False): the bond was extended instead of repaid
  * late_notice     notice that payment is late (news label payment_late, late_stage=notice)
  * late_status     payment-situation report filed under payment_late (late_stage=status/unknown);
                    WEAKER: these reports also include on-time payments (docs/data_guide.md section 2)
  * late_update     report of a later (cure) payment after a delay (payment_late_update)
  * completion      report that the payment was completed (payment_completion)
  * pay_change      notice that a payment is made with other assets or that the payment plan is rescheduled
                    (news detail payment_in_kind / payment_schedule_change); attached like a late notice
  * extend_notice   notice that the maturity was extended or changed (news label extend, detail
                    extension_maturity, with the bond code), used only for bonds with no extended
                    payment: catches extensions HNX's tables never show (bonds seen only in today's
                    bond_list, mostly issued before 2021). Attached to the first payment on or after
                    posted - 7 days (the one the extension is about), not the one before. Counted as an
                    extension (first_credit_event_kind = extended)
A notice is attached to the most recent scheduled payment of that bond on or before
posted_at + 7 days (within 400 days); notices with no such payment are counted as unmapped. An
extension notice is attached to the next payment (from 7 days before to 400 days after it); when there is
none, the bond gets one event row (event_type extend_notice, dated at the posted date, the notice ids and
the reason in 'note'; unattached_extensions). Late and payment-method notices no payment can take get one the same
way (event_type late_notice / pay_change; unattached_events).

Limits (see summary): notices exist only from 2021-02; disclosure rules changed (ND 65/2022,
TT 76/2024, TT 138/2026), so rates before ~2023 are not comparable; notices without bond codes
are not attached; labels come from titles (src/transform/news_rules.py), not from the text of the notice.

(pure: the step src/steps/build_payment_ledger.py reads and writes; the summary text is src/report/payment_summary.py)
Usage:  python run.py build-payment-ledger [--asof YYYY-MM-DD]   (default: date bond_list was last fetched)
"""
from bisect import bisect_left, bisect_right
from datetime import timedelta

import pandas as pd

from src.text import name_key as norm_name
from src.text import norm_code
from src.transform.table_utils import sectors

LATE_LABELS = {"payment_late", "payment_late_update", "payment_completion"}
# payment-method change: principal / coupon paid with other assets, or the payment plan rescheduled. A partial
# payment ('trả một phần', payment_partial) is an early partial repayment, not a credit event (decided 2026-12-17)
PAY_CHANGE_DETAILS = {"payment_in_kind", "payment_schedule_change"}
# the calendar (what is due), then what happened. Issuer, sector and the bond's terms are in bond_master;
# due_passed (scheduled_date <= as-of) and outstanding (notional > 0) are used but not written
CALENDAR_COLUMNS = ["bond_code", "event_type", "period_start", "period_end", "scheduled_date", "pay_date_adj",
                    "in_force"]
COLUMNS = CALENDAR_COLUMNS + ["n_late_notice", "first_late_notice", "n_late_status",
                              "first_late_status", "n_late_update", "first_late_update", "n_completion",
                              "first_completion", "n_extend_notice", "first_extend_notice", "n_pay_change",
                              "first_pay_change", "credit_event", "note"]
# extension notices no payment can take (none due from 7 days before to 400 days after the notice: the
# maturity they postponed is not in the HNX tables, which show only the extended date): one event row per
# bond, dated at the posted date (decided 2026-12-19)
UNATTACHED = "extend_notice"


def load_notices(n, asof=None, reposts=False):
    """Late / cure / completion notices with bond codes, one row per (notice, bond code).
    n = news_classified (blanks as '').
    asof: only notices posted on or before that date (what was known then).
    reposts: also keep same-day reposts (for the point-in-time table; never counted)."""
    ext = n["label"].eq("extend") & (n["detail"].eq("extension_maturity") if "detail" in n else False)
    pay = n["detail"].isin(PAY_CHANGE_DETAILS) if "detail" in n else False
    n = n[(n["label"].isin(LATE_LABELS) | ext | pay) & n["bond_codes"].ne("")]
    if not reposts:
        n = n[n["repost_same_day"].ne("True")]
    n["posted"] = pd.to_datetime(n["posted_at"], errors="coerce").dt.date
    if asof is not None:
        n = n[n["posted"].notna() & (n["posted"] <= asof)]

    def kind(r):
        if r.get("detail") in PAY_CHANGE_DETAILS:
            return "pay_change"
        if r["label"] == "payment_late_update":
            return "late_update"
        if r["label"] == "payment_completion":
            return "completion"
        if r["label"] == "extend":
            return "extend_notice"
        return "late_notice" if r["late_stage"] == "notice" else "late_status"
    n["kind"] = n.apply(kind, axis=1)
    rows = []
    for _, r in n.iterrows():
        for c in r["bond_codes"].split(";"):
            if c.strip():
                rows.append({"code": norm_code(c), "file_ref_id": r["file_ref_id"],
                             "posted": r["posted"], "posted_at": r["posted_at"], "kind": r["kind"],
                             "label": r["label"], "late_stage": r["late_stage"],
                             "is_correction": r["is_correction"],
                             "repost_same_day": r["repost_same_day"],
                             "company": r["company_name"], "title_clean": r["title_clean"]})
    cols = ["code", "file_ref_id", "posted", "posted_at", "kind", "label", "late_stage",
            "is_correction", "repost_same_day", "company", "title_clean"]
    return pd.DataFrame(rows, columns=cols).dropna(subset=["posted"])


def attach(led, notes):
    """Payment (ledger index) each notice belongs to: the most recent outstanding payment of the
    bond on or before posted + 7 days, within 400 days. Returns one record per notice row:
    {'idx': ledger index or None, 'unmapped': reason or ''}."""
    dues = {}                                       # code -> (due dates in order, their ledger index)
    owed = led[led["outstanding"]].sort_values("scheduled_date", kind="stable")
    for code, day, i in zip(owed["code"], owed["scheduled_date"], owed.index):
        days, index = dues.setdefault(code, ([], []))
        days.append(day)
        index.append(i)
    out = []
    for code, kind, posted in zip(notes["code"], notes["kind"], notes["posted"]):
        if code not in dues:
            out.append({"idx": None, "unmapped": "bond_not_in_schedule"})
            continue
        days, index = dues[code]
        if kind == "extend_notice":          # the payment ahead, which the extension is about
            k = bisect_left(days, posted - timedelta(days=7))
            found = k < len(days) and days[k] <= posted + timedelta(days=400)
        else:                                # the last payment due up to 7 days after the notice
            k = bisect_right(days, posted + timedelta(days=7)) - 1
            found = k >= 0 and days[k] >= posted - timedelta(days=400)
        out.append({"idx": index[k], "unmapped": ""} if found else {"idx": None, "unmapped": "no_payment_in_window"})
    return out


def unattached_extensions(notes, led, ended, names, extended_codes=()):
    """Event rows for extension notices that no payment took (see UNATTACHED) -> (rows, excluded).
    notes = counted notices with 'unmapped'; led = payment rows (with n_extend_notice, extended);
    ended = {code: date the bond was bought back / converted in full}; names = {code: bond_code}.
    No double count: a bond that already has an extension (a replaced maturity, or an attached notice posted
    on or before the notice) gets none; several notices of one bond make one row (first posted date; every notice id in 'note').
    extended_codes = bonds terms_history shows extended (bond_month counts them as extended): no row either.
    Excluded: a notice posted after the bond was bought back / converted in full (nothing left to extend).
    A notice after the maturity date with no repayment event counts: the extension is the evidence that the
    principal was not repaid then (e.g. ITCCH2123002, notice 2023-10-30, maturity 2023-10-05)."""
    has = set(led.loc[led["extended"], "code"]) | set(extended_codes)
    # a bond whose extension notice a payment took keeps an earlier notice no payment took (NPECH2126001: notice
    # 2024-05-10, 2025-05-26 on the principal of 2026-03-23; decided 2026-12-21): the event is dated at the first one
    took = led[led["n_extend_notice"] > 0].groupby("code")["first_extend_notice"].min().astype(str) \
        if "first_extend_notice" in led else led[led["n_extend_notice"] > 0].groupby("code").size().map(lambda _: "")
    un = notes[notes["kind"].eq("extend_notice") & notes["unmapped"].ne("") & ~notes["code"].isin(has)
               & notes["code"].isin(names)]          # bonds HNX lists (bond_master)
    un = un[[c not in took or str(p) < took[c] for c, p in zip(un["code"], un["posted"])]]
    rows, excluded = [], []
    for code, g in un.sort_values(["posted", "file_ref_id"]).groupby("code"):
        end = ended.get(code)
        keep = g[[not end or str(p) <= end for p in g["posted"]]]
        for _, r in g.drop(keep.index).iterrows():
            excluded.append({"code": code, "file_ref_id": r["file_ref_id"], "posted": r["posted"],
                             "reason": f"posted after the bond was bought back / converted in full on {end}"})
        if keep.empty:
            continue
        first = keep["posted"].iloc[0]
        ids = ",".join(keep["file_ref_id"].astype(str).drop_duplicates())
        rows.append({"bond_code": names.get(code, code), "code": code, "event_type": UNATTACHED,
                     "scheduled_date": first, "in_force": True, "extended": False, "outstanding": True,
                     "due_passed": False, "n_extend_notice": len(keep), "first_extend_notice": first,
                     "credit_event": True,
                     "note": f"extension notice {ids} ({keep['unmapped'].iloc[0]}): no payment due from 7 days "
                             f"before to 400 days after it, the maturity it postponed is not in the HNX tables; "
                             f"event dated at the posted date, not a payment date"})
    return pd.DataFrame(rows), excluded


# late-payment and payment-method notices no payment can take (posted over 400 days after the last payment, or a bond
# with no payment dates): the bond's first one is an event row dated at the posted date (decided 2026-12-22)
UNATTACHED_KINDS = {"late_notice": ("n_late_notice", "n_late_update"), "pay_change": ("n_pay_change",)}


def unattached_events(notes, led, ended, names):
    """Event rows for late_notice / pay_change notices (UNATTACHED_KINDS) of bonds HNX lists (names) that have no
    event of that kind on a payment: one row per bond and kind, at the first notice, unless it was posted after the
    bond was bought back / converted in full (ended). Arguments as unattached_extensions."""
    rows = []
    for kind, cols in UNATTACHED_KINDS.items():
        has = set(led.loc[led[list(cols)].sum(axis=1) > 0, "code"])
        un = notes[notes["kind"].eq(kind) & notes["unmapped"].ne("") & notes["code"].isin(names) & ~notes["code"].isin(has)]
        un = un[[not ended.get(c) or str(p) <= ended[c] for c, p in zip(un["code"], un["posted"])]]
        for code, g in un.sort_values(["posted", "file_ref_id"]).groupby("code"):
            first = g["posted"].iloc[0]
            ids = ",".join(g["file_ref_id"].astype(str).drop_duplicates())
            rows.append({"bond_code": names[code], "code": code, "event_type": kind, "scheduled_date": first,
                         "in_force": True, "extended": False, "outstanding": True, "due_passed": False,
                         "n_" + kind: len(g), "first_" + kind: first, "credit_event": True,
                         "note": f"notice {ids}: no payment due in the 400 days before it; event dated at the posted "
                                 f"date, not a payment date"})
    return pd.DataFrame(rows)


def build(s, bonds, comp, news, asof, ended=None, names=None, extended_codes=()):
    """-> (ledger rows, bonds with first credit event, counted notices, unmapped notices).
    s, bonds = payment calendar and one row per bond (as text, blanks as NaN), comp = company_list
    (blanks as NaN); news = news_classified; ended = {code: 'YYYY-MM-DD' bought back / converted in full},
    names = {code: bond_code} (from bond_master, for bonds the calendar has no row of)."""
    bonds["sector"] = bonds["issuer"].map(norm_name).map(sectors(comp)).fillna("unknown")
    bonds["code"] = bonds["bond_code"].map(norm_code)
    binfo = bonds.set_index("code")

    led = s[s["event_type"].isin(["coupon", "principal"])].copy()
    led["code"] = led["bond_code"].map(norm_code)
    led["scheduled_date"] = pd.to_datetime(led["scheduled_date"]).dt.date
    led["notional_num"] = pd.to_numeric(led["notional"], errors="coerce")
    led["in_force"] = led["in_force"].eq("True")
    led["extended"] = (led["event_type"] == "principal") & ~led["in_force"]
    # an obligation exists only while something is outstanding
    led["outstanding"] = led["notional_num"].isna() | (led["notional_num"] > 0)
    led["due_passed"] = led["scheduled_date"] <= asof
    led["issuer"] = led["code"].map(binfo["issuer"])
    led["sector"] = led["code"].map(binfo["sector"])
    led = led.sort_values(["code", "scheduled_date"]).reset_index(drop=True)
    real_ext = real_extensions(led)        # a replaced maturity that is an extension (not a corrected date)

    # ---- attach notices to the latest payment on or before posted + 7 days
    # (only notices known on the cut-off date; same-day reposts are attached but never counted)
    allnotes = load_notices(news, asof, reposts=True)
    seen_ext = set(led.loc[real_ext, "code"])      # extension already seen in the terms history
    allnotes = allnotes[~(allnotes["kind"].eq("extend_notice") & allnotes["code"].isin(seen_ext))]
    # a term-extension notice (term_extension_notices) counts for a bond that shows no other extension (decided 2026-12-22)
    te = term_extension_notices(news)
    known = seen_ext | set(extended_codes) | set(allnotes.loc[allnotes["kind"].eq("extend_notice"), "code"])
    te = te[(te["posted"] <= asof) & ~te["code"].isin(known)]
    if len(te):
        allnotes = pd.concat([allnotes, te.assign(kind="extend_notice", label="extend", repost_same_day="False")],
                             ignore_index=True)
    att = attach(led, allnotes)
    allnotes["idx"] = [a["idx"] for a in att]
    allnotes["unmapped"] = [a["unmapped"] for a in att]
    notes = allnotes[allnotes["repost_same_day"].ne("True")]
    for k in ("late_notice", "late_status", "late_update", "completion", "extend_notice", "pay_change"):
        led["n_" + k] = 0
        led["first_" + k] = None
    unmapped = [(r["kind"], r["unmapped"]) for _, r in notes.iterrows() if r["unmapped"]]
    for _, r in notes[notes["unmapped"].eq("")].iterrows():
        i = int(r["idx"])
        led.at[i, "n_" + r["kind"]] += 1
        f = led.at[i, "first_" + r["kind"]]
        if f is None or r["posted"] < f:
            led.at[i, "first_" + r["kind"]] = r["posted"]
    led["credit_event"] = (real_ext | (led["n_extend_notice"] > 0) | (led["n_late_notice"] > 0)
                           | (led["n_late_update"] > 0) | (led["n_pay_change"] > 0))
    led["note"] = ""
    extra, excluded = unattached_extensions(notes, led.assign(extended=real_ext), ended or {}, names or {},
                                            extended_codes)
    extra = pd.concat([x for x in (extra, unattached_events(notes, led, ended or {}, names or {})) if len(x)] or [extra],
                      ignore_index=True)
    if len(extra):
        for c in led.columns:
            if c not in extra:
                extra[c] = 0 if c.startswith("n_") else (None if c.startswith("first_") else "")
            elif c.startswith("n_"):
                extra[c] = extra[c].fillna(0).astype(int)
            elif c.startswith("first_"):
                extra[c] = extra[c].astype(object).where(extra[c].notna(), None)
        extra["issuer"] = extra["code"].map(binfo["issuer"]) if "issuer" in binfo else ""
        led = pd.concat([led, extra[led.columns]], ignore_index=True).sort_values(["code", "scheduled_date"]) \
            .reset_index(drop=True)
    led.attrs["extensions_excluded"] = excluded

    # ---- bond level
    ev = led[led["credit_event"]]
    first = ev.groupby("code")["scheduled_date"].min()
    first_kind = ev.sort_values("scheduled_date").groupby("code").apply(
        lambda g: event_kind(g.iloc[0], lambda x: bool(x)), include_groups=False)
    bonds["first_credit_event"] = bonds["code"].map(first)
    bonds["first_credit_event_kind"] = bonds["code"].map(first_kind)
    return led, bonds, notes, unmapped


def event_kind(row, true):
    """Kind of the credit event of one ledger row: extended, pay_change, late_notice or late_update
    (`true` reads the extended flag, as bool or as text)."""
    if true(row["extended"]) or int(row["n_extend_notice"]) > 0:
        return "extended"
    if int(row["n_pay_change"]) > 0:
        return "pay_change"
    return "late_notice" if int(row["n_late_notice"]) > 0 else "late_update"


def with_extended(led):
    """payment_ledger.csv (as text) -> copy with the text flag 'extended' (a principal that a later maturity
    replaced = principal row with in_force False; not stored in payment_ledger.csv, it is that one test)."""
    led = led.copy()
    if "extended" not in led:
        led["extended"] = (led["event_type"].eq("principal") & led["in_force"].eq("False")).map(
            {True: "True", False: "False"})
    return led


def first_credit_events(led):
    """payment_ledger.csv (as text) -> (first payment with a credit event per bond, its kind), keyed by the
    normalised code. Read by the dashboard and the self-test."""
    led = with_extended(led)
    led["code"] = led["bond_code"].map(norm_code)
    ev = led[led["credit_event"].eq("True")]
    first = ev.groupby("code")["scheduled_date"].min()
    kind = ev.sort_values("scheduled_date").groupby("code").apply(
        lambda g: event_kind(g.iloc[0], lambda x: x == "True"), include_groups=False)
    return first, kind


# a replaced maturity is an extension only when the bond now ends more than this many days later (decided 2026-12-21):
# VJCH2126004 16/08 -> 2026-08-19 (dates corrected at issue), TLPCH2126001 31/12 -> 2026-12-30 are corrections;
# HAGLBOND16.26 30/12 -> 2026-03-26 and NPECH2126001 23/08 -> 2026-03-23 ended earlier
EXTENSION_MIN_DAYS = 31


def real_extensions(led):
    """Mask of the replaced maturities (with_extended) that are extensions: the bond's latest principal in force
    is more than EXTENSION_MIN_DAYS after it (no principal in force: kept)."""
    x = led["extended"].astype(str).eq("True")          # text (payment_ledger.csv) or bool (the ledger step)
    if "event_type" not in led:
        return x
    pr = led[led["event_type"].eq("principal") & led["in_force"].astype(str).eq("True")]
    final = pd.to_datetime(pr.groupby(pr["bond_code"].map(norm_code))["scheduled_date"].max(), errors="coerce")
    old = pd.to_datetime(led["scheduled_date"], errors="coerce")
    new = led["bond_code"].map(norm_code).map(final)
    return x & (new.isna() | (new - old > pd.Timedelta(days=EXTENSION_MIN_DAYS)))


def credit_event_dates(led, notes=None, asof=None):
    """payment_ledger.csv (as text) -> one row per (bond, kind, date) of every credit event the ledger holds, keyed
    by the normalised code: kind 'ext' (an extended maturity, real_extensions: its scheduled date; an extension
    notice: its date), 'late' (late notice or cure-after-delay report) or 'pay' (payment-method change). Read by the
    dashboard (status of a bond at each month, new events per period, trailing 12-month rates). source: extended
    (the date is the maturity that was replaced), extend_notice, late_notice, late_update or pay_change.
    notes = load_notices(news_classified) adds the source notice of each event: notice_id (file_ref_id; several
    joined by ';' when one bond had several notices of that kind posted that day) and notice_date. A notice event
    takes the notices of its kind posted on its date; a replaced maturity takes the bond's latest extension
    notice posted from 400 days before it to EXTENSION_MIN_DAYS after it (TNK.H.20.26.001: maturity 2026-10-12,
    notice 2026-10-19) (blank when there is none; when there is no extension_maturity
    notice, a term-extension notice of kind 'extend_other' in notes, see term_extension_notices; a notice that is
    already the source of an earlier extension of the bond is not used again); a replaced maturity still after
    asof ('YYYY-MM-DD') takes the latest extension notice posted on or before asof.
    With notes, an extension seen from a replaced maturity is dated at its notice when the notice is earlier
    (the event date counts by month / quarter / year, like late payments and unattached notices; decided 2026-12-19);
    replaced_maturity keeps the maturity that was replaced (blank for the other sources); date_basis says whether
    the date is a notice's posted date ('notice') or the replaced maturity ('old_maturity')."""
    led = with_extended(led)
    led["code"] = led["bond_code"].map(norm_code)
    parts = [led.loc[real_extensions(led), ["code", "scheduled_date"]].rename(columns={"scheduled_date": "date"})
             .assign(kind="ext", source="extended")]
    for col, k in (("first_extend_notice", "ext"), ("first_late_notice", "late"), ("first_late_update", "late"),
                   ("first_pay_change", "pay")):
        parts.append(led.loc[led[col].ne(""), ["code", col]].rename(columns={col: "date"})
                     .assign(kind=k, source=col[6:]))
    out = pd.concat(parts, ignore_index=True)[["code", "kind", "date", "source"]]
    out = out.drop_duplicates().sort_values(["code", "date", "kind"]).reset_index(drop=True)
    if notes is not None:
        out = with_notices(out, notes, asof)
        x = out["source"].eq("extended")
        out["replaced_maturity"] = out["date"].where(x, "")
        early = x & out["notice_date"].ne("") & (out["notice_date"] < out["date"].astype(str).str[:10])
        out.loc[early, "date"] = out.loc[early, "notice_date"]
        # what the event date rests on: 'notice' (posted date of the notice) or 'old_maturity' (a replaced maturity
        # with no earlier extension notice in the 400 days before it: no notice is assumed)
        out["date_basis"] = "notice"
        out.loc[x & ~early, "date_basis"] = "old_maturity"
    return out


# Decided 2026-12-19: an 'extension_other' notice names the source of a replaced maturity only when its title is
# about extending the bond's term (not a coupon / payment date, collateral or other obligation)
TERM_EXTENSION = (r"gia hạn\s*(?:kỳ hạn|thời hạn|thời gian lưu hành|thời gian trái phiếu|kỳ hạn lưu hành|trái phi)"
                  r"|phương án gia hạn")
NOT_TERM = r"thanh toán|lãi|tài sản bảo đảm|tsbđ"
# deferring the principal is extending the term even when the title names coupons too (decided 2026-12-21):
# 'Gia hạn thời gian thanh toán gốc lãi Trái phiếu' (XD3CH2328001), 'Gia hạn thời gian thanh toán gốc, lãi và kỳ hạn
# Trái Phiếu' (AQCCH2328001), '... các khoản lãi chưa thanh toán và gia hạn trái phiếu HPXH2125007'
PRINCIPAL_EXTENSION = r"gia hạn thời gian thanh toán gốc|gia hạn[^.;]{0,60}kỳ hạn|và gia hạn trái phi"
NOT_PRINCIPAL = r"tài sản bảo đảm|tsbđ"


def term_extension_notices(n):
    """news_classified -> extension_other notices about the bond's term, one row per (notice, bond code), kind
    'extend_other' (columns as load_notices). The source notice of a maturity HNX shows replaced when there is no
    extension_maturity notice (credit_event_dates), and an extension of its own when the bond shows no other (build)."""
    t = n["title_clean"].str.lower()
    keep = n["detail"].eq("extension_other") & n["bond_codes"].ne("") & n["repost_same_day"].ne("True") \
        & ((t.str.contains(TERM_EXTENSION) & ~t.str.contains(NOT_TERM))
           | (t.str.contains(PRINCIPAL_EXTENSION) & ~t.str.contains(NOT_PRINCIPAL)))
    rows = [{"code": norm_code(c), "file_ref_id": r["file_ref_id"], "posted": r["posted_at"],
             "kind": "extend_other", "title_clean": r["title_clean"]}
            for _, r in n[keep].iterrows() for c in r["bond_codes"].split(";") if c.strip()]
    out = pd.DataFrame(rows, columns=["code", "file_ref_id", "posted", "kind", "title_clean"])
    out["posted"] = pd.to_datetime(out["posted"], errors="coerce").dt.date
    return out.dropna(subset=["posted"])


def with_notices(ev, notes, asof=None):
    """credit_event_dates rows + notice_id, notice_date (see credit_event_dates)."""
    n = notes.assign(d=notes["posted"].astype(str), fid=notes["file_ref_id"].astype(str).str.replace(r"\.0$", "", regex=True))
    same = n.groupby(["code", "kind", "d"])["fid"].agg(lambda s: ";".join(dict.fromkeys(s))).to_dict()
    ext = n[n["kind"].eq("extend_notice")].sort_values("d")
    by_code = {c: list(zip(g["d"], g["fid"])) for c, g in ext.groupby("code")}
    oth = n[n["kind"].eq("extend_other")].sort_values("d")          # see term_extension_notices
    by_code_other = {c: list(zip(g["d"], g["fid"])) for c, g in oth.groupby("code")}
    ids, dates = [], []
    used = set()                                 # (bond, notice) already the source of an earlier extension
    for code, date, src in zip(ev["code"], ev["date"], ev["source"]):
        date = str(date)[:10]
        if src == "extended":
            if asof and date > str(asof):        # maturity still ahead: the notice already posted
                lo, hi = "", str(asof)
            else:
                lo = (pd.Timestamp(date) - pd.Timedelta(days=400)).strftime("%Y-%m-%d")
                hi = (pd.Timestamp(date) + pd.Timedelta(days=EXTENSION_MIN_DAYS)).strftime("%Y-%m-%d")
            pool = [x for x in by_code.get(code, []) if (code, x[1]) not in used]
            c = [(d, i) for d, i in pool if lo <= d <= hi]
            if not c:                            # no extension_maturity notice: a term-extension notice (I)
                pool = [x for x in by_code_other.get(code, []) if (code, x[1]) not in used]
                c = [(d, i) for d, i in pool if lo <= d <= hi]
            d, i = (c[-1] if c else ("", ""))
            same_day = [x for dd, x in pool if dd == d] if d else []
            ids.append(";".join(dict.fromkeys(same_day)) if d else "")
            dates.append(d)
            used.update((code, x) for x in same_day)
        else:
            i = same.get((code, src, date), "") or (same.get((code, "extend_other", date), "") if src == UNATTACHED else "")
            ids.append(i)
            dates.append(date if i else "")
    return ev.assign(notice_id=ids, notice_date=dates)


def uncovered_extensions(led, notes, ended, extended_codes=()):
    """Check: bonds with an extension notice (bond_master codes) that the ledger shows no extension for
    (no replaced maturity, no notice counted on a payment, no extend_notice row) and that were not bought back /
    converted in full before the notice. led = payment_ledger.csv as text; notes = load_notices(...) of those bonds;
    ended = {code: date}. Expected: none."""
    led = with_extended(led)
    code = led["bond_code"].map(norm_code)
    has = set(code[led["extended"].eq("True") | pd.to_numeric(led["n_extend_notice"], errors="coerce").gt(0)])
    e = notes[notes["kind"].eq("extend_notice") & ~notes["code"].isin(has)]
    e = e[pd.Series([not ended.get(c) or str(p) <= ended[c] for c, p in zip(e["code"], e["posted"])],
                    index=e.index, dtype=bool)]
    return sorted(set(e["code"]) - set(extended_codes))


# a late notice from this many days before the maturity on is about the principal due then
LATE_PRINCIPAL_DAYS = 7


def late_spells(led, notes):
    """When a bond is in late payment (decided 2026-12-21) -> DataFrame code, kind, start, end (NaT: still late), one row
    per late notice (spells of one bond may overlap). led = payment_ledger.csv (as text), notes = load_notices(...).
      principal  a late notice naming the principal ("gốc"), posted from 7 days before the bond's final maturity
                 (latest in-force principal) on, or one posted from the maturity on that does not name the coupon
                 only ('chưa thanh toán nghĩa vụ trái phiếu tại ngày đến hạn'): late until a notice says it was paid
                 in full (completion, not of the coupon only) on or after it, else still late (HNX ends a bond at its maturity, paid or not).
                 Paid with other assets, in part, 'thanh toán bổ sung' or 'sau khi chậm' (late_update: often one
                 instalment of many), a payment date put off: still late (decided 2026-12-22)
      coupon     any other late notice: late until a payment notice (completion or late_update), or until the next scheduled payment after
                 the notice (coupon or principal, in force) that no late notice is attached to (taken as paid:
                 issuers do not post that a coupon was paid; CTCP Thái Sơn - Long An, coupon 2023-05-26 late,
                 2023-11-26 without a notice)"""
    cols = ["code", "kind", "start", "end"]
    late = notes[notes["kind"].eq("late_notice")]
    if not len(late):
        return pd.DataFrame(columns=cols)
    led = led.assign(code=led["bond_code"].map(norm_code), d=pd.to_datetime(led["scheduled_date"], errors="coerce"),
                     n=pd.to_numeric(led["n_late_notice"], errors="coerce").fillna(0))
    pay = led[led["event_type"].isin(["coupon", "principal"]) & led["in_force"].astype(str).eq("True") & led["d"].notna()]
    final = pay[pay["event_type"].eq("principal")].groupby("code")["d"].max()
    codes = set(late["code"])
    clean = {c: sorted(g) for c, g in pay[pay["n"].eq(0) & pay["code"].isin(codes)].groupby("code")["d"]}
    paid = notes[notes["kind"].isin(["completion", "late_update"]) & notes["code"].isin(codes)]
    paid = paid.assign(posted=pd.to_datetime(paid["posted"]))
    pt = paid["title_clean"].str.lower()         # a completion that names the coupon only says nothing of the principal
    full = paid[paid["kind"].eq("completion") & (pt.str.contains("gốc") | ~pt.str.contains("lãi"))]
    full = {c: sorted(g) for c, g in full.groupby("code")["posted"]}
    paid = {c: sorted(g) for c, g in paid.groupby("code")["posted"]}
    rows = []
    for c, p, t in zip(late["code"], pd.to_datetime(late["posted"]), late["title_clean"].str.lower()):
        mat = final.get(c)
        if mat is not None and (p >= mat - pd.Timedelta(days=LATE_PRINCIPAL_DAYS) if "gốc" in t
                                else p >= mat and "lãi" not in t):
            rows.append((c, "principal", p, next((x for x in full.get(c, []) if x >= p), pd.NaT)))
        else:
            cure = next((x for x in paid.get(c, []) if x >= p), pd.NaT)
            nxt = next((x for x in clean.get(c, []) if x > p), pd.NaT)
            rows.append((c, "coupon", p, min([x for x in (cure, nxt) if pd.notna(x)], default=pd.NaT)))
    return pd.DataFrame(rows, columns=cols)
