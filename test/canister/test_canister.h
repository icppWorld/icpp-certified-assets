#pragma once

#include "wasm_symbol.h"

void canister_init() WASM_SYMBOL_EXPORTED("canister_init");
void canister_post_upgrade() WASM_SYMBOL_EXPORTED("canister_post_upgrade");
void http_request() WASM_SYMBOL_EXPORTED("canister_query http_request");
void http_request_cost()
    WASM_SYMBOL_EXPORTED("canister_query http_request_cost");
void set() WASM_SYMBOL_EXPORTED("canister_update set");
void remove_file() WASM_SYMBOL_EXPORTED("canister_update remove");
void certify() WASM_SYMBOL_EXPORTED("canister_update certify");
void reset() WASM_SYMBOL_EXPORTED("canister_update reset");
