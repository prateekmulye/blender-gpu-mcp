#!/usr/bin/env bash
# Regenerates docs/llms-full.txt (the README as plain Markdown with absolute links)
# for the GitHub Pages site. Run it after editing README.md.
set -euo pipefail
cd "$(dirname "$0")/.."
repo="https://github.com/prateekmulye/blender-gpu-mcp/blob/main"
raw="https://raw.githubusercontent.com/prateekmulye/blender-gpu-mcp/main"
{
  echo "<!-- Generated from README.md by scripts/build-site.sh. Source: $repo/README.md -->"
  sed -E \
    -e "s#\]\(docs/images/#](${raw}/docs/images/#g" \
    -e "s#\]\((SECURITY\.md|tests/[^)]*|skills/[^)]*|design/[^)]*|docs/[^)]*\.md)\)#](${repo}/\1)#g" \
    README.md
} > docs/llms-full.txt
echo "wrote docs/llms-full.txt"
