# Vietnam Corporate Bonds: Data Pipeline and Dashboard

![CI](https://github.com/sanbluong/vn-cbonds/actions/workflows/ci.yml/badge.svg)

A Python pipeline that turns the public disclosures of the Vietnamese corporate-bond market into clean, checked tables and
one interactive dashboard: how much is outstanding, who issued it, when it falls due, and which bonds were extended or paid late.

## About this project

Vietnam's exchange (HNX) publishes its corporate-bond data as separate web tables. They cannot be analysed as they are:

- **Typing errors.** A coupon of 5.20% is entered as 520; a tenor of 2,577 days as 2,577 years.
- **Overwritten history.** When a bond is extended, the new maturity date replaces the old one, so the extension disappears.
- **No default flag.** Late payments are only announced in the titles of thousands of Vietnamese news notices.
- **No time series.** The bond list shows today's balance, not last year's.

This project rebuilds the missing parts: a master table of bonds, a payment ledger with credit events, and a monthly panel of
outstanding balances that reconciles to the exchange's own totals.

| Dataset | Covers |
|---|---|
| Private placements | Every bond on the HNX corporate-bond portal, including those already repaid |
| Public offerings | Every bond on VSDC's list of public offerings, and older ones from VBMA |
| News notices | Every notice in the three HNX news lists, each with a label |
| Payments | Every coupon and principal payment due on the private placements |
| Monthly balances | Every bond, from the month it was issued to the month it ended, or to the latest update |

The data grow with every update. The dashboard and the payment summary each show the date of the data they were built from.

## Quick start

You need Python 3.14 and Git. The commands are for the Windows Command Prompt.

**1. Get the code**

```bash
git clone https://github.com/sanbluong/vn-cbonds.git
cd vn-cbonds
```

**2. Create a virtual environment and install the packages**

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

On macOS or Linux, the second command is `source .venv/bin/activate`.

**3. Download the data from HNX, VSDC and VBMA**

Private placements, from HNX. Keep this order: the date of `bond_list` becomes the date of the data.

```bash
python run.py pull-hnx company_list
python run.py pull-hnx news_list
python run.py pull-hnx cbonds --full
python run.py pull-hnx bond_list
```

Public offerings, from VSDC and VBMA:

```bash
python run.py pull-public vsdc
python run.py pull-public vbma --since=2026-06
python run.py import-vbma <file> --note="<where the file comes from>"
```

The first two download the VSDC list and the VBMA monthly reports from the month given. The third adds the VBMA history file, which
is not included in this repository and has to be obtained from VBMA. Public offerings need all three; without that file, skip this
block and the pipeline builds private placements only.

The `pull` commands send requests to these websites. Add `--dry` to see what would be downloaded without sending anything.

**4. Build the tables and the dashboard**

```bash
python run.py rebuild
```

The dashboard is written to `output/dashboard.html`. Your totals will differ from the ones in this repository, because the sources
change over time.

**5. Update later**

```bash
python run.py update
```

This downloads what is new from HNX, VSDC and VBMA, rebuilds, and shows what changed. It asks before sending any request. VSDC and
VBMA are included once their data has been added in step 3.

## Outputs

| File | What it holds | In this repository |
|---|---|---|
| [Interactive dashboard](https://sanbluong.github.io/vn-cbonds/output/dashboard.html) | The corporate-bond market by quarter, sector and issuer; opens in the browser | yes, `output/dashboard.html` |
| [`output/payment_summary.md`](output/payment_summary.md) | Credit-event rates by year, sector and issuer | yes |
| `data/final/bond_master.csv` | One row per bond: issuer, group, sector, terms, balance, how it ended | built by the pipeline |
| `data/final/terms_history.csv` | Every maturity date seen for a bond, which shows the extensions | built by the pipeline |
| `data/final/payment_ledger.csv` | One row per payment due, with late payments, extensions and changes of payment method | built by the pipeline |
| `data/final/bond_month.parquet` | One row per bond and month: opening balance, issued, bought back, matured, closing balance | built by the pipeline |
| `data/final/market_bond_month.parquet` | The same for private placements and public offerings together | built by the pipeline |

The columns are described in the [data dictionary](docs/data_dictionary.md).

## How it works

```mermaid
flowchart LR
    HNX[HNX<br/>private placements] --> RAW
    VSDC[VSDC + VBMA<br/>public offerings] --> RAW
    RAW["raw/<br/>pages as received"] --> STG["data/staging/<br/>source tables"]
    STG --> INT["data/interim/<br/>corrected, labelled"]
    MAN["data/manual/<br/>checked by hand"] --> INT
    INT --> FIN["data/final/<br/>analysis tables"]
    FIN --> OUT["output/<br/>dashboard"]
```

1. **Pull.** Every page is stored exactly as received, named by its SHA-256 hash, and never changed.
2. **Clean.** Rules find suspicious values. A value is corrected only after a person has confirmed it.
3. **Classify.** Keyword rules sort each news title into one of 16 labels, such as late payment or extension.
4. **Build.** Bonds, payments and monthly balances are rebuilt from dated events: issues, buybacks, extensions and conversions.
5. **Check.** Balances must reconcile bond by bond and month by month, or the run stops.
6. **Report.** The dashboard is written as one self-contained HTML file.

`python run.py` lists every step, what it writes, and whether it is up to date. A step is run again only when its code or its
inputs have changed.

## Main definitions

- **Private placement**: a bond sold to professional investors, not to the general public. The data come from HNX.
- **Public offering**: a bond offered to the general public. The data come from VSDC and VBMA.
- **Outstanding**: face value × the number of bonds not yet repaid, in VND. Bonds in other currencies are left out of the dashboard.
- **Credit event**: one of three signs that an issuer has trouble paying: the maturity is **extended**, a payment is **late**, or the
  **payment method is changed** (for example, repaid with property instead of cash).
- **New late-payment rate, 12 months**: bonds late for the first time in the last four quarters ÷ bonds that could have become late.

The exact rules, and why they were chosen, are in the [data guide](docs/data_guide.md).

## Project structure

```
vn-cbonds/
├── run.py              # entry point: every command starts here
├── requirements.txt    # package versions the results were checked with
├── src/
│   ├── steps/          # one file per pipeline step: read, compute, write
│   ├── io/             # downloads, raw store, reading and writing tables
│   ├── transform/      # the calculations; no file or network access
│   ├── report/         # dashboard template and summary text
│   └── pipeline.py     # order of the steps, and what needs to run again
├── data/
│   └── manual/         # corrections and labels checked by hand
├── output/             # dashboard and payment summary
├── docs/               # data guide, data dictionary, news labels
├── tests/              # automatic tests
└── tools/              # full check, output comparison
```

`raw/`, `data/staging/`, `data/interim/` and `data/final/` are created by the pipeline and are not in the repository.

## Tests and checks

| Command | What it checks |
|---|---|
| `python -m pytest tests` | The code; needs no downloaded data |
| `python run.py selftest` | Key results against the recorded ones |
| `python run.py verify-raw` | Stored downloads against their hashes |
| `python tools/full_check.py` | All of the above, plus a full rebuild |

On every push, GitHub Actions runs the linter and the tests. After a new download, `selftest` lists the results that moved;
`python run.py selftest --record` accepts them. The main indicators are computed twice, in Python
and in the dashboard's JavaScript, and the two must agree for every quarter.

## Limitations

- **Late payments are dated, not measured.** Titles say which bond was late and when, but not how much was missed. The dashboard
  shows the bond's outstanding principal instead.
- **Some extensions cannot be seen**, mostly for bonds issued before 2021 that HNX had already overwritten.
- **Coupons are the initial ones.** Later resets of floating rates are not in the HNX tables.
- **Public offerings have no credit-event data.**
- **"No credit event" means none was found**, not that there was none. Late-payment notices start in February 2021.

More in the [data guide](docs/data_guide.md#1-what-the-data-can-and-cannot-tell).

## Data sources

| Source | Used for |
|---|---|
| [HNX corporate-bond portal](https://cbonds.hnx.vn) | Private placements: bonds, offering results, buybacks, conversions, news |
| [VSDC](https://vsdc.vn) | Public offerings only: terms and current balances |
| [VBMA](https://vbma.org.vn) | Public offerings: monthly reports and issue history |

This is an independent project. It is not affiliated with these organisations and is not investment advice.

## Licence

The code is under the [MIT licence](LICENSE); the data remain subject to the terms of HNX, VSDC and VBMA.
Charts use [Chart.js](https://www.chartjs.org) (MIT).
