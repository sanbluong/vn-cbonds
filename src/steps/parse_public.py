"""Step 'parse-public': raw/public/ -> the VSDC and VBMA staging tables. No request.

    python run.py parse-public

Which fetched copy is used (plan, section 3):
  * VSDC: every page of the last pull-public vsdc run that ended ok (never pages of two runs mixed);
  * VBMA monthly reports: for each report month, the PDF from the latest ok run that holds that month (each
    run fetches the months from its --since on, and a later report may revise a month);
  * VBMA history file: the last import-vbma run that ended ok;
  * Corrected copies of the VBMA file (import-vbma --corrected): for each file name, its latest import that
    ended ok, the sheet named at import. vbma_corrections.csv says, for each public row of the history file,
    whether the corrected copies change its maturity date and which file says so (rules: src/transform/vbma_workbook.py;
    the step stops when two files disagree). No such import yet: every row is 'same'.
vsdc_news.csv: the notices each detail page lists (title, update date); signal = cancel / buyback_all marks a
notice that the whole bond was redeemed (build-public-month dates early redemptions with it).
Each table keeps the run id (run_id) it was read from. Values are kept as the source writes them; typed copies
are made by the steps match-public and build-public-master. The step stops when a page or a report cannot be read.
"""
from src import paths as P
from src.step import Step

STEP = Step("parse-public", optional=True,
            inputs=(P.RAW_PUBLIC_MANIFEST,),
            outputs=(P.VSDC_BOND_LIST, P.VSDC_BOND_DETAIL, P.VSDC_REGISTRATIONS, P.VSDC_NEWS, P.VBMA_HISTORY, P.VBMA_MONTHLY,
                     P.VBMA_MONTHLY_HEADLINE, P.VBMA_CORRECTIONS))


def text(path):
    return open(P.from_rel(path), encoding="utf-8").read()


def vsdc_tables(m):
    """(list, detail, registrations, news) DataFrames of the last complete VSDC run."""
    import pandas as pd

    from src.io.manifest import complete_run
    from src.transform import vsdc_html as H
    run = complete_run(m, "vsdc")
    if run is None or run.empty:
        raise SystemExit("parse-public: no pull-public vsdc run ended ok in raw/public/manifest.csv")
    run_id, day = run["set_name"].iloc[0], run["fetched_at_local"].iloc[0][:10]
    pages = run[run["method"].eq("POST") & run["status"].eq("200")]
    lst = [r for p in pages["path"] for r in H.list_rows(text(p))]
    total = H.list_total(text(pages["path"].iloc[0]))
    codes = [r["vsdc_code"] for r in lst]
    if len(lst) != total or len(set(codes)) != total:
        raise SystemExit(f"parse-public: VSDC list has {len(lst)} rows, {len(set(codes))} codes, site says {total}")
    details = run[run["url"].str.contains("/s-detail/", regex=False) & run["status"].eq("200")]
    by_id = dict(zip(details["url"].str.rsplit("/", n=1).str[1], details["path"]))
    det, regs, news = [], [], []
    for r in lst:
        page = text(by_id[r["detail_id"]])
        f = H.detail_fields(page)
        if f.get("vsdc_code") != r["vsdc_code"]:
            raise SystemExit(f"parse-public: detail {r['detail_id']} is {f.get('vsdc_code')}, list says {r['vsdc_code']}")
        try:
            rows = H.registrations(page)
        except ValueError as e:
            raise SystemExit(f"parse-public: {r['vsdc_code']}: {e}")
        tot = H.registration_total(page)
        det.append({"detail_id": r["detail_id"], **f, "registration_total": tot,
                    "first_quantity": rows[0]["quantity"] if rows else None,
                    "registration_rows": len(rows) if rows else 0,
                    "registration_status": H.registration_status(rows, tot, f.get("registered_quantity"))})
        regs += [{"vsdc_code": r["vsdc_code"], **x} for x in rows or []]
        news += [{"vsdc_code": r["vsdc_code"], **x, "signal": H.redemption_signal(x["title"])}
                 for x in H.news_items(page)]
    stamp = {"run_id": run_id, "fetched_on": day}
    lst = pd.DataFrame(lst, columns=H.LIST_COLUMNS).assign(**stamp)
    det = pd.DataFrame(det).assign(**stamp)
    regs = pd.DataFrame(regs, columns=["vsdc_code", *H.REGISTRATION_COLUMNS]).assign(**stamp)
    news = pd.DataFrame(news, columns=["vsdc_code", *H.NEWS_COLUMNS, "signal"]).assign(**stamp)
    return lst, det, regs, news


def vbma_monthly_tables(m):
    import pandas as pd

    from src.io.public_rawstore import latest_by_key, pdf_pages
    from src.transform.vbma_report import APPENDIX_COLUMNS, appendix_rows, headline
    rows, heads = [], []
    for r in latest_by_key(m, "vbma_monthly", "attachment", "link_name").itertuples(index=False):
        pages = pdf_pages(P.from_rel(r.path))
        h = headline(pages)
        if h["month"] != r.link_name:
            raise SystemExit(f"parse-public: VBMA report {r.path} says month {h['month']}, link says {r.link_name}")
        try:
            got = appendix_rows(pages, r.link_name)
        except ValueError as e:
            raise SystemExit(f"parse-public: VBMA report {r.link_name}: {e}")
        stamp = {"report_month": r.link_name, "run_id": r.set_name, "sha256": r.sha256}
        heads.append({**h, **stamp, "appendix_rows": len(got)})
        rows += [{**x, **stamp} for x in got]
    cols = ["report_month", *APPENDIX_COLUMNS, "page", "run_id", "sha256"]
    return pd.DataFrame(rows, columns=cols), pd.DataFrame(heads)


def vbma_history_table(m):
    """(public rows of the history file as text, the whole history file in standard columns)."""
    import pandas as pd

    from src.io.manifest import complete_run
    from src.transform.vbma_history import public_rows, standard
    run = complete_run(m, "vbma_import")
    if run is None or run.empty:
        raise SystemExit("parse-public: no import-vbma run ended ok in raw/public/manifest.csv")
    r = run.iloc[-1]
    whole = standard(pd.read_excel(P.from_rel(r["path"]), engine="openpyxl"))
    df = public_rows(whole)
    for c in ("issue_date", "maturity_date"):
        df[c] = df[c].dt.strftime("%Y-%m-%d")
    return df.assign(run_id=r["set_name"], file_sha256=r["sha256"]), whole


def vbma_corrections_table(m, original):
    """Corrected copies of the VBMA file against the history file -> (combined table, unmatched rows)."""
    import json

    import pandas as pd

    from src.io.public_rawstore import latest_by_key
    from src.transform import vbma_workbook as W
    parts, unmatched, runs = [], [], []
    for r in latest_by_key(m, "vbma_corrected_import", "import", "link_name").itertuples(index=False):
        head = json.loads(r.resp_headers or "{}")
        sheet = head.get("sheet") or 0
        try:
            ch = W.changes(original, W.sheet_rows(pd.read_excel(P.from_rel(r.path), sheet_name=sheet,
                                                              engine="openpyxl")), bool(head.get("partial")))
        except ValueError as e:
            raise SystemExit(f"parse-public: {r.link_name}: {e}")
        name = r.link_name if sheet == 0 else f"{r.link_name} [{sheet}]"
        parts.append((name, ch))
        unmatched += [(name, x) for x in ch[ch["change"].eq("unmatched")].to_dict("records")]
        runs.append(f"{name}: {r.set_name}")
    try:
        out = W.combine(original, parts)
    except ValueError as e:
        raise SystemExit(f"parse-public: {e}")
    return out.assign(run_id="; ".join(runs)), unmatched


def main():
    from src.io.manifest import read_manifest
    from src.io.tables import write_csv
    m = read_manifest(P.RAW_PUBLIC_MANIFEST)
    lst, det, regs, news = vsdc_tables(m)
    monthly, heads = vbma_monthly_tables(m)
    hist, original = vbma_history_table(m)
    corr, unmatched = vbma_corrections_table(m, original)
    for df, path in ((lst, P.VSDC_BOND_LIST), (det, P.VSDC_BOND_DETAIL), (regs, P.VSDC_REGISTRATIONS), (news, P.VSDC_NEWS),
                     (hist, P.VBMA_HISTORY), (monthly, P.VBMA_MONTHLY), (heads, P.VBMA_MONTHLY_HEADLINE),
                     (corr, P.VBMA_CORRECTIONS)):
        write_csv(df, path)
    print(f"VSDC registration history: {det['registration_status'].value_counts().to_dict()}; "
          f"VBMA reports {', '.join(heads['report_month'])}; dates read {monthly['date_read'].value_counts().to_dict()}")
    print(f"Corrected VBMA copies: {corr['change'].value_counts().to_dict()}; by file "
          f"{corr.loc[corr['change'].ne('same'), 'source'].value_counts().to_dict()}")
    for name, x in unmatched:
        print(f"  note: {name}: {x['code']} {x['issuer']} {x['issue_date']} {x['value_bn']} bn is not in the original "
              "file (not used)")
    off = heads[heads["issues"].ne(heads["appendix_rows"])]
    for h in off.itertuples(index=False):
        print(f"  note: VBMA {h.report_month}: headline says {h.issues} issues, Appendix 2 has {h.appendix_rows} rows")


if __name__ == "__main__":
    main()
