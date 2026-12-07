"""Railway web app: start a T4 GPU in the user's own Modal account and report
its uptime and estimated cost.

The user's Modal token is held in memory for the session only. It is never
written to disk or logged.
"""
import os
import pathlib
import secrets
import threading
import time

import modal
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

HERE = pathlib.Path(__file__).parent


def env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


# --- Settings (override with Railway environment variables) -----------------
GPU = os.environ.get("GPU_TYPE", "T4")
CPU_CORES = env_float("SANDBOX_CPU", 0.25)       # physical cores reserved
MEMORY_MIB = int(env_float("SANDBOX_MEMORY_MIB", 1024))
MAX_MINUTES = int(env_float("MAX_MINUTES", 60))   # hard cap: Modal kills it after this
HEARTBEAT_MINUTES = env_float("HEARTBEAT_MINUTES", 5)  # stop if no page polls this long

# Modal list prices (modal.com/pricing, Dec 2026). Sandboxes bill CPU and
# memory at non-preemptible rates. Check the pricing page and override if they change.
GPU_RATE = env_float("RATE_GPU_PER_SEC", 0.000150)            # T4, $/s
CPU_RATE = env_float("RATE_CPU_PER_CORE_SEC", 0.00003942)     # $/core/s
MEM_RATE = env_float("RATE_MEM_PER_GIB_SEC", 0.00000667)      # $/GiB/s

IMAGE = modal.Image.debian_slim(python_version="3.12")  # small image: fast start

app = FastAPI()
SESSIONS: dict[str, dict] = {}
LOCK = threading.Lock()


class StartReq(BaseModel):
    token_id: str
    token_secret: str


def cost_breakdown(seconds: float) -> dict:
    gpu = seconds * GPU_RATE
    cpu = seconds * CPU_CORES * CPU_RATE
    mem = seconds * (MEMORY_MIB / 1024) * MEM_RATE
    return {"gpu": gpu, "cpu": cpu, "memory": mem, "total": gpu + cpu + mem}


def _boot(sid: str, req: StartReq) -> None:
    s = SESSIONS[sid]
    try:
        client = modal.Client.from_credentials(req.token_id, req.token_secret)
        lab_app = modal.App.lookup("railway-gpu-scaffold", create_if_missing=True, client=client)
        sb = modal.Sandbox.create(
            "sleep", "infinity",          # keep the GPU machine alive until stopped
            app=lab_app,
            client=client,
            image=IMAGE,
            gpu=GPU,
            cpu=CPU_CORES,
            memory=MEMORY_MIB,
            timeout=MAX_MINUTES * 60,
        )
        s.update(sb=sb, sandbox_id=sb.object_id, state="booting", started=time.time())
        # Confirm a GPU is attached; this also waits for the container to be up.
        p = sb.exec("nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader")
        p.wait()
        s.update(gpu_name=p.stdout.read().strip() or GPU, state="running")
    except Exception as e:  # noqa: BLE001 - show any Modal error on the page
        _finish(s, f"error: {type(e).__name__}: {e}")


def _finish(s: dict, state: str) -> None:
    """Stop the sandbox (if any) and freeze uptime and cost."""
    if s.get("stopped"):
        return
    sb = s.get("sb")
    if sb is not None:
        try:
            sb.terminate()
        except Exception:
            pass
    s.update(state=state, stopped=time.time())


def _reaper() -> None:
    """Stop GPUs whose page stopped polling (tab closed), so billing ends."""
    while True:
        time.sleep(30)
        now = time.time()
        with LOCK:
            items = list(SESSIONS.items())
        for sid, s in items:
            if not s.get("stopped") and now - s["last_seen"] > HEARTBEAT_MINUTES * 60:
                _finish(s, "stopped (page closed)")
            if s.get("stopped") and now - s["stopped"] > 3600:
                with LOCK:
                    SESSIONS.pop(sid, None)


threading.Thread(target=_reaper, daemon=True).start()


@app.get("/")
def index():
    return FileResponse(HERE / "static" / "index.html")


@app.get("/api/config")
def config():
    return {"gpu": GPU, "cpu": CPU_CORES, "memory_mib": MEMORY_MIB,
            "max_minutes": MAX_MINUTES,
            "rates": {"gpu": GPU_RATE, "cpu": CPU_RATE, "memory": MEM_RATE},
            "per_hour": cost_breakdown(3600)["total"]}


@app.post("/api/start")
def start(req: StartReq):
    if not req.token_id.strip() or not req.token_secret.strip():
        raise HTTPException(400, "token id and secret are required")
    sid = secrets.token_urlsafe(24)
    with LOCK:
        SESSIONS[sid] = {"state": "starting", "last_seen": time.time()}
    threading.Thread(target=_boot, args=(sid, req), daemon=True).start()
    return {"session_id": sid}


def _get(sid: str) -> dict:
    s = SESSIONS.get(sid)
    if s is None:
        raise HTTPException(404, "session not found (it ended, or the server restarted)")
    return s


@app.get("/api/status/{sid}")
def status(sid: str):
    s = _get(sid)
    s["last_seen"] = time.time()
    sb = s.get("sb")
    if not s.get("stopped") and sb is not None and sb.poll() is not None:
        _finish(s, "stopped (time limit reached or crashed)")
    uptime = None
    if s.get("started"):
        uptime = (s.get("stopped") or time.time()) - s["started"]
    return {
        "state": s["state"],
        "gpu_name": s.get("gpu_name"),
        "sandbox_id": s.get("sandbox_id"),
        "uptime_s": uptime,
        "cost": cost_breakdown(uptime or 0),
        "running": not s.get("stopped"),
        "max_minutes": MAX_MINUTES,
    }


@app.post("/api/stop/{sid}")
def stop(sid: str):
    s = _get(sid)
    _finish(s, "stopped")
    return status(sid)
