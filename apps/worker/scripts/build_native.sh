#!/bin/bash
# Builds the worker's native tools into native/bin, which git ignores. macOS only.
#   facemap    where the faces are, with Apple's Vision framework
#   soundmap   where somebody laughs, with Apple's SoundAnalysis framework
#   wordmap    when each word is said, with Apple's Speech framework (macOS 26)
# The editor (SELECTION_METHOD=v4) does not start without facemap and wordmap, nor with those of
# an older version. Without soundmap, the sound marks of an episode miss its laughs. The other
# methods run without any of them: clips are framed as before.
set -euo pipefail

worker="$(cd "$(dirname "$0")/.." && pwd)"

if [ "$(uname -s)" != "Darwin" ]; then
  echo "native tools: need macOS, not built" >&2
  exit 1
fi
# The command line tools compile them even where Xcode waits for its licence.
if [ -z "${DEVELOPER_DIR:-}" ] && [ -d /Library/Developer/CommandLineTools ]; then
  export DEVELOPER_DIR=/Library/Developer/CommandLineTools
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
failed=0
for tool in facemap soundmap wordmap; do
  source="$worker/native/$tool/main.swift"
  target="$worker/native/bin/$tool"
  if [ -x "$target" ] && [ "$target" -nt "$source" ] && [ "$target" -nt "$0" ]; then
    echo "$tool: up to date"
    continue
  fi
  if ! xcrun swiftc -O -swift-version 5 -target "$(uname -m)-apple-macos14.0" \
    -module-cache-path "$work/modules" "$source" -o "$work/$tool"; then
    echo "$tool: not built" >&2
    failed=1
    continue
  fi
  if ! "$work/$tool" --check >/dev/null; then  # it says why
    echo "$tool: compiled, but macOS does not answer it on this machine" >&2
    failed=1
    continue
  fi
  mkdir -p "$(dirname "$target")"
  # In one move: a running worker sees the old tool or the new one, never half of it.
  mv "$work/$tool" "$target"
  echo "$tool: built"
done
exit "$failed"
