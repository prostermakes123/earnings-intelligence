"""Demo dataset seeder.

The transcript fixtures below are SYNTHETIC. They exist so the interface and
analytics can be evaluated without credentials, and they are labelled
`demo_fixture` everywhere in the API and UI. Executive names are fictional.
Replace them with real transcripts through the Analyzer for actual research.
Stock prices, by contrast, are real daily closes from the market provider.
"""
from __future__ import annotations

import json
import logging
import random
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .analytics import drift_summary, get_settings
from .models import Company, EarningsCall, ModelExperiment, Notification, Transcript, WatchlistItem
from .nlp.evaluate import run_evaluation
from .pipeline import find_or_create_company, get_local_user, notify_new_analysis, store_analysis

log = logging.getLogger(__name__)

QUARTERS = [
    ("Q1", 2026, date(2026, 2, 18)),
    ("Q2", 2026, date(2026, 5, 20)),
    ("Q3", 2026, date(2026, 8, 19)),
    ("Q4", 2026, date(2026, 11, 11)),
]


@dataclass
class Profile:
    ticker: str
    name: str
    industry: str
    exchange: str
    ceo: str
    cfo: str
    segment: str
    product: str
    region: str
    tones: list[float]


PROFILES = [
    Profile("NVDA", "NVIDIA Corporation", "Semiconductors", "NASDAQ", "Dana Whitfield", "Marcus Chen",
            "data center and gaming", "accelerated computing", "China", [0.52, 0.60, 0.68, 0.63]),
    Profile("AMD", "Advanced Micro Devices", "Semiconductors", "NASDAQ", "Elena Vasquez", "Raj Patel",
            "client and data center", "AI accelerators", "North America", [0.34, 0.44, 0.28, 0.38]),
    Profile("AAPL", "Apple Inc.", "Consumer Electronics", "NASDAQ", "Grace Lin", "Thomas Berger",
            "iPhone and services", "the new device lineup", "Greater China", [0.18, 0.06, 0.14, -0.12]),
    Profile("MSFT", "Microsoft Corporation", "Software & Cloud", "NASDAQ", "Owen Carter", "Amara Diallo",
            "cloud and productivity", "Azure AI services", "Europe", [0.42, 0.36, 0.46, 0.31]),
    Profile("NKE", "NIKE, Inc.", "Apparel & Footwear", "NYSE", "Jordan Ellis", "Mei Tanaka",
            "footwear and apparel", "performance running", "North America", [0.24, 0.02, -0.22, -0.40]),
    Profile("LULU", "Lululemon Athletica", "Apparel & Footwear", "NASDAQ", "Claire Dubois", "Andre Silva",
            "women's and men's apparel", "the new seasonal collection", "North America", [0.30, 0.12, -0.08, -0.30]),
    Profile("AMZN", "Amazon.com, Inc.", "E-commerce & Cloud", "NASDAQ", "Victor Hale", "Nadia Rahman",
            "retail and AWS", "cloud infrastructure", "Europe", [0.28, 0.24, 0.36, 0.22]),
    Profile("GOOGL", "Alphabet Inc.", "Internet Services", "NASDAQ", "Sonia Kapoor", "Peter Lang",
            "search and cloud", "AI-powered search", "Europe", [0.14, 0.22, 0.08, 0.26]),
    Profile("META", "Meta Platforms, Inc.", "Internet Services", "NASDAQ", "Ethan Ross", "Lucia Moreno",
            "advertising and Reality Labs", "AI ad tools", "Asia-Pacific", [0.36, 0.16, 0.24, -0.18]),
    Profile("TSLA", "Tesla, Inc.", "Automotive & Energy", "NASDAQ", "Nora Bennett", "Samir Haddad",
            "automotive and energy", "the next-generation platform", "Europe", [0.08, -0.12, 0.04, -0.32]),
]

ANALYSTS = [
    ("Priya Raman", "Northbridge Research"),
    ("Daniel Okafor", "Meridian Capital"),
    ("Sofia Lindqvist", "Harbor Securities"),
    ("Ethan Brooks", "Crestline Partners"),
]


def bucket(tone: float) -> str:
    if tone >= 0.4:
        return "strong_pos"
    if tone >= 0.15:
        return "pos"
    if tone > -0.15:
        return "neutral"
    if tone > -0.4:
        return "neg"
    return "strong_neg"


BANKS: dict[str, dict[str, list[str]]] = {
    "results": {
        "strong_pos": [
            "We delivered record revenue of ${revenue} billion, up {growth}% year over year, with broad-based strength across {segment}.",
            "Revenue reached ${revenue} billion, up {growth}% year over year, well ahead of the guidance we provided.",
        ],
        "pos": [
            "Revenue grew {growth}% to ${revenue} billion, ahead of our guidance range.",
            "We delivered revenue of ${revenue} billion, up {growth}% year over year.",
        ],
        "neutral": [
            "Revenue was ${revenue} billion, in line with the guidance we provided last quarter.",
            "Revenue came in at ${revenue} billion, within our expected range.",
        ],
        "neg": [
            "Revenue declined {growth}% to ${revenue} billion as demand softened in {segment}.",
            "Revenue was ${revenue} billion, down {growth}% year over year and below our guidance.",
        ],
        "strong_neg": [
            "Revenue fell {growth}% to ${revenue} billion, well below the low end of our guidance.",
            "We reported revenue of ${revenue} billion, a decline of {growth}% with weakness across every region.",
        ],
    },
    "demand": {
        "strong_pos": [
            "Demand for {product} remains exceptionally strong and our backlog is at a record level.",
            "Customer demand is accelerating and we are adding capacity as quickly as possible.",
        ],
        "pos": [
            "Demand trends improved through the quarter and our pipeline is healthy.",
            "We saw solid demand for {product} across {region} and North America.",
        ],
        "neutral": [
            "Demand was broadly consistent with the trends we described last quarter.",
            "Customer demand was stable across our major markets.",
        ],
        "neg": [
            "Demand softened in {region} and customers are taking longer to commit.",
            "We saw weaker demand for {product}, particularly in the consumer segment.",
        ],
        "strong_neg": [
            "Demand deteriorated sharply and we do not expect a meaningful recovery in the near term.",
            "Order trends weakened significantly and our backlog declined for the third consecutive quarter.",
        ],
    },
    "strategy": {
        "strong_pos": [
            "Our AI investment is translating into durable share gains and higher customer engagement.",
            "We are winning new customers and expanding relationships with our largest accounts.",
        ],
        "pos": [
            "We continue to invest in {product} while maintaining discipline on operating expenses.",
            "Our product roadmap is on track and customer feedback is encouraging.",
        ],
        "neutral": [
            "We are executing on the product roadmap we outlined at our investor day.",
            "Our priorities remain unchanged: product execution, cost discipline and capital returns.",
        ],
        "neg": [
            "Competitive pricing pressure is forcing us to increase promotional spending.",
            "We are reviewing our cost structure as growth in {segment} slows.",
        ],
        "strong_neg": [
            "We are losing share to competitors and our current cost structure is not sustainable.",
            "The competitive landscape has deteriorated and we are taking aggressive action to stabilize the business.",
        ],
    },
    "outlook": {
        "strong_pos": [
            "We raised our full-year guidance and now expect growth to accelerate in the second half.",
            "Our outlook has improved and we are increasing investment to capture the opportunity.",
        ],
        "pos": [
            "We expect continued momentum and are raising the low end of our outlook.",
            "We are optimistic about the second half and expect growth to continue.",
        ],
        "neutral": [
            "Our outlook is unchanged from the guidance we provided last quarter.",
            "We expect seasonal trends to hold through the remainder of the year.",
        ],
        "neg": [
            "We lowered our outlook to reflect softer demand and higher operating costs.",
            "We expect growth to slow next quarter and margins to remain under pressure.",
        ],
        "strong_neg": [
            "We are withdrawing our full-year guidance given the uncertainty in demand.",
            "We expect a difficult environment for at least the next two quarters.",
        ],
    },
    "risk": {
        "strong_pos": [
            "While macro risks remain, our visibility is better than at any point in the last year.",
        ],
        "pos": [
            "We are monitoring macro conditions closely, but our pipeline remains healthy.",
        ],
        "neutral": [
            "We continue to monitor foreign exchange and tariff developments.",
        ],
        "neg": [
            "Macro headwinds and supply chain constraints remain significant risks to the outlook.",
            "Elevated inflation and competitive pressure are weighing on profitability.",
        ],
        "strong_neg": [
            "Elevated inflation, tariff uncertainty and competitive pressure create a challenging environment.",
            "We face material risk from declining demand, pricing pressure and inventory write-downs.",
        ],
    },
    "financials": {
        "strong_pos": [
            "Operating income reached a record ${revenue} billion and earnings per share exceeded the high end of our range.",
            "Earnings per share grew {growth}% and operating income expanded faster than revenue.",
        ],
        "pos": [
            "Operating income grew faster than revenue and earnings per share came in above expectations.",
            "Earnings per share were ${eps} and operating income improved year over year.",
        ],
        "neutral": [
            "Operating income was ${revenue} billion and earnings per share were in line with guidance.",
            "Earnings per share were ${eps}, consistent with our prior outlook.",
        ],
        "neg": [
            "Operating income declined and earnings per share came in below expectations.",
            "Earnings per share were ${eps}, reflecting lower revenue and higher operating costs.",
        ],
        "strong_neg": [
            "We reported an operating loss and earnings per share were well below the low end of guidance.",
            "Earnings per share turned negative as revenue declined and impairment charges increased.",
        ],
    },
    "margin": {
        "strong_pos": [
            "Gross margin expanded {margin_bps} basis points on improved mix and pricing.",
            "Gross margin reached a record {margin}%, driven by pricing and cost efficiencies.",
        ],
        "pos": [
            "Gross margin improved {margin_bps} basis points year over year.",
            "Gross margin was {margin}%, slightly above the midpoint of our guidance.",
        ],
        "neutral": [
            "Gross margin was approximately flat at the midpoint of our guidance.",
            "Gross margin was {margin}%, consistent with the prior quarter.",
        ],
        "neg": [
            "Gross margin compressed {margin_bps} basis points due to discounting and input costs.",
            "Gross margin declined to {margin}% as promotional activity increased.",
        ],
        "strong_neg": [
            "Gross margin contracted {margin_bps} basis points and remains under severe pressure.",
            "Gross margin fell to {margin}%, well below our target range.",
        ],
    },
    "cash": {
        "strong_pos": [
            "Free cash flow generation was excellent and we returned capital through buybacks.",
            "Operating cash flow reached a record and net cash increased for the sixth consecutive quarter.",
        ],
        "pos": [
            "Free cash flow improved and our balance sheet remains strong.",
            "We generated healthy free cash flow and reduced debt during the quarter.",
        ],
        "neutral": [
            "Free cash flow was consistent with our plan and the cash balance was unchanged.",
            "Operating cash flow was in line with seasonal patterns.",
        ],
        "neg": [
            "Free cash flow declined as working capital absorbed more cash than planned.",
            "Cash flow was pressured by inventory build and lower collections.",
        ],
        "strong_neg": [
            "Free cash flow turned negative and liquidity is now a key focus.",
            "Cash burn increased and we are reviewing all discretionary spending.",
        ],
    },
    "guidance": {
        "strong_pos": [
            "For the next quarter we expect revenue ahead of consensus and further margin expansion.",
            "We expect double-digit growth next quarter with gross margin improving sequentially.",
        ],
        "pos": [
            "For the next quarter we expect revenue growth in the high single digits.",
            "We expect revenue of ${revenue} billion next quarter, above the current consensus.",
        ],
        "neutral": [
            "For the next quarter we expect revenue in a range consistent with seasonal patterns.",
            "Our guidance assumes similar demand trends to the current quarter.",
        ],
        "neg": [
            "For the next quarter we expect revenue below consensus and continued margin pressure.",
            "We expect revenue of ${revenue} billion next quarter, below the current consensus.",
        ],
        "strong_neg": [
            "We expect revenue to decline next quarter and cannot provide reliable guidance beyond that.",
            "Our guidance reflects a significant step-down in demand and no margin recovery.",
        ],
    },
    "capex": {
        "strong_pos": [
            "We are increasing capital expenditures to expand capacity for AI infrastructure, with strong returns expected.",
        ],
        "pos": [
            "Capital expenditures will increase modestly to support product development.",
        ],
        "neutral": [
            "Capital expenditures were in line with plan at approximately $1.1 billion.",
        ],
        "neg": [
            "We are slowing capital expenditures given the weaker demand environment.",
        ],
        "strong_neg": [
            "We have paused major capital expenditure projects and are reviewing all discretionary spending.",
        ],
    },
    "answer_a": {
        "strong_pos": [
            "Yes. The demand signal is the strongest we have seen and we are adding capacity as fast as we can.",
        ],
        "pos": [
            "We see the current trends continuing and our pipeline supports that view.",
        ],
        "neutral": [
            "That is consistent with how we described the segment earlier.",
        ],
        "neg": [
            "We are seeing more caution from customers, particularly in {region}.",
        ],
        "strong_neg": [
            "Frankly, visibility is poor and we are planning for a prolonged downturn.",
        ],
    },
    "answer_b": {
        "strong_pos": [
            "Margins should expand from here as mix improves and cost efficiencies scale.",
        ],
        "pos": [
            "We expect modest margin improvement as pricing actions take effect.",
        ],
        "neutral": [
            "We are not changing our margin assumptions at this point.",
        ],
        "neg": [
            "We expect margins to remain under pressure through the first half of next year.",
        ],
        "strong_neg": [
            "Margin recovery is unlikely in the near term given current pricing and cost trends.",
        ],
    },
}

QUESTIONS = [
    "Thanks for taking my question. Can you elaborate on the demand trends you are seeing in {region} and how that informs the outlook?",
    "Could you walk through the margin drivers for next quarter and any change in competitive intensity?",
    "Two questions, if you would. First, on {product}, and second, on capital allocation priorities.",
    "How should we think about the pacing of AI investment relative to free cash flow generation?",
]


def _numbers(rng: random.Random, tone: float) -> dict:
    b = bucket(tone)
    growth = {
        "strong_pos": rng.uniform(18, 36),
        "pos": rng.uniform(6, 16),
        "neutral": rng.uniform(1, 5),
        "neg": -rng.uniform(2, 12),
        "strong_neg": -rng.uniform(15, 32),
    }[b]
    margin_bps = {
        "strong_pos": rng.randint(120, 320),
        "pos": rng.randint(40, 120),
        "neutral": rng.randint(-10, 10),
        "neg": rng.randint(60, 220),
        "strong_neg": rng.randint(220, 420),
    }[b]
    return {
        "growth": round(growth, 1),
        "revenue": round(rng.uniform(4.2, 38.0), 1),
        "eps": round(rng.uniform(0.6, 6.4), 2),
        "margin": round(rng.uniform(18, 62), 1),
        "margin_bps": margin_bps,
    }


def build_transcript(profile: Profile, quarter: str, year: int, tone: float) -> str:
    rng = random.Random(f"{profile.ticker}-{quarter}-{year}")
    b = bucket(tone)
    ctx = {
        "company": profile.name,
        "segment": profile.segment,
        "product": profile.product,
        "region": profile.region,
        **_numbers(rng, tone),
    }
    analyst, firm = ANALYSTS[rng.randrange(len(ANALYSTS))]
    analyst2, firm2 = ANALYSTS[(ANALYSTS.index((analyst, firm)) + 1) % len(ANALYSTS)]
    question = rng.choice(QUESTIONS)
    question2 = rng.choice([q for q in QUESTIONS if q != question])

    def phrase(kind: str) -> str:
        return rng.choice(BANKS[kind][b]).format(**ctx)

    lines = [
        f"Operator: Good afternoon, and welcome to the {profile.name} {quarter} {year} earnings conference call. "
        "All participants will be in a listen-only mode. After the prepared remarks we will conduct a question-and-answer session.",
        "",
        f"{profile.ceo} - Chief Executive Officer: Thank you, operator. {phrase('results')} {phrase('demand')} {phrase('strategy')}",
        "",
        f"{profile.ceo} - Chief Executive Officer: {phrase('outlook')} {phrase('risk')}",
        "",
        f"{profile.cfo} - Chief Financial Officer: {phrase('financials')} {phrase('margin')} {phrase('cash')}",
        "",
        f"{profile.cfo} - Chief Financial Officer: {phrase('guidance')} {phrase('capex')}",
        "",
        "Operator: We will now begin the question-and-answer session. Our first question comes from "
        f"{analyst} with {firm}.",
        "",
        f"{analyst} - {firm}: {question.format(**ctx)}",
        "",
        f"{profile.ceo} - Chief Executive Officer: {phrase('answer_a')}",
        "",
        f"{analyst2} - {firm2}: {question2.format(**ctx)}",
        "",
        f"{profile.cfo} - Chief Financial Officer: {phrase('answer_b')}",
        "",
        "Operator: This concludes today's call. Thank you for joining.",
    ]
    return "\n".join(lines)


def _roll_to_weekday(day: date) -> date:
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def seed_companies(session: Session) -> list[Company]:
    companies = []
    for profile in PROFILES:
        companies.append(
            find_or_create_company(
                session, profile.ticker, profile.name, profile.industry, profile.exchange
            )
        )
    return companies


def seed_demo_calls(session: Session) -> int:
    created = 0
    for profile in PROFILES:
        company = session.scalar(select(Company).where(Company.ticker == profile.ticker))
        if company is None:
            continue
        for index, (quarter, year, base_date) in enumerate(QUARTERS):
            existing = session.scalar(
                select(EarningsCall).where(
                    EarningsCall.company_id == company.id,
                    EarningsCall.fiscal_year == year,
                    EarningsCall.fiscal_quarter == quarter,
                )
            )
            if existing:
                continue
            rng = random.Random(f"date-{profile.ticker}-{quarter}")
            earnings_date = _roll_to_weekday(base_date + timedelta(days=rng.randint(-5, 5)))
            call = EarningsCall(
                company_id=company.id,
                fiscal_quarter=quarter,
                fiscal_year=year,
                earnings_date=earnings_date,
                transcript_source="demo_fixture",
                transcript_status="pending",
            )
            session.add(call)
            session.commit()
            text = build_transcript(profile, quarter, year, profile.tones[index])
            store_analysis(session, call, text, source_type="demo_fixture")
            created += 1
    return created


def seed_notifications(session: Session) -> None:
    import json
    from types import SimpleNamespace

    settings = get_settings(session)
    companies = session.scalars(select(Company).where(Company.is_benchmark.is_(False))).all()
    for company in companies:
        calls = session.scalars(
            select(EarningsCall)
            .where(EarningsCall.company_id == company.id)
            .order_by(EarningsCall.earnings_date)
        ).all()
        if not calls:
            continue
        latest = calls[-1]
        transcript = session.scalar(select(Transcript).where(Transcript.earnings_call_id == latest.id))
        if not transcript or not transcript.result:
            continue
        previous = None
        if len(calls) >= 2:
            prev_transcript = session.scalar(
                select(Transcript).where(Transcript.earnings_call_id == calls[-2].id)
            )
            if prev_transcript and prev_transcript.result:
                previous = prev_transcript.result.overall_score
        payload = SimpleNamespace(
            overall_score=transcript.result.overall_score,
            label=transcript.result.sentiment_label,
            confidence=transcript.result.confidence,
            topics=json.loads(transcript.result.topics_json or "[]"),
        )
        notify_new_analysis(session, company, latest, transcript, payload, previous)

    # Surface the strongest drift findings too.
    for company in companies:
        drift = drift_summary(session, company, settings["drift_threshold"])
        if not drift or not drift["threshold_met"] or drift["direction"] == "stable":
            continue
        user = get_local_user(session)
        link = f"/results/{drift['latest_transcript_id']}"
        exists = session.scalar(
            select(Notification).where(
                Notification.link == link,
                Notification.notification_type == "drift_alert",
                Notification.user_id == user.id,
            )
        )
        if exists:
            continue
        session.add(
            Notification(
                user_id=user.id,
                company_id=company.id,
                notification_type="drift_alert",
                severity="warning" if drift["direction"] == "deteriorating" else "success",
                message=drift["message"],
                link=link,
            )
        )
    session.commit()


def seed_watchlist(session: Session) -> None:
    user = get_local_user(session)
    for ticker in ["NVDA", "MSFT", "NKE", "TSLA"]:
        company = session.scalar(select(Company).where(Company.ticker == ticker))
        if not company:
            continue
        exists = session.scalar(
            select(WatchlistItem).where(
                WatchlistItem.user_id == user.id, WatchlistItem.company_id == company.id
            )
        )
        if not exists:
            session.add(WatchlistItem(user_id=user.id, company_id=company.id))
    session.commit()


def seed_model_evaluation(session: Session) -> dict:
    """Run the baseline lexicon evaluation once so Model Performance is populated.

    This is a measured evaluation over the bundled labeled dataset, not a
    fabricated metric. Additional runs (including FinBERT, when installed) are
    created on demand from the Model Performance page.
    """
    existing = session.scalar(select(ModelExperiment).limit(1))
    if existing is not None:
        return {"evaluated": False, "reason": "experiments already exist"}

    result = run_evaluation("lexicon")
    experiment = ModelExperiment(
        model_name=result["model_name"],
        dataset_version=result["dataset_version"],
        accuracy=result["accuracy"],
        precision=result["precision"],
        recall=result["recall"],
        f1_score=result["f1"],
        macro_f1=result["macro_f1"],
        weighted_f1=result["weighted_f1"],
        sample_size=result["sample_size"],
        inference_time_ms=result["inference_time_ms"],
        confusion_json=json.dumps(result["confusion"]),
        report_json=json.dumps(
            {"per_class": result["per_class"], "errors": result["errors"]}
        ),
    )
    session.add(experiment)
    session.commit()
    return {"evaluated": True, "model": result["model_name"], "accuracy": result["accuracy"]}


def seed_database(session: Session, fetch_prices: bool = True) -> dict:
    existing = session.scalar(select(Company).where(Company.is_benchmark.is_(False)))
    if existing is not None:
        return {"seeded": False, "reason": "database already contains companies"}
    get_local_user(session)
    seed_companies(session)
    calls = seed_demo_calls(session)

    price_summary = {}
    if fetch_prices:
        from .market.provider import refresh_all_prices

        try:
            price_summary = refresh_all_prices(session, period="2y")
        except Exception as exc:  # pragma: no cover - network dependent
            log.warning("Price seeding failed: %s", exc)
            price_summary = {"error": str(exc)}

    if price_summary and not price_summary.get("error"):
        from .market.event_study import recompute_all_event_studies

        recompute_all_event_studies(session)

    seed_watchlist(session)
    seed_notifications(session)
    return {"seeded": True, "demo_calls": calls, "prices": price_summary}


def clear_demo_data(session: Session) -> dict:
    demo_calls = session.scalars(
        select(EarningsCall)
        .join(Transcript, Transcript.earnings_call_id == EarningsCall.id)
        .where(Transcript.source_type == "demo_fixture")
    ).all()
    for call in demo_calls:
        session.delete(call)
    session.execute(delete(Notification))
    session.commit()
    return {"removed_calls": len(demo_calls)}
