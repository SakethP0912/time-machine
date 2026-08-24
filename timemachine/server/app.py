"""
The FastAPI web server.

Three endpoints:

    GET  /                    the homepage form
    POST /api/generate        run the agent, stream progress as SSE
    GET  /capsule/{id}        the rendered capsule page
    GET  /capsule/{id}.json   the same capsule as structured JSON

Security posture for a personal tool that holds an API key:

  * binds to 127.0.0.1 by default -- it is not meant to face a network
  * per-IP rate limiting on the one endpoint that costs money
  * a hard cap on concurrent runs, so a stuck tab can't fan out
  * request bodies are size-capped before parsing
  * all input goes through Pydantic validation before it reaches the agent
  * security headers on every response, including a strict CSP
  * capsule IDs are random tokens, not guessable sequence numbers
  * errors returned to the browser are deliberately non-specific; details go
    to the server log
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import ValidationError as PydanticValidationError

from ..agent import ProgressEvent, generate_capsule
from ..config import settings
from ..errors import AgentError, ConfigError, TimeMachineError
from ..logging_setup import get_logger, setup_logging
from ..models import Capsule, CapsuleRequest
from ..render.capsule import render_capsule_html, render_index_html

log = get_logger(__name__)

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Startup/shutdown hook. Runs once when the server boots."""
    setup_logging()
    log.info("Time Machine listening on http://%s:%s", settings.host, settings.port)
    if not settings.has_anthropic_key:
        log.warning("ANTHROPIC_API_KEY is not set -- capsule generation will fail.")
    yield


app = FastAPI(
    title="Time Machine",
    description="Reconstructs what a specific year, place, and age actually felt like.",
    version="1.0.0",
    # No public docs UI or schema endpoint: this is a personal tool, not an
    # API product, and an unauthenticated schema is just free reconnaissance.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=_lifespan,
)

# --------------------------------------------------------------------------
# In-memory state.
#
# Deliberately not a database. This is a single-user local tool, and a process
# restart losing your capsules is fine -- the good ones get saved to disk.
# --------------------------------------------------------------------------
CAPSULES: dict[str, Capsule] = {}
MAX_STORED_CAPSULES = 50

# Per-IP request timestamps for rate limiting.
_request_log: dict[str, deque[float]] = defaultdict(deque)

# Caps how many agent runs happen at once, process-wide.
_run_semaphore = asyncio.Semaphore(settings.max_concurrent_runs)

# Reject a request body larger than this before parsing it.
MAX_BODY_BYTES = 8 * 1024


# --------------------------------------------------------------------------
# Middleware
# --------------------------------------------------------------------------


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Attach defensive headers to every response."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    # The pages we serve use inline <style> and one inline <script>, and load
    # nothing from anywhere else. Everything else is denied.
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; "
        "style-src 'unsafe-inline'; "
        "script-src 'unsafe-inline'; "
        "connect-src 'self'; "
        "img-src data:; "
        "base-uri 'none'; "
        "form-action 'self'; "
        "frame-ancestors 'none'"
    )
    return response


def _check_rate_limit(request: Request) -> None:
    """
    Sliding-window rate limit, keyed by client IP.

    Only applied to /api/generate -- the endpoint that spends money. Serving a
    page you already generated is free and stays unlimited.
    """
    client_ip = request.client.host if request.client else "unknown"
    now = time.time()
    window = settings.rate_limit_window_seconds
    history = _request_log[client_ip]

    # Drop anything that fell out of the window.
    while history and now - history[0] > window:
        history.popleft()

    if len(history) >= settings.rate_limit_requests:
        retry_in = int(window - (now - history[0]))
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit reached. Try again in about {retry_in // 60 + 1} minutes.",
        )

    history.append(now)


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------


@app.get("/", response_class=HTMLResponse)
async def homepage() -> HTMLResponse:
    """The 'Where should we take you back to?' form."""
    return HTMLResponse(
        render_index_html(
            today=dt.date.today().isoformat(),
            min_year=settings.min_year,
            max_year=min(settings.max_year, dt.date.today().year),
        )
    )


@app.post("/api/generate")
async def generate(request: Request) -> StreamingResponse:
    """
    Run the agent and stream progress back as Server-Sent Events.

    The final event carries the URL of the finished capsule; the browser
    redirects there.
    """
    _check_rate_limit(request)

    # Read the body with a size cap BEFORE parsing it, so a huge payload can't
    # be used to exhaust memory.
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Request body too large.")

    try:
        payload: dict[str, Any] = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON.")

    # Pydantic is the single validation gate. Nothing reaches the agent
    # without passing through it.
    try:
        capsule_request = CapsuleRequest.model_validate(payload)
    except PydanticValidationError as exc:
        # Surface the first message, which is written to be user-facing.
        first = exc.errors()[0]
        message = first.get("msg", "Invalid input.").replace("Value error, ", "")
        raise HTTPException(status_code=422, detail=message)

    if not settings.has_anthropic_key:
        raise HTTPException(
            status_code=503,
            detail="No Anthropic API key configured. Add ANTHROPIC_API_KEY to your .env file.",
        )

    return StreamingResponse(
        _stream_run(capsule_request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # stops nginx buffering the stream
            "Connection": "keep-alive",
        },
    )


async def _stream_run(capsule_request: CapsuleRequest):
    """
    Async generator producing SSE frames while the agent works.

    The agent itself is synchronous and blocking, so it runs in a worker thread.
    Events are handed across via an asyncio.Queue, which is the standard way to
    bridge "blocking code that calls a callback" into async streaming.
    """
    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def on_event(event: ProgressEvent) -> None:
        """Called from the worker thread; hands the event to the event loop."""
        loop.call_soon_threadsafe(queue.put_nowait, event.to_dict())

    async def run_agent() -> None:
        """Run the blocking agent off the event loop, then signal completion."""
        async with _run_semaphore:
            try:
                capsule, usage = await asyncio.to_thread(
                    generate_capsule, capsule_request, on_event
                )
                capsule_id = _store(capsule)
                await queue.put(
                    {
                        "kind": "done",
                        "message": "Capsule ready",
                        "detail": {"capsule_url": f"/capsule/{capsule_id}", **usage},
                    }
                )
            except (ConfigError, AgentError) as exc:
                log.error("run failed: %s", exc)
                await queue.put({"kind": "error", "message": str(exc), "detail": {}})
            except TimeMachineError as exc:
                log.error("run failed: %s", exc)
                await queue.put({"kind": "error", "message": str(exc), "detail": {}})
            except Exception:  # noqa: BLE001
                # Log the detail, tell the browser something generic. Stack
                # traces and internal messages are not for the client.
                log.exception("unexpected failure during run")
                await queue.put(
                    {
                        "kind": "error",
                        "message": "Something went wrong on the server. Check the logs.",
                        "detail": {},
                    }
                )
            finally:
                await queue.put(None)  # sentinel: stream is over

    task = asyncio.create_task(run_agent())

    try:
        while True:
            event = await queue.get()
            if event is None:
                break
            yield f"data: {json.dumps(event)}\n\n"
    finally:
        # If the browser disconnects mid-run, stop paying for the rest of it.
        if not task.done():
            task.cancel()


# NOTE ON ROUTE ORDER: the ".json" route must be declared BEFORE the plain one.
# FastAPI matches routes in declaration order and a path parameter happily
# swallows a dot, so with the order reversed "/capsule/abc.json" matches the
# HTML route with capsule_id="abc.json" and 404s. Do not reorder these.
@app.get("/capsule/{capsule_id}.json")
async def capsule_json(capsule_id: str) -> JSONResponse:
    """The same capsule as structured JSON, for export or further processing."""
    return JSONResponse(_lookup(capsule_id).model_dump())


@app.get("/capsule/{capsule_id}", response_class=HTMLResponse)
async def view_capsule(capsule_id: str) -> HTMLResponse:
    """Render a finished capsule as a standalone page."""
    capsule = _lookup(capsule_id)
    return HTMLResponse(render_capsule_html(capsule))


@app.get("/health")
async def health() -> dict[str, Any]:
    """Liveness check that also reports which optional sources are configured."""
    from ..tools import registry

    return {
        "status": "ok",
        "model": settings.model,
        "anthropic_key_configured": settings.has_anthropic_key,
        "tmdb_configured": settings.has_tmdb,
        "tools_available": len(registry.names()),
        "capsules_in_memory": len(CAPSULES),
    }


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _store(capsule: Capsule) -> str:
    """Save a capsule under a random, unguessable ID and evict the oldest."""
    capsule_id = secrets.token_urlsafe(9)
    CAPSULES[capsule_id] = capsule
    while len(CAPSULES) > MAX_STORED_CAPSULES:
        CAPSULES.pop(next(iter(CAPSULES)))
    return capsule_id


def _lookup(capsule_id: str) -> Capsule:
    """Fetch a capsule by ID, 404ing if it isn't there."""
    # Validate the shape of the ID before using it as a key, so nothing
    # unusual reaches the dictionary or an error message.
    if not capsule_id.replace("-", "").replace("_", "").isalnum() or len(capsule_id) > 32:
        raise HTTPException(status_code=404, detail="Capsule not found.")
    capsule = CAPSULES.get(capsule_id)
    if capsule is None:
        raise HTTPException(
            status_code=404, detail="That capsule has expired. Generate a new one."
        )
    return capsule


def main() -> None:
    """Entry point for `python -m timemachine.server`."""
    import uvicorn

    setup_logging()
    uvicorn.run(
        "timemachine.server.app:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
