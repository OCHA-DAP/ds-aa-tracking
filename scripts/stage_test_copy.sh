#!/usr/bin/env bash
# Stage the signed-in test copy of the development site (D270) for the Static Web App
# chd-ds-web-aa-tracker-test (https://aa-tracker-test.datascience.unocha.org/).
#
#   bash scripts/stage_test_copy.sh <dev stage> <plain dev pages> <out>
#   bash scripts/stage_test_copy.sh _dev-build site_build/dev _test-site      (publish.yml)
#
# The copy is main's build as publish.sh staged it (the open pages at the top, dev/ with its
# scripts, geometry and media), with two differences: every dev page is the build's plain page
# in place of its staticrypt page, and admin/ is left out. Entra ID sign-in guards every address
# in place of the password (swa_test/staticwebapp.config.json). The plain pages carry the proxy's
# site token, so this folder must never reach GitHub Pages or an Actions artifact (anyone can
# download the artifacts of a public repo): publish.yml deploys it from the build job itself,
# on main only, and never uploads it.
set -euo pipefail
fatal() { echo "FATAL: $*" >&2; exit 1; }

DEV_STAGE=${1:?usage: stage_test_copy.sh <dev stage> <plain dev pages> <out>}
PLAIN=${2:?usage: stage_test_copy.sh <dev stage> <plain dev pages> <out>}
OUT=${3:?usage: stage_test_copy.sh <dev stage> <plain dev pages> <out>}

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
