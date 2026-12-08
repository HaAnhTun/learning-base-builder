"""Load configuration: skill config.yaml -> work-dir config.yaml -> work-dir config.local.yaml -> environment.

Two roots: SKILL_DIR holds the code and the default config.yaml; the work root (the current directory unless given)
holds data/ and config.local.yaml with the Udemy token, so the token never lands in the skill folder."""
import os
from pathlib import Path

import yaml

SKILL_DIR = Path(__file__).resolve().parent.parent
TOKEN_ENV = "UDEMY_ACCESS_TOKEN"
LOCAL_FILE = "config.local.yaml"


def _merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def _read_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_config(root: Path | None = None) -> dict:
    root = Path(root) if root else Path.cwd()
    cfg = _read_yaml(SKILL_DIR / "config.yaml")
    for override in (root / "config.yaml", root / LOCAL_FILE):
        cfg = _merge(cfg, _read_yaml(override))
    cfg.setdefault("udemy", {})
    if os.environ.get(TOKEN_ENV):
        cfg["udemy"]["access_token"] = os.environ[TOKEN_ENV]
    cfg["root"] = root
    return cfg


def path_of(cfg: dict, key: str) -> Path:
    return cfg["root"] / cfg["paths"][key]


def save_token(token: str, root: Path | None = None) -> Path:
    """Write access_token into the work root's config.local.yaml, keeping every other key."""
    path = (Path(root) if root else Path.cwd()) / LOCAL_FILE
    data = _read_yaml(path)
    data.setdefault("udemy", {})["access_token"] = token
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path
