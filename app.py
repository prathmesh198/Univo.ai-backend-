"""
Main FastAPI + Socket.IO entry point for UNIVO.AI Backend.
Configures CORS, initializes database tables with startup retry, registers modular routers,
exposes /health readiness checks, and wraps FastAPI with Socket.IO ASGI support.
"""

import socketio
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from config import APP_ENV, CORS_ORIGINS, DATABASE_URL, validate_production_config
from DB.database import get_db, init_db_with_retry
from routes import ai, auth, changes, chat, files, folders, projects, teams
from services.storage import storage_service
from socket_manager import sio

# Validate configuration and create database tables safely on startup
validate_production_config()
init_db_with_retry()

# Initialize FastAPI application
fastapi_app = FastAPI(title="UNIVO.AI Backend", version="1.0.0")

# Allow frontend dev server, Docker frontend, Vercel deployments, and configured production origins
allow_all_origins = not CORS_ORIGINS or "*" in CORS_ORIGINS
fastapi_app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if allow_all_origins else CORS_ORIGINS,
    allow_origin_regex=None if allow_all_origins else r"https://.*\.vercel\.app",
    allow_credentials=not allow_all_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@fastapi_app.get("/")
def home():
    """Root health check endpoint."""
    return {"message": "Welcome to UNIVO.AI Backend", "env": APP_ENV}


@fastapi_app.get("/health")
@fastapi_app.get("/api/health")
def health_check(db: Session = Depends(get_db)):
    """Deployment readiness endpoint verifying database connectivity and file storage mode."""
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(status_code=503, detail="Database unavailable")

    storage_mode, storage_target = storage_service.get_status()
    db_backend = "sqlite" if DATABASE_URL.startswith("sqlite") else ("postgresql" if "postgresql" in DATABASE_URL else "mysql")
    return {
        "status": "healthy",
        "env": APP_ENV,
        "database": db_backend,
        "storage_mode": storage_mode,
        "storage_target": storage_target,
    }


@fastapi_app.get("/db-test")
def database_test(db: Session = Depends(get_db)):
    """Verify database connectivity by executing a lightweight SELECT 1."""
    try:
        db.execute(text("SELECT 1"))
        return {"message": "Database Connected Successfully"}
    except Exception:
        raise HTTPException(status_code=500, detail="Database connection failed")


# Register all modular API routers
fastapi_app.include_router(auth.router, tags=["Auth & Profile"])
fastapi_app.include_router(teams.router, tags=["Teams"])
fastapi_app.include_router(projects.router, tags=["Projects & Tasks"])
fastapi_app.include_router(folders.router, tags=["Folders & Permissions"])
fastapi_app.include_router(files.router, tags=["Files & ZIP Archives"])
fastapi_app.include_router(changes.router, tags=["Change Requests"])
fastapi_app.include_router(chat.router, tags=["Chat & Notifications"])
fastapi_app.include_router(ai.router, tags=["AI Assistant"])

# Wrap FastAPI with Socket.IO ASGI app so both REST (/api/*) and WebSocket (/socket.io/*) run on one port
app = socketio.ASGIApp(sio, other_asgi_app=fastapi_app)
