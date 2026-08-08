from __future__ import annotations

from typing import Any

from .session import McpSession


async def list_resources(session: McpSession) -> list[dict[str, Any]]:
    return await session.list_resources()


async def list_templates(session: McpSession) -> list[dict[str, Any]]:
    return await session.list_resource_templates()


async def read_resource(session: McpSession, uri: str) -> Any:
    return await session.read_resource(uri)
