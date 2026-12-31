"""HTML parsing of cbonds.hnx.vn pages: small hand-made pages, and a replay of the pages stored in raw/
(read only, never a request) against the staging tables."""
import os

import pandas as pd
import pytest

from src import paths
from src.transform import hnx_html as H
from src.transform.table_utils import as_text

PAGE = """<html><head><meta name="__RequestVerificationToken" content="tok123"></head><body>
<p>Tổng số 1.234 bản ghi</p>
<table id="tbBond"><thead><tr><th>STT</th><th>Mã TP</th><th>Ngày phát hành</th><th>Khối lượng</th>
<th>Mã TP</th><th>File đính kèm</th></tr></thead>
<tbody>
<tr><td>1</td><td>ABC12301</td><td>05/01/2023</td><td>1,000</td><td>x</td><td><a href="/f/1.pdf">a</a></td></tr>
<tr><td colspan="6">Không có dữ liệu</td></tr>
<tr><td>2</td><td>XYZ</td><td>bad</td><td>n/a</td><td>y</td><td></td></tr>
</tbody></table></body></html>"""


def test_token_and_uniq():
    assert H.token_from_html(PAGE) == "tok123"
    assert H.token_from_html("<html></html>") is None
    assert H.uniq(["a", "b", "a", "a"]) == ["a", "b", "a_2", "a_3"]


def test_parse_list_table_and_clean():
    cols, rows, total = H.parse_list_table(PAGE, "tbBond", H.BOND_LIST_URL)
    assert total == 1234
    assert cols == ["STT", "Mã TP", "Ngày phát hành", "Khối lượng", "Mã TP_2", "File đính kèm"]
    assert len(rows) == 2                      # placeholder row dropped
    assert rows[0][5] == "https://cbonds.hnx.vn/f/1.pdf"
    df = H.bond_list_frame(rows, cols)
    assert df["Ngày phát hành"].tolist() == ["05-01-2023", "bad"]
    assert df["Khối lượng"].tolist() == [1000, "n/a"]
    assert df["STT"].tolist() == [1, 2]


def test_cbonds_tables_date_only():
    html = ('<div id="release-result"><table><tr><th>Ngày đăng tin</th><th>Giá trị</th><th>c</th></tr>'
            '<tr><td>03/02/2024 10:30</td><td>2.5</td><td>z</td></tr></table></div>')
    t = H.parse_cbonds_tables(html, {"release-result": "release"})
    assert t[0]["container"] == "release-result"
    df = H.clean_table(pd.DataFrame(t[0]["rows"], columns=t[0]["cols"]), H.CBONDS_NUM, keep_time=False)
    assert df.iloc[0].tolist() == ["03-02-2024", 2.5, "z"]


def test_misfiled_foreign():
    def tbl(cid, rows):
        return {"container": cid, "cols": ["STT", "Ngày đăng tin", "Tên DN", "Mã TP"], "rows": rows}
    dom = [["1", "30/09/2026", "TCHC", "TCO42501"], ["2", "16/03/2026", "HAH", "HAHH2328001"]]
    intl = [["1", "16/10/2026", "NVL", "NVLD2126009", "USD"]]
    same = [r + ["VNĐ"] for r in dom]               # international table holding the domestic rows
    tables = [tbl("convert-result", dom), tbl("convert-result-foreign", same),
              tbl("release-result", dom), tbl("release-result-foreign", intl),
              tbl("right-result", []), tbl("right-result-foreign", [])]
    assert H.misfiled_foreign(tables) == {"convert-result-foreign"}
    assert H.misfiled_foreign([tbl("convert-result", dom), tbl("convert-result-foreign", intl)]) == set()


def test_news_tables_and_clean():
    html = ('<p>Tổng số 7 bản ghi</p><table id="t0"><thead><tr><th>STT</th><th>Ngày đăng tin</th>'
            '<th>File đính kèm</th></tr></thead><tbody><tr><td>1</td><td>01/03/2024 08:05</td>'
            '<td><a onclick="ViewFile(\'35101\', \'2\')">x</a></td></tr></tbody></table>')
    t = H.parse_news_tables(html)
    assert t[0]["total"] == 7 and t[0]["rows"][0][2] == "35101|2"
    df = H.clean_news(pd.DataFrame(t[0]["rows"], columns=t[0]["cols"]))
    assert df.iloc[0].tolist() == ["1", "01-03-2024 08:05", "35101", "2"]


def test_merge_window():
    old = pd.DataFrame({"STT": ["1", "2"], "Ngày đăng tin": ["10-01-2024", "01-06-2024"], "v": ["a", "b"]})
    new = pd.DataFrame({"STT": ["1"], "Ngày đăng tin": ["02-06-2024"], "v": ["c"]})
    merged, removed, added = H.merge(old, new, pd.Timestamp("2024-03-01"))
    assert (removed, added) == (1, 1)
    assert merged["v"].tolist() == ["c", "a"] and merged["STT"].tolist() == ["1", "2"]
    assert H.merge(old, new.rename(columns={"v": "w"}), pd.Timestamp("2024-03-01")) is None
    assert H.page_all_older(["Ngày đăng tin"], [["01/01/2020"]], pd.Timestamp("2024-01-01"))
    assert not H.page_all_older(["Ngày đăng tin"], [["01/01/2020"]], None)


# ---------------------------------------------------------------- replay of raw/ (read only)
def last_run_pages(script):
    if not os.path.exists(paths.RAW_MANIFEST):
        pytest.skip("no raw/manifest.csv")
    from src.io.manifest import complete_run, read_manifest, run_pages
    run = complete_run(read_manifest(), script)
    if run is None or run.empty:
        pytest.skip(f"no complete {script} fetch in raw/")
    return run_pages(run)


@pytest.mark.parametrize("script,table,url,num,staged", [
    ("bond_list", H.BOND_LIST_TABLE, H.BOND_LIST_URL, H.BOND_LIST_NUM, paths.BOND_LIST),
    ("company_list", H.COMPANY_LIST_TABLE, H.COMPANY_LIST_URL, H.COMPANY_LIST_NUM, paths.COMPANY_LIST),
])
def test_replay_raw_pages_equals_staging(script, table, url, num, staged):
    cols, rows = None, []
    for rel in last_run_pages(script)["path"]:
        c, rs, _ = H.parse_list_table(open(paths.from_rel(rel), encoding="utf-8").read(), table, url)
        if rs:
            cols, rows = c, rows + rs
    df = as_text(H.list_frame(rows, cols, lambda d: H.clean_table(d, num)))
    st = pd.read_csv(staged, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    assert list(df.columns) == list(st.columns)
    assert df.equals(st)


# ---------------------------------------------------------------- scrapers: no partial file is ever written
class _Resp:
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status


class _FakeSession:
    """Answers GET with a page holding a token and every POST with the next answer in `posts`."""
    def __init__(self, posts):
        self.posts, self.headers = list(posts), {}

    def get(self, url, **kw):
        return _Resp('<meta name="__RequestVerificationToken" content="t">')

    def post(self, url, **kw):
        a = self.posts.pop(0) if len(self.posts) > 1 else self.posts[0]
        if isinstance(a, Exception):
            raise a
        return a


def _list_page(n_rows, total):
    rows = "".join(f"<tr><td>{i}</td><td>B{i}</td><td>01/01/2024</td></tr>" for i in range(1, n_rows + 1))
    return (f"<p>Tổng số {total} bản ghi</p><table id='tbBond'><thead><tr><th>STT</th><th>Mã TP</th>"
            f"<th>Ngày phát hành</th></tr></thead><tbody>{rows}</tbody></table>")


def test_text_of_retries_then_stops(monkeypatch):
    import requests
    from src.io import web_session as S
    monkeypatch.setattr(S.time, "sleep", lambda s: None)
    s = _FakeSession([requests.ConnectionError("x"), _Resp("", 503), _Resp("ok")])
    assert S.text_of(lambda: s.post("u"), "p") == "ok"          # broken connection, then 503, then fine
    with pytest.raises(SystemExit, match="HTTP 404"):
        S.text_of(lambda: _Resp("", 404), "p")
    with pytest.raises(SystemExit, match="after 3 tries"):
        S.text_of(lambda: _Resp("", 500), "p")


def test_bond_list_keeps_the_old_file_when_rows_are_missing(monkeypatch, tmp_path):
    from src.io import web_bond_list as bond_list
    out = tmp_path / "bond_list.csv"
    out.write_text("old", encoding="utf-8")
    monkeypatch.setattr(paths, "BOND_LIST", str(out))
    with pytest.raises(SystemExit, match="Only 2 of the 5 rows"):
        bond_list.main(session=_FakeSession([_Resp(_list_page(2, 5))]))
    assert out.read_text(encoding="utf-8") == "old"
    bond_list.main(session=_FakeSession([_Resp(_list_page(2, 2))]))      # complete: written
    assert pd.read_csv(out, dtype=str)["Mã TP"].tolist() == ["B1", "B2"]


def test_cbonds_writes_nothing_when_a_table_fails(monkeypatch, tmp_path):
    from src.io import web_cbonds as cbonds, web_paging as paging
    rows = "".join(f"<tr><td>{i}</td><td>0{i % 9 + 1}/01/2024</td><td>C</td><td>B{i}</td></tr>" for i in range(10))
    page = ("<div id='release-result'><table><thead><tr><th>STT</th><th>Ngày đăng tin</th><th>Doanh nghiệp</th>"
            f"<th>Mã TP</th></tr></thead><tbody>{rows}</tbody></table></div>")
    monkeypatch.setattr(paging.time, "sleep", lambda s: None)
    monkeypatch.setattr(paths, "staging", lambda name: str(tmp_path / name))
    monkeypatch.setattr(cbonds, "OUT_DIR", str(tmp_path))
    with pytest.raises(SystemExit, match="release failed: no file written"):
        cbonds.main(session=_FakeSession([_Resp(page)]), argv=["--full"])   # same 10 rows whatever the page size
    assert os.listdir(tmp_path) == []
