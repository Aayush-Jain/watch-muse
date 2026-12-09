"""Mac-native app connectors (Apple Notes, Reminders, Calendar, Messages) via osascript."""

from __future__ import annotations

import asyncio
import platform
from typing import Any


def _escape_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class MacNativeTool:
    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self.is_macos = platform.system() == "Darwin"

    async def _run_osascript(self, script: str) -> str:
        if not self.enabled:
            raise RuntimeError("Mac-native connector is disabled in .env (ENABLE_MAC_NATIVE=false).")
        if not self.is_macos:
            raise RuntimeError(
                f"Mac-native apps only run when the WatchMuse server is hosted on macOS (current OS: {platform.system()})."
            )
        proc = await asyncio.create_subprocess_exec(
            "osascript",
            "-e",
            script,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=15)
        if proc.returncode != 0:
            raise RuntimeError(stderr.decode("utf-8", errors="replace").strip() or "AppleScript failed")
        return stdout.decode("utf-8", errors="replace").strip()

    async def notes_list(self, limit: int = 10) -> dict[str, Any]:
        script = f"""
        tell application "Notes"
            set outList to {{}}
            set nCount to count of notes
            if nCount > {int(limit)} then set nCount to {int(limit)}
            repeat with i from 1 to nCount
                set end of outList to (name of note i)
            end repeat
            set AppleScript's text item delimiters to " || "
            return outList as text
        end tell
        """
        raw = await self._run_osascript(script)
        notes = [n.strip() for n in raw.split("||") if n.strip()]
        return {"notes": notes}

    async def notes_create(self, title: str, body: str) -> dict[str, Any]:
        safe_title = _escape_applescript(title)
        safe_body = _escape_applescript(body)
        script = f"""
        tell application "Notes"
            make new note at folder "Notes" with properties {{name:"{safe_title}", body:"<h1>{safe_title}</h1><p>{safe_body}</p>"}}
        end tell
        """
        await self._run_osascript(script)
        return {"status": "created", "title": title}

    async def reminders_list(self, limit: int = 15) -> dict[str, Any]:
        script = f"""
        tell application "Reminders"
            set openItems to (name of reminders whose completed is false)
            set outList to {{}}
            set maxN to count of openItems
            if maxN > {int(limit)} then set maxN to {int(limit)}
            repeat with i from 1 to maxN
                set end of outList to (item i of openItems)
            end repeat
            set AppleScript's text item delimiters to " || "
            return outList as text
        end tell
        """
        raw = await self._run_osascript(script)
        items = [r.strip() for r in raw.split("||") if r.strip()]
        return {"reminders": items}

    async def reminders_add(self, title: str, notes: str = "") -> dict[str, Any]:
        safe_title = _escape_applescript(title)
        safe_notes = _escape_applescript(notes)
        script = f"""
        tell application "Reminders"
            make new reminder with properties {{name:"{safe_title}", body:"{safe_notes}"}}
        end tell
        """
        await self._run_osascript(script)
        return {"status": "created", "title": title}

    async def calendar_today(self) -> dict[str, Any]:
        script = """
        set todayStart to current date
        set time of todayStart to 0
        set todayEnd to todayStart + (24 * 60 * 60)
        tell application "Calendar"
            set outList to {}
            repeat with cal in calendars
                set evs to (every event of cal whose start date >= todayStart and start date < todayEnd)
                repeat with ev in evs
                    set end of outList to (summary of ev) & " @ " & (time string of (start date of ev))
                end repeat
            end repeat
            set AppleScript's text item delimiters to " || "
            return outList as text
        end tell
        """
        raw = await self._run_osascript(script)
        events = [e.strip() for e in raw.split("||") if e.strip()]
        return {"events_today": events}

    async def messages_send(self, recipient: str, text: str) -> dict[str, Any]:
        safe_recipient = _escape_applescript(recipient)
        safe_text = _escape_applescript(text)
        script = f"""
        tell application "Messages"
            set targetService to 1st account whose service type = iMessage
            set targetBuddy to participant "{safe_recipient}" of targetService
            send "{safe_text}" to targetBuddy
        end tell
        """
        await self._run_osascript(script)
        return {"status": "sent", "recipient": recipient}
