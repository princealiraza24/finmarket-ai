"""
config.py
---------
Central settings, loaded from backend/.env (never hard-code secrets in code).
SECRET_KEY and DATABASE_URL have NO defaults on purpose: if they are missing
the app refuses to start instead of silently running with an insecure key.
"""
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).parent.resolve()   # the backend/ folder


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(BASE_DIR / ".env"), extra="ignore")

    SECRET_KEY: str                          # signs the JWT login tokens
    DATABASE_URL: str                        # postgresql+asyncpg://user:pass@host:5432/db
    # Browser origins allowed to call the API (comma-separated). For a deployed
    # site add your frontend address, e.g. https://my-app.vercel.app
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    ALERT_CHECKER_ENABLED: bool = True

    @field_validator("DATABASE_URL")
    @classmethod
    def normalise_database_url(cls, v: str) -> str:
        """
        Cloud providers (Neon, Render, Supabase...) give URLs such as
            postgres://user:pass@host/db?sslmode=require&channel_binding=require
        but our async driver (asyncpg) needs the "postgresql+asyncpg://" prefix,
        calls the SSL option `ssl` (not `sslmode`) and rejects `channel_binding`.
        This converts any of those formats automatically.
        """
        v = v.strip()
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                v = "postgresql+asyncpg://" + v[len(prefix):]
        parts = urlsplit(v)
        query = [
            ("ssl" if k == "sslmode" else k, val)
            for k, val in parse_qsl(parts.query)
            if k != "channel_binding"
        ]
        return urlunsplit(parts._replace(query=urlencode(query)))

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @field_validator("SECRET_KEY")
    @classmethod
    def secret_must_be_strong(cls, v: str) -> str:
        if len(v) < 32 or v.startswith("change_me"):
            raise ValueError("SECRET_KEY must be a random string of 32+ characters")
        return v


settings = Settings()
