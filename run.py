"""Entry point of the pipeline.

    python run.py                      # this help + the state of every step
    python run.py rebuild [--all]      # run the steps whose inputs changed (--all: every step)
    python run.py <step> [arguments]   # run one step

Steps of a rebuild, in order (no network; they read raw/, data/staging/ and data/manual/):

  Private placements (HNX)
    clean-hnx               correct typos of the HNX tables       data/interim/*_clean.csv
    classify-news           label the notices by their titles     data/interim/news_classified.csv
    map-issuers             issuer and group of each bond         data/interim/issuer_map.csv
    build-bond-master       one row per bond, maturity versions   data/final/private_bond_master.csv, terms_history.csv
    build-payment-ledger    one row per payment due               data/final/payment_ledger.csv, output/payment_summary.md
    build-bond-month        one row per bond and month            data/final/private_bond_month.parquet
    check-tables            compare the tables with each other    data/qa/check_stock_flow.csv
    track-late-payments     when each bond was late               data/interim/late_periods.csv, data/manual/late_status.csv

  Public offerings (VSDC, VBMA); left out when their data is not there
    parse-public            stored pages and reports to tables    data/staging/vsdc_*.csv, vbma_*.csv
    match-public            pair the bonds of the two sources     data/interim/public_match.csv
    build-public-master     one row per public bond               data/final/public_bond_master.csv
    build-public-month      one row per public bond and month     data/final/public_bond_month.parquet
    combine-market          private + public by month             data/final/market_bond_month.parquet

  Dashboard
    build-dashboard         one self-contained page               output/dashboard.html

On request:

    pull-hnx <list> [--full|--days=N] [--dry]      download an HNX list (REQUESTS TO HNX); lists: company_list,
                                                   news_list, cbonds, bond_list; --dry shows the plan only
    pull-public vsdc|vbma [--since=YYYY-MM] [--dry]    download VSDC pages or VBMA reports (REQUESTS TO VSDC / VBMA)
    import-vbma <file> --note="..." [--dry]        store the VBMA history file (Excel)
    update [--dry]                                 pull every source (asks first), rebuild, show what changed
    verify-raw                                     check the stored downloads against their hashes
    selftest [--record|--hard]                     compare key results with the recorded ones (--hard: limits only)
    status                                         state of every step
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.pipeline import ON_REQUEST, PIPELINE, rebuild, run_step, status  # noqa: E402


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help", "help"):
        print(__doc__)
        status()
        return
    cmd, rest = a[0], a[1:]
    if cmd == "rebuild":
        rebuild("--all" in rest)
    elif cmd == "status":
        status()
    elif cmd == "selftest":
        from src.selftest import check_hard, selftest
        if rest == ["--hard"]:
            check_hard()
            print("selftest --hard: every limit holds")
        else:
            selftest("--record" in rest)
    elif cmd in PIPELINE or cmd in ON_REQUEST:
        run_step(cmd, rest)
    else:
        sys.exit(f"unknown step '{cmd}'. Steps: rebuild, status, selftest, "
                 + ", ".join(list(PIPELINE) + list(ON_REQUEST)))


if __name__ == "__main__":
    main()
