from fastapi import APIRouter

from ..services import service_state

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str | int | None]:
    """``status`` is ok only while customers' videos are being processed."""
    return await service_state.summary()
