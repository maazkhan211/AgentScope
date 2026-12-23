"""A tiny example agent for the AgentScope GitHub Action: it reads invoices with regexes.

It uses no model, so the example runs anywhere without keys. Replace ``extract`` with a call to
your own agent. Run with ``--degrade`` to see the check fail: it then forgets to read the date.
"""

import json
import re
import sys
from datetime import datetime

from agentscope.adapters.sdk import serve

DEGRADE = "--degrade" in sys.argv
MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
        start=1,
    )
}


def _date(text: str) -> str:
    if m := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text):
        return m.group(0)
    if m := re.search(r"\b(\d{1,2}) ([A-Za-z]+) (\d{4})\b", text):
        return datetime(int(m[3]), MONTHS[m[2][:3].lower()], int(m[1])).date().isoformat()
    if m := re.search(r"\b([A-Z][a-z]{2}) (\d{1,2}), (\d{4})\b", text):
        return datetime(int(m[3]), MONTHS[m[1].lower()], int(m[2])).date().isoformat()
    return ""


def extract(prompt: str) -> dict:
    text = prompt.split("Invoice text:\n", 1)[1]
    vendor = (
        (m := re.search(r"From: (.+)", text))
        and m[1]
        or (m := re.search(r"Bill from (.+?)\.", text))
        and m[1]
        or text.split(" - tax invoice")[0]
    )
    number = re.search(r"INV-\d+", text)[0]
    total = re.search(r"(?:\$|EUR |GBP )?([\d,]+\.\d{2})", text.split(number, 1)[1])[1]
    currency = re.search(r"\b(USD|EUR|GBP)\b", text)[1]
    return {
        "vendor": vendor.strip(),
        "invoice_number": number,
        "date": "" if DEGRADE else _date(text),
        "total": float(total.replace(",", "")),
        "currency": currency,
    }


def handle(request: dict, steps) -> dict:
    return {"answer": json.dumps(extract(request["case_input"]["prompt"]))}


if __name__ == "__main__":
    serve(handle)
