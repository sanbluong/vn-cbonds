"""Descriptive tables of the payment ledger -> output/payment_summary.md."""
import pandas as pd

from src.report.dashboard_data import SECT, SECTORS


def pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "-"


def md(df):
    cols = [str(c) for c in df.columns]
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        out.append("| " + " | ".join(str(v) for v in r.values) + " |")
    return "\n".join(out)


def summary(led, bonds, notes, unmapped, asof):
    """The markdown text of output/payment_summary.md."""
    L = []
    p = led[led["due_passed"] & led["outstanding"]].copy()
    p["year"] = pd.to_datetime(p["scheduled_date"]).dt.year
    L.append(f"# Payments due and credit events (data to {asof})\n")
    L.append("Written by `python run.py build-payment-ledger`. One payment = one coupon or principal of one bond. A payment has a "
             "credit event (`credit_event`) when the principal was extended instead of repaid, when a late-payment notice was "
             "posted (`late_notice`), or when a later payment after a delay was reported (`late_update`). `late_status` "
             "(payment reports filed as late) is counted apart, because these reports also cover payments made on time.\n")
    nm = len(notes)
    um = pd.Series([u[1] for u in unmapped]).value_counts().to_dict() if unmapped else {}
    reasons = "; ".join(f"{k}: {n}" for k, n in um.items()) or "none"
    L.append(f"Notices that name a bond and were matched to a payment: {nm - len(unmapped):,} of {nm:,}. "
             f"Not matched, by reason: {reasons}.\n")

    # 1. by year
    y = p.groupby("year").agg(
        payments=("bond_code", "size"), bonds=("code", "nunique"),
        extended=("extended", "sum"), late_notice=("n_late_notice", lambda x: (x > 0).sum()),
        late_update=("n_late_update", lambda x: (x > 0).sum()),
        late_status=("n_late_status", lambda x: (x > 0).sum()),
        credit_event=("credit_event", "sum")).reset_index()
    y["credit_event_rate"] = [pct(a, b) for a, b in zip(y["credit_event"], y["payments"])]
    # concentration: a few issuers extend whole series of bonds at once
    top = (led[led["credit_event"]].groupby("issuer")["code"].nunique()
           .sort_values(ascending=False).head(5).index)
    q5 = p[~p["issuer"].isin(top)].groupby("year").agg(
        payments_x=("bond_code", "size"), credit_event_x=("credit_event", "sum")).reset_index()
    y = y.merge(q5, on="year", how="left")
    y["rate_excl_top5_issuers"] = [pct(a, b) for a, b in zip(y["credit_event_x"], y["payments_x"])]
    y = y.drop(columns=["payments_x", "credit_event_x"])
    L.append("## 1. Payments due, by year\n")
    L.append("`rate_excl_top5_issuers` leaves out the five issuers with the most bonds in a credit event "
             f"({'; '.join(top)}).\n")
    L.append(md(y[y["year"] >= 2019]) + "\n")

    # 2. bond-year: share of outstanding bonds with a FIRST credit event in the year
    b = bonds.dropna(subset=["issue_date"]).copy()
    b["iss"] = pd.to_datetime(b["issue_date"]).dt.year
    b["mat"] = pd.to_datetime(b["maturity_date"]).dt.year
    b["ev"] = pd.to_datetime(b["first_credit_event"]).dt.year
    rows = []
    for yr in range(2019, asof.year + 1):
        at_risk = b[(b["iss"] <= yr) & (b["mat"] >= yr) & (b["ev"].isna() | (b["ev"] >= yr))]
        new = (at_risk["ev"] == yr).sum()
        rows.append({"year": yr, "bonds_at_risk": len(at_risk), "first_credit_event": int(new),
                     "rate": pct(new, len(at_risk))})
    L.append("## 2. Bonds with their FIRST credit event in the year\n")
    L.append("`bonds_at_risk` = bonds outstanding at some time in the year without an earlier credit event.\n")
    L.append(md(pd.DataFrame(rows)) + "\n")

    # 3. by sector (payments due 2023+)
    q = p[p["year"] >= 2023].copy()
    q["sector"] = q["sector"].map(SECT).map(dict(enumerate(SECTORS))).fillna(SECTORS[-1])
    sct = q.groupby("sector").agg(payments=("bond_code", "size"), bonds=("code", "nunique"),
                                  credit_event=("credit_event", "sum")).reset_index()
    sct["rate"] = [pct(a, b) for a, b in zip(sct["credit_event"], sct["payments"])]
    sct = sct.sort_values("payments", ascending=False)
    L.append("## 3. By sector (payments due from 2023)\n")
    L.append(md(sct) + "\n")

    # 4. by bond-level first event kind and top issuers
    k = bonds["first_credit_event_kind"].value_counts().rename_axis("first_event").reset_index()
    L.append("## 4. Bonds with at least one credit event\n")
    L.append(f"{bonds['first_credit_event'].notna().sum():,} of {len(bonds):,} bonds.\n")
    L.append(md(k) + "\n")
    iss = led[led["credit_event"]].groupby("issuer").agg(
        bonds=("code", "nunique"), events=("credit_event", "sum")).reset_index()
    iss = iss.sort_values(["bonds", "events"], ascending=False).head(15)
    L.append("### Issuers with the most bonds in a credit event\n")
    L.append(md(iss) + "\n")

    with_coupon = set(led.loc[led["event_type"].eq("coupon"), "code"])
    principal_only = set(led.loc[led["event_type"].eq("principal"), "code"]) - with_coupon
    L.append("## Limits\n")
    L.append("- Notices exist only from February 2021, and the disclosure duty changed with Decree 65/2022, Circular 76/2024 and "
             "Circular 138/2026, so rates before 2023 cannot be compared with later ones.\n"
             "- Notice labels are read from the titles (`src/transform/news_rules.py`), not from the attached documents.\n"
             "- A notice without a bond code is not matched. One notice counts for the nearest payment only: later payments of a "
             "bond in default that have no notice of their own are not counted.\n"
             f"- {len(principal_only)} bonds have no coupon calendar (principal rows only).\n")
    return "\n".join(L)
