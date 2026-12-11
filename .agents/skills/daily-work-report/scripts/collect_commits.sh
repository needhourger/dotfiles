#!/usr/bin/env bash
# Usage: collect_commits.sh [ROOT] [DATE] [email|all]
set -euo pipefail

root=$(cd "${1:-.}" && pwd -P)
day=${2:-$(date +%F)}
mode=${3:-email}
case "$mode" in
  email|all) ;;
  *) echo "Invalid author mode: $mode" >&2; exit 2 ;;
esac
if [[ ! "$day" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
  echo "Expected YYYY-MM-DD" >&2
  exit 2
fi

printf 'root=%s\ndate=%s\nauthor_mode=%s\n' "$root" "$day" "$mode"
found=0
while IFS= read -r -d '' gitdir; do
  repo=${gitdir%/.git}
  [[ "$(git -C "$repo" rev-parse --show-toplevel 2>/dev/null)" == "$repo" ]] || continue
  rel=${repo#"$root"/}
  [[ "$repo" != "$root" ]] || rel=.
  email=''
  if [[ "$mode" == email ]]; then
    email=$(git -C "$repo" config --get user.email || true)
    if [[ -z "$email" ]]; then
      printf 'repo=%s status=no_git_user_email\n' "$rel"
      continue
    fi
  fi
  if ! log=$(git -C "$repo" log --no-merges \
      --since-as-filter="$day 00:00:00" --until="$day 23:59:59" \
      --date=format-local:'%Y-%m-%d %H:%M' \
      --format='%h%x1f%cd%x1f%ae%x1f%an%x1f%s'); then
    printf 'repo=%s status=git_log_failed\n' "$rel"
    continue
  fi
  printed=0
  while IFS= read -r line; do
    [[ -n "$line" ]] || continue
    IFS=$'\x1f' read -r hash when author_email author subject <<< "$line"
    [[ "${when% *}" == "$day" ]] || continue
    [[ "$mode" == all || "$email" == "$author_email" ]] || continue
    if [[ "$printed" == 0 ]]; then
      printf 'repo=%s\n' "$rel"
      printed=1
      found=1
    fi
    printf -- '- `%s` %s — %s (%s)\n' "$hash" "${when#* }" "$subject" "$author"
  done <<< "$log"
done < <(
  find "$root" \( -name node_modules -o -name .venv -o -name venv -o -name vendor \
    -o -name dist -o -name build -o -name .tox -o -name __pycache__ \) -prune -o \
    -name .git \( -type d -o -type f \) -print0 -prune
)
if [[ "$found" == 0 ]]; then
  printf '(no matching commits on %s)\n' "$day"
fi
