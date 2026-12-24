# Builds and tests. First: pip install -r requirements.txt, npm install -g
# @icp-sdk/icp-cli, and once for the tests: make test-identity

SHELL := /bin/bash
TEST_IDENTITY ?= icpp-certified-assets-test
ICP_ARGS := --environment local --identity $(TEST_IDENTITY)

.PHONY: build test-identity test check-static cpp-format cpp-format-check

build:
	cd test/canister && icpp build-wasm

test-identity:
	icp identity new $(TEST_IDENTITY) --storage plaintext >/dev/null

# Needs the build, and a local network: cd test/canister && icp network start -d
test:
	cd test/verify && npm ci
	cd test/canister && icp deploy test_canister --mode reinstall --yes $(ICP_ARGS)
	export CANISTER_ID=$$(cd test/canister && icp canister status test_canister --id-only $(ICP_ARGS)); \
	export GATEWAY_URL=$$(cd test/canister && icp network status --json --environment local | \
	  python3 -c 'import json, sys; print(json.load(sys.stdin)["gateway_url"])'); \
	cd test/verify && node --test --test-concurrency=1

# clang-format comes with icpp-pro's wasi-sdk
CLANG_FORMAT = $(shell python -c "from icpp import config_default as c; print(c.WASI_SDK_COMPILER_ROOT / 'bin/clang-format')")
CPP_FILES := $(wildcard src/*.cpp src/*.h test/canister/*.cpp test/canister/*.h)

check-static: cpp-format-check

cpp-format:
	$(CLANG_FORMAT) --style=file -i $(CPP_FILES)

cpp-format-check:
	$(CLANG_FORMAT) --style=file --dry-run --Werror $(CPP_FILES)
