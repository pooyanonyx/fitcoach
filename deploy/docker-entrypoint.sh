#!/bin/sh
# A bind-mounted ./storage belongs to the host user (often root); the bot must be able to write to it.
set -e
if [ "$(id -u)" = "0" ]; then
    mkdir -p /app/storage
    if ! setpriv --reuid=bot --regid=bot --init-groups sh -c 'test -z "$(find /app/storage ! -writable -print -quit)"'; then
        chown -R bot:bot /app/storage
    fi
    export HOME=/home/bot USER=bot   # setpriv keeps /root, which asyncpg then fails to read
    exec setpriv --reuid=bot --regid=bot --init-groups "$@"
fi
exec "$@"
