"""pull-public / import-vbma: dry runs send nothing and write nothing; a run writes raw/public/ only, with
the request told apart by its body and the session token never logged. Network blocked in every test."""
import csv
import json
import os
import socket
import sys

import pytest
import requests

from conftest import ROOT
from src import paths
from src.io import public_rawstore
from src.io.public_rawstore import PublicRawStore
from src.io import web_vbma as vbma, web_vsdc as vsdc
from src.io.web_session import RawSession
from src.steps import import_vbma, pull_public
from src.transform.vbma_report_list import report_links, report_month
from src.transform.vsdc_html import list_body, list_rows, list_total, page_count, search_key, vp_token


class NetworkUsed(Exception):
    pass


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*a, **k):
        raise NetworkUsed("a network connection was attempted")
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(requests.Session, "request", blocked)


def state(*tops):
    out = {}
    for top in tops:
        for dirpath, _, names in os.walk(os.path.join(ROOT, top)):
            for nm in names:
                st = os.stat(os.path.join(dirpath, nm))
                out[os.path.join(dirpath, nm)] = (st.st_size, st.st_mtime_ns)
    return out


# ---------------------------------------------------------------- arguments and dry runs
@pytest.mark.parametrize("argv", [["vsdc", "--dry"], ["vsdc", "--list-only", "--dry"],
                                  ["vbma", "--since=2026-06", "--dry"]])
def test_dry_run_sends_nothing_and_writes_nothing(monkeypatch, capsys, argv):
    before = state("raw", "data")
    monkeypatch.setattr(sys, "argv", ["pull-public", *argv])
    pull_public.main()
    assert "DRY RUN" in capsys.readouterr().out
    assert state("raw", "data") == before


@pytest.mark.parametrize("argv, why", [
    ([], "which source"), (["hnx"], "unknown source"), (["vbma"], "needs --since"),
    (["vbma", "--since=2026-13"], "--since needs"), (["vsdc", "--since=2026-06"], "not an option"),
    (["vbma", "--since=2026-06", "--list-only"], "not an option"), (["vsdc", "--dry", "--dry"], "twice"),
    (["vsdc", "--full"], "unknown argument")])
def test_bad_arguments_stop_before_anything(argv, why):
    with pytest.raises(SystemExit) as e:
        pull_public.parse_args(argv)
    assert why in str(e.value)


def test_vbma_import_needs_a_note(tmp_path):
    f = tmp_path / "x.csv"
    f.write_bytes(b"a")
    with pytest.raises(SystemExit, match="--note is required"):
        import_vbma.parse_args([str(f)])
    assert import_vbma.parse_args([str(f), "--note=20/12/2026, internal use"]) == (
        str(f), "20/12/2026, internal use", False, False, "", False)
    assert import_vbma.parse_args([str(f), "--note=n", "--corrected", "--sheet=Sheet2", "--partial", "--dry"]) == (
        str(f), "n", True, True, "Sheet2", True)
    with pytest.raises(SystemExit, match="go with --corrected"):
        import_vbma.parse_args([str(f), "--note=n", "--sheet=Sheet2"])


def test_excel_named_csv_is_stored_as_xlsx():
    assert import_vbma.ext_of(b"PK\x03\x04" + b"\0" * 30 + b"xl/workbook.xml", "thi_truong_tpdn.csv") == ".xlsx"
    assert import_vbma.ext_of(b"a,b\n", "x.csv") == ".csv"


# ---------------------------------------------------------------- parsing used by the fetchers
LIST_PAGE = '<html><head><meta name="__VPToken" content="TOKEN123"></head><body></body></html>'


def search_answer(codes, total):
    rows = "".join(
        f'<tr><td>{i}</td><td><a href="/s-detail/{100 + i}">{c}</a></td><td>VN{c}</td><td>Công ty A</td>'
        f'<td>5 năm</td><td>01/01/2026</td><td>01/01/2031</td><td>1.000</td><td>Hiệu lực</td></tr>'
        for i, c in codes)
    return f"<table><tbody>{rows}</tbody></table><div id='d_total_rec'>Hiển thị:  1 - 10 / {total} bản ghi </div>"


def test_vsdc_list_parsing():
    assert vp_token(LIST_PAGE) == "TOKEN123"
    page = search_answer([(1, "AAA12601"), (2, "BBB12602")], 12)
    assert list_total(page) == 12 and page_count(12) == 2
    rows = list_rows(page)
    assert [r["vsdc_code"] for r in rows] == ["AAA12601", "BBB12602"] and rows[0]["detail_id"] == "101"
    assert search_key() == "||2,4|||VI|||||5"
    assert list_body(3) == {"SearchKey": "||2,4|||VI|||||5", "CurrentPage": 3, "RecordOnPage": 10,
                            "OrderBy": "", "OrderType": ""}


def test_vbma_report_month_from_link():
    assert report_month("https://vbma.org.vn/storage/reports/December2026/VIE_B%C3%A1o%20c%C3%A1o%20th%C3%A1ng%2011_cn.pdf") == "2026-11"
    assert report_month("https://vbma.org.vn/storage/reports/December2026/VIE_Báo cáo tháng 4_cn.pdf") == "2026-04"
    assert report_month("https://vbma.org.vn/storage/reports/January2026/VBMA_BAO%20CAO%20TTTP%20THANG%2012%202025.pdf") == "2025-12"
    assert report_month("https://vbma.org.vn/storage/reports/January2026/VIE_Báo cáo tháng 12_cn.pdf") == "2025-12"
    assert report_month("https://vbma.org.vn/storage/reports/May2026/other.pdf") is None
    page = ('<a href="/storage/reports/December2026/VIE_B%C3%A1o%20c%C3%A1o%20th%C3%A1ng%2011_cn.pdf">Tải xuống</a>'
            '<a href="/storage/reports/December2026/ENG_Monthly%20report%2011.pdf">Download</a>'
            '<a href="/storage/reports/December2026/VIE_B%C3%A1o%20c%C3%A1o%20th%C3%A1ng%2011_cn.pdf">x</a>')
    assert report_links(page) == [("2026-11", "https://vbma.org.vn/storage/reports/December2026/"
                                              "VIE_B%C3%A1o%20c%C3%A1o%20th%C3%A1ng%2011_cn.pdf")]


# ---------------------------------------------------------------- a run against a fake server
def fake_server(routes, sent):
    def request(self, method, url, **kw):
        sent.append((method, url, kw.get("json"), dict(kw.get("headers") or {})))
        body, ctype = routes(method, url, kw.get("json"))
        r = requests.Response()
        r.status_code, r._content, r.url = 200, body.encode("utf-8") if isinstance(body, str) else body, url
        r.headers["Content-Type"] = ctype
        r.request = requests.Request(method, url).prepare()
        return r
    return request


def test_vsdc_run_writes_raw_public_only_and_never_logs_the_token(monkeypatch, tmp_path):
    def routes(method, url, js):
        if url == vsdc.LIST_PAGE:
            return LIST_PAGE, "text/html"
        if url == vsdc.SEARCH:
            page = js["CurrentPage"]
            codes = [(i, f"C{i:03d}") for i in range((page - 1) * 10 + 1, min(page * 10, 12) + 1)]
            return search_answer(codes, 12), "text/html"
        return f"<html>detail {url}</html>", "text/html"
    sent = []
    monkeypatch.setattr(requests.Session, "request", fake_server(routes, sent))
    monkeypatch.setattr(vsdc, "PAUSE", 0)
    store = PublicRawStore(root=str(tmp_path))
    vsdc.main(RawSession(store, script="vsdc", run_id="r1"))

    assert len(sent) == 1 + 2 + 12
    assert all(h.get("__VPToken") == "TOKEN123" for m, _, _, h in sent if m == "POST")
    man = tmp_path / "raw" / "public" / "manifest.csv"
    assert man.exists() and not (tmp_path / "raw" / "manifest.csv").exists()
    text = man.read_text(encoding="utf-8-sig")
    assert "TOKEN123" not in text
    rows = list(csv.DictReader(text.splitlines()))
    posts = [r for r in rows if r["method"] == "POST"]
    assert len({(r["url"], r["request_body"]) for r in posts}) == 2          # same url, told apart by the body
    assert [json.loads(r["request_body"])["CurrentPage"] for r in posts] == [1, 2]
    assert all(r["path"].startswith("raw/public/pages/") and r["set_name"] == "r1" for r in rows)
    for r in rows:
        assert (tmp_path / r["path"]).exists()


@pytest.mark.parametrize("complete", [True, False])
def test_fetch_public_records_how_the_run_ended(monkeypatch, tmp_path, complete):
    """The whole command: every row carries the run id, and the last row says ok or failed."""
    def routes(method, url, js):
        if url == vsdc.LIST_PAGE:
            return LIST_PAGE, "text/html"
        return search_answer([(1, "C001")], 1 if complete else 12), "text/html"
    monkeypatch.setattr(requests.Session, "request", fake_server(routes, []))
    monkeypatch.setattr(vsdc, "PAUSE", 0)
    store = PublicRawStore(root=str(tmp_path))
    monkeypatch.setattr(public_rawstore, "PublicRawStore", lambda: store)
    monkeypatch.setattr(sys, "argv", ["pull-public", "vsdc", "--list-only"])
    if complete:
        pull_public.main()
    else:
        with pytest.raises(SystemExit, match="says 12 records"):
            pull_public.main()
    end = store.rows[-1]
    assert (end["kind"], end["script"], end["status"]) == ("run_end", "vsdc", "ok" if complete else "failed")
    assert json.loads(end["resp_headers"]) == {"argv": ["--list-only"], "outputs": {}}
    assert len(store.rows) > 1 and {r["set_name"] for r in store.rows} == {end["set_name"]} and len(end["set_name"]) == 32


def test_vsdc_run_stops_when_rows_are_missing(monkeypatch, tmp_path):
    def routes(method, url, js):
        if url == vsdc.LIST_PAGE:
            return LIST_PAGE, "text/html"
        return search_answer([(1, "C001")], 12), "text/html"            # every page answers the same row
    monkeypatch.setattr(requests.Session, "request", fake_server(routes, []))
    monkeypatch.setattr(vsdc, "PAUSE", 0)
    with pytest.raises(SystemExit, match="says 12 records"):
        vsdc.main(RawSession(PublicRawStore(root=str(tmp_path)), script="vsdc", run_id="r1"))


def test_vbma_run_takes_months_from_since_and_stores_pdfs_as_files(monkeypatch, tmp_path):
    def link(folder, m):
        return f'<a href="/storage/reports/{folder}/VIE_B%C3%A1o%20c%C3%A1o%20th%C3%A1ng%20{m}_cn.pdf">x</a>'
    pages = {1: link("December2026", 11) + link("December2026", 10),
             2: link("November2026", 9) + link("October2026", 8),
             3: link("September2026", 7)}

    def routes(method, url, js):
        if "reports/monthly" in url:
            return pages.get(int(url.rsplit("=", 1)[1]), ""), "text/html"
        return b"%PDF-1.4 " + url.encode(), "application/pdf"
    sent = []
    monkeypatch.setattr(requests.Session, "request", fake_server(routes, sent))
    monkeypatch.setattr(vbma, "PAUSE", 0)
    store = PublicRawStore(root=str(tmp_path))
    vbma.main(RawSession(store, script="vbma_monthly", run_id="r2"), ["--since=2026-09"])
    pdf_rows = [r for r in store.rows if r["kind"] == "attachment"]
    assert [r["link_name"] for r in pdf_rows] == ["2026-11", "2026-10", "2026-09"]
    assert all(r["path"].startswith("raw/public/files/") and r["path"].endswith(".pdf") for r in pdf_rows)
    assert sum("reports/monthly" in u for _, u, _, _ in sent) == 2        # page 2 holds 2026-08, so it stops


def test_public_store_keeps_its_own_folder(tmp_path):
    sha, rel, new = PublicRawStore(root=str(tmp_path)).put(b"abc", "files", ".xlsx")
    assert new and rel == f"raw/public/files/{sha[:2]}/{sha}.xlsx"
    assert paths.rel(paths.RAW_PUBLIC_MANIFEST) == "raw/public/manifest.csv"
    assert public_rawstore.IMPORT == "import"
