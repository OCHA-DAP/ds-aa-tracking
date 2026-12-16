// Guards the sign-in rules of the test copy (swa_test/staticwebapp.config.json). Static Web Apps
// stops at the first route that matches, and a route without allowedRoles is open to anyone: a rule
// added above the last one could open files with no error. Run: node --test swa_test/api/test/*.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const cfg = require(path.join(__dirname, "..", "..", "staticwebapp.config.json"));

// the only routes allowed above the last one, and what each must be
const OPEN = {
  "/.auth/login/github": (r) => r.statusCode === 404,
  "/.auth/login/twitter": (r) => r.statusCode === 404,
  "/denied.html": (r) => !r.rewrite && !r.redirect,
  "/": (r) => r.redirect === "/dev/" && r.statusCode === 302,
};

test("the last route guards everything: admin and member only, not stored", () => {
  const last = cfg.routes[cfg.routes.length - 1];
  assert.equal(last.route, "/*");
  assert.deepEqual([...last.allowedRoles].sort(), ["admin", "member"]);
  assert.equal(last.headers["Cache-Control"], "no-store");
  assert.ok(!last.rewrite && !last.redirect && !last.methods);
});

test("every route above it is one of the known open routes", () => {
  for (const r of cfg.routes.slice(0, -1)) {
    assert.ok(Object.hasOwn(OPEN, r.route), `route ${r.route} is not in the list of open routes`);
    assert.ok(OPEN[r.route](r), `route ${r.route} is not as expected`);
    assert.ok(!r.allowedRoles && !r.methods, `route ${r.route} must not set roles or methods`);
  }
});

test("no fallback page, sign-in on 401, the no-access page on 403", () => {
  assert.equal(cfg.navigationFallback, undefined);
  assert.match(cfg.responseOverrides["401"].redirect, /^\/\.auth\/login\/aad\?/);
  assert.equal(cfg.responseOverrides["403"].rewrite, "/denied.html");
  assert.deepEqual(Object.keys(cfg.responseOverrides).sort(), ["401", "403"]);
});

test("Entra ID through the roles function, settings by name only", () => {
  assert.equal(cfg.auth.rolesSource, "/api/GetRoles");
  assert.deepEqual(Object.keys(cfg.auth.identityProviders), ["azureActiveDirectory"]);
  const reg = cfg.auth.identityProviders.azureActiveDirectory.registration;
  assert.equal(reg.clientIdSettingName, "ENTRA_CLIENT_ID");
  assert.equal(reg.clientSecretSettingName, "ENTRA_CLIENT_SECRET");
  assert.match(reg.openIdIssuer, /^https:\/\/login\.microsoftonline\.com\/0f9e35db-544f-4f60-bdcc-5ea416e6dc70\/v2\.0$/);
});
