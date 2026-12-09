"""Core MuseAgent orchestrator tying Gemini, Memory, Goals, Tools, Sentinel, and Watch UI together."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .config import Settings
from .gemini_service import GeminiService
from .memory_store import MemoryStore
from .scheduler import BackgroundCoordinator
from .tools.registry import ToolRegistry
from .ws_hub import WebSocketHub


class MuseAgent:
    def __init__(
        self,
        settings: Settings,
        gemini: GeminiService,
        memory: MemoryStore,
        tools: ToolRegistry,
        scheduler: BackgroundCoordinator,
        ws_hub: WebSocketHub,
    ) -> None:
        self.settings = settings
        self.gemini = gemini
        self.memory = memory
        self.tools = tools
        self.scheduler = scheduler
        self.ws_hub = ws_hub
        self.scheduler.set_agent_runner(self.run_autonomous_prompt)

    def _build_system_prompt(self, is_watch: bool = True) -> str:
        now_str = datetime.now().strftime("%A, %B %d, %Y %I:%M %p")
        memory_md = self.memory.read_memory_markdown()
        goals_md = self.memory.read_goals_markdown()

        watch_guidance = (
            "The user is speaking to you on their tiny Apple Watch SE screen. "
            "Keep spoken replies crisp, warm, natural, and concise (1–3 sentences unless they ask for detail). "
            "Never use markdown tables or long walls of text in voice replies."
            if is_watch
            else "Keep responses clear, structured, and helpful."
        )

        return f"""You are {self.settings.muse_name}, {self.settings.user_name}'s personal AI agent living on their Apple Watch SE and Mac.
Current local time: {now_str}.

{watch_guidance}

CORE CAPABILITIES (Meta Muse parity):
1. Persistent Memory: Automatically save durable user preferences, people, and facts using `memory_save`, and remove them when asked using `memory_forget`.
2. Long-Term Goals: Track ongoing goals using `goal_add` / `goal_update`.
3. Background Work & Proactive Monitors: For multi-step research or anything that takes time, you can run `start_background_task`. For recurring checks (weather, prices, inbox alerts), use `schedule_monitor`.
4. Web Browser: Use `browser_navigate`, `browser_snapshot`, `browser_click`, and `browser_fill` to browse websites, compare prices, or fill forms.
5. Sandboxed Workspace & Custom Tools: Save notes/scripts in your workspace, run Python (`run_python_script`), or build new reusable tools for yourself (`create_custom_tool`).
6. Google Workspace & Mac Apps: Access Gmail, Google Calendar, Apple Notes, Apple Reminders, Apple Calendar, and Apple Messages.
7. Sentinel Safety: Sensitive actions automatically pause and ask the user to tap Approve/Deny on their Apple Watch. Never bypass or lie about denied actions.

=== CURRENT MEMORY.md ===
{memory_md}

=== CURRENT GOALS.md ===
{goals_md}
"""

    async def handle_text(
        self,
        text: str,
        source: str = "watch",
        generate_audio: bool = True,
    ) -> dict[str, Any]:
        cleaned = text.strip()
        if not cleaned:
            return {"reply": "I didn't catch that. Tap to speak again!", "audio_url": None, "tool_trace": []}

        await self.memory.add_message("user", cleaned, source=source)
        await self.ws_hub.set_avatar_state("thinking", "Thinking...")

        history = await self.memory.get_recent_messages(limit=16)
        # Exclude the user message we just inserted so it isn't duplicated
        if history and history[-1]["role"] == "user" and history[-1]["text"] == cleaned:
            history = history[:-1]

        async def _on_tool(tool_name: str) -> None:
            await self.ws_hub.set_avatar_state("working", f"Using {tool_name}...")

        try:
            reply_text, tool_trace = await self.gemini.run_agent_turn(
                system_prompt=self._build_system_prompt(is_watch=(source == "watch")),
                history=history,
                user_text=cleaned,
                tool_declarations=self.tools.gemini_declarations(),
                tool_executor=self.tools.execute,
                on_tool_start=_on_tool,
            )
        except Exception as exc:
            await self.ws_hub.set_avatar_state("idle", "Ready")
            reply_text = f"I hit a snag: {exc}"
            tool_trace = []

        audio_url: str | None = None
        if generate_audio:
            await self.ws_hub.set_avatar_state("speaking", "Speaking...")
            audio_url = await self.gemini.synthesize_speech(reply_text, self.settings.data_dir / "audio")

        msg = await self.memory.add_message("assistant", reply_text, source=source, audio_url=audio_url)
        await self.ws_hub.broadcast(
            "message",
            {
                "message": msg,
                "tool_trace": tool_trace,
            },
        )
        await self.ws_hub.set_avatar_state("idle", "Ready")

        return {
            "transcript": cleaned,
            "reply": reply_text,
            "audio_url": audio_url,
            "tool_trace": tool_trace,
            "message_id": msg["id"],
        }

    async def handle_voice(self, audio_bytes: bytes, mime_type: str = "audio/mp4") -> dict[str, Any]:
        await self.ws_hub.set_avatar_state("thinking", "Listening...")
        transcript = await self.gemini.transcribe_audio(audio_bytes, mime_type=mime_type)
        if not transcript:
            await self.ws_hub.set_avatar_state("idle", "Ready")
            return {"transcript": "", "reply": "I couldn't hear anything — try again!", "audio_url": None, "tool_trace": []}
        return await self.handle_text(transcript, source="watch", generate_audio=True)

    async def run_autonomous_prompt(self, prompt: str, source: str) -> str:
        """Runs a background task or scheduled monitor turn without blocking the main watch voice state."""
        reply_text, _ = await self.gemini.run_agent_turn(
            system_prompt=self._build_system_prompt(is_watch=False),
            history=[],
            user_text=prompt,
            tool_declarations=self.tools.gemini_declarations(),
            tool_executor=self.tools.execute,
        )
        return reply_text
