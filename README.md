# SAM Agent Hub API

FastAPI backend. Stores content deployed from the agents repo (`sam-anthropic`) and serves it to the UI.

## Run locally
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # set the two tokens
uvicorn app.main:app --reload --port 8080
```
Port 8080 and the `/api` prefix match the Angular app's `proxy.conf.json` / `apiBaseUrl`.
Docs: http://localhost:8080/api/docs  |  Probe: http://localhost:8080/health

## Test
```
pytest
```

## Branches / environments
`dev` -> DEV, `uat` -> UAT, `prod` -> PROD (same in the agents and UI repos).

## Content contract (used by the agents pipeline)
All under `/api` (so the pipeline's `API_BASE_URL_<ENV>` should end in `/api`):
`PUT|DELETE /api/{kind}/{name}` (deployer token, multipart field `file`), `GET /api/{kind}`,
`GET /api/{kind}/{name}`, `GET /api/{kind}/{name}/files/{path}`.
`kind` = agents | prompts | skills | skills-test.

## UI contract
`GET /api/agents` -> `Agent[]` and `GET /api/agents/{id}` -> `Agent`
(`id, name, description, status, version, lastSeenAt`), built from the deployed agent YAML.
This overrides the generic list/detail for `agents` only; skills/prompts keep `{kind, items}` / `{kind, name, files}`.

## Committing skill edits to git (optional, DEV only)
With `GIT_COMMIT_ENABLED=true`, saving a skill in the UI also commits that one file to `GIT_BRANCH`
(default `dev`) with a message ending in `[skip ci]` and pushes, so the pipeline is not triggered.
If the commit or push fails, the edit is rolled back and the user sees an error. Off by default.

| Setting | Meaning |
|---|---|
| `GIT_COMMIT_ENABLED` | `true` to turn the feature on. Never on UAT or PROD. |
| `GIT_REMOTE_URL` | HTTPS URL of the content repo. The API clones it into `CONTENT_DIR` if it is not there yet, and points `origin` at it if the URL changed. |
| `GIT_TOKEN` | Access token with write access to the repo. Passed to git through environment variables, scoped to the repo's host; never stored in the URL, git config or logs. |
| `GIT_AUTH_STYLE` | `basic` (default; GitHub and Azure DevOps PATs) or `bearer` (OAuth / Entra ID tokens). |
| `GIT_BRANCH` / `GIT_REMOTE` | Branch to commit to (default `dev`) and remote name (default `origin`). The API never switches branches. |
| `GIT_PUSH` | `false` commits locally only, for a dry run. |
| `GIT_AUTHOR_NAME` / `GIT_AUTHOR_EMAIL` | Commit author. Use a dedicated bot identity. |

`CONTENT_DIR` must be the repo's working copy. Use a persistent volume if the API runs in a container,
otherwise the clone is repeated after every restart (the startup clone is automatic).

### Setup on GitHub (today)
1. Create a fine-grained personal access token (or a bot account) with **Contents: Read and write** on `sam-anthropic` only.
2. Set `GIT_REMOTE_URL=https://github.com/<org>/sam-anthropic.git` and `GIT_TOKEN`.
3. If `dev` has branch protection, allow the bot to bypass it, or the push is rejected.
4. Try `GIT_PUSH=false` first, then enable the push.

### Moving to Azure DevOps later (configuration only)
1. Import the repo into Azure Repos.
2. Set `GIT_REMOTE_URL=https://dev.azure.com/<org>/<project>/_git/sam-anthropic`.
3. Create a PAT with **Code: Read & write** (or use a service account) and set `GIT_TOKEN`. Keep `GIT_AUTH_STYLE=basic`.
4. On the `dev` branch policies, give the bot **Bypass policies when pushing**.
5. Point the pipeline trigger at the Azure Repos repo and check that a `[skip ci]` push does not start a run.

## Not yet built
Run engine (`POST /agents/{name}/run`, `/runs`), Entra ID SSO, blob storage, CI/CD pipeline.
