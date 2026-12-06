# hermes-immich-plugin

A Hermes plugin that puts the local Immich server on the agent's tool list: search the
library by meaning or by metadata, upload into albums, pull originals back down, and check
that the server has room before a bulk import.

```
immich_status    server version, photo and video counts, library size, free disk
immich_albums    every album with counts, or the assets inside one album
immich_search    natural-language smart search, or metadata search with filters
immich_people    the people Immich recognises, filterable by name
immich_upload    upload files, optionally into an album, creating it if needed
immich_download  save an original to disk, by API key or by public share key
```

## Why it exists

Importing pictures into Immich used to mean minting a throwaway API key by inserting a row
into the server's Postgres `api_key` table, uploading with curl, then deleting the row in
the same session. That worked, but every import re-derived the user id, hashed a fresh key
and risked leaving a live credential behind.

This plugin keeps one persistent key named `hermes-plugin` in `~/.hermes/.env` and does
the rest in Python with the standard library: album names resolve case-insensitively,
uploads default the capture date to the file's mtime, server-wide checksum dedupe is
reported honestly as `duplicate`, and every response is trimmed to the fields worth
putting in front of a model instead of the full asset object.

## Install

The plugin directory has to sit where Hermes discovers it. Cloning into
`~/.hermes/plugins/` directly is the simple path:

```
git clone https://github.com/venus-fire/hermes-immich-plugin ~/.hermes/plugins/immich
```

If you keep projects under `~/Projects`, clone there and symlink. The loader follows the
symlink, so both copies are one copy:

```
git clone https://github.com/venus-fire/hermes-immich-plugin ~/Projects/hermes-immich-plugin
ln -s ~/Projects/hermes-immich-plugin ~/.hermes/plugins/immich
```

Then enable it in two places, because a plugin and its toolset are separate switches:

```
hermes plugins enable immich     # loads the plugin module and its skill
hermes tools enable immich       # adds the toolset to platform_toolsets.cli
hermes plugins doctor immich
```

Both take effect at process start, so restart the gateway and the desktop app after the
change. A long-running gateway keeps the plugin list it discovered when it booted, and
until it restarts the tools exist only on disk.

Plugin tools are deferred by default: once loaded they appear in the `tool_search`
catalog rather than in the model's standing tool list, so the agent finds `immich_search`
by searching for it. That is Hermes's normal treatment for plugin and MCP tools, not a
misconfiguration.

## Configuration

Two values, both read from the process environment first and the active profile's `.env`
second.

| Variable | Default | Meaning |
|---|---|---|
| `IMMICH_API_KEY` | none, required | API key for the server |
| `IMMICH_URL` | `http://localhost:2283` | Server root, without `/api` |

The key's permissions need read access plus `asset.upload`, `album.addAsset` and
`album.create`. `{all}` is what the bundled setup writes and is simplest for a
single-user server.

Minting a key without the web UI, which is useful on a headless box, means hashing it
because the table stores the sha256 digest:

```
KEY=$(python3 -c "import secrets;print('hk'+secrets.token_hex(32))")
HASH=$(printf '%s' "$KEY" | sha256sum | cut -d' ' -f1)
podman exec immich_postgres psql -U postgres -d immich -c \
  "insert into api_key (name,key,\"userId\",permissions) values \
   ('hermes-plugin', decode('$HASH','hex'), '<user-id>', '{all}');"
```

Check it answers before saving it anywhere:

```
curl -s -o /dev/null -w '%{http_code}\n' -H "x-api-key: $KEY" \
  http://localhost:2283/api/users/me
```

A `200` means the hash and the user id agree. A `401` means one of them does not.

## Immich behaviour worth knowing

- **Album detail carries no asset list in Immich 3.x.** `GET /api/albums/<id>` returns
  counts only, so membership comes from `POST /api/search/metadata` with `albumIds`. The
  plugin does that for you, and an empty `assets: []` in the raw API is not an empty album.
- **Dedupe is server-wide and by checksum.** Re-uploading an existing image returns its id
  with `status: "duplicate"` rather than creating a second copy. Adding that id to an album
  is the normal way to file a picture somewhere new.
- **Search results carry no file size.** Percentages of the asset object that did make it
  are width, height, people and dates. File size lives on the detail endpoint, which
  download already fetches.
- **`localDateTime` is already offset, `createdAt` is UTC.** Convert before writing a time
  into a note.
- **A share link needs no key at all.** `immich_download` with `share_key` and `asset_id`
  works unauthenticated, and `share_info` lists what the link holds. A share link is a
  revocable pointer, so copy anything worth keeping into permanent storage in the same
  session.

## Verification

```
hermes plugins doctor ~/.hermes/plugins/immich
hermes plugins validate ~/.hermes/plugins/immich
```

Both run discovery, manifest parsing, import and registration in isolation. A handler can
be exercised without a model turn:

```
cd ~/.hermes/plugins && python3 -c "import immich.tools as t; print(t.handle_immich_status({}))"
```

## Known issue on Homebrew installs

`hermes plugins enable <name>` fails when Hermes is installed from the Homebrew cask,
because the admission step reads `uv.lock` from the site-packages root and the formula does
not ship one:

```
AdmissionRefused: No such file or directory: .../site-packages/uv.lock
```

Enabling through config sidesteps admission and produces the same state:

```
hermes config set plugins.enabled '["herdr-agent-state","immich"]'
```

The same bug blocks `hermes plugins disable`, so a plugin stays enabled until config is
edited. `hermes tools enable` is unaffected, because it does not run admission.

To make the plugin live in a running gateway without restarting it, ask the activation
helper to reload it:

```
python -c "from hermes_cli.plugins_activation import activate_plugin_now; \
  print(activate_plugin_now('immich', in_process=False))"
```

It should report `gateway_reloaded: True` and list the six tools as deferred. A fresh
session then finds them through `tool_search`. Filed upstream as a comment on
NousResearch/hermes-agent issue 126711 with this install's evidence.

## Requirements

Hermes Agent with the plugin system, Python 3.9 or newer, and an Immich server reachable
over HTTP. Developed and run against Hermes 0.22.4 with Python 3.14 and Immich 3.3.3.
