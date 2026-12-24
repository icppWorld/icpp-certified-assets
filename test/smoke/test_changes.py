"""Changes at run time, and what the library refuses, through the canister's
Candid methods"""

import re

import pytest

from canister_site import TEXT, Headers, Site, candid_request

MAX_BODY_SIZE = 2_000_000
MAX_HEADERS_SIZE = 65_536
VERSION_2 = "certificate_version = opt (2 : nat16)"


def get_request(path: str, more: str = VERSION_2) -> str:
    """The HttpRequest of a gateway for a path"""
    return candid_request("GET", path, [], more=more)


@pytest.fixture(name="empty_site")
def fixture_empty_site(site: Site) -> Site:
    """The site, reset for each test"""
    site.call("reset")
    return site


def test__change_and_remove(empty_site: Site) -> None:
    """Each certified change shows at once"""
    site = empty_site
    assert site.get("/a").status == 404
    for body in ["one", "two", "one"]:
        site.set("/a", body)
        site.certify()
        assert site.get("/a").body.decode() == body
    site.set("/a", "gone", 410)
    site.certify()
    assert site.get("/a").status == 410
    assert site.call("remove", '("/a")') == "(true)"
    assert site.call("remove", '("/a")') == "(false)"
    site.certify()
    assert site.get("/a").status == 404
    assert site.get("/embedded/").status == 200


def test__folder_and_index_file(empty_site: Site) -> None:
    """An answer for a folder goes before its index file"""
    site = empty_site
    site.set("/x/index.html", "index")
    site.set("/x/", "folder")
    site.certify()
    assert site.get("/x/").body == b"folder"
    assert site.get("/x/index.html").body == b"index"
    assert site.call("remove", '("/x/")') == "(true)"
    site.certify()
    assert site.get("/x/").body == b"index"


def test__fallback(empty_site: Site) -> None:
    """The fallback can be a page, for addresses of any depth"""
    site = empty_site
    site.set("/a/b", "file")
    site.set("*", "app", headers=[("Content-Type", "text/html"), ("X-Test", "f")])
    site.certify()
    for path in ["/", "/a", "/a/", "/a/b/", "/a/b/c", "/x/y/z?q=/a/b", "/embedded"]:
        answer = site.get(path)
        assert (answer.status, answer.body) == (200, b"app"), path
        assert answer.headers["x-test"] == "f", path
    assert site.get("/a/b").body == b"file"
    assert site.get("/embedded/").body != b"app"


def test__change_without_certify(empty_site: Site) -> None:
    """An uncertified change stops all answers, rather than serve them with a
    proof that doesn't hold"""
    site = empty_site
    site.set("/a", "a")
    request = get_request("/embedded/")
    assert "call certify after a change" in site.try_call("http_request", request)
    assert site.get("/embedded/").status >= 500
    site.certify()
    assert site.get("/embedded/").status == 200
    assert site.get("/a").body == b"a"


def test__http_request(empty_site: Site) -> None:
    """A query gets a certificate. A call through consensus gets none, since it
    needs none, and the same answer otherwise."""
    site = empty_site
    request = get_request("/embedded/")
    query = site.call("http_request", request, query=True)
    update = site.call("http_request", request, query=False)
    for reply in (query, update):
        assert "status_code = 200" in reply
        assert '"IC-CertificateExpression"' in reply
        assert '"X-Embedded"' in reply
    assert '"IC-Certificate"' in query
    assert "version=2" in query
    assert '"IC-Certificate"' not in update


def test__certificate_version(empty_site: Site) -> None:
    """The version that a gateway asks for makes no difference"""
    for more in ["", "certificate_version = null", VERSION_2]:
        request = get_request("/nope", more)
        assert "version=2" in empty_site.call("http_request", request, query=True)


@pytest.mark.parametrize("path", ["/embedded/", "/nope", "/a/b/c/d/e/f"])
def test__cost(empty_site: Site, path: str) -> None:
    """An answer takes a small part of the 5 billion instructions of a query"""
    request = get_request(path)
    reply = empty_site.call("http_request_cost", request, query=True)
    match = re.match(r"\(([0-9_]+)", reply)
    assert match, reply
    instructions = int(match.group(1).replace("_", ""))
    print(f"{path}: {instructions} instructions")
    assert 0 < instructions < 50_000_000


def test__largest_body(empty_site: Site) -> None:
    """The largest body passes the gateway; one byte more is refused"""
    site = empty_site
    body = "0123456789" * (MAX_BODY_SIZE // 10)
    site.set("/big", body)
    site.certify()
    answer = site.get("/big")
    assert answer.status == 200
    assert answer.body.decode() == body
    assert "body too large" in site.try_set("/big", body + "x")
    assert site.get("/big").status == 200


def test__largest_response(empty_site: Site) -> None:
    """The largest body and headers together fit in a reply that goes through
    consensus; headers of one byte more are refused"""
    site = empty_site
    # A name of one byte, and 8 for each header
    value = "x" * (MAX_HEADERS_SIZE - 9)
    site.set("/big", "x" * MAX_BODY_SIZE, headers=[("a", value)])
    site.certify()
    reply = site.call("http_request", get_request("/big"), query=False)
    assert "status_code = 200" in reply
    refused = site.try_set("/b", headers=[("a", value + "x")])
    assert "headers too large" in refused


@pytest.mark.parametrize(
    "path, message",
    [
        ("", "starts with a slash"),
        ("a", "starts with a slash"),
        ("a/b", "starts with a slash"),
        ("//", "double ones"),
        ("/a//b", "double ones"),
        ("/a//", "double ones"),
        ("/<*>", "reserved"),
        ("/<$>", "reserved"),
        ("/a/<$>/b", "reserved"),
        ("/embedded/index.html", "embedded file"),
        ("/embedded/", "embedded file"),
    ],
)
def test__refused_path(site: Site, path: str, message: str) -> None:
    """Paths that can't have an answer of their own. The refusal undoes the
    call, so the site stays certified."""
    assert message in site.try_set(path)
    assert site.get("/embedded/").status == 200


@pytest.mark.parametrize("path", ["/embedded/index.html", "/embedded/"])
def test__embedded_file_stays(site: Site, path: str) -> None:
    """An embedded file can't be removed"""
    assert "embedded file" in site.try_call("remove", f'("{path}")')
    assert site.get(path).status == 200


@pytest.mark.parametrize("path", ["/a", "*"])
@pytest.mark.parametrize("status", [0, 100, 199, 206, 600, 999])
def test__refused_status_code(site: Site, path: str, status: int) -> None:
    """Status codes that the gateways can't serve"""
    assert "status code not supported" in site.try_set(path, status=status)
    assert site.get("/embedded/").status == 200


@pytest.mark.parametrize("path", ["/a", "*"])
@pytest.mark.parametrize(
    "headers, message",
    [
        ([("", "x")], "malformed header"),
        ([("a b", "x")], "malformed header"),
        ([("a:", "x")], "malformed header"),
        ([("a", "x\r\nb: c")], "malformed header"),
        ([("a", "x\n")], "malformed header"),
        ([("a", "\x7f")], "malformed header"),
        ([*TEXT, ("a b", "x")], "malformed header"),
        ([("IC-Certificate", "x")], "set by the library"),
        ([("ic-certificateexpression", "x")], "set by the library"),
    ],
)
def test__refused_header(site: Site, path: str, headers: Headers, message: str) -> None:
    """Headers that the gateways refuse, or that belong to the library"""
    assert message in site.try_set(path, headers=headers)
    assert site.get("/embedded/").status == 200
