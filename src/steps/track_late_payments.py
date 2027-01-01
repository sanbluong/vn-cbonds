"""Step 'track-late-payments': when each bond was late on a payment, from the notices and from the answers of a person where the
notices do not tell (rules in src/transform/payment_ledger.py: late_spells, and src/transform/late_status.py).

Input : data/final/payment_ledger.csv, private_bond_master.csv, data/interim/news_classified.csv, repurchase_clean.csv
        data/manual/late_status.csv     one row per bond: status (late / paid / same), date, remaining_bn, note by hand
Output: data/interim/late_periods.csv   one row per late period (the dashboard reads it)
        data/manual/late_status.csv     the questions for a person: a row for each bond whose state later news may change
Stops, and leaves both files as they were, when an answered row cannot be read: a bond marked as paid would
otherwise show as late on the public page.

Usage:  python run.py track-late-payments
"""
from src import paths as P
from src.step import Step

STEP = Step("track-late-payments",
            inputs=(P.LEDGER, P.BOND_MASTER, P.NEWS_CLASSIFIED, P.REPURCHASE_CLEAN, P.LATE_STATUS, P.RAW_MANIFEST),
            outputs=(P.LATE_PERIODS,))


def main():
    import os
    import sys

    from src.text import norm_code
    from src.io.manifest import snapshot_date
    from src.io.tables import read_csv, write_csv
    from src.transform import late_status as S
    from src.transform.payment_ledger import late_spells, load_notices

    asof = snapshot_date("bond_list").isoformat()
    led, news = read_csv(P.LEDGER), read_csv(P.NEWS_CLASSIFIED)
    notes = load_notices(news)
    old = read_csv(P.LATE_STATUS) if os.path.exists(P.LATE_STATUS) else None
    asked_before = S.as_table(old)
    hand, errors = S.read(asked_before, asof, S.notice_ids(news))
    if errors:
        sys.exit(f"{P.rel(P.LATE_STATUS)}: {len(errors)} row(s) to correct, {P.rel(P.LATE_PERIODS)} was not changed:\n  "
                 + "\n  ".join(f"ROW NOT USED {e}" for e in errors))
    pay = led[led["event_type"].eq("principal") & led["in_force"].eq("True")]
    final = pay.assign(code=pay["bond_code"].map(norm_code)).groupby("code")["scheduled_date"].max().to_dict()
    out = S.periods(late_spells(led, notes), hand, final, lambda n: late_spells(led, n), notes)
    table, again = S.ask(asked_before, S.with_dates(out), news, read_csv(P.BOND_MASTER),
                         read_csv(P.REPURCHASE_CLEAN), asof)
    if old is None or list(old.columns) != S.COLUMNS or not old.equals(table):
        write_csv(table, P.LATE_STATUS, quiet=True)
    write_csv(out, P.LATE_PERIODS)
    late = out[out["kind"].eq("principal") & out["end"].eq("")]
    print(f"as of {asof}: {late['code'].nunique()} bonds still late on their principal")
    live = S.not_due_with_amount(table, read_csv(P.BOND_MASTER))
    if live:
        print(f"remaining_bn is not used before the maturity: {', '.join(live)} (put it in {P.rel(P.HNX_CORRECTIONS)}, "
              "column 'principal_left <date>', see data/manual/README.md)")
    wait = S.waiting(table)
    must = wait[wait["question"].isin(S.MUST)]
    print(f"{P.rel(P.LATE_STATUS)}: {len(table) - len(wait)} bonds answered, {len(must)} to answer, "
          f"{len(wait) - len(must)} reminders")
    print("\n".join(f"  {x}" for x in S.to_do(table)))
    amounts = wait[wait["question"].eq(S.AMOUNT)]
    if len(amounts):
        print(f"  payment news to read, HNX shows no repayment since: {', '.join(amounts['bond_code'])} (less principal left than "
              f"on HNX: put it in {P.rel(P.HNX_CORRECTIONS)}, column 'principal_left <date>'; then status same)")
    if again:
        print(f"  answered late more than {S.SILENT_MONTHS} months ago, nothing heard since: {', '.join(again)}")


if __name__ == "__main__":
    main()
