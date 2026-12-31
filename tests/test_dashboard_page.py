"""The dashboard page (src/report/dashboard_template.html), run in Node with a do-nothing DOM: links that keep the filters,
fake code in the texts of the sources, messages, and the view with no total. Skipped, and said so, without Node.js."""
import copy
import json
import os
import re
import subprocess
from urllib.parse import parse_qsl, urlencode

import pytest

from src import paths as P
from src.report import dashboard_data
from test_dashboard_kpis import check, market

PROBE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard_probe.js")
LAST = {"from": "2021Q2", "to": "2022Q2"}       # the default period of the small market below


def data(sectors=("Banks", "Real estate"), names=("Bank A", "Builder B")):
    """The market of test_dashboard_kpis with a second sector and issuer."""
    d = market()
    d["sectors"], d["credit_event_data_available"] = list(sectors), True
    d["fx"] = [{"ccy": "USD", "bn": 1.0, "n": 1}]
    six = [100.0] * 6
    d["issuers"] = [{"n": n, "g": "Group", "s": s, "o0": six, "o1": six, "ev": six, "nb": [1] * 6, "st": [2] * 6, "lc": six}
                    for s, n in enumerate(names)]
    d["events"] = [e | {"s": 0, "i": 0} for e in d["events"]]
    d["kpi_check"] = dashboard_data.kpis(d)
    d["asof_sources"] = {"hnx": d["asof"]}
    return d


def template():
    with open(P.DASHBOARD_TEMPLATE, encoding="utf-8") as f:
        return f.read()


def write_page(folder, private, markets=None, page=None):
    path = folder / "dashboard_template.html"
    path.write_text(dashboard_data.render(page or template(), "", private, markets), encoding="utf-8")
    return path


def open_page(path, *links):
    """What the page did, once per link."""
    node = check.find_node()
    if not node:
        pytest.skip("NOT RUN: Node.js not found, the page script was not tested")
    r = subprocess.run([node, PROBE, str(path), json.dumps(links)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def choices(hash_):
    return dict(parse_qsl(hash_.lstrip("#")))


# ---------------------------------------------------------------- links
@pytest.mark.parametrize("key, value", [
    ("view", "Y"), ("sector", "Real estate"), ("credit", "clean"), ("credit", "event"), ("comp", "status"), ("change", "ytd"),
    ("heat", "value"), ("wall", "Y"), ("event", "ext"), ("event", "pay"), ("issuer", "Builder B"), ("q", "Bank & Co"),
    ("sort", "name"), ("dir", "asc"), ("trend", "flows"), ("trend", "issS"), ("trend", "credit"), ("trend", "rate"), ("trend", "tenor")])
def test_a_link_opens_with_its_choice_and_the_page_writes_the_same_link(tmp_path, key, value):
    page = open_page(write_page(tmp_path, data()), "#" + urlencode({key: value}))[0]
    assert choices(page["hash"]) == {key: value} | (LAST | {"from": "2021Q1"} if key == "view" else LAST) and page["errors"] == [] and not page["linkmsg"]


def test_the_page_as_it_opens_has_a_plain_address(tmp_path):
    assert open_page(write_page(tmp_path, data()), "")[0]["hash"] == ""


def test_the_period_of_a_link(tmp_path):
    path = write_page(tmp_path, data())
    texts = ["from=2021Q2&to=2021Q4", "from=2021Q4&to=2021Q2", "view=Y&from=2021Q3&to=2021Q4", "to=2021Q3"]
    got = [choices(p["hash"]) for p in open_page(path, *("#" + t for t in texts))]
    assert got == [{"from": "2021Q2", "to": "2021Q4"}, {"from": "2021Q2", "to": "2021Q2"},
                   {"view": "Y", "from": "2021Q1", "to": "2021Q4"}, {"from": "2021Q2", "to": "2021Q3"}]


@pytest.mark.parametrize("text", [
    "nonsense", "%E0%A4%A", "from=2019Q1", "to=2099Q4", "from=2021Q9", "sector=Nowhere", "trend=__proto__", "market=constructor",
    "dir=toString", "view=q", "sort=x", "unknown=1"])
def test_a_wrong_value_is_left_at_its_default(tmp_path, text):
    page = open_page(write_page(tmp_path, data()), "#" + text)[0]
    assert page["hash"] == "" and page["errors"] == [] and not page["linkmsg"]


def test_an_issuer_outside_the_view_is_reported_without_its_name(tmp_path):
    path = write_page(tmp_path, data())
    for page in open_page(path, "#issuer=Fake+news", "#sector=Banks&issuer=Builder+B"):
        assert page["linkmsg"] and "issuer" not in choices(page["hash"])
        assert not any("Fake news" in h for h in page["html"])


def test_the_search_text_of_a_link_is_cut(tmp_path):
    page = open_page(write_page(tmp_path, data()), "#q=" + "a" * 500)[0]
    assert choices(page["hash"])["q"] == "a" * 100


# ---------------------------------------------------------------- market views
def test_views_and_their_dates(tmp_path):
    private, public, whole = data(), data(names=("Public C", "Public D")), data()
    public["asof_sources"] = {"vsdc": "2022-06-30"}
    whole["asof_sources"] = {"hnx": "2022-06-07", "vsdc": "2022-06-30"}
    path = write_page(tmp_path, private, {"public": public, "all": whole})
    one, two, both = open_page(path, "#issuer=Bank+A", "#market=public&issuer=Public+C", "#market=all")
    assert not one["linkmsg"] and choices(one["hash"]) == {"market": "all", "issuer": "Bank A"} | LAST
    assert choices(two["hash"]) == {"market": "public", "issuer": "Public C"} | LAST and not two["linkmsg"]
    assert both["hash"] == ""          # the whole market is what the page opens with
    assert both["datanote"] == ("HNX data as of 7 Jun 2022; VSDC data as of 30 Jun 2022. "
                                "Changes between these dates are included for public offerings only.")


def test_a_view_with_no_total_says_why(tmp_path):
    off = {"disabled": True, "reason": "different_months", "asof_sources": {"hnx": "2022-05-31", "vsdc": "2022-06-02"}}
    page = open_page(write_page(tmp_path, data(), {"public": data(), "all": off}), "#market=all&trend=credit")[0]
    assert "read in different months (HNX data as of 31 May 2022; VSDC data as of 2 Jun 2022)" in page["nototal"]
    assert page["hash"] == "#market=all" and page["errors"] == []


def test_the_page_opens_with_the_whole_market_when_it_has_a_total(tmp_path):
    off = {"disabled": True, "reason": "different_months", "asof_sources": {"hnx": "2022-05-31", "vsdc": "2022-06-02"}}
    page = open_page(write_page(tmp_path, data(), {"public": data(), "all": off}), "", "#event=ext")
    assert page[0]["nototal"] == "" and page[0]["hash"] == ""
    assert choices(page[1]["hash"]) == {"event": "ext", "market": "private"} | LAST


def test_event_table_dates_and_missing_notices(tmp_path):
    d = data()
    e = copy.deepcopy(d["events"][0])
    e.update(c="NOTICE1", q={"ext": [5]}, f={"ext": ["2022-04", 100.0]}, d={"ext": "2022-04-15"}, n={"ext": "2022-04-15"}, mo="2022-05-01", mn="2024-05-01")
    bare = copy.deepcopy(e) | {"c": "NONOTICE1", "d": {}, "n": {}}
    d["events"] += [e, bare]
    d["kpi_check"] = dashboard_data.kpis(d)
    table = next(h for h in open_page(write_page(tmp_path, d), "#event=ext")[0]["html"] if "Notice posted" in h)
    assert '<td class="l">01-05-2022 → 01-05-2024</td><td class="l">15-04-2022</td>' in table
    row = table[table.index("NONOTICE1"):]
    assert '<td class="l">04-2022</td>' in row and '<td class="l">01-05-2022 → 01-05-2024</td><td class="l"></td></tr>' in row


def test_no_event_data_is_a_field_not_a_label(tmp_path):
    d = data()
    d["credit_event_data_available"] = False
    text = " ".join(open_page(write_page(tmp_path, data(), {"public": d}), "#market=public")[0]["html"])
    assert "tracked for private placements only" in text and not re.search("no (credit-)?event data", text, re.I)


# ---------------------------------------------------------------- texts of the sources
FAKE = '"><img src=x onerror=alert(1)></script><!--<script>\'&'
NOT_TEXT = {"asof", "asof_sources", "last_month", "quarters", "kpi_check", "f", "fut"}     # dates and months, made by the code


def with_fake_code(value):
    if isinstance(value, dict):
        return {k: v if k in NOT_TEXT or k.endswith("_cols") else with_fake_code(v) for k, v in value.items()}
    if isinstance(value, list):
        return [with_fake_code(v) for v in value]
    return value + FAKE if isinstance(value, str) else value


def attacked():
    d = with_fake_code(data())
    for e in d["events"]:
        e.update(d=dict.fromkeys(e["f"], FAKE), n=dict.fromkeys(e["f"], FAKE), w="both", mo=FAKE, mn=FAKE)
    return d, copy.deepcopy(d)


def live_tags(pages):
    """Texts put into innerHTML where the fake code is still code."""
    return [h for p in pages for h in p["html"] if re.search(r"<(img|script|/script|!--)", h)]


LINKS = ["", "#market=public", "#event=ext", "#event=pay", "#trend=credit&comp=status", "#view=Y&heat=value", "#sort=pill",
         "#" + urlencode({"issuer": "Bank A" + FAKE}), "#" + urlencode({"sector": "Banks" + FAKE}),
         "#" + urlencode({"issuer": FAKE, "q": FAKE, "sector": FAKE, "trend": FAKE, "from": FAKE, "market": FAKE})]


def test_fake_code_in_every_source_text_and_link_stays_text(tmp_path):
    private, public = attacked()
    path = write_page(tmp_path, private, {"public": public})
    pages = open_page(path, *LINKS)
    assert live_tags(pages) == [] and [p["errors"] for p in pages] == [[]] * len(LINKS)
    assert any("&lt;img src=x" in h for p in pages for h in p["html"]), "the fake code never reached the page"


def test_fake_code_cannot_leave_the_data_block():
    private, public = attacked()
    count = lambda html: (html.count("<script"), html.count("</script"), html.count("<!--"), html.count("<img"))
    page = dashboard_data.render(template(), "", private, {"public": public})
    assert count(page) == count(dashboard_data.render(template(), "", data(), {"public": data()}))
    assert check.page_data(page) == json.loads(json.dumps(private))


def test_the_check_sees_a_page_that_does_not_escape(tmp_path):
    """The test above must be able to fail: the same page with esc() doing nothing."""
    page, n = re.subn(r"const esc=.*", "const esc=s=>String(s??'');", template())
    assert n == 1 and live_tags(open_page(write_page(tmp_path, attacked()[0], page=page), ""))


def test_the_page_runs_no_text_as_code():
    text = template()
    assert not re.search(r"\beval\(|new Function|document\.write|insertAdjacentHTML|outerHTML|\son\w+=\"", text)


# ---------------------------------------------------------------- failures
def test_data_that_cannot_be_read(tmp_path):
    path = write_page(tmp_path, data())
    path.write_text(path.read_text(encoding="utf-8").replace('{"asof"', '{asof'), encoding="utf-8")
    assert open_page(path, "")[0]["loading"] == "The data could not be loaded. Please reload the page."


def test_one_failed_chart_leaves_the_rest(tmp_path):
    page = template().replace("function wall(){", "function wall(){throw new Error('broken');", 1)
    got = open_page(write_page(tmp_path, data(), page=page), "")[0]
    assert len(got["errors"]) == 1 and "broken" in got["errors"][0] and got["loading"] == ""
    assert any("Bank A" in h for h in got["html"])


# ---------------------------------------------------------------- author
def test_author_line():
    line = dashboard_data.author_line({"name": "A <b>", "link": "https://example.com/?a=1&b=2"})
    assert line == ('By <a id="author" href="https://example.com/?a=1&amp;b=2" target="_blank" rel="noopener noreferrer">'
                    'A &lt;b&gt;</a>. ')
    assert dashboard_data.author_line({"name": "A", "link": ""}) == ""
    assert "By <a" not in dashboard_data.render(template(), "", data(), author={"name": "", "link": ""})
