#!/bin/sh
set -e
mkdir -p "$HOME/.config" "$HOME/.cache" "$HOME/.run"
chmod 700 "$HOME/.run" 2>/dev/null || true
exec "$@"
