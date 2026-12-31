# Hand-checked data

Answers that no program can work out: corrections of typing errors, issuer groups, labels of unclear notices, and whether a bond was paid.
They cannot be rebuilt, so they are kept in Git.

Steps may **add** rows here with a question. They never change what a person has filled in. After editing a file, run
`python run.py rebuild`.

| File | One row is | Used by | Fill in |
|---|---|---|---|
| `issuers.csv` | One issuer | `map-issuers` | `company_name`, `group_name` |
| `hnx_corrections.csv` | One doubtful cell of an HNX table | `clean-hnx` | `fixed_value`, `checked` |
| `news_labels.csv` | One checked notice | `classify-news` | `label`, `checked` |
| `late_status.csv` | One bond whose payment status is unclear | `track-late-payments` | `status`, `date`, `remaining_bn` |
| `public_matches.csv` | One confirmed pair of VSDC and VBMA records | `match-public` | the whole row |

`note` is free text in every file. The programs do not read it; use it for the source or the reason.

## `issuers.csv`

| Column | Meaning |
|---|---|
| `issuer_id` | Company code of HNX, or `N:` + 8 characters when the company is not in the HNX register |
| `hnx_name` | Name as written by HNX. Do not edit |
| `company_name` | Standard name |
| `group_name` | Group the issuer belongs to; the same text means the same group. Blank = stands alone |

- Company names start with the legal form: `CTCP`, `Công ty TNHH`, `Ngân hàng TMCP`, `Tổng công ty`. Every word is capitalised,
  abbreviations are written out, and former names are left out.
- Group names are short brand names, without the legal form: `Novaland`, `Vingroup`.
- Banks, securities companies and finance companies have no group: `group_name` stays blank, also when one owns the other
  (a bank and its securities company are two separate issuers).
- A new issuer is added at the end with a proposed name and no group.

## `hnx_corrections.csv`

The files in `data/staging/` stay as HNX served them. Corrections are applied to a copy, `data/interim/<table>_clean.csv`, which
every later step reads.

| Column | Meaning |
|---|---|
| `table`, `row_key`, `column` | The cell. `row_key` is the bond code, or `code\|posted date\|event date` in event tables |
| `hnx_value` | What HNX shows. If HNX changes it, the correction is no longer applied and a warning is printed |
| `rule` | The rule that found the cell; blank when added by hand |
| `suggested_value` | Proposal of the rule, if there is one |
| `fixed_value` | The right value, written as HNX writes it: `5.2`, `25-12-2022`, `2577 Ngày` |
| `checked` | `y` when done. `y` with a blank `fixed_value` keeps the HNX value |

| Rule | Finds |
|---|---|
| `rate_over_25` | Coupon above 25% a year (520 instead of 5.20) |
| `rate_zero_not_zero_coupon` | Coupon of 0 on a bond that is not zero-coupon |
| `issued_zero` | Issued quantity, value or face value of 0 |
| `issue_not_before_maturity` | Issue date on or after the maturity date |
| `issue_date_differs_release` | Issue date differs from the offering result |
| `tenor_number_too_big` | Tenor above 40 years: usually days entered as years |
| `bad_date` | Unreadable date |
| `event_before_issue` | Buyback, conversion or exercise before the issue date |
| `outstanding_is_after_buyback` | The balance after a buyback was entered as the balance before it |
| `retired_early_no_buyback` | Bond ended early and no buyback is recorded. Fill in the date in `full_buyback_date` |

**Principal repaid but not recorded by HNX.** Add a row by hand: `table` = `bond_list`, `row_key` = the bond code, `column` =
`principal_left 24-12-2026` (the date of the issuer's report), `hnx_value` = the outstanding quantity HNX shows, `fixed_value` = the principal
left in VND billion, `checked` = `y`. Add one row per report and keep the older ones. The step returns to the HNX value as soon as
HNX updates it.

## `news_labels.csv`

| Column | Meaning |
|---|---|
| `posted_at`, `company_name`, `title_clean` | The notice |
| `label` | The right label; see [news_labels.md](../../docs/news_labels.md). It applies to every notice with the same company and title |
| `why_check` | Why the rule's label is in doubt |
| `checked` | `y` when done. Only checked rows are used |

`classify-news` prints how many checked labels the current rules get right, so a change of the rules that breaks an old case is noticed.

## `late_status.csv`

One row per bond, added when news may change what the dashboard says. `python run.py track-late-payments` prints the open
questions with the notices to read.

| Question | Meaning | Answer needed |
|---|---|---|
| `page says late: paid?` | The issuer reports a full payment without naming the bond | yes |
| `page does not say late: late?` | A notice speaks of a late or unusual payment | yes |
| `late and silent for 12 months: paid?` | Late principal, no notice for 12 months, no half-yearly report | reminder |
| `HNX shows no repayment: principal left?` | The issuer reports a payment, HNX records no buyback | reminder |

| Column | Fill in |
|---|---|
| `status` | `late` = not fully paid, `paid` = fully paid, `same` = the news change nothing |
| `date` | For `paid`: the day it was paid (required). For `late`: the due date of the first payment missed; blank = date of the notice |
| `remaining_bn` | Principal left in VND billion, only for a bond past its maturity. Blank = last balance on HNX |

A question mark after an answer (`late?`) means that newer notices were posted. The answer still counts; check it, then remove the
question mark or change the answer.

For `principal left?`: if the document shows the same principal as HNX, answer `same`. If it shows less, first add a
`principal_left` row to `hnx_corrections.csv`, then answer `same`.

## `public_matches.csv`

`match-public` pairs VSDC and VBMA records of the same bond by code, issuer, dates and value. A weak match is used only when it is
confirmed here: `kind` = `confirm_match`, the VSDC code, and the row number in the VBMA file.
