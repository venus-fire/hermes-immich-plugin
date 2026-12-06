# hermes-immich-plugin — AGENTS.md

The working copy lives at `~/Projects/hermes-immich-plugin`, symlinked from
`~/.hermes/plugins/immich` so Hermes discovers it. Edit here, never at the symlink
path, and keep `plugins.enabled` naming the plugin `immich`.

Six tools over the local Immich REST API plus one bundled skill (`immich:immich`).
`README.md` is the human-facing text and holds install steps and configuration.

## Layout

- `plugin.yaml` — manifest: name, version, `provides_tools`. Keep it in sync with `_TOOLS`.
- `__init__.py` — `register(ctx)`: registers every tool and the bundled skill.
- `tools.py` — tool schemas and handlers. Errors return `{"ok": false, "error": ...}`.
- `client.py` — stdlib HTTP client, album/person resolution, multipart upload, `compact_asset`.
- `skills/immich/SKILL.md` — the agent-facing usage notes, registered as `immich:immich`.

## Credentials

`IMMICH_API_KEY` in `~/.hermes/.env` (mode 600), `IMMICH_URL` optional, default
`http://localhost:2283`. The key row is named `hermes-plugin` in the Immich Postgres
`api_key` table. Never print the key. `hermes_state.get_hermes_home()` resolves the
active profile's `.env`, so a profile override works without a code change.

## How to verify a change

    hermes plugins doctor ~/.hermes/plugins/immich     # import + registration, isolated
    hermes plugins validate ~/.hermes/plugins/immich   # catalog admission checks
    hermes plugins list --plain --no-bundled           # shows enabled state
    hermes tools list | grep immich                    # shows the toolset switch

Registration is not the same as exposure. A plugin toolset also has to be in
`platform_toolsets.cli`; `hermes tools enable immich` writes that. After both, a fresh
process lists the six tools. To check exposure without restarting anything, compute the
catalog a session would get:

    python3 -c "import sys; sys.path.insert(0, '<site-packages>'); \
      from hermes_cli.plugins import discover_plugins; discover_plugins(); \
      import model_tools; print([t['function']['name'] for t in \
      model_tools.get_tool_definitions(quiet_mode=True) if t['function']['name'].startswith('immich')])"

A long-running gateway serves `hermes chat -q` and the desktop app, so it holds the
plugin list it discovered at boot. Testing against it before `hermes gateway restart`
proves nothing about the new plugin.

Handler-level check without a model turn:

    cd ~/.hermes/plugins && python3 -c "import json, immich.tools as t; \
      print(t.handle_immich_status({}))"

## Known environment issue

`hermes plugins enable <name>` fails on this Homebrew install: `pm` admission reads
`uv.lock` from the site-packages root, which Homebrew does not ship
(`AdmissionRefused: No such file or directory .../site-packages/uv.lock`). Enable by
setting the list instead:

    hermes config set plugins.enabled '["herdr-agent-state","immich"]'

Do not hand-edit `config.yaml`.

## Do not

- Do not add a delete tool. Hard delete is permanent; test cleanup goes through the API
  directly and only with ids created in that test.
- Do not reintroduce a temporary Postgres API key row per import; the persistent key
  exists so that flow stays a fallback.
- Do not read an empty `assets: []` from `GET /api/albums/<id>` as an empty album; Immich
  3.x omits the list, and members come from metadata search with `albumIds`.
