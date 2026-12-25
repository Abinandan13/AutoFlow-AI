"""Health check API routes for AutoFlow AI."""

from fastapi import APIRouter

router = APIRouter(prefix="/api", tags=["Health"])


@router.get("/health", summary="Check backend health")
async def health_check() -> dict[str, str]:
    """Return the current operational status of the backend service."""
    return {
        "status": "success",
        "message": "AutoFlow AI backend is running",
    }
