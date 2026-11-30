#!/usr/bin/env bash
set -euo pipefail

repo=${1:-/home/chickgoose/projects/a1}

if ! git -C "$repo" rev-parse --git-common-dir >/dev/null 2>&1; then
  printf 'not a Git worktree: %s\n' "$repo" >&2
  exit 2
fi

restored=0
present=0
failed=0

while IFS='|' read -r worktree_path recorded_head recorded_branch; do
  if [[ -d "$worktree_path" ]]; then
    present=$((present + 1))
    continue
  fi

  # Reboots erase the historical temporary worker checkouts. Do not
  # automatically recreate an unexpected missing persistent worktree.
  case "$worktree_path" in
    /tmp/*) ;;
    *)
      printf 'HOLD_MISSING_PERSISTENT_WORKTREE|%s\n' "$worktree_path" >&2
      failed=$((failed + 1))
      continue
      ;;
  esac

  if ! git -C "$repo" cat-file -e "$recorded_head^{commit}" 2>/dev/null; then
    printf 'HOLD_MISSING_COMMIT_OBJECT|%s|%s\n' \
      "$worktree_path" "$recorded_head" >&2
    failed=$((failed + 1))
    continue
  fi

  if [[ "$recorded_branch" == DETACHED ]]; then
    if ! git -C "$repo" worktree add --detach --force \
      "$worktree_path" "$recorded_head"; then
      printf 'RESTORE_FAILED|%s\n' "$worktree_path" >&2
      failed=$((failed + 1))
      continue
    fi
  else
    branch_name=${recorded_branch#refs/heads/}
    branch_head=$(git -C "$repo" rev-parse --verify "$recorded_branch^{commit}" 2>/dev/null || true)
    if [[ "$branch_head" != "$recorded_head" ]]; then
      printf 'HOLD_BRANCH_HEAD_MISMATCH|%s|recorded=%s|branch=%s\n' \
        "$worktree_path" "$recorded_head" "${branch_head:-missing}" >&2
      failed=$((failed + 1))
      continue
    fi
    if ! git -C "$repo" worktree add --force "$worktree_path" "$branch_name"; then
      printf 'RESTORE_FAILED|%s\n' "$worktree_path" >&2
      failed=$((failed + 1))
      continue
    fi
  fi

  actual_head=$(git -C "$worktree_path" rev-parse --verify HEAD 2>/dev/null || true)
  if [[ "$actual_head" != "$recorded_head" ]]; then
    printf 'RESTORE_HEAD_MISMATCH|%s|expected=%s|actual=%s\n' \
      "$worktree_path" "$recorded_head" "${actual_head:-missing}" >&2
    failed=$((failed + 1))
    continue
  fi

  printf 'RESTORED|%s|%s\n' "$worktree_path" "$recorded_head"
  restored=$((restored + 1))
done < <(
  git -C "$repo" worktree list --porcelain |
    awk '
      /^worktree / {
        if (path != "") print path "|" head "|" branch
        path=substr($0,10); head=""; branch=""
      }
      /^HEAD / { head=substr($0,6) }
      /^branch / { branch=substr($0,8) }
      /^detached$/ { branch="DETACHED" }
      END { if (path != "") print path "|" head "|" branch }
    '
)

printf 'WORKTREE_RESTORE_SUMMARY|present=%d|restored=%d|failed=%d\n' \
  "$present" "$restored" "$failed"

if [[ "$failed" -ne 0 ]]; then
  exit 1
fi

