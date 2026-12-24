"""A canister on the local network, through its Candid methods and through the
network's HTTP gateway"""

import http.client
import re
import subprocess
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

from icpp.smoketest import (
    call_canister_api,
    flatten_candid_text,
    get_canister_id,
    get_local_webserver_port,
)

ICP_YAML_PATH = Path(__file__).parent / "../canister/icp.yaml"
CANISTER_NAME = "test_canister"

Headers = List[Tuple[str, str]]
TEXT: Headers = [("Content-Type", "text/plain")]


def _escaped(match: "re.Match[str]") -> str:
    return f"\\{ord(match.group()):02x}"


def candid_text(text: str) -> str:
    """A text as a Candid literal"""
    return '"' + re.sub(r'[\x00-\x1f\x7f"\\]', _escaped, text) + '"'


def candid_blob(data: bytes) -> str:
    """A blob as a Candid literal"""
    # In latin-1, each byte is the character with the same number
    text = re.sub(r'[^ -~]|["\\]', _escaped, data.decode("latin-1"))
    return f'blob "{text}"'


def candid_request(
    method: str, url: str, headers: Headers, body: bytes = b"", more: str = ""
) -> str:
    """A HttpRequest or HttpUpdateRequest"""
    fields = "; ".join(
        f"record {{ {candid_text(name)}; {candid_text(value)} }}"
        for name, value in headers
    )
    return (
        f"(record {{ method = {candid_text(method)}; url = {candid_text(url)}; "
        f"headers = vec {{ {fields} }}; body = {candid_blob(body)}; {more} }})"
    )


@dataclass
class Answer:
    """An answer of the gateway"""

    status: int
    headers: http.client.HTTPMessage
    body: bytes


class Site:
    """A canister of the project in test/canister"""

    def __init__(
        self, network: str, identity: str, canister_name: str = CANISTER_NAME
    ) -> None:
        self.network = network
        self.identity = identity
        self.canister_name = canister_name
        self.port = int(
            get_local_webserver_port(icp_yaml_path=ICP_YAML_PATH, network=network)
        )

    @cached_property
    def canister_id(self) -> str:
        """The principal of the canister, once it is deployed"""
        return get_canister_id(
            icp_yaml_path=ICP_YAML_PATH,
            canister_name=self.canister_name,
            network=self.network,
        )

    def try_call(
        self, method: str, argument: str = "()", query: Optional[bool] = None
    ) -> str:
        """Calls a method; returns the reply in Candid text, or the error"""
        return flatten_candid_text(
            call_canister_api(
                icp_yaml_path=ICP_YAML_PATH,
                canister_name=self.canister_name,
                canister_method=method,
                canister_argument=argument,
                network=self.network,
                query=query,
            )
        )

    def call(
        self, method: str, argument: str = "()", query: Optional[bool] = None
    ) -> str:
        """The same, for a call that must succeed"""
        reply = self.try_call(method, argument, query)
        assert reply.startswith("("), reply
        return reply

    def try_set(
        self,
        path: str,
        body: Union[str, bytes] = "x",
        status: int = 200,
        headers: Optional[Headers] = None,
    ) -> str:
        """Sets the answer for a path, or for all others with *"""
        data = body.encode() if isinstance(body, str) else body
        argument = candid_request(
            str(status), path, TEXT if headers is None else headers, data
        )
        return self.try_call("set", argument)

    def set(
        self,
        path: str,
        body: Union[str, bytes] = "x",
        status: int = 200,
        headers: Optional[Headers] = None,
    ) -> None:
        """The same, for one that must succeed"""
        reply = self.try_set(path, body, status, headers)
        assert reply == "()", reply

    def certify(self) -> None:
        """Certifies the changes"""
        assert self.call("certify") == "()"

    def get(
        self,
        path: str,
        headers: Optional[Dict[str, str]] = None,
        *,
        method: str = "GET",
        raw: bool = False,
        body: Optional[bytes] = None,
    ) -> Answer:
        """The answer through the gateway, which checks the certificate, or
        with raw on the address where it doesn't"""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        host = f"{self.canister_id}{'.raw' if raw else ''}.localhost:{self.port}"
        try:
            connection.request(
                method, path, body=body, headers={**(headers or {}), "Host": host}
            )
            response = connection.getresponse()
            return Answer(response.status, response.headers, response.read())
        finally:
            connection.close()

    def icp(self, *arguments: str) -> None:
        """Runs an icp command on the canister"""
        subprocess.run(
            ["icp", *arguments, "--environment", self.network]
            + ["--identity", self.identity],
            cwd=ICP_YAML_PATH.parent,
            check=True,
            timeout=300,
            stdin=subprocess.DEVNULL,
        )
