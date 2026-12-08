"""Tests for the dataset collector's parsing, cleaning, filtering and selection helpers."""
import random

import httpx

from scripts.dataset import collect


def test_html_to_text_keeps_structure_and_drops_link_addresses():
    fragment = (
        "<p>See <a href='https://example.org/x'>the statute</a> for details.</p>"
        "<ol><li>First step</li><li>Second <em>step</em></li></ol>"
        "<blockquote><p>Quoted line one.</p><p>Quoted line two.</p></blockquote>"
        "<p>Source: <a href='https://example.org/y'>https://example.org/y</a></p>"
    )
    text, links = collect.html_to_text(fragment)
    assert links == 2
    assert "https://" not in text
    assert "See the statute for details." in text
    assert "1. First step\n2. Second step" in text
    assert "> Quoted line one.\n>\n> Quoted line two." in text
    assert text.endswith("Source:")


def test_html_to_text_drops_stack_exchange_tag_badges():
    fragment = ('<p><a href="/questions/tagged/united-states" class="post-tag" rel="tag">united-states</a></p>'
                "<p>I think this may be legal.</p>")
    text, links = collect.html_to_text(fragment)
    assert text == "I think this may be legal."
    assert links == 0


def test_html_to_text_unescapes_entities_and_collapses_whitespace():
    text, _ = collect.html_to_text("<p>Tom&#39;s   case\n  &amp; more&nbsp;text</p>")
    assert text == "Tom's case & more text"


def test_strip_disclaimers_removes_only_the_disclaimer_sentences():
    text = "IANAL. A verbal contract can bind. This is not legal advice.\n\nSee a lawyer if unsure."
    cleaned, removed = collect.strip_disclaimers(text)
    assert removed == 2
    assert cleaned == "A verbal contract can bind.\n\nSee a lawyer if unsure."


def test_law_jurisdiction_filter():
    assert collect.law_jurisdiction_ok(["contract-law", "united-states"], "Is this binding in the UK?")
    assert collect.law_jurisdiction_ok(["contract-law"], "Is a verbal agreement binding?")
    assert not collect.law_jurisdiction_ok(["contract-law", "england-and-wales"], "Is it binding?")
    assert not collect.law_jurisdiction_ok(["employment"], "My employer in Canada fired me.")


def test_mentions_year_ignores_form_and_publication_numbers():
    assert not collect.mentions_year("File Form 2210 and see Publication 1979 or Schedule 2000.")
    assert collect.mentions_year("For tax year 2024 the limit is higher.")
    assert collect.mentions_year("Rules changed in 1998.")


IRS_PAGE = """
<div class="accordion">
  <div class="accordion-item">
    <h2 class="accordion-header"><button class="accordion-button collapsed" type="button">
      When are quarterly estimated tax payments due?
    </button></h2>
    <div class="accordion-collapse collapse"><div class="accordion-body">
      <div><h4>Answer: </h4><div><p>The year has four payment periods.</p>
      <p>Pay with <a href="/payments">Direct Pay</a>.</p>
      <h4>Additional Information:</h4><ul><li><a href="/pub">Publication 505</a></li></ul></div></div>
    </div></div>
  </div>
  <div class="accordion-item">
    <h2 class="accordion-header"><button class="accordion-button" type="button">Do I need to pay?</button></h2>
    <div class="accordion-collapse"><div class="accordion-body"><p>Answer: Usually, if you expect to owe.</p>
      <p>Subcategory:</p><p>Refund inquiries</p><p>Category:</p><p>IRS procedures</p></div></div>
  </div>
</div>
<footer><p>Not part of any answer.</p></footer>
"""


def test_parse_irs_faq_page_extracts_pairs_and_trims_tails():
    pairs = collect.parse_irs_faq_page(IRS_PAGE)
    assert [q for q, _, _ in pairs] == ["When are quarterly estimated tax payments due?", "Do I need to pay?"]
    first_answer = pairs[0][1]
    assert first_answer == "The year has four payment periods.\n\nPay with Direct Pay."
    assert pairs[0][2] == 2  # two link addresses removed
    assert pairs[1][1] == "Usually, if you expect to owe."


def test_fill_placeholders_is_consistent_and_rejects_unknown_names():
    values = collect.placeholder_values(random.Random("x"))
    q = collect.fill_placeholders("Where is order {{Order Number}}?", values)
    a = collect.fill_placeholders("Order {{Order Number}} ships from {{Website URL}}. Use '{{Settings}}'.", values)
    number = values["Order Number"]
    assert q == f"Where is order {number}?"
    assert a.startswith(f"Order {number} ships from www.example.com.") and "'Settings'" in a
    assert collect.fill_placeholders("Visit {{Store Location}}", values) is None
    assert collect.fill_placeholders("Upgrade to {{Account Type", values) is None


def test_reuse_question_id_keeps_question_and_reference_consistent():
    values = collect.placeholder_values(random.Random("x"))
    fixed = collect.reuse_question_id("where is my bill #37777", "Bill #{{Invoice Number}} is ready.", values)
    assert collect.fill_placeholders("Bill #{{Invoice Number}} is ready.", fixed) == "Bill #37777 is ready."
    # A placeholder already in the question keeps the shared random value.
    same = collect.reuse_question_id("bill {{Invoice Number}}", "Bill {{Invoice Number}}", values)
    assert same["Invoice Number"] == values["Invoice Number"]
    # No literal number in the question: nothing changes.
    assert collect.reuse_question_id("find my bill", "Bill {{Invoice Number}}", values) == values


def test_order_labels_fit_their_context():
    raw = ("1. Navigate to the '{{Online Order Interaction}}' or '{{Online Order Interaction}}' section.\n"
           "2. Look for the option labeled '{{Online Order Interaction}}' and select it.")
    values = collect.placeholder_values(random.Random("x"))
    text = collect.collapse_repeated_labels(
        collect.fill_placeholders(collect.resolve_order_labels(raw, "cancel_order"), values))
    assert text == ("1. Navigate to the 'Order History' section.\n"
                    "2. Look for the option labeled 'Cancel Order' and select it.")
    tracked = collect.fill_placeholders(collect.resolve_order_labels(raw, "track_order"), values)
    assert "Cancel Order" not in tracked
    assert collect.collapse_repeated_labels("'Settings' or 'Profile'") == "'Settings' or 'Profile'"


def test_has_steps_needs_a_list_line():
    assert collect.has_steps("Here is how:\n1. Log in.\n2. Open Order History.")
    assert collect.has_steps("Options:\n- Standard shipping")
    assert not collect.has_steps("Could you share more details about the problem? Step 2 is later.")


def test_placeholder_values_are_reproducible():
    a = collect.placeholder_values(random.Random("300-support-7"))
    b = collect.placeholder_values(random.Random("300-support-7"))
    assert a == b


def test_round_robin_alternates_groups_and_is_seeded():
    items = [{"id": i, "meta": {"topic": "ab"[i % 2]}} for i in range(6)] + [{"id": 9, "meta": {"topic": "c"}}]
    first = collect.round_robin([dict(i) for i in items], "topic", random.Random(1))
    second = collect.round_robin([dict(i) for i in items], "topic", random.Random(1))
    assert [i["id"] for i in first] == [i["id"] for i in second]
    assert len({i["meta"]["topic"] for i in first[:3]}) == 3  # every group appears in the first round
    assert sorted(i["id"] for i in first) == [0, 1, 2, 3, 4, 5, 9]


def test_rank_and_select_keeps_ranks_and_fills_dropped_slots(monkeypatch):
    monkeypatch.setattr(collect, "PER_TASK", 3)
    pool = [{"source_id": f"t-{i}", "meta": {"topic": "x"}} for i in range(6)]
    first = collect.rank_and_select("tax", [dict(i) for i in pool])
    order = [i["source_id"] for i in first]
    dropped = order[1]  # a selected item becomes ineligible
    second = collect.rank_and_select("tax", [dict(i) for i in pool if i["source_id"] != dropped], first)
    assert [i["source_id"] for i in second][:3] == [order[0], order[3], order[2]]  # first spare takes rank 1
    assert second[1]["replaces"] == dropped and second[1]["selected"]
    assert [i["selected"] for i in second] == [True, True, True, False, False]


def test_fetcher_caches_responses(tmp_path):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, text="hello")

    fetcher = collect.Fetcher(cache_dir=tmp_path, delay_s=0)
    fetcher._client = httpx.Client(transport=httpx.MockTransport(handler))
    first = fetcher.get("https://example.org/page")
    second = fetcher.get("https://example.org/page")
    assert (first.text, first.fresh) == ("hello", True)
    assert (second.text, second.fresh) == ("hello", False)
    assert second.fetched_on == first.fetched_on
    assert len(calls) == 1


def test_fetcher_fails_clearly_on_client_errors(tmp_path):
    fetcher = collect.Fetcher(cache_dir=tmp_path, delay_s=0)
    fetcher._client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    try:
        fetcher.get("https://example.org/missing")
    except RuntimeError as exc:
        assert "HTTP 404" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")
    assert not list(tmp_path.iterdir())  # failures are never cached
