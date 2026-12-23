#!/usr/bin/env bash
# Regenerates docs/llms-full.txt (the README and the pages behind it as plain Markdown with absolute links)
# for the GitHub Pages site. Run it after editing them.
set -euo pipefail
cd "$(dirname "$0")/.."
repo="https://github.com/prateekmulye/blender-gpu-mcp/blob/main"
raw="https://raw.githubusercontent.com/prateekmulye/blender-gpu-mcp/main"
page() { # file: relative links become absolute, from where the file is
  local up="$repo"
  [[ $1 == docs/* ]] && up="$repo/docs"
  sed -E \
    -e "s#\]\((docs/)?images/#](${raw}/docs/images/#g" \
    -e "s#\]\(\.\./#](${repo}/#g" \
    -e "s#\]\(([A-Za-z][A-Za-z0-9_-]*(\.md|/)[^):]*)\)#](${up}/\1)#g" \
    "$1"
}
{
  echo "<!-- Generated from README.md and docs/ by scripts/build-site.sh. Source: $repo/README.md -->"
  for f in README.md docs/TOOLS.md docs/SERVER.md docs/STUDIO.md docs/COMPARE.md; do page "$f"; echo; done
} > docs/llms-full.txt
echo "wrote docs/llms-full.txt"
