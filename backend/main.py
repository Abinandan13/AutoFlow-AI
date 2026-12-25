"""Main entry point for the AutoFlow AI FastAPI backend."""

from contextlib import asynccontextmanager
import logging
from collections.abc import AsyncGenerator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.config import settings
from backend.models.database import init_db
from backend.routes.ai_routes import router as ai_router
from backend.routes.email_routes import router as email_router
from backend.routes.excel_routes import router as excel_router
from backend.routes.file_routes import router as file_router
from backend.routes.health_routes import router as health_router
from backend.routes.history_routes import router as history_router
from backend.routes.pdf_routes import router as pdf_router

# Configure basic application logging
logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    """Initialize database tables safely on application startup."""
    init_db()
    yield


# Initialize FastAPI application
app = FastAPI(
    title="AutoFlow AI",
    description="Intelligent Task Automation Platform API",
    version="0.1.0",
    debug=settings.debug,
    lifespan=lifespan,
)

# Enable CORS for local frontend development
allow_credentials = "*" not in settings.allowed_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Exception handlers for consistent JSON error responses
@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Handle HTTP errors such as 404 Not Found or 405 Method Not Allowed."""
    logger.warning("HTTP %s on %s: %s", exc.status_code, request.url.path, exc.detail)
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "status": "error",
            "message": str(exc.detail),
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Handle request validation errors with structured error details."""
    logger.warning("Validation error on %s: %s", request.url.path, exc.errors())
    return JSONResponse(
        status_code=422,
        content={
            "status": "error",
            "message": "Invalid request parameters",
            "details": exc.errors(),
        },
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Handle unexpected server errors without leaking internal details in production."""
    logger.exception("Unhandled error on %s: %s", request.url.path, exc)
    error_message = str(exc) if settings.debug else "An unexpected internal server error occurred"
    return JSONResponse(
        status_code=500,
        content={
            "status": "error",
            "message": error_message,
        },
    )


# Register routers
app.include_router(health_router)
app.include_router(ai_router)
app.include_router(pdf_router)
app.include_router(excel_router)
app.include_router(file_router)
app.include_router(email_router)
app.include_router(history_router)


# Root endpoint
@app.get("/", tags=["Root"], summary="Welcome endpoint")
async def root() -> dict[str, str]:
    """Return a welcome message and the project name."""
    return {
        "status": "success",
        "project": settings.app_name,
        "message": f"Welcome to {settings.app_name} - Intelligent Task Automation Platform",
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "backend.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
    )
