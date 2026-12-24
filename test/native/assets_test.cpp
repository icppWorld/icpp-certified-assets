#include <algorithm>
#include <map>

#include "certified_assets.h"
#include "check.h"
#include "cppcodec/base64_rfc4648.hpp"
#include "cppcodec/hex_lower.hpp"
#include "global.h"
#include "proof.h"

using namespace certified_assets;
using namespace std::string_literals;
using Path = std::vector<std::string>;

namespace {

const Headers text_headers = {{"Content-Type", "text/plain"}};

// The IC's certificate; its contents make no difference here
const std::vector<uint8_t> certificate = {0xd9, 0xd9, 0xf7, 0x00, 0xff, 0x7f};

Response text_response(const std::string &body, uint16_t status_code = 200) {
  return {status_code, text_headers, body};
}

void certify(CertifiedAssets &assets) {
  IC_API ic_api(CanisterUpdate{"certify"}, false);
  assets.certify(ic_api);
}

IC_HttpResponse get(const CertifiedAssets &assets, const std::string &url,
                    const Headers &headers = {}) {
  global_mockIC->set_data_certificate(certificate);
  IC_API ic_api(CanisterQuery{"http_request"}, false);
  return assets.respond(ic_api, {"GET", url, headers, {}, 2});
}

std::string body_of(const IC_HttpResponse &response) {
  return {response.body.begin(), response.body.end()};
}

// The values of a header, joined with "|"
std::string header(const IC_HttpResponse &response, const std::string &name) {
  std::string values;
  for (const IC_HeaderField &field : response.headers) {
    if (field.name != name) continue;
    if (!values.empty()) values += '|';
    values += field.value;
  }
  return values;
}

std::string certified_data() {
  const std::vector<uint8_t> data = global_mockIC->get_certified_data();
  return {data.begin(), data.end()};
}

// The hash of a response as it was sent, as in the HTTP gateway protocol
std::string response_hash(const IC_HttpResponse &response) {
  std::vector<std::string> fields;
  const auto add = [&](std::string name, const std::string &value) {
    std::transform(name.begin(), name.end(), name.begin(), ::tolower);
    fields.push_back(std::string(as_bytes(sha256({name}))) +
                     std::string(as_bytes(sha256({value}))));
  };
  for (const IC_HeaderField &field : response.headers)
    if (field.name != "IC-Certificate") add(field.name, field.value);
  add(":ic-cert-status", {static_cast<char>((response.status_code & 127) | 128),
                          static_cast<char>(response.status_code >> 7)});
  std::sort(fields.begin(), fields.end());
  std::string joined;
  for (const std::string &field : fields)
    joined += field;
  return std::string(as_bytes(sha256(
      {as_bytes(sha256({joined})), as_bytes(sha256({body_of(response)}))})));
}

// Checks the certificate of a response as a gateway does. parts are those of
// the path in the tree; found is false when the fallback must have answered.
void check_certificate(const IC_HttpResponse &response, const Path &parts,
                       bool found, const std::string &note) {
  const std::string value = header(response, "IC-Certificate");
  std::map<std::string, std::string> fields;
  for (size_t begin = 0; begin < value.size();) {
    const size_t end = std::min(value.find(", ", begin), value.size());
    const size_t equals = value.find('=', begin);
    CHECK_FOR(equals < end, note);
    fields[value.substr(begin, equals - begin)] =
        value.substr(equals + 1, end - equals - 1);
    begin = end + 2;
  }
  const auto bytes_field = [&](const std::string &name) {
    const std::string field = fields[name];
    CHECK_FOR(field.size() > 2 && field.front() == ':' && field.back() == ':',
              note + ": " + name);
    return cppcodec::base64_rfc4648::decode<std::string>(
        field.substr(1, field.size() - 2));
  };
  CHECK_FOR(fields.size() == 4, note);
  CHECK_FOR(fields["version"] == "2", note);
  CHECK_FOR(bytes_field("certificate") ==
                std::string(certificate.begin(), certificate.end()),
            note);
  const ProofNode proof = parse_proof(bytes_field("tree"));
  CHECK_FOR(as_bytes(proof_hash(proof)) == certified_data(), note);

  Path exact = parts;
  exact.insert(exact.begin(), "http_expr");
  exact.emplace_back("<$>");
  Path expected = found ? exact : Path{"http_expr", "<*>"};
  CHECK_FOR(parse_expression_path(bytes_field("expr_path")) == expected, note);

  expected.emplace_back(
      as_bytes(sha256({header(response, "IC-CertificateExpression")})));
  expected.emplace_back();
  expected.push_back(response_hash(response));
  CHECK_FOR(look_up(proof, expected) == Lookup::Found, note);

  if (found) return;
  // Nothing more specific than the fallback may exist
  CHECK_FOR(look_up(proof, exact) == Lookup::Absent, note);
  for (size_t i = 1; i < exact.size(); ++i) {
    Path wildcard(exact.begin(), exact.begin() + static_cast<ptrdiff_t>(i));
    if (i > 1) {
      wildcard.emplace_back("<*>");
      CHECK_FOR(look_up(proof, wildcard) == Lookup::Absent, note);
      wildcard.pop_back();
    }
    wildcard.emplace_back();
    wildcard.emplace_back("<*>");
    CHECK_FOR(look_up(proof, wildcard) == Lookup::Absent, note);
  }
}

constexpr EmbeddedFile zipped_file = {"/docs/a b.txt", "text/plain", "plain",
                                      "zipped"};

// The root that known_root.py computes for the same answers: a separate
// implementation, straight from the specifications
void known_root() {
  CertifiedAssets assets;
  assets.set(
      "/index.html",
      {200, {{"Content-Type", "text/html"}, {"X-Test", "one"}}, "hello"});
  assets.set("/old", {308, {{"Location", "/new"}}, ""});
  assets.add({&zipped_file, 1});
  certify(assets);
  CHECK(cppcodec::hex_lower::encode(certified_data()) ==
        "1818cc60fb3c19950b7adcd521072b17c0a851bcf59b9e56f9150d15c0bedc73");
}

void answers_have_a_certificate() {
  CertifiedAssets assets;
  assets.set("/index.html", text_response("home"));
  assets.set("/a/b/c.txt", text_response("deep"));
  assets.set("/gone", text_response("gone", 410));
  assets.set("/empty", text_response(""));
  assets.set("/folder/", text_response("folder"));
  assets.set_fallback(text_response("nothing here", 404));
  certify(assets);
  struct Case {
    std::string url;
    Path parts;
    std::string body;
    bool found;
    uint16_t status_code;
  };
  const std::vector<Case> cases = {
      {"/", {""}, "home", true, 200},
      {"/index.html", {"index.html"}, "home", true, 200},
      {"/a/b/c.txt", {"a", "b", "c.txt"}, "deep", true, 200},
      {"/gone", {"gone"}, "gone", true, 410},
      {"/empty", {"empty"}, "", true, 200},
      {"/folder/", {"folder", ""}, "folder", true, 200},
      {"/folder", {"folder"}, "nothing here", false, 404},
      {"/a", {"a"}, "nothing here", false, 404},
      {"/a/", {"a", ""}, "nothing here", false, 404},
      {"/a/b/c.txt/", {"a", "b", "c.txt", ""}, "nothing here", false, 404},
      {"/a/b/c.txt/d", {"a", "b", "c.txt", "d"}, "nothing here", false, 404},
      {"/a/z/c.txt", {"a", "z", "c.txt"}, "nothing here", false, 404},
      {"/x/y/z", {"x", "y", "z"}, "nothing here", false, 404},
      {"", {}, "nothing here", false, 404},
      {"/<*>", {"<*>"}, "nothing here", false, 404},
      {"/index.html/<$>", {"index.html", "<$>"}, "nothing here", false, 404},
  };
  for (const Case &c : cases) {
    const IC_HttpResponse response = get(assets, c.url);
    CHECK_FOR(body_of(response) == c.body, c.url);
    CHECK_FOR(response.status_code == c.status_code, c.url);
    CHECK_FOR(!response.upgrade.has_value(), c.url);
    check_certificate(response, c.parts, c.found, c.url);
  }
}

void addresses() {
  const std::vector<std::pair<std::string, std::string>> cases = {
      {"/a.txt", "a"},          {"/a.txt?", "a"},
      {"/a.txt?x=/b.txt", "a"}, {"/a.txt?x=%2F&y=#z", "a"},
      {"/a.txt#b", "a"},        {"//a.txt", "a"},
      {"/%61.txt", "a"},        {"/%61%2etxt", "a"},
      {"/%61%2Etxt", "a"},      {"%2Fa.txt", "a"},
      {"/a b.txt", "space"},    {"/a%20b.txt", "space"},
      {"/a+b.txt", "none"}, // a plus is a space in a query string only
      {"/%C3%A9", "accent"},    {"/%c3%a9", "accent"},
      {"/\xc3\xa9", "accent"},  {"/%2561.txt", "decoded once"},
      {"/100%", "percent"},     {"/100%25", "percent"},
      {"/100%2", "none"},       {"/100%zz", "bad escape"},
      {"/a%3Fb", "question"},   {"/a%23b", "hash"},
      {"/d/e.txt", "d e"},      {"/d//e.txt", "d e"},
      {"/d%2Fe.txt", "d e"},    {"///d///e.txt", "d e"},
      {"/d/./e.txt", "none"}, // the browser resolves these, not the library
      {"/d/../a.txt", "none"},  {"/A.TXT", "none"},
      {"/a.txt%00", "none"},    {"/a.tx", "none"},
      {"/a.txtt", "none"},
  };
  CertifiedAssets assets;
  assets.set("/a.txt", text_response("a"));
  assets.set("/a b.txt", text_response("space"));
  assets.set("/\xc3\xa9", text_response("accent"));
  assets.set("/%61.txt", text_response("decoded once"));
  assets.set("/100%", text_response("percent"));
  assets.set("/100%zz", text_response("bad escape"));
  assets.set("/a?b", text_response("question"));
  assets.set("/a#b", text_response("hash"));
  assets.set("/d/e.txt", text_response("d e"));
  assets.set_fallback(text_response("none", 404));
  certify(assets);
  for (const auto &[url, body] : cases)
    CHECK_FOR(body_of(get(assets, url)) == body, url);
}

void index_files() {
  CertifiedAssets assets;
  assets.set("/index.html", text_response("root"));
  assets.set("/docs/index.html", text_response("docs"));
  assets.set("/myindex.html", text_response("mine"));
  assets.set("/x/myindex.html", text_response("x"));
  certify(assets);
  for (const char *url : {"/", "/index.html", "//", "/?a"})
    CHECK_FOR(body_of(get(assets, url)) == "root", url);
  for (const char *url : {"/docs/", "/docs/index.html", "/docs//"})
    CHECK_FOR(body_of(get(assets, url)) == "docs", url);
  for (const char *url : {"/docs", "/my", "/x/", "/index.html/", "/x/my"})
    CHECK_FOR(get(assets, url).status_code == 404, url);

  // An answer for the folder itself goes first, until it is removed
  assets.set("/docs/", text_response("folder"));
  certify(assets);
  const IC_HttpResponse folder = get(assets, "/docs/");
  CHECK(body_of(folder) == "folder");
  check_certificate(folder, {"docs", ""}, true, "folder");
  CHECK(body_of(get(assets, "/docs/index.html")) == "docs");
  CHECK(assets.remove("/docs/"));
  certify(assets);
  const IC_HttpResponse index = get(assets, "/docs/");
  CHECK(body_of(index) == "docs");
  check_certificate(index, {"docs", ""}, true, "index");
  CHECK(!assets.remove("/docs/")); // that is the index file's answer
}

void default_fallback() {
  CertifiedAssets assets;
  certify(assets);
  const IC_HttpResponse response = get(assets, "/");
  CHECK(response.status_code == 404);
  CHECK(body_of(response) == "Not found\n");
  CHECK(header(response, "Content-Type") == "text/plain; charset=utf-8");
  check_certificate(response, {""}, false, "an empty site");
}

void fallback_page() {
  CertifiedAssets assets;
  assets.set("/a/b", text_response("file"));
  assets.set_fallback({200, {{"X-Test", "one"}}, "app"});
  certify(assets);
  for (const auto &[url, parts] : std::map<std::string, Path>{
           {"/", {""}}, {"/a", {"a"}}, {"/a/b/c", {"a", "b", "c"}}}) {
    const IC_HttpResponse response = get(assets, url);
    CHECK_FOR(response.status_code == 200 && body_of(response) == "app", url);
    CHECK_FOR(header(response, "X-Test") == "one", url);
    check_certificate(response, parts, false, url);
  }
  CHECK(body_of(get(assets, "/a/b")) == "file");
}

void headers_are_kept() {
  CertifiedAssets assets;
  assets.set("/a", {200, {{"X-B", "2"}, {"x-a", ""}, {"X-B", " 3\t"}}, "a"});
  certify(assets);
  const IC_HttpResponse response = get(assets, "/a");
  CHECK(response.headers.size() == 5);
  CHECK(response.headers[0].name == "X-B" && response.headers[0].value == "2");
  CHECK(response.headers[1].name == "x-a" && response.headers[1].value.empty());
  CHECK(response.headers[2].value == " 3\t");
  CHECK(response.headers[3].name == "IC-CertificateExpression");
  CHECK(response.headers[4].name == "IC-Certificate");
  check_certificate(response, {"a"}, true, "headers");
}

void compressed_files() {
  CertifiedAssets assets;
  assets.add({&zipped_file, 1});
  constexpr EmbeddedFile plain_only = {"/plain", "text/css", "css", ""};
  assets.add({&plain_only, 1});
  certify(assets);
  const std::vector<std::pair<Headers, bool>> cases = {
      {{}, false},
      {{{"accept-encoding", ""}}, false},
      {{{"accept-encoding", "gzip"}}, true},
      {{{"Accept-Encoding", "GZip"}}, true},
      {{{"accept-encoding", "gzip, deflate, br, zstd"}}, true},
      {{{"accept-encoding", "br;q=1.0,gzip;q=0.8,*;q=0.1"}}, true},
      {{{"accept-encoding", "\t gzip ; q = 0.001"}}, true},
      {{{"accept-encoding", "gzip;q="}}, true},
      {{{"accept-encoding", "gzip;level=0"}}, true},
      {{{"accept-encoding", "gzip;q=0"}}, false},
      {{{"accept-encoding", "gzip;Q=0.000"}}, false},
      {{{"accept-encoding", "gzip ; q = 0"}}, false},
      {{{"accept-encoding", "gzip;x=1;q=0"}}, false},
      {{{"accept-encoding", "br, identity"}}, false},
      {{{"accept-encoding", "x-gzip, gzipped, notgzip"}}, false},
      {{{"accept-encoding", "*"}}, false},
      {{{"accept", "gzip"}}, false},
      {{{"accept-encoding", "br"}, {"accept-encoding", "gzip"}}, true},
  };
  for (const auto &[headers, compressed] : cases) {
    const std::string note =
        headers.empty() ? "no headers" : headers.back().value;
    const IC_HttpResponse response = get(assets, "/docs/a%20b.txt", headers);
    CHECK_FOR(body_of(response) == (compressed ? "zipped" : "plain"), note);
    CHECK_FOR(header(response, "Content-Encoding") ==
                  (compressed ? "gzip" : ""),
              note);
    CHECK_FOR(header(response, "Vary") == "Accept-Encoding", note);
    check_certificate(response, {"docs", "a b.txt"}, true, note);
    const IC_HttpResponse plain = get(assets, "/plain", headers);
    CHECK_FOR(body_of(plain) == "css", note);
    CHECK_FOR(header(plain, "Content-Encoding").empty(), note);
    CHECK_FOR(header(plain, "Vary").empty(), note);
  }
}

void embedded_headers() {
  constexpr EmbeddedFile files[] = {{"/a.css", "text/css", "a", ""},
                                    {"/b.css", "text/css", "b", ""},
                                    {"/c.css", "text/css", "", ""}};
  CertifiedAssets assets;
  assets.add(files, [](const EmbeddedFile &file) -> Headers {
    if (file.path == "/b.css") return {{"content-TYPE", "text/x-own"}};
    return {{"X-Path", std::string(file.path)}};
  });
  certify(assets);
  const IC_HttpResponse a = get(assets, "/a.css");
  CHECK(header(a, "Content-Type") == "text/css");
  CHECK(header(a, "X-Path") == "/a.css");
  const IC_HttpResponse b = get(assets, "/b.css");
  CHECK(header(b, "Content-Type").empty());
  CHECK(header(b, "content-TYPE") == "text/x-own");
  const IC_HttpResponse c = get(assets, "/c.css");
  CHECK(c.status_code == 200 && c.body.empty());
  check_certificate(a, {"a.css"}, true, "a");
  check_certificate(b, {"b.css"}, true, "b");
  check_certificate(c, {"c.css"}, true, "c");
}

void embedded_files_keep_their_address() {
  constexpr EmbeddedFile index = {"/docs/index.html", "text/html", "docs", ""};
  constexpr EmbeddedFile folder = {"/docs/", "text/html", "folder", ""};
  CertifiedAssets assets;
  assets.add({&index, 1});
  for (const char *path : {"/docs/", "/docs/index.html"}) {
    CHECK_FOR(traps("embedded file", [&] { assets.set(path, {}); }), path);
    CHECK_FOR(traps("embedded file", [&] { assets.remove(path); }), path);
  }
  const auto refuses = [](CertifiedAssets &to, const EmbeddedFile &file) {
    return traps("already an answer", [&] { to.add({&file, 1}); });
  };
  CHECK(refuses(assets, index));
  CHECK(refuses(assets, folder));
  certify(assets);
  CHECK(body_of(get(assets, "/docs/")) == "docs");

  // Nor does an embedded file take an address that has an answer
  CertifiedAssets with_folder;
  with_folder.set("/docs/", text_response("set"));
  CHECK(refuses(with_folder, index));
  CHECK(refuses(with_folder, folder));
  CertifiedAssets with_index;
  with_index.set("/docs/index.html", text_response("set"));
  CHECK(refuses(with_index, index));
  CHECK(refuses(with_index, folder));
}

void changes_need_certify() {
  CertifiedAssets assets;
  const auto needs_certify = [&] {
    const bool refused = traps("call certify", [&] { get(assets, "/a"); });
    certify(assets);
    get(assets, "/a"); // must not trap now
    return refused;
  };
  CHECK(needs_certify());
  CHECK(!needs_certify());
  assets.set("/a", text_response("one"));
  CHECK(needs_certify());
  CHECK(body_of(get(assets, "/a")) == "one");
  assets.set("/a", text_response("two"));
  CHECK(needs_certify());
  CHECK(body_of(get(assets, "/a")) == "two");
  assets.set_fallback(text_response("none", 404));
  CHECK(needs_certify());
  assets.add({&zipped_file, 1});
  CHECK(needs_certify());
  CHECK(!assets.remove("/b")); // nothing changed
  CHECK(!needs_certify());
  CHECK(assets.remove("/a"));
  CHECK(needs_certify());
  CHECK(body_of(get(assets, "/a")) == "none");
}

void the_root_follows_the_answers() {
  const auto root = [](CertifiedAssets &assets) {
    certify(assets);
    return certified_data();
  };
  CertifiedAssets assets;
  assets.set("/a", text_response("a"));
  assets.set("/b", text_response("b"));
  const std::string before = root(assets);
  CHECK(before.size() == 32);
  CHECK(root(assets) == before);
  assets.set("/b", text_response("c"));
  CHECK(root(assets) != before);
  assets.set("/b", text_response("b", 201));
  CHECK(root(assets) != before);
  assets.set("/b", {200, {{"Content-Type", "text/html"}}, "b"});
  CHECK(root(assets) != before);
  assets.set("/b", text_response("b"));
  CHECK(root(assets) == before);
  assets.set("/c", text_response("c"));
  CHECK(root(assets) != before);
  CHECK(assets.remove("/c"));
  CHECK(root(assets) == before);

  CertifiedAssets other_order;
  other_order.set("/b", text_response("b"));
  other_order.set("/a", text_response("a"));
  CHECK(root(other_order) == before);
}

void status_codes() {
  CertifiedAssets assets;
  for (unsigned status = 0; status <= 1000; ++status) {
    const auto code = static_cast<uint16_t>(status);
    const bool refused = traps(
        "status code", [&] { assets.set("/a", text_response("a", code)); });
    CHECK_FOR(refused == (status < 200 || status > 599 || status == 206),
              std::to_string(status));
    if (refused || status % 50 > 4) continue;
    certify(assets);
    const IC_HttpResponse response = get(assets, "/a");
    CHECK_FOR(response.status_code == status, std::to_string(status));
    check_certificate(response, {"a"}, true, std::to_string(status));
  }
  CHECK(traps("the fallback",
              [&] { assets.set_fallback(text_response("", 206)); }));
}

void header_characters() {
  CertifiedAssets assets;
  const auto accepts = [&](const std::string &name, const std::string &value) {
    return !traps("malformed header",
                  [&] { assets.set("/a", {200, {{name, value}}, ""}); });
  };
  const std::string symbols = "!#$%&'*+-.^_`|~";
  for (int i = 0; i < 256; ++i) {
    const std::string c(1, static_cast<char>(i));
    const bool letter_or_digit = (i >= '0' && i <= '9') ||
                                 (i >= 'A' && i <= 'Z') ||
                                 (i >= 'a' && i <= 'z');
    CHECK_FOR(accepts("x" + c, "") ==
                  (letter_or_digit || symbols.find(c) != std::string::npos),
              std::to_string(i));
    CHECK_FOR(accepts("x", "a" + c) == (i == '\t' || (i >= ' ' && i < 127)),
              std::to_string(i));
  }
  CHECK(!accepts("", "x"));
  for (const char *name :
       {"IC-Certificate", "ic-certificate", "IC-CertificateExpression"})
    CHECK_FOR(traps("set by the library",
                    [&] { assets.set("/a", {200, {{name, "x"}}, ""}); }),
              name);
}

void paths() {
  CertifiedAssets assets;
  for (const std::string path : {"", "a", "a/b", "//", "/a//b", "//a", "/a//"})
    CHECK_FOR(traps("starts with a slash", [&] { assets.set(path, {}); }),
              path);
  for (const std::string path : {"/<$>", "/<*>", "/a/<*>/b", "/a/<$>/"})
    CHECK_FOR(traps("reserved", [&] { assets.set(path, {}); }), path);
  constexpr EmbeddedFile bad = {"a", "text/plain", "a", ""};
  CHECK(traps("starts with a slash", [&] { assets.add({&bad, 1}); }));
  for (const std::string path :
       {"/", "/a/", "/<", "/<$>x", "/http_expr", "/\n", "/../a", "/a?b"})
    assets.set(path, text_response(path));
  CHECK(!assets.remove("no path at all"));
}

void size_limit() {
  CertifiedAssets assets;
  assets.set("/big", text_response(std::string(max_body_size, 'x')));
  const std::string too_big(max_body_size + 1, 'x');
  CHECK(traps("too large", [&] { assets.set("/a", text_response(too_big)); }));
  CHECK(
      traps("too large", [&] { assets.set_fallback(text_response(too_big)); }));
  const EmbeddedFile file = {"/b", "text/plain", too_big, ""};
  CHECK(traps("too large", [&] { assets.add({&file, 1}); }));
  const EmbeddedFile zipped = {"/b", "text/plain", "b", too_big};
  CHECK(traps("too large", [&] { assets.add({&zipped, 1}); }));
  certify(assets);
  const IC_HttpResponse response = get(assets, "/big");
  CHECK(response.body.size() == max_body_size);
  check_certificate(response, {"big"}, true, "the largest body");
}

void headers_size_limit() {
  CertifiedAssets assets;
  // A name of one byte, and 8 for each header
  const std::string value(max_headers_size - 9, 'x');
  assets.set("/a", {200, {{"a", value}}, ""});
  CHECK(traps("headers too large",
              [&] { assets.set("/b", {200, {{"a", value + "x"}}, ""}); }));
  CHECK(traps("headers too large", [&] {
    assets.set_fallback({200, {{"a", value}, {"b", ""}}, ""});
  }));
  const Headers many(max_headers_size / 9, {"a", ""});
  assets.set("/many", {200, many, ""});
  Headers too_many = many;
  too_many.push_back({"a", ""});
  CHECK(traps("headers too large",
              [&] { assets.set("/b", {200, too_many, ""}); }));
}

void refused_changes_change_nothing() {
  CertifiedAssets assets;
  assets.set("/a", text_response("a"));
  certify(assets);
  CHECK(traps("status code", [&] { assets.set("/a", text_response("b", 1)); }));
  CHECK(body_of(get(assets, "/a")) == "a");
}

void the_rest_of_a_request_makes_no_difference() {
  CertifiedAssets assets;
  assets.set("/a", text_response("a"));
  certify(assets);
  const IC_HttpResponse expected = get(assets, "/a");
  for (const char *method : {"HEAD", "POST", "DELETE", "", "nonsense"}) {
    IC_API ic_api(CanisterQuery{"http_request"}, false);
    const IC_HttpResponse response = assets.respond(
        ic_api, {method, "/a", {{"Range", "bytes=0-0"}}, {1, 2, 3}, {}});
    CHECK_FOR(response.body == expected.body, method);
    CHECK_FOR(response.status_code == 200, method);
    CHECK_FOR(header(response, "IC-Certificate") ==
                  header(expected, "IC-Certificate"),
              method);
  }
}

void without_a_certificate() {
  CertifiedAssets assets;
  assets.set("/a", text_response("a"));
  certify(assets);
  global_mockIC->clear_data_certificate();
  IC_API ic_api(CanisterQuery{"http_request"}, false);
  const IC_HttpResponse response =
      assets.respond(ic_api, {"GET", "/a", {}, {}, 2});
  CHECK(response.status_code == 200 && body_of(response) == "a");
  CHECK(header(response, "IC-Certificate").empty());
  CHECK(!header(response, "IC-CertificateExpression").empty());
}

void certify_in_a_query() {
  CertifiedAssets assets;
  IC_API ic_api(CanisterQuery{"query"}, false);
  CHECK(traps("set_certified_data", [&] { assets.certify(ic_api); }));
}

void many_files() {
  CertifiedAssets assets;
  const auto path_of = [](int i) {
    return Path{std::to_string(i % 13), std::to_string(i % 7),
                std::to_string(i)};
  };
  const auto url_of = [&](int i) {
    std::string url;
    for (const std::string &part : path_of(i))
      url += "/" + part;
    return url;
  };
  for (int i = 0; i < 2000; i += 2)
    assets.set(url_of(i), text_response(std::to_string(i)));
  certify(assets);
  for (int i = 0; i < 2000; i += 7) {
    const IC_HttpResponse response = get(assets, url_of(i));
    const bool found = i % 2 == 0;
    CHECK_FOR(body_of(response) == (found ? std::to_string(i) : "Not found\n"),
              url_of(i));
    check_certificate(response, path_of(i), found, url_of(i));
  }
}

} // namespace

const std::vector<NativeTest> assets_tests = {
    {"a known root hash", known_root},
    {"answers have a certificate", answers_have_a_certificate},
    {"addresses", addresses},
    {"index files", index_files},
    {"the default fallback", default_fallback},
    {"a page as the fallback", fallback_page},
    {"headers are kept", headers_are_kept},
    {"compressed files", compressed_files},
    {"the headers of embedded files", embedded_headers},
    {"embedded files keep their address", embedded_files_keep_their_address},
    {"changes need certify", changes_need_certify},
    {"the root follows the answers", the_root_follows_the_answers},
    {"status codes", status_codes},
    {"the characters of headers", header_characters},
    {"paths", paths},
    {"the size limit", size_limit},
    {"the size limit of headers", headers_size_limit},
    {"refused changes change nothing", refused_changes_change_nothing},
    {"the rest of a request makes no difference",
     the_rest_of_a_request_makes_no_difference},
    {"without a certificate", without_a_certificate},
    {"certify in a query", certify_in_a_query},
    {"many files", many_files},
};
