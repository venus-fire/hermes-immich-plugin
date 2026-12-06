---
name: immich
description: "Use when searching, uploading to, or managing the local Immich photo server."
---

# Immich

The `immich` plugin registers six tools against the local Immich REST API. Reach for them
before hand-rolling curl: they already handle album name resolution, multipart upload,
capture-date defaults, dedupe and compact output.

## Tools

- `immich_status` — reachability, version, photo and video counts, library size, free disk.
- `immich_albums` — list every album with counts and ids, or pass one album name or id to
  see its assets.
- `immich_search` — with `query`, Immich's natural-language smart search; without it,
  metadata search filtered by album, person, media type and date range.
- `immich_people` — the named people Immich recognises, filterable by name.
- `immich_upload` — upload files, optionally into an album, optionally creating that album.
- `immich_download` — pull an original to disk, by API key or by public share key.

## Credentials

One persistent API key, `IMMICH_API_KEY`, in `~/.hermes/.env`, with `IMMICH_URL` optional
and defaulting to `http://localhost:2283`. This replaces the older flow that inserted a
temporary row into the `api_key` table for every import. The key row is named
`hermes-plugin` and carries `{all}` permissions.

To mint a replacement, the insert pattern still works, but hash the key first because
`api_key.key` stores the sha256 digest:

    KEY=$(python3 -c "import secrets;print('hk'+secrets.token_hex(32))")
    HASH=$(printf '%s' "$KEY" | sha256sum | cut -d' ' -f1)
    podman exec immich_postgres psql -U postgres -d immich -c \
      "insert into api_key (name,key,\"userId\",permissions) values \
       ('hermes-plugin', decode('$HASH','hex'), '<user-id>', '{all}');"

Verify with `curl -H "x-api-key: $KEY" http://localhost:2283/api/users/me` before saving
it, then rewrite the `IMMICH_API_KEY=` line and keep the file at mode 600.

## Behaviour worth knowing

- **Album detail carries no asset list in Immich 3.x.** `GET /api/albums/<id>` returns
  counts only, so membership comes from `POST /api/search/metadata` with `albumIds`. The
  plugin does that for you; do not read an empty `assets: []` as an empty album.
- **Dedupe is server-wide and by checksum.** Re-uploading an existing image returns the
  existing id with `status: "duplicate"` and does not create a copy. Adding that id to an
  album is the normal way to file an existing picture somewhere new.
- **Capture date defaults to file mtime.** Deck media and scans usually have no EXIF, so
  pass `created_at` explicitly or the assets sort to the upload time.
- **`bytes` is absent from search results.** Search items carry `width`, `height`, `people`
  and dates; file size only appears on the asset detail endpoint, which
  `immich_download` fetches.
- **Share links need no key.** `immich_download` with `share_key` plus `asset_id` works
  unauthenticated, and `share_info: true` lists what the link holds. A share link is a
  revocable pointer: copy anything worth keeping into the vault in the same session.
- **`localDateTime` is already offset**, `createdAt` is UTC. Convert before writing a time
  into a note.
- **Hard delete is permanent.** The plugin exposes no delete tool on purpose. When a test
  asset has to go, use `DELETE /api/assets` with `{"ids": [...], "force": true}` and know
  that `force` skips the trash.

## Verify after a write

Trust the response id over the request: re-read the album with `immich_albums` and check
`assetCount`, or fetch the asset back with `immich_download`. A `PUT` into an album returns
per-asset success flags, but the count is the proof.
