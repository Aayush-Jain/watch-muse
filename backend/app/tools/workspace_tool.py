"""Sandboxed computer workspace: file ops, Python script execution, and self-built custom tools."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any


class WorkspaceTool:
    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.custom_tools_dir = (self.workspace_dir / "custom_tools").resolve()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.custom_tools_dir.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, rel_path: str) -> Path:
        target = (self.workspace_dir / rel_path).resolve()
        if target != self.workspace_dir and self.workspace_dir not in target.parents:
            raise ValueError(f"Path '{rel_path}' escapes sandboxed workspace.")
        return target

    def list_files(self, subdir: str = "") -> dict[str, Any]:
        base = self._safe_path(subdir) if subdir else self.workspace_dir
        if not base.exists():
            return {"files": []}
        items = []
        for p in sorted(base.rglob("*")):
            if "__pycache__" in p.parts:
                continue
            rel = str(p.relative_to(self.workspace_dir))
            items.append({"path": rel, "type": "dir" if p.is_dir() else "file", "size": p.stat().st_size if p.is_file() else 0})
        return {"workspace": str(self.workspace_dir), "files": items[:200]}

    def read_file(self, path: str) -> dict[str, Any]:
        target = self._safe_path(path)
        if not target.exists() or not target.is_file():
            raise FileNotFoundError(f"File not found in workspace: {path}")
        content = target.read_text(encoding="utf-8", errors="replace")
        return {"path": path, "content": content[:16000], "truncated": len(content) > 16000}

    def write_file(self, path: str, content: str) -> dict[str, Any]:
        target = self._safe_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return {"status": "written", "path": path, "bytes": len(content.encode("utf-8"))}

    async def run_python(self, code: str, timeout_seconds: int = 20) -> dict[str, Any]:
        script_path = self.workspace_dir / "_tmp_runner.py"
        script_path.write_text(code, encoding="utf-8")
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            str(script_path),
            cwd=str(self.workspace_dir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
        except asyncio.TimeoutError:
            proc.kill()
            return {"exit_code": -1, "stdout": "", "stderr": f"Timed out after {timeout_seconds}s"}
        finally:
            script_path.unlink(missing_ok=True)

        return {
            "exit_code": proc.returncode,
            "stdout": stdout.decode("utf-8", errors="replace")[:8000],
            "stderr": stderr.decode("utf-8", errors="replace")[:4000],
        }

    def create_custom_tool(
        self,
        name: str,
        description: str,
        python_code: str,
        parameters_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Saves a self-authored Python tool in workspace/custom_tools/ with a `run(**kwargs)` entrypoint."""
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", name):
            raise ValueError("Custom tool name must match ^[a-z][a-z0-9_]{1,40}$")
        if "def run(" not in python_code:
            raise ValueError("Custom tool code must define a `def run(**kwargs):` function.")

        code_file = self.custom_tools_dir / f"{name}.py"
        meta_file = self.custom_tools_dir / f"{name}.json"
        code_file.write_text(python_code, encoding="utf-8")
        meta = {
            "name": name,
            "description": description,
            "parameters": parameters_schema or {"type": "object", "properties": {}},
        }
        meta_file.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        return {"status": "created", "tool": meta}

    def list_custom_tools(self) -> list[dict[str, Any]]:
        tools = []
        for meta_file in sorted(self.custom_tools_dir.glob("*.json")):
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                if (self.custom_tools_dir / f"{meta['name']}.py").exists():
                    tools.append(meta)
            except Exception:
                continue
        return tools

    async def execute_custom_tool(self, name: str, args: dict[str, Any]) -> Any:
        code_file = self.custom_tools_dir / f"{name}.py"
        if not code_file.exists():
            raise FileNotFoundError(f"Custom tool '{name}' does not exist.")
        spec = importlib.util.spec_from_file_location(f"muse_custom_{name}", code_file)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Failed to load custom tool '{name}'.")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        fn = getattr(mod, "run", None)
        if fn is None:
            raise RuntimeError(f"Custom tool '{name}' has no run() function.")
        result = fn(**args)
        if asyncio.iscoroutine(result):
            result = await result
        return result
