"""What the site sends and what it gets back."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=40_000)


class State(BaseModel):
    """Everything the site keeps about the customer that the assistant needs."""
    profile: Optional[Dict[str, Any]] = None
    business: Dict[str, Optional[str]] = Field(default_factory=dict)
    history: List[HistoryMessage] = Field(default_factory=list, max_length=100)
    jobs: List[Dict[str, Any]] = Field(default_factory=list, max_length=500)
    scheduled_this_month: int = 0
    actions: List[Dict[str, Any]] = Field(default_factory=list, max_length=200)
    contacts: List[Dict[str, Any]] = Field(default_factory=list, max_length=500)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=12_000)
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    marketing_plan: str = "free"
    language: str = "he"
    in_app: bool = False
    social_tokens: Dict[str, str] = Field(default_factory=dict)
    social_page_ids: Dict[str, Optional[str]] = Field(default_factory=dict)
    # {app_name, app_url, app_desc}, when the customer comes from the builder.
    app_context: Optional[Dict[str, Optional[str]]] = None
    state: State = Field(default_factory=State)


class ChatResponse(BaseModel):
    response: str
    session_id: str
    onboarding_complete: bool
    business_name: str
    usage: Dict[str, Any]
    state: Dict[str, Any]


class PublishRequest(BaseModel):
    platform: str
    content: str = Field(default="", max_length=12_000)
    media_urls: List[str] = Field(default_factory=list, max_length=4)
    token: str = Field(min_length=1)
    page_id: Optional[str] = ""
    language: str = "he"


class PublishResponse(BaseModel):
    success: bool
    post_id: str = ""
    post_url: str = ""
    error: str = ""
    note: str = ""
