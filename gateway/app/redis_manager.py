import logging
from pathlib import Path
from typing import Any

import redis.asyncio as aioredis

from app.config import settings

logger = logging.getLogger(__name__)

LUA_DIR = Path(__file__).resolve().parent / "lua"


class RedisManager:
    """Manages async Redis connections and registered Lua scripts."""

    def __init__(self) -> None:
        self.client: aioredis.Redis | None = None
        self.scripts: dict[str, Any] = {}

    async def init_redis(self) -> None:
        self.client = aioredis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=2.0,
            socket_timeout=2.0,
        )
        try:
            await self.client.ping()
            self._register_lua_scripts()
        except Exception as exc:
            logger.warning("Redis unavailable at startup: %s", exc)

    def _register_lua_scripts(self) -> None:
        if self.client is None or not LUA_DIR.exists():
            return
        for lua_file in LUA_DIR.glob("*.lua"):
            source = lua_file.read_text(encoding="utf-8").strip()
            if source:
                self.scripts[lua_file.stem] = self.client.register_script(source)

    def get_script(self, name: str) -> Any | None:
        if name not in self.scripts and self.client is not None:
            lua_path = LUA_DIR / f"{name}.lua"
            if lua_path.exists():
                source = lua_path.read_text(encoding="utf-8").strip()
                if source:
                    self.scripts[name] = self.client.register_script(source)
        return self.scripts.get(name)

    async def close_redis(self) -> None:
        if self.client is not None:
            await self.client.aclose()
            self.client = None
            self.scripts.clear()

    async def check_health(self) -> bool:
        if self.client is None:
            return False
        try:
            return bool(await self.client.ping())
        except Exception as exc:
            logger.warning("Redis healthcheck failed: %s", exc)
            return False

    async def eval_script(self, name: str, keys: list[Any], args: list[Any]) -> Any:
        script = self.get_script(name)
        if script is None:
            raise RuntimeError(f"Lua script '{name}' is not registered.")
        return await script(keys=keys, args=args)


redis_manager = RedisManager()
