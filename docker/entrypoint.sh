#!/bin/sh
# Marquee's container entrypoint.
#
# Runs Marquee as PUID:PGID (1000:1000 unless set) and makes sure that user can
# write to /config, so it works on any NAS without matching user IDs by hand:
# Unraid uses 99:100, Synology gives each user its own number, TrueNAS uses 568.
#
# Started with a fixed user instead (compose `user: "1000:1000"`, as older
# Marquee stacks do), it can't switch users, so it only checks /config and
# starts Marquee unchanged.
set -eu

CONFIG_DIR="${CONFIG_DIR:-/config}"

say() { echo "marquee: $*"; }
fail() { echo "marquee: $*" >&2; }

if [ "$(id -u)" != "0" ]; then
  if [ ! -w "$CONFIG_DIR" ]; then
    fail "$CONFIG_DIR isn't writable by user $(id -u):$(id -g), so Marquee can't keep its database there."
    fail "Fix: give that folder to this user on the host (chown -R $(id -u):$(id -g) <the folder>),"
    fail "or remove the container's 'user:' setting and set PUID and PGID instead."
    exit 1
  fi
  exec "$@"
fi

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
case "$PUID" in ''|*[!0-9]*) fail "PUID must be a number (it is '$PUID')."; exit 1 ;; esac
case "$PGID" in ''|*[!0-9]*) fail "PGID must be a number (it is '$PGID')."; exit 1 ;; esac

mkdir -p "$CONFIG_DIR"

if [ "$PUID" = "0" ]; then
  say "running as root, because PUID is 0."
  exec "$@"
fi

# Marquee's own data folder goes to that user when anything in it isn't theirs
# yet: a new folder Docker just made as root, or data copied from another server.
if [ -n "$(find "$CONFIG_DIR" \( ! -user "$PUID" -o ! -group "$PGID" \) -print 2>/dev/null | head -n 1)" ]; then
  say "giving $CONFIG_DIR to $PUID:$PGID."
  chown -R "$PUID:$PGID" "$CONFIG_DIR" 2>/dev/null \
    || say "couldn't change who owns $CONFIG_DIR (a network share?). Checking that Marquee can write to it anyway."
fi

if ! setpriv --reuid="$PUID" --regid="$PGID" --clear-groups -- \
     sh -c 'f="$1/.marquee-write-test"; : > "$f" && rm -f "$f"' sh "$CONFIG_DIR" 2>/dev/null; then
  fail "user $PUID:$PGID can't write to $CONFIG_DIR, so Marquee can't keep its database there."
  fail "Fix: set PUID and PGID to the numbers of the folder's owner on the host (ls -ln shows them),"
  fail "or give the folder to $PUID:$PGID."
  exit 1
fi

exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups -- "$@"
