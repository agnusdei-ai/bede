"""Public-demo usage counts: how many people used the demo, day by day.

Counts a code minted (POST /auth/demo-code), a session started (a code
redeemed at POST /auth/login), a chat turn (a demo message that passed its
quota), and a feature used: the grade chosen, the subject of each turn, and
opening one of the tools in TOOLS. Feature names come from a closed list. Off unless DEMO_USAGE_METRICS_ENABLED is set; only the
public demo (render.yaml) sets it.

How "unique" is counted, and why it is built this way:

- Nothing identifying is stored. Each event keeps only the UTC day, its kind
  and two tokens: an HMAC of the client address, and an HMAC of the address
  plus the browser's user agent. Never the address, the user agent, the demo
  code, a name or a message.
- Each day has its own random salt (DemoUsageSalt), the approach privacy-first
  web analytics use. The salt is deleted once its day is over, so a day's
  tokens cannot be recomputed from an address afterwards, even by someone
  holding SECRET_KEY, and two days' tokens cannot be linked. "Unique" is
  therefore per day; uniques across a week or a month are not knowable by
  design, and the report says so rather than adding daily figures up.
- A finished day is rolled up into DemoUsageDaily (counts only) and its event
  rows are deleted, so a token lives about a day.

What the figures are not: an address is not a person. A school or a family
behind one router counts once; a phone moving between networks can count
more than once. "Visitors" (address plus browser) separates people sharing a
router somewhat better, and is still an estimate.

Three independent copies, so losing any one host or vendor loses nothing:

1. The counts live in this app's own database (DemoUsageDaily and
   DemoUsageFeatureDaily), so they move with any database backup or restore
   (make db-backup) and need no log vendor. GET /admin/demo-usage reads them,
   and ?format=csv exports the whole history as one file to keep anywhere.
2. Each day, when it is rolled up, one log line with its counts is written, so
   whatever host runs the demo keeps a copy in its own logs.
3. Each Sunday's rollup emails the week's counts to FEEDBACK_EMAIL through the
   existing Resend path, when email is configured. A failed or unconfigured
   send is logged and never retried in a loop; copies 1 and 2 still hold it.

Best-effort throughout: recording never blocks or fails a demo request.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import date, datetime, timedelta, timezone

from fastapi import Depends, Request
from sqlalchemy import delete, distinct, func, select
from sqlalchemy.exc import IntegrityError

from core.config import settings

log = logging.getLogger(__name__)

KINDS = ("code_minted", "session_started", "turn", "feature")

# What a "feature" event may name: a closed list, so nothing free-form (a
# typed name, a topic) can ever reach the table.
TOOLS = ("sound_time", "map_practice", "number_time", "practice_coach", "quiz_builder",
         "orators_studio", "voice", "parent_setup")


def _feature_names() -> frozenset[str]:
    from models.schemas import VALID_DEMO_GRADES, Subject
    return frozenset(TOOLS) | {f"subject:{s.value}" for s in Subject} | {f"grade:{g}" for g in VALID_DEMO_GRADES}
ROLLUP_GRACE = timedelta(minutes=10)     # a day is rolled up this long after it ends
MAX_REPORT_DAYS = 366
COUNT_FIELDS = ("codes_minted", "sessions_started", "turns", "unique_ips", "unique_visitors", "active_visitors")
REPORT_NOTE = (
    "Counts per UTC day. 'unique_ips' is distinct client addresses; 'unique_visitors' is distinct "
    "address plus browser. Both are per day only: each day's salt is deleted, so the same person on "
    "two days cannot be recognized, and the totals add daily figures rather than counting people "
    "across the window. An address is not a person: people behind one router count once, and a "
    "phone that changes networks can count more than once."
)


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def _day(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).date().isoformat()


def _token(salt: bytes, *parts: str) -> str:
    return hmac.new(salt, "\x1f".join(parts).encode("utf-8"), hashlib.sha256).hexdigest()


async def _salt_for(db, day: str) -> bytes:
    from core.database import DemoUsageSalt

    for _ in range(3):
        row = await db.get(DemoUsageSalt, day, populate_existing=True)
        if row is not None:
            return row.salt
        db.add(DemoUsageSalt(day=day, salt=secrets.token_bytes(32)))
        try:
            await db.commit()
        except IntegrityError:           # another request created today's salt first; read it
            await db.rollback()
    raise RuntimeError("no salt for the day")


def _valid(kind: str, detail: str | None) -> bool:
    if kind not in KINDS or (kind == "feature") != (detail is not None):
        return False
    return detail is None or detail in _feature_names()


async def record(kind: str, ip: str, user_agent: str, now: datetime | None = None,
                 detail: str | None = None) -> bool:
    """Count one event. Returns whether it was counted; never raises."""
    return await record_many([(kind, detail)], ip, user_agent, now=now) == 1


async def record_many(events: list[tuple[str, str | None]], ip: str, user_agent: str,
                      now: datetime | None = None) -> int:
    """Count several events from one request in one write. Returns how many
    were counted; never raises."""
    events = [(k, d) for k, d in events if _valid(k, d)]
    if not settings.demo_usage_metrics_enabled or not events:
        return 0
    try:
        from core.database import AsyncSessionLocal, DemoUsageEvent

        day = _day(_now(now))
        async with AsyncSessionLocal() as db:
            salt = await _salt_for(db, day)
            ip_token = _token(salt, ip or "unknown")
            visitor_token = _token(salt, ip or "unknown", user_agent or "")
            for kind, detail in events:
                db.add(DemoUsageEvent(day=day, kind=kind, ip_token=ip_token, visitor_token=visitor_token,
                                      detail=detail))
            await db.commit()
        return len(events)
    except Exception as exc:              # noqa: BLE001 — counting must never break the demo
        log.warning("demo usage event not counted (%s)", type(exc).__name__)
        return 0


def record_nowait(kind: str, request, detail: str | None = None,
                  also: list[tuple[str, str | None]] | None = None) -> None:
    """Count an event (and any `also` events) from a request, in one write,
    without adding to its response time."""
    if not settings.demo_usage_metrics_enabled:
        return
    from core.audit import run_in_background

    ip = request.client.host if getattr(request, "client", None) else "unknown"
    run_in_background(record_many([(kind, detail), *(also or [])], ip, request.headers.get("user-agent", "")))


def count_demo_feature(name: str):
    """A route dependency that counts one use of a demo feature. It counts only
    a demo visitor (role demo_code), and resolves require_auth first, so an
    unauthenticated request is refused before anything is counted."""
    if name not in _feature_names():
        raise ValueError(f"unknown demo feature {name!r}")
    from core.deps import require_auth

    async def count_demo_feature(request: Request, auth: dict = Depends(require_auth)) -> None:
        if auth.get("role") == "demo_code":
            record_nowait("feature", request, detail=name)

    return count_demo_feature


def _counts_query(day: str):
    from core.database import DemoUsageEvent as E

    def n(kind):
        return select(func.count()).where(E.day == day, E.kind == kind).scalar_subquery()

    return select(
        n("code_minted"), n("session_started"), n("turn"),
        select(func.count(distinct(E.ip_token))).where(E.day == day).scalar_subquery(),
        select(func.count(distinct(E.visitor_token))).where(E.day == day).scalar_subquery(),
        select(func.count(distinct(E.visitor_token))).where(E.day == day, E.kind == "turn").scalar_subquery(),
    )


async def _live_counts(db, day: str) -> dict:
    row = (await db.execute(_counts_query(day))).one()
    return dict(zip(COUNT_FIELDS, (int(v or 0) for v in row)))


async def _live_features(db, day: str) -> dict:
    from core.database import DemoUsageEvent as E

    rows = await db.execute(select(E.detail, func.count(), func.count(distinct(E.visitor_token)))
                            .where(E.day == day, E.kind == "feature").group_by(E.detail))
    return {name: {"events": int(n), "visitors": int(v)} for name, n, v in rows}


def _day_line(day: str, counts: dict, features: dict) -> str:
    used = " ".join(f"{name}={f['events']}/{f['visitors']}" for name, f in sorted(features.items()))
    return (f"demo usage day={day} " + " ".join(f"{k}={counts[k]}" for k in COUNT_FIELDS)
            + (f" features(events/visitors): {used}" if used else ""))


async def weekly_summary(week_end: str) -> tuple[str, str]:
    """(subject, html) for the seven UTC days ending on `week_end`."""
    end = date.fromisoformat(week_end)
    out = await report(7, now=datetime(end.year, end.month, end.day, 12, tzinfo=timezone.utc))
    rows = "".join(f"<tr><td>{r['day']}</td>" + "".join(f"<td>{r[f]}</td>" for f in COUNT_FIELDS) + "</tr>"
                   for r in out["days"])
    feats = "".join(f"<li>{name}: {f['events']} uses, {f['sum_of_daily_visitors']} visitor-days</li>"
                    for name, f in out["features"].items()) or "<li>none</li>"
    html = (f"<p>Bede public demo, the seven days ending {week_end} (UTC).</p>"
            "<table border='1' cellpadding='4'><tr><th>day</th>"
            + "".join(f"<th>{f}</th>" for f in COUNT_FIELDS) + f"</tr>{rows}</table>"
            f"<p>Features:</p><ul>{feats}</ul><p>{REPORT_NOTE}</p>"
            "<p>The full history is also in the app's database (GET /admin/demo-usage?format=csv) "
            "and in one log line per day.</p>")
    return f"Bede demo usage, week ending {week_end}", html


async def _email_week(week_end: str) -> bool:
    from services import email_service
    if not settings.feedback_email or not email_service.email_configured():
        log.info("demo usage: week ending %s not emailed (email not configured); "
                 "the daily log lines and /admin/demo-usage hold it", week_end)
        return False
    subject, html = await weekly_summary(week_end)
    sent = await email_service.send_email(settings.feedback_email, subject=subject, html_body=html)
    if not sent:
        log.warning("demo usage: week ending %s email failed; the daily log lines and "
                    "/admin/demo-usage hold it", week_end)
    return sent


async def export_csv() -> str:
    """Every stored day as `day,metric,value` rows: the counts, and each
    feature's events and visitors. Counts only, safe to keep anywhere."""
    from core.database import AsyncSessionLocal, DemoUsageDaily, DemoUsageFeatureDaily

    lines = ["day,metric,value"]
    async with AsyncSessionLocal() as db:
        for row in (await db.execute(select(DemoUsageDaily).order_by(DemoUsageDaily.day))).scalars():
            lines += [f"{row.day},{f},{getattr(row, f)}" for f in COUNT_FIELDS]
        for row in (await db.execute(select(DemoUsageFeatureDaily)
                                     .order_by(DemoUsageFeatureDaily.day, DemoUsageFeatureDaily.name))).scalars():
            lines += [f"{row.day},feature:{row.name}:events,{row.events}",
                      f"{row.day},feature:{row.name}:visitors,{row.visitors}"]
    return "\n".join(lines) + "\n"


async def rollup_and_purge(now: datetime | None = None) -> dict:
    """Roll every finished day up into counts, delete its events, and delete
    every salt older than today. Run by main.py's periodic purge."""
    from core.database import (AsyncSessionLocal, DemoUsageDaily, DemoUsageEvent, DemoUsageFeatureDaily,
                               DemoUsageSalt)

    moment = _now(now)
    today, cutoff = _day(moment), _day(moment - ROLLUP_GRACE)
    rolled, week_ends = 0, []
    async with AsyncSessionLocal() as db:
        days = list((await db.execute(select(distinct(DemoUsageEvent.day))
                                     .where(DemoUsageEvent.day < cutoff))).scalars())
        for day in sorted(days):
            counts = await _live_counts(db, day)
            if await db.get(DemoUsageDaily, day) is None:
                features = await _live_features(db, day)
                db.add(DemoUsageDaily(day=day, **counts))
                for name, f in features.items():
                    db.add(DemoUsageFeatureDaily(day=day, name=name, **f))
                rolled += 1
                log.info("%s", _day_line(day, counts, features))      # copy 2: the host's own logs
                if date.fromisoformat(day).isoweekday() == 7:
                    week_ends.append(day)
            else:                         # a straggler after the day was counted: keep the counted day as is
                log.warning("demo usage: late events for an already counted day were dropped")
            await db.execute(delete(DemoUsageEvent).where(DemoUsageEvent.day == day))
            await db.commit()
        salts = await db.execute(delete(DemoUsageSalt).where(DemoUsageSalt.day < today))
        await db.commit()
    emailed = 0
    for week_end in week_ends:                                        # copy 3: the weekly email
        try:
            emailed += await _email_week(week_end)
        except Exception as exc:          # noqa: BLE001 — a summary must never stop the purge
            log.warning("demo usage: weekly summary failed (%s)", type(exc).__name__)
    return {"days_rolled_up": rolled, "salts_deleted": salts.rowcount or 0, "weeks_emailed": emailed}


async def report(days: int = 30, now: datetime | None = None) -> dict:
    """Per-day counts for the last `days` UTC days, today included (today and
    any day not yet rolled up are counted live from its events)."""
    from core.database import AsyncSessionLocal, DemoUsageDaily, DemoUsageEvent, DemoUsageFeatureDaily

    days = max(1, min(int(days), MAX_REPORT_DAYS))
    moment = _now(now)
    wanted = [_day(moment - timedelta(days=k)) for k in range(days)]
    out: dict[str, dict] = {}
    async with AsyncSessionLocal() as db:
        stored = list((await db.execute(select(DemoUsageDaily).where(DemoUsageDaily.day >= wanted[-1]))).scalars())
        stored_features = list((await db.execute(select(DemoUsageFeatureDaily)
                                                 .where(DemoUsageFeatureDaily.day >= wanted[-1]))).scalars())
        for row in stored:
            if row.day in wanted:
                out[row.day] = {f: getattr(row, f) for f in COUNT_FIELDS} | {"final": True, "features": {}}
        for row in stored_features:
            if row.day in out:
                out[row.day]["features"][row.name] = {"events": row.events, "visitors": row.visitors}
        pending = list((await db.execute(select(distinct(DemoUsageEvent.day))
                                         .where(DemoUsageEvent.day >= wanted[-1]))).scalars())
        for day in pending:
            if day in wanted and day not in out:
                out[day] = await _live_counts(db, day) | {"final": False, "features": await _live_features(db, day)}
    rows = [{"day": d, **out.get(d, {f: 0 for f in COUNT_FIELDS} | {"final": d != wanted[0], "features": {}})}
            for d in sorted(wanted)]
    features: dict[str, dict] = {}
    for r in rows:
        for name, f in r["features"].items():
            t = features.setdefault(name, {"events": 0, "sum_of_daily_visitors": 0})
            t["events"] += f["events"]
            t["sum_of_daily_visitors"] += f["visitors"]
    totals = {f: sum(r[f] for r in rows) for f in ("codes_minted", "sessions_started", "turns")}
    totals |= {f"sum_of_daily_{f}": sum(r[f] for r in rows) for f in ("unique_ips", "unique_visitors", "active_visitors")}
    return {"enabled": settings.demo_usage_metrics_enabled, "days": rows, "totals": totals,
            "features": dict(sorted(features.items())), "note": REPORT_NOTE}
