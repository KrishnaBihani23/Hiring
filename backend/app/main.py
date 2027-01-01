import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.applications.router import router as applications_router
from app.auth.router import router as auth_router
from app.chat.router import router as chat_router
from app.companies.router import router as companies_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RateLimitMiddleware, RequestContextMiddleware
from app.discovery.router import router as discovery_router
from app.discovery.worker import DiscoveryWorker
from app.documents.router import router as documents_router
from app.jobs.collector import register_boards_from_site
from app.jobs.router import router as jobs_router
from app.jobs.tasks import BoardSearchTask, refresh_task
from app.matching.tasks import MatchRefreshTask
from app.matching.router import router as matching_router
from app.profile_items.router import router as profile_items_router
from app.profiles.router import router as profiles_router
from app.resumes.processing import ResumeWorker
from app.resumes.router import router as resumes_router

settings = get_settings()
configure_logging(settings.log_level)



@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Resume processing and discovery run in background threads of this
    # process. Their work items are stored in the database, so a restart
    # loses nothing (see resumes/processing.py and discovery/worker.py).
    workers = []
    supabase_ready = bool(settings.supabase_url and settings.supabase_service_role_key)
    if settings.resume_worker_enabled:
        if supabase_ready:
            workers.append(ResumeWorker(settings))
        else:
            logging.getLogger("app").warning("resume_worker_not_started_supabase_not_configured")
    if settings.discovery_worker_enabled:
        if supabase_ready:
            workers.append(DiscoveryWorker(settings, on_saved=register_boards_from_site,
                                           extra_tasks=[refresh_task, BoardSearchTask(),
                                                        MatchRefreshTask()]))
        else:
            logging.getLogger("app").warning("discovery_worker_not_started_supabase_not_configured")
    for worker in workers:
        worker.start()
    try:
        yield
    finally:
        for worker in workers:
            worker.stop()


app = FastAPI(title="Hiring API", version="0.3.0", lifespan=lifespan)

app.add_middleware(RequestContextMiddleware)
app.add_middleware(RateLimitMiddleware, limit=settings.rate_limit_per_minute, window_seconds=60.0)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

register_exception_handlers(app)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


app.include_router(auth_router)
app.include_router(profiles_router)
app.include_router(profile_items_router)
app.include_router(resumes_router)
app.include_router(jobs_router)
app.include_router(companies_router)
app.include_router(discovery_router)
app.include_router(matching_router)
app.include_router(documents_router)
app.include_router(applications_router)
app.include_router(chat_router)
