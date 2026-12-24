// The checks of the native tests
#pragma once

#include <functional>
#include <stdexcept>
#include <string>
#include <vector>

[[noreturn]] inline void check_failed(const char *file, int line,
                                      const std::string &what) {
  throw std::runtime_error(std::string(file) + ":" + std::to_string(line) +
                           ": " + what);
}

#define CHECK(condition)                                                       \
  do {                                                                         \
    if (!(condition)) check_failed(__FILE__, __LINE__, #condition);            \
  } while (false)

// The same, for a check in a loop: note says which round failed
#define CHECK_FOR(condition, note)                                             \
  do {                                                                         \
    if (!(condition))                                                          \
      check_failed(__FILE__, __LINE__,                                         \
                   std::string(#condition ", for ") + (note));                 \
  } while (false)

// Whether f traps with this text in its message
inline bool traps(const std::string &text, const std::function<void()> &f) {
  try {
    f();
  } catch (const std::exception &e) {
    return std::string(e.what()).find(text) != std::string::npos;
  }
  return false;
}

struct NativeTest {
  const char *name;
  void (*run)();
};

extern const std::vector<NativeTest> tree_tests;
extern const std::vector<NativeTest> assets_tests;
