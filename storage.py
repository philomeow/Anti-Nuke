import json
import os
import copy
import asyncio

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
DATA_PATH = os.path.join(DATA_DIR, "guilds.json")

os.makedirs(DATA_DIR, exist_ok=True)

DEFAULT_CONFIG = {
    "log_channel_id": None,
    "whitelist_user_ids": [],
    "whitelist_role_ids": [],
    "new_bot_grace_days": 0,
    "thresholds": {},
    "spam": {
        "same_content_channels": 0,
        "window_seconds": 0,
        "duplicate_message_threshold": 0,
    },
    "scam_keywords": [],
}

_lock = asyncio.Lock()
_cache: dict[str, dict] = {}


def _load_from_disk():
    global _cache
    if os.path.exists(DATA_PATH):
        with open(DATA_PATH, "r", encoding="utf-8") as f:
            _cache = json.load(f)
    else:
        _cache = {}


def _save_to_disk():
    with open(DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(_cache, f, ensure_ascii=False, indent=2)


_load_from_disk()


def get_config(guild_id: int) -> dict:
    key = str(guild_id)
    if key not in _cache:
        _cache[key] = copy.deepcopy(DEFAULT_CONFIG)
    return _cache[key]


async def save_config(guild_id: int, config: dict):
    key = str(guild_id)
    async with _lock:
        _cache[key] = config
        _save_to_disk()


async def ensure_guild(guild_id: int):
    key = str(guild_id)
    if key not in _cache:
        async with _lock:
            _cache[key] = copy.deepcopy(DEFAULT_CONFIG)
            _save_to_disk()


async def reset_config(guild_id: int):
    key = str(guild_id)
    async with _lock:
        _cache[key] = copy.deepcopy(DEFAULT_CONFIG)
        _save_to_disk()

