#!/usr/bin/env bash
# Packs the last commit as the archive of a release, with what an app vendors, and
# prints its path:
#   scripts/make-release-archive.sh <folder>
set -euo pipefail
folder=$(cd "$1" && pwd)
cd "$(dirname "${BASH_SOURCE[0]}")/.."

name="icpp-certified-assets-v$(git show HEAD:version.txt)"
git archive --format=tar --prefix="$name/" HEAD \
  src tools docs/release-notes version.txt LICENSE README.md SECURITY.md |
  gzip -n > "$folder/$name.tar.gz"
echo "$folder/$name.tar.gz"
