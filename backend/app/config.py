"""Configuration for the WatchMuse backend server."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Gemini API
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_tts_model: str = "gemini-3.8-flash-lite-tts"
    gemini_tts_voice: str = "Kore"
    gemini_tts_style: str = "warm, concise, friendly personal assistant"
    enable_cloud_tts: bool = True

    # Identity
    muse_name: str = "Muse"
    user_name: str = "Friend"

    # Server
    host: str = "0.0.0.0"
    port: int = 8765
    api_token: str = ""

    # Paths
    data_dir: Path = BACKEND_ROOT / "data"
    workspace_dir: Path = BACKEND_ROOT / "workspace"

    # Browser
    browser_headless: bool = True

    # Google Workspace
    google_credentials_path: str = "credentials.json"
    google_token_path: str = "token.json"

    # Mac native connectors
    enable_mac_native: bool = True

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        (self.workspace_dir / "custom_tools").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "screenshots").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "audio").mkdir(parents=True, exist_ok=True)

    @property
    def memory_file(self) -> Path:
        return self.data_dir / "MEMORY.md"

    @property
    def goals_file(self) -> Path:
        return self.data_dir / "GOALS.md"

    @property
    def permissions_file(self) -> Path:
        return self.data_dir / "permissions.json"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "muse.db"


settings = Settings()
