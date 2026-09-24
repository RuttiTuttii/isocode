"""json sidecar output, one envelope helper for every cli command."""

from __future__ import annotations

import argparse
import json
import sys

from pydantic import BaseModel


class ProviderStatus(BaseModel):
    # one row of the doctor providers array, mirrors the contract schema
    name: str
    alive: bool


class WorkerCommit(BaseModel):
    # one entry of the worker run commits array, skipped means resume hit
    node: str
    sha: str
    skipped: bool = False


class FailEnvelope(BaseModel):
    # contract failure shape, extra context allowed as additive fields
    ok: bool = False
    error: str

    model_config = {"extra": "allow"}


def json_parser() -> argparse.ArgumentParser:
    # shared parent, gives every command a --json flag without duplication
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--json", action="store_true", help="machine output: single json object on stdout")
    return parser


def is_json(args: argparse.Namespace) -> bool:
    # getattr keeps old test namespaces without the flag working
    return bool(getattr(args, "json", False))


def emit(payload: BaseModel | dict) -> None:
    # stdout carries exactly one json object, nothing else ever
    if isinstance(payload, BaseModel):
        payload = payload.model_dump()
    print(json.dumps(payload, ensure_ascii=False))


def emit_ok(data: BaseModel | dict) -> None:
    # success envelope, caller supplies the contract fields
    if isinstance(data, BaseModel):
        data = data.model_dump()
    emit({"ok": True, **data})


def emit_fail(error: str, **extra) -> None:
    # failure envelope, extra keys stay additive per the contract rules
    emit(FailEnvelope(error=error, **extra))


def tell(args: argparse.Namespace, *parts, **kwargs) -> None:
    # human chatter, stdout normally, stderr under --json so stdout stays pure
    if is_json(args):
        kwargs.pop("file", None)
        print(*parts, file=sys.stderr, **kwargs)
    else:
        print(*parts, **kwargs)


def fail(args: argparse.Namespace, message: str, code: int = 1, **extra) -> int:
    # single exit path for expected errors, json envelope or plain text
    if is_json(args):
        emit_fail(message, **extra)
    else:
        print(message)
    return code
