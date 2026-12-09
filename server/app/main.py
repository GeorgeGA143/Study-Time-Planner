from contextlib import asynccontextmanager

from app.core.config import settings
from app.core.constants import ACCOUNTS_DIR, ATTENDANCE_DIR, SCHEDULES_DIR
from app.routers import accounts, attendance, auth, schedules
from app.services import accounts as accounts_service
from app.services.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ServiceError,
)
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

_STATUS = {NotFoundError: 404, ConflictError: 409, ForbiddenError: 403}


@asynccontextmanager
async def lifespan(app: FastAPI):
    for d in (ACCOUNTS_DIR, SCHEDULES_DIR, ATTENDANCE_DIR):
        d.mkdir(parents=True, exist_ok=True)
    await accounts_service.ensure_owner()
    yield


app = FastAPI(
    title="Schedule Server",
    lifespan=lifespan,
    docs_url="/docs" if settings.debug else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.debug else None,
)


@app.exception_handler(ServiceError)
async def service_error_handler(_: Request, exc: ServiceError):
    body = {"detail": str(exc)}
    if exc.payload:
        body.update(exc.payload)
    return JSONResponse(body, status_code=_STATUS.get(type(exc), 400))


@app.exception_handler(ValueError)
async def value_error_handler(_: Request, exc: ValueError):
    # например, невалидный id из safe_name()
    return JSONResponse({"detail": str(exc)}, status_code=400)


for r in (auth.router, accounts.router, schedules.router, attendance.router):
    app.include_router(r)


@app.get("/health")#, include_in_schema=False)
async def health():
    return {"status": "ok"}
