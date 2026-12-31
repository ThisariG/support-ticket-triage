"""Add fabricated personal details to real tickets, then measure how well the redactor removes them.

Personal details are added to TEST tickets only, never to the training data.
Every value is fake: names from Faker (fixed seed), emails at example.com/.net/.org,
phone numbers in the 555-0100..0199 range reserved for fiction, IPs from the
documentation ranges and card numbers that are published test numbers.

    python scripts/inject_pii.py                                         # synthetic sample
    python scripts/inject_pii.py --input build/data/test/test.csv --count 40
    python scripts/inject_pii.py --input build/data/test/test.csv --presidio   # with the extra layer

Writes build/pii_eval/tickets_with_injected_pii.json (use it in demos with
`python -m app.triage ... --show-redacted`) and build/pii_eval/report.json (evidence).
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import pii  # noqa: E402

TEST_CARDS = ["4111 1111 1111 1111", "5555 5555 5555 4444", "4012 8888 8888 1881", "3782 822463 10005"]
TEST_IP_PREFIXES = ["192.0.2", "198.51.100", "203.0.113"]

INTROS = ["Hi, my name is {name}.", "Hello, this is {name}.", "Hi team, I'm {name} from the operations team."]
SIGNOFFS = ["Kind regards,\n{name}", "Thanks,\n{first}", "Best regards, {name}", "Sincerely,\n{name}", "Cheers, {first}"]
BARE = ["{name} from our finance team asked me to follow up on this.", "Please copy {name} on your reply."]
EMAIL_LINES = ["You can reach me at {email}.", "Please reply to {email}.", "My login email is {email}."]
PHONE_LINES = ["Call me on {phone} if that is easier.", "My number is {phone}."]
ACCOUNT_LINES = ["My account number is {acc}.", "Customer ID: {acc}.", "This is for customer number {acc}."]
CARD_LINES = ["The charge was made on card {card}."]
IP_LINES = ["Our server at {ip} gets the error.", "Requests from {ip} are failing."]


def load_tickets(path: Path, language: str = "en") -> list[dict]:
    """Read a CSV with subject/body columns (raw data) or a text column (split output)."""
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    tickets = []
    for i, row in enumerate(rows):
        if "language" in row and row["language"] and row["language"].lower() != language:
            continue
        if "body" in row:
            subject, body = row.get("subject") or "", row.get("body") or ""
        else:
            subject, body = "", row.get("text") or ""
        if len(body.strip()) >= 20:
            tickets.append({"ticket_id": "R-%05d" % i, "subject": subject.strip(), "body": body.strip()})
    return tickets


class FakeValues:
    def __init__(self, seed: int):
        from faker import Faker  # pip install faker (in requirements-dev.txt)

        self.fake = Faker("en_US")
        self.fake.seed_instance(seed)
        self.rng = random.Random(seed)

    def name(self) -> tuple[str, str]:
        first, last = self.fake.first_name(), self.fake.last_name()
        return first, "%s %s" % (first, last)

    def email(self, first: str, last: str) -> str:
        clean = lambda s: re.sub(r"[^a-z]", "", s.lower())  # noqa: E731
        user = self.rng.choice(["%s.%s", "%s%s", "%s_%s"]) % (clean(first), clean(last))
        return "%s%s@%s" % (user, self.rng.choice(["", str(self.rng.randrange(10, 99))]),
                            self.rng.choice(["example.com", "example.net", "example.org"]))

    def phone(self) -> str:
        area = self.rng.choice(["202", "312", "415", "617", "718"])
        line = "01%02d" % self.rng.randrange(100)
        return self.rng.choice(["+1 %s-555-%s", "(%s) 555-%s", "%s.555.%s"]) % (area, line)

    def account(self) -> str:
        n = self.rng.randrange(10 ** 6)
        return self.rng.choice(["ACC-%07d" % n, "CUST%05d" % (n % 10 ** 5), "%05d-%02d" % (n % 10 ** 5, n % 97)])

    def card(self) -> str:
        return self.rng.choice(TEST_CARDS)

    def ip(self) -> str:
        return "%s.%d" % (self.rng.choice(TEST_IP_PREFIXES), self.rng.randrange(1, 255))


def inject(ticket: dict, values: FakeValues) -> tuple[dict, list[dict]]:
    rng = values.rng
    first, full = values.name()
    last = full.split(" ", 1)[1]
    injected: list[dict] = []
    head, middle, tail = [], [], []

    def add(kind, style, value, line, where):
        where.append(line)
        injected.append({"type": kind, "style": style, "value": value})

    if rng.random() < 0.5:
        add("NAME", "cued", full, rng.choice(INTROS).format(name=full), head)
    if rng.random() < 0.15:
        _, other = values.name()
        add("NAME", "bare", other, rng.choice(BARE).format(name=other), middle)
    if rng.random() < 0.5:
        e = values.email(first, last)
        add("EMAIL", "cued", e, rng.choice(EMAIL_LINES).format(email=e), middle)
    if rng.random() < 0.4:
        p = values.phone()
        add("PHONE", "cued", p, rng.choice(PHONE_LINES).format(phone=p), middle)
    if rng.random() < 0.5:
        a = values.account()
        add("ACCOUNT_ID", "cued", a, rng.choice(ACCOUNT_LINES).format(acc=a), middle)
    if rng.random() < 0.1:
        c = values.card()
        add("CARD", "cued", c, rng.choice(CARD_LINES).format(card=c), middle)
    if rng.random() < 0.15:
        ip = values.ip()
        add("IP_ADDRESS", "cued", ip, rng.choice(IP_LINES).format(ip=ip), middle)
    if rng.random() < 0.6 or not injected:
        template = rng.choice(SIGNOFFS)
        value = first if "{first}" in template else full
        add("NAME", "cued", value, template.format(name=full, first=first), tail)

    body = "\n".join([" ".join(head + [ticket["body"]] + middle)] + tail).strip()
    return {**ticket, "body": body}, injected


def build_eval_set(tickets: list[dict], count: int, seed: int, control_share: float = 0.2) -> list[dict]:
    rng = random.Random(seed)
    chosen = rng.sample(tickets, min(count, len(tickets)))
    n_control = round(len(chosen) * control_share)
    values = FakeValues(seed)
    out = []
    for i, ticket in enumerate(chosen):
        if i < n_control:
            out.append({**ticket, "_pii_values": [], "_injected": [], "_control": True})
        else:
            new, injected = inject(ticket, values)
            out.append({**new, "_pii_values": sorted({x["value"] for x in injected}),
                        "_injected": injected, "_control": False})
    rng.shuffle(out)
    return out


def _leaked(value: str, kind: str, redacted: str) -> bool:
    if value in redacted:
        return True
    if kind == "NAME":  # strict: any part of the name left behind counts as a leak
        return any(re.search(r"\b%s\b" % re.escape(w), redacted) for w in value.split() if len(w) > 2)
    return False


def evaluate(eval_set: list[dict], use_presidio: bool = False) -> dict:
    found = defaultdict(lambda: {"total": 0, "removed": 0})
    misses = []
    control_hits: dict = defaultdict(int)
    control_ids = []
    for ticket in eval_set:
        redacted = pii.redact((ticket["subject"] + "\n" + ticket["body"]).strip(), use_presidio=use_presidio)
        if ticket["_control"]:
            for kind, n in redacted.counts.items():
                control_hits[kind] += n
            if redacted.counts:
                control_ids.append(ticket["ticket_id"])
            continue
        for item in ticket["_injected"]:
            key = "%s (%s)" % (item["type"], item["style"])
            found[key]["total"] += 1
            if _leaked(item["value"], item["type"], redacted.text):
                misses.append({"ticket_id": ticket["ticket_id"], "type": key, "value": item["value"]})
            else:
                found[key]["removed"] += 1
    by_type = {k: {**v, "recall": round(v["removed"] / v["total"], 3)} for k, v in sorted(found.items())}
    return {
        "tickets": len(eval_set),
        "control_tickets": sum(t["_control"] for t in eval_set),
        "presidio": use_presidio,
        "recall_by_type": by_type,
        "missed_values": misses,   # all fabricated, safe to show
        "redactions_on_untouched_tickets": dict(control_hits),
        "untouched_tickets_with_redactions": control_ids,  # check by hand: real PII in the data, or false alarms
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", default=str(ROOT / "data" / "sample" / "tickets_sample.csv"))
    parser.add_argument("--count", type=int, default=40)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--presidio", action="store_true", help="also use Presidio (pip install presidio-analyzer)")
    parser.add_argument("--out", default=str(ROOT / "build" / "pii_eval"))
    args = parser.parse_args()

    eval_set = build_eval_set(load_tickets(Path(args.input)), args.count, args.seed)
    if args.presidio and not pii.presidio_available():
        raise SystemExit("--presidio needs: pip install presidio-analyzer && python -m spacy download en_core_web_lg")
    report = evaluate(eval_set, args.presidio)
    report["input"] = args.input
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "tickets_with_injected_pii.json").write_text(json.dumps(eval_set, indent=2), encoding="utf-8")
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("%d tickets (%d left untouched as controls), presidio=%s\n"
          % (report["tickets"], report["control_tickets"], args.presidio))
    print("%-24s %7s %8s %7s" % ("detail (style)", "added", "removed", "recall"))
    for key, row in report["recall_by_type"].items():
        print("%-24s %7d %8d %7.0f%%" % (key, row["total"], row["removed"], 100 * row["recall"]))
    if report["missed_values"]:
        print("\nMissed (fabricated values):")
        for miss in report["missed_values"]:
            print("  %s  %-18s %s" % (miss["ticket_id"], miss["type"], miss["value"]))
    print("\nRedactions on untouched tickets: %s" % (report["redactions_on_untouched_tickets"] or "none"))
    print("\nSaved %s and %s" % (out / "tickets_with_injected_pii.json", out / "report.json"))


if __name__ == "__main__":
    main()