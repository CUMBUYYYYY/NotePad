"""
Main router for the API.
"""
from fastapi import APIRouter
from app.api.v1 import events
from app.api.v1.events import require_api_auth

api_router = APIRouter()
api_router.include_router(events.router, prefix="/events", tags=["events"])
