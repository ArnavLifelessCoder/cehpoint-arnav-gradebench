"""Collect public questions and reference answers for the 300-item dataset.

Run from the repository root (works the same on Windows, macOS and Linux):

    python -m scripts.dataset.collect              # law, tax and support
    python -m scripts.dataset.collect --only tax   # one task type
    python -m scripts.dataset.collect --refresh    # ignore the HTTP cache

Sources:
    law      Law Stack Exchange, accepted answers (CC BY-SA, attribution kept)
    tax      IRS frequently asked questions (US government work, public domain)
    support  Bitext customer support dataset (CDLA-Sharing-1.0)

Output: scripts/dataset/raw/{law,tax,support}.json. Each file holds every
eligible candidate in a fixed, seeded order ("rank"). The first 100 are marked
"selected"; the rest are spares for replacing items that fail the spot check.
Every HTTP response is cached in scripts/dataset/cache/http, so a rerun is
offline and produces the same files.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import io
import json
import logging
import random
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

import httpx

log = logging.getLogger("collect")

HERE = Path(__file__).resolve().parent
RAW_DIR = HERE / "raw"
CACHE_DIR = HERE / "cache" / "http"
SEED = 300
PER_TASK = 100
USER_AGENT = "gradebench-dataset-collector/0.1"


# --------------------------------------------------------------------------
# HTTP with a file cache
# --------------------------------------------------------------------------

@dataclass
class Page:
    text: str
    fetched_on: str  # ISO date of the first successful download
    fresh: bool      # True if downloaded in this run, False if read from cache


class Fetcher:
    """GET with polite pacing, a few retries and a permanent on-disk cache."""

    def __init__(self, cache_dir: Path = CACHE_DIR, refresh: bool = False, delay_s: float = 1.0):
        self.cache_dir = cache_dir
        self.refresh = refresh
        self.delay_s = delay_s
        self._client: httpx.Client | None = None
        self._last = 0.0

    def get(self, url: str) -> Page:
        path = self.cache_dir / (hashlib.sha256(url.encode("utf-8")).hexdigest()[:32] + ".json")
        if path.exists() and not self.refresh:
            entry = json.loads(path.read_text(encoding="utf-8"))
            return Page(entry["body"], entry["fetched_on"], fresh=False)
        body = self._download(url)
        entry = {"url": url, "fetched_on": datetime.now(timezone.utc).date().isoformat(), "body": body}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        return Page(body, entry["fetched_on"], fresh=True)

    def _download(self, url: str) -> str:
        if self._client is None:
            self._client = httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=60, follow_redirects=True)
        for attempt in range(4):
            wait = self.delay_s - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            log.info("GET %s", url)
            try:
                resp = self._client.get(url)
            except httpx.TransportError as exc:
                error = f"network error: {exc}"
            else:
                self._last = time.monotonic()
                if resp.status_code == 200:
                    return resp.text
                if resp.status_code not in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"GET {url} failed with HTTP {resp.status_code}")
                error = f"HTTP {resp.status_code}"
            backoff = 5 * 2 ** attempt
            log.warning("%s for %s, retrying in %d s", error, url, backoff)
            time.sleep(backoff)
        raise RuntimeError(f"GET {url} kept failing ({error})")


# --------------------------------------------------------------------------
# HTML to plain text
# --------------------------------------------------------------------------

_BLOCK_TAGS = {"p", "div", "section", "article", "table", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "hr"}
_SKIP_TAGS = {"script", "style", "img", "svg", "button"}
_BARE_URL = re.compile(r"^\s*(https?://|www\.)\S+\s*$", re.I)


class _TextExtractor(HTMLParser):
    """Turns an HTML fragment into readable plain text.

    Paragraphs become blank-line separated, list items get "- " or "1. ",
    block quotes get "> ", links keep their text but lose the address, and
    a link whose text is itself an address is dropped.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links_removed = 0
        self._lists: list[list] = []      # [kind, counter] per open <ul>/<ol>
        self._quote_starts: list[int] = []
        self._link_start: int | None = None
        self._skip = 0
        self._pre = 0
        self._tag_badges = 0  # open <a class="post-tag"> elements

    def handle_starttag(self, tag, attrs):  # noqa: ANN001
        if tag in _SKIP_TAGS:
            if tag not in ("img",):  # img is a void tag and never closes
                self._skip += 1
            return
        if tag == "br":
            self.parts.append("\n")
        elif tag in ("ul", "ol"):
            self._lists.append([tag, 0])
            self.parts.append("\n\n")
        elif tag == "li":
            marker = "- "
            if self._lists:
                self._lists[-1][1] += 1
                if self._lists[-1][0] == "ol":
                    marker = f"{self._lists[-1][1]}. "
            self.parts.append("\n" + "  " * max(len(self._lists) - 1, 0) + marker)
        elif tag == "blockquote":
            self.parts.append("\n\n")
            self._quote_starts.append(len(self.parts))
        elif tag == "pre":
            self._pre += 1
            self.parts.append("\n\n")
        elif tag == "a" and "post-tag" in (dict(attrs).get("class") or "").split():
            self._skip += 1  # Stack Exchange tag badge such as [united-states], not part of the prose
            self._tag_badges += 1
        elif tag == "a" and dict(attrs).get("href"):
            self._link_start = len(self.parts)
        elif tag in ("td", "th"):
            self.parts.append(" | ")
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_endtag(self, tag):  # noqa: ANN001
        if tag in _SKIP_TAGS:
            if tag != "img":
                self._skip = max(self._skip - 1, 0)
            return
        if tag in ("ul", "ol") and self._lists:
            self._lists.pop()
            self.parts.append("\n\n")
        elif tag == "blockquote" and self._quote_starts:
            start = self._quote_starts.pop()
            quoted = _normalise("".join(self.parts[start:]))
            self.parts[start:] = ["\n".join("> " + line if line else ">" for line in quoted.split("\n")), "\n\n"]
        elif tag == "pre":
            self._pre = max(self._pre - 1, 0)
            self.parts.append("\n\n")
        elif tag == "a" and self._tag_badges:
            self._tag_badges -= 1
            self._skip = max(self._skip - 1, 0)
        elif tag == "a" and self._link_start is not None:
            self.links_removed += 1
            if _BARE_URL.match("".join(self.parts[self._link_start:])):
                del self.parts[self._link_start:]
            self._link_start = None
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_data(self, data):  # noqa: ANN001
        if self._skip:
            return
        self.parts.append(data if self._pre else re.sub(r"\s+", " ", data))

    def text(self) -> str:
        return _normalise("".join(self.parts))


def _normalise(text: str) -> str:
    text = text.replace("\xa0", " ").replace("\u200b", "")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def html_to_text(fragment: str) -> tuple[str, int]:
    """Return (plain text, number of links whose address was removed)."""
    parser = _TextExtractor()
    parser.feed(fragment)
    parser.close()
    return parser.text(), parser.links_removed


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text))


_DISCLAIMER = re.compile(
    r"\b(IANAL|I am not a lawyer|I['\u2019]m not a lawyer|I am not your lawyer|I['\u2019]m not your lawyer|"
    r"(this|that) is not legal advice|not legal advice)\b",
    re.I,
)


def strip_disclaimers(text: str) -> tuple[str, int]:
    """Remove sentences that say "I am not a lawyer" or "not legal advice"."""
    removed = 0
    out_lines = []
    for line in text.split("\n"):
        sentences = re.split(r"(?<=[.!?])\s+", line)
        kept = [s for s in sentences if not _DISCLAIMER.search(s)]
        removed += len(sentences) - len(kept)
        if kept:  # a line whose every sentence was a disclaimer is dropped entirely
            out_lines.append(" ".join(kept))
    return _normalise("\n".join(out_lines)), removed


# --------------------------------------------------------------------------
# Seeded selection
# --------------------------------------------------------------------------

def round_robin(items: list[dict], group_key: str, rng: random.Random) -> list[dict]:
    """Order items so that groups take turns. Same input and seed, same order."""
    groups: dict[str, list[dict]] = {}
    for item in items:
        groups.setdefault(str(item["meta"][group_key]), []).append(item)
    order = sorted(groups)
    rng.shuffle(order)
    for name in order:
        rng.shuffle(groups[name])
    ranked: list[dict] = []
    while any(groups.values()):
        for name in order:
            if groups[name]:
                ranked.append(groups[name].pop(0))
    return ranked


# --------------------------------------------------------------------------
# Law: Law Stack Exchange
# --------------------------------------------------------------------------

SE_API = "https://api.stackexchange.com/2.3"
LAW_POOL_TARGET = 160
LAW_MAX_PAGES = 20
LAW_MIN_ANSWER_SCORE = 3
LAW_MAX_QUESTION_WORDS = 250
LAW_ANSWER_WORDS = (40, 400)

# Tags that pin a question to a jurisdiction other than the United States, or
# to several at once. Questions with none of these are US or unspecified.
NON_US_TAGS = frozenset("""
united-kingdom england-and-wales scotland northern-ireland wales ireland european-union gdpr
canada british-columbia ontario quebec alberta australia new-south-wales victoria queensland
new-zealand germany france netherlands belgium switzerland austria spain portugal italy
sweden norway denmark finland poland czech-republic greece russia ukraine turkey israel
india indian-penal-code indian-constitutional-law pakistan china hong-kong japan
south-korea singapore philippines brazil mexico argentina south-africa nigeria
international comparative-law
""".split())
US_TAG = re.compile(
    r"^(united-states|us-.*|federal-courts|first-amendment|fourth-amendment|fifth-amendment|"
    r"new-york-state|new-york-city|california|texas|florida|washington|oregon|new-jersey|"
    r"massachusetts|pennsylvania|colorado|georgia|illinois|ohio|michigan|virginia|arizona|utah|"
    r"nevada|maryland|wisconsin|north-carolina)$"
)
_NON_US_WORDS = re.compile(
    r"\b(UK|U\.K\.|England|English law|Scotland|Wales|Britain|British|Canada|Canadian|Australia|"
    r"Australian|India|Germany|German|France|EU|European Union|Ireland|Irish|New Zealand)\b"
)


def law_jurisdiction_ok(tags: list[str], text: str) -> bool:
    """US-tagged, or no jurisdiction tag and no other country named in the question."""
    if set(tags) & NON_US_TAGS:
        return False
    if any(US_TAG.match(t) for t in tags):
        return True
    return not _NON_US_WORDS.search(text)


def collect_law(fetcher: Fetcher) -> list[dict]:
    pool: list[dict] = []
    for page_no in range(1, LAW_MAX_PAGES + 1):
        url = f"{SE_API}/questions?site=law&sort=votes&order=desc&pagesize=100&page={page_no}&filter=withbody"
        page = fetcher.get(url)
        data = json.loads(page.text)
        _honour_backoff(data, page)

        candidates = {}
        for q in data.get("items", []):
            if not q.get("accepted_answer_id") or q.get("closed_date"):
                continue
            title = html.unescape(q["title"])
            body, _ = html_to_text(q["body"])
            question = f"{title}\n\n{body}"
            if word_count(question) > LAW_MAX_QUESTION_WORDS:
                continue
            if not law_jurisdiction_ok(q.get("tags", []), question):
                continue
            candidates[q["accepted_answer_id"]] = (q, question)

        if candidates:
            ids = ";".join(str(i) for i in sorted(candidates))
            apage = fetcher.get(f"{SE_API}/answers/{ids}?site=law&pagesize=100&filter=withbody")
            adata = json.loads(apage.text)
            _honour_backoff(adata, apage)
            for a in adata.get("items", []):
                q, question = candidates[a["answer_id"]]
                item = _law_item(q, question, a, apage.fetched_on)
                if item:
                    pool.append(item)

        log.info("law: page %d, %d eligible so far", page_no, len(pool))
        if len(pool) >= LAW_POOL_TARGET or not data.get("has_more"):
            break
    return pool


def _law_item(q: dict, question: str, a: dict, fetched_on: str) -> dict | None:
    if a.get("score", 0) < LAW_MIN_ANSWER_SCORE:
        return None
    text, links = html_to_text(a["body"])
    text, disclaimers = strip_disclaimers(text)
    lo, hi = LAW_ANSWER_WORDS
    if not lo <= word_count(text) <= hi:
        return None
    edits = []
    if links:
        edits.append(f"removed {links} link address(es), link text kept")
    if disclaimers:
        edits.append(f"removed {disclaimers} 'not a lawyer' or 'not legal advice' sentence(s)")
    owner = a.get("owner", {})
    tags = q.get("tags", [])
    topic = next((t for t in tags if not US_TAG.match(t)), tags[0] if tags else "none")
    return {
        "source_id": f"law-se-{q['question_id']}",
        "task_type": "law",
        "question": question,
        "reference_answer": text,
        "source_url": q["link"],
        "licence": a.get("content_license", "CC BY-SA 4.0"),
        "attribution": {
            "question_author": html.unescape(q.get("owner", {}).get("display_name", "unknown")),
            "answer_author": html.unescape(owner.get("display_name", "unknown")),
            "answer_url": f"https://law.stackexchange.com/a/{a['answer_id']}",
        },
        "edits": edits,
        "retrieved": fetched_on,
        "meta": {"topic": topic, "tags": tags, "question_score": q["score"], "answer_score": a["score"]},
    }


def _honour_backoff(data: dict, page: Page) -> None:
    if data.get("error_id"):
        raise RuntimeError(f"Stack Exchange API error: {data.get('error_name')}: {data.get('error_message')}")
    if page.fresh and data.get("backoff"):
        log.info("Stack Exchange asked to wait %s s", data["backoff"])
        time.sleep(int(data["backoff"]))


# --------------------------------------------------------------------------
# Tax: IRS FAQs
# --------------------------------------------------------------------------

IRS_ROOT = "https://www.irs.gov"
IRS_FAQ_INDEX = f"{IRS_ROOT}/faqs"
TAX_ANSWER_WORDS = (30, 350)
TAX_MAX_QUESTION_WORDS = 80
_YEAR = re.compile(r"\b(19[89]\d|20[0-4]\d)\b")
_NOT_A_YEAR_BEFORE = re.compile(r"(form|publication|pub\.?|schedule|notice|section|line|code|no\.?)\s*$", re.I)
# Trailing link lists and page metadata ("Subcategory: ... Category: ...") that are not part of the answer.
_ANSWER_TAIL = re.compile(r"^(additional information|related (topics|resources)|references?|(sub)?category)\s*:?\s*$",
                          re.I | re.M)


def mentions_year(text: str) -> bool:
    """True if the text names a calendar year (not a form or publication number)."""
    for m in _YEAR.finditer(text):
        if not _NOT_A_YEAR_BEFORE.search(text[max(0, m.start() - 14):m.start()]):
            return True
    return False


class _AccordionParser(HTMLParser):
    """Pulls (question, answer extractor) pairs out of IRS FAQ accordion markup."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.pairs: list[tuple[str, _TextExtractor]] = []
        self._question: str | None = None
        self._qparts: list[str] | None = None
        self._body: _TextExtractor | None = None
        self._depth = 0
        self._body_depth = 0

    def handle_starttag(self, tag, attrs):  # noqa: ANN001
        if tag == "div":
            self._depth += 1
        if self._body is not None:
            self._body.handle_starttag(tag, attrs)
            return
        classes = (dict(attrs).get("class") or "").split()
        if tag == "button" and "accordion-button" in classes:
            self._qparts = []
        elif tag == "div" and "accordion-body" in classes and self._question:
            self._body = _TextExtractor()
            self._body_depth = self._depth

    def handle_endtag(self, tag):  # noqa: ANN001
        if self._body is not None:
            if tag == "div" and self._depth == self._body_depth:
                self.pairs.append((self._question, self._body))
                self._body, self._question = None, None
            else:
                self._body.handle_endtag(tag)
        elif tag == "button" and self._qparts is not None:
            self._question = " ".join("".join(self._qparts).split())
            self._qparts = None
        if tag == "div":
            self._depth -= 1

    def handle_data(self, data):  # noqa: ANN001
        if self._body is not None:
            self._body.handle_data(data)
        elif self._qparts is not None:
            self._qparts.append(data)


def parse_irs_faq_page(page_html: str) -> list[tuple[str, str, int]]:
    """Return (question, cleaned answer, links removed) for each FAQ on a page."""
    parser = _AccordionParser()
    parser.feed(page_html)
    parser.close()
    out = []
    for question, body in parser.pairs:
        answer = body.text()
        answer = re.sub(r"^answer\s*:\s*", "", answer, flags=re.I).strip()
        tail = _ANSWER_TAIL.search(answer)
        if tail:
            answer = answer[:tail.start()].strip()
        out.append((question, answer, body.links_removed))
    return out


def collect_tax(fetcher: Fetcher) -> list[dict]:
    index = fetcher.get(IRS_FAQ_INDEX).text
    sections = sorted(set(re.findall(r'href="(/faqs/[a-z0-9-]+)"', index)))
    pages = set(sections)
    for section in sections:
        section_html = fetcher.get(IRS_ROOT + section).text
        pages |= set(re.findall(rf'href="({re.escape(section)}/[a-z0-9-]+)"', section_html))

    pool: list[dict] = []
    seen: set[str] = set()
    for path in sorted(pages):
        page = fetcher.get(IRS_ROOT + path)
        for question, answer, links in parse_irs_faq_page(page.text):
            key = re.sub(r"[^a-z0-9]", "", question.lower())
            if not question or key in seen:
                continue
            seen.add(key)
            lo, hi = TAX_ANSWER_WORDS
            if word_count(question) > TAX_MAX_QUESTION_WORDS or not lo <= word_count(answer) <= hi:
                continue
            if mentions_year(question) or mentions_year(answer):
                continue
            pool.append({
                "source_id": "tax-irs-" + hashlib.sha1(key.encode()).hexdigest()[:10],
                "task_type": "tax",
                "question": question,
                "reference_answer": answer,
                "source_url": IRS_ROOT + path,
                "licence": "Public domain (US federal government work)",
                "attribution": {"publisher": "Internal Revenue Service"},
                "edits": [f"removed {links} link address(es), link text kept"] if links else [],
                "retrieved": page.fetched_on,
                "meta": {"topic": path.split("/")[2], "page": path},
            })
        log.info("tax: %s, %d eligible so far", path, len(pool))
    return pool


# --------------------------------------------------------------------------
# Support: Bitext customer support dataset
# --------------------------------------------------------------------------

BITEXT_CSV = (
    "https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset/"
    "resolve/main/Bitext_Sample_Customer_Support_Training_Dataset_27K_responses-v11.csv"
)
BITEXT_CARD = "https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset"
SUPPORT_EXCLUDED_FLAGS = set("WK")  # W offensive language, K keyword-only requests
SUPPORT_ANSWER_WORDS = (40, 300)
SUPPORT_MIN_QUESTION_WORDS = 4
SUPPORT_POOL_PER_INTENT = 8
_PLACEHOLDER = re.compile(r"\{\{([^{}]+)\}\}")

# Placeholders that name a button, page or menu: replaced by their own name.
UI_LABELS = frozenset("""
Settings|Profile|Account Change|Upgrade Account|Forgot Password|Order Status|Order Tracking|
Forgot PIN|Forgot Access Key|Account Recovery|Security|Profile Settings|Cancel Purchase|
Purchase History|Reset Password|Track Order|Forgot Key|Reset PIN|Purchase Details
""".replace("\n", "").split("|"))

# Fictional people: no real customer data, varied names.
_PEOPLE = [
    ("Dana Rivera", "Ms.", "Rivera"), ("Omar Haddad", "Mr.", "Haddad"), ("Priya Nair", "Dr.", "Nair"),
    ("Lucas Moreau", "Mr.", "Moreau"), ("Grace Okafor", "Ms.", "Okafor"), ("Kenji Sato", "Mr.", "Sato"),
]
_ACCOUNT_TYPES = ["Premium", "Business", "Family", "Standard", "Pro", "Free"]
_CITIES = ["Denver", "Portland", "Austin", "Columbus", "Raleigh", "Madison"]
_COUNTRIES = ["Canada", "Mexico", "Germany", "Japan", "Australia", "Ireland"]


def placeholder_values(rng: random.Random) -> dict[str, str]:
    """Concrete but fictional values, drawn once per item so question and answer agree.

    Addresses use the reserved example.com domain and phone numbers the
    fictional 555-01xx range.
    """
    full, salutation, last = rng.choice(_PEOPLE)
    account = rng.choice(_ACCOUNT_TYPES)
    values = {
        "Order Number": f"ORD-{rng.randint(100000, 999999)}",
        "Invoice Number": f"INV-{rng.randint(100000, 999999)}",
        "Tracking Number": f"TRK{rng.randint(10**9, 10**10 - 1)}",
        "Account Type": account,
        "Account Category": account,
        "Profile Type": account,
        "Customer Support Phone Number": "(800) 555-0142",
        "Customer Support Hours": "Monday to Friday, 8 a.m. to 8 p.m. Eastern Time",
        "Customer Support Email": "support@example.com",
        "Website URL": "www.example.com",
        "Login Page URL": "www.example.com/login",
        "Account Recovery Page URL": "www.example.com/account/recover",
        "Online Company Portal Info": "account at www.example.com",
        "Online Order Interaction": "Order History",
        "Live Chat Support": "Live Chat",
        "Date Range": rng.choice(["3 to 5", "2 to 4", "5 to 7"]),
        "Delivery City": rng.choice(_CITIES),
        "Delivery Country": rng.choice(_COUNTRIES),
        "Currency Symbol": "$",
        "Refund Amount": f"{rng.randint(15, 240)}.{rng.choice(['00', '50', '99'])}",
        "Money Amount": f"{rng.randint(5, 120)}.00",
        "Person Name": full,
        "Client Name": full,
        "Client First Name": full.split()[0],
        "Client Last Name": last,
        "Salutation": salutation,
    }
    values.update({label: label for label in UI_LABELS})
    return values


_ID_PLACEHOLDERS = ("Invoice Number", "Order Number", "Tracking Number")
_LITERAL_ID = re.compile(r"(?<![A-Za-z0-9])#?(\d{3,})\b")


def reuse_question_id(instruction: str, response: str, values: dict[str, str]) -> dict[str, str]:
    """Use the ID the customer typed when the reply has a placeholder for it.

    Some Bitext rows have a literal number in the request ("bill #37777") but
    "{{Invoice Number}}" in the reply. Filling the placeholder with a random
    number would make question and reference disagree.
    """
    in_question = set(_PLACEHOLDER.findall(instruction))
    missing = [p for p in _ID_PLACEHOLDERS if p in _PLACEHOLDER.findall(response) and p not in in_question]
    literal = _LITERAL_ID.search(_PLACEHOLDER.sub("", instruction))
    if len(missing) == 1 and literal:
        return {**values, missing[0]: literal.group(1)}
    return values


_ORDER_ACTION = {"cancel_order": "Cancel Order", "change_order": "Change Order"}
_REPEATED_LABEL = re.compile(r"(['\"])([^'\"\n]+)\1 or \1\2\1")


def resolve_order_labels(response: str, intent: str) -> str:
    """Give {{Online Order Interaction}} a label that fits where it appears.

    Bitext uses that one placeholder both for the orders page and for the
    button that acts on an order ("look for the option labeled ..."). In a
    cancel or change request the button becomes "Cancel Order" or "Change
    Order"; everywhere else it is the "Order History" page.
    """
    action = _ORDER_ACTION.get(intent)

    def label(m: re.Match) -> str:
        before = response[max(0, m.start() - 60):m.start()].lower()
        return action if action and re.search(r"option|button|label", before) else "Order History"

    return re.sub(r"\{\{Online Order Interaction\}\}", label, response)


def collapse_repeated_labels(text: str) -> str:
    """'Order History' or 'Order History' -> 'Order History'."""
    return _REPEATED_LABEL.sub(r"\1\2\1", text)


def fill_placeholders(text: str, values: dict[str, str]) -> str | None:
    """Replace {{Name}} with its value. None if any placeholder is unknown or malformed."""
    if any(name not in values for name in _PLACEHOLDER.findall(text)):
        return None
    filled = _PLACEHOLDER.sub(lambda m: values[m.group(1)], text)
    return None if "{{" in filled or "}}" in filled else filled


_STEP_LINE = re.compile(r"^\s*(\d+\.|-)\s+\S", re.M)


def has_steps(answer: str) -> bool:
    """True if the reply gives at least one numbered or bulleted step.

    About half of the Bitext replies only ask the customer for more details.
    Such a reference has no facts, so a "subtly wrong" candidate cannot be
    written against it and graders have nothing to check. Every intent has
    enough replies with steps, so this filter keeps all 27 intents.
    """
    return bool(_STEP_LINE.search(answer))


def collect_support(fetcher: Fetcher) -> list[dict]:
    page = fetcher.get(BITEXT_CSV)
    by_intent: dict[str, list[dict]] = {}
    seen: set[str] = set()
    for row_no, row in enumerate(csv.DictReader(io.StringIO(page.text))):
        if set(row["flags"]) & SUPPORT_EXCLUDED_FLAGS:
            continue
        key = row["instruction"].strip().lower()
        if key in seen:
            continue
        seen.add(key)
        values = placeholder_values(random.Random(f"{SEED}-support-{row_no}"))
        values = reuse_question_id(row["instruction"], row["response"], values)
        question = fill_placeholders(row["instruction"].strip(), values)
        answer = fill_placeholders(resolve_order_labels(row["response"].strip(), row["intent"]), values)
        if question is None or answer is None:
            continue
        answer = collapse_repeated_labels(answer)
        lo, hi = SUPPORT_ANSWER_WORDS
        if word_count(question) < SUPPORT_MIN_QUESTION_WORDS or not lo <= word_count(answer) <= hi:
            continue
        if not has_steps(answer):
            continue
        edits = []
        if _PLACEHOLDER.search(row["instruction"] + row["response"]):
            edits.append("replaced {{placeholders}} with fictional details")
        by_intent.setdefault(row["intent"], []).append({
            "source_id": f"support-bitext-{row_no}",
            "task_type": "support",
            "question": question,
            "reference_answer": _normalise(answer),
            "source_url": BITEXT_CARD,
            "licence": "CDLA-Sharing-1.0",
            "attribution": {"publisher": "Bitext Innovations", "row": row_no},
            "edits": edits,
            "retrieved": page.fetched_on,
            "meta": {"topic": row["intent"], "category": row["category"], "flags": row["flags"]},
        })

    # Keep a small, seeded sample per intent so the raw file stays readable.
    pool: list[dict] = []
    rng = random.Random(f"{SEED}-support-pool")
    for intent in sorted(by_intent):
        rows = by_intent[intent]
        pool.extend(rng.sample(rows, min(SUPPORT_POOL_PER_INTENT, len(rows))))
    log.info("support: %d eligible rows over %d intents, kept %d", sum(map(len, by_intent.values())), len(by_intent), len(pool))
    return pool


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

COLLECTORS = {"law": collect_law, "tax": collect_tax, "support": collect_support}
SOURCES = {
    "law": {"name": "Law Stack Exchange", "url": "https://law.stackexchange.com", "licence": "CC BY-SA (version per post)"},
    "tax": {"name": "IRS frequently asked questions", "url": IRS_FAQ_INDEX, "licence": "Public domain (US federal government work)"},
    "support": {"name": "Bitext customer support dataset", "url": BITEXT_CARD, "licence": "CDLA-Sharing-1.0"},
}


def rank_and_select(task: str, pool: list[dict], previous: list[dict] | None = None) -> list[dict]:
    """Order the pool and mark the first PER_TASK items as selected.

    With a previous selection, every item keeps its rank. A selected item that
    is no longer eligible gives its rank to the next spare, so the generation
    plan (which follows rank) is unchanged for every other item, including the
    ones the author wrote by hand.
    """
    seeded = round_robin(pool, "topic", random.Random(f"{SEED}-{task}-select"))
    if not previous:
        ranked = seeded
    else:
        by_id = {i["source_id"]: i for i in pool}
        before = sorted(previous, key=lambda i: i["rank"])
        known = {i["source_id"] for i in before}
        spares = [i["source_id"] for i in before if not i["selected"] and i["source_id"] in by_id]
        spares += [i["source_id"] for i in seeded if i["source_id"] not in known]
        ranked = []
        for old in (i for i in before if i["selected"]):
            if old["source_id"] in by_id:
                ranked.append(by_id[old["source_id"]])
            elif spares:
                new = by_id[spares.pop(0)]
                new["replaces"] = old["source_id"]
                log.info("%s: %s is no longer eligible, replaced by spare %s", task, old["source_id"], new["source_id"])
                ranked.append(new)
        ranked += [by_id[s] for s in spares]
    for rank, item in enumerate(ranked):
        item["rank"] = rank
        item["selected"] = rank < PER_TASK
    return ranked


def write_raw(task: str, items: list[dict], raw_dir: Path = RAW_DIR) -> Path:
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / f"{task}.json"
    doc = {
        "task_type": task,
        "source": SOURCES[task],
        "seed": SEED,
        "selected": sum(1 for i in items if i["selected"]),
        "spares": sum(1 for i in items if not i["selected"]),
        "items": items,
    }
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--only", choices=sorted(COLLECTORS), help="collect one task type")
    parser.add_argument("--refresh", action="store_true", help="download again instead of using the cache")
    parser.add_argument("--reselect", action="store_true",
                        help="ignore the existing selection and draw a new one (changes the generation plan)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # our own GET lines are enough

    fetcher = Fetcher(refresh=args.refresh)
    ok = True
    for task in [args.only] if args.only else list(COLLECTORS):
        existing = RAW_DIR / f"{task}.json"
        previous = None
        if existing.is_file() and not args.reselect:
            previous = json.loads(existing.read_text(encoding="utf-8"))["items"]
        items = rank_and_select(task, COLLECTORS[task](fetcher), previous)
        path = write_raw(task, items)
        selected = sum(1 for i in items if i["selected"])
        log.info("%s: wrote %s (%d selected, %d spares)", task, path, selected, len(items) - selected)
        if selected < PER_TASK:
            log.error("%s: only %d eligible items, need %d. Loosen the filters or add pages.", task, selected, PER_TASK)
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
