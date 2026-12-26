"""The web app. Run: uv run uvicorn app.main:app --reload"""

from fastapi import FastAPI

from app.api import health

app = FastAPI(title="Twiggy Genie")
app.include_router(health.router)
