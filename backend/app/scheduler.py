"""Background task queue and scheduled proactive monitors (APScheduler)."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from .memory_store import MemoryStore
from .ws_hub import WebSocketHub


AgentRunner = Callable[[str, str], Awaitable[str]]


@dataclass
class BackgroundTaskRecord:
    id: str
    title: str
    prompt: str
    status: str  # running | completed | failed
    result: str
    created_at: str
    finished_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "prompt": self.prompt,
            "status": self.status,
            "result": self.result,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
        }


@dataclass
class MonitorRecord:
    id: str
    name: str
    prompt: str
    schedule_type: str  # interval | cron
    schedule_expr: str
    active: bool
    last_run_at: str | None = None
    last_result: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "prompt": self.prompt,
            "schedule_type": self.schedule_type,
            "schedule_expr": self.schedule_expr,
            "active": self.active,
            "last_run_at": self.last_run_at,
            "last_result": self.last_result,
        }


class BackgroundCoordinator:
    """Runs long-running tasks and recurring monitors independently of the Watch screen."""

    def __init__(self, memory: MemoryStore, ws_hub: WebSocketHub) -> None:
        self.memory = memory
        self.ws_hub = ws_hub
        self.scheduler = AsyncIOScheduler()
        self._tasks: dict[str, BackgroundTaskRecord] = {}
        self._monitors: dict[str, MonitorRecord] = {}
        self._agent_runner: AgentRunner | None = None
        self._started = False

    def set_agent_runner(self, runner: AgentRunner) -> None:
        self._agent_runner = runner

    def start(self) -> None:
        if not self._started:
            self.scheduler.start()
            self._started = True

    def shutdown(self) -> None:
        if self._started:
            self.scheduler.shutdown(wait=False)
            self._started = False

    def list_tasks(self) -> list[dict[str, Any]]:
        return [t.to_dict() for t in reversed(list(self._tasks.values()))]

    def list_monitors(self) -> list[dict[str, Any]]:
        return [m.to_dict() for m in self._monitors.values()]

    async def spawn_task(self, title: str, prompt: str) -> dict[str, Any]:
        task_id = uuid.uuid4().hex[:8]
        record = BackgroundTaskRecord(
            id=task_id,
            title=title,
            prompt=prompt,
            status="running",
            result="Working in background...",
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self._tasks[task_id] = record
        await self.ws_hub.broadcast("task_updated", {"task": record.to_dict()})

        asyncio.create_task(self._execute_background_task(record))
        return record.to_dict()

    async def _execute_background_task(self, record: BackgroundTaskRecord) -> None:
        try:
            if not self._agent_runner:
                raise RuntimeError("Agent runner is not attached.")
            output = await self._agent_runner(record.prompt, f"background:{record.id}")
            record.status = "completed"
            record.result = output
            record.finished_at = datetime.now(timezone.utc).isoformat()
            alert = await self.memory.add_alert(
                title=f"Done: {record.title}",
                body=output[:400],
                kind="task_done",
            )
            await self.ws_hub.broadcast("task_updated", {"task": record.to_dict()})
            await self.ws_hub.broadcast("alert", {"alert": alert})
        except Exception as exc:
            record.status = "failed"
            record.result = f"Error: {exc}"
            record.finished_at = datetime.now(timezone.utc).isoformat()
            alert = await self.memory.add_alert(
                title=f"Task failed: {record.title}",
                body=str(exc)[:300],
                kind="error",
            )
            await self.ws_hub.broadcast("task_updated", {"task": record.to_dict()})
            await self.ws_hub.broadcast("alert", {"alert": alert})

    async def schedule_monitor(
        self,
        name: str,
        prompt: str,
        interval_minutes: int | None = None,
        cron_expression: str | None = None,
    ) -> dict[str, Any]:
        monitor_id = uuid.uuid4().hex[:8]
        if cron_expression:
            trigger = CronTrigger.from_crontab(cron_expression)
            sched_type = "cron"
            sched_expr = cron_expression
        else:
            mins = max(1, int(interval_minutes or 60))
            trigger = IntervalTrigger(minutes=mins)
            sched_type = "interval"
            sched_expr = f"every {mins}m"

        record = MonitorRecord(
            id=monitor_id,
            name=name,
            prompt=prompt,
            schedule_type=sched_type,
            schedule_expr=sched_expr,
            active=True,
        )
        self._monitors[monitor_id] = record
        self.start()
        self.scheduler.add_job(
            self._run_monitor,
            trigger=trigger,
            id=monitor_id,
            args=[monitor_id],
            replace_existing=True,
        )
        await self.ws_hub.broadcast("monitors_updated", {"monitors": self.list_monitors()})
        return record.to_dict()

    async def _run_monitor(self, monitor_id: str) -> None:
        record = self._monitors.get(monitor_id)
        if not record or not record.active or not self._agent_runner:
            return
        try:
            prompt = (
                f"[Scheduled Monitor '{record.name}'] {record.prompt}\n"
                "If nothing notable or actionable changed, reply starting with 'NO_ALERT:'. "
                "Otherwise give a crisp alert summary for the user's Apple Watch."
            )
            result = await self._agent_runner(prompt, f"monitor:{monitor_id}")
            record.last_run_at = datetime.now(timezone.utc).isoformat()
            record.last_result = result
            if not result.strip().upper().startswith("NO_ALERT"):
                alert = await self.memory.add_alert(
                    title=record.name,
                    body=result[:400],
                    kind="proactive",
                )
                await self.ws_hub.broadcast("alert", {"alert": alert})
            await self.ws_hub.broadcast("monitors_updated", {"monitors": self.list_monitors()})
        except Exception as exc:
            record.last_result = f"Monitor error: {exc}"

    async def cancel_monitor(self, monitor_id: str) -> bool:
        record = self._monitors.pop(monitor_id, None)
        if not record:
            return False
        try:
            self.scheduler.remove_job(monitor_id)
        except Exception:
            pass
        await self.ws_hub.broadcast("monitors_updated", {"monitors": self.list_monitors()})
        return True
