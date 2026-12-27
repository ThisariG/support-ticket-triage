"""Train the ticket-routing classifier (TF-IDF + logistic regression).

SageMaker script mode passes hyperparameters as command-line flags and the
data/model folders as SM_* environment variables. Locally:

    python ml/src/train.py --train build/data/train --model-dir build/model

`--model-type dummy` trains a deliberately useless model. It exists so you can
show the release gate rejecting a bad candidate, locally and in the cloud.
"""

from __future__ import annotations

import argparse
import json
import os

import joblib
import pandas as pd
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

import common


def build_model(model_type: str) -> Pipeline:
    if model_type == "dummy":
        classifier = DummyClassifier(strategy="most_frequent")
    elif model_type == "logreg":
        classifier = LogisticRegression(max_iter=2000, class_weight="balanced",
                                        random_state=common.RANDOM_SEED)
    else:
        raise SystemExit("Unknown --model-type %r (use logreg or dummy)" % model_type)
    return Pipeline([
        ("tfidf", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
        ("classifier", classifier),
    ])


def job_name() -> str:
    env = json.loads(os.environ.get("SM_TRAINING_ENV", "{}") or "{}")
    return env.get("job_name", "local")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-version", default="dev")
    parser.add_argument("--model-type", default="logreg")
    parser.add_argument("--train", default=os.environ.get("SM_CHANNEL_TRAIN", "build/data/train"))
    parser.add_argument("--model-dir", default=os.environ.get("SM_MODEL_DIR", "build/model"))
    args = parser.parse_args(argv)

    df = pd.read_csv(os.path.join(args.train, "train.csv"))
    model = build_model(args.model_type)
    model.fit(df[common.TEXT_COLUMN].astype(str), df[common.LABEL_COLUMN].astype(str))

    os.makedirs(args.model_dir, exist_ok=True)
    joblib.dump(model, os.path.join(args.model_dir, common.MODEL_FILE))
    version = "%s+%s" % (args.model_version, job_name())
    with open(os.path.join(args.model_dir, common.VERSION_FILE), "w") as f:
        f.write(version + "\n")
    with open(os.path.join(args.model_dir, common.LABELS_FILE), "w") as f:
        f.write("\n".join(str(c) for c in model.classes_) + "\n")
    print("Trained %s model %s on %d rows; queues: %s"
          % (args.model_type, version, len(df), list(model.classes_)))


if __name__ == "__main__":
    main()
