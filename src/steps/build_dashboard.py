"""Step 'build-dashboard': the market dashboard, one self-contained HTML page in English (VND, HNX data only).
Data in src/report/dashboard_data.py; page template and Chart.js in src/report/.

Input : data/final/private_bond_master.csv, private_bond_month.parquet, payment_ledger.csv (dates of the credit events),
        data/interim/news_classified.csv (titles of late-payment notices), raw/manifest.csv (date of the HNX data = the last bond list fetch)
        data/final/public_bond_master.csv, market_bond_month.parquet, data/qa/market_overlap.csv (the Market
        selector: public offerings, whole market; left out when missing), vsdc_bond_list.csv (date of the VSDC data),
        data/interim/late_periods.csv when each bond was late, and what it still owes (step 'track-late-payments')
Output: output/dashboard.html     the page (data inside, opens offline)
        data/qa/dashboard_kpis.json     its headline numbers, private placements (checked by the self-test)
Each market view carries the date of its own source. The whole market has no total when HNX and VSDC were read
in different months (src/transform/quality_rules.py market_total_allowed): its view then says why instead of showing numbers.
The step fails when the page's outstanding or live bonds differ from bond_master.

Usage:  python run.py build-dashboard
"""
from src import paths as P
from src.step import Step

STEP = Step("build-dashboard",
            inputs=(P.BOND_MASTER, P.BOND_MONTH, P.LEDGER, P.NEWS_CLASSIFIED, P.RAW_MANIFEST, P.DASHBOARD_TEMPLATE, P.DASHBOARD_CHARTJS,
                    P.PUBLIC_BOND_MASTER, P.MARKET_BOND_MONTH, P.MARKET_OVERLAP, P.VSDC_BOND_LIST, P.LATE_PERIODS,
                    *P.HNX_CLEAN["bond_list"]),
            outputs=(P.DASHBOARD, P.DASHBOARD_KPIS))


def market_views(m, events, late, asof, spells, owed):
    """{"public": out, "all": out} for the page's Market selector (public bonds: VSDC + VBMA; all: + HNX), or {} when
    the public tables are missing. asof = date of the HNX data; "public" is as of the VSDC date, "all" as of the later
    of the two, or {"disabled": True, "reason", "asof_sources"} when the total may not be shown.
    The private view is built as before and does not depend on this."""
    import os
    from datetime import date

    import pandas as pd

    from src.io.tables import read_csv
    from src.report import dashboard_data
    from src.transform.bond_month import with_master
    from src.transform.public_market import pulse_master
    from src.transform.quality_rules import market_total_allowed
    if not (os.path.exists(P.MARKET_BOND_MONTH) and os.path.exists(P.PUBLIC_BOND_MASTER)):
        return {}
    mk = pd.read_parquet(P.MARKET_BOND_MONTH)
    pub = mk[mk["segment"].eq("public")].drop(columns="segment")
    vsdc_day = read_csv(P.VSDC_BOND_LIST)["fetched_on"].iloc[0]
    drop = set(read_csv(P.MARKET_OVERLAP)["bond_code"])
    pm = pulse_master(read_csv(P.PUBLIC_BOND_MASTER), pub, drop=drop, hnx_master=m)
    no_ev = events.iloc[:0]
    no_late = late.iloc[:0]
    both = {"hnx": asof, "vsdc": vsdc_day}
    bp = with_master(pub, pm)
    no_data = set(pm["bond_code"])               # neither VSDC nor VBMA gives credit events
    public = dashboard_data.build(pm, bp, no_ev, no_late, vsdc_day, no_events=no_data)
    public.update(asof_sources={"vsdc": vsdc_day})
    cross_check("public", public, pm, bp)
    allowed, reason = market_total_allowed(date.fromisoformat(asof), date.fromisoformat(vsdc_day))
    if not allowed:
        return {"public": public, "all": {"disabled": True, "reason": reason, "asof_sources": both}}
    m_all = pd.concat([m, pm.astype({c: str for c in ("initial_issued_rate", "tenor_original", "rate_margin")})],
                      ignore_index=True).fillna("")
    for c in ("issued_value", "outstanding_value", "face_value"):
        m_all[c] = m_all[c].astype("int64")
    b_all = with_master(mk.drop(columns="segment"), m_all)
    whole = dashboard_data.build(m_all, b_all, events, late, max(both.values()), spells, no_events=no_data, owed=owed,
                        private_asof=asof)
    whole.update(asof_sources=both)
    cross_check("all", whole, m_all, b_all)
    return {"public": public, "all": whole}


def cross_check(view, out, master, months):
    from src.report import dashboard_data
    errors = dashboard_data.check(out, master, months)
    if errors:
        raise SystemExit(f"dashboard cross-check FAILED ({view}):\n  " + "\n  ".join(errors))


def main():
    import json
    import os
    import sys

    import pandas as pd

    from src.text import norm_code
    from src.io.manifest import snapshot_date
    from src.io.tables import read_csv, write_text
    from src.report import dashboard_data
    from src.transform.late_status import NOT_LATE, with_answers
    from src.transform.payment_ledger import credit_event_dates, load_notices, term_extension_notices
    from src.transform.hnx_columns import in_english
    from src.transform.hnx_corrections import below_hnx

    m = read_csv(P.BOND_MASTER)
    news, led = read_csv(P.NEWS_CLASSIFIED), read_csv(P.LEDGER)
    notes = load_notices(news)
    asof = snapshot_date("bond_list").isoformat()
    events = credit_event_dates(led, pd.concat([notes, term_extension_notices(news)]), asof)
    late = notes[notes["kind"].isin(["late_notice", "late_update"])]
    from src.transform.bond_month import with_master
    bm = with_master(pd.read_parquet(P.BOND_MONTH), m)
    spells = read_csv(P.LATE_PERIODS)
    events = with_answers(events, spells)
    spells = spells[spells["kind"].ne(NOT_LATE)]
    owed = {c: float(v) for c, v in zip(spells["code"], spells["remaining_value"]) if v}
    out = dashboard_data.build(m, bm, events, late, asof, spells, owed=owed)
    out["asof_sources"] = {"hnx": asof}
    errors = dashboard_data.check(out, m, bm)
    if errors:
        sys.exit("dashboard cross-check FAILED:\n  " + "\n  ".join(errors))
    with open(P.DASHBOARD_TEMPLATE, encoding="utf-8") as f:
        page = f.read()
    with open(P.DASHBOARD_CHARTJS, encoding="utf-8") as f:
        chart_js = f.read()
    views = market_views(m, events, late, asof, spells, owed)
    whole = views.get("all", {"disabled": True})
    errors = dashboard_data.event_errors(events, spells, m["bond_code"].map(norm_code), out,
                                None if whole.get("disabled") else whole)
    if errors:
        sys.exit("dashboard credit-event check FAILED:\n  " + "\n  ".join(errors))
    write_text(P.DASHBOARD, dashboard_data.render(page, chart_js, out, views))
    k = dashboard_data.summary(out)
    n, less = below_hnx(in_english(read_csv(P.BOND_LIST)), read_csv(P.BOND_LIST_CLEAN))
    k.update(company_reported_bonds=n, below_hnx_bn=round(less, 1))      # for the self-test: not in the page
    write_text(P.DASHBOARD_KPIS, json.dumps(k, indent=1, ensure_ascii=False))
    print(f"-> {P.rel(P.DASHBOARD)} ({os.path.getsize(P.DASHBOARD) / 1e6:.1f} MB, as of {out['asof']})")
    print(f"outstanding {k['outstanding_bn']:,.0f} bn VND, {k['bonds_outstanding']} bonds, "
          f"{k['issuers_listed']} issuers; cross-check vs bond_master OK")
    for name, o in views.items():
        if o.get("disabled"):
            print(f"  market view '{name}': NO TOTAL, {o['reason']} {o['asof_sources']}")
            continue
        kk = dashboard_data.summary(o)
        print(f"  market view '{name}': as of {o['asof']}, outstanding {kk['outstanding_bn']:,.0f} bn VND, "
              f"{kk['bonds_outstanding']} bonds")
    if not views:
        print("  market views not built: no public tables (run the public steps)")


if __name__ == "__main__":
    main()
