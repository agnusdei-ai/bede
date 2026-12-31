import asyncio
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from services.adapters.openai_compatible_adapter import backend_failure_detail
from core import report_settings
from core.audit import AuditEvent, audit_from_request, log_event, log_event_nowait
from core.database import get_db
from core.config import settings
from core.env_secret import matches_env_secret
from core.demo_code_session import (
    claim_message as demo_code_claim_message,
)
from core.deps import require_demo_preview, require_educator, require_parent
from core.sse_utils import (
    STREAM_STALL_TIMEOUT_SECONDS, QueueWaitTimeout, busy_message, with_stall_timeout,
)
from models.schemas import ReportLayoutRequest, SandboxChatRequest, SandboxDemoChatRequest, SandboxPagesRequest
from services import ai_service, content_screen, mcp_client, sandbox_pages, weekly_report
from services import moderation_fallback, safety_gate
from services.practice import extract, generate
from services.ai_service import (
    ai_unavailable_response,
    blocked_response,
    demo_quota_response,
    safeguarding_response,
    stream_sandbox_response,
)

from services.adapters import provider_errors
from services.adapters import router as adapter_router

log = logging.getLogger(__name__)

router = APIRouter(prefix="/sandbox", tags=["sandbox"])

_STALL_MESSAGE = "Sorry, that took too long to come through. Could you try sending that again?"
_ERROR_MESSAGE = "Something went wrong on my end. Could you try sending that again?"


def _failure_reasons(exc: BaseException) -> str:
    """ " providers=openai:no_credit,..." for the audit detail, or "" when the
    failure was not every provider refusing."""
    refusals = adapter_router.provider_failures(exc)
    return (" providers=" + ",".join(f"{n}:{c}" for n, c in refusals)) if refusals else ""


def _failure_message(exc: BaseException, *, name_providers: bool, locale: str) -> str:
    """What the adult sees when a turn fails. A signed-in parent or teacher is
    told which provider refused and why, since they are the person who can fix
    it; an anonymous demo visitor gets the plain notice, because a provider's
    billing state is the operator's business and means nothing to them."""
    refusals = adapter_router.provider_failures(exc)
    if not refusals:
        return _ERROR_MESSAGE
    if not name_providers:
        return ai_unavailable_response(locale)
    lines = [f"- {name}: {provider_errors.message_for(code)}" for name, code in refusals]
    return (
        "None of Bede's AI providers could answer that.\n"
        + "\n".join(lines)
        + "\nYou can check them all from Setup, under AI Provider, with \"Check AI providers\"."
    )


def _queue_timeout(request: Request, role: str, subject: str) -> None:
    log.warning("Sandbox turn gave up waiting for a model slot")
    log_event_nowait(
        AuditEvent.MODEL_QUEUE_TIMEOUT, role=role, success=False,
        detail=f"cause=queue subject={subject}", **audit_from_request(request),
    )


@router.post("/educator-chat")
async def educator_chat(
    req: SandboxDemoChatRequest,
    request: Request,
    auth: dict = Depends(require_educator),
):
    """Passkey-authenticated adult planning; no roster, learner records, or MCP."""
    async def event_generator():
        # The lesson turn's two checks (services/safety_gate.py, docs/
        # DECISIONS.md entry 54), worded for a teacher rather than a child.
        gate = await safety_gate.check(
            req.message, surface="sandbox_educator",
            owner=f"educator:{auth.get('sub', '')}",
            role="educator", audit=audit_from_request(request),
        )
        if gate.outcome != safety_gate.CLEAR:
            yield json.dumps({"type": "text", "content": safety_gate.adult_message(gate, auth.get("locale", "en"))})
            yield json.dumps({"type": "done"})
            return
        try:
            async for chunk in with_stall_timeout(stream_sandbox_response(
                conversation_history=req.conversation_history,
                message=req.message,
                custom_instructions=req.custom_instructions,
                verified_educator=True,
                locale=auth.get("locale", "en"),
            )):
                yield chunk
        except QueueWaitTimeout:
            _queue_timeout(request, "educator", "sandbox_educator")
            yield json.dumps({"type": "text", "content": busy_message(auth.get("locale", "en"))})
            yield json.dumps({"type": "done"})
        except asyncio.TimeoutError:
            yield json.dumps({"type": "text", "content": _STALL_MESSAGE})
            yield json.dumps({"type": "done"})
        except Exception as exc:
            # Never log prompt text or a provider's exception payload.
            log.warning("Educator planning service unavailable%s", _failure_reasons(exc))
            yield json.dumps({"type": "text", "content": _failure_message(
                exc, name_providers=True, locale=auth.get("locale", "en"))})
            yield json.dumps({"type": "done"})
    return EventSourceResponse(event_generator(), media_type="text/event-stream")


async def _require_sandbox(sandbox_pin: str) -> None:
    """Ask Bede's second lock, on top of the parent's session."""
    if not settings.sandbox_pin:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sandbox mode is not enabled on this deployment.",
        )
    if not await asyncio.to_thread(matches_env_secret, sandbox_pin, settings.sandbox_pin):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect sandbox PIN")


def _consent_needed(exc: "extract.ConsentRequired") -> HTTPException:
    return HTTPException(status_code=409, detail={
        "consent_required": True,
        "provider": exc.provider,
        "message": f"This would be sent to {exc.provider}. Tick the box to agree.",
    })


@router.get("/pages/route")
async def pages_route(auth: dict = Depends(require_parent)) -> dict:
    """Where uploaded pages would be read, so the parent is told before choosing any."""
    return extract.reading_route()


@router.post("/pages", dependencies=[Depends(content_screen.bind_request)])
async def read_uploaded_pages(
    req: SandboxPagesRequest,
    auth: dict = Depends(require_parent),
) -> dict:
    """Copy a parent's pages out as text through Practice Coach's upload path
    (services/sandbox_pages.py). Nothing is stored."""
    await _require_sandbox(req.sandbox_pin)
    try:
        text, pages_read = await sandbox_pages.read_pages(req)
    except sandbox_pages.TooManyPages as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except extract.ConsentRequired as exc:
        raise _consent_needed(exc) from exc
    except extract.PhotoRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except extract.ContentRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except extract.ReadingUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (extract.ScannerUnavailable, extract.ScreeningUnavailable, extract.UploadBusy) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except generate.QuizFailed as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"text": text, "pages_read": pages_read}


@router.post("/report-settings/propose")
async def propose_report_layout(
    req: ReportLayoutRequest,
    request: Request,
    auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Turn the parent's words into a report layout for them to confirm. Saves
    nothing: PUT /diagnostic/report-settings does, when they say yes."""
    await _require_sandbox(req.sandbox_pin)
    gate = await safety_gate.check(
        req.request, surface="sandbox_report", owner="parent:sandbox",
        role="parent", audit=audit_from_request(request),
    )
    if gate.outcome != safety_gate.CLEAR:
        raise HTTPException(status_code=422, detail=safety_gate.adult_message(gate, auth.get("locale", "en")))
    current = await report_settings.get_sections(db)
    try:
        sections = await weekly_report.propose_layout(ai_service._client, req.request, current)
    except weekly_report.LayoutUnclear:
        raise HTTPException(status_code=422, detail="Bede did not understand that change. Tick the parts you want instead.") from None
    except Exception as exc:
        log.warning("Report layout request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail=_failure_message(
            exc, name_providers=True, locale=auth.get("locale", "en"))) from None
    return {"sections": sections}


@router.post("/chat")
async def chat(
    req: SandboxChatRequest,
    request: Request,
    auth: dict = Depends(require_parent),
):
    """
    Direct-answer chat for testing/exploring Bede's behavior. Requires an
    already-authenticated parent session (require_parent) *plus* the correct
    SANDBOX_PIN on every request — there's no separate sandbox login/token,
    this rides entirely on the parent's existing auth. Disabled outright
    (404) when SANDBOX_PIN isn't configured, same "empty = disabled" pattern
    as DEMO_PIN. Nothing here touches the database — no session, no
    narration assessment, no audit-logged content — see services/ai_service.py's
    stream_sandbox_response.
    """
    await _require_sandbox(req.sandbox_pin)
    # With pages attached, the reply comes from where the pages were allowed to
    # go and nowhere else (no failover to another provider).
    page_client = None
    if req.page_text:
        try:
            page_client = extract._choose_client(req)
        except extract.ConsentRequired as exc:
            raise _consent_needed(exc) from exc
        except extract.ReadingUnavailable as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    async def event_generator():
        # The lesson turn's two checks, before anything (MCP tools included)
        # is loaded or sent (services/safety_gate.py, docs/DECISIONS.md entry
        # 54). Worded for the parent testing Bede: what a child would see.
        gate = await safety_gate.check(
            req.message, surface="sandbox_parent", owner="parent:sandbox",
            role="parent", audit=audit_from_request(request),
        )
        if gate.outcome != safety_gate.CLEAR:
            yield json.dumps({"type": "text", "content": safety_gate.adult_message(gate, auth.get("locale", "en"))})
            yield json.dumps({"type": "done"})
            return
        # External MCP tools (services/mcp_client.py) are reachable HERE and
        # only here: a real parent session that has also presented
        # SANDBOX_PIN. The demo preview below shares stream_sandbox_response
        # but must never share this — see that function's docstring and
        # tests/test_mcp_sandbox_boundary.py.
        external_tools, external_clients = [], {}
        if not req.page_text and mcp_client.is_configured(settings):
            try:
                external_tools, external_clients = await mcp_client.load_external_tools(settings)
            except Exception:
                # An unreachable or misconfigured MCP server must not cost the
                # parent their answer — the sandbox works without it.
                log.warning("Could not load external MCP tools", exc_info=True)
        try:
            async for chunk in with_stall_timeout(stream_sandbox_response(
                conversation_history=req.conversation_history,
                message=req.message,
                custom_instructions=req.custom_instructions,
                external_tools=external_tools,
                client=page_client,
                page_text=req.page_text,
                verified_educator=True,
                external_clients=external_clients,
                audit_context=audit_from_request(request),
                locale=auth.get("locale", "en"),
            )):
                yield chunk
        except QueueWaitTimeout:
            _queue_timeout(request, "parent", "sandbox")
            yield json.dumps({'type': 'text', 'content': busy_message(auth.get("locale", "en"))})
            yield json.dumps({'type': 'done'})
        except asyncio.TimeoutError as exc:
            log.warning("Sandbox stream stalled past %.0fs", STREAM_STALL_TIMEOUT_SECONDS)
            # See core/audit.py's AI_BACKEND_FAILURE — pooled across every
            # tutor/sandbox stream failure regardless of which one hit it,
            # so a parent testing config in the sandbox still contributes
            # to (and benefits from) the same backend-health signal.
            log_event_nowait(
                AuditEvent.AI_BACKEND_FAILURE, role="parent", success=False,
                detail=f"cause={getattr(exc, 'cause', 'stall')} subject=sandbox", **audit_from_request(request),
            )
            yield json.dumps({'type': 'text', 'content': _STALL_MESSAGE})
            yield json.dumps({'type': 'done'})
        except Exception as exc:
            log.exception("Sandbox stream failed mid-turn")
            log_event_nowait(
                AuditEvent.AI_BACKEND_FAILURE, role="parent", success=False,
                detail=(
                    f"cause=exception subject=sandbox "
                    f"{backend_failure_detail(exc)}{_failure_reasons(exc)}"
                ),
                **audit_from_request(request),
            )
            yield json.dumps({'type': 'text', 'content': _failure_message(
                exc, name_providers=True, locale=auth.get("locale", "en"))})
            yield json.dumps({'type': 'done'})
        finally:
            for server_client in external_clients.values():
                try:
                    await server_client.aclose()
                except Exception:
                    log.debug("Closing an MCP client failed", exc_info=True)

    return EventSourceResponse(event_generator(), media_type="text/event-stream")


@router.post("/demo-chat")
async def demo_chat(
    req: SandboxDemoChatRequest,
    request: Request,
    auth: dict = Depends(require_demo_preview),
):
    """
    Public-demo preview of the sandbox above — same direct-answer, relaxed
    persona, reachable via the self-service demo_code login instead of a
    real parent session + SANDBOX_PIN. Unlike the private /chat above, this
    keeps the deterministic safeguarding check as a defensive baseline,
    since anyone who generates a demo_code can reach this, not just the
    deployment's trusted operator.

    The demo-domain restriction was an inline `role != "demo_code"` check in
    this body; it's now the "sandbox.demo_preview" action in
    core/policy.py's table, enforced by require_demo_preview.
    """
    demo_code = auth.get("code", "")
    # The actual LLM10 enforcement point (see core/demo_code_session.py's
    # _MAX_MESSAGES_PER_CODE): one atomic claim, before any model call, so
    # an over-quota turn never reaches stream_sandbox_response below and
    # two concurrent turns cannot both spend the last message.
    demo_quota_exceeded = not await demo_code_claim_message(demo_code)

    async def event_generator():
        if demo_quota_exceeded:
            await log_event(
                AuditEvent.RATE_LIMITED,
                role="demo_code",
                success=False,
                detail="demo_message_quota (sandbox demo preview)",
                **audit_from_request(request),
            )
            yield json.dumps({'type': 'text', 'content': demo_quota_response("en")})
            yield json.dumps({'type': 'done'})
            return

        # Anyone with a demo code can reach this, a child included, so the
        # child's wording applies (services/safety_gate.py, entry 54).
        locale = auth.get("locale", "en")
        gate = await safety_gate.check(
            req.message, surface="sandbox_demo", owner=f"demo_code:{demo_code}",
            role="demo_code", audit=audit_from_request(request),
        )
        if gate.outcome == safety_gate.SAFEGUARDING:
            await log_event(
                AuditEvent.SAFEGUARDING,
                role="demo_code",
                success=True,
                detail=f"trigger={'pattern' if gate.by_regex else 'moderation'} source=sandbox_demo",
                **audit_from_request(request),
            )
            yield json.dumps({'type': 'text', 'content': safeguarding_response(locale)})
            yield json.dumps({'type': 'done'})
            return
        if gate.outcome == safety_gate.BLOCKED:
            yield json.dumps({'type': 'text', 'content': blocked_response(req.message, locale)})
            yield json.dumps({'type': 'done'})
            return
        if gate.outcome == safety_gate.UNCHECKED:
            yield json.dumps({'type': 'text', 'content': moderation_fallback.fallback_response(locale, gate.streak)})
            yield json.dumps({'type': 'done'})
            return

        try:
            async for chunk in with_stall_timeout(stream_sandbox_response(
                conversation_history=req.conversation_history,
                message=req.message,
                custom_instructions=req.custom_instructions,
                locale=auth.get("locale", "en"),
            )):
                yield chunk
        except QueueWaitTimeout:
            _queue_timeout(request, "demo_code", "sandbox_demo")
            yield json.dumps({'type': 'text', 'content': busy_message(auth.get("locale", "en"))})
            yield json.dumps({'type': 'done'})
        except asyncio.TimeoutError as exc:
            log.warning("Sandbox demo stream stalled past %.0fs", STREAM_STALL_TIMEOUT_SECONDS)
            log_event_nowait(
                AuditEvent.AI_BACKEND_FAILURE, role="demo_code", success=False,
                detail=f"cause={getattr(exc, 'cause', 'stall')} subject=sandbox_demo", **audit_from_request(request),
            )
            yield json.dumps({'type': 'text', 'content': _STALL_MESSAGE})
            yield json.dumps({'type': 'done'})
        except Exception as exc:
            log.exception("Sandbox demo stream failed mid-turn")
            log_event_nowait(
                AuditEvent.AI_BACKEND_FAILURE, role="demo_code", success=False,
                detail=(
                    f"cause=exception subject=sandbox_demo "
                    f"{backend_failure_detail(exc)}{_failure_reasons(exc)}"
                ),
                **audit_from_request(request),
            )
            yield json.dumps({'type': 'text', 'content': _failure_message(
                exc, name_providers=False, locale=auth.get("locale", "en"))})
            yield json.dumps({'type': 'done'})

    return EventSourceResponse(event_generator(), media_type="text/event-stream")
