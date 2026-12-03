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

    # Azure Blob Storage holding agent submissions (JSON blobs). Use EITHER the connection string,
    # OR account_url + credential (account key or SAS token).
    azure_storage_connection_string: str = ""
    azure_storage_account_url: str = ""  # e.g. https://<account>.blob.core.windows.net
    azure_storage_credential: str = ""
    submissions_container: str = ""
    submissions_prefix: str = ""  # optional virtual folder inside the container

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
