"""Google GenAI (Gemini) reasoning, native audio understanding, and Gemini TTS wrapper."""

from __future__ import annotations

import asyncio
import io
import uuid
import wave
from pathlib import Path
from typing import Any, Awaitable, Callable

from google import genai
from google.genai import types

from .config import Settings


ToolExecutor = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


def _pcm_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 24000, channels: int = 1, sample_width: int = 2) -> bytes:
    if pcm_bytes[:4] == b"RIFF":
        return pcm_bytes
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


class GeminiService:
    """Handles Gemini tool-calling conversations, native audio input, and Gemini TTS output."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client: genai.Client | None = None

    @property
    def configured(self) -> bool:
        key = self.settings.gemini_api_key.strip()
        return bool(key and key != "your_gemini_api_key_here")

    def _get_client(self) -> genai.Client:
        if not self.configured:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Add your Google AI Studio API key to backend/.env and restart."
            )
        if self._client is None:
            self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    async def transcribe_audio(self, audio_bytes: bytes, mime_type: str = "audio/mp4") -> str:
        """Uses Gemini's native audio understanding to transcribe Watch SE voice clips."""
        client = self._get_client()

        def _call() -> str:
            resp = client.models.generate_content(
                model=self.settings.gemini_model,
                contents=[
                    "Transcribe this voice message accurately and concisely. Output ONLY the transcript text.",
                    types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
                ],
            )
            return (resp.text or "").strip()

        return await asyncio.to_thread(_call)

    async def run_agent_turn(
        self,
        system_prompt: str,
        history: list[dict[str, Any]],
        user_text: str,
        tool_declarations: list[dict[str, Any]],
        tool_executor: ToolExecutor,
        on_tool_start: Callable[[str], Awaitable[None]] | None = None,
        max_rounds: int = 10,
    ) -> tuple[str, list[dict[str, Any]]]:
        """Executes a multi-step Gemini tool-calling loop."""
        client = self._get_client()

        contents: list[types.Content] = []
        for msg in history[-14:]:
            role = "user" if msg["role"] == "user" else "model"
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=msg["text"])]))
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=user_text)]))

        function_decls = [
            types.FunctionDeclaration(
                name=d["name"],
                description=d["description"],
                parameters_json_schema=d["parameters"],
            )
            for d in tool_declarations
        ]
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            tools=[types.Tool(function_declarations=function_decls)] if function_decls else None,
            temperature=0.6,
        )

        tool_trace: list[dict[str, Any]] = []

        for _ in range(max_rounds):
            resp = await asyncio.to_thread(
                client.models.generate_content,
                model=self.settings.gemini_model,
                contents=contents,
                config=config,
            )

            candidate_content = resp.candidates[0].content if resp.candidates else None
            function_calls = resp.function_calls or []

            if not function_calls:
                final_text = (resp.text or "").strip() or "Done."
                return final_text, tool_trace

            if candidate_content is not None:
                contents.append(candidate_content)

            tool_response_parts: list[types.Part] = []
            for fc in function_calls:
                fname = fc.name or ""
                fargs = dict(fc.args or {})
                if on_tool_start:
                    await on_tool_start(fname)
                result = await tool_executor(fname, fargs)
                tool_trace.append({"tool": fname, "args": fargs, "ok": result.get("ok", False)})
                tool_response_parts.append(
                    types.Part.from_function_response(name=fname, response=result)
                )

            contents.append(types.Content(role="user", parts=tool_response_parts))

        return "I finished the steps I could within this turn. Check the tasks tab for updates.", tool_trace

    async def synthesize_speech(self, text: str, output_dir: Path) -> str | None:
        """Generates a WAV reply using Gemini TTS for playback on Apple Watch SE."""
        if not self.settings.enable_cloud_tts or not self.configured or not text.strip():
            return None

        spoken = text.strip()[:900]
        client = self._get_client()

        def _call() -> bytes | None:
            model = self.settings.gemini_tts_model
            voice = self.settings.gemini_tts_voice
            style = self.settings.gemini_tts_style

            # Support both Gemini 3.8 TTS schema and 2.5 TTS schema
            if "3.8" in model:
                resp = client.models.generate_content(
                    model=model,
                    contents=[
                        {
                            "role": "user",
                            "parts": [{"text": spoken, "speech_metadata": {"style": style}}],
                        }
                    ],
                    config=types.GenerateContentConfig(
                        response_modalities=["AUDIO"],
                        speech_config=types.SpeechConfig(
                            voice_config=types.VoiceConfig(
                                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                            )
                        ),
                    ),
                )
            else:
                resp = client.models.generate_content(
                    model=model,
                    contents=f"Say in a {style} tone: {spoken}",
                    config=types.GenerateContentConfig(
                        response_modalities=["AUDIO"],
                        speech_config=types.SpeechConfig(
                            voice_config=types.VoiceConfig(
                                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                            )
                        ),
                    ),
                )

            if not resp.candidates:
                return None
            for part in resp.candidates[0].content.parts or []:
                if getattr(part, "inline_data", None) and part.inline_data.data:
                    return _pcm_to_wav_bytes(part.inline_data.data)
            return None

        try:
            wav_bytes = await asyncio.to_thread(_call)
            if not wav_bytes:
                return None
            output_dir.mkdir(parents=True, exist_ok=True)
            filename = f"reply_{uuid.uuid4().hex[:10]}.wav"
            (output_dir / filename).write_bytes(wav_bytes)
            return f"/api/audio/{filename}"
        except Exception:
            # Watch SE gracefully falls back to on-device AVSpeechSynthesizer if cloud TTS is unavailable
            return None
