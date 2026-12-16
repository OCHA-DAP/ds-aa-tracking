# Signed-in test copy of the development site (D270)

https://aa-tracker-test.datascience.unocha.org/ serves the development site with Entra ID
sign-in in place of the password. `publish.yml` stages it with `scripts/stage_test_copy.sh` and
deploys it from the build job on every publish on `main`.

| File | What it does |
|---|---|
| `staticwebapp.config.json` | Entra ID sign-in on every address: only the `admin` and `member` roles may open a page; `/` opens `dev/`; GitHub sign-in is switched off; pages are not indexed. |
| `denied.html` | The page shown to a signed-in account with no role, and after sign-out. |
| `api/GetRoles/` | The roles function (`auth.rolesSource`): reads the group IDs in the sign-in token and gives `admin` or `member`. Copied from the CDA submission app; a setting may hold several group IDs, separated by commas. Tests: `node --test swa_test/api/test/*.test.js`. |

## Azure and Entra ID

| Where | What |
|---|---|
| Static Web App | `chd-ds-web-aa-tracker-test` (resource group `IMB-CHD-DataScience-EastUS2`, Standard plan, previews off). |
| App settings | `ENTRA_CLIENT_ID`, `ENTRA_CLIENT_SECRET` (a client secret of the registration, ends 2027-06-16), `ENTRA_ADMIN_GROUP_ID`, `ENTRA_MEMBER_GROUP_ID`. |
| Entra registration | `OCHA-OCHADS-AATRACKER-TEST` (made by OICT; owners: the team's `adm.` accounts). Assignment required; the token carries only the groups assigned to the app. |
| Groups | `OCHA-OCHADS-AATRACKER-TEST-ADMINS-ASGM` → `admin`, `OCHA-OCHADS-AATRACKER-TEST-MEMBERS-ASGM` → `member`. Owners add people with their `adm.` accounts. Both roles see the whole copy today. |
| Deploy key | Secret `AZURE_STATIC_WEB_APPS_API_TOKEN_AA_TRACKER_TEST` of the GitHub environment `aa-tracker-test` (main only). The app's deploy policy is *Deployment token*. |
| Proxy | `chd-ds-aa-extract`'s `ALLOWED_ORIGINS` includes the copy's address. |

The plain pages carry the proxy's site token. Keep every address behind a role, and never
upload the staged folder as an artifact.
