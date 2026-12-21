#!/usr/bin/env bash
# Enforce commit identity rules on base..HEAD (or all commits when no base).
# Used as the pre-push hook (git passes a remote name, which is ignored) and in CI.
set -euo pipefail

AUTHOR_OK=("amanyadavmhow2@gmail.com" "141989801+Aman4563@users.noreply.github.com")
COMMITTER_OK=("${AUTHOR_OK[@]}" "noreply@github.com")

base="${1:-}"
if [ -n "$base" ] && git remote | grep -qx -- "$base"; then
  base=""
fi

if [ -n "$base" ]; then
  range="$base..HEAD"
else
  range="HEAD"
fi

in_list() {
  local needle="$1"; shift
  local item
  for item in "$@"; do
    [ "$item" = "$needle" ] && return 0
  done
  return 1
}

status=0
while IFS='|' read -r sha an ae cn ce; do
  [ -z "$sha" ] && continue
  if ! in_list "$ae" "${AUTHOR_OK[@]}"; then
    echo "bad author email on ${sha:0:12}: $an <$ae>" >&2
    status=1
  fi
  if ! in_list "$ce" "${COMMITTER_OK[@]}"; then
    echo "bad committer email on ${sha:0:12}: $cn <$ce>" >&2
    status=1
  fi
  if printf '%s %s %s %s' "$an" "$ae" "$cn" "$ce" | grep -qi 'ethara'; then
    echo "Ethara identity on ${sha:0:12}" >&2
    status=1
  fi
done < <(git log --format='%H|%an|%ae|%cn|%ce' "$range")

exit "$status"
