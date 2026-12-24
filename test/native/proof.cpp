#include "proof.h"

#include <algorithm>
#include <stdexcept>

using certified_assets::as_bytes;
using certified_assets::sha256;

namespace {

class CborReader {
public:
  explicit CborReader(std::string_view cbor) : m_rest(cbor) {
    if (take(3) != "\xd9\xd9\xf7") fail("no CBOR tag");
  }

  uint64_t head(uint8_t major_type) {
    const uint8_t first = byte();
    if (first >> 5 != major_type) fail("another type");
    const uint8_t low = first & 31;
    if (low < 24) return low;
    if (low > 27) fail("no length");
    const int size = 1 << (low - 24);
    uint64_t value = 0;
    for (int i = 0; i < size; ++i)
      value = value << 8 | byte();
    const uint64_t shorter = size == 1 ? 24 : uint64_t{1} << (size * 4);
    if (value < shorter) fail("a length that could be shorter");
    return value;
  }

  std::string text(uint8_t major_type) {
    return std::string(take(head(major_type)));
  }

  ProofNode node() {
    const uint64_t size = head(4);
    const uint64_t kind = head(0);
    ProofNode node;
    if (kind > 4) fail("another kind of node");
    node.kind = static_cast<ProofNode::Kind>(kind);
    const uint64_t expected = kind == 0 ? 1 : kind <= 2 ? 3 : 2;
    if (size != expected) fail("a node of another size");
    if (node.kind == ProofNode::Fork) {
      node.children.push_back(this->node());
      node.children.push_back(this->node());
    } else if (node.kind != ProofNode::Empty) {
      node.bytes = text(2);
      if (node.kind == ProofNode::Labeled)
        node.children.push_back(this->node());
      if (node.kind == ProofNode::Pruned && node.bytes.size() != 32)
        fail("a hash of another size");
    }
    return node;
  }

  void end() const {
    if (!m_rest.empty()) fail("bytes after the end");
  }

private:
  [[noreturn]] static void fail(const std::string &what) {
    throw std::runtime_error("proof: " + what);
  }

  std::string_view take(uint64_t size) {
    if (size > m_rest.size()) fail("cut short");
    const std::string_view taken = m_rest.substr(0, size);
    m_rest.remove_prefix(size);
    return taken;
  }

  uint8_t byte() { return static_cast<uint8_t>(take(1)[0]); }

  std::string_view m_rest;
};

// The nodes under the forks, from left to right
void flatten(const ProofNode &node, std::vector<const ProofNode *> &out) {
  if (node.kind == ProofNode::Fork) {
    for (const ProofNode &child : node.children)
      flatten(child, out);
  } else if (node.kind != ProofNode::Empty) {
    out.push_back(&node);
  }
}

} // namespace

ProofNode parse_proof(std::string_view cbor) {
  CborReader reader(cbor);
  ProofNode node = reader.node();
  reader.end();
  return node;
}

std::vector<std::string> parse_expression_path(std::string_view cbor) {
  CborReader reader(cbor);
  std::vector<std::string> path;
  for (uint64_t i = reader.head(4); i > 0; --i)
    path.push_back(reader.text(3));
  reader.end();
  return path;
}

certified_assets::Hash proof_hash(const ProofNode &node) {
  switch (node.kind) {
  case ProofNode::Empty:
    return sha256({"\x11ic-hashtree-empty"});
  case ProofNode::Fork:
    return sha256({"\x10ic-hashtree-fork",
                   as_bytes(proof_hash(node.children[0])),
                   as_bytes(proof_hash(node.children[1]))});
  case ProofNode::Labeled:
    return sha256({"\x13ic-hashtree-labeled", node.bytes,
                   as_bytes(proof_hash(node.children[0]))});
  case ProofNode::Leaf:
    return sha256({"\x10ic-hashtree-leaf", node.bytes});
  case ProofNode::Pruned:
    break;
  }
  certified_assets::Hash hash;
  std::copy(node.bytes.begin(), node.bytes.end(), hash.begin());
  return hash;
}

Lookup look_up(const ProofNode &node, const std::vector<std::string> &path) {
  if (path.empty())
    return node.kind == ProofNode::Pruned ? Lookup::Unknown : Lookup::Found;
  std::vector<const ProofNode *> nodes;
  flatten(node, nodes);

  const ProofNode *before = nullptr; // the last label below the wanted one
  bool hidden = false;               // something pruned after it
  for (const ProofNode *next : nodes) {
    if (next->kind == ProofNode::Leaf) return Lookup::Absent;
    if (next->kind == ProofNode::Pruned) {
      hidden = true;
      continue;
    }
    if (before != nullptr && next->bytes <= before->bytes)
      throw std::runtime_error("proof: labels out of order");
    if (next->bytes == path[0])
      return look_up(next->children[0], {path.begin() + 1, path.end()});
    if (next->bytes > path[0]) break;
    before = next;
    hidden = false;
  }
  return hidden ? Lookup::Unknown : Lookup::Absent;
}
