# Data guide

What the data can tell, how the terms are defined, how the tables are built, and why. The columns are listed in the
[data dictionary](data_dictionary.md). Figures below were measured in December 2026 and are given to show the size of an issue.

| Section | Answers |
|---|---|
| [1](#1-what-the-data-can-and-cannot-tell) | What the data can and cannot tell |
| [2](#2-definitions) | Definitions: credit events, status, indicators |
| [3](#3-how-the-tables-are-built-and-checked) | How each table is built and checked |
| [4](#4-decisions-and-reasons) | Decisions and the reasons for them |
| [5](#5-glossary) | Vietnamese terms used by the sources |

## 1. What the data can and cannot tell

### Coverage

- **Credit events come from titles.** The pipeline reads the titles of HNX notices, not the attached documents. It knows which
  bond was late and when, but not the amount missed, the reason, or the new payment plan.
- **Notices without a bond code** can only be matched when the same company posted a coded payment notice within 10 minutes. Otherwise a
  person decides (`data/manual/late_status.csv`).
- **Notices start in February 2021**, and disclosure rules changed in 2022, 2024 and 2026. Credit-event rates before about 2023 are not
  comparable with later ones.
- **Offering results start in 2021.** The rate type (fixed, floating, mixed) is therefore missing for most older bonds: about 6% of
  outstanding VND value.
- **Buybacks before 2021 are thinly covered.** The missing amounts are shown as breaks in `private_bond_month`, not hidden.
- **Actual coupons after a reset are not available.** The dashboard uses the initial coupon.
- **Credit ratings** exist for about 1% of the bonds.

### Extensions that cannot be seen

HNX shows only the current maturity date. An extension is found when an older HNX table shows an earlier date, or when a notice says so.
It stays invisible when the bond was already overwritten at the first download and no notice names it. The bond code sometimes gives a
hint: `H79CH2123002` was issued in 2021 and due in 2023. Such cases are flagged `code_year_not_maturity` in
`data/qa/check_stock_flow.csv` but are not counted as extensions.

### Errors in the source

- Typing errors are found by rules and corrected in `data/manual/hnx_corrections.csv`; see its [README](../data/manual/README.md).
- An issue coupon of 0 on a coupon-paying bond means "not stated". It is left blank and excluded from averages.
- The balance of an HNX bond can be too high when the issuer repaid part of the principal and HNX did not record it. The pipeline
  lists the bonds where this is possible. For one bond the balance reported by the issuer is used, VND 1.3 trillion below HNX.
- HNX drops a bond from the outstanding list on its maturity date whether or not it was repaid. The dashboard therefore
  shows overdue principal separately, at the last balance known. It is an upper limit: part of it may have been repaid since.

### Public offerings

- VSDC is the main source. It registers private placements too, but only its list of public offerings is used here; private
  placements come from HNX.
- VBMA adds the sector, and the public offerings that are not on that list, mostly from before 2021.
- When the two sources differ, VSDC is used. VBMA often records the amount planned, VSDC the amount sold.
- VBMA's history does not record early buybacks. Known dates were added by hand; for two bonds the outcome is unknown and
  they are assumed to be outstanding until maturity.
- There is no credit-event data. The dashboard shows these bonds as performing and says so in its notes.
- Floating-rate bonds without a stated first coupon show a spread ("Ref + 2.25"), not a coupon.
- Private and public totals are added only when both sources were downloaded in the same month.
- Four bonds are both on HNX's list of private placements and on VSDC's list of public offerings. They are counted once, as private placements.

## 2. Definitions

### Private placement and public offering

- **Private placement**: sold to professional investors, not to the general public. Convertible bonds and bonds with warrants may
  also be sold to strategic investors (Decree 200/2026/ND-CP, Article 9, which replaced Decree 153/2020/ND-CP in 2026).
- **Public offering**: offered to the general public.

### Credit events

| Event | What it is | Date used |
|---|---|---|
| Extension | The bond now ends more than 31 days after an earlier maturity date, or a notice says the maturity was extended | The notice date or the old maturity, whichever is earlier |
| Late payment | A notice says principal or interest was not paid on time | The notice date |
| Change of payment method | A payment is made with other assets, or the payment plan is rescheduled | The notice date |

- A partial early repayment is **not** a credit event.
- A date moved by 31 days or less is treated as a correction, not an extension. An earlier date is not an extension either.
- `n_late_status` in the ledger counts general payment reports. They also cover payments made on time, so they are a weaker sign and
  do not set `credit_event`.

### Status of a bond

A bond with several problems takes the worst one: **late payment**, then **change of payment method**, then **extended**. An issuer
takes the worst status of its bonds.

- **Late principal** lasts until a notice says it was paid in full. A partial payment, or a payment in other assets, does not end it.
- **Late interest** lasts until a notice says it was paid, or until the next coupon date for which no delay is reported. Issuers
  rarely announce that a late coupon was paid.
- **Extended** and **change of payment method** last until the bond is repaid.

### Main indicators

| Indicator | Definition |
|---|---|
| Outstanding | Sum of `closing_value` at the end of the period, VND bonds only |
| New issuance | Value of every tranche in the month it was issued. New bonds are counted once, in the quarter of their first tranche |
| Average initial coupon, tenor | Weighted by issued value; coupons of 0 or blank are left out |
| New late-payment rate, 12 months | Bonds late for the first time in the last four quarters ÷ (bonds outstanding at the start and never late + bonds issued since). Counted in bonds, not value |
| Due in the next 12 months | Current balances by contractual maturity |
| Under credit events | Outstanding balance of bonds with a status other than performing. For late principal, the last balance before HNX removed the bond |

## 3. How the tables are built and checked

### Bonds: `private_bond_master.csv`, `terms_history.csv`

- The bond list is read again from the stored pages and must equal the staging table, or the step stops.
- Values are face value × quantity in the bond's own currency; nothing is converted.
- `terms_history.csv` keeps every maturity date seen in the bond list, offering results and buybacks, with the day it was
  first seen. That day is when HNX showed the change, not when it was announced.
- `new_maturity_date` is the last day the bond existed: extended maturity, full buyback or full conversion.

### Payments: `payment_ledger.csv`

- Coupon dates are counted back from the original maturity date. An extension continues the same cycle.
- A payment on a weekend or public holiday moves to the next business day (`pay_date_adj`).
- A late-payment notice belongs to the latest payment due up to 7 days after it was posted, at most 400 days back. An extension
  notice belongs to the next payment.
- A notice that fits no payment gets its own row, so no event is lost.

### Monthly balances: `private_bond_month.parquet`

- Each month: opening + issued − bought back − matured − break = closing.
- `break_value` is the part HNX's own tables do not explain. It is booked in the month with the evidence, with a reason in
  `data/qa/rollforward_breaks.csv`. The largest month is about 0.2% of outstanding; the self-test fails above 0.5%.
- A bond that HNX still shows with a balance after its maturity is `overdue_unpaid`. One that left the list without any evidence of
  repayment is `ended_unverified`; it is not counted as repaid.

### Issuers and groups: `issuer_map.csv`

- Issuer names are matched to the HNX company register after normalising their spelling. Each issuer has one standard name.
- Groups are assigned by hand in `data/manual/issuers.csv`: 302 of 934 issuers belong to one of 70 groups. A link nobody has recorded is not
  visible.
- Banks, securities companies and finance companies have no group. Each is shown on its own, also when one owns the other.

### Checks

| Check | Rule |
|---|---|
| Last month | `private_bond_month` equals `private_bond_master`, by currency and bond, or the build stops |
| Stock and flow | Issued − bought back = outstanding for each bond. About 98% agree; every other bond is listed with a reason |
| Extensions | Every extension notice must be visible in the ledger, or the build stops |
| Dashboard | Totals equal `private_bond_master`; Python and JavaScript give the same indicators for every quarter |
| Tables | No repeated key, unknown value or bond missing from `private_bond_master`, or the build stops |
| Self-test | Key results equal the recorded ones; a change must be recorded on purpose |
| Raw files | Every stored page still has the hash in its name |

## 4. Decisions and reasons

| Decision | Reason |
|---|---|
| Downloads are stored by SHA-256 and never changed | Any result can be traced to the page it came from, and any change is noticed |
| Coupon dates are counted back from maturity | Matches 186 of 202 rate notices; counting forward from the issue date matches 178 |
| Payments move to the next business day | Matches 173 of 183 payment dates in the notices |
| A missing coupon frequency is taken from bonds of the same issuer, only if they all agree | Right in 96.5% of cases when tested on 3,544 bonds with a known frequency |
| Principal is repaid in one amount at maturity | No HNX table contains a repayment schedule |
| Interest amounts are not computed | Most would be estimates, because rate resets are not available |
| An extension notice counts for 400 days before the old maturity | Avoids matching a notice about another extension. 99% of the matched notices are within 353 days |
| Monthly balances are built from events, and differences are shown | A balance forced to fit would hide gaps in the source |
| Late principal ends only with a notice of full payment | HNX removes a bond at maturity, paid or not |
| A person answers when a notice is ambiguous | A wrong "paid" or "late" is worse than a question |
| HNX column names are translated in one place (`src/transform/hnx_columns.py`) | Staging files stay as the source served them. Company names, titles and status texts are never translated |

## 5. Glossary

| Vietnamese | English |
|---|---|
| Trái phiếu doanh nghiệp (TPDN), riêng lẻ / ra công chúng | Corporate bond, private placement / public offering |
| Mã TP | Bond code |
| Kỳ hạn, ngày phát hành, ngày đáo hạn | Tenor, issue date, maturity date |
| Lãi suất phát hành | Coupon at issue |
| Cố định, Thả nổi, Kết hợp | Fixed, floating, mixed |
| Lưu hành toàn bộ, Lưu hành một phần, Hết lưu hành | Fully outstanding, partly outstanding, no longer outstanding |
| Hiệu lực, Hết hiệu lực, Hủy đăng ký | In force, no longer in force, deregistered |
| Mua lại trước hạn | Early buyback |
| Gia hạn, kéo dài kỳ hạn | Extension |
| Chậm thanh toán gốc, lãi | Late payment of principal, interest |
| Bất động sản | Real estate |
| Tổ chức tín dụng | Credit institutions |
| Kinh doanh chứng khoán | Securities |
| Xây dựng, Sản xuất, Năng lượng | Construction, manufacturing, energy |
| Thương mại, dịch vụ | Trade and services |
| Lĩnh vực khác, Không rõ | Other, unknown |
| CTCP, Công ty TNHH (MTV), Ngân hàng TMCP | Joint-stock company, (single-member) limited company, joint-stock commercial bank |
