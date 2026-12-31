# Payments due and credit events (data to 2026-12-30)

Private placements only. Written by `python run.py build-payment-ledger`. One payment = one coupon or principal of one bond. A payment has a credit event when:

- the bond was **extended**, or a notice announced an extension;
- a notice says it was **late**, or was **paid after a delay**;
- the **payment method was changed**, for example to property instead of cash.

One payment can have several of these. **General reports** on the payment situation are counted apart and are not a credit event, because they also cover payments made on time.

Notices that name a bond and were matched to a payment: 1,462 of 2,011. Not matched: no payment due near the notice (432); bond has no payment calendar (117).

## 1. Payments due, by year

A few issuers extend whole series of bonds at once. The last rate leaves out the five issuers with the most bonds in a credit event: CTCP Đầu Tư Phát Triển Bất Động Sản TNR Holdings Việt Nam; CTCP Bất Động Sản Hano - Vid; CTCP Bất Động Sản Mỹ; CTCP Đầu Tư và Cho Thuê Tài Sản TNL; CTCP Tập Đoàn Sovico.

| Year | Payments due | Bonds | Extended | Late | Paid after a delay | Method changed | With a credit event | Rate | Rate without the top 5 issuers | General reports |
|---|---|---|---|---|---|---|---|---|---|---|
| 2019 | 1,269 | 889 | 0 | 0 | 0 | 0 | 0 | 0.0% | 0.0% | 0 |
| 2020 | 4,346 | 2,564 | 0 | 0 | 0 | 0 | 0 | 0.0% | 0.0% | 0 |
| 2021 | 7,575 | 3,592 | 0 | 0 | 0 | 0 | 0 | 0.0% | 0.0% | 0 |
| 2022 | 8,529 | 3,894 | 2 | 11 | 0 | 0 | 12 | 0.1% | 0.2% | 8 |
| 2023 | 6,489 | 3,214 | 72 | 209 | 0 | 5 | 272 | 4.2% | 4.7% | 41 |
| 2024 | 4,558 | 2,481 | 87 | 131 | 10 | 14 | 216 | 4.7% | 4.8% | 50 |
| 2025 | 4,458 | 2,353 | 467 | 94 | 18 | 6 | 559 | 12.5% | 3.5% | 68 |
| 2026 | 3,447 | 2,105 | 39 | 29 | 5 | 1 | 70 | 2.0% | 2.5% | 52 |

## 2. Bonds with their first credit event in the year

Bonds at risk = bonds outstanding at some time in the year without an earlier credit event.

| Year | Bonds at risk | First credit event | Rate |
|---|---|---|---|
| 2019 | 1,592 | 0 | 0.0% |
| 2020 | 3,727 | 0 | 0.0% |
| 2021 | 4,670 | 0 | 0.0% |
| 2022 | 4,636 | 12 | 0.3% |
| 2023 | 4,113 | 277 | 6.7% |
| 2024 | 3,392 | 118 | 3.5% |
| 2025 | 3,285 | 475 | 14.5% |
| 2026 | 2,758 | 21 | 0.8% |

## 3. By sector (payments due from 2023)

| Sector | Payments due | Bonds | With a credit event | Rate |
|---|---|---|---|---|
| Real estate | 8,478 | 1,701 | 901 | 10.6% |
| Banks | 3,207 | 1,543 | 0 | 0.0% |
| Manufacturing | 2,143 | 357 | 75 | 3.5% |
| Other activities | 2,109 | 495 | 71 | 3.4% |
| Trade & services | 1,529 | 352 | 33 | 2.2% |
| Securities | 683 | 129 | 0 | 0.0% |
| Construction | 630 | 91 | 27 | 4.3% |
| Energy | 173 | 24 | 10 | 5.8% |

## 4. Bonds with at least one credit event

914 of 7,037 bonds.

| First event | Bonds |
|---|---|
| Extension | 705 |
| Late payment | 197 |
| Change of payment method | 12 |

### Issuers with the most bonds in a credit event

| Issuer | Bonds | Payments with a credit event |
|---|---|---|
| CTCP Đầu Tư Phát Triển Bất Động Sản TNR Holdings Việt Nam | 140 | 140 |
| CTCP Bất Động Sản Hano - Vid | 120 | 120 |
| CTCP Bất Động Sản Mỹ | 110 | 110 |
| CTCP Đầu Tư và Cho Thuê Tài Sản TNL | 80 | 80 |
| CTCP Tập Đoàn Sovico | 58 | 58 |
| CTCP Tập Đoàn Đầu Tư Địa Ốc No Va | 34 | 58 |
| CTCP Dịch Vụ - Thương Mại Thành Phố Hồ Chí Minh | 20 | 100 |
| CTCP Hưng Thịnh Land | 19 | 39 |
| CTCP Địa Ốc Phú Long | 18 | 18 |
| Tổng CTCP Thương Mại Xây Dựng | 13 | 13 |
| CTCP Điện Mặt Trời Trung Nam | 12 | 28 |
| CTCP Sovico | 11 | 11 |
| Công ty TNHH Saigon Glory | 10 | 15 |
| Công ty TNHH Điện Mặt Trời Trung Nam Thuận Nam | 7 | 7 |
| CTCP Dịch Vụ Giải Trí Hưng Thịnh Quy Nhơn | 5 | 15 |

## Limits

- Notices exist only from February 2021, and the disclosure duty changed with Decree 65/2022, Circular 76/2024 and Circular 138/2026, so rates before 2023 cannot be compared with later ones.
- Notice labels are read from the titles (`src/transform/news_rules.py`), not from the attached documents.
- A notice without a bond code is not matched. One notice counts for the nearest payment only: later payments of a bond in default that have no notice of their own are not counted.
- 144 bonds have no coupon calendar (principal rows only).
