"""FastAPI entrypoint for WatchMuse — REST API, WebSocket hub, and Companion Dashboard."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from .agent import MuseAgent
from .config import BACKEND_ROOT, Settings, settings as default_settings
from .gemini_service import GeminiService
from .memory_store import MemoryStore
from .scheduler import BackgroundCoordinator
from .sentinel import PolicyDecision, SentinelGate
from .tools.browser_tool import BrowserTool
from .tools.google_workspace import GoogleWorkspaceTool
from .tools.mac_native import MacNativeTool
from .tools.registry import ToolRegistry
from .tools.workspace_tool import WorkspaceTool
from .ws_hub import WebSocketHub


class ChatRequest(BaseModel):
    text: str
    source: str = "web"
    generate_audio: bool = False


class ApprovalDecisionRequest(BaseModel):
    approved: bool


class MemoryCreateRequest(BaseModel):
    content: str
    category: str = "general"


class GoalCreateRequest(BaseModel):
    title: str
    details: str = ""


class GoalUpdateRequest(BaseModel):
    status: str | None = None
    details: str | None = None


class PolicyUpdateRequest(BaseModel):
    decision: PolicyDecision


class TaskCreateRequest(BaseModel):
    title: str
    prompt: str


class MonitorCreateRequest(BaseModel):
    name: str
    prompt: str
    interval_minutes: int | None = 60
    cron_expression: str | None = None


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    cfg = custom_settings or default_settings
    cfg.ensure_dirs()

    ws_hub = WebSocketHub()
    memory = MemoryStore(cfg.db_path, cfg.memory_file, cfg.goals_file)
    sentinel = SentinelGate(cfg.permissions_file, ws_hub)
    scheduler = BackgroundCoordinator(memory, ws_hub)
    browser = BrowserTool(cfg.data_dir / "screenshots", headless=cfg.browser_headless)
    workspace = WorkspaceTool(cfg.workspace_dir)
    gws = GoogleWorkspaceTool(
        BACKEND_ROOT / cfg.google_credentials_path,
        BACKEND_ROOT / cfg.google_token_path,
    )
    mac = MacNativeTool(enabled=cfg.enable_mac_native)
    tools = ToolRegistry(memory, sentinel, scheduler, browser, workspace, gws, mac)
    gemini = GeminiService(cfg)
    agent = MuseAgent(cfg, gemini, memory, tools, scheduler, ws_hub)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await memory.init()
        scheduler.start()
        yield
        scheduler.shutdown()
        await browser.close()

    app = FastAPI(title="WatchMuse Personal AI Agent", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Expose components on app.state for testing and extensibility
    app.state.settings = cfg
    app.state.ws_hub = ws_hub
    app.state.memory = memory
    app.state.sentinel = sentinel
    app.state.scheduler = scheduler
    app.state.tools = tools
    app.state.gemini = gemini
    app.state.agent = agent

    def verify_token(authorization: str | None = Header(default=None)) -> None:
        if not cfg.api_token:
            return
        expected = f"Bearer {cfg.api_token}"
        if authorization != expected:
            raise HTTPException(status_code=401, detail="Invalid or missing API token")

    # --- Companion Dashboard ---
    web_index = BACKEND_ROOT / "web" / "index.html"

    @app.get("/", response_class=HTMLResponse)
    async def dashboard() -> HTMLResponse:
        if web_index.exists():
            return HTMLResponse(web_index.read_text(encoding="utf-8"))
        return HTMLResponse("<h1>WatchMuse Backend Running</h1>")

    # --- Health & Status ---
    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "muse_name": cfg.muse_name,
            "gemini_configured": gemini.configured,
            "gemini_model": cfg.gemini_model,
            "avatar_state": ws_hub.avatar_state,
            "connected_clients": ws_hub.client_count,
            "connectors": {
                "google_workspace": gws.status(),
                "mac_native": {"enabled": mac.enabled, "is_macos": mac.is_macos},
                "browser_headless": cfg.browser_headless,
                "tools_count": len(tools.list_tool_names()),
            },
        }

    # --- Chat & Voice ---
    @app.post("/api/chat", dependencies=[Depends(verify_token)])
    async def chat(req: ChatRequest) -> dict[str, Any]:
        return await agent.handle_text(req.text, source=req.source, generate_audio=req.generate_audio)

    @app.post("/api/voice", dependencies=[Depends(verify_token)])
    async def voice(audio: UploadFile = File(...)) -> dict[str, Any]:
        raw = await audio.read()
        mime = audio.content_type or "audio/mp4"
        return await agent.handle_voice(raw, mime_type=mime)

    @app.get("/api/messages", dependencies=[Depends(verify_token)])
    async def messages(limit: int = 30) -> dict[str, Any]:
        return {"messages": await memory.get_recent_messages(limit=limit)}

    @app.get("/api/audio/{filename}")
    async def get_audio(filename: str) -> FileResponse:
        safe_name = Path(filename).name
        target = cfg.data_dir / "audio" / safe_name
        if not target.exists():
            raise HTTPException(status_code=404, detail="Audio file not found")
        return FileResponse(target, media_type="audio/wav")

    @app.get("/api/browser/screenshot")
    async def browser_screenshot() -> FileResponse:
        target = cfg.data_dir / "screenshots" / "latest.png"
        if not target.exists():
            raise HTTPException(status_code=404, detail="No browser screenshot captured yet")
        return FileResponse(target, media_type="image/png")

    # --- Sentinel Approvals & Permissions ---
    @app.get("/api/approvals", dependencies=[Depends(verify_token)])
    async def list_approvals() -> dict[str, Any]:
        return {"approvals": sentinel.list_pending()}

    @app.post("/api/approvals/{approval_id}", dependencies=[Depends(verify_token)])
    async def decide_approval(approval_id: str, req: ApprovalDecisionRequest) -> dict[str, Any]:
        resolved = await sentinel.resolve(approval_id, req.approved)
        if not resolved:
            raise HTTPException(status_code=404, detail="Pending approval not found")
        return {"approval": resolved}

    @app.get("/api/permissions", dependencies=[Depends(verify_token)])
    async def get_permissions() -> dict[str, Any]:
        return {"policies": sentinel.get_policies()}

    @app.put("/api/permissions/{tool_name}", dependencies=[Depends(verify_token)])
    async def update_permission(tool_name: str, req: PolicyUpdateRequest) -> dict[str, Any]:
        return {"policies": sentinel.set_policy(tool_name, req.decision)}

    # --- Memory & Goals ---
    @app.get("/api/memories", dependencies=[Depends(verify_token)])
    async def list_memories() -> dict[str, Any]:
        return {"memories": await memory.list_memories(), "markdown": memory.read_memory_markdown()}

    @app.post("/api/memories", dependencies=[Depends(verify_token)])
    async def create_memory(req: MemoryCreateRequest) -> dict[str, Any]:
        return {"memory": await memory.save_memory(req.content, req.category)}

    @app.delete("/api/memories/{query_or_id}", dependencies=[Depends(verify_token)])
    async def delete_memory(query_or_id: str) -> dict[str, Any]:
        deleted = await memory.forget_memory(query_or_id)
        return {"deleted": deleted}

    @app.get("/api/goals", dependencies=[Depends(verify_token)])
    async def list_goals() -> dict[str, Any]:
        return {"goals": await memory.list_goals(), "markdown": memory.read_goals_markdown()}

    @app.post("/api/goals", dependencies=[Depends(verify_token)])
    async def create_goal(req: GoalCreateRequest) -> dict[str, Any]:
        return {"goal": await memory.add_goal(req.title, req.details)}

    @app.patch("/api/goals/{goal_id}", dependencies=[Depends(verify_token)])
    async def patch_goal(goal_id: str, req: GoalUpdateRequest) -> dict[str, Any]:
        ok = await memory.update_goal(goal_id, req.status, req.details)
        if not ok:
            raise HTTPException(status_code=404, detail="Goal not found")
        return {"updated": True}

    @app.delete("/api/goals/{goal_id}", dependencies=[Depends(verify_token)])
    async def remove_goal(goal_id: str) -> dict[str, Any]:
        ok = await memory.delete_goal(goal_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Goal not found")
        return {"deleted": True}

    # --- Background Tasks, Monitors & Alerts ---
    @app.get("/api/tasks", dependencies=[Depends(verify_token)])
    async def list_tasks() -> dict[str, Any]:
        return {"tasks": scheduler.list_tasks()}

    @app.post("/api/tasks", dependencies=[Depends(verify_token)])
    async def create_task(req: TaskCreateRequest) -> dict[str, Any]:
        return {"task": await scheduler.spawn_task(req.title, req.prompt)}

    @app.get("/api/monitors", dependencies=[Depends(verify_token)])
    async def list_monitors() -> dict[str, Any]:
        return {"monitors": scheduler.list_monitors()}

    @app.post("/api/monitors", dependencies=[Depends(verify_token)])
    async def create_monitor(req: MonitorCreateRequest) -> dict[str, Any]:
        return {
            "monitor": await scheduler.schedule_monitor(
                req.name, req.prompt, req.interval_minutes, req.cron_expression
            )
        }

    @app.delete("/api/monitors/{monitor_id}", dependencies=[Depends(verify_token)])
    async def remove_monitor(monitor_id: str) -> dict[str, Any]:
        ok = await scheduler.cancel_monitor(monitor_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Monitor not found")
        return {"deleted": True}

    @app.get("/api/alerts", dependencies=[Depends(verify_token)])
    async def list_alerts() -> dict[str, Any]:
        return {"alerts": await memory.list_alerts()}

    @app.post("/api/alerts/{alert_id}/read", dependencies=[Depends(verify_token)])
    async def mark_alert_read(alert_id: str) -> dict[str, Any]:
        return {"updated": await memory.mark_alert_read(alert_id)}

    @app.get("/api/audit", dependencies=[Depends(verify_token)])
    async def list_audit() -> dict[str, Any]:
        return {"audit": await memory.list_audit()}

    # --- WebSocket for Apple Watch SE & Companion Web Dashboard ---
    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        if cfg.api_token:
            token = ws.query_params.get("token", "")
            if token != cfg.api_token:
                await ws.close(code=4401)
                return
        await ws_hub.connect(ws)
        try:
            while True:
                msg = await ws.receive_json()
                if msg.get("type") == "ping":
                    await ws_hub.send_one(ws, {"type": "pong"})
                elif msg.get("type") == "approval":
                    await sentinel.resolve(str(msg.get("id", "")), bool(msg.get("approved", False)))
        except WebSocketDisconnect:
            await ws_hub.disconnect(ws)
        except Exception:
            await ws_hub.disconnect(ws)

    return app


app = create_app()
