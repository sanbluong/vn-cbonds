"""HTTP sessions for cbonds.hnx.vn: system certificates, the anti-forgery token, raw capture.

Nothing happens at import: call secure_ssl() first (before requests opens a connection), then
build a session with new_session() or RawSession (every response kept in raw/, see io/rawstore.py).
"""
import json
import time

import requests

from src.io.web_ssl import secure_ssl  # noqa: F401  (re-exported)
from src.io.rawstore import FOLDER_BY_KIND, KEEP_HEADERS, pick_ext, scrub_body
from src.transform.hnx_html import token_from_html

ORIGIN = "https://cbonds.hnx.vn"
USER_AGENT = "Mozilla/5.0"


TRIES = 3


def text_of(send, what):
    """send() -> response; its text when the status is 200. A broken connection or a 5xx answer is retried
    (3 tries, 5 s then 10 s apart); anything else stops the run, so a failed page is never read as an empty one."""
    for attempt in range(1, TRIES + 1):
        try:
            r = send()
        except (requests.ConnectionError, requests.Timeout) as e:
            err = type(e).__name__
        else:
            if r.status_code == 200:
                return r.text
            if r.status_code < 500:
                raise SystemExit(f"{what}: HTTP {r.status_code}")
            err = f"HTTP {r.status_code}"
        if attempt == TRIES:
            raise SystemExit(f"{what}: {err} after {TRIES} tries")
        print(f"   {what}: {err}, trying again in {5 * attempt} s")
        time.sleep(5 * attempt)


def new_session(user_agent=USER_AGENT):
    s = requests.Session()
    s.headers.update({"User-Agent": user_agent})
    return s


def rejected(txt):
    """True when the server answered with its JSON 'not authorised / timed out' message."""
    head = txt.lstrip()[:300]
    return head.startswith("{") and ("Unauthorized" in head or "redirectTo" in head or "time-out" in head)


class TokenClient:
    """Reads the page's anti-forgery token and finds the first way of sending it that the server
    accepts (variants: (name, header name or None, token in body)); renews it once when it expires."""

    def __init__(self, session, page_url, variants):
        self.s, self.page_url, self.variants = session, page_url, list(variants)
        self.token = None
        self.html = None          # the page itself, as last loaded by refresh()
        self.auth = None          # (name, extra_headers, token_in_body) once a working variant is found

    def refresh(self):
        """Load the page and read the anti-forgery token from its <meta> tag."""
        self.html = text_of(lambda: self.s.get(self.page_url, timeout=30), self.page_url)
        self.token = token_from_html(self.html)
        if not self.token:
            raise SystemExit("Anti-forgery token not found in the page")

    def auth_variants(self):
        for name, header, in_body in self.variants:
            yield name, ({header: self.token} if header else {}), in_body

    def send(self, post, on_reject=None):
        """post(extra_headers, token_in_body) -> response text, sent with a working variant."""
        if self.auth is None:
            for name, hdr, in_body in self.auth_variants():
                txt = post(hdr, in_body)
                ok = not rejected(txt)
                print(f"Auth variant '{name}': {'OK' if ok else 'rejected'}")
                if ok:
                    self.auth = (name, hdr, in_body)
                    return txt
            if on_reject:
                on_reject()
            raise SystemExit("All auth variants were rejected")
        _, hdr, in_body = self.auth
        txt = post(hdr, in_body)
        if rejected(txt):                       # session/token expired: renew once and retry
            self.refresh()
            name = self.auth[0]
            for n, h, b in self.auth_variants():
                if n == name:
                    self.auth = (n, h, b)
                    txt = post(h, b)
                    break
        return txt


def ajax_headers(referer, content_type):
    return {
        "Referer": referer,
        "Origin": ORIGIN,
        "X-Requested-With": "XMLHttpRequest",
        "Content-Type": content_type,
    }


# ---------------------------------------------------------------- logging session
_REQ_ARGS = ["params", "data", "headers", "cookies", "files", "auth", "timeout",
             "allow_redirects", "proxies", "hooks", "stream", "verify", "cert", "json"]


class RawSession(requests.Session):
    """requests.Session that stores every response body in the raw store and logs it.

    Extra keyword for get/post/request:
        raw_meta = {"kind": "page" | "attachment", "file_ref_id": ..., ...}
    run_id: the fetch run this session belongs to (src/steps/pull_hnx.py), written in the set_name
    column of every row it logs (pages, token renewals, failed requests) unless raw_meta gives a set_name.
    """

    def __init__(self, store, script, run_id=""):
        super().__init__()
        self.store, self.script, self.run_id = store, script, run_id

    def request(self, method, url, *args, raw_meta=None, **kw):
        kw.update(zip(_REQ_ARGS, args))
        meta = dict(raw_meta or {})
        kind = meta.pop("kind", "page")
        folder = FOLDER_BY_KIND.get(kind, "pages")
        body = scrub_body(kw.get("data"), kw.get("json"))
        base = dict(script=self.script, kind=kind, method=method.upper(), url=url,
                    request_body=body, origin="fetched", **meta)
        if self.run_id:
            base.setdefault("set_name", self.run_id)
        t0 = time.time()
        try:
            resp = super().request(method, url, **kw)
        except Exception as e:
            self.store.log(**base, elapsed_ms=int((time.time() - t0) * 1000),
                           error=f"{type(e).__name__}: {e}"[:500])
            raise
        elapsed = int((time.time() - t0) * 1000)
        data = resp.content
        ctype = resp.headers.get("Content-Type", "")
        final_url = resp.url
        if method.upper() == "GET" and kw.get("params"):
            base["url"] = resp.request.url if not resp.history else resp.history[0].request.url
        sha, rel, new = self.store.put(data, folder, pick_ext(data, ctype, final_url))
        hdrs = {h: resp.headers[h] for h in KEEP_HEADERS if h in resp.headers}
        self.store.log(**base, elapsed_ms=elapsed, final_url=final_url if final_url != base["url"] else "",
                       status=str(resp.status_code), content_type=ctype,
                       resp_headers=json.dumps(hdrs, ensure_ascii=False), bytes=len(data),
                       sha256=sha, path=rel, new_blob=str(new))
        return resp
