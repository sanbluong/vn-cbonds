# News labels

`classify-news` gives every HNX notice a label. The rules read the **title only** and are in `src/transform/news_rules.py`. Labels
checked by a person are in `data/manual/news_labels.csv` and replace the rule's answer.

## How a label is chosen

The rules are tried in order and the first match wins. A match gives a `detail` (for example `extension_maturity`), and each detail
belongs to one `label` (for example `extend`).

What happened comes before the type of document. "Bondholder resolution on extending the maturity" is an extension, not a resolution.

When checking by hand:

- Follow the main event named in the title. If there are several, follow the order of the rules.
- If the title does not say what happened, use `others` and write "read the document" in `note`.

## Labels used by the pipeline

A mistake in one of these changes the results.

| Label | Meaning | Typical words in the title | Easily confused with |
|---|---|---|---|
| `payment_late` | Principal or interest was not paid on time, or the title only reports a payment situation | chậm thanh toán, chưa thanh toán, quá hạn; tình hình thanh toán | On-time reports. General titles get the detail `payment_status_other`, which does not count as a credit event |
| `payment_late_update` | A payment made after a delay, or an update on it | sau khi chậm, thanh toán bổ sung | `payment_completion` |
| `payment_completion` | Everything due was paid | hoàn thành thanh toán, không còn dư nợ, tất toán | `payment_periodic` |
| `payment_nonstandard` | Paid with other assets (`payment_in_kind`) or in part (`payment_partial`) | bằng tài sản khác, một phần | Only `payment_in_kind` counts as a credit event |
| `extend` | The maturity or a payment date is moved | kéo dài kỳ hạn, gia hạn, thay đổi ngày đáo hạn | Moving the date of a buyback is `others` |

One detail of `others`, `payment_schedule_change` (a new payment plan), also counts as a change of payment method.

## Other labels

These are used for statistics only.

| Label | Meaning | Typical words in the title |
|---|---|---|
| `payment_periodic` | Regular report on payments: yearly, half-yearly or weekly | báo cáo tình hình thanh toán gốc lãi năm / bán niên |
| `fin_report` | Financial statements | báo cáo tài chính |
| `use_of_proceeds` | Report on the use of the money raised | sử dụng vốn |
| `commitments` | Report on commitments to bondholders | thực hiện cam kết |
| `int_rate_reset` | The rate that applies to the next interest period | lãi suất thực tế, xác định lãi suất |
| `int_rate_change` | The rate, the spread or the way it is set was changed | điều chỉnh lãi suất, biên độ lãi suất |
| `bondholder_resolution` | A resolution whose title does not say what was decided | nghị quyết người sở hữu trái phiếu |
| `repurchase` | Early buyback | mua lại trước hạn |
| `repurchase_mandatory` | Buyback the issuer is obliged to make, often after a breach | mua lại bắt buộc |
| `regulatory_action` | Penalty, suspension, merger or dissolution | xử phạt, đình chỉ, sáp nhập |
| `others` | Everything else, including vague titles | sửa đổi điều khoản, tài sản bảo đảm, đổi tên |

## Titles sent to a person

`classify-news` adds a row to `data/manual/news_labels.csv` when a rule may be wrong. The reason is in `why_check`:

| Reason | Meaning |
|---|---|
| `late-payment words but label ...` | The title speaks of a late payment, the label does not |
| `extension words but label ...` | The title speaks of an extension, the label does not |
| `title names no event` | Only the document says what happened |
| `no rule matches the title` | New wording |
| `buyback without 'trước hạn' ...`, `mandatory buyback ...` | May be part of the settlement of a late payment |
