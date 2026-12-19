from __future__ import annotations

from contextlib import asynccontextmanager
import threading

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .agent.runtime import DeepSeekHarnessRuntime
from .core.config import Settings
from .core.db import create_pool, wait_for_database_and_migrate
from .core.errors import RequestIdMiddleware, install_error_handlers
from .domain.reid import OccupancyRegistry
from .routes.events import router as events_router
from .routes.frontend import router as frontend_router
from .routes.media import router as media_router
from .routes.parcels import router as parcels_router
from .routes.profiles import router as profiles_router
from .routes.agent import router as agent_router
from .routes.db_query import router as db_query_router


def create_app(
    settings: Settings | None = None,
    agent_runtime: DeepSeekHarnessRuntime | None = None,
) -> FastAPI:
    resolved = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = resolved
        app.state.pool = None
        app.state.agent_runtime = agent_runtime or DeepSeekHarnessRuntime(resolved)
        app.state.agent_active_sessions = set()
        app.state.agent_active_lock = threading.Lock()
        app.state.reid_occupancy = OccupancyRegistry(ttl_seconds=resolved.occupancy_ttl_seconds)
        if resolved.run_migrations:
            wait_for_database_and_migrate(resolved)
            app.state.pool = create_pool(resolved)
        try:
            yield
        finally:
            pool = getattr(app.state, "pool", None)
            if pool is not None:
                pool.close()

    app = FastAPI(title="BayHack Security Backend", version="0.4.0", lifespan=lifespan)
    app.state.settings = resolved
    app.state.pool = None
    app.state.agent_runtime = agent_runtime or DeepSeekHarnessRuntime(resolved)
    app.state.agent_active_sessions = set()
    app.state.agent_active_lock = threading.Lock()
    app.state.reid_occupancy = OccupancyRegistry(ttl_seconds=resolved.occupancy_ttl_seconds)
    app.add_middleware(RequestIdMiddleware)
    install_error_handlers(app)
    app.include_router(media_router)
    app.include_router(frontend_router)
    app.include_router(profiles_router)
    app.include_router(events_router)
    app.include_router(parcels_router)
    app.include_router(agent_router)
    app.include_router(db_query_router)

    @app.get("/health", include_in_schema=False)
    async def health(request: Request) -> JSONResponse:
        pool = getattr(request.app.state, "pool", None)
        if pool is None:
            return JSONResponse(status_code=503, content={"status": "unavailable"})
        try:
            with pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                    cur.fetchone()
        except psycopg.Error:
            return JSONResponse(status_code=503, content={"status": "unavailable"})
        return JSONResponse(content={"status": "ok"})

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
