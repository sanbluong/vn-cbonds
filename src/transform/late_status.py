"""When a bond is late or paid and the machine cannot tell: one row per bond in the hand-filled data/manual/late_status.csv.

The page shows the state of each bond, so the question is put per bond, and only when news may change what the page says
(decided 2026-12-27):
  paid?   the page says late, and its company posted a payment-completed notice that names no bond
  late?   the page does not say late, and a notice of the bond, or of its company without a bond code, tells of a late
          payment, a payment after a delay or another way of paying
  silent  late on its principal, no notice for 12 months AND no half-yearly payment report ('Báo cáo tình hình thanh
          toán gốc lãi') of its issuer for either of the last two due periods. An issuer that still owes keeps
          filing: 18 of 18 with a recent notice did, 5 of 268 with nothing left did (2026-12-22). A reminder only
  amount  the company reports a payment and its title does not say what was paid, while HNX has recorded no buyback since:
          the principal left may be less than HNX shows (decided 2026-12-30). Asked for a bond not yet due, about the news of
          the last 12 months nobody has read; what is left goes to hnx_corrections.csv ('principal_left <date>'). A reminder only
News that change nothing (a bond already late has another late notice) raise no question.
A notice without a bond code is about the bonds its company names in another payment notice posted within PAIR_MINUTES (HNX
takes the form 'Mẫu 3.2' without a code, next to the irregular notice with one; the scanned forms read held one bond
each); with no such notice every bond the company still owes is asked about.
The answer (status): late, paid, or same = the news change nothing. When later news raise a question again, the machine
adds a question mark to the answer ('late?'), which goes on counting until a person takes the mark away or changes the answer.
Pure: no file access (the step 'track-late-payments' reads and writes the table)."""
import re

import pandas as pd

from src.text import norm_code
from src.transform import news_rules as N
from src.transform.hnx_corrections import POSTED

MACHINE = ["bond_code", "issuer", "maturity_date", "question", "news"]
HAND = ["status", "date", "remaining_bn", "note"]          # a row is done once status is filled in, without AGAIN
COLUMNS = MACHINE + HAND
SAME = "same"
AGAIN = "?"                # after an answer that later news question: 'late?'
STATUSES = ("paid", "late", SAME)
PAID, LATE, SILENT = "page says late: paid?", "page does not say late: late?", "late and silent for 12 months: paid?"
AMOUNT = "HNX shows no repayment: principal left?"
MUST = (PAID, LATE)        # a release waits for these answers
NEWS_SINCE = "2026-12-07 15:50"        # the last news of the first fetch: later ones are new
STILL_LATE_DAYS = 31       # late again within this many days is the same story, not a change of state
LATE_SIGNS = ("payment_late", "payment_late_update", "payment_nonstandard")
# payment news whose title leaves open whether principal was paid ('chậm thanh toán' and 'hoàn thành' do not)
AMOUNT_DETAILS = {"payment_status_other", "payment_cd_template", "payment_partial", "payment_in_kind", "payment_d_update"}
PAIR_MINUTES = 10
SILENT_MONTHS = 12
FILING_MONTHS = 4          # a half-year's report is due by then (the yearly one by 31/03, the half-yearly by 31/08)
PERIOD = re.compile(r"từ \d\d/\d\d/\d{4} đến (\d\d/\d\d/\d{4})")
# titles that say nothing about the debt of the bond they name
NOT_DEBT = {"fin_report", "commitments", "use_of_proceeds", "regulatory_action"}


def read_date(v):
    """A date typed by hand, or as Excel re-writes it (2023-12-11, 2023-12-11, 11-12-23: day first) -> Timestamp or
    None."""
    v = str(v).strip().split(" ")[0]
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", v)
    if m:
        y, mo, d = m.groups()
    else:
        m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d\d)", v)
        if not m:
            return None
        d, mo, y = m.groups()
        y = y if len(y) == 4 else "20" + y
    try:
        return pd.Timestamp(int(y), int(mo), int(d))
    except ValueError:
        return None


def read_bn(v):
    """An amount typed by hand -> VND bn, None when it cannot be read ('1.900' may be 1.9 or 1,900). In bn ('490',
    '490,5', '490.5') or in VND ('490000000000', '490.000.000.000', and '4.90E+11' as Excel saves it): from 1e6 on it
    is VND, no bond is a million bn."""
    v = str(v).strip()
    if re.fullmatch(r"\d{1,3}([.,])\d{3}(\1\d{3})+", v):
        v = re.sub(r"[.,]", "", v)
    if not re.fullmatch(r"\d+([.,]\d{1,2})?|\d([.,]\d+)?[eE][+-]?\d{1,2}", v):
        return None
    x = float(v.replace(",", "."))
    return x / 1e9 if x >= 1e6 else x


def issuer_name(s):
    s = re.sub(r"\(.*?\)", " ", str(s).lower())
    s = re.sub(r"công ty cổ phần|công ty cp", "ctcp", s)
    s = re.sub(r"công ty trách nhiệm hữu hạn|công ty tnhh", "tnhh", s)
    return " ".join(re.sub(r"[\W_]+", " ", s).split())


def due_periods(asof):
    """The last two half-year ends whose payment report is due by asof, oldest first."""
    asof = pd.Timestamp(asof)
    ends = [pd.Timestamp(y, m, d) for y in range(asof.year - 2, asof.year + 1) for m, d in ((6, 30), (12, 31))]
    return [e for e in ends if e + pd.DateOffset(months=FILING_MONTHS) <= asof][-2:]


def evidence(codes, news, master, asof):
    """What the news say of the debt of each code -> DataFrame code, last_notice (time, title), stale. news = news_classified, master = bond_master (as text)."""
    asof = pd.Timestamp(asof)
    issuer = dict(zip(master["bond_code"].map(norm_code), master["issuer"].map(issuer_name)))
    n = news[["file_ref_id", "posted_at", "company_name", "bond_codes", "title_clean", "label", "detail"]].copy()
    n["posted"] = pd.to_datetime(n["posted_at"], errors="coerce")
    n["cs"] = [[norm_code(c) for c in s.split(";") if c.strip()] for s in n["bond_codes"]]
    n["name"] = n["company_name"].map(issuer_name)
    # the news may spell an issuer otherwise than the bond list: a name that posted for one issuer's bonds only is it
    alias = {}
    for name, cs in zip(n["name"], n["cs"]):
        alias.setdefault(name, set()).update(issuer[c] for c in cs if c in issuer)
    known = set(issuer.values())
    alias = {k: (k if k in known else next(iter(v)) if len(v) == 1 else "") for k, v in alias.items()}
    periodic = n["detail"].eq("payment_a_periodic")
    rep = n[periodic].assign(end=lambda d: pd.to_datetime(d["title_clean"].str.extract(PERIOD)[0], format="%d/%m/%Y",
                                                         errors="coerce"),
                             iss=lambda d: d["name"].map(alias))
    last_rep = rep.groupby("iss")["end"].max().to_dict()
    x = n[~periodic & ~n["label"].isin(NOT_DEBT) & n["posted"].notna()].explode("cs").sort_values("posted")
    last = x.drop_duplicates("cs", keep="last").set_index("cs")
    since, due = asof - pd.DateOffset(months=SILENT_MONTHS), due_periods(asof)
    rows = []
    for c in codes:
        q = last.loc[c] if c in last.index else None
        end = last_rep.get(issuer.get(c, ""), pd.NaT)
        silent = q is None or q["posted"] < since
        rows.append((c, "" if q is None else news_text(q["posted"], q["title_clean"]),
                     bool(silent and (pd.isna(end) or end < due[0]))))
    return pd.DataFrame(rows, columns=["code", "last_notice", "stale"])


ITEM = re.compile(r"(?:^| // )(\d{4}-\d\d-\d\d)(?: (\d\d:\d\d))? \|")
SEP = " // "


def news_text(posted, title):
    """One news in the cell 'news': 'YYYY-MM-DD HH:MM | title', what a person needs to find it on HNX."""
    return f"{pd.Timestamp(posted):%Y-%m-%d %H:%M} | {str(title).strip().lstrip('- ')}"


def news_items(text):
    """The cell 'news' -> ['YYYY-MM-DD HH:MM'], oldest first."""
    return [f"{d} {t or '23:59'}" for d, t in ITEM.findall(text)]


def notice_ids(news):
    """{(bond or company, time posted): notice id} of the payment news: the page names the source of a late payment."""
    out = {}
    for r in _signs(news, since=""):
        for key in (*r["codes"], issuer_name(r["company_name"])):
            out.setdefault((key, r["posted_at"][:16]), str(r["file_ref_id"]).removesuffix(".0"))
    return out


def is_waiting(status):
    """No answer yet, or an answer that later news question."""
    return not status.strip() or status.strip().endswith(AGAIN)


def read(table, asof, ids=None):
    """The answers in force -> ({code: {status, date, bn, first, read, not_late}}, errors). first = (notice id, time) of the
    first news the answer rests on (ids = notice_ids(news)), read = time of the last one; not_late = days of notices that
    say nothing late. A row that cannot be read is not used."""
    good, errors = {}, []
    for r in table.fillna("").to_dict("records"):
        cells = [r[c].strip() for c in ("status", "date", "remaining_bn")]
        if not any(cells):
            continue
        waits = is_waiting(cells[0])
        status, date, bn = cells[0].lower().rstrip(AGAIN + " "), read_date(cells[1]), read_bn(cells[2])
        why = ""
        if status not in STATUSES:
            why = f"status '{cells[0]}' is not {', '.join(STATUSES)}"
        elif status == SAME and any(cells[1:]):
            why = "status same takes no date and no remaining_bn (to keep an earlier answer write late or paid again)"
        elif cells[1] and date is None:
            why = f"date '{cells[1]}' cannot be read (write 2023-12-11)"
        elif status == "paid" and date is None:
            why = "status paid needs a date"
        elif date is not None and date > pd.Timestamp(asof):
            why = f"date {date:%Y-%m-%d} is after the data ({asof})"
        elif cells[2] and bn is None:
            why = f"remaining_bn '{cells[2]}' cannot be read (490 or 490.5 in VND bn, or the full VND amount)"
        if why:
            errors.append(f"{r['bond_code']}: {why}")
            continue
        if status == "paid" and bn == 0:
            bn = None                    # nothing left after the payment: says nothing of the debt before it
        items = news_items(r["news"])
        first, last = (items[0], items[-1]) if items else ("", "")
        if waits and items:              # the answer in force was given before these news
            last = f"{pd.Timestamp(first) - pd.Timedelta(minutes=1):%Y-%m-%d %H:%M}"
        code = norm_code(r["bond_code"])
        ids = ids or {}
        notice = ids.get((code, first)) or ids.get((issuer_name(r["issuer"]), first), "")
        good[code] = {"status": "" if status == SAME else status, "date": date, "bn": bn, "first": (notice, first), "read": last,
                      "not_late": sorted({t[:10] for t in items}) if status == SAME and r["question"] == LATE else []}
    return good, errors


def apply(spells, hand, final):
    """late_spells with the hand answers: paid = the principal is late from the maturity (final: {code: date}) to the paid
    date, and was not late when paid by the maturity, and an open coupon spell ends at the paid date; late = still late,
    also when a notice up to its date, or up to the news it rests on, says paid. A spell that starts at a notice found to
    say nothing late goes. The other spells are unchanged."""
    s = spells.copy()
    drop = []
    for i, c, kind, start, end in zip(s.index, s["code"], s["kind"], s["start"], s["end"]):
        h = hand.get(c)
        if not h:
            continue
        read_to = pd.Timestamp(h["read"][:10]) if h.get("read") else pd.NaT
        if f"{start:%Y-%m-%d}" in h.get("not_late", ()):
            drop.append(i)
        elif h["status"] == "late" and kind == "principal":   # a payment notice posted later still ends it
            known = [x for x in (h["date"], read_to) if x is not None and pd.notna(x)]
            if known and pd.notna(end) and end <= max(known):
                s.at[i, "end"] = pd.NaT
        elif h["status"] == "paid" and kind == "principal":
            mat = pd.Timestamp(final[c])
            if h["date"] <= mat:
                drop.append(i)
            else:
                s.at[i, "start"], s.at[i, "end"] = min(start, mat) if h["date"] <= start else start, h["date"]
        elif h["status"] == "paid" and pd.notna(read_to) and start <= read_to and (pd.isna(end) or end > read_to):
            if h["date"] <= start:
                drop.append(i)
            else:
                s.at[i, "end"] = h["date"]
    return s.drop(index=drop)


def found_late(spells, hand):
    """Bonds answered late that no notice makes late when the news was read -> rows of notices for ledger.late_spells,
    dated at the news (none: at the answer's date), so that they follow the rules of every other late notice: a coupon
    late since an earlier payment date is still late on that day. since = the answer's date (none: the first news)."""
    rows = []
    for c, h in hand.items():
        if h["status"] != "late":
            continue
        since = h["date"] if h["date"] is not None else read_date(h["first"][1])
        if since is None:
            continue
        day = max(since, pd.Timestamp(h["read"][:10] or since))
        s = spells[spells["code"].eq(c)]
        if (s["start"].le(day) & (s["end"].isna() | s["end"].gt(day))).any():
            continue
        rows.append({"code": c, "posted": day, "kind": "late_notice", "title_clean": "chậm thanh toán gốc, lãi",
                     "notice_id": h["first"][0], "notice_date": h["first"][1][:10], "since": since})
    return pd.DataFrame(rows, columns=["code", "posted", "kind", "title_clean", "notice_id", "notice_date", "since"])


OUT_COLUMNS = ["code", "kind", "start", "end", "remaining_value", "source", "notice_id", "notice_date"]
NOT_LATE = "not_late"      # kind of a row that cancels the late event of a notice


def periods(spells, hand, final, late_spells=None, notes=None):
    """The table data/interim/late_periods.csv: every late period of every bond after the hand answers; end blank = still
    late, remaining_value = VND still owed after the maturity where it was checked by hand. source: notice; hand (an answer
    changed or confirmed it); found (no notice that names the bond: notice_id, notice_date = the news it was read in).
    late_spells(notes) = the rules of the ledger. Rows of kind not_late hold the notices found by hand to say nothing late."""
    s = apply(spells, hand, final).assign(source="", notice_id="", notice_date="")
    new = found_late(s, hand)
    if len(new):
        both = late_spells(pd.concat([notes, new.drop(columns=["notice_id", "notice_date", "since"])], ignore_index=True))
        add = both.merge(new.assign(start=pd.to_datetime(new["posted"]))[["code", "start", "notice_id", "notice_date", "since"]],
                         on=["code", "start"]).drop_duplicates(["code", "start"])
        add = add.assign(start=add["since"]).drop(columns="since")
        s = pd.concat([s, add.assign(source="found")], ignore_index=True)
    owed = s["kind"].eq("principal") & s["code"].isin([c for c, h in hand.items() if h["status"]])
    s = s.assign(start=s["start"].dt.strftime("%Y-%m-%d"), end=pd.to_datetime(s["end"]).dt.strftime("%Y-%m-%d").fillna(""),
                 remaining_value=[str(round(hand[c]["bn"] * 1e9)) if x and hand[c]["bn"] is not None else ""
                                  for c, x in zip(s["code"], owed)],
                 source=[x or ("hand" if o else "notice") for x, o in zip(s["source"], owed)])
    cancel = [{**dict.fromkeys(OUT_COLUMNS, ""), "code": c, "kind": NOT_LATE, "start": d, "end": d, "source": "hand"}
              for c, h in hand.items() for d in h["not_late"]]
    return pd.concat([s, pd.DataFrame(cancel, columns=OUT_COLUMNS)], ignore_index=True)[OUT_COLUMNS]


def with_answers(events, late):
    """Credit events of the ledger (credit_event_dates) with the answers of late_periods.csv: a late payment found by hand
    is an event at its start, a notice found to say nothing late is none."""
    cancel = set(late.loc[late["kind"].eq(NOT_LATE), ["code", "start"]].itertuples(index=False, name=None))
    day = events["date"].astype(str).str[:10]
    is_late = events["kind"].eq("late")
    out = events[~(is_late & pd.Series([k in cancel for k in zip(events["code"], day)], index=events.index, dtype=bool))]
    have = set(zip(events.loc[is_late, "code"], day[is_late]))
    new = [{"code": r["code"], "kind": "late", "date": r["start"], "source": "late_status", "notice_id": r["notice_id"],
            "notice_date": r["notice_date"], "date_basis": "notice"}
           for r in late[late["source"].eq("found")].to_dict("records") if (r["code"], r["start"]) not in have]
    if not new:
        return out
    return pd.concat([out, pd.DataFrame(new)], ignore_index=True)[list(events.columns)].fillna("") \
        .sort_values(["code", "date", "kind"]).reset_index(drop=True)


def _signs(news, since=NEWS_SINCE):
    """Payment news after since, oldest first: dicts of news_classified with sign = late / paid, codes = the bonds it is
    about (named, or paired by time) and named = the notice itself has a bond code."""
    n = news[news["repost_same_day"].astype(str).ne("True") & news["posted_at"].ne("")].sort_values("posted_at")
    rows, by_company = [], {}
    for r in n.to_dict("records"):
        late = r["label"] in LATE_SIGNS or N.why_check(r["title_clean"], r["label"], r["detail"]).startswith("late-payment words")
        if late or r["label"] == "payment_completion":
            codes = [norm_code(c) for c in r["bond_codes"].split(";") if c.strip()]
            r = {**r, "sign": "late" if late else "paid", "codes": codes, "named": bool(codes),
                 "text": news_text(r["posted_at"], r["title_clean"])}
            rows.append(r)
            if codes:
                by_company.setdefault(issuer_name(r["company_name"]), []).append((pd.Timestamp(r["posted_at"]), codes))
    for r in rows:
        if r["posted_at"] <= since:
            continue
        if not r["named"]:
            t, near = pd.Timestamp(r["posted_at"]), pd.Timedelta(minutes=PAIR_MINUTES)
            r["codes"] = sorted({c for x, cs in by_company.get(issuer_name(r["company_name"]), []) if abs(x - t) <= near
                                 for c in cs})
        yield r


def _company_bonds(master):
    """{issuer name: [(code, issue date, still owes)]}"""
    bonds = {}
    for r in master.to_dict("records"):
        bonds.setdefault(issuer_name(r["issuer"]), []).append((norm_code(r["bond_code"]), r["issue_date"],
                                                               r["outstanding_value"] not in ("", "0")))
    return bonds


def principal_questions(news, master, buybacks, since, asof):
    """{code: [news]}: payment news that leave open whether principal was paid (AMOUNT_DETAILS), of the last SILENT_MONTHS
    and after since(code), on bonds not yet due for which HNX posted no buyback on the day of the news or later.
    buybacks = the repurchase table as text."""
    due = master["new_maturity_date"].where(master["new_maturity_date"].ne(""), master["maturity_date"])
    live = {norm_code(c) for c, v, d in zip(master["bond_code"], master["outstanding_value"], due)
            if v not in ("", "0") and d > asof}
    own = buybacks[buybacks["status"].ne("Hết hiệu lực")]
    posted = pd.to_datetime(own[POSTED], format="%d-%m-%Y", errors="coerce")
    recorded = posted.groupby(own["bond_code"].map(norm_code)).max().to_dict()
    bonds = _company_bonds(master)
    asked = {}
    for r in _signs(news, since=f"{pd.Timestamp(asof) - pd.DateOffset(months=SILENT_MONTHS):%Y-%m-%d}"):
        if r["detail"] not in AMOUNT_DETAILS:
            continue
        day = r["posted_at"][:10]
        of_company = [c for c, issued, _ in bonds.get(issuer_name(r["company_name"]), []) if issued <= day]
        for c in r["codes"] or of_company:
            if c in live and r["posted_at"] > since(c) and not recorded.get(c, pd.NaT) >= pd.Timestamp(day):
                asked.setdefault(c, []).append(r["text"])
    return asked


def questions(news, late, master, since):
    """{code: (question, [news])} from the news after since(code). late = late periods in force (start, end as dates)."""
    spans, bonds = {}, _company_bonds(master)
    for c, a, b in zip(late["code"], late["start"], late["end"]):
        spans.setdefault(c, []).append((a, b))

    def is_late(c, day):
        """Late the day before, or until less than STILL_LATE_DAYS before."""
        day = pd.Timestamp(day) - pd.Timedelta(days=1)
        return any(a <= day and (pd.isna(b) or b >= day - pd.Timedelta(days=STILL_LATE_DAYS)) for a, b in spans.get(c, []))
    asked = {}
    for r in _signs(news):
        day = r["posted_at"][:10]
        of_company = [c for c, issued, owes in bonds.get(issuer_name(r["company_name"]), [])
                      if owes and issued <= day or is_late(c, day)]
        for c in r["codes"] or of_company:
            if r["posted_at"] <= since(c):
                continue
            q = LATE if r["sign"] == "late" and not is_late(c, day) else \
                PAID if r["sign"] == "paid" and not r["named"] and is_late(c, day) else ""
            old, texts = asked.get(c, ("", []))
            if q or old:
                asked[c] = (LATE if LATE in (q, old) else PAID, texts + [r["text"]])
    return asked


def as_table(table):
    """late_status.csv as read (None = no file) -> COLUMNS, as text."""
    if table is None:
        return pd.DataFrame(columns=COLUMNS)
    return table.reindex(columns=COLUMNS).fillna("").astype(str)


def with_dates(late):
    """late_periods.csv as text -> start and end as dates (blank end = NaT)."""
    return late.assign(start=pd.to_datetime(late["start"]), end=pd.to_datetime(late["end"].replace("", None)))


def ask(table, late, news, master, buybacks, asof):
    """table (late_status.csv as text, None = no file) after the news: rows answered before that later news question wait
    again, new rows for bonds not in it, unanswered rows nobody asks about any more leave. late = late periods in force,
    with start and end as dates; buybacks = the repurchase table.
    -> (table in COLUMNS, bonds still late on an answer more than SILENT_MONTHS old)"""
    t = as_table(table)
    late = late[late["kind"].ne(NOT_LATE)]
    good, _ = read(t, asof)
    asked = questions(news, late, master, lambda c: max(NEWS_SINCE, good[c]["read"]) if c in good else NEWS_SINCE)
    left = principal_questions(news, master, buybacks, lambda c: good[c]["read"] if c in good else "", asof)
    asked = {**{c: (AMOUNT, texts) for c, texts in left.items()}, **asked}         # who reads for 'late?' sees the amount too
    open_ = sorted(set(late.loc[late["kind"].eq("principal") & late["end"].isna(), "code"]))
    ev = evidence(open_, news, master, asof)
    silent = dict(ev.loc[ev["stale"].astype(bool), ["code", "last_notice"]].itertuples(index=False, name=None))
    rows, have = [], set()
    for r in t.to_dict("records"):
        c = norm_code(r["bond_code"])
        q = asked.get(c)
        if q:
            status, texts = r["status"].strip(), q[1]
            if status.lower().startswith(SAME) and r["question"] != AMOUNT:
                # the notices found to say nothing late stay in the row, under the question they answer
                texts = list(dict.fromkeys(r["news"].split(SEP) + texts))
                q = (r["question"] if q[0] == AMOUNT else q[0], texts)
            if not is_waiting(status):
                first = good[c]["first"][1] if c in good else ""
                r = {**r, "status": status.lower() + AGAIN,  # a late answer without a date began at its first news
                     "date": r["date"] or (first[:10] if status.lower() == "late" else "")}
            r = {**r, "question": q[0], "news": SEP.join(t for t in texts if t)}
        elif is_waiting(r["status"]):
            if r["status"].strip():
                r = {**r, "status": r["status"].strip().rstrip(AGAIN)}
            elif c in silent:
                r = {**r, "question": SILENT, "news": silent[c]}
            elif not r["note"].strip() and not r["date"].strip() and not r["remaining_bn"].strip():
                continue
        have.add(c)
        rows.append(r)
    m = master.assign(code=master["bond_code"].map(norm_code)).drop_duplicates("code").set_index("code")
    new = [(c, *q) for c, q in asked.items() if c not in have] \
        + [(c, SILENT, [x]) for c, x in silent.items() if c not in have and c not in asked]
    for c, q, texts in sorted(new, key=lambda x: (x[1] == SILENT, m.at[x[0], "issuer"] if x[0] in m.index else "", x[0])):
        b = m.loc[c] if c in m.index else {"bond_code": c, "issuer": "", "maturity_date": "", "new_maturity_date": ""}
        rows.append({**dict.fromkeys(COLUMNS, ""), "bond_code": b["bond_code"], "issuer": b["issuer"],
                     "maturity_date": b["new_maturity_date"] or b["maturity_date"], "question": q, "news": SEP.join(texts)})
    old = pd.Timestamp(asof) - pd.DateOffset(months=SILENT_MONTHS)
    again = [c for c, h in good.items() if c in silent and h["status"] == "late" and h["date"] is not None and h["date"] < old]
    return pd.DataFrame(rows, columns=COLUMNS).astype(str), again


def waiting(table):
    """Rows nobody has answered yet, or whose answer later news question."""
    return table[table["status"].map(is_waiting).astype(bool) & table["question"].ne("")]


def not_due_with_amount(table, master):
    """Late bonds HNX still lists as outstanding whose row has a remaining_bn: the page takes their value from HNX."""
    live = {norm_code(c) for c, v in zip(master["bond_code"], master["outstanding_value"]) if v not in ("", "0")}
    late = table["status"].str.strip().str.lower().str.startswith("late") & table["remaining_bn"].str.strip().ne("")
    return [c for c in table.loc[late, "bond_code"] if norm_code(c) in live]


def to_do(table):
    """The bonds a person still has to answer, as text: per company and question the bonds, then the news to read."""
    must = waiting(table)
    must = must[must["question"].isin(MUST)]
    lines = []
    for (issuer, question, news), g in must.groupby(["issuer", "question", "news"], sort=False):
        lines += [f"{issuer}: {', '.join(g['bond_code'])}", f"    {question}"] + [f"    {x}" for x in news.split(SEP)]
    return lines
