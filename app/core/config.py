from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"  # dev | uat | prod
    app_version: str = "0.1.0"
    # URL prefix for all API routes; the Angular app calls '/api'.
    api_prefix: str = "/api"
    # Comma-separated list of allowed UI origins (CORS).
    cors_origins: str = "http://localhost:4200"
    # Where uploaded content (agents, skills, prompts, skills-test) is stored.
    content_dir: str = "./data/content"
    # Static service token used by the deploy pipeline (role: deployer).
    deployer_token: str = ""
    # Static token for users until Entra ID SSO is wired in (role: user).
    user_token: str = ""

    # --- Commit UI skill edits to git (turn on for the DEV API only) ---------------------
    # When true, saving a skill also commits it to GIT_BRANCH with a "[skip ci]" message and
    # pushes, so the pipeline is not triggered. Never enable on UAT or PROD.
    git_commit_enabled: bool = False
    # Working copy of the content repo; defaults to CONTENT_DIR (which must then be the repo root).
    git_repo_dir: str = ""
    git_branch: str = "dev"
    git_remote: str = "origin"
    # HTTPS URL of the content repo. If the working copy does not exist it is cloned from here,
    # and if it exists with a different origin URL, origin is updated to this. Changing host
    # (GitHub -> Azure DevOps) is just a new URL and token. Leave empty to use an existing clone as is.
    git_remote_url: str = ""
    # Access token for the repo (GitHub fine-grained PAT, or Azure DevOps PAT with Code: Read & write).
    # Keep it in a secret store / environment variable, never in the URL or in git.
    git_token: str = ""
    # "basic" = username + token (GitHub and Azure DevOps PATs); "bearer" = OAuth / Entra ID tokens.
    git_auth_style: str = "basic"
    # Username sent with the token for "basic" auth. Any non-empty value works for PATs.
    git_username: str = "git"
    git_author_name: str = "SAM Agent Hub"
    git_author_email: str = "sam-agent-hub@localhost"
    # False = commit locally only (useful for a dry run before enabling the push).
    git_push: bool = True
    # Azure Blob Storage holding agent submissions (JSON blobs). Use EITHER the connection string,
    # OR account_url + credential (account key or SAS token).
    azure_storage_connection_string: str = ""
    azure_storage_account_url: str = ""  # e.g. https://<account>.blob.core.windows.net
    azure_storage_credential: str = ""
    submissions_container: str = ""
    submissions_prefix: str = ""  # optional virtual folder inside the container

    # --- LLM provider (skills and agents are provider-neutral; only the adapter differs) -------
    # Which adapter runs agents: "anthropic" today. See app/services/providers/factory.py.
    llm_provider: str = "anthropic"
    # Where the adapter remembers what it pushed (skill IDs, content hashes, agent IDs). Keep it on a
    # persistent volume, outside the content repo.
    provider_state_file: str = "./data/provider_state.json"
    # Anthropic. Leave the key empty to use the SDK's default credential lookup (env var / ant login).
    anthropic_api_key: str = ""
    # Managed Agents environment (create once in the Console); sessions run inside it.
    anthropic_environment_id: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
