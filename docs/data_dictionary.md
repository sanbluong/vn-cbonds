# Data dictionary

The tables written by the pipeline, with the meaning of their columns. Terms are defined in the [data guide](data_guide.md).

Conventions: dates are `YYYY-MM-DD`; values are in the bond's own currency (not in billions) unless the name ends in `_bn`; a blank means "not
stated by the source". Company names, titles and status texts stay in Vietnamese; the guide has a
[glossary](data_guide.md#5-glossary).

## `data/final/private_bond_master.csv`

One row per private placement on HNX. Key: `bond_code`.

| Column | Meaning |
|---|---|
| `bond_code` | Code given by HNX |
| `issuer`, `group_name` | Standard name of the issuer, and its group (blank = stands alone; always blank for banks, securities and finance companies) |
| `sector` | Sector in the HNX company register; `Không rõ` = unknown |
| `currency`, `face_value` | Currency and face value of one bond |
| `issued_value`, `outstanding_value` | Face value × quantity issued / still outstanding |
| `tenor_original`, `tenor_updated` | Years from issue to the original maturity / to the date the bond really ended or will end |
| `issue_date`, `maturity_date` | Issue date, and the first maturity date seen |
| `new_maturity_date` | Date the bond ended or will end, when it differs from `maturity_date` |
| `maturity_change` | Why it differs: `extend`, `shorten`, `buyback`, `extend+buyback`, `conversion`, `unknown` |
| `initial_issued_rate` | Coupon at issue, % a year; blank when HNX shows 0 on a coupon-paying bond |
| `rate_type` | Fixed, floating or mixed, as HNX writes it (offering results, from 2021) |
| `coupon_method`, `coupon_type` | How interest is paid; coupon or zero-coupon |
| `rating_agency`, `rating` | Latest credit rating, if any |
| `status` | Fully, partly or no longer outstanding, as HNX writes it |

## `data/final/terms_history.csv`

One row per bond and maturity date seen. Key: `bond_code`, `terms_version`.

| Column | Meaning |
|---|---|
| `maturity`, `first_seen` | The maturity date, and the first day a table showed it |
| `sources` | HNX tables that show it |
| `terms_version` | 0 = first date seen, then 1, 2, … |
| `change` | `original_observed`, `extension`, `shortening`, `possible_typo` |
| `in_force` | True for the date that applies now |

## `data/final/payment_ledger.csv`

One row per payment due.

| Column | Meaning |
|---|---|
| `bond_code` | The bond |
| `event_type` | `coupon` or `principal`. `extend_notice`, `late_notice`, `pay_change` = a notice that fits no payment |
| `period_start`, `period_end` | Interest period |
| `scheduled_date`, `pay_date_adj` | Due date, and the same moved to a business day |
| `in_force` | False when the maturity was replaced by an extension |
| `n_late_notice`, `first_late_notice` | Number of late-payment notices, and the date of the first |
| `n_late_status`, `first_late_status` | The same for general payment reports (a weaker sign) |
| `n_late_update`, `first_late_update` | The same for payments made after a delay |
| `n_completion`, `first_completion` | The same for notices of full payment |
| `n_extend_notice`, `first_extend_notice` | The same for extension notices |
| `n_pay_change`, `first_pay_change` | The same for changes of payment method |
| `credit_event` | True when the payment was extended, late or paid in another way |
| `note` | For a notice that fits no payment: which notice, and why |

## `data/final/private_bond_month.parquet`

One row per bond and month, from the issue to the end of the bond. Key: `month`, `bond_code`.
`market_bond_month.parquet` has the same columns for the whole market, plus `segment` (`private` or `public`).

| Column | Meaning |
|---|---|
| `month` | `YYYY-MM`; balances are at the end of the month, or at the date of the data for the last month |
| `issue_source` | Where the issue comes from: `release` (offering results), `bond_list`, `vsdc`, `vbma` |
| `offer_type` | `private` or `public`; blank when the source does not say |
| `terms_version`, `maturity_date` | Maturity in force in that month |
| `status` | `outstanding`, `extended`, `overdue_unpaid`, `settled`, `ended_unverified` |
| `remaining_tenor` | Years to maturity, in bands |
| `opening_value`, `closing_value` | Balance at the start and the end of the month |
| `issued_value`, `bought_value`, `matured_value` | Issued, bought back, and repaid at maturity in the month |
| `break_value` | Difference the source does not explain (opening + issued − bought − matured − break = closing) |

`public_bond_month.parquet` also has `end_basis`, the evidence for the end of a public bond: `vsdc_active` (still registered), `vsdc_notice`
(deregistration notice), `maturity`, `corrected_buyback` (date added by hand), `vbma_maturity` (assumed repaid at maturity),
`vbma_assumed_live` (assumed outstanding).

## `data/final/public_bond_master.csv`

One row per public offering, from VSDC's list of public offerings and VBMA. Key: `code`. Built only when the VSDC and VBMA data are present.

| Column | Meaning |
|---|---|
| `code`, `vsdc_code`, `isin`, `vbma_code`, `vbma_row` | Identifiers in each source |
| `source`, `match_tier` | Sources that have the bond, and how they were paired |
| `issuer`, `sector`, `bond_name`, `bond_kind`, `collateral` | Description |
| `issue_date`, `maturity_date`, `term` | Terms |
| `face_value`, `issued_quantity`, `issued_value`, `value_source` | Size of the issue, and where the value comes from |
| `registered_quantity`, `registered_value`, `registration_status` | Balance registered with VSDC now |
| `vsdc_status` | In force or deregistered |
| `vbma_value`, `vbma_issue_date`, `value_ratio`, `value_check`, `issue_date_diff_days` | Comparison of the two sources |
| `rate_text`, `rate_source`, `coupon_text` | Interest terms as written |

## `data/interim/`

| File | One row is |
|---|---|
| `<table>_clean.csv` | A row of the HNX table, with the confirmed corrections and English column names |
| `news_classified.csv` | A notice, with its `label`, `detail`, bond codes and `late_stage`; `repost_same_day` marks repeats |
| `issuer_map.csv` | A bond, with its issuer and group |
| `late_periods.csv` | A period in which a bond was late: `kind` (coupon or principal), `start`, `end` (blank = still late), `source` |
| `public_match.csv` | A VSDC bond and the VBMA row it was paired with |

## `data/qa/`

| File | Content |
|---|---|
| `check_stock_flow.csv` | Bonds whose issued amount, buybacks and balance do not agree, with the reason |
| `rollforward_breaks.csv` | Every non-zero `break_value`, with the reason |
| `market_overlap.csv` | Bonds listed as both private and public |
| `public_date_check.csv`, `public_vbma_compare.csv` | VBMA monthly reports against VSDC |
| `dashboard_kpis.json` | Main figures of the dashboard |
| `expected_results.json` | Recorded key results, compared by `selftest` |
