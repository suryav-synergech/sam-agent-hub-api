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

## Not yet built
Run engine (`POST /agents/{name}/run`, `/runs`), Entra ID SSO, blob storage, CI/CD pipeline.
