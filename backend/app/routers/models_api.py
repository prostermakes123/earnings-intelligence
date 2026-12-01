from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import rate_limit
from ..models import ModelExperiment
from ..nlp.engine import engine_status
from ..nlp.evaluate import DATASET_VERSION, load_dataset, run_evaluation

router = APIRouter(prefix="/api/models", tags=["model evaluation"])


class EvaluateRequest(BaseModel):
    model: str = "lexicon"


def _experiment_payload(row: ModelExperiment) -> dict:
    return {
        "id": row.id,
        "model_name": row.model_name,
        "dataset_version": row.dataset_version,
        "accuracy": row.accuracy,
        "precision": row.precision,
        "recall": row.recall,
        "f1": row.f1_score,
        "macro_f1": row.macro_f1,
        "weighted_f1": row.weighted_f1,
        "inference_time_ms": row.inference_time_ms,
        "sample_size": row.sample_size,
        "confusion": json.loads(row.confusion_json or "[]"),
        "report": json.loads(row.report_json or "{}"),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.post("/evaluate", dependencies=[Depends(rate_limit("evaluate", limit=10, window_seconds=60))])
def evaluate(payload: EvaluateRequest, session: Session = Depends(get_db)):
    model = payload.model.lower().strip()
    if model not in {"lexicon", "finbert"}:
        raise HTTPException(status_code=400, detail="model must be 'lexicon' or 'finbert'")
    try:
        result = run_evaluation(model)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    experiment = ModelExperiment(
        model_name=result["model_name"],
        dataset_version=result["dataset_version"],
        accuracy=result["accuracy"],
        precision=result["precision"],
        recall=result["recall"],
        f1_score=result["f1"],
        macro_f1=result["macro_f1"],
        weighted_f1=result["weighted_f1"],
        inference_time_ms=result["inference_time_ms"],
        sample_size=result["sample_size"],
        confusion_json=json.dumps(result["confusion"]),
        report_json=json.dumps(
            {
                "per_class": result["per_class"],
                "errors": result["errors"],
                "total_time_ms": result["total_time_ms"],
            }
        ),
    )
    session.add(experiment)
    session.commit()
    return {"id": experiment.id, **result}


@router.get("/performance")
def performance(session: Session = Depends(get_db)):
    experiments = session.scalars(
        select(ModelExperiment).order_by(ModelExperiment.created_at.desc())
    ).all()
    latest: dict[str, ModelExperiment] = {}
    for row in experiments:
        latest.setdefault(row.model_name, row)
    return {
        "engines": engine_status(),
        "dataset": {
            "version": DATASET_VERSION,
            "size": len(load_dataset()),
            "labels": ["positive", "neutral", "negative"],
            "note": (
                "Small manually labeled finance dataset. Metrics are baseline measurements, "
                "not production accuracy claims."
            ),
        },
        "latest": [_experiment_payload(row) for row in latest.values()],
        "experiment_count": len(experiments),
    }


@router.get("/experiments")
def experiments(session: Session = Depends(get_db)):
    rows = session.scalars(
        select(ModelExperiment).order_by(ModelExperiment.created_at.desc()).limit(50)
    ).all()
    return {"experiments": [_experiment_payload(row) for row in rows]}
