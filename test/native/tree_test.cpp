#include <algorithm>
#include <random>
#include <set>

#include "certified_assets_tree.h"
#include "check.h"
#include "proof.h"

using namespace certified_assets;
using namespace std::string_literals;
using Path = HashTree::Path;

namespace {

std::string hex(const Hash &hash) {
  std::string out;
  for (const uint8_t byte : hash)
    for (const int digit : {byte >> 4, byte & 15})
      out += "0123456789abcdef"[digit];
  return out;
}

HashTree tree_of(const std::vector<Path> &paths) {
  HashTree tree;
  for (const Path &path : paths)
    tree.insert(path);
  tree.compute_hashes();
  return tree;
}

// The proof, after a check that it belongs to the tree
ProofNode proof_of(const HashTree &tree, const std::vector<Path> &paths) {
  ProofNode proof = parse_proof(tree.witness(paths));
  CHECK(proof_hash(proof) == tree.root_hash());
  return proof;
}

std::string cbor_head(uint8_t major_type, uint64_t value) {
  std::string out;
  append_cbor_head(out, major_type, value);
  return out;
}

void sha256_vectors() {
  CHECK(hex(sha256({})) ==
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
  CHECK(hex(sha256({"abc"})) ==
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  // Any split of the input, over the borders of a block of 64 bytes
  const std::string text(200, 'x');
  const std::string_view view(text);
  for (size_t i = 0; i <= text.size(); ++i)
    CHECK_FOR(sha256({view.substr(0, i), "", view.substr(i)}) == sha256({view}),
              std::to_string(i));
}

void cbor_heads() {
  CHECK(cbor_head(0, 0) == "\x00"s);
  CHECK(cbor_head(0, 23) == "\x17"s);
  CHECK(cbor_head(0, 24) == "\x18\x18"s);
  CHECK(cbor_head(2, 0) == "\x40"s);
  CHECK(cbor_head(2, 255) == "\x58\xff"s);
  CHECK(cbor_head(2, 256) == "\x59\x01\x00"s);
  CHECK(cbor_head(3, 65535) == "\x79\xff\xff"s);
  CHECK(cbor_head(3, 65536) == "\x7a\x00\x01\x00\x00"s);
  CHECK(cbor_head(4, 3) == "\x83"s);
  CHECK(cbor_head(4, 0xffffffff) == "\x9a\xff\xff\xff\xff"s);
  CHECK(cbor_head(0, 0x100000000) == "\x1b\x00\x00\x00\x01\x00\x00\x00\x00"s);
  CHECK(cbor_head(0, UINT64_MAX) == "\x1b\xff\xff\xff\xff\xff\xff\xff\xff"s);
}

void empty_tree() {
  const HashTree tree = tree_of({});
  // SHA-256 of "\x10ic-hashtree-leaf"
  CHECK(hex(tree.root_hash()) ==
        "d001f3e7b82166c6d343a1efe776e96ac02a23a51e0898bc2c4e323fce0e622c");
  CHECK(tree.depth_of({"a"}) == 0);
  CHECK(look_up(proof_of(tree, {{"a"}}), {"a"}) == Lookup::Absent);
}

void order_makes_no_difference() {
  std::vector<Path> paths;
  for (int i = 0; i < 50; ++i)
    paths.push_back({std::to_string(i % 7), std::to_string(i), "end"});
  const HashTree tree = tree_of(paths);
  std::mt19937 random(1);
  for (int round = 0; round < 10; ++round) {
    std::shuffle(paths.begin(), paths.end(), random);
    CHECK(tree_of(paths).root_hash() == tree.root_hash());
  }
  paths.push_back(paths[3]); // the same path twice
  CHECK(tree_of(paths).root_hash() == tree.root_hash());
  paths.push_back({"8", "end"});
  CHECK(tree_of(paths).root_hash() != tree.root_hash());
}

void hashes_follow_a_later_insert() {
  HashTree tree = tree_of({{"a"}, {"b"}});
  tree.insert({"c"});
  tree.compute_hashes();
  CHECK(tree.root_hash() == tree_of({{"a"}, {"b"}, {"c"}}).root_hash());
}

// Bytes above 127 come after the others, whether char is signed or not
void labels_sort_as_bytes() {
  const std::vector<Path> paths = {{"\xff"}, {"a"}, {"\x80"},
                                   {"\x01"}, {""},  {"\0"s}};
  const HashTree tree = tree_of(paths);
  for (const Path &path : paths)
    CHECK(look_up(proof_of(tree, {path}), path) == Lookup::Found);
  for (const Path &path :
       std::vector<Path>{{"b"}, {"\x81"}, {"\x7f"}, {"\x02"}})
    CHECK(look_up(proof_of(tree, {path}), path) == Lookup::Absent);
}

void depth() {
  const HashTree tree = tree_of({{"a", "b", "c"}, {"a", "x"}});
  CHECK(tree.depth_of({}) == 0);
  CHECK(tree.depth_of({"z", "b"}) == 0);
  CHECK(tree.depth_of({"a", "z", "c"}) == 1);
  CHECK(tree.depth_of({"a", "b", "z"}) == 2);
  CHECK(tree.depth_of({"a", "b", "c"}) == 3);
  CHECK(tree.depth_of({"a", "b", "c", "d"}) == 3);
}

// Every number of children, and every place between them
void every_width() {
  for (int width = 1; width <= 40; ++width) {
    std::vector<Path> paths;
    for (int i = 0; i < width; ++i)
      paths.push_back({std::string(1, static_cast<char>(2 * i + 1)), "end"});
    const HashTree tree = tree_of(paths);
    for (int i = 0; i <= 2 * width; ++i) {
      const Path path{std::string(1, static_cast<char>(i)), "end"};
      const std::string note =
          std::to_string(width) + " wide, at " + std::to_string(i);
      CHECK_FOR(look_up(proof_of(tree, {path}), path) ==
                    (i % 2 ? Lookup::Found : Lookup::Absent),
                note);
    }
  }
}

void proofs_leave_out_the_rest() {
  std::vector<Path> paths;
  for (int i = 0; i < 1000; ++i)
    paths.push_back({std::to_string(10000 + i), "end"});
  const HashTree tree = tree_of(paths);
  const std::string proof = tree.witness({{"10500", "end"}});
  // Ten hashes of 32 bytes lead to one of a thousand
  CHECK_FOR(proof.size() < 500, std::to_string(proof.size()));
  CHECK(look_up(parse_proof(proof), {"10100", "end"}) == Lookup::Unknown);
  // A proof of nothing is one hash
  CHECK(tree.witness({}).size() < 50);
  CHECK(proof_hash(parse_proof(tree.witness({}))) == tree.root_hash());
}

void random_trees() {
  std::mt19937 random(2);
  const std::vector<std::string> labels = {"",     "a", "ab", "b", "\xff",
                                           "\x7f", "é", "<",  "=", "~"};
  const auto random_path = [&]() {
    Path path;
    for (size_t i = random() % 5; i > 0; --i)
      path.push_back(labels[random() % labels.size()]);
    path.emplace_back("$"); // so that no path is the start of another
    return path;
  };
  for (int round = 0; round < 300; ++round) {
    std::set<Path> paths;
    for (size_t i = random() % 40; i > 0; --i)
      paths.insert(random_path());
    const HashTree tree = tree_of({paths.begin(), paths.end()});
    for (int i = 0; i < 20; ++i) {
      std::vector<Path> asked;
      for (size_t n = 1 + random() % 4; n > 0; --n)
        asked.push_back(random_path());
      const ProofNode proof = proof_of(tree, asked);
      for (const Path &path : asked)
        CHECK_FOR(look_up(proof, path) ==
                      (paths.contains(path) ? Lookup::Found : Lookup::Absent),
                  "round " + std::to_string(round));
    }
  }
}

} // namespace

const std::vector<NativeTest> tree_tests = {
    {"SHA-256", sha256_vectors},
    {"the heads of CBOR items", cbor_heads},
    {"an empty tree", empty_tree},
    {"the order of the paths makes no difference", order_makes_no_difference},
    {"the hashes follow a later insert", hashes_follow_a_later_insert},
    {"labels sort as bytes", labels_sort_as_bytes},
    {"how deep a path goes", depth},
    {"trees of every width", every_width},
    {"proofs leave out the rest", proofs_leave_out_the_rest},
    {"random trees", random_trees},
};
