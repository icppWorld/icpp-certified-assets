// The native unit tests: the library on icpp's Mock IC, without a network.
#include "check.h"
#include "mock_ic.h"

int main() {
  MockIC mock_ic(false);
  constexpr const char *no_arguments = "4449444c0000";
  for (const auto *tests : {&tree_tests, &assets_tests}) {
    for (const NativeTest &test : *tests)
      mock_ic.run_test(test.name, test.run, no_arguments, "", true);
  }
  return mock_ic.test_summary();
}
