"""The HNX company registry (company_list.csv, "TICKER - name"): lookup of an issuer by name."""
import difflib
from collections import defaultdict

from src.transform.issuer_names import TICKER_RE, loose_name, nfc, norm_name, short_hash, split_former

# Group brands: a group_name in data/manual/issuers.csv equal to one of these names gets the
# group_id "G:<key>" (e.g. G:novaland), the ids the dashboard has always used.
GROUP_BRANDS = {
    "novaland": "Novaland",
    "hung_thinh": "Hưng Thịnh",
    "sunshine": "Sunshine",
    "vingroup": "Vingroup",
    "trung_nam": "Trung Nam",
    "van_phu": "Văn Phú",
    "masan": "Masan",
    "becamex": "Becamex",
    "hagl": "Hoàng Anh Gia Lai",
}

FUZZY_MIN = 0.92


class Registry:
    """HNX company registry: ticker -> current name, former names; lookup by name."""

    def __init__(self, comp):
        self.name = {}
        self.by_norm, self.by_former, self.by_loose = {}, {}, defaultdict(set)
        for raw in comp["company_name"]:
            m = TICKER_RE.match(nfc(raw))
            if not m:
                continue
            t, full = m.group(1), m.group(2)
            cur, olds = split_former(full)
            self.name[t] = cur
            self.by_norm[norm_name(full)] = t
            self.by_norm[norm_name(cur)] = t
            self.by_loose[loose_name(cur)].add(t)
            for o in olds:
                self.by_former.setdefault(norm_name(o), t)
        self.loose_keys = list(self.by_loose)

    def resolve(self, raw):
        """Name string -> (issuer_id, relation)."""
        full = nfc(raw)
        m = TICKER_RE.match(full)
        if m and m.group(1) in self.name:
            return m.group(1), "registry"
        if m:                                       # ticker unknown to the registry
            full = m.group(2)
        cur, olds = split_former(full)
        for s in (full, cur):
            t = self.by_norm.get(norm_name(s))
            if t:
                return t, "same_name"
        t = self.by_former.get(norm_name(cur))
        if t:
            return t, "renamed"
        for o in olds:                              # the source shows the former name too
            t = self.by_norm.get(norm_name(o)) or self.by_former.get(norm_name(o))
            if t:
                return t, "renamed"
        lk = loose_name(cur)
        hits = self.by_loose.get(lk, set())
        if len(hits) == 1:
            return next(iter(hits)), "abbrev"
        best = difflib.get_close_matches(lk, self.loose_keys, n=2, cutoff=FUZZY_MIN)
        nid = "N:" + short_hash(lk)
        if best:
            return nid, "fuzzy"
        return nid, "unmatched"
