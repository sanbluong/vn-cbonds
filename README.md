# Vietnam Corporate Bonds: Data Pipeline and Dashboard

[![CI](https://github.com/sanbluong/vn-cbonds/actions/workflows/ci.yml/badge.svg)](https://github.com/sanbluong/vn-cbonds/actions/workflows/ci.yml)

A Python pipeline that turns the disclosures of the Vietnamese corporate-bond market into clean, checked tables and
one interactive dashboard: how much is outstanding, who issued it, when it falls due, and which bonds were extended or paid late.

## About this project

Data on Vietnamese corporate bonds are spread over three sources: the Hanoi Stock Exchange (HNX) for private placements, and the
securities depository (VSDC) and the bond market association (VBMA) for public offerings. They cannot be analysed as they are:

- **No common format.** The data come as web tables, web pages and PDF reports. The same bond can have different codes and amounts.
- **Typing errors.** A coupon of 5.20% is entered as 520.
- **Overwritten history.** When a bond is extended, HNX replaces the old maturity date with the new one.
- **No default flag.** Late payments are only announced in the titles of HNX news notices.
- **No time series.** The bond lists show today's balance, not last year's.

This project cleans and matches the three sources, then rebuilds what is missing: a master table of bonds, monthly outstanding
balances, and a payment ledger with credit events for private placements. The whole market can then be seen in one place.

## Data

| Source | Used for |
|---|---|
| [HNX](https://cbonds.hnx.vn), Hanoi Stock Exchange | Private placements: bonds, offering results, buybacks, conversions, news |
| [VSDC](https://vsdc.vn), Vietnam Securities Depository and Clearing Corporation | Public offerings only: terms and current balances |
| [VBMA](https://vbma.org.vn), Vietnam Bond Market Association | Public offerings: monthly reports and issue history |

| Dataset | Covers |
|---|---|
| Private placements | Every bond on the HNX corporate-bond portal, including those already repaid |
| Public offerings | Every bond on VSDC's list of public offerings, and older ones from VBMA |
| News notices | Every notice in the three HNX news lists, each with a label |
| Payments | Every coupon and principal payment due on the private placements |
| Monthly balances | Every bond, from the month it was issued to the month it ended, or to the latest update |

The data grow with every update. The dashboard and the payment summary each show the date of the data they were built from.

## Outputs

In this repository:

| File | What it holds |
|---|---|
| [Interactive dashboard](https://sanbluong.github.io/vn-cbonds/output/dashboard.html) | The market by quarter, sector and issuer; opens in the browser |
| [Payment summary](output/payment_summary.md) | Credit-event rates by year and sector, and the issuers with the most events |

Built by the pipeline in `data/final/`:

| Table | One row is |
|---|---|
| `private_bond_master.csv` | A private placement: issuer, group, sector, terms, balance, how it ended |
| `terms_history.csv` | A maturity date seen for a bond, which shows the extensions |
| `payment_ledger.csv` | A payment due, with late payments, extensions and changes of payment method |
| `private_bond_month.parquet` | A bond in a month: opening balance, issued, bought back, matured, closing balance |
| `public_bond_master.csv` | A public offering: issuer, sector, terms, balance |
| `market_bond_month.parquet` | A bond in a month, private placements and public offerings together |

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

## Limitations

- **Late payments are dated, not measured.** Titles say which bond was late and when, but not how much was missed. The dashboard
shows the bond's outstanding principal instead.
- **Some extensions cannot be seen**, mostly for bonds issued before 2021 that HNX had already overwritten.
- **Coupons are the initial ones.** Later resets of floating rates are not in the HNX tables.
- **Public offerings have no credit-event data.**
- **"No credit event" means none was found**, not that there was none. Late-payment notices start in February 2021.

More in the [data guide](docs/data_guide.md#1-what-the-data-can-and-cannot-tell).

## Quick start

**1. Get the code**

```bat
git clone https://github.com/sanbluong/vn-cbonds.git
cd vn-cbonds
```

**2. Create a virtual environment and install the packages**

```bat
python -m venv .venv
.venv\Scripts\activate        # on macOS, Linux: source .venv/bin/activate
pip install -r requirements.txt
```

**3. Download the data from HNX, VSDC and VBMA**

Private placements, from HNX. Keep this order: the date of `bond_list` becomes the date of the data.

```bat
python run.py pull-hnx company_list
python run.py pull-hnx news_list
python run.py pull-hnx cbonds --full
python run.py pull-hnx bond_list
```

Public offerings, from VSDC and VBMA:

```bat
python run.py pull-public vsdc
python run.py pull-public vbma --since=2026-06
python run.py import-vbma <file> --note="<where the file comes from>"
```

The first two download the VSDC list and the VBMA monthly reports from the month given. The third adds the VBMA history file, which
is not included in this repository and has to be obtained from VBMA. Public offerings need all three; without that file, skip this
block and the pipeline builds private placements only.

The `pull` commands send requests to these websites. Add `--dry` to see what would be downloaded without sending anything.

**4. Build the tables and the dashboard**

```bat
python run.py rebuild
```

The dashboard is written to `output/dashboard.html`. Your totals will differ from the ones in this repository, because the sources
change over time.

**5. Update later**

```bat
python run.py update
```

This downloads what is new from HNX, VSDC and VBMA, rebuilds, and shows what changed. It asks before sending any request. VSDC and
VBMA are included once their data has been added in step 3.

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
│   ├── manual/         # corrections and labels checked by hand
│   └── qa/             # recorded key results, used by the self-test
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
`python run.py selftest --record` accepts them.

The main indicators are computed twice, in Python and in the dashboard's JavaScript, and the two must agree for every quarter.

## Licence

The code is under the [MIT licence](LICENSE); the data remain subject to the terms of HNX, VSDC and VBMA.
Charts use [Chart.js](https://www.chartjs.org) (MIT).

This is an independent project. It is not affiliated with HNX, VSDC or VBMA and is not investment advice.
