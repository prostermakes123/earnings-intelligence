from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from .config import API_TOKEN, CORS_ORIGINS, PROJECT_ROOT
from .db import SessionLocal, init_db
from .models import Company, Transcript
from .nlp.engine import engine_status
from .routers import (
    backtest,
    companies,
    dashboard,
    models_api,
    news,
    notifications,
    predictor,
    sentiment,
    settings_api,
    transcripts,
    watchlist,
)
from .seed import seed_database, seed_model_evaluation

logging.basicConfig(
    level=os.getenv("ECI_LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s :: %(message)s",
)
log = logging.getLogger("earnings-intelligence")

app = FastAPI(
    title="Earnings Call Intelligence API",
    version="1.0.0",
    description=(
        "Earnings-call sentiment analysis, drift detection, event studies and model evaluation. "
        "Sentiment results are research signals, not investment advice."
    ),
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def optional_bearer_auth(request: Request, call_next):
    if API_TOKEN and request.url.path.startswith("/api") and request.url.path != "/api/health":
        if request.headers.get("authorization") != f"Bearer {API_TOKEN}":
            return JSONResponse(status_code=401, content={"detail": "Missing or invalid API token"})
    return await call_next(request)


app.include_router(dashboard.router)
app.include_router(news.router)
app.include_router(companies.router)
app.include_router(transcripts.router)
app.include_router(sentiment.router)
app.include_router(backtest.router)
app.include_router(predictor.router)
app.include_router(models_api.router)
app.include_router(watchlist.router)
app.include_router(notifications.router)
app.include_router(settings_api.router)


@app.get("/api/health", tags=["system"])
def health():
    with SessionLocal() as session:
        return {
            "status": "ok",
            "companies": session.scalar(
                select(func.count(Company.id)).where(Company.is_benchmark.is_(False))
            ) or 0,
            "transcripts": session.scalar(select(func.count(Transcript.id))) or 0,
            "engines": engine_status(),
        }


@app.on_event("startup")
def startup() -> None:
    init_db()
    if os.getenv("ECI_SEED", "1") == "0":
        return
    with SessionLocal() as session:
        try:
            summary = seed_database(session, fetch_prices=os.getenv("ECI_SEED_PRICES", "1") != "0")
            if summary.get("seeded"):
                log.info("Seeded demo dataset: %s", summary)
        except Exception:
            log.exception("Demo seeding failed; the API will start with an empty database")
        try:
            evaluation = seed_model_evaluation(session)
            if evaluation.get("evaluated"):
                log.info("Stored baseline model evaluation: %s", evaluation)
        except Exception:
            log.exception("Baseline model evaluation failed")



@app.on_event("startup")
async def start_auto_refresh() -> None:
    # Keep a reference so the task is not garbage-collected while it sleeps.
    app.state.auto_refresh = asyncio.create_task(news.auto_refresh_loop())

DIST = Path(PROJECT_ROOT) / "frontend" / "dist"
if DIST.exists():
    assets = DIST / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        candidate = DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(DIST / "index.html")
