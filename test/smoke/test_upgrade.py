"""The site after the canister was upgraded, reinstalled or restarted"""

import pytest

from canister_site import CANISTER_NAME, Site


@pytest.mark.parametrize("mode", ["upgrade", "reinstall"])
def test__new_code(site: Site, mode: str) -> None:
    """New code starts with the files it sets itself, certified. Answers that
    were set at run time are gone."""
    site.set("/a", "a")
    site.set("/index.html", "changed")
    site.set("*", "any page")
    site.certify()
    assert site.get("/a").body == b"a"

    site.icp("deploy", CANISTER_NAME, "--mode", mode, "--yes")
    answer = site.get("/")
    assert answer.status == 200, answer.body
    assert b"It works" in answer.body
    assert site.get("/embedded/", {"Accept-Encoding": "gzip"}).status == 200
    gone = site.get("/a")
    assert (gone.status, gone.body) == (404, b"Not found\n")
    assert site.get("/", {"x-forge": "body"}).status >= 500

    site.set("/a", "again")
    site.certify()
    assert site.get("/a").body == b"again"


def test__restart(site: Site) -> None:
    """A stop and start changes nothing, and needs no certify"""
    site.set("/a", "still here")
    site.certify()
    site.icp("canister", "stop", CANISTER_NAME)
    try:
        assert site.get("/a").status >= 400
    finally:
        site.icp("canister", "start", CANISTER_NAME)
    assert site.get("/a").body == b"still here"
