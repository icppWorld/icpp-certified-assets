"""The answers through the HTTP gateway, which checks their certificates"""

import gzip
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Iterator, Optional

import pytest

from canister_site import Site

PAGE = "<!doctype html><title>Certified</title><p>It works</p>\n"
EMBEDDED = b"embedded embedded embedded embedded\n"
ALL_BYTES = bytes(range(256)) * 3
STATUS_CODES = [
    200,
    201,
    202,
    203,
    300,
    301,
    302,
    303,
    307,
    308,
    400,
    401,
    403,
    404,
    405,
    410,
    418,
    429,
    451,
    500,
    501,
    502,
    503,
    599,
]


@pytest.fixture(scope="module", autouse=True)
def files(site: Site) -> Iterator[None]:
    """The files of these tests; none of the tests changes them"""
    html = ("Content-Type", "text/html; charset=utf-8")
    site.set("/index.html", PAGE, headers=[html, ("X-Test", "one")])
    site.set("/docs/index.html", "docs")
    site.set("/docs/a file é.txt", "accent")
    site.set("/deep/er/than/this.txt", "deep")
    site.set("/100%.txt", "percent")
    site.set("/a?b", "question")
    site.set("/bytes", ALL_BYTES, headers=[("Content-Type", "x/y")])
    site.set("/empty", "")
    site.set("/no-headers", "bare", headers=[])
    site.set(
        "/headers",
        "headers",
        headers=[
            ("Content-Security-Policy", "default-src 'self'; img-src *"),
            ("Strict-Transport-Security", "max-age=31536000; includeSubDomains"),
            ("X-Content-Type-Options", "nosniff"),
            ("Cache-Control", "public, max-age=60"),
            ("x-lower", 'Mixed Case, "quotes" & symbols: \\ {}[]<>'),
        ],
    )
    for status in STATUS_CODES:
        site.set(f"/status/{status}", f"status {status}", status)
    site.certify()
    yield


def test__page(site: Site) -> None:
    """A page arrives whole"""
    answer = site.get("/")
    assert answer.status == 200, answer.body
    assert answer.body.decode() == PAGE
    assert answer.headers["content-type"] == "text/html; charset=utf-8"
    assert answer.headers["x-test"] == "one"


@pytest.mark.parametrize(
    "path, body",
    [
        ("/?", PAGE),
        ("/?a=1&b=/docs/", PAGE),
        ("/?a=%2F%zz", PAGE),
        ("/index.html", PAGE),
        ("/index.html?v=0123456789abcdef", PAGE),
        ("/%69ndex%2Ehtml", PAGE),
        ("/docs/", "docs"),
        ("/docs/?x", "docs"),
        ("/docs//", "docs"),
        ("/docs//index.html", "docs"),
        ("/docs%2Findex.html", "docs"),
        ("/docs/a%20file%20%C3%A9.txt", "accent"),
        ("/docs/a%20file%20%c3%a9.txt?x", "accent"),
        ("/deep/er/than/this.txt", "deep"),
        ("/deep//er/than/this.txt", "deep"),
        ("/100%25.txt", "percent"),
        ("/a%3Fb", "question"),
        ("/no-headers", "bare"),
        ("/empty", ""),
    ],
)
def test__address(site: Site, path: str, body: str) -> None:
    """The ways to write the address of a file"""
    answer = site.get(path)
    assert answer.status == 200, answer.body
    assert answer.body.decode() == body


@pytest.mark.parametrize(
    "path",
    [
        "/nope",
        "/nope/",
        "/nope?x=/index.html",
        "/index.html/",
        "/index.html/x",
        "/INDEX.HTML",
        "/docs",
        "/docs/nope",
        "/docs/nope/",
        "/docs/index.html/index.html",
        "/deep/",
        "/deep/er",
        "/deep/er/than/that.txt",
        "/deep/er/than/this.txt/a/b/c",
        "/a/b/c/d/e/f/g/h",
        "/!",
        "/~",
        "/zzz",
        "/a",
        "/a+file",
        "/http_expr",
        "/http_expr/index.html",
        "/%3C*%3E",
        "/%3C$%3E",
        "/index.html/%3C$%3E",
        "/docs/%3C*%3E/x",
        "/%00",
        "/%2569ndex.html",
        "/" + "x" * 2000,
        "/" + "x/" * 500,
    ],
)
def test__no_such_address(site: Site, path: str) -> None:
    """An address without a file gets the 404, with a valid proof"""
    answer = site.get(path)
    assert answer.status == 404, answer.body
    assert answer.body == b"Not found\n"


@pytest.mark.parametrize("status", STATUS_CODES)
def test__status_code(site: Site, status: int) -> None:
    """Status codes arrive as they were set, with the body"""
    answer = site.get(f"/status/{status}")
    assert answer.status == status, answer.body
    assert answer.body.decode() == f"status {status}"


def test__headers(site: Site) -> None:
    """Headers arrive unchanged"""
    headers = site.get("/headers").headers
    assert headers["content-security-policy"] == "default-src 'self'; img-src *"
    assert headers["strict-transport-security"] == (
        "max-age=31536000; includeSubDomains"
    )
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["cache-control"] == "public, max-age=60"
    assert headers["x-lower"] == 'Mixed Case, "quotes" & symbols: \\ {}[]<>'


def test__every_byte(site: Site) -> None:
    """Binary data arrives unchanged"""
    assert site.get("/bytes").body == ALL_BYTES


@pytest.mark.parametrize(
    "accepted, compressed",
    [
        (None, False),
        ("identity", False),
        ("br", False),
        ("gzip;q=0", False),
        ("br, gzip; q=0.0", False),
        ("*", False),
        ("gzip", True),
        ("GZIP", True),
        ("gzip, deflate, br, zstd", True),
        ("br;q=1, gzip;q=0.5", True),
    ],
)
@pytest.mark.parametrize("path", ["/embedded/", "/embedded/index.html"])
def test__compression(
    site: Site, path: str, accepted: Optional[str], compressed: bool
) -> None:
    """An embedded file comes compressed to those who accept it"""
    answer = site.get(path, {} if accepted is None else {"Accept-Encoding": accepted})
    assert answer.status == 200, answer.body
    assert answer.headers.get("content-encoding") == ("gzip" if compressed else None)
    assert "accept-encoding" in answer.headers["vary"].lower()
    assert answer.headers["x-embedded"] == "yes"
    body = gzip.decompress(answer.body) if compressed else answer.body
    assert body == EMBEDDED


def test__file_without_compressed_copy(site: Site) -> None:
    """A file without a compressed copy comes plain"""
    answer = site.get("/docs/", {"Accept-Encoding": "gzip"})
    assert answer.headers.get("content-encoding") is None
    assert answer.headers["content-type"] == "text/plain"
    assert answer.body == b"docs"


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "DELETE", "PATCH"])
def test__method(site: Site, method: str) -> None:
    """Every method gets the answer of a GET"""
    body = None if method in ("GET", "DELETE") else b"some data"
    answer = site.get("/docs/", method=method, body=body)
    assert answer.status == 200, answer.body
    assert answer.body == b"docs"


def test__head(site: Site) -> None:
    """HEAD gets the headers alone"""
    answer = site.get("/", method="HEAD")
    assert answer.status == 200
    assert answer.headers["x-test"] == "one"
    assert answer.body == b""
    assert site.get("/nope", method="HEAD").status == 404


@pytest.mark.parametrize(
    "headers",
    [
        {"Range": "bytes=0-1"},
        {"If-None-Match": "*"},
        {"If-Modified-Since": "Fri, 01 Jan 2100 00:00:00 GMT"},
        {"Accept": "image/png"},
        {"Cookie": "a=b"},
    ],
)
def test__request_headers(site: Site, headers: Dict[str, str]) -> None:
    """Other request headers make no difference: the whole file comes"""
    answer = site.get("/docs/", headers)
    assert answer.status == 200, answer.body
    assert answer.body == b"docs"


@pytest.mark.parametrize("path", ["/", "/embedded/", "/status/410", "/nope"])
@pytest.mark.parametrize("forged", ["body", "status", "header"])
def test__forged_answer(site: Site, path: str, forged: str) -> None:
    """The gateway refuses an answer that differs from the certified one. On
    the address without a check it lets the forgery pass: so the forgery was
    there, and the check refused it."""
    genuine = site.get(path)
    unchecked = site.get(path, {"x-forge": forged}, raw=True)
    if forged == "body":
        assert unchecked.body == genuine.body + b"!"
    elif forged == "status":
        assert unchecked.status == 201
    else:
        assert unchecked.headers["x-forged"] == "true"

    refused = site.get(path, {"x-forge": forged})
    assert refused.status >= 500
    assert genuine.body not in refused.body
    assert "x-forged" not in refused.headers


@pytest.mark.parametrize("path", ["/", "/docs/", "/embedded/", "/status/410"])
def test__forged_absence(site: Site, path: str) -> None:
    """The gateway refuses a 404, valid elsewhere, for a file that exists"""
    unchecked = site.get(path, {"x-forge": "address"}, raw=True)
    assert (unchecked.status, unchecked.body) == (404, b"Not found\n")
    refused = site.get(path, {"x-forge": "address"})
    assert refused.status >= 500
    assert refused.body != b"Not found\n"


def test__at_the_same_time(site: Site) -> None:
    """Many requests at once each get their own answer"""
    expected = {
        "/": PAGE.encode(),
        "/docs/": b"docs",
        "/embedded/": EMBEDDED,
        "/nope": b"Not found\n",
        "/bytes": ALL_BYTES,
    }
    paths = list(expected) * 20
    with ThreadPoolExecutor(max_workers=10) as pool:
        answers = list(pool.map(site.get, paths))
    for path, answer in zip(paths, answers):
        assert answer.body == expected[path], path
