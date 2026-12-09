"""Unified ToolRegistry mapping all WatchMuse connectors to Gemini FunctionDeclarations."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ..memory_store import MemoryStore
from ..scheduler import BackgroundCoordinator
from ..sentinel import SentinelGate
from .browser_tool import BrowserTool
from .google_workspace import GoogleWorkspaceTool
from .mac_native import MacNativeTool
from .workspace_tool import WorkspaceTool


ToolHandler = Callable[[dict[str, Any]], Awaitable[Any]]


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: ToolHandler
    approval_summary: Callable[[dict[str, Any]], str] | None = None


class ToolRegistry:
    def __init__(
        self,
        memory: MemoryStore,
        sentinel: SentinelGate,
        scheduler: BackgroundCoordinator,
        browser: BrowserTool,
        workspace: WorkspaceTool,
        gws: GoogleWorkspaceTool,
        mac: MacNativeTool,
    ) -> None:
        self.memory = memory
        self.sentinel = sentinel
        self.scheduler = scheduler
        self.browser = browser
        self.workspace = workspace
        self.gws = gws
        self.mac = mac
        self._tools: dict[str, ToolSpec] = {}
        self._register_builtin_tools()
        self.reload_custom_tools()

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def reload_custom_tools(self) -> None:
        for meta in self.workspace.list_custom_tools():
            tname = f"custom_{meta['name']}"
            raw_name = meta["name"]

            async def _exec(args: dict[str, Any], _n: str = raw_name) -> Any:
                return await self.workspace.execute_custom_tool(_n, args)

            self.register(
                ToolSpec(
                    name=tname,
                    description=f"[Custom tool] {meta.get('description', '')}",
                    parameters=meta.get("parameters", {"type": "object", "properties": {}}),
                    handler=_exec,
                )
            )

    def list_tool_names(self) -> list[str]:
        return sorted(self._tools.keys())

    def gemini_declarations(self) -> list[dict[str, Any]]:
        return [
            {
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.parameters,
            }
            for spec in self._tools.values()
        ]

    async def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        spec = self._tools.get(name)
        if not spec:
            return {"error": f"Unknown tool: {name}"}

        summary = spec.approval_summary(args) if spec.approval_summary else None
        allowed, decision = await self.sentinel.check_or_request_approval(name, args, summary=summary)
        if not allowed:
            await self.memory.log_audit(name, args, decision, "Blocked by Sentinel")
            return {"error": f"Action '{name}' was not approved ({decision}). Tell the user clearly."}

        try:
            result = await spec.handler(args)
            await self.memory.log_audit(name, args, decision, json.dumps(result, default=str)[:400])
            return {"ok": True, "result": result}
        except Exception as exc:
            await self.memory.log_audit(name, args, decision, f"ERROR: {exc}")
            return {"ok": False, "error": str(exc)}

    def _register_builtin_tools(self) -> None:
        # --- Memory & Goals ---
        self.register(
            ToolSpec(
                name="memory_save",
                description="Save an important long-term fact, preference, person, or instruction to MEMORY.md.",
                parameters={
                    "type": "object",
                    "properties": {
                        "content": {"type": "string", "description": "The fact or preference to remember."},
                        "category": {"type": "string", "description": "Category e.g. preference, person, health, work."},
                    },
                    "required": ["content"],
                },
                handler=lambda a: self.memory.save_memory(a["content"], a.get("category", "general")),
            )
        )
        self.register(
            ToolSpec(
                name="memory_forget",
                description="Forget/delete memories matching an ID or keyword from MEMORY.md.",
                parameters={
                    "type": "object",
                    "properties": {"query_or_id": {"type": "string", "description": "Memory ID or topic keyword."}},
                    "required": ["query_or_id"],
                },
                handler=lambda a: self.memory.forget_memory(a["query_or_id"]),
            )
        )
        self.register(
            ToolSpec(
                name="memory_list",
                description="List all saved memories from MEMORY.md.",
                parameters={"type": "object", "properties": {}},
                handler=lambda _: self.memory.list_memories(),
            )
        )
        self.register(
            ToolSpec(
                name="goal_add",
                description="Add a persistent personal goal to GOALS.md.",
                parameters={
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "details": {"type": "string"},
                    },
                    "required": ["title"],
                },
                handler=lambda a: self.memory.add_goal(a["title"], a.get("details", "")),
            )
        )
        self.register(
            ToolSpec(
                name="goal_update",
                description="Update a goal's status ('active', 'paused', 'completed') or details.",
                parameters={
                    "type": "object",
                    "properties": {
                        "goal_id": {"type": "string"},
                        "status": {"type": "string"},
                        "details": {"type": "string"},
                    },
                    "required": ["goal_id"],
                },
                handler=lambda a: self.memory.update_goal(a["goal_id"], a.get("status"), a.get("details")),
            )
        )
        self.register(
            ToolSpec(
                name="goal_list",
                description="List all goals in GOALS.md.",
                parameters={"type": "object", "properties": {}},
                handler=lambda _: self.memory.list_goals(),
            )
        )

        # --- Background Tasks & Proactive Monitors ---
        self.register(
            ToolSpec(
                name="start_background_task",
                description="Spawn an autonomous background task that continues after the Watch closes and sends an alert when done.",
                parameters={
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Short human-readable task title."},
                        "prompt": {"type": "string", "description": "Detailed instructions for the background agent."},
                    },
                    "required": ["title", "prompt"],
                },
                handler=lambda a: self.scheduler.spawn_task(a["title"], a["prompt"]),
            )
        )
        self.register(
            ToolSpec(
                name="schedule_monitor",
                description="Schedule a recurring proactive monitor (interval in minutes OR 5-field cron expression) that alerts the Watch when triggered.",
                parameters={
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Monitor name, e.g. 'Morning Rain Alert' or 'Flight Price Watch'."},
                        "prompt": {"type": "string", "description": "What to check on every run."},
                        "interval_minutes": {"type": "integer", "description": "Run every N minutes (if not using cron)."},
                        "cron_expression": {"type": "string", "description": "Optional 5-field crontab e.g. '0 8 * * *'."},
                    },
                    "required": ["name", "prompt"],
                },
                handler=lambda a: self.scheduler.schedule_monitor(
                    a["name"], a["prompt"], a.get("interval_minutes"), a.get("cron_expression")
                ),
            )
        )
        self.register(
            ToolSpec(
                name="list_monitors",
                description="List all active scheduled proactive monitors.",
                parameters={"type": "object", "properties": {}},
                handler=lambda _: _async_return(self.scheduler.list_monitors()),
            )
        )
        self.register(
            ToolSpec(
                name="cancel_monitor",
                description="Cancel a scheduled monitor by ID.",
                parameters={
                    "type": "object",
                    "properties": {"monitor_id": {"type": "string"}},
                    "required": ["monitor_id"],
                },
                handler=lambda a: self.scheduler.cancel_monitor(a["monitor_id"]),
            )
        )

        # --- Web Browser (Playwright) ---
        self.register(
            ToolSpec(
                name="browser_navigate",
                description="Open a URL in the agent's Playwright browser and return the page title and readable text.",
                parameters={
                    "type": "object",
                    "properties": {"url": {"type": "string"}},
                    "required": ["url"],
                },
                handler=lambda a: self.browser.navigate(a["url"]),
            )
        )
        self.register(
            ToolSpec(
                name="browser_snapshot",
                description="Capture the current Playwright browser page text, interactive elements, and screenshot.",
                parameters={"type": "object", "properties": {}},
                handler=lambda _: self.browser.snapshot(),
            )
        )
        self.register(
            ToolSpec(
                name="browser_click",
                description="Click an element by CSS selector in the browser (requires approval by default).",
                parameters={
                    "type": "object",
                    "properties": {"selector": {"type": "string"}},
                    "required": ["selector"],
                },
                handler=lambda a: self.browser.click(a["selector"]),
                approval_summary=lambda a: f"Click '{a.get('selector')}' in browser?",
            )
        )
        self.register(
            ToolSpec(
                name="browser_fill",
                description="Fill a form input by CSS selector in the browser (requires approval by default).",
                parameters={
                    "type": "object",
                    "properties": {
                        "selector": {"type": "string"},
                        "value": {"type": "string"},
                        "press_enter": {"type": "boolean"},
                    },
                    "required": ["selector", "value"],
                },
                handler=lambda a: self.browser.fill(a["selector"], a["value"], bool(a.get("press_enter", False))),
                approval_summary=lambda a: f"Type into '{a.get('selector')}' in browser?",
            )
        )

        # --- Sandboxed Computer Workspace & Self-Built Custom Tools ---
        self.register(
            ToolSpec(
                name="workspace_list_files",
                description="List files inside the agent's sandboxed workspace directory.",
                parameters={
                    "type": "object",
                    "properties": {"subdir": {"type": "string"}},
                },
                handler=lambda a: _async_return(self.workspace.list_files(a.get("subdir", ""))),
            )
        )
        self.register(
            ToolSpec(
                name="workspace_read_file",
                description="Read a text file inside the sandboxed workspace.",
                parameters={
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
                handler=lambda a: _async_return(self.workspace.read_file(a["path"])),
            )
        )
        self.register(
            ToolSpec(
                name="workspace_write_file",
                description="Create or overwrite a file inside the sandboxed workspace.",
                parameters={
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["path", "content"],
                },
                handler=lambda a: _async_return(self.workspace.write_file(a["path"], a["content"])),
            )
        )
        self.register(
            ToolSpec(
                name="run_python_script",
                description="Run a Python script inside the sandboxed workspace (gated by Sentinel approval).",
                parameters={
                    "type": "object",
                    "properties": {"code": {"type": "string"}},
                    "required": ["code"],
                },
                handler=lambda a: self.workspace.run_python(a["code"]),
                approval_summary=lambda a: f"Run Python script ({len(a.get('code', ''))} chars) in workspace?",
            )
        )
        self.register(
            ToolSpec(
                name="create_custom_tool",
                description="Build and register a new reusable Python tool (must define `def run(**kwargs):`) for yourself.",
                parameters={
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Lowercase snake_case tool name."},
                        "description": {"type": "string"},
                        "python_code": {"type": "string", "description": "Python module defining `def run(**kwargs):`."},
                    },
                    "required": ["name", "description", "python_code"],
                },
                handler=self._handle_create_custom_tool,
                approval_summary=lambda a: f"Create custom tool '{a.get('name')}'?",
            )
        )

        # --- Google Workspace (Gmail & Google Calendar) ---
        self.register(
            ToolSpec(
                name="gmail_search",
                description="Search Gmail messages using Gmail search syntax (e.g. 'is:unread', 'from:boss').",
                parameters={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "max_results": {"type": "integer"},
                    },
                },
                handler=lambda a: asyncio.to_thread(
                    self.gws.gmail_search, a.get("query", "is:unread"), int(a.get("max_results", 8))
                ),
            )
        )
        self.register(
            ToolSpec(
                name="gmail_read",
                description="Read the full body of a Gmail message by message_id.",
                parameters={
                    "type": "object",
                    "properties": {"message_id": {"type": "string"}},
                    "required": ["message_id"],
                },
                handler=lambda a: asyncio.to_thread(self.gws.gmail_read, a["message_id"]),
            )
        )
        self.register(
            ToolSpec(
                name="gmail_draft",
                description="Create a Gmail draft (safe, does not send).",
                parameters={
                    "type": "object",
                    "properties": {
                        "to": {"type": "string"},
                        "subject": {"type": "string"},
                        "body": {"type": "string"},
                    },
                    "required": ["to", "subject", "body"],
                },
                handler=lambda a: asyncio.to_thread(self.gws.gmail_draft, a["to"], a["subject"], a["body"]),
            )
        )
        self.register(
            ToolSpec(
                name="gmail_send",
                description="Send an email via Gmail (requires Sentinel approval by default).",
                parameters={
                    "type": "object",
                    "properties": {
                        "to": {"type": "string"},
                        "subject": {"type": "string"},
                        "body": {"type": "string"},
                    },
                    "required": ["to", "subject", "body"],
                },
                handler=lambda a: asyncio.to_thread(self.gws.gmail_send, a["to"], a["subject"], a["body"]),
                approval_summary=lambda a: f"Send email to {a.get('to')}: '{a.get('subject')}'?",
            )
        )
        self.register(
            ToolSpec(
                name="gcal_list_events",
                description="List upcoming Google Calendar events.",
                parameters={
                    "type": "object",
                    "properties": {"max_results": {"type": "integer"}},
                },
                handler=lambda a: asyncio.to_thread(self.gws.gcal_list_events, int(a.get("max_results", 10))),
            )
        )
        self.register(
            ToolSpec(
                name="gcal_create_event",
                description="Create a Google Calendar event (ISO 8601 start/end times, requires Sentinel approval).",
                parameters={
                    "type": "object",
                    "properties": {
                        "summary": {"type": "string"},
                        "start_iso": {"type": "string"},
                        "end_iso": {"type": "string"},
                        "description": {"type": "string"},
                    },
                    "required": ["summary", "start_iso", "end_iso"],
                },
                handler=lambda a: asyncio.to_thread(
                    self.gws.gcal_create_event,
                    a["summary"],
                    a["start_iso"],
                    a["end_iso"],
                    a.get("description", ""),
                ),
                approval_summary=lambda a: f"Create Google Calendar event '{a.get('summary')}'?",
            )
        )

        # --- Mac-Native Apps (Notes, Reminders, Calendar, Messages) ---
        self.register(
            ToolSpec(
                name="mac_notes_list",
                description="List recent Apple Notes titles on the host Mac.",
                parameters={"type": "object", "properties": {"limit": {"type": "integer"}}},
                handler=lambda a: self.mac.notes_list(int(a.get("limit", 10))),
            )
        )
        self.register(
            ToolSpec(
                name="mac_notes_create",
                description="Create a new Apple Note on the host Mac.",
                parameters={
                    "type": "object",
                    "properties": {"title": {"type": "string"}, "body": {"type": "string"}},
                    "required": ["title", "body"],
                },
                handler=lambda a: self.mac.notes_create(a["title"], a["body"]),
            )
        )
        self.register(
            ToolSpec(
                name="mac_reminders_list",
                description="List open Apple Reminders on the host Mac.",
                parameters={"type": "object", "properties": {"limit": {"type": "integer"}}},
                handler=lambda a: self.mac.reminders_list(int(a.get("limit", 15))),
            )
        )
        self.register(
            ToolSpec(
                name="mac_reminders_add",
                description="Add a new item to Apple Reminders on the host Mac.",
                parameters={
                    "type": "object",
                    "properties": {"title": {"type": "string"}, "notes": {"type": "string"}},
                    "required": ["title"],
                },
                handler=lambda a: self.mac.reminders_add(a["title"], a.get("notes", "")),
            )
        )
        self.register(
            ToolSpec(
                name="mac_calendar_today",
                description="List today's events from Apple Calendar on the host Mac.",
                parameters={"type": "object", "properties": {}},
                handler=lambda _: self.mac.calendar_today(),
            )
        )
        self.register(
            ToolSpec(
                name="mac_messages_send",
                description="Send an iMessage via Apple Messages on the host Mac (requires Sentinel approval).",
                parameters={
                    "type": "object",
                    "properties": {
                        "recipient": {"type": "string", "description": "Phone number or Apple ID email."},
                        "text": {"type": "string"},
                    },
                    "required": ["recipient", "text"],
                },
                handler=lambda a: self.mac.messages_send(a["recipient"], a["text"]),
                approval_summary=lambda a: f"Send iMessage to {a.get('recipient')}: '{str(a.get('text', ''))[:50]}'?",
            )
        )

    async def _handle_create_custom_tool(self, args: dict[str, Any]) -> dict[str, Any]:
        created = self.workspace.create_custom_tool(
            name=args["name"],
            description=args["description"],
            python_code=args["python_code"],
        )
        self.reload_custom_tools()
        return created


async def _async_return(value: Any) -> Any:
    return value
