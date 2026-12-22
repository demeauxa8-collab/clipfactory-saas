"""Mount the additive organization API through one existing-app integration point."""

from fastapi import APIRouter

from ..agency import briefs, catalog, exports, library, organizations, reports, reviews

router = APIRouter()
router.include_router(organizations.router)

router.include_router(catalog.router)

router.include_router(library.router)
router.include_router(exports.router)

router.include_router(reviews.router)

router.include_router(briefs.router)

router.include_router(reports.router)
