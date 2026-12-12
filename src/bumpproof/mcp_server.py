"""A read-only MCP server: bumpproof's scan, explain and plan for one repository, offered to any MCP client.

Lesson 09 builds `checked` and `build_server`. The imports below are the ones that code uses.
"""

# ruff: noqa: F401

import asyncio
import json
import sys
import threading
from pathlib import Path
from typing import Annotated, NoReturn

import anthropic
from mcp import Client
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

from bumpproof import plan as plan_module
from bumpproof.config import load_config
from bumpproof.context import build_context
from bumpproof.explain import explain
from bumpproof.guard import untrusted
from bumpproof.index import SECRET_PATTERNS
from bumpproof.llm import create_client
from bumpproof.scan import Finding, ScanError, normalize, scan
from bumpproof.tools import TOOLS


def checked(*args: object, **kwargs: object) -> NoReturn:
    """Withhold a tool output that looks like a secret, else wrap it as untrusted data; lesson 09 replaces this stub."""
    raise NotImplementedError("Lesson 09 builds this")


def build_server(*args: object, **kwargs: object) -> NoReturn:
    """Three read-only tools over one repository; lesson 09 replaces this stub."""
    raise NotImplementedError("Lesson 09 builds this")


# Ready-made in the starter from here on: a stand-in client for the live step.


def text_of(result: CallToolResult) -> str:
    """The text blocks of a tool result, joined."""
    return "".join(block.text for block in result.content if isinstance(block, TextContent))


async def demo(repo: Path) -> None:
    """Play the client's part in memory: list the tools, scan, then explain the first finding (one paid call)."""
    async with Client(build_server(repo, create_client())) as client:
        for tool in (await client.list_tools()).tools:
            hint = tool.annotations.read_only_hint if tool.annotations else None
            print(f"tool {tool.name}: read_only_hint={hint}")
        scanned = await client.call_tool("scan_dependencies", {})
        if scanned.is_error:
            sys.exit(text_of(scanned))
        found = json.loads(json.loads(text_of(scanned))["untrusted_data"])
        print(f"scan_dependencies: {len(found)} findings")
        if found:
            explained = await client.call_tool("explain_finding", {"finding_id": found[0]["id"]})
            shown = text_of(explained) if explained.is_error else json.loads(text_of(explained))["untrusted_data"]
            print(f"explain_finding {found[0]['id']}: {shown}")


if __name__ == "__main__":
    asyncio.run(demo(Path(sys.argv[1])))
