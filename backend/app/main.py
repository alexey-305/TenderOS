from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routers import ai, analytics, auth, nmck, notifications, saved_tenders, search_metadata, search_templates, sources, tenders

app = FastAPI(title="Tender Aggregator API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(tenders.router)
app.include_router(saved_tenders.router)
app.include_router(search_templates.router)
app.include_router(search_metadata.router)
app.include_router(sources.router)
app.include_router(nmck.router)
app.include_router(ai.router)
app.include_router(analytics.router)
app.include_router(notifications.router)


@app.get("/api/health")
async def health():
    return {"status": "ok"}
