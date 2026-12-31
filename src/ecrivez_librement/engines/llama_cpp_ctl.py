"""Lightweight local llama.cpp server discovery, status monitor, and start/stop control."""

from __future__ import annotations

import atexit
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx

_SPLIT_SHARD_RE = re.compile(r"-(\d{5})-of-\d{5}\.gguf$", re.IGNORECASE)
_SERVER_EXE_NAME = "llama-server.exe" if sys.platform == "win32" else "llama-server"
_MANAGED_PIDS_LOCK = threading.Lock()
_MANAGED_SERVER_PIDS: set[int] = set()


@dataclass(frozen=True)
class LocalLlamaModel:
    display_name: str
    alias: str
    gguf_path: Path
    mmproj_path: Path | None
    total_size_gb: float

    @property
    def has_vision(self) -> bool:
        return self.mmproj_path is not None

    def label(self) -> str:
        tag = "VLM" if self.has_vision else "LLM"
        return f"{self.display_name} ({self.total_size_gb:.1f} GB, {tag})"


@dataclass(frozen=True)
class LlamaServerStatus:
    state: str  # "running" | "loading" | "stopped"
    port: int
    active_model: str = ""
    process_alive: bool = False
    detail: str = ""


def _creation_flags_hidden() -> int:
    if sys.platform != "win32":
        return 0
    return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def _creation_flags_detached() -> int:
    if sys.platform != "win32":
        return 0
    return (
        getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    )


def parse_port_from_url(api_base_url: str, default_port: int = 8080) -> int:
    try:
        parsed = urlparse((api_base_url or "").strip())
        if parsed.port:
            return int(parsed.port)
    except Exception:
        pass
    return default_port


def detect_llama_cpp_dir(configured_dir: str = "") -> Path | None:
    """Resolve the local llama.cpp directory containing llama-server executable."""
    candidates: list[Path] = []
    if configured_dir and configured_dir.strip():
        p = Path(configured_dir.strip())
        candidates.append(p.parent if p.is_file() else p)

    env_dir = os.environ.get("LLAMA_CPP_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir))

    which_path = shutil.which(_SERVER_EXE_NAME)
    if which_path:
        candidates.append(Path(which_path).parent)

    if sys.platform == "win32":
        candidates.extend([Path(r"D:\llama.cpp"), Path(r"C:\llama.cpp")])

    seen: set[str] = set()
    for cand in candidates:
        key = str(cand).lower()
        if key in seen:
            continue
        seen.add(key)
        if (cand / _SERVER_EXE_NAME).is_file():
            return cand
    return None


def _pick_best_mmproj(folder: Path) -> Path | None:
    candidates = [
        p
        for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() == ".gguf" and p.name.lower().startswith("mmproj")
    ]
    if not candidates:
        return None

    def _rank(p: Path) -> tuple[int, str]:
        name = p.name.lower()
        if "f16" in name and "bf16" not in name:
            return (0, name)
        if "bf16" in name:
            return (1, name)
        return (2, name)

    candidates.sort(key=_rank)
    return candidates[0]


def scan_local_models(llama_dir: Path | None) -> list[LocalLlamaModel]:
    """Recursively scan `<llama_dir>/models` for GGUF weights and pair sibling mmproj files."""
    if llama_dir is None:
        return []
    models_root = llama_dir / "models"
    if not models_root.is_dir():
        return []

    found: list[LocalLlamaModel] = []
    for gguf in models_root.rglob("*.gguf"):
        if not gguf.is_file():
            continue
        lname = gguf.name.lower()
        if lname.startswith("mmproj"):
            continue
        shard_match = _SPLIT_SHARD_RE.search(gguf.name)
        if shard_match and int(shard_match.group(1)) > 1:
            continue

        parent = gguf.parent
        mmproj = _pick_best_mmproj(parent)
        total_bytes = gguf.stat().st_size + (mmproj.stat().st_size if mmproj else 0)
        display_name = parent.name if parent != models_root else gguf.stem
        alias = display_name.lower()
        found.append(
            LocalLlamaModel(
                display_name=display_name,
                alias=alias,
                gguf_path=gguf,
                mmproj_path=mmproj,
                total_size_gb=total_bytes / (1024.0 ** 3),
            )
        )

    found.sort(key=lambda m: (0 if m.has_vision else 1, m.display_name.lower()))
    return found


def is_llama_server_process_running() -> bool:
    """Check whether any llama-server process is alive without flashing a console window."""
    if sys.platform != "win32":
        return False
    try:
        proc = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {_SERVER_EXE_NAME}", "/FO", "CSV", "/NH"],
            capture_output=True,
            timeout=3.0,
            creationflags=_creation_flags_hidden(),
        )
        out = (proc.stdout or b"").decode("utf-8", errors="ignore").lower()
        return _SERVER_EXE_NAME.lower() in out
    except Exception:
        return False


def get_llama_server_status(port: int = 8080, timeout: float = 0.8) -> LlamaServerStatus:
    """Probe local llama-server HTTP health/models endpoints and process liveness."""
    base = f"http://127.0.0.1:{port}"
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            health = client.get(f"{base}/health")
            if health.status_code == 503:
                return LlamaServerStatus(
                    state="loading",
                    port=port,
                    process_alive=True,
                    detail="loading",
                )
            if health.status_code == 200:
                active_model = ""
                try:
                    m_resp = client.get(f"{base}/v1/models")
                    if m_resp.status_code == 200:
                        data = m_resp.json()
                        items = data.get("data") if isinstance(data, dict) else None
                        if isinstance(items, list) and items and isinstance(items[0], dict):
                            active_model = str(items[0].get("id") or "")
                except Exception:
                    pass
                return LlamaServerStatus(
                    state="running",
                    port=port,
                    active_model=active_model,
                    process_alive=True,
                    detail="ok",
                )
    except Exception:
        pass

    alive = is_llama_server_process_running()
    if alive:
        return LlamaServerStatus(
            state="loading",
            port=port,
            process_alive=True,
            detail="process_alive_unready",
        )
    return LlamaServerStatus(state="stopped", port=port, process_alive=False)


def build_llama_server_args(
    llama_dir: Path,
    model: LocalLlamaModel,
    port: int = 8080,
    ctx_size: int = 2048,
    disable_reasoning: bool = True,
) -> list[str]:
    """Construct llama-server command line arguments for low-latency VLM handwriting OCR."""
    exe = llama_dir / _SERVER_EXE_NAME
    args = [
        str(exe),
        "-m",
        str(model.gguf_path),
    ]
    if model.mmproj_path is not None:
        args.extend(["--mmproj", str(model.mmproj_path)])
    args.extend(
        [
            "--alias",
            model.alias,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "-ngl",
            "99",
            "--ctx-size",
            str(ctx_size),
            "--flash-attn",
            "on",
        ]
    )
    if disable_reasoning:
        args.extend(["--reasoning", "off"])
    return args


def get_managed_llama_pids() -> set[int]:
    """Return a snapshot of llama-server PIDs launched by this app session."""
    with _MANAGED_PIDS_LOCK:
        return set(_MANAGED_SERVER_PIDS)


def stop_managed_llama_servers() -> int:
    """Terminate only llama-server PIDs started inside this app session (never external ones)."""
    with _MANAGED_PIDS_LOCK:
        pids = list(_MANAGED_SERVER_PIDS)
        _MANAGED_SERVER_PIDS.clear()
    if not pids:
        return 0

    stopped = 0
    for pid in pids:
        if pid <= 0:
            continue
        try:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                    timeout=5.0,
                    creationflags=_creation_flags_hidden(),
                )
            else:
                os.kill(pid, signal.SIGTERM)
            stopped += 1
        except Exception:
            pass
    return stopped


atexit.register(stop_managed_llama_servers)


def stop_llama_server(wait_sec: float = 3.5) -> tuple[bool, str]:
    """Stop running llama-server processes and wait briefly for GPU VRAM release."""
    with _MANAGED_PIDS_LOCK:
        _MANAGED_SERVER_PIDS.clear()
    if not is_llama_server_process_running():
        return True, "stopped"
    if sys.platform != "win32":
        return False, "unsupported_os"

    try:
        subprocess.run(
            ["taskkill", "/IM", _SERVER_EXE_NAME, "/F"],
            capture_output=True,
            timeout=5.0,
            creationflags=_creation_flags_hidden(),
        )
    except Exception as exc:
        return False, str(exc)

    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        if not is_llama_server_process_running():
            return True, "stopped"
        time.sleep(0.15)
    return (not is_llama_server_process_running()), "timeout"


def start_llama_server(
    llama_dir: Path,
    model: LocalLlamaModel,
    port: int = 8080,
    ctx_size: int = 2048,
) -> tuple[bool, str]:
    """Stop any existing llama-server and spawn a detached instance for the chosen model."""
    exe = llama_dir / _SERVER_EXE_NAME
    if not exe.is_file():
        return False, f"未找到 {_SERVER_EXE_NAME}：{exe}"
    if not model.gguf_path.is_file():
        return False, f"模型文件不存在：{model.gguf_path}"

    # Always stop previous instance first to prevent dual-model GPU VRAM OOM
    if is_llama_server_process_running():
        stop_llama_server(wait_sec=3.5)
        time.sleep(0.3)

    args = build_llama_server_args(
        llama_dir=llama_dir,
        model=model,
        port=port,
        ctx_size=ctx_size,
        disable_reasoning=True,
    )
    log_path = Path(tempfile.gettempdir()) / "ecrivez_llama_server.log"
    try:
        log_file = open(log_path, "wb")
    except Exception:
        log_file = None

    try:
        proc = subprocess.Popen(
            args,
            cwd=str(llama_dir),
            stdin=subprocess.DEVNULL,
            stdout=log_file if log_file is not None else subprocess.DEVNULL,
            stderr=subprocess.STDOUT if log_file is not None else subprocess.DEVNULL,
            close_fds=True,
            creationflags=_creation_flags_detached(),
        )
        with _MANAGED_PIDS_LOCK:
            _MANAGED_SERVER_PIDS.add(int(proc.pid))
    except Exception as exc:
        if log_file is not None:
            log_file.close()
        return False, str(exc)
    finally:
        if log_file is not None:
            log_file.close()

    return True, model.alias
