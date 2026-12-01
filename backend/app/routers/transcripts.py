from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import MAX_UPLOAD_BYTES
from ..db import get_db
from ..deps import rate_limit
from ..extract import ExtractionError, extract_text
from ..models import Company, EarningsCall, Notification, SentimentResult, Transcript
from ..pipeline import find_or_create_company, notify_new_analysis, store_analysis
from ..services import call_brief, result_payload

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/transcripts", tags=["transcripts"])

MODELS = {"lexicon", "finbert"}


class AnalyzeTextRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=12)
    company_name: str | None = None
    industry: str | None = None
    exchange: str | None = None
    fiscal_quarter: str
    fiscal_year: int = Field(ge=2000, le=2100)
    earnings_date: date
    text: str = Field(min_length=200)
    model: str = "lexicon"
    replace: bool = False

    @field_validator("ticker")
    @classmethod
    def normalize_ticker(cls, value: str) -> str:
        return value.upper().strip()

    @field_validator("fiscal_quarter")
    @classmethod
    def validate_quarter(cls, value: str) -> str:
        value = value.upper().strip()
        if value not in {"Q1", "Q2", "Q3", "Q4"}:
            raise ValueError("fiscal_quarter must be Q1-Q4")
        return value

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str) -> str:
        value = value.lower().strip()
        if value not in MODELS:
            raise ValueError("model must be 'lexicon' or 'finbert'")
        return value


def _previous_score(session: Session, company: Company, before: date) -> float | None:
    row = session.execute(
        select(SentimentResult.overall_score)
        .join(Transcript, Transcript.id == SentimentResult.transcript_id)
        .join(EarningsCall, EarningsCall.id == Transcript.earnings_call_id)
        .where(EarningsCall.company_id == company.id, EarningsCall.earnings_date < before)
        .order_by(EarningsCall.earnings_date.desc())
        .limit(1)
    ).first()
    return row[0] if row else None


def _analyze(
    session: Session,
    company: Company,
    quarter: str,
    year: int,
    earnings_date: date,
    text: str,
    model: str,
    source_type: str,
    replace: bool,
) -> dict:
    existing = session.scalar(
        select(EarningsCall).where(
            EarningsCall.company_id == company.id,
            EarningsCall.fiscal_year == year,
            EarningsCall.fiscal_quarter == quarter,
        )
    )
    if existing and not replace:
        raise HTTPException(
            status_code=409,
            detail=(
                f"{company.ticker} {quarter} {year} already exists. "
                "Set replace=true to re-analyze that period."
            ),
        )

    call = existing or EarningsCall(
        company_id=company.id,
        fiscal_quarter=quarter,
        fiscal_year=year,
        earnings_date=earnings_date,
        transcript_source=source_type,
        transcript_status="pending",
    )
    call.earnings_date = earnings_date
    call.transcript_source = source_type
    if existing is None:
        session.add(call)
        session.commit()

    previous = _previous_score(session, company, earnings_date)
    try:
        analysis, transcript = store_analysis(session, call, text, source_type=source_type, model_name=model)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    notify_new_analysis(session, company, call, transcript, analysis, previous)
    return {
        "transcript_id": transcript.id,
        "call_id": call.id,
        "ticker": company.ticker,
        "period": f"{quarter} {year}",
        "score": analysis.overall_score,
        "label": analysis.label,
        "confidence": analysis.confidence,
        "management_score": analysis.management_score,
        "counts": analysis.counts,
        "findings": len(analysis.findings),
        "segments": len(analysis.segments),
        "model_name": analysis.model_name,
        "is_demo": source_type == "demo_fixture",
    }


@router.post("/analyze-text", dependencies=[Depends(rate_limit("analyze", limit=20, window_seconds=60))])
def analyze_text(payload: AnalyzeTextRequest, session: Session = Depends(get_db)):
    company = find_or_create_company(
        session, payload.ticker, payload.company_name, payload.industry, payload.exchange
    )
    return _analyze(
        session,
        company,
        payload.fiscal_quarter,
        payload.fiscal_year,
        payload.earnings_date,
        payload.text,
        payload.model,
        "paste",
        payload.replace,
    )


@router.post("/upload", dependencies=[Depends(rate_limit("upload", limit=20, window_seconds=60))])
async def upload_transcript(
    file: UploadFile = File(...),
    ticker: str = Form(...),
    fiscal_quarter: str = Form(...),
    fiscal_year: int = Form(...),
    earnings_date: str = Form(...),
    company_name: str | None = Form(default=None),
    industry: str | None = Form(default=None),
    exchange: str | None = Form(default=None),
    model: str = Form(default="lexicon"),
    replace: bool = Form(default=False),
    session: Session = Depends(get_db),
):
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413, detail=f"File exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit"
        )
    try:
        text = extract_text(file.filename or "", content)
    except ExtractionError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    if len(text.strip()) < 200:
        raise HTTPException(status_code=422, detail="Extracted text is too short to analyze")

    try:
        parsed_date = date.fromisoformat(earnings_date)
    except ValueError:
        raise HTTPException(status_code=400, detail="earnings_date must be YYYY-MM-DD") from None

    quarter = fiscal_quarter.upper().strip()
    if quarter not in {"Q1", "Q2", "Q3", "Q4"}:
        raise HTTPException(status_code=400, detail="fiscal_quarter must be Q1-Q4")
    model = model.lower().strip()
    if model not in MODELS:
        raise HTTPException(status_code=400, detail="model must be 'lexicon' or 'finbert'")

    company = find_or_create_company(session, ticker, company_name, industry, exchange)
    return _analyze(
        session, company, quarter, fiscal_year, parsed_date, text, model, "upload", replace
    )


@router.get("")
def list_transcripts(limit: int = 25, session: Session = Depends(get_db)):
    rows = session.execute(
        select(EarningsCall, Company, Transcript)
        .join(Company, Company.id == EarningsCall.company_id)
        .join(Transcript, Transcript.earnings_call_id == EarningsCall.id)
        .where(Company.is_benchmark.is_(False))
        .order_by(EarningsCall.created_at.desc())
        .limit(min(limit, 100))
    ).all()
    return {"transcripts": [call_brief(call, company, transcript) for call, company, transcript in rows]}


@router.get("/{transcript_id}")
def get_transcript(transcript_id: int, session: Session = Depends(get_db)):
    transcript = session.get(Transcript, transcript_id)
    if transcript is None:
        raise HTTPException(status_code=404, detail="Transcript not found")
    return result_payload(session, transcript)


@router.get("/{transcript_id}/results")
def get_transcript_results(transcript_id: int, session: Session = Depends(get_db)):
    return get_transcript(transcript_id, session)


@router.delete("/{transcript_id}")
def delete_transcript(transcript_id: int, session: Session = Depends(get_db)):
    transcript = session.get(Transcript, transcript_id)
    if transcript is None:
        raise HTTPException(status_code=404, detail="Transcript not found")
    call = transcript.earnings_call
    session.execute(delete(Notification).where(Notification.link == f"/results/{transcript_id}"))
    session.delete(call)
    session.commit()
    return {"deleted": transcript_id}
