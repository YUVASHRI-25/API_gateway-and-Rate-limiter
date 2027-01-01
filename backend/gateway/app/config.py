from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    INSTANCE_ID: str = "gateway-1"
    DATABASE_URL: str = "postgresql://gateway_user:gateway_pass@localhost:5432/api_gateway"
    REDIS_URL: str = "redis://localhost:6379/0"

    JWT_SECRET: str = "dev-secret-change-in-production"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60

    RATE_LIMIT_FAIL_MODE: str = "fail-open"  # fail-open | fail-closed
    CONFIG_CACHE_TTL_SECONDS: int = 30

    ABUSE_VIOLATION_THRESHOLD: int = 5
    ABUSE_VIOLATION_WINDOW_SECONDS: int = 60
    ABUSE_BLOCK_DURATION_SECONDS: int = 300


settings = Settings()
