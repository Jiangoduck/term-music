#!/usr/bin/env bash
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"
IMAGE="${IMAGE:-tmplayer:latest}"
DOCKER="${DOCKER:-docker}"
HOST_UID="${HOST_UID:-${UID:-$(id -u)}}"
HOST_GID="${HOST_GID:-${GID:-$(id -g)}}"
PULSE_DIR="/run/user/$HOST_UID/pulse"
XAUTH="${XAUTHORITY:-$HOME/.Xauthority}"

if ! $DOCKER info >/dev/null 2>&1; then
    echo "Docker 守护进程没启动：sudo systemctl start docker" >&2
    echo "或使用：DOCKER=\"sudo docker\" $0" >&2
    exit 1
fi

if ! $DOCKER image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "== 构建镜像 $IMAGE =="
    $DOCKER build -f "$HERE/Dockerfile" -t "$IMAGE" "$ROOT"
fi

mkdir -p "$HOME/.config/tmplayer"

VOLUMES=(
    -v /tmp/.X11-unix:/tmp/.X11-unix:ro
    -v "$PULSE_DIR:$PULSE_DIR"
    -v "$HOME/.config/tmplayer:/tmp/home/.config/tmplayer"
)
if [ -f "$XAUTH" ]; then
    VOLUMES+=(-v "$XAUTH:/tmp/home/.Xauthority:ro")
else
    echo "警告: 找不到 $XAUTH；如无法显示，先在宿主机执行 xhost +local:"
fi
if [ -S "$PULSE_DIR/native" ]; then
    if [ -f "$HOME/.config/pulse/cookie" ]; then
        VOLUMES+=(-v "$HOME/.config/pulse/cookie:/tmp/home/.config/pulse/cookie:ro")
    fi
else
    echo "警告: 没找到 PulseAudio socket：$PULSE_DIR/native（容器内会没有声音）"
fi

exec $DOCKER run --rm \
    --name tmplayer-gui \
    --user "$HOST_UID:$HOST_GID" \
    --shm-size=256m \
    -e HOME=/tmp/home \
    -e XDG_RUNTIME_DIR=/tmp/home/.run \
    -e LANG=C.UTF-8 \
    -e DISPLAY="${DISPLAY:-:0}" \
    -e XAUTHORITY=/tmp/home/.Xauthority \
    -e PULSE_SERVER="unix:$PULSE_DIR/native" \
    -e PULSE_COOKIE=/tmp/home/.config/pulse/cookie \
    -e QT_QPA_PLATFORM=xcb \
    "${VOLUMES[@]}" \
    "$IMAGE" python3 /app/gui.py
