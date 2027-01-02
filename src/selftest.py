"""selftest: key results of the offline pipeline compared with data/qa/expected_results.json.

    python run.py selftest            # compare (exit 1 if a metric differs or a hard limit fails)
    python run.py selftest --record   # record the current results as expected (say why in the commit message)
    python run.py selftest --hard     # the hard limits only (new data always differs from the recorded results)
"""
import json
import os
import sys

from src import paths

P = paths
BREAK_LIMIT = 0.005   # per month, |breaks| / closing outstanding (VND)


def metrics():
    """Key results of the offline pipeline, compared by selftest (counts, not file bytes)."""
    import pandas as pd
    from src.io.manifest import snapshot_date
    from src.io.tables import read_csv as rd
    m = {}
    asof = snapshot_date("bond_list")
    nc = rd(P.NEWS_CLASSIFIED)
    m["news_classified.rows"] = len(nc)
    m["news_classified.labels"] = nc["label"].value_counts().to_dict()
    th = rd(P.TERMS_HISTORY)
    m["terms_history.changes"] = th["change"].value_counts().to_dict()
    led = rd(P.LEDGER)
    m["payment_ledger.rows"] = len(led)
    m["payment_ledger.by_event"] = {f"{e}|{f}": int(n) for (e, f), n in
                            led.groupby(["event_type", "in_force"]).size().items()}
    m["payment_ledger.credit_events"] = int(led["credit_event"].eq("True").sum())
    from src.transform.payment_ledger import first_credit_events
    m["payment_ledger.bonds_with_credit_event"] = len(first_credit_events(led)[0])
    em = rd(P.ISSUER_MAP)
    m["issuer_map.rows"] = len(em)
    iss = em.drop_duplicates(["group_id", "company_name"])
    m["issuer_map.multi_company_groups"] = int((iss["group_id"].value_counts() > 1).sum())
    bm = rd(P.BOND_MASTER)
    m["bond_master.rows"] = len(bm)
    m["bond_master.outstanding_bonds"] = int(bm["outstanding_value"].astype("int64").gt(0).sum())
    m["bond_master.outstanding_value_by_currency"] = {
        c: int(v) for c, v in bm.assign(v=bm["outstanding_value"].astype(int)).groupby("currency")["v"].sum().items()}
    m["bond_master.groups"] = int(bm.loc[bm["group_name"].ne(""), "group_name"].nunique())
    if os.path.exists(P.HNX_CORRECTIONS):
        from src.transform.hnx_columns import in_english
        from src.transform.hnx_corrections import states
        tables = {name: in_english(rd(src)) for name, (src, _) in P.HNX_CLEAN.items()}
        m["hnx_corrections.state"] = states(rd(P.HNX_CORRECTIONS), tables).value_counts().to_dict()
    m["bond_master.rate_type"] = bm["rate_type"].replace("", "none").value_counts().to_dict()
    m["bond_master.columns"] = len(bm.columns)
    m["bond_master.maturity_change"] = bm["maturity_change"].replace("", "none").value_counts().to_dict()
    from src.transform.bond_month import with_master
    bmo = with_master(pd.read_parquet(P.BOND_MONTH), bm)
    m["bond_month.rows"] = len(bmo)
    m["bond_month.months"] = int(bmo["month"].nunique())
    now = bmo[bmo["month"].eq(f"{asof:%Y-%m}")]   # as-of month
    m["bond_month.asof_value_by_currency"] = {c: int(v) for c, v in now.groupby("currency")["closing_value"].sum().items()}
    m["bond_month.status_asof"] = now["status"].value_counts().to_dict()
    m["bond_month.issue_source"] = bmo.drop_duplicates("bond_code")["issue_source"].value_counts().to_dict()
    m["rollforward_breaks.by_reason"] = rd(P.ROLLFORWARD_BREAKS)["reason"].value_counts().to_dict()
    rc = rd(P.CHECK_STOCK_FLOW)
    m["check_stock_flow.reason"] = rc["recon_reason"].replace("", "flag_only").value_counts().to_dict()
    m["check_stock_flow.reconciled"] = len(bm) - int(rc["recon_reason"].ne("").sum())
    m["check_stock_flow.invariant_flags"] = {f: int(rc["invariant_flags"].str.contains(f).sum()) for f in
                                              ("outstanding_gt_issued", "issue_not_before_maturity",
                                               "retired_but_outstanding", "duplicate_code", "invalid_face_value",
                                              "repurchase_chain_break", "repurchased_gt_issued",
                                              "code_year_not_maturity", "buyback_after_maturity")}
    from src.steps.check_tables import uncovered_extension_bonds    # check C (the step check-tables fails when it is not 0)
    m["check.uncovered_extension_bonds"] = len(uncovered_extension_bonds(asof, bm, th, led, nc))
    m["dashboard.kpis"] = json.load(open(P.DASHBOARD_KPIS, encoding="utf-8"))
    return json.loads(json.dumps(m, sort_keys=True, default=int))


def hard_checks():
    """Limits that fail selftest whatever was recorded: roll-forward breaks and the as-of month."""
    import pandas as pd
    from src.io.manifest import snapshot_date
    from src.io.tables import read_csv
    bad = []
    from src.transform.bond_month import with_master
    master = read_csv(P.BOND_MASTER)
    bm = with_master(pd.read_parquet(P.BOND_MONTH), master)
    v = bm[bm["currency"].eq("VND")].assign(a=lambda d: d["break_value"].abs())
    g = v.groupby("month").agg(a=("a", "sum"), c=("closing_value", "sum"))
    share = (g["a"] / g["c"].where(g["c"] > 0)).fillna(0)
    over = share[share > BREAK_LIMIT]
    print(f"roll-forward breaks: worst month {share.idxmax()} {share.max():.3%} of outstanding "
          f"(limit {BREAK_LIMIT:.1%})")
    if len(over):
        bad.append(f"breaks above {BREAK_LIMIT:.1%} of outstanding in {len(over)} months: "
                   + ", ".join(f"{k} {x:.2%}" for k, x in over.head(5).items()))
    last = bm[bm["month"].eq(f"{snapshot_date('bond_list'):%Y-%m}")].groupby("bond_code")["closing_value"].sum()
    want = master.set_index("bond_code")["outstanding_value"].astype("int64")
    if not last.reindex(want.index).fillna(0).astype("int64").equals(want):
        bad.append("bond_month as-of month differs from bond_master")
    return bad


def public_metrics():
    """Key results of the public-bond part (data/qa/public_expected_results.json); None before its first build.
    Kept apart from expected_results.json so that the HNX file never changes for the public part."""
    if not os.path.exists(P.PUBLIC_BOND_MASTER):
        return None
    import pandas as pd
    from src.io.tables import read_csv as rd
    det, lk, ms = rd(P.VSDC_BOND_DETAIL), rd(P.PUBLIC_MATCH), rd(P.PUBLIC_BOND_MASTER)
    mo, hd = rd(P.VBMA_MONTHLY), rd(P.VBMA_MONTHLY_HEADLINE)
    from src.transform.public_match import EXCLUDE_PREFIXES
    m = {"vsdc.bonds": len(det), "vsdc.excluded": int(det["vsdc_code"].str.startswith(EXCLUDE_PREFIXES).sum()),
         "public_master.vsdc_codes": int(ms["vsdc_code"].ne("").sum()),
         "vsdc.registration_status": det["registration_status"].value_counts().to_dict(),
         "vbma_history.public_rows": len(rd(P.VBMA_HISTORY)),
         "vbma_monthly.reports": sorted(hd["report_month"]),
         "vbma_monthly.rows_by_method": mo["method"].value_counts().to_dict(),
         "vbma_monthly.date_read": mo["date_read"].value_counts().to_dict(),
         "public_match.tier_used": {f"{t}|{u}": int(n) for (t, u), n in
                                    lk[lk["match_tier"].ne("")].groupby(["match_tier", "used"]).size().items()},
         "public_match.alone": lk["note"].replace("", "paired").value_counts().to_dict(),
         "public_master.value_check": ms["value_check"].replace("", "unpaired").value_counts().to_dict(),
         "public_master.rows": len(ms), "public_master.columns": list(ms.columns),
         "public_master.source_by_year": {f"{y}|{s}": int(n) for (y, s), n in
                                          ms.groupby([ms["issue_date"].str[:4], "source"]).size().items()},
         "public_master.rate_source": ms["rate_source"].replace("", "none").value_counts().to_dict(),
         "public_master.issued_value_bn_by_year": {y: int(round(v / 1e9)) for y, v in ms.assign(
             v=pd.to_numeric(ms["issued_value"], errors="coerce")).groupby(ms["issue_date"].str[:4])["v"].sum().items()}}
    if os.path.exists(P.PUBLIC_BOND_MONTH):
        pm = pd.read_parquet(P.PUBLIC_BOND_MONTH)
        m["public_month.end_basis"] = pm.drop_duplicates("bond_code")["end_basis"].value_counts().to_dict()
        ye = pm[pm["month"].str.endswith("-12") & pm["month"].ge("2020-12")]
        m["public_month.outstanding_bn_year_end"] = {k: int(round(v / 1e9)) for k, v in
                                                     ye.groupby("month")["closing_value"].sum().items()}
        m["public_date_check.check"] = rd(P.PUBLIC_DATE_CHECK)["check"].value_counts().to_dict()
        m["public_vbma_compare"] = rd(P.PUBLIC_VBMA_COMPARE).to_dict("records")
        m["market.overlap_codes"] = sorted(rd(P.MARKET_OVERLAP)["bond_code"])
    return json.loads(json.dumps(m, sort_keys=True, default=int))


def public_hard_checks(m):
    """Limits that fail whatever was recorded: columns as declared, every VSDC bond once, no registration
    history that does not add up."""
    bad = []
    if m["public_master.columns"] != list(P.PUBLIC_MASTER_COLUMNS):
        bad.append("public_bond_master columns differ from PUBLIC_MASTER_COLUMNS")
    if m["vsdc.registration_status"].get("mismatch"):
        bad.append(f"{m['vsdc.registration_status']['mismatch']} VSDC bond(s) whose registration rows do not add up")
    if m["public_master.vsdc_codes"] + m["vsdc.excluded"] != m["vsdc.bonds"]:
        bad.append(f"public_bond_master has {m['public_master.vsdc_codes']} VSDC codes, VSDC lists "
                   f"{m['vsdc.bonds']} ({m['vsdc.excluded']} excluded)")
    return bad


def compare(exp, got, label):
    bad = [k for k in sorted(set(exp) | set(got)) if exp.get(k) != got.get(k)]
    for k in bad:
        print(f"DIFFERENT {k}:\n   expected {exp.get(k)}\n   got      {got.get(k)}")
    print(f"{label}: {len(exp) - len(bad)}/{len(exp)} metrics as expected" + ("" if bad else " - OK"))
    return bad


def _flat(value, prefix=""):
    """{"a.b": x} of a nested dict."""
    if not isinstance(value, dict):
        return {prefix: value}
    return {k: v for key, x in value.items() for k, v in _flat(x, f"{prefix}.{key}" if prefix else key).items()}


def _expected(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def changed_metrics():
    """One line per single figure that differs from the recorded results (shown after an update)."""
    lines = []
    for path, got in ((P.EXPECTED_RESULTS, metrics()), (P.PUBLIC_EXPECTED_RESULTS, public_metrics() or {})):
        old, new = _flat(_expected(path)), _flat(got)
        lines += [f"{k}: {old.get(k, '-')} -> {new.get(k, '-')}" for k in sorted(set(old) | set(new)) if old.get(k) != new.get(k)]
    return lines


def check_hard():
    """Stop when a hard limit fails; returns the public metrics it had to compute."""
    hard = hard_checks()
    pub = public_metrics()
    if pub is not None:
        hard += public_hard_checks(pub)
    if hard:
        sys.exit("selftest FAILED (hard limits):\n  " + "\n  ".join(hard))
    return pub


def selftest(record):
    pub = check_hard()
    got = metrics()
    if record:
        os.makedirs(P.QA, exist_ok=True)
        from src.io.tables import write_text
        write_text(P.EXPECTED_RESULTS, json.dumps(got, indent=1, ensure_ascii=False))
        print(f"-> {paths.rel(P.EXPECTED_RESULTS)} recorded ({len(got)} metrics)")
        if pub is not None:
            write_text(P.PUBLIC_EXPECTED_RESULTS, json.dumps(pub, indent=1, ensure_ascii=False))
            print(f"-> {paths.rel(P.PUBLIC_EXPECTED_RESULTS)} recorded ({len(pub)} metrics)")
        return
    if not os.path.exists(P.EXPECTED_RESULTS):
        sys.exit("no expected results yet: python run.py selftest --record")
    bad = []
    if pub is not None:
        if not os.path.exists(P.PUBLIC_EXPECTED_RESULTS):
            sys.exit("no expected public results yet: python run.py selftest --record")
        bad += compare(json.load(open(P.PUBLIC_EXPECTED_RESULTS, encoding="utf-8")), pub, "selftest (public bonds)")
    bad += compare(json.load(open(P.EXPECTED_RESULTS, encoding="utf-8")), got, "selftest")
    sys.exit(1 if bad else 0)
