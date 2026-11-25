from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_TENANT_USER_ID: ContextVar[str] = ContextVar("deeppanda_tenant_user_id", default="")


def current_tenant_user_id() -> str:
    return _TENANT_USER_ID.get()


@contextmanager
def tenant_scope(user_id: str) -> Iterator[None]:
    token = _TENANT_USER_ID.set(str(user_id or "").strip())
    try:
        yield
    finally:
        _TENANT_USER_ID.reset(token)
