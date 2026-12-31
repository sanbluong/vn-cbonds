"""Scraper shared by the two one-table lists of cbonds.hnx.vn: bonds (web_bond_list.py) and issuers
(web_company_list.py)."""
import json, os, re
from urllib.parse import urljoin

from src import paths
from src.io.tables import write_csv
from src.io.web_paging import all_pages
from src.io.web_session import TokenClient, ajax_headers, new_session, secure_ssl, text_of
from src.transform import hnx_html as H

PAGE_SIZE = 100

# site.js: $(document).ajaxSend(... request.setRequestHeader("CP-TOKEN", token))
VARIANTS = [("header CP-TOKEN", "CP-TOKEN", False), ("cookie only", None, False),
            ("header RequestVerificationToken", "RequestVerificationToken", False),
            ("header X-CSRF-TOKEN", "X-CSRF-TOKEN", False), ("token in JSON body", None, True)]


def dump_token_hints(s, page_url):
    """Print code snippets that mention the token, to find how the site sends it."""
    from bs4 import BeautifulSoup
    print("\nAll variants were rejected. Token-related code found in the site scripts:")
    soup = BeautifulSoup(s.get(page_url, timeout=30).text, "html.parser")
    pat = re.compile(r".{0,200}(RequestVerificationToken|ajaxSetup|ajaxPrefilter|ajaxSend|CP-TOKEN|X-CSRF|XSRF).{0,300}", re.S)
    sources = [("inline", sc.string) for sc in soup.find_all("script") if sc.string]
    for src in [sc["src"] for sc in soup.find_all("script", src=True)]:
        if src.startswith("/js/") and "jquery" not in src and "bootstrap" not in src:
            sources.append((src, s.get(urljoin(page_url, src), timeout=30).text))
    hints = [(label, m.group(0)) for label, js in sources for m in pat.finditer(js)]
    for label, text in hints[:10]:
        print(f"[{label}]", re.sub(r"\s+", " ", text)[:500])
        print("....")
    raise SystemExit(1)


def fetch_list(session, page_url, table_id, search_keys, to_frame, path):
    """Fetch every page of the list and write `path`; the file is left unchanged when rows are missing.
    to_frame(rows, cols) -> the table to write, which is returned."""
    secure_ssl()
    s = session or new_session()
    client = TokenClient(s, page_url, VARIANTS)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    client.refresh()

    def post(page, extra_headers, in_body):
        body = {"SearchKeys": search_keys, "CurrentPage": page, "NumberRecordOnPage": str(PAGE_SIZE)}
        if in_body:
            body["__RequestVerificationToken"] = client.token
        headers = ajax_headers(page_url, "application/json;charset=utf-8") | extra_headers
        return text_of(lambda: s.post(page_url, data=json.dumps(body), headers=headers, timeout=60), f"page {page}")

    def fetch(page):
        html = client.send(lambda hdr, in_body: post(page, hdr, in_body), on_reject=lambda: dump_token_hints(s, page_url))
        cols, rows, total = H.parse_list_table(html, table_id, page_url)
        if page > 1:
            return cols, rows, None              # the total of the first page counts
        print("Total records reported by the page:", total)
        return cols, rows, total

    cols, rows, total = all_pages(fetch, PAGE_SIZE)
    if not rows:
        raise SystemExit("No rows fetched")
    if total and len(rows) < total:
        raise SystemExit(f"Only {len(rows)} of the {total} rows the page reports were fetched: "
                         f"{paths.rel(path)} left unchanged")
    df = to_frame(rows, cols)
    write_csv(df, path, quiet=True)
    print(f"\n-> {path}: {len(df)} rows (page reported {total})")
    return df
