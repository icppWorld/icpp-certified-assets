"""Computes the root hash that the native test "a known root hash" expects, from
the specifications alone:

https://internetcomputer.org/docs/references/ic-interface-spec#certification
https://internetcomputer.org/docs/references/http-gateway-protocol-spec

$ python known_root.py
"""

from hashlib import sha256
from typing import Any, Dict, List, Tuple

EXPRESSION = (
    "default_certification(ValidationArgs{certification:Certification{"
    "no_request_certification:Empty{},"
    "response_certification:ResponseCertification{"
    "response_header_exclusions:ResponseHeaderList{headers:[]}}}})"
)

Headers = List[Tuple[str, str]]


def digest(*parts: bytes) -> bytes:
    """The SHA-256 of the parts, one after the other"""
    return sha256(b"".join(parts)).digest()


def response_hash(status_code: int, headers: Headers, body: bytes) -> bytes:
    """The hash of a response with a status code of 128 or more"""
    fields = [
        (digest(name.lower().encode()), digest(value.encode()))
        for name, value in [*headers, ("IC-CertificateExpression", EXPRESSION)]
    ]
    leb128 = bytes([status_code & 127 | 128, status_code >> 7])
    fields.append((digest(b":ic-cert-status"), digest(leb128)))
    joined = b"".join(name + value for name, value in sorted(fields))
    return digest(digest(joined), digest(body))


def tree_hash(tree: Dict[bytes, Any]) -> bytes:
    """The root hash, with the labels in a balanced binary tree"""
    if not tree:
        return digest(b"\x10ic-hashtree-leaf")

    def range_hash(labels: List[bytes]) -> bytes:
        if len(labels) == 1:
            child = tree_hash(tree[labels[0]])
            return digest(b"\x13ic-hashtree-labeled", labels[0], child)
        middle = len(labels) // 2
        left, right = range_hash(labels[:middle]), range_hash(labels[middle:])
        return digest(b"\x10ic-hashtree-fork", left, right)

    return range_hash(sorted(tree))


def main() -> None:
    """Prints the root hash of the answers in the test"""
    tree: Dict[bytes, Any] = {}

    def add(path: List[bytes], status: int, headers: Headers, body: bytes) -> None:
        response = response_hash(status, headers, body)
        node = tree
        for label in [b"http_expr", *path, digest(EXPRESSION.encode()), b"", response]:
            node = node.setdefault(label, {})

    html = [("Content-Type", "text/html"), ("X-Test", "one")]
    add([b"index.html", b"<$>"], 200, html, b"hello")
    add([b"", b"<$>"], 200, html, b"hello")
    add([b"old", b"<$>"], 308, [("Location", "/new")], b"")
    text = [("Content-Type", "text/plain"), ("Vary", "Accept-Encoding")]
    add([b"docs", b"a b.txt", b"<$>"], 200, text, b"plain")
    zipped = [*text, ("Content-Encoding", "gzip")]
    add([b"docs", b"a b.txt", b"<$>"], 200, zipped, b"zipped")
    plain = [("Content-Type", "text/plain; charset=utf-8")]
    add([b"<*>"], 404, plain, b"Not found\n")
    print(tree_hash(tree).hex())


if __name__ == "__main__":
    main()
