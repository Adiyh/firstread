from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_VALUES = {
    "secret_key": "local-development-only",
    "demo_password": "firstread-local",
    "policy_api_key": "local-policy-key",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"
    database_url: str = "sqlite:///./firstread.db"
    secret_key: str = DEV_VALUES["secret_key"]
    demo_password: str = DEV_VALUES["demo_password"]
    policy_api_url: str = "http://127.0.0.1:8100/policy-api"
    policy_api_key: str = DEV_VALUES["policy_api_key"]
    openrouter_api_key: str = ""
    openrouter_model: str = "google/gemini-3.8-flash"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @model_validator(mode="after")
    def check(self):
        # Hosts hand out postgres:// URLs; SQLAlchemy needs the driver named.
        for prefix in ("postgres://", "postgresql://"):
            if self.database_url.startswith(prefix):
                self.database_url = "postgresql+psycopg://" + self.database_url[len(prefix):]
        if self.is_production:
            unsafe = [k for k, v in DEV_VALUES.items() if getattr(self, k) in ("", v)]
            if unsafe:
                raise ValueError(f"Set real values in production for: {', '.join(unsafe)}")
        return self


settings = Settings()
