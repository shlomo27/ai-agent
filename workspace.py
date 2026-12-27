"""The one customer a request is about.

This service keeps nothing between requests. Whatever it needs to know about a
customer - the accounts they connected, their business, the conversation, the
posts still waiting - arrives with the request, and whatever changed goes back
with the answer, for the site to store.

It used to keep all of that itself, in memory and on its own disk, shared by
every caller: one customer's post could go out on another customer's account,
and every deploy erased the posts that were still waiting to be published.

The workspace travels in a context variable, so two requests that run at the
same moment never see each other's.
"""
from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Set, Tuple

from models.business_profile import BusinessProfile


@dataclass
class Workspace:
    session_id: str = "default"
    plan: str = "free"
    language: str = "he"
    # Inside the phone app prices and upgrades may not be mentioned at all.
    in_app: bool = False
    # Where this service answers, for the pictures it serves itself.
    base_url: str = ""

    # The accounts this customer connected, by network. Nothing else is ever
    # published to: there is no account of ours to fall back on.
    platforms: Dict[str, Any] = field(default_factory=dict)

    app: Dict[str, str] = field(default_factory=dict)
    business: Dict[str, str] = field(default_factory=dict)
    profile: BusinessProfile = field(default_factory=BusinessProfile)
    history: List[Dict[str, str]] = field(default_factory=list)
    jobs: List[Dict[str, Any]] = field(default_factory=list)
    scheduled_this_month: int = 0
    actions: List[Dict[str, Any]] = field(default_factory=list)
    contacts: List[Dict[str, Any]] = field(default_factory=list)

    # Posts already sent to a network while answering this message.
    tried: Set[Tuple[str, str]] = field(default_factory=set)

    # What this request changed.
    profile_changed: bool = False
    new_jobs: List[Dict[str, Any]] = field(default_factory=list)
    cancelled_jobs: List[str] = field(default_factory=list)
    new_actions: List[Dict[str, Any]] = field(default_factory=list)
    new_contacts: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def brand(self) -> str:
        return (
            self.app.get("name")
            or self.profile.business_name
            or self.business.get("name")
            or ""
        )

    def say(self, he: str, en: str) -> str:
        return en if self.language == "en" else he

    def log(self, kind: str, description: str, details: Dict[str, Any] = None, ok: bool = True) -> None:
        self.new_actions.append({
            "type": kind,
            "description": description,
            "details": details or {},
            "status": "completed" if ok else "failed",
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })

    @property
    def changed(self) -> bool:
        return bool(
            self.profile_changed or self.new_jobs or self.cancelled_jobs
            or self.new_actions or self.new_contacts
        )

    def changes(self) -> Dict[str, Any]:
        """What the site has to store after this request."""
        return {
            "profile": self.profile.model_dump(mode="json") if self.profile_changed else None,
            "new_jobs": self.new_jobs,
            "cancelled_jobs": self.cancelled_jobs,
            "new_actions": self.new_actions,
            "new_contacts": self.new_contacts,
        }


_current: ContextVar[Workspace] = ContextVar("workspace")


def enter(workspace: Workspace):
    """Make this the workspace of the running request. Returns a token for leave()."""
    return _current.set(workspace)


def leave(token) -> None:
    _current.reset(token)


def current() -> Workspace:
    """The running request's customer. Raises when there is none: a tool must
    never fall back on somebody else's data."""
    return _current.get()
