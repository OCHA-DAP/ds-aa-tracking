#!/usr/bin/env bash
# Stage the signed-in test copy of the development site (D270) for the Static Web App
# chd-ds-web-aa-tracker-test (https://aa-tracker-test.datascience.unocha.org/), and check it.
#
#   bash scripts/stage_test_copy.sh <staged site> <plain dev pages> <out>
#   DEPLOY_ID=<id> bash scripts/stage_test_copy.sh _pages-site _plain-dev _test-site   (test-copy.yml)
#   DEPLOY_ID=<id> bash scripts/stage_test_copy.sh --check-anonymous <out> <address>...   (after it)
#
# The copy is a published site as publish.sh and assemble_site.py staged it (the open pages at
# the top, dev/ with its scripts, geometry and media), with two differences: every dev page is
# its plain page in place of its staticrypt page, and admin/ is left out. Entra ID sign-in guards
# every address in place of the password (swa_test/staticwebapp.config.json). The plain pages are
# unpublished pages and carry the assistant panel's key (page_assistant.py), so this folder must
# never reach GitHub Pages or an Actions artifact (anyone can download a public repo's artifacts):
# .github/workflows/test-copy.yml makes it on its own runner, from a publish run's Pages package, and
# deploys it from there. The open pages' links into dev/ at GitHub Pages are pointed at the copy's
# /dev/. With DEPLOY_ID set, the no-access page carries it as a mark of this deploy.
#
# --check-anonymous waits (WAIT_TRIES x 10 s, default 6 minutes) until each address given serves this
# deploy (its mark; served=false to $GITHUB_OUTPUT if it never does), then fetches with
# no sign-in the folder dev/, a page, a script, a geometry file, a photo, an open page, a missing
# address and (POST) the roles function. It fails if any of them is served (and then writes
# leak=true to $GITHUB_OUTPUT), and also if the deploy is never served or an answer is unclear.
set -euo pipefail
fatal() { echo "FATAL: $*" >&2; exit 1; }

if [ "${1:-}" = --check-anonymous ]; then
  OUT=${2:?usage: stage_test_copy.sh --check-anonymous <out> <address>...}
  shift 2
  [ "$#" -gt 0 ] || fatal "no address to check"
  [ -d "$OUT/dev" ] || fatal "$OUT is not a staged test copy (no dev/)"
  ID=${DEPLOY_ID:-}
  # one file of each kind, taken from the staged copy so that each one exists (sed reads to the
  # end, so the pipe never breaks early)
  pick() { (cd "$OUT" && { find "$@" -type f 2>/dev/null || true; } | sort | sed -n '1s#^\./#/#p'); }
  paths=(/dev/ /dev/index.html /index.html /no-such-page.html)
  add() {
    local f; f=$(pick "$@")
    if [ -n "$f" ]; then paths+=("$f"); else echo "::warning::no file to check for: find $*"; fi
  }
  add ./dev -maxdepth 1 -name '*.js'
  add ./dev -maxdepth 1 -name '*.json'
  add ./dev/media -name '*.jpg'
  add . -maxdepth 1 -name '*.json'
  bad=0; leak=0
  tmp=$(mktemp)
  probe() {   # <method> <url>: refused = 401/403/404/405 or a 302 to sign-in; any 2xx is a leak
    local out code where
    if [ "$1" = POST ]; then
      out=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' --max-time 20 -X POST \
        -H 'Content-Type: application/json' --data '{}' "$2") || true
    else
      out=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' --max-time 20 "$2") || true
    fi
    code=${out%% *}; where=${out#* }; [ -n "$code" ] || code=000
    case "$code" in
      302) case "$where" in
             *"/.auth/login/aad"*) echo "refused ✓ $1 $2 (302 to sign-in)" ;;
             *) echo "::error::$1 $2: 302 to '$where', not to sign-in"; bad=1 ;;
           esac ;;
      401|403|404|405) echo "refused ✓ $1 $2 ($code)" ;;
      2??) echo "::error::$1 $2 answered $code without sign-in"; leak=1 ;;
      *) echo "::error::$1 $2: no clear answer ($code)"; bad=1 ;;
    esac
  }
  for site in "$@"; do
    site=${site%/}
    # wait until this deploy is served: its no-access page is open and, given DEPLOY_ID, carries it.
    # If it never is, check what the address serves anyway.
    live=0
    for i in $(seq 1 "${WAIT_TRIES:-36}"); do
      code=$(curl -s -o "$tmp" -w '%{http_code}' --max-time 20 "$site/denied.html") || code=000
      if [ "$code" = 200 ] && { [ -z "$ID" ] || grep -q "name=\"deploy-id\" content=\"$ID\"" "$tmp"; }; then
        live=1; break
      fi
      sleep 10
    done
    if [ "$live" != 1 ]; then
      echo "::error::$site does not serve this deploy${ID:+ ($ID)} after $(( ${WAIT_TRIES:-36} * 10 / 60 )) minutes: checking what it serves"
      bad=1; [ -z "${GITHUB_OUTPUT:-}" ] || echo "served=false" >> "$GITHUB_OUTPUT"
    fi
    for path in "${paths[@]}"; do probe GET "$site$path"; done
    probe POST "$site/api/GetRoles"
  done
  rm -f "$tmp"
  if [ "$leak" = 1 ]; then
    [ -z "${GITHUB_OUTPUT:-}" ] || echo "leak=true" >> "$GITHUB_OUTPUT"
    fatal "something opens without signing in"
  fi
  [ "$bad" = 0 ] || fatal "the check did not pass (see the errors above)"
  echo "nothing opens without signing in ✓"
  exit 0
fi

DEV_STAGE=${1:?usage: stage_test_copy.sh <staged site> <plain dev pages> <out>}
PLAIN=${2:?usage: stage_test_copy.sh <staged site> <plain dev pages> <out>}
OUT=${3:?usage: stage_test_copy.sh <staged site> <plain dev pages> <out>}

[[ "$OUT" =~ ^_[A-Za-z0-9-]+$ ]] || fatal "the test copy must be a folder of its own at the repo root, named _<name>; got '$OUT'"
case "$OUT" in _site|"$DEV_STAGE") fatal "the test copy may not be written into '$OUT'" ;; esac
[ -f "$DEV_STAGE/dev/index.html" ] || fatal "$DEV_STAGE is not a staged site (no dev/index.html)"
[ -f "$PLAIN/index.html" ] || fatal "$PLAIN holds no plain dev pages (no index.html)"

rm -rf "./${OUT:?}"
mkdir "$OUT"
# the top-level files (open pages, open layer, geometry) and dev/; never admin/
find "$DEV_STAGE" -maxdepth 1 -type f -exec cp {} "$OUT"/ \;
cp -R "$DEV_STAGE/dev" "$OUT/dev"

# each staticrypt page of dev/ is replaced by the plain page of the same name: the same pages,
# nothing added
n=0
for f in "$OUT"/dev/*.html; do
  b=$(basename "$f")
  [ -f "$PLAIN/$b" ] || fatal "no plain page $PLAIN/$b for dev/$b"
  cp "$PLAIN/$b" "$f"
  n=$((n + 1))
done
[ "$n" -gt 0 ] || fatal "no dev pages staged"
if grep -l "staticrypt-form" "$OUT"/dev/*.html >/dev/null 2>&1; then
  fatal "a dev page is still a staticrypt page"
fi
[ ! -e "$OUT/admin" ] || fatal "admin/ must not be in the test copy"

# the app's sign-in rules and its no-access page
for f in staticwebapp.config.json denied.html; do
  [ ! -e "$OUT/$f" ] || fatal "the build has a file named $f: it would be overwritten"
  cp "swa_test/$f" "$OUT/$f"
done
# the deploy's mark (DEPLOY_ID), which --check-anonymous waits for: the check then never passes on
# the deploy before
if [ -n "${DEPLOY_ID:-}" ]; then
  [[ "$DEPLOY_ID" =~ ^[A-Za-z0-9._-]+$ ]] || fatal "DEPLOY_ID may hold letters, digits, '.', '_' and '-' only"
  sed -i.bak "s#<!--deploy-id-->#<meta name=\"deploy-id\" content=\"$DEPLOY_ID\">#" "$OUT/denied.html"
  rm -f "$OUT/denied.html.bak"
  grep -q "name=\"deploy-id\" content=\"$DEPLOY_ID\"" "$OUT/denied.html" || fatal "the deploy's mark is not in denied.html"
fi
# the open pages link into dev/ at GitHub Pages (assemble_site.py); on the copy they open its own dev/
links=0
for f in "$OUT"/*.html; do
  if grep -q "https://ocha-dap.github.io/ds-aa-tracking/dev/" "$f"; then
    sed -i.bak "s#https://ocha-dap.github.io/ds-aa-tracking/dev/#/dev/#g" "$f"; rm -f "$f.bak"; links=$((links + 1))
  fi
done

echo "test copy staged: $n plain dev pages, dev links of $links open pages pointed at /dev/, $(find "$OUT" -maxdepth 1 -type f | wc -l | tr -d ' ') top-level files, $(find "$OUT/dev/media" -type f 2>/dev/null | wc -l | tr -d ' ') media files; $(du -sh "$OUT" | cut -f1) in $OUT/"
