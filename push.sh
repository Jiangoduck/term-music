#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

branch="$(git rev-parse --abbrev-ref HEAD)"
if [[ "$branch" == "HEAD" ]]; then
  echo "当前不在任何分支上，先切回 master" >&2
  exit 1
fi

msg="${1:-}"
if [[ -z "$msg" ]]; then
  msg="chore: update $(date '+%Y-%m-%d %H:%M')"
fi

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
  git commit -m "$msg"
fi

git push origin "$branch"
echo "已推送 $branch: $(git log --oneline -1)"
