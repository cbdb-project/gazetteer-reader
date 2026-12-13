import base64
import json
import threading
import urllib.error
import urllib.request

import pytest
from conftest import BIG

from gazetteer_reader.server import App, Limiter, serve
from gazetteer_reader.store import Store


@pytest.fixture
def base(store_path):
    httpd = serve(App(Store(store_path), "cbdb", "s3cret", Limiter(max_failures=3)), "127.0.0.1", 0)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def get(url, user="cbdb", pw="s3cret"):
    req = urllib.request.Request(url)
    if user is not None:
        req.add_header("Authorization", "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode())
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def test_healthz_is_open(base):
    status, _, body = get(base + "/healthz", user=None)
    assert status == 200 and json.loads(body)["status"] == "ok"


def test_everything_else_needs_credentials(base):
    for path in ("/", "/?section=11", "/static/app.js", "/api/sections/11"):
        status, headers, _ = get(base + path, user=None)
        assert status == 401 and headers["WWW-Authenticate"].startswith("Basic")


def test_wrong_password_locks_out(base):
    for _ in range(3):
        assert get(base + "/api/sections/11", pw="wrong")[0] == 401
    assert get(base + "/api/sections/11")[0] == 429          # even the right password, for a while


def test_reader_and_api(base):
    status, headers, body = get(base + "/?section=11")
    assert status == 200 and b"/static/app.js" in body and "default-src 'self'" in headers["Content-Security-Policy"]
    ch = json.loads(get(base + "/api/sections/11")[2])
    assert ch["title"] == "學而" and ch["next"]["id"] == str(BIG)
    pages = json.loads(get(base + "/api/sections/11/pages?offset=0&limit=50")[2])["pages"]
    assert [p["page"] for p in pages] == [2, 3]
    toc = json.loads(get(base + "/api/books/0002/sections")[2])
    assert len(toc["sections"]) == 5
    assert json.loads(get(base + f"/api/sections/{BIG}")[2])["id"] == str(BIG)


def test_errors(base):
    assert get(base + "/api/sections/999")[0] == 404
    assert get(base + "/api/sections/99999999999999999999")[0] == 404     # 20 digits: not a route
    assert get(base + "/api/sections/11/pages?limit=x")[0] == 400
    assert get(base + "/static/../server.py")[0] == 404
    assert get(base + "/api/books/0002/sections/../../x")[0] == 404
