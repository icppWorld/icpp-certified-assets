# icpp-certified-assets

[README.md](README.md) says what the library does and how to test it, and
[README-Release-Guide.md](README-Release-Guide.md) how to release it, also when a
released version has a vulnerability.

- `src/` and `tools/` are what users copy into their repository: they need nothing
  but icpp-pro and Python's standard library.
- What an answer certifies must stay what the gateways check. A change in `src/`
  needs a test in `test/native/`, and one in `test/verify/` or `test/smoke/` when
  it changes the answers.
- `test/native/proof.*` and `test/native/known_root.py` implement the
  specifications on their own, to check the library. Don't replace them with code
  from `src/`.
- `test/canister/` forges answers on request: never deploy it to mainnet.
