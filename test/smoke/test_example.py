"""The example: a folder through the build step, the compiler and the gateway,
then an upgrade to an app that has the library from the archive of a release"""

import gzip
import random
import resource
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import quote

import pytest

from canister_site import Site

ROOT = Path(__file__).parent.resolve() / "../.."
EXAMPLE = ROOT / "example"


def make_app(folder: Path) -> Path:
    """The example as an app of its own, which vendors the archive that a release
    of the last commit would have, as the README describes"""
    app = folder / "app"
    skip = shutil.ignore_patterns("._*", "files.cpp", "build*", ".icp")
    shutil.copytree(EXAMPLE, app, ignore=skip)
    archive = subprocess.run(
        [ROOT / "scripts/make-release-archive.sh", folder],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    vendor = app / "vendor/icpp-certified-assets"
    vendor.mkdir(parents=True)
    subprocess.run(
        ["tar", "-xzf", archive, "--strip-components", "1", "-C", vendor], check=True
    )
    config = (app / "icpp.toml").read_text(encoding="utf-8")
    assert '"../src' in config
    (app / "icpp.toml").write_text(
        config.replace('"../src', '"vendor/icpp-certified-assets/src'),
        encoding="utf-8",
    )
    return app


def build(app: Path, library: Path, folder: Path) -> str:
    """Builds an app with the files of a folder; returns what it took"""
    subprocess.run(
        [sys.executable, library / "tools/embed_assets.py", folder, "src/files.cpp"],
        cwd=app,
        check=True,
    )
    start = time.monotonic()
    subprocess.run(
        ["icpp", "build-wasm", "--to-compile", "mine-no-lib"], cwd=app, check=True
    )
    seconds = time.monotonic() - start
    # The largest process so far; in KiB on Linux
    memory = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024
    size = sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())
    wasm = (app / "build/example.wasm").stat().st_size
    return (
        f"{size:,} bytes of files: built in {seconds:.0f} s, with a compiler of "
        f"at most {memory} MiB; the wasm has {wasm:,} bytes"
    )


def check_files(example: Site, folder: Path) -> None:
    """Compares each file with what the gateway serves"""
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.name.startswith(("._", ".DS_Store")):
            continue
        name = path.relative_to(folder).as_posix()
        address = f"/{unicodedata.normalize('NFC', name)}"
        addresses = [address]
        if path.name == "index.html":
            addresses.append(address.removesuffix("index.html"))
        for url in map(quote, addresses):
            plain = example.get(url)
            assert plain.status == 200, url
            assert plain.body == path.read_bytes(), url
            assert plain.headers["x-content-type-options"] == "nosniff", url
            zipped = example.get(url, {"Accept-Encoding": "gzip"})
            assert zipped.status == 200, url
            body = zipped.body
            if zipped.headers["content-encoding"] == "gzip":
                body = gzip.decompress(body)
            assert body == path.read_bytes(), url
    missing = example.get("/no/such/page")
    assert (missing.status, missing.body) == (404, b"<h1>No such page</h1>\n")


@pytest.fixture(autouse=True)
def fixture_clean_up() -> Iterator[None]:
    """Leaves no build with the files of these tests in the example"""
    yield
    for name in ("src/files.cpp", "build/example.wasm"):
        (EXAMPLE / name).unlink(missing_ok=True)


def test__example(network: str, identity: str, tmp_path: Path, capsys: Any) -> None:
    """The example as it is, then upgraded to other files, 0.9 MB of them"""
    example = Site(network, identity, "example")
    files = EXAMPLE / "files"
    took = build(EXAMPLE, ROOT, files)
    example.icp("deploy", "example", "--mode", "auto", "--yes")
    check_files(example, files)
    assert example.get("/style.css").headers["content-type"] == (
        "text/css; charset=utf-8"
    )

    changed = tmp_path / "files"
    shutil.copytree(files, changed, ignore=shutil.ignore_patterns("._*"))
    shutil.rmtree(changed / "docs")
    (changed / "index.html").write_text("<p>changed</p>", encoding="utf-8")
    (changed / "a file \u00e9.txt").write_bytes(b"\x00123??/\n" + bytes(range(256)))
    (changed / "empty.txt").write_bytes(b"")
    generator = random.Random(1)
    for i in range(3):
        words = " ".join(str(generator.randrange(10**6)) for _ in range(22_000))
        (changed / f"app{i}.js").write_text(words, encoding="ascii")
    (changed / "font.woff2").write_bytes(generator.randbytes(450_000))
    app = make_app(tmp_path)
    library = app / "vendor/icpp-certified-assets"
    version = (ROOT / "version.txt").read_text(encoding="ascii")
    assert (library / "version.txt").read_text(encoding="ascii") == version
    took_changed = build(app, library, changed)
    # Where test/canister/icp.yaml has it
    shutil.copy(app / "build/example.wasm", EXAMPLE / "build/example.wasm")
    example.icp("deploy", "example", "--mode", "upgrade", "--yes")
    check_files(example, changed)
    assert example.get("/docs/").status == 404
    with capsys.disabled():
        print(f"\n{took}\n{took_changed}")
