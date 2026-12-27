"""Scan a ticket dataset for personal data before you train on it.

    python scripts/scan_pii.py data/raw/tickets.csv
    python scripts/scan_pii.py data/raw/tickets.csv --presidio --show 3

Prints how many tickets contain each kind of detail and a few MASKED examples,
so you can judge whether they are real-looking personal data or false alarms
without copying anyone's details into logs. Use the result in docs/DECISIONS.md.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import pii  # noqa: E402


def mask(value: str) -> str:
    keep = 2 if len(value) > 4 else 1
    return value[:keep] + "*" * max(len(value) - keep, 3)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv")
    parser.add_argument("--language", default="en", help="only scan this language (blank = all)")
    parser.add_argument("--presidio", action="store_true")
    parser.add_argument("--show", type=int, default=3, help="masked examples per kind")
    args = parser.parse_args()

    with open(args.csv, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if args.language and rows and "language" in rows[0]:
        rows = [r for r in rows if (r.get("language") or "").lower() == args.language]

    tickets_with = Counter()
    examples = defaultdict(list)
    for i, row in enumerate(rows):
        text = "%s\n%s" % (row.get("subject") or "", row.get("body") or row.get("text") or "")
        kinds = set()
        for span in pii.find_pii(text, use_presidio=args.presidio):
            kinds.add(span.kind)
            if len(examples[span.kind]) < args.show:
                examples[span.kind].append("row %d: %s" % (i, mask(span.value)))
        tickets_with.update(kinds)

    print("Scanned %d tickets (language=%s, presidio=%s)\n" % (len(rows), args.language or "all", args.presidio))
    if not tickets_with:
        print("No personal data detected.")
        return
    print("%-12s %8s %7s" % ("kind", "tickets", "share"))
    for kind, n in tickets_with.most_common():
        print("%-12s %8d %6.1f%%" % (kind, n, 100 * n / len(rows)))
        for example in examples[kind]:
            print("    " + example)
    print("\nOpen a few of the rows above to decide: real personal data (redact training data too)"
          " or placeholders/false alarms (note it in the decision note).")


if __name__ == "__main__":
    main()
