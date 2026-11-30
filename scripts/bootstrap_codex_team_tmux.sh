#!/usr/bin/env bash
set -euo pipefail

session=${1:-ai-semi}
launch_workers=${2:-}
repo=/home/chickgoose/projects/a1

if [[ "$launch_workers" != "" && "$launch_workers" != "--launch-workers" ]]; then
  printf 'usage: %s [session] [--launch-workers]\n' "$0" >&2
  exit 2
fi

if ! command -v tmux >/dev/null 2>&1; then
  printf 'tmux is not installed\n' >&2
  exit 2
fi

if [[ ! -d "$repo" ]]; then
  printf 'repository not found: %s\n' "$repo" >&2
  exit 2
fi

# WSL/PC restarts erase registered worker worktrees that historically lived
# under /tmp. Restore their committed branch/HEAD state before creating panes.
"$repo/scripts/restore_registered_worktrees.sh" "$repo"

if tmux has-session -t "=$session" 2>/dev/null; then
  printf 'refusing to overwrite existing tmux session: %s\n' "$session" >&2
  printf 'attach with: tmux attach-session -t %s\n' "$session" >&2
  exit 2
fi

tmux new-session -d -s "$session" -x 200 -y 60 -n supervisor -c "$repo"
tmux new-window -d -t "$session":1 -n agents -c "$repo"

# Build an explicit 4-column x 2-row grid.  tmux's generic "tiled" layout
# chooses 3+3+2 for some terminal aspect ratios, so it is not a 4x2 contract.
left_pane=$(tmux display-message -p -t "$session":agents.0 '#{pane_id}')
right_pane=$(tmux split-window -d -h -p 50 -P -F '#{pane_id}' \
  -t "$left_pane" -c "$repo")
tmux split-window -d -h -p 50 -t "$left_pane" -c "$repo" >/dev/null
tmux split-window -d -h -p 50 -t "$right_pane" -c "$repo" >/dev/null

mapfile -t top_panes < <(
  tmux list-panes -t "$session":agents -F '#{pane_left}:#{pane_id}' |
    sort -t: -k1,1n |
    cut -d: -f2-
)
if [[ ${#top_panes[@]} -ne 4 ]]; then
  printf 'expected 4 top-row panes, got %s\n' "${#top_panes[@]}" >&2
  exit 2
fi
for pane in "${top_panes[@]}"; do
  tmux split-window -d -v -p 50 -t "$pane" -c "$repo" >/dev/null
done

mapfile -t panes < <(
  tmux list-panes -t "$session":agents \
    -F '#{pane_top}:#{pane_left}:#{pane_id}' |
    sort -t: -k1,1n -k2,2n |
    cut -d: -f3-
)
if [[ ${#panes[@]} -ne 8 ]]; then
  printf 'expected 8 worker panes, got %s\n' "${#panes[@]}" >&2
  exit 2
fi

for i in "${!panes[@]}"; do
  worker=$((i + 2))
  worktree="/home/chickgoose/projects/a${worker}"
  if [[ ! -d "$worktree" ]]; then
    printf 'worker worktree not found: %s\n' "$worktree" >&2
    exit 2
  fi
  tmux select-pane -t "${panes[$i]}" -T "a${worker}"
  tmux send-keys -t "${panes[$i]}" "cd '$worktree'" Enter
  if [[ "$launch_workers" == "--launch-workers" ]]; then
    effort=medium
    case "$worker" in
      5|6|9) effort=high ;;
    esac
    tmux send-keys -t "${panes[$i]}" \
      "codex -m gpt-5.6-sol -c 'model_reasoning_effort=\"$effort\"'" Enter
  fi
done

tmux select-window -t "$session":supervisor

printf 'created tmux team: %s\n' "$session"
printf '  window 0: supervisor\n'
printf '  window 1: agents (a2-a9, 8 tiled shells)\n'
if [[ "$launch_workers" == "--launch-workers" ]]; then
  printf '  workers: interactive Codex launched in a2-a9 worktrees\n'
else
  printf '  workers: shells only; add --launch-workers to start Codex\n'
fi
printf 'attach: tmux attach-session -t %s\n' "$session"
printf 'inspect: tmux list-panes -t %s:agents -F '\''#{pane_index}|#{pane_title}|#{pane_current_command}'\''\n' "$session"
