#!/bin/sh
# End-to-end checks of the Marquee image in real containers. Run on a Docker
# host from the repo root:   sh tools/dev/docker_smoke.sh [image]
# Uses its own names and ports (18199, 18299) and removes what it made.
# Nothing here pulls an image; the fake Jellyfin runs from the Marquee image.
set -u
IMG="${1:-marquee:setup-test}"
HERE="$(pwd)"
# The generic compose file's image name. Section D tags the local build with it, then puts back
# whatever image had that name before (a real release pulled on this machine stays as it was).
GEN="$(sed -n 's/^ *image: *\([^ ]*\).*/\1/p' "$HERE/docker-compose.yml" | head -n1)"
GEN_BEFORE="$(docker image inspect -f '{{.Id}}' "$GEN" 2>/dev/null)"
WORK="${SMOKE_WORK:-$HOME/marquee-smoke}"
PASS=0; FAILS=0
# Console pages open only in the Marquee apps; checks of the console send the desktop app's marker.
APP_UA="MarqueeDesktop/1.0.0 (smoke test)"
ok() { PASS=$((PASS+1)); echo "  ok   $*"; }
bad() { FAILS=$((FAILS+1)); echo "  FAIL $*"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
wait_url() { i=0; while [ $i -lt 60 ]; do curl -fsS "$1" >/dev/null 2>&1 && return 0; i=$((i+1)); sleep 1; done; return 1; }
wait_healthy() { i=0; while [ $i -lt 40 ]; do [ "$(docker inspect -f '{{.State.Health.Status}}' "$1" 2>/dev/null)" = healthy ] && return 0; i=$((i+1)); sleep 3; done; return 1; }
post() { u="$1"; d="$2"; shift 2; curl -sS -X POST -H 'Content-Type: application/json' "$@" -d "$d" "$u"; }
cleanup() {
  docker rm -f -v mq-smoke-a mq-smoke-b mq-smoke-c fakejf-smoke >/dev/null 2>&1
  (cd "$WORK/compose" 2>/dev/null && docker compose -p mq-smoke -f docker-compose.yml -f override.yml down -v >/dev/null 2>&1)
  docker network rm mq-smoke_default >/dev/null 2>&1
  docker volume rm mq-smoke-b >/dev/null 2>&1
  if [ -n "$GEN_BEFORE" ]; then docker tag "$GEN_BEFORE" "$GEN" >/dev/null 2>&1
  else docker image rm "$GEN" >/dev/null 2>&1; fi
  [ -d "$WORK/bind" ] && docker run --rm --network none --entrypoint sh -v "$WORK:/w" "$IMG" -c 'rm -rf /w/bind' >/dev/null 2>&1
  # The compose file keeps its data in ./marquee-data, a bind folder that "down -v" leaves
  # behind: without this, the next run would start on an already set-up server.
  [ -d "$WORK/compose/marquee-data" ] && docker run --rm --network none --entrypoint sh -v "$WORK/compose:/w" "$IMG" \
    -c 'rm -rf /w/marquee-data' >/dev/null 2>&1
  rm -rf "$WORK/j"   # setup answers (a throwaway server's tokens)
  true
}
cleanup
mkdir -p "$WORK"

echo "A. fresh start as PUID 1234: setup page, identity, health, /config owner"
docker run -d --name mq-smoke-a -p 127.0.0.1:18199:8099 -e PUID=1234 -e PGID=1234 "$IMG" >/dev/null
wait_url http://127.0.0.1:18199/api/identity
check "identity says not set up" "curl -fsS http://127.0.0.1:18199/api/identity | grep -q '\"setup_done\":false'"
check "in the app, / goes to /setup" "curl -sS -A '$APP_UA' -o /dev/null -w '%{http_code} %{redirect_url}' http://127.0.0.1:18199/ | grep -q '302 .*/setup'"
check "in the app, the setup page is served" "curl -fsS -A '$APP_UA' http://127.0.0.1:18199/setup | grep -q setup.js && curl -fsS -o /dev/null http://127.0.0.1:18199/static/setup.js"
check "a browser gets the get-the-app page" "curl -sS -D - -o /dev/null http://127.0.0.1:18199/ | grep -qi '^x-marquee-page: get-app' && curl -sS -D - -o /dev/null http://127.0.0.1:18199/setup | grep -qi '^x-marquee-page: get-app'"
check "log says to open the app" "docker logs mq-smoke-a 2>&1 | grep -q \"isn't set up yet. Open the Marquee app\""
check "runs as 1234" "docker exec mq-smoke-a sh -c 'ps -o uid= -p 1 2>/dev/null || stat -c %u /proc/1' | tr -d ' ' | grep -q '^1234$'"
check "/config is 1234:1234" "docker exec mq-smoke-a stat -c %u:%g /config | grep -q '^1234:1234$'"
check "database written" "docker exec mq-smoke-a test -s /config/marquee.db"
check "healthy" "wait_healthy mq-smoke-a"
check "proxied setup refused" "post http://127.0.0.1:18199/api/setup/jellyfin/detect '{}' -H 'X-Forwarded-For: 203.0.113.9' | grep -q '\"proxy\"'"
docker rm -f -v mq-smoke-a >/dev/null

echo "B. like Portainer stack 36: user 1000:1000, variables set, existing config"
docker volume create mq-smoke-b >/dev/null
docker run --rm --network none --entrypoint sh -v mq-smoke-b:/config "$IMG" -c 'chown 1000:1000 /config' >/dev/null
docker run -d --name mq-smoke-b --network none --user 1000:1000 -v mq-smoke-b:/config \
  -e DISCORD_TOKEN=TESTTOKENaaaaaaaaaaaaaaaa.TESTbb.TESTcccccccccccccccccccccccccccc -e GUILD_ID=123456789012345678 \
  -e AUTHORIZED_USER_IDS=234567890123456789 -e JELLYFIN_INTERNAL_URL=http://jellyfin:8096 -e JELLYFIN_API_KEY=k \
  -e STORAGE_PATHS=/media "$IMG" >/dev/null
i=0; until docker exec mq-smoke-b python -c "import urllib.request as u;u.urlopen('http://127.0.0.1:8099/api/healthz',timeout=2)" >/dev/null 2>&1 || [ $i -ge 60 ]; do i=$((i+1)); sleep 1; done
get_b() { docker exec mq-smoke-b python -c "import urllib.request as u,sys;print(u.urlopen(u.Request('http://127.0.0.1:8099'+sys.argv[1],headers={'User-Agent':sys.argv[2]}),timeout=4).read().decode())" "$1" "$APP_UA"; }
check "counts as set up (no setup screen)" "get_b /api/setup | grep -q '\"done\":true'"
check "token from the container, read-only" "get_b /api/discord/config | grep -q '\"token_source\":\"env\"' && get_b /api/discord/config | grep -q '\"editable\":{\"token\":false,\"guild_id\":false'"
check "server ID from GUILD_ID" "get_b /api/discord/config | grep -q '\"guild_id\":\"123456789012345678\"'"
check "admins seeded" "get_b /api/discord/config | grep -q '234567890123456789'"
check "token never shown" "! get_b /api/discord/config | grep -q TESTTOKEN && ! docker logs mq-smoke-b 2>&1 | grep -q TESTTOKEN"
check "console page served in the app (no redirect)" "get_b / | grep -q '/static/app.js'"
check "runs as 1000 (no switch)" "docker exec mq-smoke-b id -u | grep -q '^1000$'"
docker rm -f -v mq-smoke-b >/dev/null; docker volume rm mq-smoke-b >/dev/null

echo "C. a bind folder Docker creates as root is given to PUID 99:100 (Unraid)"
docker run -d --name mq-smoke-c --network none -e PUID=99 -e PGID=100 -v "$WORK/bind:/config" "$IMG" >/dev/null
i=0; until [ -f "$WORK/bind/marquee.db" ] || [ $i -ge 40 ]; do i=$((i+1)); sleep 1; done
check "host folder now 99:100" "stat -c %u:%g '$WORK/bind' | grep -q '^99:100$'"
check "database there" "test -f '$WORK/bind/marquee.db'"
docker rm -f -v mq-smoke-c >/dev/null

echo "D. the generic docker-compose.yml, unedited, with a fake Jellyfin named jellyfin"
docker tag "$IMG" "$GEN"
mkdir -p "$WORK/compose"
cp "$HERE/docker-compose.yml" "$WORK/compose/docker-compose.yml"
# Only what this test machine needs: another name and port (the real Marquee owns both here).
printf 'services:\n  marquee:\n    container_name: mq-smoke-compose\n    ports: !override\n      - "127.0.0.1:18299:8099"\n' > "$WORK/compose/override.yml"
cmp -s "$HERE/docker-compose.yml" "$WORK/compose/docker-compose.yml" && ok "compose file is the repo's, byte for byte" || bad "compose file differs"
(cd "$WORK/compose" && docker compose -p mq-smoke -f docker-compose.yml -f override.yml up -d --pull never >/dev/null 2>&1) \
  && ok "docker compose up" || bad "docker compose up"
docker run -d --name fakejf-smoke --network mq-smoke_default --network-alias jellyfin -e FAKEJF_HOST=0.0.0.0 \
  -v "$HERE/tools/dev:/devtools:ro" --entrypoint python "$IMG" /devtools/fake_jellyfin.py 8096 >/dev/null
wait_url http://127.0.0.1:18299/api/setup
sleep 2
D=http://127.0.0.1:18299
check "detect finds the jellyfin container" "post $D/api/setup/jellyfin/detect '{}' | grep -q '\"url\":\"http://jellyfin:8096\",\"result\":\"found\"'"
check "detect tried host.docker.internal" "post $D/api/setup/jellyfin/detect '{}' | grep -q 'host.docker.internal'"
J="$WORK/j"; mkdir -p "$J"
jget() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); [d := d[k] for k in sys.argv[2:]]; print(d)' "$@"; }
post $D/api/setup/jellyfin '{"url":"http://jellyfin:8096","method":"signin","username":"admin","password":"admin"}' > "$J/jf.json"
check "sign in makes a key" "grep -q '\"ok\":true' '$J/jf.json'"
TOK="$(jget "$J/jf.json" setup_token 2>/dev/null)"
check "the first save claims setup" "[ -n '$TOK' ]"
check "the key never comes back" "! grep -q fake-marquee-key '$J/jf.json' && ! curl -fsS $D/api/setup | grep -q fake-marquee-key"
check "another device is told setup is under way" "post $D/api/setup/password '{\"skip\":true}' | grep -q '\"code\":\"claimed\"'"
post $D/api/setup/password '{"password":"velvet curtain 1927","device_name":"Smoke test"}' -H "X-Setup-Token: $TOK" -c "$J/cookies" > "$J/pw.json"
check "password step (with the claim token) makes an app token" "grep -q '\"token\":\"mqd_' '$J/pw.json'"
DEV="$(jget "$J/pw.json" device token 2>/dev/null)"
check "skip the bot (signed in now)" "post $D/api/setup/discord '{\"skip\":true}' -b '$J/cookies' | grep -q '\"skipped\":true'"
check "finish" "post $D/api/setup/finish '{}' -b '$J/cookies' | grep -q '\"done\":true'"
check "setup closed for good" "curl -sS -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' -d '{\"no_password\":true}' $D/api/setup/finish | grep -qE '401|409' && curl -fsS $D/api/identity | grep -q '\"setup_done\":true,\"password\":true'"
check "server name from Jellyfin" "curl -fsS $D/api/identity | grep -q '\"name\":\"FakeFlix\"'"
check "healthz carries the id" "[ \"\$(curl -fsS $D/api/healthz | python3 -c 'import json,sys;print(json.load(sys.stdin)[\"id\"])')\" = \"\$(curl -fsS $D/api/identity | python3 -c 'import json,sys;print(json.load(sys.stdin)[\"id\"])')\" ]"
check "app token opens the console API" "curl -fsS -H 'Authorization: Bearer $DEV' $D/api/alerts | grep -q '\"cursor\"' && [ \"\$(curl -s -o /dev/null -w '%{http_code}' $D/api/alerts)\" = 401 ]"
check "hand-off code signs a window in" "C=\$(curl -fsS -X POST -H 'Authorization: Bearer $DEV' $D/api/auth/handoff | python3 -c 'import json,sys;print(json.load(sys.stdin)[\"code\"])') && curl -sS -o /dev/null -D - \"$D/api/auth/desktop?code=\$C&next=/live\" | grep -qi 'set-cookie: mq_session'"
check "console now asks for the password" "curl -sS -A '$APP_UA' -o /dev/null -w '%{http_code} %{redirect_url}' $D/ | grep -q '302 .*/login'"
check "compose container healthy" "wait_healthy mq-smoke-compose"

cleanup
echo "passed $PASS, failed $FAILS"
[ "$FAILS" -eq 0 ]
