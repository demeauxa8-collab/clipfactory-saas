#!/bin/bash
# Builds the worker's native tool (native/facemap: where the faces are, with Apple's
# Vision framework) into native/bin, which git ignores. macOS only.
# Nothing depends on it to run: without the tool, clips are framed as before.
set -euo pipefail

worker="$(cd "$(dirname "$0")/.." && pwd)"
source="$worker/native/facemap/main.swift"
target="$worker/native/bin/facemap"

if [ "$(uname -s)" != "Darwin" ]; then
  echo "facemap: needs macOS, not built" >&2
  exit 1
fi
if [ -x "$target" ] && [ "$target" -nt "$source" ] && [ "$target" -nt "$0" ]; then
  echo "facemap: up to date"
  exit 0
fi
# The command line tools compile it even where Xcode waits for its licence.
if [ -z "${DEVELOPER_DIR:-}" ] && [ -d /Library/Developer/CommandLineTools ]; then
  export DEVELOPER_DIR=/Library/Developer/CommandLineTools
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
xcrun swiftc -O -swift-version 5 -target "$(uname -m)-apple-macos14.0" \
  -module-cache-path "$work/modules" "$source" -o "$work/facemap"
if ! "$work/facemap" --check >/dev/null 2>&1; then
  echo "facemap: compiled, but Vision does not answer on this machine" >&2
  exit 1
fi
mkdir -p "$(dirname "$target")"
# In one move: a running worker sees the old tool or the new one, never half of it.
mv "$work/facemap" "$target"
echo "facemap: built"
