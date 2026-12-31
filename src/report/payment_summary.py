"""Descriptive tables of the payment ledger -> output/payment_summary.md."""
import pandas as pd

from src.report.dashboard_data import SECT, SECTORS

HEADERS = {     # column of the tables below -> heading in the file
    "year": "Year", "payments": "Payments due", "bonds": "Bonds", "extended": "Extended", "late_notice": "Late",
    "late_update": "Paid after a delay", "pay_change": "Method changed", "credit_event": "With a credit event",
    "credit_event_rate": "Rate", "rate_excl_top5_issuers": "Rate without the top 5 issuers", "late_status": "General reports",
    "bonds_at_risk": "Bonds at risk", "first_credit_event": "First credit event", "rate": "Rate", "sector": "Sector",
    "first_event": "First event", "count": "Bonds", "issuer": "Issuer", "events": "Payments with a credit event"}
EVENTS = {"extended": "Extension", "late_notice": "Late payment", "late_update": "Payment after a delay",
          "pay_change": "Change of payment method"}
UNMATCHED = {"no_payment_in_window": "no payment due near the notice", "bond_not_in_schedule": "bond has no payment calendar"}


def pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "-"


def md(df):
    cols = [HEADERS.get(c, str(c)) for c in df.columns]
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.astype(object).iterrows():
        out.append("| " + " | ".join(f"{v:,}" if isinstance(v, int) and c != "year" else str(v) for c, v in r.items()) + " |")
    return "\n".join(out)


def summary(led, bonds, notes, unmapped, asof):
    """The markdown text of output/payment_summary.md."""
    L = []
    p = led[led["due_passed"] & led["outstanding"]].copy()
    p["year"] = pd.to_datetime(p["scheduled_date"]).dt.year
    p["extended"] = p["extended"] | (p["n_extend_notice"] > 0)      # as in credit_event: the notice alone counts too
    L.append(f"# Payments due and credit events (data to {asof})\n")
    L.append("Private placements only. Written by `python run.py build-payment-ledger`. One payment = one coupon or principal of one "
             "bond. A payment has a credit event when:\n\n"
             "- the bond was **extended**, or a notice announced an extension;\n"
             "- a notice says it was **late**, or was **paid after a delay**;\n"
             "- the **payment method was changed**, for example to property instead of cash.\n\n"
             "One payment can have several of these. **General reports** on the payment situation are counted apart and are not a "
             "credit event, because they also cover payments made on time.\n")
    nm = len(notes)
    um = pd.Series([u[1] for u in unmapped]).value_counts().to_dict() if unmapped else {}
    reasons = "; ".join(f"{UNMATCHED.get(k, k)} ({n:,})" for k, n in um.items()) or "none"
    L.append(f"Notices that name a bond and were matched to a payment: {nm - len(unmapped):,} of {nm:,}. "
             f"Not matched: {reasons}.\n")

    # 1. by year
    y = p.groupby("year").agg(
        payments=("bond_code", "size"), bonds=("code", "nunique"),
        extended=("extended", "sum"), late_notice=("n_late_notice", lambda x: (x > 0).sum()),
        late_update=("n_late_update", lambda x: (x > 0).sum()),
        pay_change=("n_pay_change", lambda x: (x > 0).sum()),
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
    y["late_status"] = y["year"].map(p[p["n_late_status"] > 0].groupby("year").size()).fillna(0).astype(int)
    L.append("## 1. Payments due, by year\n")
    L.append("A few issuers extend whole series of bonds at once. The last rate leaves out the five issuers with the most bonds in a "
             f"credit event: {'; '.join(top)}.\n")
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
    L.append("## 2. Bonds with their first credit event in the year\n")
    L.append("Bonds at risk = bonds outstanding at some time in the year without an earlier credit event.\n")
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
    k["first_event"] = k["first_event"].map(EVENTS).fillna(k["first_event"])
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
