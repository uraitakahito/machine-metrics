#!/usr/bin/env bash
# git に入っている shell の script を、みな shellcheck で見る（roster push の確かめと CI の job lint）。
set -euo pipefail
cd "$(dirname "$0")/.."
files=()
while IFS= read -r f; do files+=("$f"); done < <(git ls-files '*.sh')
if [ "${#files[@]}" -eq 0 ]; then
  echo "shell の script は無い"
  exit 0
fi
shellcheck "${files[@]}"
echo "shellcheck が通った: ${#files[@]} 個"
