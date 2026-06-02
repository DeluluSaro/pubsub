"""Post-call lead extraction via the Gemini REST API.

Given a call transcript, ask Gemini to return a strict JSON object of qualifying
fields. Failures are swallowed and degrade to an empty result so a flaky model
call never blocks the call-logging pipeline.
"""

import json
import logging
import re

import requests

from config import settings

log = logging.getLogger("outbound.lead_extraction")

# A standard text model for structured extraction (separate from the Live model).
_EXTRACTION_MODEL = "models/gemini-2.5-flash"
_REST_URL = (
    "https://generativelanguage.googleapis.com/v1beta/"
    "{model}:generateContent?key={key}"
)

_INSTRUCTION = """You are a sales analyst. Read the call transcript between an outbound \
agent and a prospect, then extract qualification data. Respond with ONLY a JSON object \
(no markdown fences) using exactly these keys:

{
  "qualified": boolean,            // did the prospect show genuine buying intent?
  "lead_score": integer,           // 0-100 overall lead quality
  "interest_level": string,        // one of: "high", "medium", "low", "none"
  "budget": integer | null,        // stated budget as a whole number, else null
  "preferred_brand": string | null,
  "appointment_requested": boolean,
  "followup_required": boolean,
  "summary": string                // one-sentence summary of the outcome
}

If the transcript is empty or unusable, set qualified=false, lead_score=0, \
interest_level="none", and summary="No meaningful conversation.\""""


def _empty_result() -> dict:
    return {
        "qualified": False,
        "lead_score": 0,
        "interest_level": "none",
        "budget": None,
        "preferred_brand": None,
        "appointment_requested": False,
        "followup_required": False,
        "summary": "",
    }


def _parse_json(text: str) -> dict | None:
    text = text.strip()
    # Strip ```json fences if the model added them despite instructions.
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def extract_lead(transcript: str) -> dict:
    """Return structured lead data for a transcript. Never raises."""
    result = _empty_result()
    if not transcript or not transcript.strip():
        result["summary"] = "No meaningful conversation."
        return result
    if not settings.GEMINI_API_KEY:
        log.warning("GEMINI_API_KEY not set — skipping lead extraction")
        return result

    url = _REST_URL.format(model=_EXTRACTION_MODEL, key=settings.GEMINI_API_KEY)
    payload = {
        "contents": [{"role": "user", "parts": [{"text": transcript}]}],
        "systemInstruction": {"parts": [{"text": _INSTRUCTION}]},
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }

    try:
        resp = requests.post(url, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        text = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
        )
        parsed = _parse_json(text)
        if parsed:
            result.update({k: parsed.get(k, result[k]) for k in result})
        else:
            log.warning("Lead extraction returned unparseable output")
    except requests.RequestException as exc:
        log.error("Lead extraction request failed: %s", exc)

    return result
