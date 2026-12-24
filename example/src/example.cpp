// A canister that serves the files of the folder files/.
#include "example.h"

#include <memory>

#include "certified_assets.h"

using namespace certified_assets;

// Written by tools/embed_assets.py
extern const std::span<const EmbeddedFile> embedded_files;

namespace {

std::unique_ptr<CertifiedAssets> assets;

const Headers security_headers = {
    {"Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'"},
    {"X-Content-Type-Options", "nosniff"},
};

// The heap is empty after an upgrade, so this runs then as well
void start(IC_API &ic_api) {
  assets = std::make_unique<CertifiedAssets>();
  assets->add(embedded_files,
              [](const EmbeddedFile &) { return security_headers; });

  Response not_found{404, security_headers, "<h1>No such page</h1>\n"};
  not_found.headers.push_back({"Content-Type", "text/html; charset=utf-8"});
  assets->set_fallback(not_found);

  assets->certify(ic_api);
}

} // namespace

void canister_init() {
  IC_API ic_api(CanisterInit{std::string(__func__)}, false);
  start(ic_api);
}

void canister_post_upgrade() {
  IC_API ic_api(CanisterPostUpgrade{std::string(__func__)}, false);
  start(ic_api);
}

void http_request() {
  IC_API ic_api(CanisterQuery{std::string(__func__)}, false);
  IC_HttpRequest request;
  ic_api.from_wire(request);
  ic_api.to_wire(assets->respond(ic_api, request));
}
