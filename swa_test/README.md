# Signed-in test copy of the development site (D270)

https://aa-tracker-test.datascience.unocha.org/ serves the development site with Entra ID
sign-in in place of the password. When a publish on `main` succeeds, the workflow
`.github/workflows/test-copy.yml` takes that run's Pages package, unlocks its dev pages with
`SITE_PASSWORD`, stages the copy with `scripts/stage_test_copy.sh` (no `admin/`), deploys it, and then
checks that nothing opens without signing in (`stage_test_copy.sh --check-anonymous`). If something
does, it puts a locked placeholder on the app and fails. To redeploy, run "Publish site" again.

**After a lock**: the app redirects every address to www.unocha.org, and its `/locked.html` names the
run that locked it. Later runs refuse to deploy until the cause is fixed and the repository variable
`TEST_COPY_UNLOCK` is set to that run's number (Settings → Secrets and variables → Actions →
Variables); then run "Publish site" again. Only a commit on `main`'s history is ever deployed. Not
on the copy: the admin site and its data entry. The assistant panel works on the copy since
2026-12-23 (see the table below).

| File | What it does |
|---|---|
| `staticwebapp.config.json` | Entra ID sign-in on every address: only the `admin` and `member` roles may open a page; `/` opens `dev/`; GitHub sign-in is switched off; pages are not indexed or stored by the browser. `api/test/config.test.js` stops the build if a rule above the last one could open files. |
| `denied.html` | The page shown to a signed-in account with no role, and after sign-out. Staging writes the deploy's mark into it (`<!--deploy-id-->`), which the check waits for. |
| `api/GetRoles/` | The roles function (`auth.rolesSource`): reads the group IDs in the sign-in token and gives `admin` or `member`. Copied from the CDA submission app; a setting may hold several group IDs, separated by commas. Tests: `node --test swa_test/api/test/*.test.js` (run in every build). |

## Azure and Entra ID

| Where | What |
|---|---|
| Static Web App | `chd-ds-web-aa-tracker-test` (resource group `IMB-CHD-DataScience-EastUS2`, Standard plan, previews off). |
| App settings | `ENTRA_CLIENT_ID`, `ENTRA_CLIENT_SECRET` (a client secret of the registration, ends 2027-06-16), `ENTRA_ADMIN_GROUP_ID`, `ENTRA_MEMBER_GROUP_ID`. |
| Entra registration | `OCHA-OCHADS-AATRACKER-TEST` (made by OICT; owners: the team's `adm.` accounts). Assignment required; the token carries only the groups assigned to the app. |
| Groups | `OCHA-OCHADS-AATRACKER-TEST-ADMINS-ASGM` → `admin`, `OCHA-OCHADS-AATRACKER-TEST-MEMBERS-ASGM` → `member`; owners add people with their `adm.` accounts. Since 2026-12-21 (D276) seven team groups also give `member`: for CHD, `OCHA-HSD-CHD` and `OCHA-HSD-CHD-DS`; for CERF, `OCHA-FOD-PFB-CERF`, `OCHA-FOD-PFB-CERF-PU` and `OCHA-FOD-PFB-CERF-FAU`; for CIS, `OCHA-FOD-CIS` and `OCHA-FPD-CIS`. Both roles see the whole copy today. |
| Deploy key | Secret `AZURE_STATIC_WEB_APPS_API_TOKEN_AA_TRACKER_TEST` of the GitHub environment `aa-tracker-test` (main only). The app's deploy policy is *Deployment token*. |
| Assistant panel | The assistant's app `chd-ds-kb-chat` lets only the sites in its app setting `KB_CHAT_AA_EMBED_ORIGINS` frame the panel and hand it the key. Since 2026-12-23 the setting lists `https://ocha-dap.github.io,https://aa-tracker-test.datascience.unocha.org`; before, the app's default (GitHub Pages only) left an empty panel on the copy. A new address for the copy needs adding there too. Changing the setting restarts the app; on 2026-12-23 it kept answering throughout. |
| Proxy | Not needed: the dev pages make no proxy calls, so `chd-ds-aa-extract`'s `ALLOWED_ORIGINS` does not list the copy's address (listed 2026-12-16, removed 2026-12-21). |

**Adding a team.** Assign its Entra group to the enterprise app `OCHA-OCHADS-AATRACKER-TEST` (Users
and groups, default access), then add the group's ID to `ENTRA_MEMBER_GROUP_ID`, separated by a
comma. The group must hold its people directly. Entra counts only direct members of a group assigned
to the app, both for who may sign in and for the groups in the sign-in token, so a group of groups
(such as `OCHA-All-Staff-Global`, 2,226 people in 130 nested office groups) lets almost nobody in.

The plain pages are unpublished pages and carry the assistant panel's key. Keep every address
behind a role, and never upload the plain pages or the staged folder as an artifact.
