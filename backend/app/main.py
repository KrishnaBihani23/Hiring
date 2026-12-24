from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.applications.router import router as applications_router
from app.auth.router import router as auth_router
from app.chat.router import router as chat_router
from app.companies.router import router as companies_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.documents.router import router as documents_router
from app.jobs.router import router as jobs_router
from app.matching.router import router as matching_router
from app.profiles.router import router as profiles_router
from app.resumes.router import router as resumes_router

settings = get_settings()
configure_logging(settings.log_level)

app = FastAPI(title="Hiring API", version="0.1.0")

app.add_middleware(RequestContextMiddleware)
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
app.include_router(resumes_router)
app.include_router(jobs_router)
app.include_router(companies_router)
app.include_router(matching_router)
app.include_router(documents_router)
app.include_router(applications_router)
app.include_router(chat_router)
