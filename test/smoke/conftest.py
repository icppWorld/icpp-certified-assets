"""The pytest fixtures"""

# pylint: disable=redefined-outer-name, unused-wildcard-import, wildcard-import
from typing import Iterator

import pytest
from icpp.conftest_base import *  # the fixtures network, identity and principal

from canister_site import Site


@pytest.fixture(scope="session", name="canister")
def fixture_canister(network: str, identity: str, principal: str) -> Site:
    """The deployed test canister"""
    del principal  # only so that a wrong identity fails here
    return Site(network, identity)


@pytest.fixture(scope="module", name="site")
def fixture_site(canister: Site) -> Iterator[Site]:
    """The test canister with no files but the embedded one"""
    canister.call("reset")
    yield canister
    canister.call("reset")
