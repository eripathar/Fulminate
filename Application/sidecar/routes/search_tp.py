from fastapi import APIRouter

from .search_tp_jobs import router as jobs_router
from .search_tp_public import router as public_router
from .search_tp_review import router as review_router

router = APIRouter(prefix="/api/search-tp", tags=["search-tp"])
router.include_router(review_router)
router.include_router(jobs_router)
router.include_router(public_router)
