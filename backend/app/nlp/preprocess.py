"""Transcript cleaning, speaker attribution, sectioning and chunking."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

SPEAKER_RE = re.compile(
    r"^(?P<name>[A-Z][A-Za-z.'\-]*(?:\s+(?:[A-Z][A-Za-z.'\-]*|[A-Z]\.)){0,3})"
    r"\s*(?:[-,]\s*(?P<title>[^:]{2,90}))?\s*:\s*(?P<text>.*)$"
)

# Speaker markers are usually on their own line, but pasted transcripts often
# run them together ("... thank you. Jane Doe, CFO: Revenue grew ..."). Split
# only when the marker follows a sentence end and looks like a speaker label.
INLINE_SPEAKER_RE = re.compile(
    r"(?<=[.!?])\s+(?="
    r"(?:[A-Z][A-Za-z.'\-]+(?:\s+[A-Z][A-Za-z.'\-]+){1,3}"
    r"|Operator|Analyst|Moderator|Host|Coordinator)"
    r"(?:\s*[-,]\s*[^:\n]{2,60})?\s*:\s)"
)

NOT_NAMES = {
    "revenue", "sales", "outlook", "guidance", "note", "source", "question",
    "answer", "highlights", "summary", "key", "fiscal", "total", "net",
    "operating", "gross", "adjusted", "free", "cash", "earnings", "results",
    "q1", "q2", "q3", "q4", "fy", "year", "quarter", "table", "figure",
    "disclaimer", "forward", "safe", "harbor", "prepared", "remarks", "q&a",
}

ANALYST_FIRMS = [
    "morgan stanley", "goldman", "jpmorgan", "jp morgan", "bank of america",
    "citi", "barclays", "ubs", "wedbush", "piper", "raymond", "bernstein",
    "evercore", "jefferies", "stifel", "cowen", "needham", "baird", "mizuho",
    "deutsche", "credit suisse", "wells fargo", "truist", "susquehanna",
    "analyst", "research", "securities", "capital markets",
]

QA_TRIGGERS = [
    "question-and-answer", "question and answer", "now begin the question",
    "first question", "open the line for questions", "take our first question",
    "we will now take questions", "operator instructions",
]
CLOSING_TRIGGERS = ["closing remarks", "this concludes", "thank you for joining", "thank you, everyone"]
OUTLOOK_TRIGGERS = [
    "outlook", "guidance", "going forward", "next quarter", "full year",
    "full-year", "we expect", "we anticipate", "fiscal year",
]
FINANCIAL_TRIGGERS = [
    "gross margin", "operating margin", "operating income", "earnings per share",
    "free cash flow", "diluted", "net income", "cash flow", "balance sheet",
]

ROLE_LABELS = {"CEO", "CFO", "Executive", "Analyst", "Investor Relations", "Operator", "Unknown"}


def clean_text(raw: str) -> str:
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ").replace("\ufeff", "")
    text = re.sub(r"[\u2018\u2019]", "'", text)
    text = re.sub(r"[\u201c\u201d]", '"', text)
    text = re.sub(r"[\u2013\u2014]", "-", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    return text.strip()


def detect_role(name: str, title: str, text: str) -> str:
    haystack = f"{name} {title}".lower()
    if "operator" in haystack:
        return "Operator"
    if "chief executive" in haystack or re.search(r"\bceo\b", haystack):
        return "CEO"
    if "chief financial" in haystack or re.search(r"\bcfo\b", haystack):
        return "CFO"
    if "investor relations" in haystack or re.search(r"\bir\b", haystack):
        return "Investor Relations"
    if any(firm in haystack for firm in ANALYST_FIRMS):
        return "Analyst"
    if re.search(r"\b(chief|president|officer|head of|general manager|founder)\b", haystack):
        return "Executive"
    # A titled speaker line with a firm-like description is usually an analyst.
    if title and re.search(r"\b(analyst|research|capital|partners|bank)\b", title, re.I):
        return "Analyst"
    return "Unknown"


def assign_sections(turns: list[dict]) -> None:
    current = "Prepared Remarks"
    in_qa = False
    for turn in turns:
        text = turn["text"].lower()
        role = turn["role"]
        if role == "Operator" and ("conference call" in text or "standing by" in text):
            turn["section"] = "Introduction"
            current = "Introduction"
            continue
        if any(t in text for t in CLOSING_TRIGGERS):
            current = "Closing"
            turn["section"] = current
            continue
        if role == "Analyst" or any(t in text for t in QA_TRIGGERS):
            in_qa = True
            current = "Q&A"
        elif not in_qa:
            if any(t in text for t in OUTLOOK_TRIGGERS) and role in ("CEO", "CFO", "Executive"):
                current = "Outlook & Guidance"
            elif role == "CFO" or any(t in text for t in FINANCIAL_TRIGGERS):
                current = "Financial Performance"
        turn["section"] = current


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", text)
    return [p.strip() for p in parts if p.strip()]


def _chunk_sentences(sentences: list[str], min_words: int = 40, max_words: int = 110) -> list[str]:
    """Merge sentences into ~40-110 word chunks, never dropping content."""
    chunks: list[str] = []
    current: list[str] = []
    words = 0
    for sentence in sentences:
        sentence_words = len(sentence.split())
        if current and words + sentence_words > max_words:
            chunks.append(" ".join(current))
            current, words = [], 0
        current.append(sentence)
        words += sentence_words
        if words >= min_words:
            chunks.append(" ".join(current))
            current, words = [], 0
    if current:
        if chunks and words < 15:
            chunks[-1] = chunks[-1] + " " + " ".join(current)
        else:
            chunks.append(" ".join(current))
    return chunks


@dataclass
class ParsedSegment:
    speaker: str
    role: str
    section: str
    text: str
    start: int
    end: int
    ordinal: int = 0
    meta: dict = field(default_factory=dict)


def parse_transcript(raw: str) -> tuple[str, list[ParsedSegment]]:
    """Return (cleaned_text, segments).

    Speaker markers are only accepted when they look like a real speaker line.
    When no markers exist, paragraphs become unattributed segments rather than
    being assigned to a guessed executive.
    """
    text = clean_text(raw)
    text = INLINE_SPEAKER_RE.sub("\n", text)
    lines = text.split("\n")
    turns: list[dict] = []
    current: dict | None = None

    for line in lines:
        if not line:
            continue
        match = SPEAKER_RE.match(line)
        if match:
            name = match.group("name").strip()
            title = (match.group("title") or "").strip()
            body = match.group("text").strip()
            is_name = name.lower() not in NOT_NAMES and (title or len(name.split()) <= 4)
            if is_name and (title or name.lower() == "operator" or re.match(r"^[A-Z][a-z]+", name)):
                if current and current["parts"]:
                    turns.append(current)
                current = {
                    "name": name,
                    "title": title,
                    "role": detect_role(name, title, body),
                    "parts": [body] if body else [],
                }
                continue
        if current is None:
            current = {"name": "Unknown", "title": "", "role": "Unknown", "parts": [line]}
        else:
            current["parts"].append(line)

    if current and current["parts"]:
        turns.append(current)

    turns = [
        {
            "name": t["name"],
            "role": t["role"],
            "text": " ".join(t["parts"]).strip(),
            "title": t["title"],
        }
        for t in turns
        if " ".join(t["parts"]).strip()
    ]
    assign_sections(turns)

    segments: list[ParsedSegment] = []
    cursor = 0
    ordinal = 0
    for turn in turns:
        for chunk in _chunk_sentences(_split_sentences(turn["text"])):
            start = text.find(chunk, cursor)
            if start < 0:
                start = cursor
            end = start + len(chunk)
            cursor = end
            segments.append(
                ParsedSegment(
                    speaker=turn["name"],
                    role=turn["role"],
                    section=turn["section"],
                    text=chunk,
                    start=start,
                    end=end,
                    ordinal=ordinal,
                    meta={"title": turn["title"]},
                )
            )
            ordinal += 1
    return text, segments
