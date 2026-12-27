"""The marketing assistant of ilmariai.com, as a service for the site.

Only the site can use it (see api/auth.py), and it keeps nothing about
customers: what it needs arrives with each request and what changed goes back
with the answer (see workspace.py).
"""
from __future__ import annotations

import asyncio
import logging
import os
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Any, Dict

from dotenv import load_dotenv

load_dotenv()

from fastapi import Depends, FastAPI, HTTPException, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

import agent  # noqa: E402
import limits  # noqa: E402
import platforms  # noqa: E402
import workspace  # noqa: E402
from api.auth import from_site  # noqa: E402
from api.schemas import ChatRequest, ChatResponse, PublishRequest, PublishResponse  # noqa: E402
from models.business_profile import BusinessProfile  # noqa: E402
from platforms import NetworkError  # noqa: E402
from tools import publishing  # noqa: E402
from tools.errors import ToolError  # noqa: E402
from tools.pictures import UPLOAD_DIR  # noqa: E402

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(levelname)s %(name)s: %(message)s")
# This one prints every address it calls, query and all.
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not os.getenv("ANTHROPIC_API_KEY"):
        logger.error("ANTHROPIC_API_KEY is missing - the assistant cannot answer")
    yield


app = FastAPI(title="ILMARIAI marketing assistant", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")

# Two messages of one conversation are answered one after the other.
_turns: Dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


@app.exception_handler(RequestValidationError)
async def _bad_request(request: Request, exc: RequestValidationError):
    # The default answer repeats what was sent, and that includes tokens.
    where = [".".join(str(p) for p in e.get("loc", ())) for e in exc.errors()]
    logger.warning("bad request to %s: %s", request.url.path, where)
    return JSONResponse(status_code=422, content={"detail": f"Bad request: {', '.join(where)}"})


def _language(value: str) -> str:
    return "en" if value == "en" else "he"


def _base_url(request: Request) -> str:
    """The public address of this service, for the pictures it serves."""
    fixed = os.getenv("PUBLIC_API_URL") or os.getenv("RAILWAY_PUBLIC_DOMAIN")
    if fixed:
        return fixed if fixed.startswith("http") else f"https://{fixed}"
    host = request.headers.get("x-forwarded-host") or request.url.netloc
    scheme = request.headers.get("x-forwarded-proto") or request.url.scheme
    return f"{scheme.split(',')[0].strip()}://{host}"


@app.get("/")
async def root() -> Dict[str, Any]:
    return {"service": "ILMARIAI marketing assistant", "status": "ok"}


@app.post("/api/chat", response_model=ChatResponse, dependencies=[Depends(from_site)])
async def chat(body: ChatRequest, request: Request) -> ChatResponse:
    language, state = _language(body.language), body.state
    app_info = body.app_context or {}
    ws = workspace.Workspace(
        session_id=body.session_id,
        plan=body.marketing_plan,
        language=language,
        in_app=body.in_app,
        base_url=_base_url(request),
        platforms=platforms.for_customer(body.social_tokens, body.social_page_ids),
        app={
            "name": app_info.get("app_name") or "",
            "url": app_info.get("app_url") or "",
            "desc": app_info.get("app_desc") or "",
        },
        business={k: v or "" for k, v in state.business.items()},
        profile=BusinessProfile.load(state.profile),
        history=[m.model_dump() for m in state.history],
        jobs=state.jobs,
        scheduled_this_month=state.scheduled_this_month,
        actions=state.actions,
        contacts=state.contacts,
    )

    try:
        receipt = limits.take(body.session_id, body.marketing_plan, language)
    except limits.TooMany as exc:
        raise HTTPException(status_code=429, detail=str(exc))

    async with _turns[body.session_id]:
        token = workspace.enter(ws)
        try:
            answer = await agent.reply(body.message)
        except agent.Unavailable:
            limits.give_back(body.session_id, receipt)
            raise HTTPException(
                status_code=503,
                detail=ws.say(
                    "העוזר עמוס כרגע. אפשר לנסות שוב בעוד דקה.",
                    "The assistant is busy right now. Please try again in a minute.",
                ),
            )
        except Exception:
            limits.give_back(body.session_id, receipt)
            logger.exception("answering failed")
            raise HTTPException(
                status_code=500,
                detail=ws.say("משהו השתבש. אפשר לנסות שוב.", "Something went wrong. Please try again."),
            )
        finally:
            workspace.leave(token)

    return ChatResponse(
        response=answer,
        session_id=body.session_id,
        onboarding_complete=ws.profile.onboarding_complete,
        business_name=ws.brand,
        usage=limits.usage(body.session_id, body.marketing_plan),
        state=ws.changes(),
    )


@app.post("/api/publish", response_model=PublishResponse, dependencies=[Depends(from_site)])
async def publish(body: PublishRequest) -> PublishResponse:
    """Publish one waiting post, whose time has come."""
    language, name = _language(body.language), publishing.network_name(body.platform)
    ws = workspace.Workspace(
        language=language,
        platforms=platforms.for_customer({name: body.token}, {name: body.page_id or ""}),
    )
    token = workspace.enter(ws)
    try:
        done = await publishing.publish(ws, name, body.content.strip(), body.media_urls)
    except (ToolError, NetworkError) as exc:
        return PublishResponse(success=False, error=exc.text(language))
    except Exception:
        logger.exception("publishing a scheduled post on %s failed", name)
        return PublishResponse(
            success=False,
            error=ws.say(
                "משהו השתבש בזמן הפרסום. כדאי לבדוק בחשבון אם הפוסט עלה",
                "Something went wrong while publishing. Check the account to see whether the post is there",
            ),
        )
    finally:
        workspace.leave(token)
    return PublishResponse(success=True, post_id=done["post_id"], post_url=done["url"], note=" ".join(done["notes"]))


@app.get("/api/usage/{session_id}", dependencies=[Depends(from_site)])
async def usage(session_id: str, plan: str = "free") -> Dict[str, Any]:
    return limits.usage(session_id, plan)
