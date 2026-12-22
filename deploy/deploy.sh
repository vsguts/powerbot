#!/usr/bin/env bash
# Brings every powerbot-* install on this host to the tip of main, once CI has passed on that commit.
# Run by powerbot-deploy.timer; README, "CI/CD".
set -uo pipefail

ROOT=${POWERBOT_ROOT:-/root}
REPO=${POWERBOT_REPO:-vsguts/powerbot}
# Deployed first, so a bad release stops here; its bot also sends the reports.
CANARY=${POWERBOT_CANARY:-powerbot-luxpower}
STATE_DIR=${POWERBOT_STATE_DIR:-/var/lib/powerbot-deploy}
LOCK_FILE=${POWERBOT_LOCK_FILE:-/run/lock/powerbot-deploy.lock}
BACKUP_DIR=${POWERBOT_BACKUP_DIR:-$ROOT/backups/auto}
SETTLE_SECONDS=${POWERBOT_SETTLE_SECONDS:-45}
KEEP_BACKUPS=5
CI_CHECK="test"

FAILED_FILE=$STATE_DIR/failed
REASON=""

log() { echo "$*"; }

fail() {
  REASON=$1
  log "$1"
  return 1
}

setting() {
  sed -n "s/^$2=//p" "$1/.env" | tail -1 | tr -d "\"'"
}

# The token goes in on stdin: a command line is visible in the process list.
notify() {
  local token chat
  token=$(setting "$ROOT/$CANARY" BOT_TOKEN)
  for chat in $(setting "$ROOT/$CANARY" ADMIN_CHAT_ID | tr ',' ' '); do
    printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$token" |
      curl -fsS -m 30 -o /dev/null -K - --data-urlencode "chat_id=$chat" --data-urlencode "text=$1" ||
      log "could not notify an admin"
  done
}

# success, pending or failure
ci_status() {
  curl -fsS -m 30 "https://api.github.com/repos/$REPO/commits/$1/check-runs?check_name=$CI_CHECK" | python3 -c '
import json, sys
runs = json.load(sys.stdin)["check_runs"]
if not runs or any(run["status"] != "completed" for run in runs):
    print("pending")
else:
    print("success" if all(run["conclusion"] == "success" for run in runs) else "failure")
'
}

container_state() {
  local id
  id=$(cd "$1" && docker compose ps -aq bot 2>/dev/null | head -1)
  [ -n "$id" ] && docker inspect -f '{{.Id}} {{.State.Status}} {{.RestartCount}}' "$id"
}

# A bot stopped by hand (for a register dump, say) is left alone until someone starts it again.
is_up() {
  case "$(container_state "$1" | cut -d' ' -f2)" in
    running | restarting) return 0 ;;
    *) return 1 ;;
  esac
}

# SQLite's own backup is consistent while the bot keeps writing.
backup() {
  python3 - "$1/data/bot.sqlite3" "$2/$(basename "$1").sqlite3" <<'PY'
import sqlite3, sys
source = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
target = sqlite3.connect(sys.argv[2])
source.backup(target)
target.close()
PY
}

prune_backups() {
  local old
  find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d | sort -r | tail -n "+$((KEEP_BACKUPS + 1))" |
    while read -r old; do rm -rf "$old"; done
}

# Up, and not crash-looping: Docker restarts a crashing bot, so a look at its status alone would miss it.
start_bot() {
  local before after
  (cd "$1" && docker compose up -d --build) || return 1
  before=$(container_state "$1")
  sleep "$SETTLE_SECONDS"
  after=$(container_state "$1")
  [ "$before" = "$after" ] && [ "$(echo "$after" | cut -d' ' -f2)" = running ]
}

deploy() {
  local dir=$1 target=$2 backup_to=$3 previous
  previous=$(git -C "$dir" rev-parse HEAD)
  [ "$(git -C "$dir" branch --show-current)" = main ] || { fail "not on main"; return 1; }
  [ -z "$(git -C "$dir" status --porcelain --untracked-files=no)" ] || { fail "has local changes"; return 1; }
  backup "$dir" "$backup_to" || { fail "the database backup failed"; return 1; }
  if ! git -C "$dir" fetch -q origin main || ! git -C "$dir" merge -q --ff-only "$target"; then
    fail "main cannot be fast-forwarded"
    return 1
  fi
  start_bot "$dir" && return 0

  if git -C "$dir" reset -q --hard "$previous" && start_bot "$dir"; then
    fail "the bot did not start; rolled back to ${previous:0:7}"
  else
    fail "the bot did not start, AND THE ROLLBACK to ${previous:0:7} FAILED"
  fi
}

main() {
  local target dir name backup_to subject
  local installs=() deployed=""

  exec 9>"$LOCK_FILE"
  flock -n 9 || return 0
  mkdir -p "$STATE_DIR"

  # Asks the remote without writing anything: this runs every few minutes on an SD card.
  target=$(git -C "$ROOT/$CANARY" ls-remote origin refs/heads/main | cut -f1)
  [ -n "$target" ] || { log "GitHub is unreachable"; return 0; }
  [ "$target" != "$(cat "$FAILED_FILE" 2>/dev/null)" ] || return 0

  for dir in "$ROOT/$CANARY" "$ROOT"/powerbot-*; do
    [ -f "$dir/.env" ] && [ -f "$dir/compose.yaml" ] || continue
    # The glob names the canary a second time.
    [[ " ${installs[*]-} " != *" $dir "* ]] || continue
    [ "$(git -C "$dir" rev-parse HEAD)" != "$target" ] && is_up "$dir" && installs+=("$dir")
  done
  [ "${#installs[@]}" -gt 0 ] || return 0

  case "$(ci_status "$target")" in
    success) ;;
    failure) log "CI failed on ${target:0:7}: not deploying"; return 0 ;;
    *) log "CI has not finished on ${target:0:7}"; return 0 ;;
  esac

  backup_to=$BACKUP_DIR/$(date +%Y%m%d-%H%M%S)
  (umask 077 && mkdir -p "$backup_to")
  for dir in "${installs[@]}"; do
    name=$(basename "$dir")
    log "deploying ${target:0:7} to $name"
    if ! deploy "$dir" "$target" "$backup_to"; then
      # Remembered, so the same commit is not tried again every few minutes.
      echo "$target" >"$FAILED_FILE"
      notify "❌ Викатка ${target:0:7} зупинилась на $name: $REASON.${deployed:+ Вже оновлено:$deployed.} Журнал: journalctl -u powerbot-deploy"
      return 1
    fi
    deployed="$deployed $name"
  done
  rm -f "$FAILED_FILE"
  prune_backups
  subject=$(git -C "${installs[0]}" log -1 --format=%b "$target" | head -1)
  [ -n "$subject" ] || subject=$(git -C "${installs[0]}" log -1 --format=%s "$target")
  log "deployed ${target:0:7} to$deployed"
  notify "🚀 Викачено ${target:0:7}: $subject
Оновлено:$deployed"
}

# One line, read whole before it runs: the deploy replaces this very file.
main "$@"; exit
