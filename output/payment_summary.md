# Payments due and credit events (data to 2026-12-30)

Written by `python run.py build-payment-ledger`. One payment = one coupon or principal of one bond. A payment has a credit event (`credit_event`) when the principal was extended instead of repaid, when a late-payment notice was posted (`late_notice`), or when a later payment after a delay was reported (`late_update`). `late_status` (payment reports filed as late) is counted apart, because these reports also cover payments made on time.

Notices that name a bond and were matched to a payment: 1,462 of 2,011. Not matched, by reason: no_payment_in_window: 432; bond_not_in_schedule: 117.

## 1. Payments due, by year

`rate_excl_top5_issuers` leaves out the five issuers with the most bonds in a credit event (Công ty cổ phần đầu tư phát triển bất động sản TNR holdings Việt Nam; CTCP Bất động sản Hano-vid; CTCP bất động sản Mỹ; Công ty Cổ phần đầu tư và cho thuê tài sản TNL; Công ty Cổ phần Tập đoàn Sovico).

| year | payments | bonds | extended | late_notice | late_update | late_status | credit_event | credit_event_rate | rate_excl_top5_issuers |
|---|---|---|---|---|---|---|---|---|---|
| 2019 | 1269 | 889 | 0 | 0 | 0 | 0 | 0 | 0.0% | 0.0% |
| 2020 | 4346 | 2564 | 0 | 0 | 0 | 0 | 0 | 0.0% | 0.0% |
| 2021 | 7575 | 3592 | 0 | 0 | 0 | 0 | 0 | 0.0% | 0.0% |
| 2022 | 8529 | 3894 | 2 | 11 | 0 | 8 | 12 | 0.1% | 0.2% |
| 2023 | 6489 | 3214 | 19 | 209 | 0 | 41 | 272 | 4.2% | 4.7% |
| 2024 | 4558 | 2481 | 55 | 131 | 10 | 50 | 216 | 4.7% | 4.8% |
| 2025 | 4458 | 2353 | 447 | 94 | 18 | 68 | 559 | 12.5% | 3.5% |
| 2026 | 3447 | 2105 | 21 | 29 | 5 | 52 | 70 | 2.0% | 2.5% |

## 2. Bonds with their FIRST credit event in the year

`bonds_at_risk` = bonds outstanding at some time in the year without an earlier credit event.

| year | bonds_at_risk | first_credit_event | rate |
|---|---|---|---|
| 2019 | 1592 | 0 | 0.0% |
| 2020 | 3727 | 0 | 0.0% |
| 2021 | 4670 | 0 | 0.0% |
| 2022 | 4636 | 12 | 0.3% |
| 2023 | 4113 | 277 | 6.7% |
| 2024 | 3392 | 118 | 3.5% |
| 2025 | 3285 | 475 | 14.5% |
| 2026 | 2758 | 21 | 0.8% |

## 3. By sector (payments due from 2023)

| sector | payments | bonds | credit_event | rate |
|---|---|---|---|---|
| Real estate | 8478 | 1701 | 901 | 10.6% |
| Banks | 3207 | 1543 | 0 | 0.0% |
| Manufacturing | 2143 | 357 | 75 | 3.5% |
| Other activities | 2109 | 495 | 71 | 3.4% |
| Trade & services | 1529 | 352 | 33 | 2.2% |
| Securities | 683 | 129 | 0 | 0.0% |
| Construction | 630 | 91 | 27 | 4.3% |
| Energy | 173 | 24 | 10 | 5.8% |

## 4. Bonds with at least one credit event

914 of 7,037 bonds.

| first_event | count |
|---|---|
| extended | 705 |
| late_notice | 197 |
| pay_change | 12 |

### Issuers with the most bonds in a credit event

| issuer | bonds | events |
|---|---|---|
| Công ty cổ phần đầu tư phát triển bất động sản TNR holdings Việt Nam | 140 | 140 |
| CTCP Bất động sản Hano-vid | 120 | 120 |
| CTCP bất động sản Mỹ | 110 | 110 |
| Công ty Cổ phần đầu tư và cho thuê tài sản TNL | 80 | 80 |
| Công ty Cổ phần Tập đoàn Sovico | 58 | 58 |
| Công ty Cổ phần Tập đoàn Đầu tư Địa ốc No Va | 34 | 58 |
| Công ty cổ phần Dịch vụ - Thương mại Thành phố Hồ Chí Minh | 20 | 100 |
| CTCP Hưng Thịnh Land | 19 | 39 |
| CTCP ĐỊA ỐC PHÚ LONG | 18 | 18 |
| Tổng Công ty Cổ phần Thương mại Xây dựng | 13 | 13 |
| CÔNG TY CỔ PHẦN ĐIỆN MẶT TRỜI TRUNG NAM | 12 | 28 |
| Công ty cổ phần Sovico | 11 | 11 |
| Công ty TNHH Saigon Glory | 10 | 15 |
| Công ty TNHH Điện mặt trời Trung Nam Thuận Nam | 7 | 7 |
| CTCP Dịch vụ Giải trí Hưng Thịnh Quy Nhơn | 5 | 15 |

## Limits

- Notices exist only from February 2021, and the disclosure duty changed with Decree 65/2022, Circular 76/2024 and Circular 138/2026, so rates before 2023 cannot be compared with later ones.
- Notice labels are read from the titles (`src/transform/news_rules.py`), not from the attached documents.
- A notice without a bond code is not matched. One notice counts for the nearest payment only: later payments of a bond in default that have no notice of their own are not counted.
- 144 bonds have no coupon calendar (principal rows only).
