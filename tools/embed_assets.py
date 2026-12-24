#!/usr/bin/env python3
"""Turns a folder of files into one C++ source file that holds them.

The files are then part of the wasm. In C++, declare what this file defines and
give it to CertifiedAssets::add:

    extern const std::span<const certified_assets::EmbeddedFile> embedded_files;

The same folder gives the same bytes, wherever it is and whatever the dates of
its files. The compressed copies come from Python's zlib: another version of it
can compress differently, so use one Python for builds that must be the same.
"""

import argparse
import fnmatch
import re
import struct
import sys
import zlib
from pathlib import Path
from typing import Iterator, List, Tuple

# The largest body that the library answers with: max_body_size in
# certified_assets.h
MAX_BODY_SIZE = 2_000_000

# Side files that macOS writes
ALWAYS_EXCLUDED = ["._*", ".DS_Store"]

CONTENT_TYPES = {
    "avif": "image/avif",
    "css": "text/css; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "gif": "image/gif",
    "htm": "text/html; charset=utf-8",
    "html": "text/html; charset=utf-8",
    "ico": "image/x-icon",
    "jpeg": "image/jpeg",
    "jpg": "image/jpeg",
    "js": "text/javascript; charset=utf-8",
    "json": "application/json",
    "map": "application/json",
    "md": "text/markdown; charset=utf-8",
    "mjs": "text/javascript; charset=utf-8",
    "mp3": "audio/mpeg",
    "mp4": "video/mp4",
    "otf": "font/otf",
    "pdf": "application/pdf",
    "png": "image/png",
    "svg": "image/svg+xml",
    "ttf": "font/ttf",
    "txt": "text/plain; charset=utf-8",
    "wasm": "application/wasm",
    "webm": "video/webm",
    "webmanifest": "application/manifest+json",
    "webp": "image/webp",
    "woff": "font/woff",
    "woff2": "font/woff2",
    "xml": "application/xml",
}
UNKNOWN_CONTENT_TYPE = "application/octet-stream"


def fail(message: str) -> None:
    """Ends the script with an error"""
    sys.exit(f"embed_assets: {message}")


def content_type(path: str) -> str:
    """The content type that goes with the end of the file's name"""
    extension = path.rsplit("/", 1)[-1].rpartition(".")[2].lower()
    return CONTENT_TYPES.get(extension, UNKNOWN_CONTENT_TYPE)


def gzip(data: bytes) -> bytes:
    """The data in gzip's format, without a date or the name of the system"""
    compressor = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    deflated = compressor.compress(data) + compressor.flush()
    header = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff"
    return header + deflated + struct.pack("<II", zlib.crc32(data), len(data))


def find_files(folder: Path, excluded: List[str]) -> List[Tuple[str, Path]]:
    """The files with their address, in the order of the addresses"""

    def walk(directory: Path, prefix: str) -> Iterator[Tuple[str, Path]]:
        for entry in directory.iterdir():
            address = f"{prefix}/{entry.name}"
            if any(
                fnmatch.fnmatchcase(entry.name, pattern)
                or fnmatch.fnmatchcase(address, pattern)
                for pattern in excluded
            ):
                continue
            # It could bring in a file from outside the folder
            if entry.is_symlink():
                fail(f"symbolic links are not supported: {entry}")
            if entry.is_dir():
                yield from walk(entry, address)
            else:
                yield address, entry

    return sorted(walk(folder, ""))


def literal(data: bytes) -> str:
    """The data as C++ string literals, one per line"""
    pieces = []
    for byte in data:
        # Always three digits, so that a digit after it is not taken with it.
        # A question mark could start a trigraph
        if 0x20 <= byte < 0x7F and byte not in b'"\\?':
            pieces.append(chr(byte))
        else:
            pieces.append(f"\\{byte:03o}")
    lines: List[str] = []
    line: List[str] = []
    width = 0
    for piece in pieces:
        if width + len(piece) > 76:
            lines.append("".join(line))
            line, width = [], 0
        line.append(piece)
        width += len(piece)
    lines.append("".join(line))
    return "\n".join(f'    "{text}"' for text in lines)


def generate(folder: Path, name: str, excluded: List[str]) -> str:
    """The C++ source file"""
    data: List[str] = []
    table: List[str] = []
    for index, (address, path) in enumerate(find_files(folder, excluded)):
        body = path.read_bytes()
        if len(body) > MAX_BODY_SIZE:
            fail(f"larger than {MAX_BODY_SIZE} bytes: {path}")
        compressed = gzip(body)
        if len(compressed) >= len(body):
            compressed = b""
        address_bytes = address.encode("utf-8")
        for what, content in (
            ("path", address_bytes),
            ("body", body),
            ("gzip", compressed),
        ):
            data.append(f"constexpr char {what}_{index}[] =\n{literal(content)};\n")
        table.append(
            f"    {{{{path_{index}, {len(address_bytes)}}},\n"
            f'     "{content_type(address)}",\n'
            f"     {{body_{index}, {len(body)}}},\n"
            f"     {{gzip_{index}, {len(compressed)}}}}},\n"
        )
    if not table:
        fail(f"no files in {folder}")
    return (
        "// Generated by embed_assets.py of icpp-certified-assets. Do not edit.\n"
        '#include "certified_assets.h"\n\n'
        "namespace {\n\n"
        + "".join(data)
        + "\nconstexpr certified_assets::EmbeddedFile files[] = {\n"
        + "".join(table)
        + "};\n\n} // namespace\n\n"
        f"extern const std::span<const certified_assets::EmbeddedFile> {name};\n"
        f"const std::span<const certified_assets::EmbeddedFile> {name}{{files}};\n"
    )


def main() -> None:
    """The command line"""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("folder", type=Path, help="the folder with the files")
    parser.add_argument("output", type=Path, help="the C++ file to write")
    parser.add_argument(
        "--name", default="embedded_files", help="the C++ variable with the files"
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="PATTERN",
        help="leave out what has this name, such as '*.map', or this address, "
        "such as '/docs/*'; can be given more than once",
    )
    args = parser.parse_args()
    if not args.folder.is_dir():
        fail(f"not a folder: {args.folder}")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.name):
        fail(f"not a C++ name: {args.name}")
    source = generate(args.folder, args.name, ALWAYS_EXCLUDED + args.exclude)
    args.output.write_bytes(source.encode("ascii"))


if __name__ == "__main__":
    main()
