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
on the copy: the admin site and its data entry, and the assistant panel (its app lets only the
site's own address frame it).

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
| Groups | `OCHA-OCHADS-AATRACKER-TEST-ADMINS-ASGM` → `admin`, `OCHA-OCHADS-AATRACKER-TEST-MEMBERS-ASGM` → `member`. Owners add people with their `adm.` accounts. Both roles see the whole copy today. |
| Deploy key | Secret `AZURE_STATIC_WEB_APPS_API_TOKEN_AA_TRACKER_TEST` of the GitHub environment `aa-tracker-test` (main only). The app's deploy policy is *Deployment token*. |
| Proxy | `chd-ds-aa-extract`'s `ALLOWED_ORIGINS` includes the copy's address; the dev pages make no proxy calls today. |

The plain pages are unpublished pages and carry the assistant panel's key. Keep every address
behind a role, and never upload the plain pages or the staged folder as an artifact.
