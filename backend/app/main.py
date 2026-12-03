import asyncio
from contextlib import asynccontextmanager, suppress
from app.api.timesheets import router as timesheets_router
from app.services.attendance_worker import monitor_days
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api.routes import router as api_router
from app.api.auth import router as auth_router
from app.api.admin import router as admin_router
from app.api.system_admin import router as system_admin_router
from app.api.operations import router as operations_router
from app.api.anomalies import router as anomalies_router
from app.api.assistant import router as assistant_router
from app.api.reports import router as reports_router
from app.api.notifications import router as notifications_router
from app.api.face_kiosk import router as face_kiosk_router
from app.api.attendance_evidence import router as attendance_evidence_router
from app.services.face_service import initialize_face_engine


def create_app() -> FastAPI:
    settings.validate_runtime_security()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if settings.face_auto_load_on_startup:
            initialize_face_engine()
        task = asyncio.create_task(monitor_days()) if not _app.dependency_overrides else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    application = FastAPI(
        title=settings.app_name,
        version=settings.version,
        description="HR Attendance Copilot Backend API",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Idempotency-Key"],
    )

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    application.include_router(timesheets_router)
    application.include_router(api_router)
    application.include_router(auth_router)
    application.include_router(admin_router)
    application.include_router(system_admin_router)
    application.include_router(operations_router)
    application.include_router(anomalies_router)
    application.include_router(assistant_router)
    application.include_router(reports_router)
    application.include_router(notifications_router)
    application.include_router(face_kiosk_router)
    application.include_router(attendance_evidence_router)
    return application


app = create_app()
