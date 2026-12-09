"""End-to-end tests for WatchMuse backend subsystems, Sentinel approvals, tools, and API."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture()
def test_app(tmp_path: Path):
    cfg = Settings(
        gemini_api_key="",
        enable_cloud_tts=False,
        data_dir=tmp_path / "data",
        workspace_dir=tmp_path / "workspace",
        browser_headless=True,
        enable_mac_native=False,
    )
    app = create_app(cfg)
    return app


def test_health_and_dashboard(test_app):
    with TestClient(test_app) as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "ok"
        assert data["connectors"]["tools_count"] >= 25

        dash = client.get("/")
        assert dash.status_code == 200
        assert "WatchMuse" in dash.text


def test_memory_and_goals_sync_to_markdown(test_app):
    with TestClient(test_app) as client:
        m = client.post("/api/memories", json={"content": "Prefers oat milk lattes", "category": "preference"}).json()
        mem_id = m["memory"]["id"]

        mems = client.get("/api/memories").json()
        assert len(mems["memories"]) == 1
        assert "Prefers oat milk lattes" in mems["markdown"]
        assert test_app.state.settings.memory_file.exists()

        g = client.post("/api/goals", json={"title": "Run a 10K", "details": "By next spring"}).json()
        goal_id = g["goal"]["id"]
        client.patch(f"/api/goals/{goal_id}", json={"status": "completed"})

        goals = client.get("/api/goals").json()
        assert "[x]" in goals["markdown"]
        assert "Run a 10K" in goals["markdown"]

        deleted = client.delete(f"/api/memories/{mem_id}").json()
        assert deleted["deleted"] == 1
        assert len(client.get("/api/memories").json()["memories"]) == 0


@pytest.mark.asyncio
async def test_sentinel_approval_gate_and_workspace_custom_tools(test_app):
    await test_app.state.memory.init()
    tools = test_app.state.tools
    sentinel = test_app.state.sentinel

    # 1. Policy "deny" blocks execution
    sentinel.set_policy("workspace_write_file", "deny")
    denied = await tools.execute("workspace_write_file", {"path": "blocked.txt", "content": "nope"})
    assert "not approved" in denied["error"]

    # 2. Policy "auto" executes immediately
    sentinel.set_policy("workspace_write_file", "auto")
    ok = await tools.execute("workspace_write_file", {"path": "hello.txt", "content": "hi watch!"})
    assert ok["ok"] is True
    read_back = await tools.execute("workspace_read_file", {"path": "hello.txt"})
    assert read_back["result"]["content"] == "hi watch!"

    # 3. Path traversal is blocked inside sandboxed workspace
    escape = await tools.execute("workspace_read_file", {"path": "../../etc/passwd"})
    assert escape["ok"] is False
    assert "escapes sandboxed workspace" in escape["error"]

    # 4. Policy "ask" pauses until Watch/Web approves, then executes Python + creates custom tool
    sentinel.set_policy("run_python_script", "ask")
    exec_task = asyncio.create_task(
        tools.execute("run_python_script", {"code": "print(21 * 2)"})
    )
    await asyncio.sleep(0.05)
    pending = sentinel.list_pending()
    assert len(pending) == 1
    assert pending[0]["tool_name"] == "run_python_script"

    resolved = await sentinel.resolve(pending[0]["id"], approved=True)
    assert resolved is not None and resolved["status"] == "approved"

    py_res = await exec_task
    assert py_res["ok"] is True
    assert py_res["result"]["stdout"].strip() == "42"

    # 5. Self-built custom tool dynamically registers and runs
    sentinel.set_policy("create_custom_tool", "auto")
    created = await tools.execute(
        "create_custom_tool",
        {
            "name": "double_number",
            "description": "Doubles an integer n.",
            "python_code": "def run(n=0):\n    return {'doubled': int(n) * 2}\n",
        },
    )
    assert created["ok"] is True
    assert "custom_double_number" in tools.list_tool_names()

    sentinel.set_policy("custom_double_number", "auto")
    custom_res = await tools.execute("custom_double_number", {"n": 17})
    assert custom_res["ok"] is True
    assert custom_res["result"]["doubled"] == 34


def test_chat_and_background_task_and_websocket(test_app):
    async def fake_turn(
        system_prompt: str,
        history: list[dict[str, Any]],
        user_text: str,
        tool_declarations: list[dict[str, Any]],
        tool_executor,
        on_tool_start=None,
        max_rounds: int = 10,
    ):
        if "remember" in user_text.lower():
            await tool_executor("memory_save", {"content": "Loves espresso", "category": "preference"})
            return "Got it — I'll remember you love espresso!", [{"tool": "memory_save", "ok": True}]
        return f"Echo from Muse: {user_text}", []

    test_app.state.gemini.run_agent_turn = fake_turn

    with TestClient(test_app) as client:
        with client.websocket_connect("/ws") as ws:
            initial = ws.receive_json()
            assert initial["type"] == "state"
            assert initial["avatar_state"] == "idle"

            resp = client.post(
                "/api/chat",
                json={"text": "Please remember I love espresso", "source": "watch", "generate_audio": False},
            )
            assert resp.status_code == 200
            assert "espresso" in resp.json()["reply"].lower()

            # Verify memory was actually saved by the tool call
            mems = client.get("/api/memories").json()["memories"]
            assert any("espresso" in m["content"].lower() for m in mems)

            # Verify WebSocket ping/pong
            ws.send_json({"type": "ping"})
            seen_pong = False
            for _ in range(10):
                ev = ws.receive_json()
                if ev.get("type") == "pong":
                    seen_pong = True
                    break
            assert seen_pong

        # Schedule & cancel a proactive monitor
        mon = client.post(
            "/api/monitors",
            json={"name": "Rain Check", "prompt": "Check rain forecast", "interval_minutes": 30},
        ).json()["monitor"]
        assert mon["name"] == "Rain Check"
        assert len(client.get("/api/monitors").json()["monitors"]) == 1
        assert client.delete(f"/api/monitors/{mon['id']}").json()["deleted"] is True


def test_gemini_function_declarations_schema_valid(test_app):
    from google.genai import types

    decls = test_app.state.tools.gemini_declarations()
    assert len(decls) >= 25
    built = [
        types.FunctionDeclaration(
            name=d["name"],
            description=d["description"],
            parameters_json_schema=d["parameters"],
        )
        for d in decls
    ]
    tool_obj = types.Tool(function_declarations=built)
    assert tool_obj.function_declarations is not None
    assert len(tool_obj.function_declarations) == len(decls)

