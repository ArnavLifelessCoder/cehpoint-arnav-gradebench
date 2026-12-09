"""Builds judge prompts from a rubric and parses the judge's reply."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from jinja2 import StrictUndefined, TemplateError
from jinja2.sandbox import SandboxedEnvironment

# Rubric prompts are editable by admins, so render them in a sandbox.
_env = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)

SYSTEM_PROMPT = (
    "You are a careful grader. You compare a candidate answer with a reference answer "
    "using the rubric you are given. Reply with JSON only."
)

DEFAULT_JUDGE_PROMPT = """Grade the candidate answer to the question below.

Rubric (score from {{ scale_min }} to {{ scale_max }}):
{{ criteria }}

Question:
{{ question }}

{{ answers }}

Judge the candidate on substance, not on length or style. The reference is a correct answer but not the only correct one.

Reply with exactly one JSON object and nothing else:
{"rationale": "<two or three sentences>", "score": <integer from {{ scale_min }} to {{ scale_max }}>}"""


def _answers_block(reference: str, candidate: str, order: str) -> str:
    ref = f"Reference answer:\n<<<\n{reference}\n>>>"
    cand = f"Candidate answer:\n<<<\n{candidate}\n>>>"
    if order == "ref_first":
        return f"{ref}\n\n{cand}"
    if order == "cand_first":
        return f"{cand}\n\n{ref}"
    raise ValueError(f"Unknown order: {order}")


def render_prompt(template: str, *, question: str, reference: str, candidate: str,
                  criteria: str, scale_min: int, scale_max: int, order: str) -> str:
    return _env.from_string(template).render(
        question=question,
        answers=_answers_block(reference, candidate, order),
        criteria=criteria,
        scale_min=scale_min,
        scale_max=scale_max,
    )


def check_template(template: str) -> str | None:
    """Returns an error message if the template cannot render, else None."""
    try:
        text = render_prompt(template, question="q", reference="r", candidate="c",
                             criteria="x", scale_min=1, scale_max=5, order="ref_first")
    except TemplateError as exc:
        return f"Template error: {exc}"
    except Exception as exc:  # noqa: BLE001 - admin-written templates can fail in any way, e.g. {{ 1 / 0 }}
        return f"Template error: {type(exc).__name__}: {exc}"
    if "Candidate answer" not in text or "Reference answer" not in text:
        return "The template must include {{ answers }} so the judge sees both answers."
    return None


@dataclass
class ParsedVerdict:
    score: int | None
    rationale: str
    error: str | None


_JSON_OBJ = re.compile(r"\{.*\}", re.DOTALL)
_SCORE_FALLBACK = re.compile(r'"?score"?\s*[:=]\s*"?(-?\d+)(?![\d.])', re.IGNORECASE)


def parse_verdict(text: str, scale_min: int, scale_max: int) -> ParsedVerdict:
    """Accepts plain JSON, JSON inside a code fence, or JSON with text around it."""
    rationale, score, had_json_score = "", None, False
    match = _JSON_OBJ.search(text or "")
    if match:
        try:
            obj = json.loads(match.group(0))
            rationale = str(obj.get("rationale", "")).strip()
            raw = obj.get("score")
            had_json_score = raw is not None
            if isinstance(raw, (int, float)) and float(raw).is_integer():
                score = int(raw)
            elif isinstance(raw, str) and raw.strip().lstrip("-").isdigit():
                score = int(raw.strip())
        except (json.JSONDecodeError, AttributeError):
            pass
    if score is None and had_json_score:
        return ParsedVerdict(None, rationale, "The judge returned a score that is not a whole number.")
    if score is None:
        m = _SCORE_FALLBACK.search(text or "")
        if m:
            score = int(m.group(1))
    if score is None:
        return ParsedVerdict(None, rationale, "Could not find a score in the judge reply.")
    if not scale_min <= score <= scale_max:
        return ParsedVerdict(None, rationale, f"Score {score} is outside {scale_min}-{scale_max}.")
    return ParsedVerdict(score, rationale, None)
