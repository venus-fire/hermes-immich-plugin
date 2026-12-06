"""Agent-facing tools for the immich plugin.

  immich_status    — server health, version, library size and free disk
  immich_albums    — list albums, or the assets inside one album
  immich_search    — metadata search, or natural-language smart search
  immich_people    — named people recognised by Immich
  immich_upload    — push files into the library, optionally into an album
  immich_download  — pull an original back to disk (API key or share key)
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from . import client
from .client import ImmichError


def _str(description: str) -> dict[str, Any]:
    return {"type": "string", "description": description}


def _schema(name: str, description: str, properties: dict[str, Any], required=None) -> dict:
    params: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        params["required"] = required
    params["additionalProperties"] = False
    return {"name": name, "description": description, "parameters": params}


def _ok(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


def _err(message: str) -> str:
    return json.dumps({"ok": False, "error": message}, ensure_ascii=False)


def _iso(value: str | None, field: str) -> str | None:
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text).astimezone().isoformat()
    except ValueError:
        raise ImmichError(f"{field} is not an ISO date: {value!r}") from None


def _resolve_album(album: str) -> dict:
    """Album name (case-insensitive, unique prefix allowed) or raw id -> album dict."""
    album = (album or "").strip()
    if not album:
        raise ImmichError("album is empty")
    albums = client.list_albums()
    for a in albums:
        if a.get("id") == album:
            return a
    exact = [a for a in albums if (a.get("albumName") or "").lower() == album.lower()]
    if len(exact) == 1:
        return exact[0]
    partial = [a for a in albums if album.lower() in (a.get("albumName") or "").lower()]
    if len(partial) == 1:
        return partial[0]
    names = [a.get("albumName") for a in (partial or albums)][:25]
    raise ImmichError(
        f"no single album matches {album!r}. Candidates: {', '.join(n for n in names if n)}"
    )


def _resolve_person(person: str) -> dict:
    people = client.list_people(person)
    exact = [p for p in people if (p.get("name") or "").lower() == person.lower()]
    match = exact or people
    if len(match) != 1:
        names = [p.get("name") for p in people][:25]
        raise ImmichError(
            f"no single person matches {person!r}. Candidates: {', '.join(n for n in names if n)}"
        )
    return match[0]


# --- schemas ---------------------------------------------------------------

STATUS_SCHEMA = _schema(
    "immich_status",
    "Report Immich server health: reachability, version, photo and video counts, library "
    "bytes and free disk on the volume that holds the uploads. Use it before a bulk import "
    "to check there is room, and to confirm the service is up when another tool errors.",
    {},
)

ALBUMS_SCHEMA = _schema(
    "immich_albums",
    "List Immich albums with their asset counts and ids, or pass one album (name or id) to "
    "see the assets inside it. Album names are matched case-insensitively and an unambiguous "
    "partial name works.",
    {
        "album": _str("Optional album name or id. Omit to list all albums."),
        "limit": {"type": "integer", "minimum": 1, "maximum": 500,
                  "description": "Max assets returned when an album is named. Default 60."},
    },
)

SEARCH_SCHEMA = _schema(
    "immich_search",
    "Search the Immich library. With a query, uses Immich's natural-language smart search "
    "(CLIP), which matches scene content such as 'a cat on a bed'. Without a query, uses "
    "metadata search filtered by album, person, media type and date range. Results are "
    "trimmed to id, filename, taken time, size and dimensions; pass an id to immich_download "
    "to fetch the original.",
    {
        "query": _str("Optional natural-language description of the content (smart search)."),
        "album": _str("Optional album name or id to restrict the search."),
        "person": _str("Optional person name to restrict the search."),
        "type": {"type": "string", "enum": ["ALL", "IMAGE", "VIDEO"],
                 "description": "Media type filter. Default ALL."},
        "taken_after": _str("Optional ISO date or datetime, inclusive lower bound on capture time."),
        "taken_before": _str("Optional ISO date or datetime, inclusive upper bound on capture time."),
        "limit": {"type": "integer", "minimum": 1, "maximum": 200,
                  "description": "Results per page. Default 20."},
        "page": {"type": "integer", "minimum": 1, "description": "1-based page number. Default 1."},
    },
)

PEOPLE_SCHEMA = _schema(
    "immich_people",
    "List the people Immich has recognised and named, optionally filtered by a name "
    "substring. Use a returned name with immich_search to find their photos.",
    {"name": _str("Optional name or substring to filter by.")},
)

UPLOAD_SCHEMA = _schema(
    "immich_upload",
    "Upload one or more local files into Immich and optionally add them to an album. Immich "
    "deduplicates on checksum, so re-uploading an existing image returns the existing asset "
    "id with status 'duplicate' instead of creating a second copy. Sets the capture date from "
    "the file mtime unless created_at is given, which matters for imported decks and scans.",
    {
        "paths": {"type": "array", "items": {"type": "string"},
                  "description": "Absolute paths of the files to upload."},
        "album": _str("Optional album name or id. Create it with create_album if it does not exist yet."),
        "create_album": {"type": "boolean",
                         "description": "Create the album when it does not exist. Default false."},
        "created_at": _str("Optional ISO datetime to use as the capture time for every file."),
        "device_id": _str("Optional device id recorded on the assets. Default hermes-plugin."),
    },
    required=["paths"],
)

DOWNLOAD_SCHEMA = _schema(
    "immich_download",
    "Download an asset's original file to a local directory. Works with the API key, or with "
    "a public share key and no API key at all (pass share_key plus the asset id from the "
    "shared link). Returns the saved path and its size.",
    {
        "asset_id": _str("Asset id, as returned by immich_search or immich_albums."),
        "out_dir": _str("Directory to write into. Default ~/Downloads."),
        "share_key": _str("Optional public share key (the part after /share/ in a share URL)."),
        "share_info": {"type": "boolean",
                       "description": "With share_key and no asset_id, return the share link's "
                                      "metadata and asset list instead of downloading."},
    },
)


# --- handlers --------------------------------------------------------------


def handle_immich_status(args: dict[str, Any], **_kw) -> str:
    try:
        if not client.ping():
            return _err(f"Immich is not answering at {client.base_url()}. "
                        "Check `systemctl --user status immich`.")
        stats = client.statistics()
        store = client.storage()
        return _ok({
            "ok": True,
            "url": client.base_url(),
            "version": client.version(),
            "photos": stats.get("photos"),
            "videos": stats.get("videos"),
            "library": store.get("diskUse"),
            "disk_free": store.get("diskAvailable"),
            "disk_size": store.get("diskSize"),
            "disk_used_pct": store.get("diskUsagePercentage"),
        })
    except ImmichError as exc:
        return _err(str(exc))


def handle_immich_albums(args: dict[str, Any], **_kw) -> str:
    try:
        album = (args.get("album") or "").strip()
        limit = int(args.get("limit") or 60)
        if album:
            return _ok({"ok": True, **client.album_assets(_resolve_album(album)["id"], limit=limit)})
        albums = client.list_albums()
        albums.sort(key=lambda a: (a.get("albumName") or "").lower())
        return _ok({
            "ok": True,
            "count": len(albums),
            "albums": [
                {"name": a.get("albumName"), "id": a.get("id"),
                 "assets": a.get("assetCount"), "shared": a.get("shared")}
                for a in albums
            ],
        })
    except ImmichError as exc:
        return _err(str(exc))


def handle_immich_search(args: dict[str, Any], **_kw) -> str:
    try:
        limit = max(1, min(int(args.get("limit") or 20), 200))
        page = max(1, int(args.get("page") or 1))
        query = (args.get("query") or "").strip()
        body: dict[str, Any] = {"size": limit, "page": page}

        if args.get("album"):
            body["albumIds"] = [_resolve_album(args["album"])["id"]]
        if args.get("person"):
            body["personIds"] = [_resolve_person(args["person"])["id"]]
        media = (args.get("type") or "ALL").upper()
        if media in {"IMAGE", "VIDEO"}:
            body["type"] = media
        after = _iso(args.get("taken_after"), "taken_after")
        before = _iso(args.get("taken_before"), "taken_before")
        if after:
            body["takenAfter"] = after
        if before:
            body["takenBefore"] = before

        if query:
            body["query"] = query
            data = client.search_smart(**body)
            mode = "smart"
        else:
            data = client.search_metadata(**body)
            mode = "metadata"
        assets = (data.get("assets") or {})
        items = assets.get("items") or []
        return _ok({
            "ok": True,
            "mode": mode,
            "total": assets.get("total"),
            "returned": len(items),
            "page": page,
            "assets": [client.compact_asset(a) for a in items],
        })
    except ImmichError as exc:
        return _err(str(exc))


def handle_immich_people(args: dict[str, Any], **_kw) -> str:
    try:
        people = client.list_people((args.get("name") or "").strip() or None)
        named = [p for p in people if (p.get("name") or "").strip()]
        named.sort(key=lambda p: (p.get("name") or "").lower())
        return _ok({
            "ok": True,
            "named": len(named),
            "unnamed": len(people) - len(named),
            "people": [{"name": p.get("name"), "id": p.get("id"),
                        "favorite": bool(p.get("isFavorite"))} for p in named],
        })
    except ImmichError as exc:
        return _err(str(exc))


def _album_target(name: str | None, create: bool) -> dict | None:
    if not name:
        return None
    try:
        return _resolve_album(name)
    except ImmichError:
        if not create:
            raise
        return client.create_album(name)


def handle_immich_upload(args: dict[str, Any], **_kw) -> str:
    try:
        paths = [Path(p).expanduser() for p in (args.get("paths") or [])]
        if not paths:
            return _err("paths is empty")
        missing = [str(p) for p in paths if not p.is_file()]
        if missing:
            return _err(f"not a file: {', '.join(missing)}")
        album = _album_target(args.get("album"), bool(args.get("create_album")))
        created_at = _iso(args.get("created_at"), "created_at")
        device = (args.get("device_id") or "hermes-plugin").strip()

        results, ids, failures = [], [], []
        for path in paths:
            try:
                res = client.upload_file(path, device_id=device, created_at=created_at)
            except ImmichError as exc:
                failures.append({"file": path.name, "error": str(exc)})
                continue
            if res.get("id"):
                ids.append(res["id"])
            results.append({"file": path.name, "id": res.get("id"), "status": res.get("status")})

        album_result = None
        if album and ids:
            album_result = client.add_to_album(album["id"], ids)
        album_count = None
        if album:
            album_count = client.get_album(album["id"]).get("assetCount")

        return _ok({
            "ok": not failures,
            "uploaded": len(ids),
            "results": results,
            "album": {"name": album.get("albumName") if album else None,
                      "id": album.get("id") if album else None,
                      "assetCount": album_count,
                      "added": album_result},
            "failures": failures,
        })
    except ImmichError as exc:
        return _err(str(exc))


def handle_immich_download(args: dict[str, Any], **_kw) -> str:
    try:
        out_dir = Path(args.get("out_dir") or "~/Downloads").expanduser()
        key = (args.get("share_key") or "").strip()
        asset_id = (args.get("asset_id") or "").strip()
        if key and args.get("share_info"):
            info = client.shared_link_info(key)
            assets = info.get("assets") or []
            return _ok({
                "ok": True,
                "album": info.get("album", {}).get("albumName"),
                "assets": [{"id": a.get("id"), "file": a.get("originalFileName"),
                            "taken": a.get("fileCreatedAt")} for a in assets],
            })
        if not asset_id:
            return _err("asset_id is required (or share_key with share_info=true)")
        path = (client.get_shared_asset(key, asset_id, out_dir) if key
                else client.get_asset_original(asset_id, out_dir))
        return _ok({"ok": True, "path": str(path), "bytes": path.stat().st_size})
    except ImmichError as exc:
        return _err(str(exc))
