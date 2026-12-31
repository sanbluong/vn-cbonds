"""Raw store helpers: file signatures, extensions, scrubbed request bodies, write-once blobs."""
import json
import os
import stat

from src.io import rawstore


def test_sniff():
    assert rawstore.sniff(b"%PDF-1.7") == ("pdf", ".pdf")
    assert rawstore.sniff(b"PK\x03\x04....") == ("zip", ".zip")
    assert rawstore.sniff(b"hello") == (None, None)


def test_pick_ext():
    assert rawstore.pick_ext(b"PK\x03\x04", "", "https://x/a.docx") == ".docx"
    assert rawstore.pick_ext(b"<html>", "text/html; charset=utf-8", "https://x/page") == ".html"
    assert rawstore.pick_ext(b"??", "", "https://x/file") == ".bin"


def test_scrub_body_removes_token():
    body = rawstore.scrub_body(data=[("a", "1"), ("__RequestVerificationToken", "secret")])
    assert "secret" not in body and json.loads(body) == [["a", "1"]]
    assert rawstore.scrub_body(json_={"x": 1, "__RequestVerificationToken": "t"}) == '{"x":1}'


def test_put_is_write_once(tmp_path):
    store = rawstore.RawStore(root=str(tmp_path))
    sha, rel, new = store.put(b"%PDF data", "files", ".pdf")
    assert new and rel == f"raw/files/{sha[:2]}/{sha}.pdf"
    full = store.abspath(rel)
    assert not os.stat(full).st_mode & stat.S_IWRITE
    assert store.put(b"%PDF data", "files", ".pdf") == (sha, rel, False)
    os.chmod(full, stat.S_IWRITE)
