from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_TENANT_USER_ID: ContextVar[str] = ContextVar("deeppanda_tenant_user_id", default="")
_TENANT_ROLE: ContextVar[str] = ContextVar("deeppanda_tenant_role", default="admin")


def current_tenant_user_id() -> str:
    return _TENANT_USER_ID.get()


def current_tenant_role() -> str:
    return _TENANT_ROLE.get()


@contextmanager
def tenant_scope(user_id: str, *, role: str = "member") -> Iterator[None]:
    uid_token = _TENANT_USER_ID.set(str(user_id or "").strip())
    norm_role = str(role or "member").strip().lower()
    if norm_role not in {"admin", "member"}:
        norm_role = "member"
    role_token = _TENANT_ROLE.set(norm_role)
    try:
        yield
    finally:
        _TENANT_ROLE.reset(role_token)
        _TENANT_USER_ID.reset(uid_token)
