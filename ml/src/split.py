"""Clean the raw ticket export and split it into train and test sets.

Runs as the pipeline's first Processing step, and locally for tests:

    python ml/src/split.py --input data/sample --output build/data
"""

from __future__ import annotations

import argparse
import glob
import json
import os

import pandas as pd
from sklearn.model_selection import train_test_split

import common


def load_raw(input_dir: str) -> pd.DataFrame:
    files = sorted(glob.glob(os.path.join(input_dir, "*.csv")))
    if not files:
        raise SystemExit("No CSV files found in %s" % input_dir)
    return pd.concat([pd.read_csv(f) for f in files], ignore_index=True)


def clean(df: pd.DataFrame, top_n: int, min_examples: int) -> tuple[pd.DataFrame, dict]:
    report = {"rows_in": int(len(df))}
    missing = {"subject", "body", "queue"} - set(df.columns)
    if missing:
        raise SystemExit("Input is missing columns: %s" % sorted(missing))

    if "language" in df.columns:
        df = df[df["language"].astype(str).str.lower() == common.LANGUAGE]
    report["rows_after_language_filter"] = int(len(df))

    df = df.copy()
    df[common.TEXT_COLUMN] = [common.build_text(s, b) for s, b in zip(df["subject"], df["body"])]
    df[common.LABEL_COLUMN] = df["queue"].astype(str).str.strip()
    df = df[df[common.TEXT_COLUMN].str.len() >= 20]
    df = df.drop_duplicates(subset=[common.TEXT_COLUMN])
    report["rows_after_dedupe"] = int(len(df))

    counts = df[common.LABEL_COLUMN].value_counts()
    keep = [q for q in counts.index[:top_n] if counts[q] >= min_examples]
    df = df[df[common.LABEL_COLUMN].isin(keep)]
    report["queues_kept"] = {q: int(counts[q]) for q in keep}
    report["rows_out"] = int(len(df))
    return df[[common.TEXT_COLUMN, common.LABEL_COLUMN]], report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="/opt/ml/processing/input")
    parser.add_argument("--output", default="/opt/ml/processing")
    parser.add_argument("--top-n", type=int, default=common.TOP_N_QUEUES)
    parser.add_argument("--min-examples", type=int, default=common.MIN_EXAMPLES_PER_QUEUE)
    parser.add_argument("--test-size", type=float, default=common.TEST_SIZE)
    args = parser.parse_args(argv)

    df, report = clean(load_raw(args.input), args.top_n, args.min_examples)
    if df[common.LABEL_COLUMN].nunique() < 2:
        raise SystemExit("Need at least two queues after cleaning; check the input data.")

    train, test = train_test_split(
        df, test_size=args.test_size, random_state=common.RANDOM_SEED,
        stratify=df[common.LABEL_COLUMN],
    )
    for name, part in (("train", train), ("test", test)):
        out_dir = os.path.join(args.output, name)
        os.makedirs(out_dir, exist_ok=True)
        part.to_csv(os.path.join(out_dir, name + ".csv"), index=False)
    report.update({"train_rows": int(len(train)), "test_rows": int(len(test))})

    report_dir = os.path.join(args.output, "report")
    os.makedirs(report_dir, exist_ok=True)
    with open(os.path.join(report_dir, "data_report.json"), "w") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
