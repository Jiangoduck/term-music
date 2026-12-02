FROM debian:sid-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    QT_QPA_PLATFORM=xcb \
    LANG=C.UTF-8

RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-pyqt6 python3-requests python3-cryptography \
        mpv cava qrencode \
        ca-certificates tzdata \
        fonts-wqy-microhei fonts-dejavu-core \
        libgl1 libglx-mesa0 libegl1 libglib2.0-0t64 libdbus-1-3 \
        libxcb-cursor0 libxkbcommon-x11-0 \
        libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 libxcb-xinerama0 \
        libxcb-randr0 libxcb-render-util0 libxcb-image0 libxcb-xfixes0 \
        libxcb-sync1 libxcb-xkb1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY . /app
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["python3", "/app/gui.py"]
