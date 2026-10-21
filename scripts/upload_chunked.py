"""Upload a file to the gateway in small resumable chunks.

    ISOCODE_ADMIN_TOKEN=... python scripts/upload_chunked.py <file> <api-base> <remote-name> [updates|assets]

One big PUT through the relay chain in front of the gateway stalls part-way (seen with a 38 MB and a 46 MB file). A chunk of
2 MB either goes through quickly or fails fast, is retried, and the server says where the file stands (409 + "have"),
so a dropped connection costs one chunk, not the whole upload. stdlib only, runs on any runner.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

CHUNK = 2 * 1024 * 1024
TRIES = 12


def put_chunk(url: str, token: str, data: bytes, timeout: float) -> dict:
    req = urllib.request.Request(url, data=data, method="PUT", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def upload(path: str, api: str, name: str, token: str, kind: str = "updates") -> None:
    total = os.path.getsize(path)
    url = f"{api.rstrip('/')}/v1/admin/{kind}/files/{name}"
    offset, started = 0, time.time()
    with open(path, "rb") as fh:
        while offset < total:
            fh.seek(offset)
            data = fh.read(min(CHUNK, total - offset))
            for attempt in range(1, TRIES + 1):
                try:
                    reply = put_chunk(f"{url}?offset={offset}&total={total}", token, data, timeout=45)
                    offset = reply["have"]
                    break
                except urllib.error.HTTPError as exc:
                    body = exc.read().decode("utf-8", "replace")
                    if exc.code == 409:                      # the server stands elsewhere: resume from there
                        offset = int(json.loads(body)["have"])
                        break
                    if exc.code in (400, 403, 413):          # not worth retrying
                        raise SystemExit(f"upload refused: http {exc.code} {body[:200]}")
                    print(f"chunk at {offset}: http {exc.code}, retry {attempt}/{TRIES}", flush=True)
                except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
                    print(f"chunk at {offset}: {exc}, retry {attempt}/{TRIES}", flush=True)
                time.sleep(min(2 * attempt, 15))
            else:
                raise SystemExit(f"gave up at {offset} of {total} bytes")
            print(f"{name}: {offset}/{total} ({offset * 100 // total}%)", flush=True)
    print(f"{name}: done, {total} bytes in {time.time() - started:.0f}s", flush=True)


if __name__ == "__main__":
    if len(sys.argv) not in (4, 5) or not os.environ.get("ISOCODE_ADMIN_TOKEN"):
        raise SystemExit(__doc__)
    upload(sys.argv[1], sys.argv[2], sys.argv[3], os.environ["ISOCODE_ADMIN_TOKEN"], sys.argv[4] if len(sys.argv) == 5 else "updates")
