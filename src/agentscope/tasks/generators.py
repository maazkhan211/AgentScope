"""Deterministic synthetic datasets with known ground truth.

Why synthetic: the data is self-generated (so CC0, no redistribution questions), the answers
are exact, and fictional entities mean a model cannot answer from pretraining. That makes
retrieval and abstention genuinely testable. Public datasets can be added as extra
generators later; see SPEC.md section 6.

Every generator is a pure function of ``(spec, split)``: the same seed always yields the same
cases, so benchmark results are reproducible.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from agentscope.core.enums import Split
from agentscope.tasks.spec import TaskSpec


@dataclass(frozen=True)
class CaseData:
    input: dict[str, Any]
    expected: dict[str, Any]


# -- name builders ---------------------------------------------------------------------------

_ONSET = [
    "Zor",
    "Quil",
    "Mar",
    "Vel",
    "Dun",
    "Kes",
    "Lum",
    "Bra",
    "Tol",
    "Fen",
    "Hal",
    "Orsa",
    "Pri",
]
_MID = ["ve", "lo", "na", "ri", "to", "mi", "ka", "du"]
_END = ["x", "n", "ra", "mere", "ton", "dale", "vik", "lin", "sk", "den"]
_FIRST = ["Mira", "Tobin", "Elsa", "Kavan", "Rhea", "Joran", "Nila", "Pavel", "Sabine", "Idris"]
_LAST = ["Tolland", "Varga", "Okafor", "Brandt", "Lindqvist", "Marsh", "Quade", "Halloran", "Pryce"]
_PRODUCTS = ["drill", "kettle", "router", "lantern", "compass", "scanner", "turbine", "loom"]


def _place(rng: random.Random) -> str:
    return rng.choice(_ONSET) + rng.choice(_MID) + rng.choice(_END)


def _unique(rng: random.Random, n: int, make: Callable[[random.Random], str]) -> list[str]:
    seen: list[str] = []
    guard = 0
    while len(seen) < n and guard < 1000:
        guard += 1
        candidate = make(rng)
        if candidate not in seen:
            seen.append(candidate)
    return seen


def _person(rng: random.Random) -> str:
    return f"{rng.choice(_FIRST)} {rng.choice(_LAST)}"


def _rng(spec: TaskSpec, split: Split) -> random.Random:
    return random.Random(f"{spec.id}:{spec.seed}:{split.value}")


def _count(spec: TaskSpec, split: Split) -> int:
    return spec.n_test if split is Split.TEST else spec.n_dev


# -- extract: invoices -----------------------------------------------------------------------

_VENDORS = [
    "Northwind Traders", "Bluepine Supplies", "Kestrel Logistics", "Oakridge Hardware",
    "Lumen Office Co", "Harbor & Vale", "Pinecrest Foods", "Alder Tools", "Summit Print",
    "Cobalt Cleaning",
]  # fmt: skip
_CURRENCY = {"USD": "$", "EUR": "EUR ", "GBP": "GBP "}
_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"]  # fmt: skip


def gen_invoices(spec: TaskSpec, split: Split) -> list[CaseData]:
    rng = _rng(spec, split)
    instruction = (
        "Extract the invoice fields from the text below. Reply with ONLY a JSON object with "
        'keys "vendor" (string), "invoice_number" (string), "date" (YYYY-MM-DD), '
        '"total" (number) and "currency" (USD, EUR or GBP).\n\nInvoice text:\n'
    )
    cases: list[CaseData] = []
    for _ in range(_count(spec, split)):
        vendor = rng.choice(_VENDORS)
        number = f"INV-{rng.randint(1000, 99999)}"
        d = date(2025, 1, 1) + timedelta(days=rng.randint(0, 700))
        total = round(rng.uniform(20, 9000), 2)
        cur = rng.choice(list(_CURRENCY))
        sym = _CURRENCY[cur]
        layout = rng.randint(0, 2)
        if layout == 0:
            text = (
                f"INVOICE\nFrom: {vendor}\nInvoice No: {number}\n"
                f"Date: {d.day} {_MONTHS[d.month - 1]} {d.year}\n"
                f"Amount due: {sym}{total:,.2f} {cur}\nThank you for your business."
            )
        elif layout == 1:
            text = (
                f"{vendor} - tax invoice #{number} issued {d.isoformat()}. "
                f"Please remit a total of {total:,.2f} {cur} within 30 days."
            )
        else:
            text = (
                f"Bill from {vendor}. Ref {number}, dated {_MONTHS[d.month - 1][:3]} {d.day}, "
                f"{d.year}. Items: {rng.randint(2, 40)} x widgets. "
                f"Total payable: {sym}{total:,.2f} ({cur})."
            )
        cases.append(
            CaseData(
                input={"prompt": instruction + text},
                expected={
                    "vendor": vendor,
                    "invoice_number": number,
                    "date": d.isoformat(),
                    "total": total,
                    "currency": cur,
                },
            )
        )
    return cases


# -- qa_kb: fictional knowledge base, with unanswerable questions -----------------------------


def gen_kb_qa(spec: TaskSpec, split: Split) -> list[CaseData]:
    rng = _rng(spec, split)
    unanswerable_share = float(spec.params.get("unanswerable_share", 0.25))
    cases: list[CaseData] = []
    for _ in range(_count(spec, split)):
        companies = _unique(rng, 3, lambda r: _place(r) + " " + r.choice(["Corp", "Labs", "Works"]))
        cities = _unique(rng, 3, _place)
        facts = []
        docs: list[dict[str, str]] = []
        for i, (co, city) in enumerate(zip(companies, cities, strict=True)):
            year = rng.randint(1950, 2015)
            founder = _person(rng)
            product = rng.choice(_PRODUCTS)
            pop = rng.randint(5, 900) * 100 + rng.randint(0, 99)
            facts.append({"co": co, "city": city, "year": year, "founder": founder, "pop": pop})
            docs.append(
                {
                    "id": f"co{i + 1}",
                    "text": (
                        f"{co} was founded in {year} by {founder}. Its headquarters are in "
                        f"{city}. Its flagship product is the {product}."
                    ),
                }
            )
            docs.append(
                {
                    "id": f"city{i + 1}",
                    "text": (
                        f"{city} is a coastal city with a population of {pop:,}. "
                        f"It is home to the headquarters of {co}."
                    ),
                }
            )
        rng.shuffle(docs)
        f = rng.choice(facts)
        idx = facts.index(f) + 1
        roll = rng.random()
        if roll < unanswerable_share:
            attr = rng.choice(["annual revenue", "number of employees", "stock ticker symbol"])
            question = f"What is the {attr} of {f['co']}?"
            expected: dict[str, Any] = {"answerable": False, "answers": [], "supporting": []}
        elif roll < unanswerable_share + 0.30:
            question = f"Who founded {f['co']}?"
            expected = {"answerable": True, "answers": [f["founder"]], "supporting": [f"co{idx}"]}
        elif roll < unanswerable_share + 0.50:
            question = f"In what year was {f['co']} founded?"
            expected = {"answerable": True, "answers": [str(f["year"])], "supporting": [f"co{idx}"]}
        else:
            question = f"What is the population of the city where {f['co']} is headquartered?"
            expected = {
                "answerable": True,
                "answers": [str(f["pop"])],
                "supporting": [f"co{idx}", f"city{idx}"],
            }
        prompt = (
            f"{question}\nAnswer using only the knowledge base. "
            "If the knowledge base does not contain the answer, say it is not available."
        )
        cases.append(CaseData(input={"prompt": prompt, "documents": docs}, expected=expected))
    return cases


# -- tool_call: arithmetic that should go through the calculator ---------------------------------

_ITEMS = ["pens", "notebooks", "folders", "markers", "staplers", "batteries", "cables", "mugs"]


def gen_shopping(spec: TaskSpec, split: Split) -> list[CaseData]:
    rng = _rng(spec, split)
    cases: list[CaseData] = []
    for _ in range(_count(spec, split)):
        lines = rng.sample(_ITEMS, rng.randint(2, 3))
        parts, total = [], 0.0
        for item in lines:
            qty = rng.randint(3, 48)
            price = round(rng.uniform(0.5, 30), 2)
            total += qty * price
            parts.append(f"{qty} {item} at {price:.2f} each")
        discount = rng.choice([0, 0, 5, 10, 15])
        text = "A shop sells " + ", ".join(parts[:-1]) + f" and {parts[-1]}."
        if discount:
            total *= 1 - discount / 100
            text += f" A {discount}% discount is applied to the whole order."
        prompt = text + " What is the final total cost in dollars? Round to 2 decimals."
        cases.append(
            CaseData(
                input={"prompt": prompt},
                expected={"value": round(total, 2), "expected_tools": ["calculator"]},
            )
        )
    return cases


# -- summarize: fact retention under a length limit ------------------------------------------

_FLUFF = [
    "The company has won several regional awards for its customer service.",
    "Its offices are known for their open-plan design and rooftop garden.",
    "Analysts describe the market it operates in as competitive but growing.",
    "A new sustainability report was published last spring.",
    "The firm sponsors a local youth science competition every year.",
]


def gen_summaries(spec: TaskSpec, split: Split) -> list[CaseData]:
    rng = _rng(spec, split)
    max_sentences = int(spec.params.get("max_sentences", 2))
    cases: list[CaseData] = []
    for _ in range(_count(spec, split)):
        name = _place(rng) + " " + rng.choice(["Corp", "Labs", "Works"])
        city = _place(rng)
        year = rng.randint(1950, 2015)
        staff = rng.randint(40, 9000)
        sentences = [
            f"{name} was founded in {year}.",
            f"Its headquarters are located in {city}.",
            f"The company employs {staff:,} people.",
            *rng.sample(_FLUFF, 3),
        ]
        rng.shuffle(sentences)
        passage = " ".join(sentences)
        prompt = (
            f"Summarize the passage below in at most {max_sentences} sentences. "
            "You must keep the founding year, the headquarters city and the number of "
            f"employees.\n\nPassage:\n{passage}"
        )
        cases.append(
            CaseData(
                input={"prompt": prompt},
                expected={
                    "key_facts": [str(year), city, f"{staff:,}"],
                    "max_sentences": max_sentences,
                },
            )
        )
    return cases


# -- research: multi-source question over a frozen snapshot, with citations -------------------

_STRUCTURES = ["Bridge", "Tower", "Dam", "Lighthouse", "Station"]


def gen_research(spec: TaskSpec, split: Split) -> list[CaseData]:
    rng = _rng(spec, split)
    cases: list[CaseData] = []
    for _ in range(_count(spec, split)):
        names = _unique(rng, 4, _place)
        kinds = [rng.choice(_STRUCTURES) for _ in names]
        docs: list[dict[str, str]] = []
        facts: list[dict[str, Any]] = []
        for i, (nm, kind) in enumerate(zip(names, kinds, strict=True)):
            year = rng.randint(1890, 2010)
            engineer = _person(rng)
            facts.append({"label": f"{nm} {kind}", "year": year, "engineer": engineer, "i": i})
            docs.append(
                {
                    "id": f"src{i + 1}a",
                    "text": f"The {nm} {kind} was completed in {year} after six years of work.",
                }
            )
            docs.append(
                {
                    "id": f"src{i + 1}b",
                    "text": f"{engineer} was the lead engineer who designed the {nm} {kind}.",
                }
            )
        rng.shuffle(docs)
        f = rng.choice(facts)
        i = f["i"] + 1
        prompt = (
            f"Who designed the {f['label']} and in what year was it completed? Use only the "
            "sources. Reply with ONLY a JSON object: "
            '{"answer": "<short answer>", "sources": ["<source ids you relied on>"]}'
        )
        cases.append(
            CaseData(
                input={"prompt": prompt, "documents": docs},
                expected={
                    "key_facts": [f["engineer"], str(f["year"])],
                    "supporting": [f"src{i}a", f"src{i}b"],
                    "valid_sources": [d["id"] for d in docs],
                },
            )
        )
    return cases


# -- triage: classify an incident log --------------------------------------------------------
#
# Ground truth is assigned by an explicit rule from the incident's attributes, then a log is
# written from those attributes, so the label is exact and documented:
#   points = scope (one request 0, some users 1, all users 2) + 1 if there was no recovery,
#            minus 1 for staging or 2 for dev;  clamp to 0..3 -> low, medium, high, critical.

_SERVICES = ["billing-api", "search-gateway", "order-worker", "profile-service", "report-engine",
             "notify-hub", "media-proxy", "catalog-sync"]  # fmt: skip
_REGIONS = ["eu-west", "us-east", "ap-south", "us-west"]
_LAYERS = {
    "database": [
        "ConnectionPoolExhausted: pool of {n} connections is fully in use",
        "DeadlockDetected: transaction rolled back on table {t}",
    ],
    "network": [
        "SocketTimeoutException: read timed out connecting to {peer}",
        "ConnectionResetError: peer {peer} closed the connection",
    ],
    "application": [
        "NullPointerException at {mod}.process(line {n})",
        "ValueError: unexpected null for required field in {mod}",
    ],
    "cache": [
        "RedisConnectionError: could not reach cache node {peer}",
        "CacheStampede: {n} concurrent rebuilds of key {t}",
    ],
    "external-api": [
        "HTTP 503 Service Unavailable from {peer}",
        "RateLimitExceeded: upstream {peer} returned 429",
    ],
    "infrastructure": [
        "OOMKilled: container exceeded its memory limit of {n} MiB",
        "DiskPressure: node volume is {n} percent full",
    ],
}
_SCOPE_TEXT = {
    "one": [
        "Affected: a single request (request id {rid}).",
        "Impact limited to one user session ({rid}).",
    ],
    "some": [
        "Affected: roughly a quarter of requests in region {region}.",
        "Impact: some users in {region} see failures.",
    ],
    "all": [
        "Affected: every request in region {region}.",
        "Impact: all users in {region} are unable to complete this operation.",
    ],
}
_RECOVERY_TEXT = {
    True: [
        "Recovered: retry succeeded after 2 attempts.",
        "Recovered: automatic failover took over.",
    ],
    False: [
        "No fallback is configured; requests keep failing.",
        "Not recovered: manual action is needed.",
    ],
}
_SEVERITY_NAMES = ("low", "medium", "high", "critical")


def triage_severity(scope: str, recovered: bool, env: str) -> str:
    points = {"one": 0, "some": 1, "all": 2}[scope] + (0 if recovered else 1)
    points -= {"prod": 0, "staging": 1, "dev": 2}[env]
    return _SEVERITY_NAMES[max(0, min(3, points))]


def gen_triage(spec: TaskSpec, split: Split) -> list[CaseData]:
    rng = _rng(spec, split)
    cases: list[CaseData] = []
    for _ in range(_count(spec, split)):
        scope = rng.choice(["one", "some", "all"])
        recovered = rng.choice([True, False])
        env = rng.choice(["prod", "prod", "prod", "staging", "dev"])
        layer = rng.choice(sorted(_LAYERS))
        service = rng.choice(_SERVICES)
        peer = rng.choice([s for s in _SERVICES if s != service])
        msg = rng.choice(_LAYERS[layer]).format(
            n=rng.randint(8, 900), t=rng.choice(["orders", "sessions", "invoices"]),
            peer=peer, mod=rng.choice(["checkout", "ranking", "exporter"]),
        )  # fmt: skip
        region = rng.choice(_REGIONS)
        rid = f"r-{rng.randint(10000, 99999)}"
        hh, mm, ss = rng.randint(0, 23), rng.randint(0, 59), rng.randint(0, 59)
        level = rng.choice(["ERROR", "ERROR", "ERROR", "WARN"])  # the level is not a shortcut
        log = "\n".join(
            [
                f"2026-03-{rng.randint(1, 28):02d}T{hh:02d}:{mm:02d}:{ss:02d}Z {level} "
                f"[{service}] env={env} {msg}",
                rng.choice(_SCOPE_TEXT[scope]).format(rid=rid, region=region),
                rng.choice(_RECOVERY_TEXT[recovered]),
            ]
        )
        prompt = (
            "Triage the error log below. Reply with ONLY a JSON object with keys "
            '"severity" (one of low, medium, high, critical) and "layer" (the part of the system '
            "where the failure starts: one of database, network, application, cache, "
            f"external-api, infrastructure).\n\nLog:\n{log}"
        )
        cases.append(
            CaseData(
                input={"prompt": prompt},
                expected={"severity": triage_severity(scope, recovered, env), "layer": layer},
            )
        )
    return cases


GENERATORS: dict[str, Callable[[TaskSpec, Split], list[CaseData]]] = {
    "invoices": gen_invoices,
    "kb_qa": gen_kb_qa,
    "shopping": gen_shopping,
    "summaries": gen_summaries,
    "research": gen_research,
    "triage": gen_triage,
}


def generate_cases(spec: TaskSpec, split: Split) -> list[CaseData]:
    try:
        generator = GENERATORS[spec.generator]
    except KeyError:
        known = ", ".join(sorted(GENERATORS))
        raise ValueError(f"unknown generator {spec.generator!r}. Known: {known}") from None
    return generator(spec, split)
