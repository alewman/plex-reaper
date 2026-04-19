"""Load configuration from YAML + environment variables.

Precedence (highest wins):
  1. Environment variables (``PLEX_URL`` etc.) or values from a ``.env`` file
  2. YAML config file passed on the command line
  3. Built-in defaults
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Union

try:
    import yaml

    _YAML_AVAILABLE = True
except ImportError:  # pragma: no cover
    _YAML_AVAILABLE = False

try:
    from dotenv import load_dotenv

    _DOTENV_AVAILABLE = True
except ImportError:  # pragma: no cover
    _DOTENV_AVAILABLE = False


def load_config(
    config_path: Optional[Union[str, Path]] = None,
    env_path: Optional[Union[str, Path]] = None,
) -> dict:
    config: dict = {}

    if _DOTENV_AVAILABLE:
        env_file = Path(env_path) if env_path else Path.cwd() / ".env"
        if env_file.exists():
            load_dotenv(env_file)
            print(f"Loaded environment from: {env_file}")

    if config_path:
        if not _YAML_AVAILABLE:
            raise RuntimeError(
                "PyYAML is required for --config. Install with: pip install 'plex-reaper[config]'"
            )
        with open(config_path) as f:
            config = yaml.safe_load(f) or {}

    # Overlay env vars.
    if os.environ.get("PLEX_URL"):
        config["PLEX_URL"] = os.environ["PLEX_URL"]
        config["PLEX_TOKEN"] = os.environ.get("PLEX_TOKEN", "")

    if os.environ.get("RADARR_URL"):
        config.setdefault("radarr", {})
        config["radarr"]["url"] = os.environ["RADARR_URL"]
        config["radarr"]["api_key"] = os.environ.get("RADARR_API_KEY", "")

    if os.environ.get("SONARR_URL"):
        config.setdefault("sonarr", {})
        config["sonarr"]["url"] = os.environ["SONARR_URL"]
        config["sonarr"]["api_key"] = os.environ.get("SONARR_API_KEY", "")

    return config
