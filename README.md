# SAM Agent Hub API

FastAPI backend. Stores content deployed from the agents repo (`sam-anthropic`) and serves it to the UI.

## Run locally
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # set the two tokens
uvicorn app.main:app --reload
```
Docs: http://localhost:8000/docs

## Test
```
pytest
```

## Branches / environments
`dev` -> DEV, `uat` -> UAT, `prod` -> PROD (same in the agents and UI repos).

## Content contract (used by the agents pipeline)
`PUT|DELETE /{kind}/{name}` (deployer token, multipart field `file`), `GET /{kind}`, `GET /{kind}/{name}`,
`GET /{kind}/{name}/files/{path}`. `kind` = agents | prompts | skills | skills-test.

## Not yet built
Run engine (`POST /agents/{name}/run`, `/runs`), Entra ID SSO, blob storage, CI/CD pipeline.
