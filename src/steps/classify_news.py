"""Step 'classify-news': news titles -> labels (rules in src/transform/news_rules.py).

Input : data/staging/news_periodic.csv, news_irregular.csv, news_other.csv
        data/manual/news_labels.csv     news checked by hand: label = the right label, filled in with the rule
                                        label and overwritten where it is wrong; used once checked = y
Output: data/interim/news_classified.csv one row per disclosure (OUT_COLS)
        data/manual/news_labels.csv     new titles the rules may get wrong (why_check) appended, checked empty;
                                        a random sample appended with --new-labels; hand-filled cells kept

Usage:  python run.py classify-news [--new-labels]
"""
from src import paths as P
from src.step import Step

STEP = Step("classify-news",
            inputs=(*P.NEWS_LISTS.values(), P.NEWS_LABELS),
            outputs=(P.NEWS_CLASSIFIED,))


def previous_labels(path):
    """Labels of the previous run by posted_at|company|title, to show what the new rules moved."""
    import os

    from src.io.tables import read_csv
    if not os.path.exists(path):
        return None
    try:
        o = read_csv(path)
        if "label" in o.columns:
            o["_k"] = o["posted_at"] + "|" + o["company_name"] + "|" + o["title_clean"]
            return o.drop_duplicates("_k").set_index("_k")["label"]
    except Exception:
        return None
    return None


def main():
    import os
    import sys

    import pandas as pd

    from src.io.tables import read_csv, write_csv
    from src.transform import news_rules as N
    from src.transform.hnx_columns import in_english

    pd.set_option("display.width", 250, "display.max_rows", 300, "display.max_colwidth", 90)
    frames = []
    for src, path in P.NEWS_LISTS.items():
        d = in_english(read_csv(path))
        d["source"] = src
        frames.append(d)
    df = pd.concat(frames, ignore_index=True)
    old = previous_labels(P.NEWS_CLASSIFIED)

    df = N.classify(df)
    N.print_summary(df, old)

    hand = None
    if os.path.exists(P.NEWS_LABELS):
        hand = N.check_labels(df, read_csv(P.NEWS_LABELS))
    if hand is None or "--new-labels" in sys.argv:
        hand = N.check_labels(df, N.new_labels(df, hand))
    table, added = N.queue_labels(df, hand)
    df, n = N.apply_labels(df, hand)
    print(f" news rows whose label comes from the hand-checked labels and differs from the rules: {n}")

    P.ensure_dirs()
    write_csv(df[N.OUT_COLS], P.NEWS_CLASSIFIED, quiet=True)
    print(f"\n-> {P.rel(P.NEWS_CLASSIFIED)} ({len(df)} rows, {len(N.OUT_COLS)} columns)")

    before = None
    if os.path.exists(P.NEWS_LABELS):
        before = read_csv(P.NEWS_LABELS)
    if before is None or list(before.columns) != N.LABEL_COLUMNS or not before.equals(table.astype(str)):
        write_csv(table, P.NEWS_LABELS, quiet=True)
        print(f"-> {P.rel(P.NEWS_LABELS)} written ({len(table)} rows, {added} new)")
    open_ = table[table["why_check"].ne("") & ~table["checked"].map(N.is_checked)]
    print(f" news_labels.csv: {len(open_)} rows wait for a hand check (why_check filled, checked empty)")

if __name__ == "__main__":
    main()
