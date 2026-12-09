"""Sentinel permission & interactive approval gate (inspired by Meta Muse Sentinel)."""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from .ws_hub import WebSocketHub

PolicyDecision = Literal["auto", "ask", "deny"]

DEFAULT_POLICIES: dict[str, PolicyDecision] = {
    # Read-only & safe memory/goal tools
    "memory_save": "auto",
    "memory_forget": "auto",
    "memory_list": "auto",
    "goal_add": "auto",
    "goal_update": "auto",
    "goal_list": "auto",
    "start_background_task": "auto",
    "schedule_monitor": "auto",
    "list_monitors": "auto",
    "cancel_monitor": "auto",
    # Browser read vs interactive actions
    "browser_navigate": "auto",
    "browser_snapshot": "auto",
    "browser_click": "ask",
    "browser_fill": "ask",
    # Sandboxed workspace
    "workspace_list_files": "auto",
    "workspace_read_file": "auto",
    "workspace_write_file": "auto",
    "run_python_script": "ask",
    "create_custom_tool": "ask",
    # Google Workspace
    "gmail_search": "auto",
    "gmail_read": "auto",
    "gmail_draft": "auto",
    "gmail_send": "ask",
    "gcal_list_events": "auto",
    "gcal_create_event": "ask",
    # Mac-native apps
    "mac_notes_list": "auto",
    "mac_notes_create": "auto",
    "mac_reminders_list": "auto",
    "mac_reminders_add": "auto",
    "mac_calendar_today": "auto",
    "mac_messages_send": "ask",
}


@dataclass
class PendingApproval:
    id: str
    tool_name: str
    summary: str
    args: dict[str, Any]
    created_at: str
    status: str = "pending"  # pending | approved | denied | timed_out
    _event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tool_name": self.tool_name,
            "summary": self.summary,
            "args": self.args,
            "created_at": self.created_at,
            "status": self.status,
        }


class SentinelGate:
    """Enforces per-tool permissions and pushes live Approve/Deny requests to the Watch SE."""

    def __init__(self, permissions_file: Path, ws_hub: WebSocketHub, timeout_seconds: float = 180.0) -> None:
        self.permissions_file = permissions_file
        self.ws_hub = ws_hub
        self.timeout_seconds = timeout_seconds
        self._policies: dict[str, PolicyDecision] = dict(DEFAULT_POLICIES)
        self._pending: dict[str, PendingApproval] = {}
        self._load_policies()

    def _load_policies(self) -> None:
        if self.permissions_file.exists():
            try:
                saved = json.loads(self.permissions_file.read_text(encoding="utf-8"))
                for k, v in saved.items():
                    if v in ("auto", "ask", "deny"):
                        self._policies[k] = v
            except Exception:
                pass
        else:
            self._save_policies()

    def _save_policies(self) -> None:
        self.permissions_file.parent.mkdir(parents=True, exist_ok=True)
        self.permissions_file.write_text(json.dumps(self._policies, indent=2) + "\n", encoding="utf-8")

    def get_policies(self) -> dict[str, PolicyDecision]:
        return dict(self._policies)

    def set_policy(self, tool_name: str, decision: PolicyDecision) -> dict[str, PolicyDecision]:
        self._policies[tool_name] = decision
        self._save_policies()
        return self.get_policies()

    def policy_for(self, tool_name: str) -> PolicyDecision:
        return self._policies.get(tool_name, "ask")

    def list_pending(self) -> list[dict[str, Any]]:
        return [p.to_dict() for p in self._pending.values() if p.status == "pending"]

    async def check_or_request_approval(
        self, tool_name: str, args: dict[str, Any], summary: str | None = None
    ) -> tuple[bool, str]:
        policy = self.policy_for(tool_name)
        if policy == "auto":
            return True, "auto"
        if policy == "deny":
            return False, "denied_by_policy"

        approval_id = uuid.uuid4().hex[:8]
        human_summary = summary or f"Allow {tool_name}({', '.join(f'{k}={str(v)[:40]}' for k, v in args.items())})?"
        req = PendingApproval(
            id=approval_id,
            tool_name=tool_name,
            summary=human_summary,
            args=args,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self._pending[approval_id] = req

        await self.ws_hub.set_avatar_state("approval", f"Approve {tool_name}?")
        await self.ws_hub.broadcast("approval_requested", {"approval": req.to_dict()})

        try:
            await asyncio.wait_for(req._event.wait(), timeout=self.timeout_seconds)
        except asyncio.TimeoutError:
            req.status = "timed_out"
            await self.ws_hub.broadcast("approval_resolved", {"approval": req.to_dict()})
            return False, "timed_out"

        return req.status == "approved", req.status

    async def resolve(self, approval_id: str, approved: bool) -> dict[str, Any] | None:
        req = self._pending.get(approval_id)
        if not req or req.status != "pending":
            return None
        req.status = "approved" if approved else "denied"
        req._event.set()
        await self.ws_hub.broadcast("approval_resolved", {"approval": req.to_dict()})
        return req.to_dict()
