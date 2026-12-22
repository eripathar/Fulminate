from __future__ import annotations

from typing import Any, Protocol


class OutboundMcpProvider(Protocol):
    async def list_tools(self) -> list[dict[str, Any]]: ...
    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]: ...


class ReviewedOutboundMcpProvider:
    def __init__(self, client, *, allowed_tools: tuple[str, ...]) -> None:
        self.client = client
        self.allowed_tools = frozenset(allowed_tools)

    async def list_tools(self) -> list[dict[str, Any]]:
        tools = await self.client.list_tools()
        return [tool for tool in tools if str(tool.get("name", "")) in self.allowed_tools]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name not in self.allowed_tools:
            raise ValueError("Outbound MCP tool is not in the reviewed allowlist.")
        return await self.client.call_tool(name, arguments)
