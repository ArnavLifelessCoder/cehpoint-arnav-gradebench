import httpx
import pytest

from gradebench.judge.client import ChatClient, JudgeError
from gradebench.judge.prompts import DEFAULT_JUDGE_PROMPT, check_template, parse_verdict, render_prompt


@pytest.mark.parametrize("text,score", [
    ('{"rationale": "ok", "score": 4}', 4),
    ('```json\n{"rationale": "ok", "score": "3"}\n```', 3),
    ('Here you go: {"score": 2, "rationale": "meh"} thanks', 2),
    ('score: 5', 5),
])
def test_parse_verdict_accepts_common_shapes(text, score):
    v = parse_verdict(text, 1, 5)
    assert v.score == score and v.error is None


def test_parse_verdict_real_gemini_reply():
    # Exact reply from gemini-2.5-flash on seed-law-002 (2026-12-08): fenced JSON with
    # apostrophes and single-quoted phrases inside the rationale. 17 of 24 replies had this shape.
    text = (
        '```json\n{"rationale": "The candidate\'s answer states that verbal agreements are binding with agreement, '
        "which is generally true, but misses the critical legal exception of the Statute of Frauds which requires "
        "certain contracts to be in writing. Additionally, claiming they 'count the same as a written contract, you "
        "just need witnesses' is legally inaccurate regarding the evidentiary difficulties and specific legal "
        'requirements of oral agreements.", "score": 3}\n```'
    )
    v = parse_verdict(text, 1, 5)
    assert v.score == 3 and v.error is None
    assert v.rationale.startswith("The candidate's answer states") and "'count the same" in v.rationale


@pytest.mark.parametrize("text", ['{"score": 7}', "I think it is good", "", '{"score": 3.5}'])
def test_parse_verdict_rejects(text):
    v = parse_verdict(text, 1, 5)
    assert v.score is None and v.error


def test_swap_changes_order_only():
    kw = dict(question="Q", reference="REF", candidate="CAND", criteria="C", scale_min=1, scale_max=5)
    a = render_prompt(DEFAULT_JUDGE_PROMPT, order="ref_first", **kw)
    b = render_prompt(DEFAULT_JUDGE_PROMPT, order="cand_first", **kw)
    assert a.index("REF") < a.index("CAND") and b.index("CAND") < b.index("REF")
    assert sorted(a) == sorted(b)  # same characters, different order


def test_check_template():
    assert check_template(DEFAULT_JUDGE_PROMPT) is None
    assert "answers" in check_template("Grade {{ question }}")
    assert check_template("{{ undefined_name }}").startswith("Template error")


def _client(handler, attempts=3):
    sleeps = []
    c = ChatClient("http://x/v1", "k", "m", rpm=0, max_attempts=attempts,
                   transport=httpx.MockTransport(handler), sleep=sleeps.append)
    return c, sleeps


def test_retries_429_then_succeeds():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(429, headers={"retry-after": "7"}, text="slow down")
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})
    c, sleeps = _client(handler)
    assert c.chat("s", "u", 0).text == "hi"
    assert sleeps == [7.0, 7.0]


def test_auth_error_is_fatal_without_retry():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(401, text="bad key")
    c, _ = _client(handler)
    with pytest.raises(JudgeError) as exc:
        c.chat("s", "u", 0)
    assert exc.value.fatal and calls["n"] == 1 and "401" in str(exc.value)


def test_gives_up_after_attempts():
    c, sleeps = _client(lambda req: httpx.Response(503, text="down"), attempts=3)
    with pytest.raises(JudgeError) as exc:
        c.chat("s", "u", 0)
    assert not exc.value.fatal and len(sleeps) == 2


def test_missing_config_is_fatal():
    with pytest.raises(JudgeError) as exc:
        ChatClient("", "", "")
    assert exc.value.fatal
