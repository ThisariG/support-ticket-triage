"""Generate a small synthetic ticket file for tests, CI and offline demos.

Columns match the public Customer Support Tickets dataset (subject, body,
queue, priority, language), so the same cleaning code handles both. Every
ticket is invented. Run:  python scripts/make_sample_data.py
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "data" / "sample" / "tickets_sample.csv"

QUEUES = {
    "Billing and Payments": {
        "subjects": ["Charged twice this month", "Invoice shows wrong amount", "Payment failed",
                     "Question about my bill", "Unexpected subscription fee"],
        "issues": ["I was charged twice for the same invoice", "the invoice total includes a fee I did not agree to",
                   "my card payment was declined although the card is valid", "the tax amount on my bill looks wrong",
                   "I was billed after cancelling my subscription"],
        "asks": ["Please correct the invoice.", "Can you reverse the duplicate charge?",
                 "Please explain the extra fee on my statement.", "I need an updated invoice for accounting."],
    },
    "Technical Support": {
        "subjects": ["App crashes on startup", "Error when exporting data", "Sync not working",
                     "Login page shows an error", "Integration stopped working"],
        "issues": ["the desktop app crashes every time I open it", "exporting a report fails with error code 500",
                   "data stopped syncing between devices since the last update", "the API integration returns timeout errors",
                   "the dashboard freezes when I apply a filter"],
        "asks": ["I already reinstalled and cleared the cache.", "Logs are attached, please investigate.",
                 "Is there a known bug in the latest version?", "Please help me troubleshoot this."],
    },
    "Returns and Exchanges": {
        "subjects": ["Return request", "Wrong item delivered", "Exchange for a different size",
                     "Damaged product", "How do I send this back"],
        "issues": ["the item arrived damaged in the box", "I received a different model than I ordered",
                   "the device does not fit my setup and I want to return it", "the package was missing a part",
                   "I would like to exchange the product for another colour"],
        "asks": ["Please send me a return label.", "How long does the exchange take?",
                 "Can I get a replacement instead?", "What is the return process?"],
    },
    "Sales and Pre-Sales": {
        "subjects": ["Pricing for 50 users", "Question before buying", "Enterprise plan details",
                     "Request a product demo", "Discount for non-profits"],
        "issues": ["we are evaluating your product for a team of 50 people", "I want to compare the business and enterprise plans",
                   "we need to know if the product supports single sign-on before we buy",
                   "our school is interested in a volume licence", "I would like a demo for our managers"],
        "asks": ["Could someone from sales contact me?", "Please send a quote.",
                 "Do you offer an annual discount?", "Can we schedule a call next week?"],
    },
    "Service Outages and Maintenance": {
        "subjects": ["Service is down", "Platform unavailable", "Planned maintenance question",
                     "Outage affecting all users", "Status page not updated"],
        "issues": ["none of our users can reach the platform since this morning", "the service has been unavailable for two hours",
                   "the maintenance window overlaps with our month-end close", "all requests to the cloud service fail in our region",
                   "the system went offline during peak hours"],
        "asks": ["This is blocking our whole team.", "When will service be restored?",
                 "Please confirm whether this is a known outage.", "Can the maintenance be moved?"],
    },
    # Too small to keep: shows the min-examples filter working.
    "Human Resources": {
        "subjects": ["Job application status"],
        "issues": ["I applied for a role last month and have not heard back"],
        "asks": ["Could you check my application?"],
    },
}

GERMAN = [
    ("Rechnung falsch", "Meine Rechnung enthält eine doppelte Gebühr. Bitte korrigieren."),
    ("App stürzt ab", "Die Anwendung stürzt nach dem Update beim Start ab."),
]

OPENERS = ["Hello,", "Hi team,", "Dear support,", "Good morning,", ""]
CLOSERS = ["Thanks.", "Kind regards.", "Thank you for your help.", "Best wishes.", ""]
PRIORITIES = ["low", "medium", "high"]


def main(rows_per_queue: int = 70, seed: int = 7) -> None:
    rng = random.Random(seed)
    rows = []
    for queue, parts in QUEUES.items():
        n = 8 if queue == "Human Resources" else rows_per_queue
        for _ in range(n):
            body = " ".join(x for x in [
                rng.choice(OPENERS),
                rng.choice(parts["issues"]).capitalize() + ".",
                rng.choice(parts["asks"]),
                rng.choice(CLOSERS),
            ] if x)
            rows.append({"subject": rng.choice(parts["subjects"]), "body": body, "queue": queue,
                         "priority": rng.choice(PRIORITIES), "language": "en"})
    for subject, body in GERMAN * 5:
        rows.append({"subject": subject, "body": body, "queue": "Billing and Payments",
                     "priority": "medium", "language": "de"})
    rng.shuffle(rows)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["subject", "body", "queue", "priority", "language"])
        writer.writeheader()
        writer.writerows(rows)
    print("Wrote %d synthetic tickets to %s" % (len(rows), OUT))


if __name__ == "__main__":
    main()
