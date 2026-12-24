// Reads a proof the way a gateway does. Written from the IC's interface
// specification, and shares nothing with the library but SHA-256.
#pragma once

#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

#include "certified_assets_tree.h"

struct ProofNode {
  enum Kind { Empty, Fork, Labeled, Leaf, Pruned };
  Kind kind = Empty;
  std::string bytes; // the label, the contents of a leaf, or the hash
  std::vector<ProofNode> children;
};

enum class Lookup {
  Found,
  Absent, // the proof shows that it is not in the tree
  Unknown // the proof doesn't tell
};

// Both throw when the CBOR is not exactly what the specification asks for
ProofNode parse_proof(std::string_view cbor);
std::vector<std::string> parse_expression_path(std::string_view cbor);

certified_assets::Hash proof_hash(const ProofNode &node);
Lookup look_up(const ProofNode &node, const std::vector<std::string> &path);
