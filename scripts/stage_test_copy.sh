#!/usr/bin/env bash
# Stage the signed-in test copy of the development site (D270) for the Static Web App
# chd-ds-web-aa-tracker-test (https://aa-tracker-test.datascience.unocha.org/), and check it.
#
#   bash scripts/stage_test_copy.sh <staged site> <plain dev pages> <out>
#   bash scripts/stage_test_copy.sh _pages-site _plain-dev _test-site        (publish.yml, test-copy)
#   bash scripts/stage_test_copy.sh --check-anonymous <out> <address>...   (after the deploy)
#
# The copy is a published site as publish.sh and assemble_site.py staged it (the open pages at
# the top, dev/ with its scripts, geometry and media), with two differences: every dev page is
# its plain page in place of its staticrypt page, and admin/ is left out. Entra ID sign-in guards
# every address in place of the password (swa_test/staticwebapp.config.json). The plain pages are
# unpublished pages and carry the assistant panel's key (page_assistant.py), so this folder must
# never reach GitHub Pages or an Actions artifact (anyone can download a public repo's artifacts):
# publish.yml makes it on the runner of its test-copy job, from the Pages package, and deploys it
# from there.
#
# --check-anonymous fetches, with no sign-in, a page, a script, a geometry file, a photo and a
# missing address of the staged copy at each address given, and fails if any of them is served.
set -euo pipefail
fatal() { echo "FATAL: $*" >&2; exit 1; }

if [ "${1:-}" = --check-anonymous ]; then
  OUT=${2:?usage: stage_test_copy.sh --check-anonymous <out> <address>...}
  shift 2
  [ "$#" -gt 0 ] || fatal "no address to check"
  # one file of each kind, taken from the staged copy so that each one exists
  pick() { (cd "$OUT" && find "$@" -type f 2>/dev/null | sort | head -1 | sed 's#^\./#/#'); }
  paths=(/dev/index.html "$(pick ./dev -maxdepth 1 -name '*.js')" "$(pick ./dev -maxdepth 1 -name '*.json')"
         "$(pick ./dev/media -name '*.jpg')" /index.html "$(pick . -maxdepth 1 -name '*.json')"
         /no-such-page.html /api/GetRoles)
  bad=0
  for site in "$@"; do
    site=${site%/}
    # wait until the new rules are live: the no-access page is open, everything else is not
    for i in $(seq 1 18); do
      [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$site/denied.html")" = 200 ] && break
      [ "$i" = 18 ] && { echo "::error::$site/denied.html is not served: the deploy is not live"; exit 1; }
      sleep 10
    done
    for path in "${paths[@]}"; do
      [ -n "$path" ] || continue
      out=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' --max-time 20 "$site$path")
      code=${out%% *}; where=${out#* }
      case "$code" in
        302) case "$where" in *"/.auth/login/aad"*) echo "refused ✓ $site$path (302 to sign-in)" ;;
               *) echo "::error::$site$path: 302 to $where, not to sign-in"; bad=1 ;; esac ;;
        401|403|404|405) echo "refused ✓ $site$path ($code)" ;;
        *) echo "::error::$site$path answered $code without sign-in"; bad=1 ;;
      esac
    done
  done
  [ "$bad" = 0 ] || fatal "something opens without signing in"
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

echo "test copy staged: $n plain dev pages, $(find "$OUT" -maxdepth 1 -type f | wc -l | tr -d ' ') top-level files, $(find "$OUT/dev/media" -type f 2>/dev/null | wc -l | tr -d ' ') media files; $(du -sh "$OUT" | cut -f1) in $OUT/"
