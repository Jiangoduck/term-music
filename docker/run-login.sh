#!/usr/bin/env bash
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"
IMAGE="${IMAGE:-tmplayer:latest}"
DOCKER="${DOCKER:-docker}"
HOST_UID="${HOST_UID:-${UID:-$(id -u)}}"
HOST_GID="${HOST_GID:-${GID:-$(id -g)}}"

if ! $DOCKER info >/dev/null 2>&1; then
    echo "Docker 守护进程没启动：sudo systemctl start docker" >&2
    echo "或使用：DOCKER=\"sudo docker\" $0" >&2
    exit 1
fi

if ! $DOCKER image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "== 构建镜像 $IMAGE =="
    $DOCKER build -f "$HERE/Dockerfile" -t "$IMAGE" "$ROOT"
fi

if [ "$#" -eq 0 ]; then
    echo "用法: $0 login netease [--no-send|--password|--qr]"
    echo "      $0 cookie netease"
    echo "      $0 login qq"
    echo "      $0 cookie qq"
    exit 1
fi

mkdir -p "$HOME/.config/tmplayer"

exec $DOCKER run --rm -it \
    --name tmplayer-login \
    --user "$HOST_UID:$HOST_GID" \
    -e HOME=/tmp/home \
    -e LANG=C.UTF-8 \
    -e TERM="${TERM:-xterm-256color}" \
    -v "$HOME/.config/tmplayer:/tmp/home/.config/tmplayer" \
    "$IMAGE" python3 /app/tmplayer.py "$@"
