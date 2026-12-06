"""immich plugin — give the agent a callable surface on the local Immich server.

Six tools over Immich's REST API using one persistent key (IMMICH_API_KEY in .env), so
imports no longer need a temporary row inserted into the Postgres api_key table.
"""

from __future__ import annotations

import logging
from pathlib import Path

from . import tools

logger = logging.getLogger(__name__)

SKILL_PATH = Path(__file__).parent / "skills" / "immich" / "SKILL.md"

_TOOLS = (
    ("immich_status", tools.STATUS_SCHEMA, tools.handle_immich_status, "🟢"),
    ("immich_albums", tools.ALBUMS_SCHEMA, tools.handle_immich_albums, "🖼️"),
    ("immich_search", tools.SEARCH_SCHEMA, tools.handle_immich_search, "🔎"),
    ("immich_people", tools.PEOPLE_SCHEMA, tools.handle_immich_people, "🙂"),
    ("immich_upload", tools.UPLOAD_SCHEMA, tools.handle_immich_upload, "⬆️"),
    ("immich_download", tools.DOWNLOAD_SCHEMA, tools.handle_immich_download, "⬇️"),
)

TOOLSET = "immich"


def register(ctx) -> None:
    for name, schema, handler, emoji in _TOOLS:
        ctx.register_tool(
            name=name,
            toolset=TOOLSET,
            schema=schema,
            handler=handler,
            emoji=emoji,
        )
    logger.debug("immich plugin registered %d tools", len(_TOOLS))
    if SKILL_PATH.is_file():
        ctx.register_skill(
            "immich",
            SKILL_PATH,
            description="Use when searching, uploading to, or managing the local Immich "
                        "photo server.",
        )
    else:
        logger.warning("immich plugin: skill missing at %s", SKILL_PATH)
