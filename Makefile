# Builds and tests. First: pip install -r requirements.txt, npm install -g
# @icp-sdk/icp-cli, and once for the tests: make test-identity

SHELL := /bin/bash
TEST_IDENTITY ?= icpp-certified-assets-test
ICP_ARGS := --environment local --identity $(TEST_IDENTITY)

.PHONY: build test-identity deploy
.PHONY: test test-tools test-native test-verify test-smoke
.PHONY: check-static cpp-format cpp-format-check python-format python-check

build:
	cd test/canister && icpp build-wasm

test-identity:
	icp identity new $(TEST_IDENTITY) --storage plaintext >/dev/null

# Needs the build, and a local network: cd test/canister && icp network start -d
deploy:
	cd test/canister && icp deploy test_canister --mode reinstall --yes $(ICP_ARGS)

# test-verify and test-smoke need the deployed canister
test: test-tools test-native test-verify test-smoke

# The build step that embeds files
test-tools:
	pytest test/tools

# The library alone, on icpp's Mock IC. On Linux, clang needs its sanitizer
# runtimes: the package libclang-rt-<version>-dev.
test-native:
	cd test/canister && icpp build-native && icpp run-native

# The answers, checked with DFINITY's own verifier
test-verify:
	cd test/verify && npm ci
	export CANISTER_ID=$$(cd test/canister && icp canister status test_canister --id-only $(ICP_ARGS)); \
	export GATEWAY_URL=$$(cd test/canister && icp network status --json --environment local | \
	  python3 -c 'import json, sys; print(json.load(sys.stdin)["gateway_url"])'); \
	cd test/verify && node --test --test-concurrency=1

# The canister's methods, and its answers through the network's HTTP gateway.
# Also builds and deploys the example.
test-smoke:
	cd test/canister && pytest -vv --network local --identity $(TEST_IDENTITY) ../smoke

# clang-format comes with icpp-pro's wasi-sdk
CLANG_FORMAT = $(shell python -c "from icpp import config_default as c; print(c.WASI_SDK_COMPILER_ROOT / 'bin/clang-format')")
CPP_FILES := $(wildcard src/*.cpp src/*.h test/canister/*.cpp test/canister/*.h test/native/*.cpp test/native/*.h example/src/example.cpp example/src/example.h)
PYTHON_FILES := $(wildcard tools/*.py test/tools/*.py test/native/*.py test/smoke/*.py)

check-static: cpp-format-check python-check

cpp-format:
	$(CLANG_FORMAT) --style=file -i $(CPP_FILES)

cpp-format-check:
	$(CLANG_FORMAT) --style=file --dry-run --Werror $(CPP_FILES)

python-format:
	black $(PYTHON_FILES)

python-check:
	black --check $(PYTHON_FILES)
	mypy --strict --ignore-missing-imports $(PYTHON_FILES)
	PYTHONPATH=test/smoke pylint $(PYTHON_FILES)
