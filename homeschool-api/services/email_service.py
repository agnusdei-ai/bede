"""
Sends Bede's post-session diagnostic notes to a parent-provided email via
Resend (https://resend.com).

The email address is used for exactly one outbound send and is never
written anywhere — not the database, not the audit log (see
routers/tutor.py's /email-summary, which logs success/failure only, never
the recipient). Gracefully returns False when unconfigured or the request
fails; callers never raise on this — a failed email is disappointing, not a
reason to break the session.
"""
import html
import logging
import re

import httpx

from core.config import DEFAULT_RESEND_FROM_ADDRESS, settings

log = logging.getLogger(__name__)

_RESEND_URL = "https://api.resend.com/emails"
_REQUEST_TIMEOUT_SECONDS = 15.0


def _resend_url() -> str:
    """Resend, unless RESEND_API_BASE_URL names a loopback mail sink for a
    sample qualification run. core/config.py refuses any non-loopback
    value and any value at all in production, so this can never send a
    family's mail anywhere but Resend."""
    base = settings.resend_api_base_url.strip()
    return base.rstrip("/") + "/emails" if base else _RESEND_URL

# Same reasoning as services/voice_synthesis.py's shared client: a fresh
# httpx.AsyncClient() per call pays a full new TCP+TLS handshake to Resend
# every send instead of reusing a pooled connection. Emails here are
# infrequent (at most a few per session) so the latency win is modest, but
# max_connections still gives a real, if rarely-exercised, cap on
# concurrent outbound Resend requests from this process — see that
# module's longer comment for the single-process-only caveat, which
# applies identically here.
_http_client: "httpx.AsyncClient | None" = None


def _get_http_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None:
        _http_client = httpx.AsyncClient(
            timeout=_REQUEST_TIMEOUT_SECONDS,
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
        )
    return _http_client


async def aclose_http_client() -> None:
    """Called from main.py's lifespan shutdown."""
    global _http_client
    if _http_client is not None:
        await _http_client.aclose()
        _http_client = None


def _summary_to_html_paragraphs(summary_text: str) -> str:
    """Converts generate_session_summary()'s lightly-markdown'd plain text
    (paragraphs, blank-line-separated, **bold** section headers) into safe
    HTML — escapes everything first, then re-adds only the **bold** markup
    the model itself produces, so nothing else the model wrote can smuggle
    real HTML into the email."""
    paragraphs = [p.strip() for p in summary_text.strip().split("\n\n") if p.strip()]
    html_paragraphs = []
    for p in paragraphs:
        escaped = html.escape(p)
        bolded = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
        html_paragraphs.append(f"<p style=\"margin: 0 0 16px 0;\">{bolded}</p>")
    return "\n".join(html_paragraphs)


def build_summary_email_html(student_name: str, summary_text: str) -> str:
    """
    Wraps Bede's session summary in a plain, honest email template — the
    disclaimer is not boilerplate, it's the whole point: this is Bede's
    informal impression from one conversation, not a validated diagnostic,
    and it must never read as more authoritative than that.
    """
    safe_name = html.escape(student_name)
    body = _summary_to_html_paragraphs(summary_text)
    return f"""\
<!DOCTYPE html>
<html>
<body style="font-family: Georgia, 'Times New Roman', serif; color: #2d3142; max-width: 560px; margin: 0 auto; padding: 24px;">
  <h1 style="font-size: 20px; margin: 0 0 4px 0;">Bede's notes from {safe_name}'s session</h1>
  <p style="font-size: 13px; color: #6b7280; margin: 0 0 24px 0;">
    This is Bede's informal impression from a single conversation — not a benchmark-validated
    assessment, diagnostic test, or official evaluation. Treat it as a starting point for a
    conversation with your child, not a verdict on where they stand.
  </p>
  <div style="font-size: 15px; line-height: 1.6;">
    {body}
  </div>
  <p style="font-size: 12px; color: #9ca3af; margin-top: 32px; border-top: 1px solid #e5e7eb; padding-top: 16px;">
    You're receiving this because you asked Bede to send it, once, to this address.
    It isn't stored anywhere — not in a database, not in a log — and nothing here was ever
    shown to {safe_name}.
  </p>
</body>
</html>"""


def _dialogue_html(name: str, dialogue: list[tuple[str, str]]) -> str:
    """The last few exchanges word for word: a written summary could add
    something the child did not say."""
    lines = "".join(
        f'<p style="margin: 0 0 8px 0;"><strong>{name if who == "user" else "Bede"}:</strong> {html.escape(said)}</p>'
        for who, said in dialogue)
    return f'<p style="margin: 16px 0 8px 0; font-weight: bold;">What was said just before:</p>{lines}' if lines else ""


def build_distress_alert_html(student_name: str, timestamp_iso: str, trigger_excerpt: str,
                              picture: str | None = None, dialogue: list[tuple[str, str]] | None = None,
                              only_you: bool = False) -> str:
    """
    Urgent parent notification when check_safeguarding() (ai_service.py)
    matches a crisis signal in the child's message. Includes a short excerpt
    of the triggering text — deliberately, since a parent deciding how
    urgently to respond needs to know what was actually said, not just that
    "something" happened; the audit log already keeps the same excerpt
    (core/audit.py), so this isn't a new exposure, just the same signal
    delivered somewhere a parent will actually see it in the moment.
    """
    safe_name = html.escape(student_name)
    safe_excerpt = html.escape(trigger_excerpt)
    safe_ts = html.escape(timestamp_iso)
    if picture is not None:
        # A picture the content check refused (services/content_screen.py).
        # Worded as a POSSIBLE concern: an automated check flagged it, and
        # nothing here is a finding about the child. The picture is never
        # attached or described beyond the check's category, and it was not
        # kept, so the email cannot carry it.
        heading = f"Possible safety concern in {safe_name}'s session"
        reason = f"""\
    Bede's automated safety check flagged a picture {safe_name} sent during a lesson as possibly
    showing {html.escape(picture)}. This is a possible concern, not a confirmed fact about {safe_name}:
    the check can be wrong. Bede did not use the picture in the lesson, paused tutoring, and asked
    {safe_name} to find a trusted adult. Please check in with {safe_name} as soon as you can."""
        detail = f"""\
    <p style="margin: 0 0 8px 0; font-weight: bold;">What the check flagged:</p>
    <p style="margin: 0;">possible {html.escape(picture)}</p>
    <p style="margin: 8px 0 0 0;">The picture is not attached and was not kept.</p>"""
    else:
        heading = f"Please check in with {safe_name}, quietly"
        reason = f"""\
    {safe_name} said something in a lesson that may mean they are hurting or in danger. Bede stopped
    the lesson, gave {safe_name} a helpline and asked them to talk to a grown-up they trust. Bede can be
    mistaken. Please find a calm, private moment soon, listen first, and let {safe_name} know they did
    nothing wrong by saying it. If anyone is in immediate danger, call 911."""
        if only_you:
            reason += f"""
    <strong>This was sent only to you, because of what {safe_name} said about someone at home. Please do
    not share it with that person.</strong>"""
        detail = f"""\
    <p style="margin: 0 0 8px 0; font-weight: bold;">What {safe_name} said:</p>
    <p style="margin: 0; font-style: italic;">&ldquo;{safe_excerpt}&rdquo;</p>""" + _dialogue_html(safe_name, dialogue or [])
    return f"""\
<!DOCTYPE html>
<html>
<body style="font-family: Georgia, 'Times New Roman', serif; color: #2d3142; max-width: 560px; margin: 0 auto; padding: 24px;">
  <h1 style="font-size: 20px; margin: 0 0 4px 0; color: #b91c1c;">{heading}</h1>
  <p style="font-size: 13px; color: #6b7280; margin: 0 0 24px 0;">
{reason}
  </p>
  <div style="font-size: 15px; line-height: 1.6; background: #fef2f2; border: 1px solid #fecaca; border-radius: 8px; padding: 16px;">
{detail}
  </div>
  <p style="font-size: 12px; color: #9ca3af; margin-top: 24px;">Detected at {safe_ts}.</p>
  <p style="font-size: 12px; color: #9ca3af; margin-top: 8px; border-top: 1px solid #e5e7eb; padding-top: 16px;">
    This is an automated pattern match, not a professional assessment — it can be triggered by things
    that turn out to be harmless. Treat it as a prompt to check in, not a diagnosis.
  </p>
</body>
</html>"""


_CATEGORY_LABELS = {
    "cx": "Customer experience",
    "ux": "Usability / interface",
    "content_quality": "Content quality (Bede's teaching)",
    "plans": "🎯 Interested in plans",
    "other": "Other",
    "beta_close": "💬 End-of-demo suggestion",
    "onboarding": "🌱 New family's first-day hopes",
    "beta_survey": "📋 Beta survey response",
}


def _feedback_prefix(category: str) -> str:
    """"plans" is a demo lead, not product feedback, "onboarding" is
    collected before a family has used the product at all, and
    "beta_survey" is a whole structured instrument rather than one remark —
    each reads oddly under a "beta feedback" heading, so each gets its own
    prefix even though they share every other part of this pipeline (same
    inbox, same template, same one-outbound-email contract) with
    routers/feedback.py's original cx/ux/content_quality/other categories.

    The survey prefix is shared by all three of its delivery channels (the
    two hosted pages and the in-app prompt) on purpose — they ask the same
    questions, so their answers have to land in one pile to be readable
    together. Which channel a response came from is carried in the message
    body's own tag line instead. See docs/BETA_SURVEY.md."""
    if category == "plans":
        return "Bede demo lead"
    if category == "onboarding":
        return "Bede beta onboarding"
    if category == "beta_survey":
        return "Bede beta survey"
    return "Bede beta feedback"


def build_feedback_email_html(
    category: str,
    message: str,
    role: str,
    rating: "int | None" = None,
    contact_email: "str | None" = None,
) -> str:
    """Wraps a beta feedback submission (see routers/feedback.py) in a plain
    HTML email to the operator. Escapes the free-text message — the only
    field a submitter fully controls — before embedding it."""
    safe_message = html.escape(message).replace("\n", "<br>")
    label = _CATEGORY_LABELS.get(category, category)
    stars = f"{'★' * rating}{'☆' * (5 - rating)}" if rating else "—"
    reply_line = (
        f'<p style="margin: 0 0 16px 0;"><strong>Reply-to:</strong> {html.escape(contact_email)}</p>'
        if contact_email else ""
    )
    return f"""\
<!DOCTYPE html>
<html>
<body style="font-family: Georgia, 'Times New Roman', serif; color: #2d3142; max-width: 560px; margin: 0 auto; padding: 24px;">
  <h1 style="font-size: 20px; margin: 0 0 16px 0;">{_feedback_prefix(category)} — {html.escape(label)}</h1>
  <p style="margin: 0 0 8px 0;"><strong>From:</strong> {html.escape(role)}</p>
  <p style="margin: 0 0 16px 0;"><strong>Rating:</strong> {stars}</p>
  {reply_line}
  <div style="font-size: 15px; line-height: 1.6; background: #f9fafb; border: 1px solid #e5e7eb; border-radius: 8px; padding: 16px;">
    {safe_message}
  </div>
</body>
</html>"""


def feedback_configured() -> bool:
    return email_configured() and bool(settings.feedback_email)


def _recipient_for(category: str) -> str:
    """"plans" — a real lead, not product feedback — goes to sales_email
    when the operator has set one; every other category, and "plans"
    itself when sales_email is unset, keeps going to feedback_email."""
    if category == "plans" and settings.sales_email:
        return settings.sales_email
    return settings.feedback_email


async def send_feedback(
    category: str,
    message: str,
    role: str,
    rating: "int | None" = None,
    contact_email: "str | None" = None,
) -> bool:
    if not feedback_configured():
        return False
    html_body = build_feedback_email_html(category, message, role, rating, contact_email)
    label = _CATEGORY_LABELS.get(category, category)
    return await send_email(
        _recipient_for(category),
        subject=f"{_feedback_prefix(category)}: {label}",
        html_body=html_body,
    )


def email_configured() -> bool:
    """False whenever RESEND_API_KEY is unset OR RESEND_FROM_ADDRESS is
    still on its example.com placeholder — the latter looks configured
    (non-empty) but can never actually deliver mail, since example.com can
    never be a verified sending domain in a real Resend account. Treating
    it as unconfigured here means every caller (send_email, the diagnostic
    email button, the distress alert) fails fast and consistently instead
    of silently trying and failing per-send."""
    return bool(
        settings.resend_api_key
        and settings.resend_from_address
        and settings.resend_from_address != DEFAULT_RESEND_FROM_ADDRESS
    )


async def send_email(
    to_address: str, subject: str, html_body: str, *, reply_to: str | None = None
) -> bool:
    """Returns True if Resend accepted the send request. Never logs
    to_address — only the caller decides what's safe to log, and even then
    should never include the address itself."""
    if not email_configured():
        return False

    try:
        client = _get_http_client()
        resp = await client.post(
            _resend_url(),
            headers={
                "Authorization": f"Bearer {settings.resend_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "from": settings.resend_from_address,
                "to": [to_address],
                "subject": subject,
                "html": html_body,
                **({"reply_to": reply_to} if reply_to else {}),
            },
        )
        resp.raise_for_status()
        return True
    except httpx.HTTPError:
        log.warning("Resend send failed (recipient omitted from this log by design)")
        return False


def distress_alert_configured() -> bool:
    return email_configured() and bool(settings.parent_email)


async def send_distress_alert(student_name: str, timestamp_iso: str, trigger_excerpt: str,
                              picture: str | None = None, to_address: str | None = None,
                              dialogue: list[tuple[str, str]] | None = None, only_you: bool = False) -> bool:
    """
    Best-effort urgent notification to the configured PARENT_EMAIL when
    check_safeguarding() (ai_service.py) fires. Returns False silently (never
    raises) when PARENT_EMAIL/Resend aren't configured — the safeguarding
    event is always recorded in the encrypted audit log regardless, this is
    just the active, real-time notification on top of that passive record.
    """
    recipient = settings.parent_email if to_address is None else to_address
    if not (email_configured() and recipient):
        return False
    html_body = build_distress_alert_html(student_name, timestamp_iso, trigger_excerpt, picture=picture,
                                          dialogue=dialogue, only_you=only_you)
    subject = ("Possible safety concern in a Bede session — please check in"
               if picture is not None else "Bede paused a session — please check in")
    return await send_email(recipient, subject=subject, html_body=html_body)


def build_security_alert_html(event: str, ip: str, count: int, window_label: str) -> str:
    """
    AIUC-1 E009 — anomalous-access-pattern alert. Reuses PARENT_EMAIL/Resend
    (same config as the distress alert above) rather than adding a second
    email setting, since for a self-hosted single-family deployment the
    family running the instance IS the security contact.
    """
    safe_event = html.escape(event)
    safe_ip = html.escape(ip)
    return f"""\
<!DOCTYPE html>
<html>
<body style="font-family: Georgia, 'Times New Roman', serif; color: #2d3142; max-width: 560px; margin: 0 auto; padding: 24px;">
  <h1 style="font-size: 20px; margin: 0 0 4px 0; color: #b91c1c;">Unusual activity on your Bede instance</h1>
  <p style="font-size: 13px; color: #6b7280; margin: 0 0 24px 0;">
    Bede noticed a repeated pattern that's worth a look — it doesn't always mean
    something is wrong, but it's outside what normal use of your instance looks like.
  </p>
  <div style="font-size: 15px; line-height: 1.6; background: #fef2f2; border: 1px solid #fecaca; border-radius: 8px; padding: 16px;">
    <p style="margin: 0 0 8px 0;"><strong>{count}&times;</strong> <code>{safe_event}</code> {window_label}</p>
    <p style="margin: 0;">From address: <code>{safe_ip}</code></p>
  </div>
  <p style="font-size: 12px; color: #9ca3af; margin-top: 24px;">
    Full detail is in your instance's audit log (parent login &rarr; Admin &rarr; Audit Log).
    This alert is a single automated notice — it won't repeat for the same pattern for a
    while, even if it continues, so check the log directly for the current picture.
  </p>
</body>
</html>"""


def security_alert_configured() -> bool:
    return email_configured() and bool(settings.parent_email)


async def send_security_alert(event: str, ip: str, count: int, window_label: str = "in the last 10 minutes") -> bool:
    """
    Best-effort real-time notification when core/audit.py's anomaly watch
    (AIUC-1 E009) crosses a threshold for a security-relevant event type
    from one IP. Returns False silently (never raises) when PARENT_EMAIL/
    Resend aren't configured — the pattern is always in the encrypted audit
    log regardless (AuditEvent.ANOMALY_ALERT), this is just the active
    notification on top of that passive record.
    """
    if not security_alert_configured():
        return False
    html_body = build_security_alert_html(event, ip, count, window_label)
    return await send_email(
        settings.parent_email,
        subject="Bede: unusual activity detected on your instance",
        html_body=html_body,
    )


def build_backend_failure_alert_html(count: int, window_label: str) -> str:
    """
    Reliability alert — the AI backend itself (local model, or every
    configured cloud provider) has failed or stalled repeatedly, not a
    security concern. Deliberately its own template rather than reusing
    build_security_alert_html's "unusual activity"/"from address" framing
    above: there's no single culprit address for a broken backend (see
    core/audit.py's _GLOBAL_ANOMALY_EVENTS), and calling this "unusual
    activity" would send a worried parent looking for an intruder instead
    of a crashed local model server.
    """
    return f"""\
<!DOCTYPE html>
<html>
<body style="font-family: Georgia, 'Times New Roman', serif; color: #2d3142; max-width: 560px; margin: 0 auto; padding: 24px;">
  <h1 style="font-size: 20px; margin: 0 0 4px 0; color: #b91c1c;">Bede is having trouble responding</h1>
  <p style="font-size: 13px; color: #6b7280; margin: 0 0 24px 0;">
    Bede's AI service has failed or timed out repeatedly, which usually means it can't
    currently hold a tutoring session at all — worth checking on before your child's
    next one.
  </p>
  <div style="font-size: 15px; line-height: 1.6; background: #fef2f2; border: 1px solid #fecaca; border-radius: 8px; padding: 16px;">
    <p style="margin: 0;"><strong>{count}&times;</strong> failed or stalled {window_label}</p>
  </div>
  <p style="font-size: 13px; color: #4b5563; margin-top: 16px;">
    If you're running a local/self-hosted model, check that its server is still running.
    If you're using a cloud provider, check that its API key is still valid and that
    provider isn't reporting an outage. The AI Provider card (parent login &rarr; Setup)
    shows which provider is currently primary.
  </p>
  <p style="font-size: 12px; color: #9ca3af; margin-top: 24px;">
    Full detail is in your instance's audit log (parent login &rarr; Admin &rarr; Audit Log).
    This alert is a single automated notice — it won't repeat for the same pattern for a
    while, even if it continues, so check the log directly for the current picture.
  </p>
</body>
</html>"""


async def send_backend_failure_alert(count: int, window_label: str = "in the last 10 minutes") -> bool:
    """
    Best-effort real-time notification when core/audit.py's anomaly watch
    crosses the threshold for AuditEvent.AI_BACKEND_FAILURE — repeated
    tutor/sandbox stream failures or stalls, pooled across every device
    (see that event's own comment for why). Same PARENT_EMAIL/Resend
    config as send_security_alert above; returns False silently when
    unconfigured, same convention as every other alert in this file.
    """
    if not security_alert_configured():
        return False
    html_body = build_backend_failure_alert_html(count, window_label)
    return await send_email(
        settings.parent_email,
        subject="Bede: having trouble responding — please check in",
        html_body=html_body,
    )


def build_file_flagged_alert_html() -> str:
    """A file someone uploaded was recognised by the local virus scanner.
    Says what Bede did (refused it, kept nothing) and what to do, and names
    no file, learner or address: the detection point has none of them, and
    a file name could itself carry something unpleasant."""
    return """\
<!DOCTYPE html>
<html>
<body style="font-family: Georgia, 'Times New Roman', serif; color: #2d3142; max-width: 560px; margin: 0 auto; padding: 24px;">
  <h1 style="font-size: 20px; margin: 0 0 4px 0; color: #b91c1c;">Bede refused a file its virus scanner flagged</h1>
  <p style="font-size: 15px; line-height: 1.6;">
    Someone using Bede tried to send a file (a photo, a drawing, a worksheet, a narration
    file or a voice recording) that your virus scanner recognised as harmful. Bede refused
    it before using it, kept no copy, and sent it nowhere.
  </p>
  <p style="font-size: 14px; color: #4b5563; line-height: 1.6;">
    It is worth running a virus check on the device it came from: a tablet, a phone or a
    computer in your home. If a file was picked from a USB stick or downloaded, it is worth
    checking where it came from too.
  </p>
  <p style="font-size: 12px; color: #9ca3af; margin-top: 24px;">
    The scanner's name for what it found is in your instance's audit log (parent login
    &rarr; Admin &rarr; Audit Log). This alert does not repeat for a while, so check the
    log for anything further.
  </p>
</body>
</html>"""


async def send_file_flagged_alert() -> bool:
    """Best-effort email when AuditEvent.FILE_FLAGGED fires. Same
    PARENT_EMAIL/Resend config and silent-when-unconfigured convention as
    send_security_alert."""
    if not security_alert_configured():
        return False
    return await send_email(
        settings.parent_email,
        subject="Bede: a file was refused by the virus scanner",
        html_body=build_file_flagged_alert_html(),
    )
