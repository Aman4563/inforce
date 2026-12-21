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

# Capture first so a failing git log fails closed (process substitution would hide it).
if ! log=$(git log --format='%H%x1f%an%x1f%ae%x1f%cn%x1f%ce%x1f%B%x1e' "$range"); then
  echo "check-authors: cannot read history for $range" >&2
  exit 2
fi

status=0
while IFS=$'\x1f' read -r -d $'\x1e' sha an ae cn ce msg; do
  sha="${sha#$'\n'}"
  [ -z "$sha" ] && continue
  if ! in_list "$ae" "${AUTHOR_OK[@]}"; then
    echo "bad author email on ${sha:0:12}: $an <$ae>" >&2
    status=1
  fi
  if ! in_list "$ce" "${COMMITTER_OK[@]}"; then
    echo "bad committer email on ${sha:0:12}: $cn <$ce>" >&2
    status=1
  fi
  if printf '%s %s %s %s %s' "$an" "$ae" "$cn" "$ce" "$msg" | grep -qi 'ethara'; then
    echo "Ethara identity or mention on ${sha:0:12}" >&2
    status=1
  fi
done <<< "$log"

exit "$status"
