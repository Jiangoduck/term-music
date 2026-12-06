#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

branch="$(git rev-parse --abbrev-ref HEAD)"
if [[ "$branch" == "HEAD" ]]; then
  echo "当前不在任何分支上，先切回 master" >&2
  exit 1
fi

custom="$*"

git add -A

if git diff --cached --name-only | grep -qE '(^|/)cookies\.json$'; then
  echo "拒绝提交 cookies.json" >&2
  exit 1
fi

if git diff --cached | grep -qE '(MUSIC_U|qqmusic_key|qm_keyst)=[A-Za-z0-9_%.-]{20,}|Q_H_L_[A-Za-z0-9_-]{20,}'; then
  echo "疑似包含登录 cookie/密钥，已中止" >&2
  exit 1
fi

if git diff --cached --quiet; then
  echo "没有新改动，检查是否需要推送…"
else
  files="$(git diff --cached --name-only)"
  echo "本次改动："
  git diff --cached --stat
  echo

  subject="$custom"
  if [[ -z "$subject" ]]; then
    parts=()
    if grep -qx 'gui.py' <<<"$files"; then parts+=("GUI"); fi
    if grep -qx 'tmplayer.py' <<<"$files"; then parts+=("TUI"); fi
    if grep -qE '^(sources|auth|browsers|browser_import)\.py$' <<<"$files"; then parts+=("login/API"); fi
    if grep -qE '^(player|lrc|spectrum)\.py$' <<<"$files"; then parts+=("player/lyrics"); fi
    if grep -qE '^(README\.md|docs/)' <<<"$files"; then parts+=("docs"); fi
    if grep -qE '^(build-windows\.bat|requirements-windows\.txt|TMPlayer\.spec|docker/)' <<<"$files"; then parts+=("build"); fi
    if (( ${#parts[@]} == 0 )); then
      count="$(printf '%s\n' "$files" | sed '/^$/d' | wc -l | tr -d ' ')"
      parts+=("$count files")
    fi
    joined=""
    for part in "${parts[@]}"; do
      joined+="${joined:+ + }$part"
    done
    subject="update: $joined"
  fi

  echo "提交信息：$subject"
  git commit -m "$subject" -m "$(git diff --cached --stat)"
fi

git push origin "$branch"
echo "已推送 $branch: $(git log --oneline -1)"
