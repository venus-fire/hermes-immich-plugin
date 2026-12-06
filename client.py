"""Minimal Immich REST client (stdlib only, no extra dependencies).

Auth is a single persistent API key kept in ``IMMICH_API_KEY`` (process env, falling
back to the active Hermes ``.env``). Server root is ``IMMICH_URL``, defaulting to the
localhost podman stack on port 2283.
"""

from __future__ import annotations

import json
import mimetypes
import os
import shutil
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

DEFAULT_URL = "http://localhost:2283"
KEY_NAME = "IMMICH_API_KEY"
URL_NAME = "IMMICH_URL"


class ImmichError(RuntimeError):
    """Any failure talking to Immich, carrying the HTTP status when there was one."""

    def __init__(self, message: str, status: int | None = None, body: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.body = body


def _env_files() -> list[Path]:
    paths: list[Path] = []
    try:  # profile-aware, public plugin API
        from hermes_state import get_hermes_home

        paths.append(Path(get_hermes_home()) / ".env")
    except Exception:
        pass
    home = os.environ.get("HERMES_HOME")
    if home:
        paths.append(Path(home) / ".env")
    paths.append(Path.home() / ".hermes" / ".env")
    seen: list[Path] = []
    for p in paths:
        if p not in seen:
            seen.append(p)
    return seen


def _read_dotenv(name: str) -> str | None:
    for path in _env_files():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key.strip() == name:
                return value.strip().strip('"').strip("'")
    return None


def setting(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value:
        return value.strip()
    return _read_dotenv(name) or default


def api_key() -> str:
    key = setting(KEY_NAME)
    if not key:
        raise ImmichError(
            f"{KEY_NAME} is not set. Mint a persistent key with "
            "`hermes immich key mint` (or the SQL in the immich plugin skill) and put "
            f"it in ~/.hermes/.env as {KEY_NAME}=... before using these tools."
        )
    return key


def base_url() -> str:
    return (setting(URL_NAME, DEFAULT_URL) or DEFAULT_URL).rstrip("/")


def _request(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    body: Any = None,
    raw: bytes | None = None,
    content_type: str | None = None,
    timeout: float = 30.0,
    auth: bool = True,
    out_path: Path | None = None,
) -> Any:
    url = base_url() + path
    if params:
        clean = {k: v for k, v in params.items() if v is not None}
        if clean:
            url += "?" + urllib.parse.urlencode(clean, doseq=True)
    data = raw
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode()
        content_type = content_type or "application/json"
    if content_type:
        headers["Content-Type"] = content_type
    if auth:
        headers["x-api-key"] = api_key()
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if out_path is not None:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                with out_path.open("wb") as fh:
                    shutil.copyfileobj(resp, fh)
                return out_path
            payload = resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:600]
        raise ImmichError(
            f"{method} {path} -> HTTP {exc.code}: {detail}", status=exc.code, body=detail
        ) from None
    except urllib.error.URLError as exc:
        raise ImmichError(
            f"cannot reach Immich at {base_url()} ({exc.reason}). Is `systemctl --user "
            "status immich` active?"
        ) from None
    if not payload:
        return None
    try:
        return json.loads(payload)
    except ValueError:
        return payload.decode("utf-8", "replace")


# --- reads -----------------------------------------------------------------


def ping() -> bool:
    try:
        _request("GET", "/api/server/ping", auth=False, timeout=5)
        return True
    except ImmichError:
        return False


def version() -> str:
    v = _request("GET", "/api/server/version")
    return f"{v.get('major')}.{v.get('minor')}.{v.get('patch')}"


def statistics() -> dict:
    return _request("GET", "/api/server/statistics") or {}


def storage() -> dict:
    return _request("GET", "/api/server/storage") or {}


def list_albums() -> list[dict]:
    return _request("GET", "/api/albums") or []


def get_album(album_id: str) -> dict:
    return _request("GET", f"/api/albums/{album_id}") or {}


def album_assets(album_id: str, *, limit: int = 60) -> dict:
    """Album detail plus its assets. Album detail carries no asset list in Immich 3.x,
    so the members come from a metadata search scoped to the album."""
    album = get_album(album_id)
    data = search_metadata(**{"albumIds": [album_id], "size": limit, "page": 1})
    items = ((data or {}).get("assets") or {}).get("items") or []
    return {
        "id": album.get("id"),
        "name": album.get("albumName"),
        "assetCount": album.get("assetCount"),
        "assets": [compact_asset(a) for a in items],
        "shown": len(items),
        "truncated": len(items) >= limit,
    }


def search_metadata(**body: Any) -> dict:
    return _request("POST", "/api/search/metadata", body=body) or {}


def search_smart(**body: Any) -> dict:
    return _request("POST", "/api/search/smart", body=body, timeout=60.0) or {}


def list_people(name: str | None = None) -> list[dict]:
    params = {"withHidden": "false"}
    if name:
        params["name"] = name
    data = _request("GET", "/api/people", params=params) or {}
    return data.get("people") or []


def get_asset_original(asset_id: str, out_dir: Path) -> Path:
    meta = _request("GET", f"/api/assets/{asset_id}")
    name = (meta or {}).get("originalFileName") or f"{asset_id}.bin"
    safe = Path(name).name.replace("/", "_")
    target = out_dir / safe
    if target.exists() and target.stat().st_size > 0:
        base = target.stem
        suffix = target.suffix
        target = out_dir / f"{base}-{asset_id[:8]}{suffix}"
    return _request("GET", f"/api/assets/{asset_id}/original", out_path=target, timeout=120.0)


def get_shared_asset(share_key: str, asset_id: str, out_dir: Path) -> Path:
    meta = _request("GET", f"/api/assets/{asset_id}", params={"key": share_key}, auth=False)
    name = (meta or {}).get("originalFileName") or f"{asset_id}.bin"
    target = out_dir / Path(name).name.replace("/", "_")
    return _request(
        "GET", f"/api/assets/{asset_id}/original", params={"key": share_key},
        auth=False, out_path=target, timeout=120.0,
    )


def shared_link_info(share_key: str) -> dict:
    return _request("GET", "/api/shared-links/me", params={"key": share_key}, auth=False) or {}


# --- writes ----------------------------------------------------------------


def _multipart(fields: dict[str, str], file_field: str, file_path: Path) -> tuple[bytes, str]:
    boundary = "----hermesimmich" + uuid.uuid4().hex
    parts: list[bytes] = []
    for key, value in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n"
            f"{value}\r\n".encode()
        )
    ctype = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; "
        f"filename=\"{file_path.name}\"\r\nContent-Type: {ctype}\r\n\r\n".encode()
    )
    parts.append(file_path.read_bytes())
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def upload_file(path: Path, *, device_id: str = "hermes-plugin",
                created_at: str | None = None, modified_at: str | None = None) -> dict:
    import hashlib
    import time

    stat = path.stat()
    digest = hashlib.sha1()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    device_asset_id = "hermes-" + digest.hexdigest()[:32]
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(stat.st_mtime))
    fields = {
        "deviceAssetId": device_asset_id,
        "deviceId": device_id,
        "fileCreatedAt": created_at or stamp,
        "fileModifiedAt": modified_at or stamp,
    }
    payload, ctype = _multipart(fields, "assetData", path)
    return _request("POST", "/api/assets", raw=payload, content_type=ctype, timeout=600.0) or {}


def add_to_album(album_id: str, ids: list[str]) -> list[dict]:
    return _request("PUT", f"/api/albums/{album_id}/assets", body={"ids": ids}) or []


def create_album(name: str, asset_ids: list[str] | None = None) -> dict:
    return _request(
        "POST", "/api/albums", body={"albumName": name, "assetIds": asset_ids or []}
    ) or {}


def delete_assets(ids: list[str], *, hard: bool = True) -> Any:
    return _request(
        "DELETE", "/api/assets",
        body={"ids": ids, "force": bool(hard)},
    )


def compact_asset(asset: dict) -> dict:
    """The subset of an asset worth showing: identity, when, what, size, dimensions."""
    exif = asset.get("exifInfo") or {}
    out = {
        "id": asset.get("id"),
        "file": asset.get("originalFileName"),
        "type": asset.get("type"),
        "taken": asset.get("localDateTime") or asset.get("fileCreatedAt"),
        "bytes": asset.get("fileSizeInByte") or exif.get("fileSizeInByte"),
    }
    width = asset.get("width") or exif.get("exifImageWidth")
    height = asset.get("height") or exif.get("exifImageHeight")
    if width and height:
        out["dims"] = f"{width}x{height}"
    if exif.get("make") or exif.get("model"):
        out["camera"] = " ".join(x for x in (exif.get("make"), exif.get("model")) if x)
    if exif.get("latitude") is not None:
        out["gps"] = [round(exif["latitude"], 5), round(exif.get("longitude") or 0, 5)]
    people = [p.get("name") for p in (asset.get("people") or []) if p.get("name")]
    if people:
        out["people"] = people
    if asset.get("isFavorite"):
        out["favorite"] = True
    if asset.get("isTrashed"):
        out["trashed"] = True
    return {k: v for k, v in out.items() if v not in (None, [])}
