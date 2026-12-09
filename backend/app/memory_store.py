"""Persistent inspectable memory (MEMORY.md, GOALS.md) and SQLite history/alerts store."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite


class MemoryStore:
    """Stores memories and goals in both SQLite and inspectable Markdown files."""

    def __init__(self, db_path: Path, memory_file: Path, goals_file: Path) -> None:
        self.db_path = db_path
        self.memory_file = memory_file
        self.goals_file = goals_file

    async def init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.db_path) as db:
            await db.executescript(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS goals (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    details TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    role TEXT NOT NULL,
                    text TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'watch',
                    audio_url TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS alerts (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'info',
                    read INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_log (
                    id TEXT PRIMARY KEY,
                    tool_name TEXT NOT NULL,
                    args_json TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    result_summary TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            await db.commit()
        await self._sync_markdown_files()

    async def _sync_markdown_files(self) -> None:
        memories = await self.list_memories()
        mem_lines = [
            "# MEMORY.md",
            "",
            "_Inspectable long-term memory used by your personal Muse agent._",
            "",
        ]
        if not memories:
            mem_lines.append("- _(No memories saved yet)_")
        else:
            for item in memories:
                mem_lines.append(f"- **[{item['category']}]** {item['content']} _(id: `{item['id']}`)_")
        self.memory_file.write_text("\n".join(mem_lines) + "\n", encoding="utf-8")

        goals = await self.list_goals()
        goal_lines = [
            "# GOALS.md",
            "",
            "_Active and completed goals tracked by your personal Muse agent._",
            "",
        ]
        if not goals:
            goal_lines.append("- _(No goals saved yet)_")
        else:
            for g in goals:
                checkbox = "x" if g["status"] == "completed" else " "
                details = f" — {g['details']}" if g["details"] else ""
                goal_lines.append(
                    f"- [{checkbox}] **{g['title']}**{details} _({g['status']}, id: `{g['id']}`)_"
                )
        self.goals_file.write_text("\n".join(goal_lines) + "\n", encoding="utf-8")

    # --- Memories ---
    async def save_memory(self, content: str, category: str = "general") -> dict[str, Any]:
        mem_id = uuid.uuid4().hex[:8]
        now = datetime.now(timezone.utc).isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO memories (id, category, content, created_at) VALUES (?, ?, ?, ?)",
                (mem_id, category.strip() or "general", content.strip(), now),
            )
            await db.commit()
        await self._sync_markdown_files()
        return {"id": mem_id, "category": category, "content": content.strip(), "created_at": now}

    async def list_memories(self) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT id, category, content, created_at FROM memories ORDER BY created_at DESC")
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

    async def forget_memory(self, query_or_id: str) -> int:
        token = query_or_id.strip()
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                "DELETE FROM memories WHERE id = ? OR LOWER(content) LIKE ? OR LOWER(category) LIKE ?",
                (token, f"%{token.lower()}%", f"%{token.lower()}%"),
            )
            deleted = cur.rowcount or 0
            await db.commit()
        await self._sync_markdown_files()
        return deleted

    def read_memory_markdown(self) -> str:
        return self.memory_file.read_text(encoding="utf-8") if self.memory_file.exists() else ""

    # --- Goals ---
    async def add_goal(self, title: str, details: str = "") -> dict[str, Any]:
        goal_id = uuid.uuid4().hex[:8]
        now = datetime.now(timezone.utc).isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO goals (id, title, details, status, updated_at) VALUES (?, ?, ?, 'active', ?)",
                (goal_id, title.strip(), details.strip(), now),
            )
            await db.commit()
        await self._sync_markdown_files()
        return {
            "id": goal_id,
            "title": title.strip(),
            "details": details.strip(),
            "status": "active",
            "updated_at": now,
        }

    async def update_goal(self, goal_id: str, status: str | None = None, details: str | None = None) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM goals WHERE id = ?", (goal_id,))
            row = await cur.fetchone()
            if not row:
                return False
            new_status = status or row["status"]
            new_details = details if details is not None else row["details"]
            await db.execute(
                "UPDATE goals SET status = ?, details = ?, updated_at = ? WHERE id = ?",
                (new_status, new_details, now, goal_id),
            )
            await db.commit()
        await self._sync_markdown_files()
        return True

    async def delete_goal(self, goal_id: str) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute("DELETE FROM goals WHERE id = ?", (goal_id,))
            deleted = (cur.rowcount or 0) > 0
            await db.commit()
        await self._sync_markdown_files()
        return deleted

    async def list_goals(self) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT id, title, details, status, updated_at FROM goals ORDER BY updated_at DESC")
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

    def read_goals_markdown(self) -> str:
        return self.goals_file.read_text(encoding="utf-8") if self.goals_file.exists() else ""

    # --- Conversation History ---
    async def add_message(
        self, role: str, text: str, source: str = "watch", audio_url: str | None = None
    ) -> dict[str, Any]:
        msg_id = uuid.uuid4().hex[:10]
        now = datetime.now(timezone.utc).isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO messages (id, role, text, source, audio_url, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (msg_id, role, text, source, audio_url, now),
            )
            await db.commit()
        return {
            "id": msg_id,
            "role": role,
            "text": text,
            "source": source,
            "audio_url": audio_url,
            "created_at": now,
        }

    async def get_recent_messages(self, limit: int = 20) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT id, role, text, source, audio_url, created_at FROM messages ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
            rows = [dict(r) for r in await cur.fetchall()]
            rows.reverse()
            return rows

    # --- Proactive Alerts ---
    async def add_alert(self, title: str, body: str, kind: str = "info") -> dict[str, Any]:
        alert_id = uuid.uuid4().hex[:8]
        now = datetime.now(timezone.utc).isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO alerts (id, title, body, kind, read, created_at) VALUES (?, ?, ?, ?, 0, ?)",
                (alert_id, title, body, kind, now),
            )
            await db.commit()
        return {
            "id": alert_id,
            "title": title,
            "body": body,
            "kind": kind,
            "read": False,
            "created_at": now,
        }

    async def list_alerts(self, limit: int = 30) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT id, title, body, kind, read, created_at FROM alerts ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
            return [
                {**dict(r), "read": bool(r["read"])}
                for r in await cur.fetchall()
            ]

    async def mark_alert_read(self, alert_id: str) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute("UPDATE alerts SET read = 1 WHERE id = ?", (alert_id,))
            await db.commit()
            return (cur.rowcount or 0) > 0

    # --- Audit Log ---
    async def log_audit(
        self, tool_name: str, args: dict[str, Any], decision: str, result_summary: str
    ) -> None:
        audit_id = uuid.uuid4().hex[:10]
        now = datetime.now(timezone.utc).isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO audit_log (id, tool_name, args_json, decision, result_summary, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (audit_id, tool_name, json.dumps(args)[:1000], decision, result_summary[:500], now),
            )
            await db.commit()

    async def list_audit(self, limit: int = 40) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT id, tool_name, args_json, decision, result_summary, created_at "
                "FROM audit_log ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
            return [dict(r) for r in await cur.fetchall()]
