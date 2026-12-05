from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.services.document_service import resume_interrupted_extractions
from fastapi.middleware.cors import CORSMiddleware
from app.core.csrf import csrf_protection
from app.api.v1.router import api_router
import os
from dotenv import load_dotenv

load_dotenv()

origin = [
    item.strip()
    for item in os.getenv("FRONTEND_ORIGINS", "").split(",")
    if item.strip()
]


@asynccontextmanager
async def lifespan(_: FastAPI):
    # resume extractions that were interrupted by a server restart
    await resume_interrupted_extractions()
    yield


app = FastAPI(
    title="Mutual Funds API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=origin,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)

app.state.allowed_origins = origin

app.middleware("http")(csrf_protection)

app.include_router(api_router, prefix="/api/v1")