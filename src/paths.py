"""Every file location of the project, in one place: the folders (data layers) first, then each file.
Code never builds a path by hand: it imports the constant from here.

Layers (data flows top to bottom; a layer only reads the layers above it):

    raw/            every HTTP response, byte for byte (src/io/rawstore.py). Append-only.
    raw/public/     the same for the public-offering sources VSDC and VBMA (src/io/public_rawstore.py), own manifest.
    data/staging/   list tables exactly as the scrapers parse them (src/io/web_*.py), HNX column names included
    data/manual/    hand-made inputs: corrections, answers, labels. NOT rebuildable; a step only adds rows to check.
    data/interim/   cleaned tables with English column names, news labels, issuer map, late periods
    data/final/     analysis-ready tables (bond master, payment ledger, bond x month)
    data/qa/        validation reports and the expected results of the self-test
    output/         what a reader opens: the dashboard page and the payment summary

data/interim/, data/final/ and output/ are safe to delete: `python run.py rebuild --all` makes them again.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---- raw (immutable)
RAW = os.path.join(ROOT, "raw")
RAW_PUBLIC = os.path.join(RAW, "public")   # public offerings (VSDC, VBMA): own manifest, same rules as raw/

# ---- data layers
DATA = os.path.join(ROOT, "data")
STAGING = os.path.join(DATA, "staging")
MANUAL = os.path.join(DATA, "manual")
INTERIM = os.path.join(DATA, "interim")
FINAL = os.path.join(DATA, "final")
QA = os.path.join(DATA, "qa")
OUTPUT = os.path.join(ROOT, "output")
LAYERS = (STAGING, MANUAL, INTERIM, FINAL, QA, OUTPUT)


def staging(name):
    return os.path.join(STAGING, name)


def interim(name):
    return os.path.join(INTERIM, name)


def ensure_dirs():
    for d in LAYERS:
        os.makedirs(d, exist_ok=True)


def rel(path):
    """Path relative to the project folder, with forward slashes (for messages and CSV cells). A path on another drive has
    no relative form: it stays whole."""
    path = os.path.abspath(path)
    if os.path.splitdrive(path)[0].lower() == os.path.splitdrive(ROOT)[0].lower():
        path = os.path.relpath(path, ROOT)
    return path.replace(os.sep, "/")


def from_rel(path):
    """Absolute path of a file named relative to the project folder ('raw/pages/ab/....html', either slash)."""
    return os.path.join(ROOT, *str(path).replace("\\", "/").split("/"))


# ================ files
# ---- raw
RAW_MANIFEST = os.path.join(RAW, "manifest.csv")

# ---- staging (written by the scrapers in src/io/web_*.py)
BOND_LIST = staging("bond_list.csv")
COMPANY_LIST = staging("company_list.csv")
NEWS_LISTS = {"periodic": staging("news_periodic.csv"),
              "irregular": staging("news_irregular.csv"),
              "other": staging("news_other.csv")}
RELEASE = staging("release.csv")
REPURCHASE = staging("repurchase.csv")
REPURCHASE_INTL = staging("repurchase_intl.csv")   # foreign-currency bonds
RELEASE_INTL = staging("release_intl.csv")
CONVERSION = staging("conversion.csv")
CONVERSION_INTL = staging("conversion_intl.csv")
WARRANT = staging("warrant.csv")
# the staging tables checked by the step clean-hnx, each with its fixed copy (read by every later step)
HNX_CLEAN = {name: (staging(f"{name}.csv"), interim(f"{name}_clean.csv")) for name in (
    "bond_list", "release", "release_intl", "repurchase", "repurchase_intl", "conversion", "conversion_intl", "warrant")}
BOND_LIST_CLEAN = HNX_CLEAN["bond_list"][1]
RELEASE_CLEAN = HNX_CLEAN["release"][1]
REPURCHASE_CLEAN = HNX_CLEAN["repurchase"][1]
REPURCHASE_INTL_CLEAN = HNX_CLEAN["repurchase_intl"][1]
CONVERSION_CLEAN = HNX_CLEAN["conversion"][1]
CONVERSION_INTL_CLEAN = HNX_CLEAN["conversion_intl"][1]

# ---- manual
NEWS_LABELS = os.path.join(MANUAL, "news_labels.csv")   # news labels checked by hand (label = right label)
HNX_CORRECTIONS = os.path.join(MANUAL, "hnx_corrections.csv")   # HNX typos in the staging tables: found by rules, fixed by hand
ISSUERS = os.path.join(MANUAL, "issuers.csv")   # one row per bond_list issuer: standard names, group (by hand)
LATE_STATUS = os.path.join(MANUAL, "late_status.csv")   # principal late, outcome unknown: paid or still late, by hand

# ---- interim
NEWS_CLASSIFIED = interim("news_classified.csv")
LATE_PERIODS = interim("late_periods.csv")   # when each bond was late: notices + late_status.csv
ISSUER_MAP = interim("issuer_map.csv")

# ---- final
LEDGER = os.path.join(FINAL, "payment_ledger.csv")            # one row per payment due, with what happened
PAYMENT_SUMMARY = os.path.join(OUTPUT, "payment_summary.md")   # rates by year, sector and issuer
BOND_MASTER = os.path.join(FINAL, "private_bond_master.csv")  # one row per bond
TERMS_HISTORY = os.path.join(FINAL, "terms_history.csv")   # maturity versions per bond (step build-bond-master)
BOND_MONTH = os.path.join(FINAL, "private_bond_month.parquet")     # one row per bond x month

# ---- the dashboard page
DASHBOARD = os.path.join(OUTPUT, "dashboard.html")
DASHBOARD_TEMPLATE = os.path.join(ROOT, "src", "report", "dashboard_template.html")    # template (code)
DASHBOARD_CHARTJS = os.path.join(ROOT, "src", "report", "chart.umd.js")  # Chart.js 4.4.1, MIT

# ---- QA
CHECK_STOCK_FLOW = os.path.join(QA, "check_stock_flow.csv")  # step check-tables: stock-flow and row invariants
EXPECTED_RESULTS = os.path.join(QA, "expected_results.json")
ROLLFORWARD_BREAKS = os.path.join(QA, "rollforward_breaks.csv")
DASHBOARD_KPIS = os.path.join(QA, "dashboard_kpis.json")   # headline numbers of the dashboard (self-test)
DEBUG_NEWS = os.path.join(QA, "debug_news.txt")          # news_list scraper: page it could not parse

# ---- an update
STAGING_BACKUP = os.path.join(DATA, "_staging_backup")   # data/staging/ before a pull; there only while one runs
# every file under data/ that git may track (tests/test_repository.py compares)
GIT_ALLOWED_DATA = tuple(os.path.join(MANUAL, name) for name in (
    "README.md", "issuers.csv", "late_status.csv", "news_labels.csv", "public_matches.csv",
    "hnx_corrections.csv")) + (EXPECTED_RESULTS,)

# ---- public offerings (VSDC, VBMA)
# Every file of the public-bond part under data/ (its outputs and its hand-made inputs) is listed here.
# tools/compare_outputs.py leaves these files out of the HNX baseline, so the full check proves that a change to public
# bonds changes no HNX file; any other new file under data/ still fails the snapshot compare.
RAW_PUBLIC_MANIFEST = os.path.join(RAW_PUBLIC, "manifest.csv")   # pull-public, import-vbma (not in raw/manifest.csv)
# staging, written by the step parse-public from raw/public/ (each row says which fetch run it comes from)
VSDC_BOND_LIST = staging("vsdc_bond_list.csv")             # VSDC list of public bonds, as shown
VSDC_BOND_DETAIL = staging("vsdc_bond_detail.csv")         # one row per VSDC detail page
VSDC_REGISTRATIONS = staging("vsdc_registrations.csv")     # registration history rows of the detail pages
VSDC_NEWS = staging("vsdc_news.csv")                       # notices listed on the detail pages (title, date)
VBMA_HISTORY = staging("vbma_history.csv")                 # VBMA history file, public rows (not in git)
VBMA_MONTHLY = staging("vbma_monthly.csv")                 # Appendix 2 rows of the VBMA monthly reports
VBMA_MONTHLY_HEADLINE = staging("vbma_monthly_headline.csv")   # headline totals of each monthly report
VBMA_CORRECTIONS = staging("vbma_corrections.csv")         # corrected copies of the VBMA file vs the original (not in git)
# manual (optional; codes and VBMA row numbers only): confirm_match / reject_match / exclude
PUBLIC_MATCHES = os.path.join(MANUAL, "public_matches.csv")
# interim, final
PUBLIC_MATCH = interim("public_match.csv")                 # VSDC code <-> VBMA file row, with the tier
PUBLIC_BOND_MASTER = os.path.join(FINAL, "public_bond_master.csv")   # one row per public bond
PUBLIC_EXPECTED_RESULTS = os.path.join(QA, "public_expected_results.json")   # selftest, public part
PUBLIC_BOND_MONTH = os.path.join(FINAL, "public_bond_month.parquet")   # public bond x month (bond_month columns)
PUBLIC_VBMA_COMPARE = os.path.join(QA, "public_vbma_compare.csv")      # issuance by month vs VBMA monthly reports
PUBLIC_DATE_CHECK = os.path.join(QA, "public_date_check.csv")          # Appendix 2 dates vs VSDC and the VBMA file
MARKET_BOND_MONTH = os.path.join(FINAL, "market_bond_month.parquet")   # private + public, column segment
MARKET_OVERLAP = os.path.join(QA, "market_overlap.csv")                # codes in both parts (kept private)
PUBLIC_MASTER_COLUMNS = (
    "code", "vsdc_code", "isin", "vbma_code", "vbma_row", "source", "match_tier", "issuer", "sector",
    "issue_date", "maturity_date", "term", "face_value", "issued_quantity", "issued_value", "value_source",
    "registered_quantity", "registered_value", "registration_status", "vsdc_status", "vbma_value",
    "vbma_issue_date", "value_ratio", "value_check", "issue_date_diff_days", "rate_text", "rate_source", "coupon_text", "bond_kind", "collateral", "bond_name")
PUBLIC_FILES = (VSDC_BOND_LIST, VSDC_BOND_DETAIL, VSDC_REGISTRATIONS, VSDC_NEWS, VBMA_HISTORY, VBMA_MONTHLY,
                VBMA_MONTHLY_HEADLINE, VBMA_CORRECTIONS, PUBLIC_MATCHES, PUBLIC_MATCH, PUBLIC_BOND_MASTER, PUBLIC_EXPECTED_RESULTS,
                PUBLIC_BOND_MONTH, PUBLIC_VBMA_COMPARE, PUBLIC_DATE_CHECK, MARKET_BOND_MONTH, MARKET_OVERLAP)
# Files holding rows of the VBMA history file: must never be tracked by git (a test checks)
VBMA_DATA_FILES = (VBMA_HISTORY, VBMA_CORRECTIONS, PUBLIC_MATCH, PUBLIC_BOND_MASTER, PUBLIC_BOND_MONTH, PUBLIC_DATE_CHECK, MARKET_BOND_MONTH,
                     PUBLIC_EXPECTED_RESULTS)   # its figures by year and month come partly from the history file
