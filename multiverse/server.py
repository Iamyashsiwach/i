"""The web app. Start it with `uv run conversation-multiverse`."""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import anthropic
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .agents import ClaudeAgents
from .demo import DemoAgents
from .engine import Engine, Refused
from .llm import AgentError, BudgetExceeded, Claude
from .models import NewRun
from .store import Store

STATIC = Path(__file__).parent / "static"
MODEL, TALK_MODEL = "claude-opus-5-6", "claude-haiku-5-5"  # the second plays the simulated talks


def live_agents() -> ClaudeAgents | None:
    """Real agents if there is a key, otherwise None for demo mode. MULTIVERSE_DEMO=1 or 0 overrides."""
    choice = os.environ.get("MULTIVERSE_DEMO")
    if choice == "1" or (choice != "0" and not os.environ.get("ANTHROPIC_API_KEY")):
        return None
    client = anthropic.AsyncAnthropic(timeout=120)
    return ClaudeAgents(Claude(client, os.environ.get("MULTIVERSE_MODEL") or MODEL),
                        Claude(client, os.environ.get("MULTIVERSE_TALK_MODEL") or TALK_MODEL))


@asynccontextmanager
async def open_engine(data: Path, pace: float = 0):
    data.mkdir(mode=0o700, parents=True, exist_ok=True)  # private talks: not for other people on this computer
    async with AsyncSqliteSaver.from_conn_string(str(data / "steps.db")) as saver:
        engine = Engine(Store(data / "multiverse.db"), saver, demo=DemoAgents(pace), live=live_agents())
        try:
            yield engine
        finally:
            await engine.close()


Id = Annotated[int, Field(ge=0, lt=2**63)]  # what SQLite can hold


class Say(BaseModel):
    person: int
    parent: Id | None
    text: str = Field(max_length=2000)


class Stuck(BaseModel):
    person: int
    parent: Id | None


class About(BaseModel):
    node: Id


def create_app(data: Path, pace: float = 0.35) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with open_engine(data, pace) as engine:
            app.state.engine = engine
            engine.resume_all()
            yield

    app = FastAPI(title="Conversation Multiverse", lifespan=lifespan, openapi_url=None)  # which also turns off /docs
    # There is no login, so only answer requests addressed to this machine.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Another website open in the same browser could try to use the app too. The browser says who is asking.
        if request.method == "POST" and request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            return JSONResponse({"detail": "Only the app's own page can do that."}, 403)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = "default-src 'self'; base-uri 'none'; frame-ancestors 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-cache"  # ask each time, so an update never mixes old and new files
        return response

    def problem(status: int):
        async def handler(_, e: Exception):
            return JSONResponse({"detail": getattr(e, "message", None) or str(e)}, status)
        return handler

    @app.exception_handler(RequestValidationError)
    async def bad_input(_, e: RequestValidationError):
        # Say what is wrong without echoing the input back: it may hold values JSON can't carry.
        said = [f"{x['loc'][-1]}: {x['msg'].removeprefix('Value error, ')}" for x in e.errors()]
        return JSONResponse({"detail": ". ".join(said)}, 422)

    app.add_exception_handler(Refused, problem(409))
    app.add_exception_handler(BudgetExceeded, problem(402))
    app.add_exception_handler(AgentError, problem(502))
    app.add_exception_handler(anthropic.APIError, problem(502))

    def engine_with(run: str) -> Engine:
        if app.state.engine.store.run(run) is None:
            raise HTTPException(404, "That rehearsal doesn't exist.")
        return app.state.engine

    # Every route is async so that all database work stays on one thread.
    @app.get("/api/config")
    async def config():
        live = app.state.engine.live
        return {"demo": live is None, "model": live.ai.model if live else None, "kept": "computer"}

    @app.get("/api/runs")
    async def runs():
        return app.state.engine.store.runs()

    @app.post("/api/runs", status_code=201)
    async def create(new: NewRun):
        return {"id": app.state.engine.start(new)}

    @app.get("/api/runs/{run}")
    async def view(run: str):
        return engine_with(run).view(run)

    @app.post("/api/runs/{run}/stop", status_code=204)
    async def stop(run: str):
        await engine_with(run).stop(run)

    @app.post("/api/runs/{run}/say")
    async def say(run: str, body: Say):
        return await engine_with(run).say(run, body.person, body.parent, body.text)

    @app.post("/api/runs/{run}/hint")
    async def hint(run: str, body: Stuck):
        return await engine_with(run).hint(run, body.person, body.parent)

    @app.post("/api/runs/{run}/feedback")
    async def feedback(run: str, body: About):
        return await engine_with(run).feedback(run, body.node)

    @app.post("/api/runs/{run}/continue", status_code=204)
    async def go_on(run: str):
        engine_with(run).resume(run)

    @app.post("/api/runs/{run}/delete", status_code=204)
    async def delete(run: str):
        await engine_with(run).delete(run)

    @app.post("/api/runs/{run}/raise-limit")
    async def raise_limit(run: str):
        engine = engine_with(run)
        engine.raise_budget(run, 1.0)
        return {"budget": engine.store.run(run)["budget"]}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    async def page():
        return FileResponse(STATIC / "index.html")

    return app


def data_folder() -> Path:
    if chosen := os.environ.get("MULTIVERSE_DATA"):
        return Path(chosen)
    old = Path("data")  # where it was before the app could be installed
    return old if (old / "multiverse.db").exists() else Path.home() / ".conversation-multiverse"


def main():
    data = data_folder()
    print(f"Rehearsals are kept in {data.resolve()}")
    uvicorn.run(create_app(data), host="127.0.0.1", port=int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()
