from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')
    environment: str = 'development'
    database_url: str = 'sqlite:///./field_service.db'
    jwt_secret: str = 'development-only-change-this-secret-before-deploying-123456'
    jwt_issuer: str = 'field-service-operations'
    access_token_minutes: int = 20
    argon2_time_cost: int = 3
    cors_origins: str = 'http://localhost:8080,http://127.0.0.1:8080'
    demo_admin_email: str = ''
    demo_admin_password: str = ''

    def validate_production(self) -> None:
        if len(self.jwt_secret) < 40 or self.jwt_secret.startswith('development-only'):
            raise ValueError('JWT_SECRET must be a unique random secret of at least 40 characters.')


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.environment.lower() == 'production':
        settings.validate_production()
    return settings
