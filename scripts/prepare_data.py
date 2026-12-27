"""Download the public ticket dataset and save the columns the pipeline needs.

Source: Tobi-Bueck/customer-support-tickets on Hugging Face (CC BY-NC 4.0).
The raw file is not committed (see .gitignore); cite the dataset in the README.

    python scripts/prepare_data.py                      # -> data/raw/tickets.csv
    python scripts/prepare_data.py --csv downloaded.csv  # if you downloaded it by hand
    python scripts/prepare_data.py --upload s3://<bucket>/data/raw/
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "raw" / "tickets.csv"
DATASET = "Tobi-Bueck/customer-support-tickets"
COLUMNS = ["subject", "body", "queue", "priority", "language"]


def load(csv_path: str | None) -> pd.DataFrame:
    if csv_path:
        return pd.read_csv(csv_path)
    from datasets import load_dataset  # pip install datasets

    return load_dataset(DATASET, split="train").to_pandas()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", help="use a CSV you downloaded from the dataset page instead")
    parser.add_argument("--upload", help="S3 prefix to upload to, e.g. s3://bucket/data/raw/")
    args = parser.parse_args()

    df = load(args.csv)
    missing = set(COLUMNS) - set(df.columns)
    if missing:
        raise SystemExit("Dataset is missing columns %s; found %s" % (sorted(missing), list(df.columns)))
    df = df[COLUMNS]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT, index=False)

    print("Saved %d rows to %s" % (len(df), OUT))
    print("\nLanguages:\n%s" % df["language"].value_counts().to_string())
    print("\nTop queues (English):\n%s" % df[df["language"] == "en"]["queue"].value_counts().head(12).to_string())
    print("\nPriority values:\n%s" % df["priority"].value_counts().to_string())

    if args.upload:
        subprocess.run(["aws", "s3", "cp", str(OUT), args.upload.rstrip("/") + "/tickets.csv"], check=True)


if __name__ == "__main__":
    main()
