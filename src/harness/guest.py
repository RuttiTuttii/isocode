"""guest mode client: one call gets a token and a quota from the IsoCode service, no form, no key to type.

The service identifies a guest by a random device id (kept in the user dir) and by the ip it comes from,
so registering again on the same machine returns the same token and the same remaining quota.
"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

import httpx

TOKEN_ENV = "ISOCODE_GUEST_TOKEN"
PROVIDER_NAME = "isocode"
_DEVICE = re.compile(r"[A-Za-z0-9-]{16,64}")


class GuestError(RuntimeError):
    # message is shown to the user as is; code is the service's error type when it gave one
    def __init__(self, message: str, code: str = ""):
        super().__init__(message)
        self.code = code


def device_id(home: str | Path | None = None) -> str:
    # created once per machine and user; the file is the only place it lives
    base = Path(home or os.environ.get("HARNESS_HOME") or Path.home() / ".harness")
    path = base / "device_id"
    try:
        value = path.read_text(encoding="utf-8").strip()
        if _DEVICE.fullmatch(value):
            return value
    except OSError:
        pass
    value = uuid.uuid4().hex
    base.mkdir(parents=True, exist_ok=True)
    path.write_text(value + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return value


def _error(resp: httpx.Response) -> GuestError:
    try:
        err = resp.json()["error"]
        return GuestError(str(err.get("message", resp.text[:200])), str(err.get("type", "")))
    except (ValueError, KeyError, TypeError, AttributeError):
        return GuestError(f"service answered http {resp.status_code}")


def register(service_url: str, device: str, timeout_s: float = 15.0) -> dict:
    """Ask the service for this device's token and quota. Same device, same token."""
    url = service_url.rstrip("/") + "/v1/guest"
    try:
        resp = httpx.post(url, json={"device_id": device}, timeout=timeout_s)
    except httpx.HTTPError as exc:
        raise GuestError(f"service IsoCode is unreachable: {exc}", "unreachable") from exc
    if resp.status_code != 200:
        raise _error(resp)
    data = resp.json()
    if not isinstance(data.get("token"), str):
        raise GuestError("service answered without a token", "bad_shape")
    return data


def quota(service_url: str, token: str, timeout_s: float = 10.0) -> dict:
    try:
        resp = httpx.get(service_url.rstrip("/") + "/v1/quota", headers={"Authorization": f"Bearer {token}"}, timeout=timeout_s)
    except httpx.HTTPError as exc:
        raise GuestError(f"service IsoCode is unreachable: {exc}", "unreachable") from exc
    if resp.status_code != 200:
        raise _error(resp)
    return resp.json()


def first_model(service_url: str, timeout_s: float = 10.0) -> str:
    # the service lists its allowed models; the first one is its default
    try:
        resp = httpx.get(service_url.rstrip("/") + "/v1/models", timeout=timeout_s)
        return str(resp.json()["data"][0]["id"])
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        return ""
