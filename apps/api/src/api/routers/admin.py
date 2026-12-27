from collections import Counter
from datetime import UTC, date, datetime, time, timedelta

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from api.deps import AdminUser, SessionDep
from api.models import AudioAsset, LoginEvent, ProcessingJob, Project, User

router = APIRouter(prefix="/v1/admin", tags=["admin"])

TRACKED_JOB_KINDS = ("separation", "guitar_separation", "transcription")


class AnalyticsSummary(BaseModel):
    registered_users: int
    active_users: int
    logins: int
    separations: int
    transcriptions: int
    completed: int
    failed: int
    success_rate: float | None
    average_duration_seconds: float | None
    audio_minutes: float


class TimelinePoint(BaseModel):
    date: date
    logins: int
    separations: int
    transcriptions: int


class RecentLogin(BaseModel):
    occurred_at: datetime
    email: str
    display_name: str | None
    provider: str


class RecentOperation(BaseModel):
    id: str
    created_at: datetime
    kind: str
    state: str
    project_title: str
    user_email: str
    audio_minutes: float | None
    duration_seconds: float | None


class AdminAnalyticsResponse(BaseModel):
    generated_at: datetime
    period_days: int
    period_start: datetime
    summary: AnalyticsSummary
    timeline: list[TimelinePoint]
    states: dict[str, int]
    recent_logins: list[RecentLogin]
    recent_operations: list[RecentOperation]


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _duration_seconds(job: ProcessingJob) -> float | None:
    if job.state not in {"completed", "failed", "cancelled"}:
        return None
    return max(0.0, (_aware(job.updated_at) - _aware(job.created_at)).total_seconds())


@router.get("/analytics", response_model=AdminAnalyticsResponse)
async def analytics(
    _: AdminUser,
    session: SessionDep,
    days: int = Query(default=30, ge=1, le=365),
) -> AdminAnalyticsResponse:
    now = datetime.now(UTC)
    start_day = now.date() - timedelta(days=days - 1)
    period_start = datetime.combine(start_day, time.min, tzinfo=UTC)

    login_rows = (
        await session.execute(
            select(
                LoginEvent.created_at,
                LoginEvent.provider,
                LoginEvent.user_id,
                User.email,
                User.display_name,
            )
            .join(User, User.id == LoginEvent.user_id)
            .where(LoginEvent.created_at >= period_start)
            .order_by(LoginEvent.created_at.desc())
        )
    ).all()

    audio_duration = (
        select(
            AudioAsset.project_id.label("project_id"),
            func.max(AudioAsset.duration_seconds).label("duration_seconds"),
        )
        .where(AudioAsset.kind == "original")
        .group_by(AudioAsset.project_id)
        .subquery()
    )
    operation_rows = (
        await session.execute(
            select(
                ProcessingJob,
                Project.title,
                User.email,
                audio_duration.c.duration_seconds,
            )
            .join(Project, Project.id == ProcessingJob.project_id)
            .join(User, User.id == Project.owner_id)
            .outerjoin(audio_duration, audio_duration.c.project_id == Project.id)
            .where(
                ProcessingJob.kind.in_(TRACKED_JOB_KINDS),
                ProcessingJob.trace_id.is_not(None),
                ProcessingJob.created_at >= period_start,
            )
            .order_by(ProcessingJob.created_at.desc())
        )
    ).all()

    daily: dict[date, Counter[str]] = {
        start_day + timedelta(days=offset): Counter() for offset in range(days)
    }
    for occurred_at, _provider, _user_id, _email, _display_name in login_rows:
        daily[_aware(occurred_at).date()]["logins"] += 1
    for job, _title, _email, _audio_seconds in operation_rows:
        metric = "transcriptions" if job.kind == "transcription" else "separations"
        daily[_aware(job.created_at).date()][metric] += 1

    states = Counter(job.state for job, *_rest in operation_rows)
    separations = sum(
        1 for job, *_rest in operation_rows if job.kind in {"separation", "guitar_separation"}
    )
    transcriptions = sum(1 for job, *_rest in operation_rows if job.kind == "transcription")
    completed = states["completed"]
    failed = states["failed"]
    decided = completed + failed
    completed_durations = [
        duration
        for job, *_rest in operation_rows
        if job.state == "completed" and (duration := _duration_seconds(job)) is not None
    ]
    registered_users = int(
        await session.scalar(select(func.count()).select_from(User)) or 0
    )

    return AdminAnalyticsResponse(
        generated_at=now,
        period_days=days,
        period_start=period_start,
        summary=AnalyticsSummary(
            registered_users=registered_users,
            active_users=len({user_id for _at, _provider, user_id, _email, _name in login_rows}),
            logins=len(login_rows),
            separations=separations,
            transcriptions=transcriptions,
            completed=completed,
            failed=failed,
            success_rate=round(completed * 100 / decided, 1) if decided else None,
            average_duration_seconds=(
                round(sum(completed_durations) / len(completed_durations), 1)
                if completed_durations
                else None
            ),
            audio_minutes=round(
                sum(float(audio_seconds or 0.0) for *_prefix, audio_seconds in operation_rows)
                / 60.0,
                1,
            ),
        ),
        timeline=[
            TimelinePoint(
                date=day,
                logins=counts["logins"],
                separations=counts["separations"],
                transcriptions=counts["transcriptions"],
            )
            for day, counts in daily.items()
        ],
        states=dict(sorted(states.items())),
        recent_logins=[
            RecentLogin(
                occurred_at=_aware(occurred_at),
                email=email,
                display_name=display_name,
                provider=provider,
            )
            for occurred_at, provider, _user_id, email, display_name in login_rows[:25]
        ],
        recent_operations=[
            RecentOperation(
                id=str(job.id),
                created_at=_aware(job.created_at),
                kind=job.kind,
                state=job.state,
                project_title=title,
                user_email=email,
                audio_minutes=(round(float(audio_seconds) / 60.0, 1) if audio_seconds else None),
                duration_seconds=_duration_seconds(job),
            )
            for job, title, email, audio_seconds in operation_rows[:40]
        ],
    )
