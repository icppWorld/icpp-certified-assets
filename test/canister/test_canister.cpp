// The canister that the tests deploy. Never deploy it to mainnet: anyone can
// change its files, and it forges answers on request.
#include "test_canister.h"

#include <memory>
#include <string>

#include "certified_assets.h"

using certified_assets::CertifiedAssets;

namespace {

std::unique_ptr<CertifiedAssets> assets;

void start(IC_API &ic_api) {
  assets = std::make_unique<CertifiedAssets>();
  assets->set("/index.html",
              {200,
               {{"Content-Type", "text/html; charset=utf-8"}},
               "<!doctype html><title>Certified</title><p>It works</p>\n"});
  assets->certify(ic_api);
}

// Answers as a dishonest node would: with something the certificate doesn't
// cover. The gateways must refuse each of these.
void forge(IC_API &ic_api, const IC_HttpRequest &request,
           IC_HttpResponse &response) {
  for (const IC_HeaderField &header : request.headers) {
    if (header.name != "x-forge") continue;
    if (header.value == "body") response.body.push_back('!');
    if (header.value == "status") response.status_code = 201;
    if (header.value == "header")
      response.headers.push_back({"X-Forged", "true"});
    if (header.value == "address") {
      IC_HttpRequest other = request;
      other.url = "/does-not-exist";
      response = assets->respond(ic_api, other);
    }
  }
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
  IC_HttpResponse response = assets->respond(ic_api, request);
  forge(ic_api, request, response);
  ic_api.to_wire(response);
}

void http_request_cost() {
  IC_API ic_api(CanisterQuery{std::string(__func__)}, false);
  IC_HttpRequest request;
  ic_api.from_wire(request);
  const uint64_t before = IC_API::performance_counter();
  const IC_HttpResponse response = assets->respond(ic_api, request);
  const uint64_t cost = IC_API::performance_counter() - before;
  ic_api.to_wire(CandidTypeNat64{cost});
}

void set() {
  IC_API ic_api(CanisterUpdate{std::string(__func__)}, false);
  IC_HttpUpdateRequest file;
  ic_api.from_wire(file);
  certified_assets::Response response{
      static_cast<uint16_t>(std::stoi(file.method)), file.headers,
      std::string(file.body.begin(), file.body.end())};
  if (file.url == "*") assets->set_fallback(std::move(response));
  else assets->set(file.url, std::move(response));
  ic_api.to_wire();
}

void remove_file() {
  IC_API ic_api(CanisterUpdate{std::string(__func__)}, false);
  std::string path;
  ic_api.from_wire(CandidTypeText{&path});
  ic_api.to_wire(CandidTypeBool{assets->remove(path)});
}

void certify() {
  IC_API ic_api(CanisterUpdate{std::string(__func__)}, false);
  ic_api.from_wire();
  assets->certify(ic_api);
  ic_api.to_wire();
}

void reset() {
  IC_API ic_api(CanisterUpdate{std::string(__func__)}, false);
  ic_api.from_wire();
  assets = std::make_unique<CertifiedAssets>();
  assets->certify(ic_api);
  ic_api.to_wire();
}
