"""Tests of the build step that embeds files, without a C++ compiler. The smoke
test of the example checks that what it writes compiles to the same files."""

import gzip
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import pytest

SCRIPT = Path(__file__).parent / "../../tools/embed_assets.py"
# Bytes that a C++ literal could spoil: digits after an escape, trigraphs
TRICKY = b'\x00123\n\\"??=??/\r\n\xff\xfe7\x7f8' + bytes(range(256))

Embedded = Dict[str, Tuple[str, bytes, bytes]]


def run(*arguments: object) -> "subprocess.CompletedProcess[str]":
    """Runs the script"""
    return subprocess.run(
        [sys.executable, SCRIPT, *map(str, arguments)],
        capture_output=True,
        text=True,
        check=False,
    )


def write(folder: Path, files: Dict[str, bytes]) -> Path:
    """Writes the files to the folder"""
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return folder


def embed(folder: Path, *options: str) -> str:
    """The C++ source for a folder"""
    output = folder.parent / f"{folder.name}.cpp"
    result = run(folder, output, *options)
    assert result.returncode == 0, result.stderr
    return output.read_text(encoding="ascii")


def unescape(literals: str) -> bytes:
    """What C++ makes of adjacent string literals"""
    pieces = []
    for text in re.findall(r'^ *"(.*)"$', literals, re.MULTILINE):
        # Octal escapes of three digits are the only ones
        assert re.fullmatch(r'(?:[^"\\?]|\\[0-3][0-7]{2})*', text), text
        pieces.append(
            re.sub(
                rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), text.encode("ascii")
            )
        )
    return b"".join(pieces)


def read(source: str) -> Embedded:
    """The content type, the body and the compressed copy of each address"""
    arrays = {
        name: unescape(literals)
        for name, literals in re.findall(
            r"^constexpr char (\w+)\[\] =\n(.*?);\n", source, re.MULTILINE | re.DOTALL
        )
    }
    files: Embedded = {}
    entry = r'\{\{(\w+), (\d+)\},\s*"([^"]*)",\s*\{(\w+), (\d+)\},\s*\{(\w+), (\d+)\}\}'
    for (
        path,
        path_size,
        content_type,
        body,
        body_size,
        zipped,
        zipped_size,
    ) in re.findall(entry, source):
        for name, size in ((path, path_size), (body, body_size), (zipped, zipped_size)):
            assert len(arrays[name]) == int(size), name
        files[arrays[path].decode()] = (content_type, arrays[body], arrays[zipped])
    return files


def test__files_survive(tmp_path: Path) -> None:
    """Every byte is there, with the address and the type of the file"""
    contents = {
        "index.html": b"<p>hello</p>" * 50,
        "docs/a file \u00e9.txt": b"text",
        "deep/er/tricky.bin": TRICKY,
        "empty.css": b"",
        "UPPER.JS": b"1;" * 200,
        "no-extension": b"x",
        "js": b"x",
        '"quoted" ??=.md': b"x",
    }
    files = read(embed(write(tmp_path / "site", contents)))
    assert {name[1:]: body for name, (_, body, _) in files.items()} == contents
    types = {name[1:]: content_type for name, (content_type, _, _) in files.items()}
    assert types == {
        "index.html": "text/html; charset=utf-8",
        "docs/a file \u00e9.txt": "text/plain; charset=utf-8",
        "deep/er/tricky.bin": "application/octet-stream",
        "empty.css": "text/css; charset=utf-8",
        "UPPER.JS": "text/javascript; charset=utf-8",
        "no-extension": "application/octet-stream",
        "js": "application/octet-stream",
        '"quoted" ??=.md': "text/markdown; charset=utf-8",
    }


def test__compressed_copy(tmp_path: Path) -> None:
    """There is a compressed copy where it is smaller, without a date"""
    noise = bytes(os.urandom(1000))
    contents = {"a.txt": b"hello " * 100, "b.bin": noise, "c.txt": b"short"}
    files = read(embed(write(tmp_path / "site", contents)))
    compressed = files["/a.txt"][2]
    assert gzip.decompress(compressed) == contents["a.txt"]
    assert compressed[4:8] == bytes(4)
    assert files["/b.bin"][2] == b""
    assert files["/c.txt"][2] == b""


def test__same_output(tmp_path: Path) -> None:
    """The folder's place, the dates, and the order in which the files were
    written make no difference"""
    contents = {f"{i % 3}/{i}.txt": b"%d" % i * 50 for i in range(20)}
    first = write(tmp_path / "one", contents)
    second = write(tmp_path / "two", dict(reversed(contents.items())))
    for path in second.rglob("*.txt"):
        os.utime(path, (1, 1))
    source = embed(first)
    assert embed(second) == source
    assert embed(first) == source
    assert list(read(source)) == sorted(f"/{name}" for name in contents)
    assert str(tmp_path) not in source


def test__changed_file(tmp_path: Path) -> None:
    """Another content gives another output"""
    folder = write(tmp_path / "site", {"a.txt": b"one"})
    before = embed(folder)
    write(folder, {"a.txt": b"two"})
    assert embed(folder) != before


@pytest.mark.parametrize(
    "options, left",
    [
        ([], ["/a.js", "/a.js.map", "/docs/b.js.map", "/docs/x/c.txt"]),
        (["--exclude", "*.map"], ["/a.js", "/docs/x/c.txt"]),
        (["--exclude", "docs"], ["/a.js", "/a.js.map"]),
        (["--exclude", "/docs/x"], ["/a.js", "/a.js.map", "/docs/b.js.map"]),
        (["--exclude", "x", "--exclude", "/a.js"], ["/a.js.map", "/docs/b.js.map"]),
    ],
)
def test__exclude(tmp_path: Path, options: List[str], left: List[str]) -> None:
    """Names and addresses can be left out, and macOS's side files always are"""
    names = ["a.js", "a.js.map", "docs/b.js.map", "docs/x/c.txt"]
    names += ["._a.js", ".DS_Store", "docs/._b", "docs/.DS_Store"]
    folder = write(tmp_path / "site", {name: b"x" for name in names})
    assert sorted(read(embed(folder, *options))) == left


@pytest.mark.parametrize(
    "pattern",
    [
        "docs/",
        "/docs/",
        "docs/*.map",
        "**/*.map",
        "/**/*.map",
        "/docs/**/*.map",
        "./docs",
        "/./docs",
        "//docs",
        "/",
    ],
)
def test__exclude_other_forms(tmp_path: Path, pattern: str) -> None:
    """A pattern that is neither a name nor an address could match less than
    it seems to, and let files through"""
    folder = write(tmp_path / "site", {"a.js": b"a", "docs/b.js.map": b"b"})
    result = run(folder, tmp_path / "out.cpp", "--exclude", pattern)
    assert result.returncode != 0
    assert "--exclude takes a name" in result.stderr
    assert not (tmp_path / "out.cpp").exists()


@pytest.mark.parametrize("pattern", ["A.JS", "*.css", "/b.js.map", ".env"])
def test__exclude_nothing(tmp_path: Path, pattern: str) -> None:
    """A pattern that matches nothing could be a mistake, or for a file that is
    only there at times: the script says so, and goes on"""
    folder = write(tmp_path / "site", {"a.js": b"a", "docs/b.js.map": b"b"})
    result = run(folder, tmp_path / "out.cpp", "--exclude", pattern)
    assert result.returncode == 0
    assert result.stderr == f"embed_assets: nothing to exclude for {pattern}\n"
    assert len(read((tmp_path / "out.cpp").read_text("ascii"))) == 2


def test__accents(tmp_path: Path) -> None:
    """An accent is one with its letter in the address, as in links, also when
    the disk has them apart"""
    folder = write(tmp_path / "site", {"cafe\u0301.txt": b"one"})
    assert list(read(embed(folder))) == ["/caf\u00e9.txt"]
    write(folder, {"b.txt": b"b"})
    for pattern in ("cafe\u0301.txt", "caf\u00e9.txt"):
        assert list(read(embed(folder, "--exclude", pattern))) == ["/b.txt"]
    write(folder, {"caf\u00e9.txt": b"two"})
    if len(list(folder.glob("caf*"))) < 2:
        pytest.skip("this file system takes the two names as one")
    result = run(folder, tmp_path / "out.cpp")
    assert result.returncode != 0
    assert "two files have the same address: /caf\u00e9.txt" in result.stderr


def test__name(tmp_path: Path) -> None:
    """The variable can have another name"""
    folder = write(tmp_path / "site", {"a.txt": b"a"})
    assert " embedded_files{\n    embed_assets_data::files};\n" in embed(folder)
    # Also one that the generated file has for something else
    for name in ("my_files", "files", "body_0"):
        source = embed(folder, "--name", name)
        assert f" {name}{{\n    embed_assets_data::files}};\n" in source


def test__size_limit(tmp_path: Path) -> None:
    """The largest file is the largest body of the library"""
    header = (SCRIPT.parent / "../src/certified_assets.h").read_text(encoding="utf-8")
    match = re.search(r"max_body_size = ([0-9']+);", header)
    assert match
    limit = int(match[1].replace("'", ""))
    folder = write(tmp_path / "site", {"a.txt": b"x" * limit})
    assert len(read(embed(folder))["/a.txt"][1]) == limit
    write(folder, {"a.txt": b"x" * (limit + 1)})
    result = run(folder, tmp_path / "out.cpp")
    assert result.returncode != 0
    assert f"larger than {limit} bytes" in result.stderr


def test__mistakes(tmp_path: Path) -> None:
    """Mistakes stop the build with a message, and leave no output, also not
    that of an earlier build"""
    folder = write(tmp_path / "site", {"a.txt": b"a"})
    earlier = embed(folder)
    (tmp_path / "empty").mkdir()
    output = tmp_path / "out.cpp"
    for arguments, message in [
        ((tmp_path / "none", output), "not a folder"),
        ((folder / "a.txt", output), "not a folder"),
        ((tmp_path / "empty", output), "no files"),
        ((folder, output, "--exclude", "*"), "no files"),
        ((folder, output, "--name", "a b"), "not a C++ name"),
        ((folder, output, "--exlude", "*.map"), "unrecognized arguments"),
        ((folder, output, "--name", ""), "not a C++ name"),
    ]:
        output.write_text(earlier, encoding="ascii")
        result = run(*arguments)
        assert result.returncode != 0
        assert message in result.stderr
        assert not output.exists()


def test__earlier_output(tmp_path: Path) -> None:
    """A refused build leaves no earlier output, also not behind a link, or with
    the line ends of Windows"""
    earlier = embed(write(tmp_path / "site", {"a.txt": b"a"}))
    output = tmp_path / "out.cpp"
    output.write_bytes(earlier.replace("\n", "\r\n").encode("ascii"))
    assert run(tmp_path / "none", output).returncode != 0
    assert not output.exists()

    target = tmp_path / "target.cpp"
    target.write_text(earlier, encoding="ascii")
    try:
        output.symlink_to(target)
    except OSError:
        pytest.skip("this file system has no links")
    assert run(tmp_path / "none", output).returncode != 0
    assert not target.exists()
    assert run(tmp_path / "site", output).returncode == 0
    assert target.read_text("ascii") == earlier


def test__other_output(tmp_path: Path) -> None:
    """A mistake in the command deletes no file of the user"""
    source = write(tmp_path, {"main.cpp": b"int main() {}\n"}) / "main.cpp"
    assert run(tmp_path / "none", source).returncode != 0
    assert source.read_bytes() == b"int main() {}\n"


def test__standard_output(tmp_path: Path) -> None:
    """The output can go to a pipe"""
    folder = write(tmp_path / "site", {"a.txt": b"a"})
    assert run(folder, "/dev/stdout").stdout == embed(folder)


@pytest.mark.parametrize("name", [".env", "docs/.env", ".git/config"])
def test__hidden_file(tmp_path: Path, name: str) -> None:
    """A hidden file could be private: it stops the build, or is left out"""
    folder = write(tmp_path / "site", {"a.txt": b"a", name: b"private"})
    result = run(folder, tmp_path / "out.cpp")
    assert result.returncode != 0
    assert "hidden file" in result.stderr
    assert not (tmp_path / "out.cpp").exists()
    assert list(read(embed(folder, "--exclude", ".*"))) == ["/a.txt"]


def test__well_known(tmp_path: Path) -> None:
    """The one hidden folder that websites serve"""
    folder = write(tmp_path / "site", {".well-known/ic-domains": b"example.com"})
    assert list(read(embed(folder))) == ["/.well-known/ic-domains"]


def test__symbolic_link(tmp_path: Path) -> None:
    """A link could bring in a file from outside the folder"""
    folder = write(tmp_path / "site", {"a.txt": b"a"})
    outside = write(tmp_path, {"private.txt": b"private"}) / "private.txt"
    try:
        (folder / "b.txt").symlink_to(outside)
    except OSError:
        pytest.skip("this file system has no symbolic links")
    result = run(folder, tmp_path / "out.cpp")
    assert result.returncode != 0
    assert "symbolic links are not supported" in result.stderr
