from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from collections import OrderedDict, deque
import contextlib
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


def _encode_resp(parts: list[str]) -> bytes:
    chunks = [f"*{len(parts)}\r\n".encode()]
    for part in parts:
        raw = part.encode("utf-8")
        chunks.append(f"${len(raw)}\r\n".encode())
        chunks.append(raw + b"\r\n")
    return b"".join(chunks)


async def _read_resp_value(reader: asyncio.StreamReader) -> int | str | None:
    line = await reader.readline()
    if not line:
        raise ConnectionError("Empty RESP response from Redis.")
    prefix = line[:1]
    body = line[1:].rstrip(b"\r\n").decode("utf-8", errors="replace")
    if prefix == b":":
        return int(body)
    if prefix == b"+":
        return body
    if prefix == b"-":
        raise RuntimeError(f"Redis error: {body}")
    if prefix == b"$":
        length = int(body)
        if length < 0:
            return None
        data = await reader.readexactly(length + 2)
        return data[:-2].decode("utf-8", errors="replace")
    return body


class DistributedRateLimiter:
    """Redis RESP2 fixed/sliding window rate limiter with automatic in-memory fallback."""

    def __init__(self, redis_url: str | None = None) -> None:
        raw = os.getenv("REDIS_URL", "") if redis_url is None else redis_url
        self.redis_url = raw.strip()
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()
        self._max_buckets = 10_000
        self._redis_backoff_until: float = 0.0

    def _parsed_redis(self) -> tuple[str, int, str, int] | None:
        if not self.redis_url:
            return None
        parsed = urlparse(self.redis_url)
        if parsed.scheme not in {"redis"} or not parsed.hostname:
            return None
        host = parsed.hostname
        port = parsed.port or 6379
        password = parsed.password or ""
        db_str = (parsed.path or "/0").lstrip("/") or "0"
        db_index = int(db_str) if db_str.isdigit() else 0
        return host, port, password, db_index

    async def _check_redis(
        self, bucket_key: str, limit: int, window_seconds: int
    ) -> tuple[bool, int, int] | None:
        if time.monotonic() < self._redis_backoff_until:
            return None
        cfg = self._parsed_redis()
        if cfg is None:
            return None
        host, port, password, db_index = cfg
        writer: asyncio.StreamWriter | None = None
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port), timeout=0.8
            )
            if password:
                writer.write(_encode_resp(["AUTH", password]))
                await asyncio.wait_for(_read_resp_value(reader), timeout=0.8)
            if db_index > 0:
                writer.write(_encode_resp(["SELECT", str(db_index)]))
                await asyncio.wait_for(_read_resp_value(reader), timeout=0.8)

            slot = int(time.time() // window_seconds)
            rkey = f"dp:rl:{bucket_key}:{slot}"
            writer.write(_encode_resp(["INCR", rkey]))
            count_val = await asyncio.wait_for(_read_resp_value(reader), timeout=0.8)
            count = int(count_val) if isinstance(count_val, int) else 1
            if count == 1:
                writer.write(_encode_resp(["EXPIRE", rkey, str(window_seconds + 2)]))
                await asyncio.wait_for(_read_resp_value(reader), timeout=0.8)
            retry_after = max(1, window_seconds - int(time.time() % window_seconds))
            allowed = count <= limit
            remaining = max(0, limit - count)
            return allowed, remaining, retry_after
        except (OSError, TimeoutError, RuntimeError, ValueError) as exc:
            self._redis_backoff_until = time.monotonic() + 15.0
            logger.debug("Redis rate-limit fallback to memory: %s", exc)
            return None
        finally:
            if writer is not None:
                writer.close()
                with contextlib.suppress(OSError, TimeoutError, RuntimeError):
                    await asyncio.wait_for(writer.wait_closed(), timeout=0.3)

    def _check_memory(self, bucket_key: str, limit: int, window_seconds: int) -> tuple[bool, int, int]:
        window_seconds = max(1, int(window_seconds))
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._buckets.get(bucket_key)
            if q is None:
                while len(self._buckets) >= self._max_buckets:
                    self._buckets.popitem(last=False)
                q = deque()
                self._buckets[bucket_key] = q
            else:
                self._buckets.move_to_end(bucket_key)
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(window_seconds - (now - q[0])) + 1)
                return False, 0, retry_after
            q.append(now)
            return True, max(0, limit - len(q)), window_seconds

    async def check(
        self, bucket_key: str, *, limit: int, window_seconds: int = 60
    ) -> tuple[bool, int, int, str]:
        if limit <= 0:
            return True, 0, 0, "disabled"
        window_seconds = max(1, int(window_seconds))
        redis_res = await self._check_redis(bucket_key, limit, window_seconds)
        if redis_res is not None:
            ok, rem, retry = redis_res
            return ok, rem, retry, "redis"
        ok, rem, retry = self._check_memory(bucket_key, limit, window_seconds)
        return ok, rem, retry, "memory"
