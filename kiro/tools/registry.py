"""All tools KIRO can use (the MCP-style tool registry from blueprint section 07)."""
from . import browser, code, desktop, filesystem, memory_tools, preview, terminal
from .base import Tool

WEB_TOOLS = [
    {"type": "web_search_20260318", "name": "web_search"},
    {"type": "web_fetch_20260318", "name": "web_fetch"},
]


class Registry:
    def __init__(self, extra: list[Tool] | None = None):
        self.tools: dict[str, Tool] = {}
        for group in (filesystem.TOOLS, preview.TOOLS, code.TOOLS, terminal.TOOLS, desktop.TOOLS, browser.TOOLS, memory_tools.TOOLS,
                      extra or []):
            for t in group:
                self.tools[t.name] = t

    def get(self, name: str) -> Tool | None:
        return self.tools.get(name)

    def tool_list(self) -> list[Tool]:
        """All tools in a fixed order (sorted by name)."""
        return [self.tools[n] for n in sorted(self.tools)]

    def api_tools(self, web: bool = True) -> list[dict]:
        # Sorted, fixed order keeps the prompt cache stable.
        defs = [self.tools[n].api_definition() for n in sorted(self.tools)]
        return defs + (WEB_TOOLS if web else [])
