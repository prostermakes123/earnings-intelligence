"""Transcript persistence pipeline shared by the API and the seeder."""
from __future__ import annotations

import json
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .analytics import get_settings
from .models import (
    Company,
    EarningsCall,
    FinancialEvent,
    Notification,
    SegmentSentiment,
    SentimentResult,
    Transcript,
    TranscriptSegment,
    User,
)
from .nlp.engine import Analysis, analyze_transcript


def get_local_user(session: Session) -> User:
    user = session.scalar(select(User).order_by(User.id))
    if user is None:
        user = User(email="local@earnings-intelligence.app")
        session.add(user)
        session.commit()
    return user


def find_or_create_company(
    session: Session,
    ticker: str,
    company_name: str | None = None,
    industry: str | None = None,
    exchange: str | None = None,
) -> Company:
    ticker = ticker.upper().strip()
    company = session.scalar(select(Company).where(Company.ticker == ticker))
    if company:
        return company
    company = Company(
        ticker=ticker,
        company_name=company_name or ticker,
        industry=industry or "Unknown",
        exchange=exchange or "",
    )
    session.add(company)
    session.commit()
    return company


def store_analysis(
    session: Session,
    call: EarningsCall,
    raw_text: str,
    source_type: str = "paste",
    model_name: str = "lexicon",
) -> tuple[Analysis, Transcript]:
    analysis = analyze_transcript(raw_text, model_name)

    existing = session.scalar(select(Transcript).where(Transcript.earnings_call_id == call.id))
    if existing:
        session.delete(existing)
        session.flush()

    transcript = Transcript(
        earnings_call_id=call.id,
        original_text=raw_text,
        processed_text=analysis.cleaned_text,
        source_type=source_type,
    )
    session.add(transcript)
    session.flush()

    segment_ids: dict[int, int] = {}
    for seg in analysis.segments:
        row = TranscriptSegment(
            transcript_id=transcript.id,
            speaker=seg.speaker,
            speaker_role=seg.role,
            section=seg.section,
            text=seg.text,
            start_position=seg.start,
            end_position=seg.end,
            ordinal=seg.ordinal,
        )
        session.add(row)
        session.flush()
        segment_ids[seg.ordinal] = row.id
        session.add(
            SegmentSentiment(
                segment_id=row.id,
                sentiment_label=seg.label,
                sentiment_score=seg.score,
                confidence=seg.confidence,
                financial_topic=", ".join(seg.topics),
                forward_looking=seg.forward_looking,
                importance=seg.importance,
            )
        )

    session.add(
        SentimentResult(
            transcript_id=transcript.id,
            model_name=analysis.model_name,
            overall_score=analysis.overall_score,
            sentiment_label=analysis.label,
            confidence=analysis.confidence,
            management_score=analysis.management_score,
            forward_looking_pct=analysis.forward_looking_pct,
            positive_count=analysis.counts["positive"],
            neutral_count=analysis.counts["neutral"],
            negative_count=analysis.counts["negative"],
            topics_json=json.dumps(analysis.topics),
            summary_json=json.dumps(
                {
                    "findings": analysis.findings,
                    "outlook": analysis.outlook,
                    "timeline": analysis.timeline,
                }
            ),
        )
    )

    for finding in analysis.findings:
        session.add(
            FinancialEvent(
                transcript_id=transcript.id,
                segment_id=segment_ids.get(finding["ordinal"]),
                event_type=finding["event_type"],
                description=finding["description"],
                transcript_evidence=finding["evidence"],
                importance=finding["importance"],
                sentiment_score=finding["sentiment_score"],
                topic=finding["topic"],
            )
        )

    call.transcript_status = "analyzed"
    session.commit()
    return analysis, transcript


def notify_new_analysis(
    session: Session,
    company: Company,
    call: EarningsCall,
    transcript: Transcript,
    analysis: Analysis,
    previous_score: float | None,
) -> list[Notification]:
    settings = get_settings(session)
    user = get_local_user(session)
    link = f"/results/{transcript.id}"
    existing = session.scalar(
        select(Notification).where(Notification.link == link, Notification.user_id == user.id)
    )
    if existing:
        return []

    created: list[Notification] = []
    if settings.get("notify_on_new_analysis", True):
        created.append(
            Notification(
                user_id=user.id,
                company_id=company.id,
                notification_type="new_analysis",
                severity="info",
                message=(
                    f"{company.ticker} {call.fiscal_quarter} {call.fiscal_year} transcript analyzed: "
                    f"{analysis.label} ({analysis.overall_score:+.2f}, {analysis.confidence:.0%} confidence)."
                ),
                link=link,
            )
        )

    if previous_score is not None and settings.get("notify_on_drift", True):
        delta = analysis.overall_score - previous_score
        threshold = float(settings.get("drift_threshold", 0.15))
        if abs(delta) >= threshold:
            created.append(
                Notification(
                    user_id=user.id,
                    company_id=company.id,
                    notification_type="sentiment_change",
                    severity="warning" if delta < 0 else "success",
                    message=(
                        f"{company.ticker} sentiment {'fell' if delta < 0 else 'rose'} {abs(delta):.2f} "
                        f"to {analysis.overall_score:+.2f} versus the prior call."
                    ),
                    link=link,
                )
            )

    if settings.get("notify_on_guidance_change", True):
        guidance = next((t for t in analysis.topics if t["topic"] == "Future Guidance"), None)
        if guidance and abs(guidance["score"]) >= 0.25:
            created.append(
                Notification(
                    user_id=user.id,
                    company_id=company.id,
                    notification_type="guidance_change",
                    severity="warning" if guidance["score"] < 0 else "success",
                    message=(
                        f"{company.ticker} guidance language was {guidance['label']} "
                        f"({guidance['score']:+.2f} across {guidance['count']} segments)."
                    ),
                    link=link,
                )
            )

    session.add_all(created)
    session.commit()
    return created
