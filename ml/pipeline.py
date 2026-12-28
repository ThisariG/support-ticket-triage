"""SageMaker Pipeline: split -> train -> evaluate -> release gate -> register.

Written for the SageMaker Python SDK v2 (pin `sagemaker==2.*`; v3 moved these
imports). A candidate that passes the gate is registered as
PendingManualApproval; a candidate that fails stops at a FailStep and nothing
is registered.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import boto3
from sagemaker.inputs import TrainingInput
from sagemaker.model_metrics import MetricsSource, ModelMetrics
from sagemaker.processing import FrameworkProcessor, ProcessingInput, ProcessingOutput
from sagemaker.sklearn.estimator import SKLearn
from sagemaker.sklearn.model import SKLearnModel
from sagemaker.workflow.condition_step import ConditionStep
from sagemaker.workflow.conditions import ConditionGreaterThanOrEqualTo
from sagemaker.workflow.execution_variables import ExecutionVariables
from sagemaker.workflow.fail_step import FailStep
from sagemaker.workflow.functions import Join, JsonGet
from sagemaker.workflow.model_step import ModelStep
from sagemaker.workflow.parameters import ParameterFloat, ParameterString
from sagemaker.workflow.pipeline import Pipeline
from sagemaker.workflow.pipeline_context import PipelineSession
from sagemaker.workflow.properties import PropertyFile
from sagemaker.workflow.steps import ProcessingStep, TrainingStep

SRC = Path(__file__).resolve().parent / "src"
sys.path.insert(0, str(SRC))
import common  # noqa: E402  (shared metric names and default thresholds)

SKLEARN_VERSION = "1.2-1"      # built-in container; ml/src must stay Python 3.8 compatible

# New accounts can start with a quota of 0 for some instance types (Service Quotas ->
# Amazon SageMaker -> "... for processing job usage" / "... for training job usage").
PROCESSING_INSTANCE_TYPE = "ml.t3.large"   # account quota for processing jobs: 4
TRAINING_INSTANCE_TYPE = "ml.m5.xlarge"    # free-trial type; needs "training job usage" quota

# How the TrainModel step runs:
#   "processing" - train.py runs as a processing job and packs model.tar.gz itself.
#                  Works with processing quota only (the account's training quota is 0).
#   "training"   - a standard SageMaker training job. Switch to this once the
#                  "ml.m5.xlarge for training job usage" quota is approved.
# Can be overridden for one run with the TRAIN_WITH environment variable.
TRAIN_WITH = os.environ.get("TRAIN_WITH", "processing")


def get_pipeline(*, region: str, role_arn: str, bucket: str, model_package_group: str,
                 pipeline_name: str = "ticket-triage-pipeline", train_with: str = TRAIN_WITH) -> Pipeline:
    if train_with not in ("processing", "training"):
        raise ValueError("train_with must be 'processing' or 'training', not %r" % train_with)
    session = PipelineSession(boto_session=boto3.Session(region_name=region), default_bucket=bucket)

    input_data = ParameterString("InputDataUrl", default_value="s3://%s/data/raw/" % bucket)
    model_version = ParameterString("ModelVersion", default_value="dev")
    model_type = ParameterString("ModelType", default_value="logreg")  # "dummy" = forced failure demo
    min_macro_f1 = ParameterFloat("MinMacroF1", default_value=common.MIN_MACRO_F1)
    min_class_recall = ParameterFloat("MinClassRecall", default_value=common.MIN_CLASS_RECALL)

    def processor(job: str) -> FrameworkProcessor:
        return FrameworkProcessor(
            estimator_cls=SKLearn, framework_version=SKLEARN_VERSION, py_version="py3",
            role=role_arn, instance_type=PROCESSING_INSTANCE_TYPE, instance_count=1,
            base_job_name="ticket-triage-" + job, sagemaker_session=session,
        )

    # 1. Clean and split the raw export
    split_args = processor("split").run(
        code="split.py", source_dir=str(SRC),
        inputs=[ProcessingInput(source=input_data, destination="/opt/ml/processing/input")],
        outputs=[
            ProcessingOutput(output_name="train", source="/opt/ml/processing/train"),
            ProcessingOutput(output_name="test", source="/opt/ml/processing/test"),
            ProcessingOutput(output_name="report", source="/opt/ml/processing/report"),
        ],
    )
    step_split = ProcessingStep(name="SplitData", step_args=split_args)
    outputs = step_split.properties.ProcessingOutputConfig.Outputs

    # 2. Train (same train.py either way; see TRAIN_WITH above)
    if train_with == "training":
        estimator = SKLearn(
            entry_point="train.py", source_dir=str(SRC), framework_version=SKLEARN_VERSION,
            py_version="py3", role=role_arn, instance_type=TRAINING_INSTANCE_TYPE, instance_count=1,
            hyperparameters={"model-version": model_version, "model-type": model_type},
            base_job_name="ticket-triage-train", sagemaker_session=session,
        )
        step_train = TrainingStep(
            name="TrainModel",
            step_args=estimator.fit(inputs={
                "train": TrainingInput(s3_data=outputs["train"].S3Output.S3Uri, content_type="text/csv"),
            }),
        )
        model_data = step_train.properties.ModelArtifacts.S3ModelArtifacts      # .../model.tar.gz
        model_input = model_data
    else:
        train_args = processor("train").run(
            code="train.py", source_dir=str(SRC),
            inputs=[ProcessingInput(source=outputs["train"].S3Output.S3Uri, destination="/opt/ml/processing/train")],
            outputs=[ProcessingOutput(output_name="model", source="/opt/ml/processing/model")],
            arguments=["--train", "/opt/ml/processing/train",
                       "--model-dir", "/opt/ml/processing/model_files",
                       "--package-dir", "/opt/ml/processing/model",
                       "--model-version", model_version, "--model-type", model_type],
        )
        step_train = ProcessingStep(name="TrainModel", step_args=train_args)
        model_prefix = step_train.properties.ProcessingOutputConfig.Outputs["model"].S3Output.S3Uri
        model_data = Join(on="/", values=[model_prefix, "model.tar.gz"])
        model_input = model_prefix                                               # folder holding model.tar.gz

    # 3. Evaluate on the held-out split
    eval_prefix = Join(on="/", values=["s3:/", bucket, "evaluation", ExecutionVariables.PIPELINE_EXECUTION_ID])
    evaluation_report = PropertyFile(name="EvaluationReport", output_name="evaluation", path="evaluation.json")
    eval_args = processor("eval").run(
        code="evaluate.py", source_dir=str(SRC),
        inputs=[
            ProcessingInput(source=model_input, destination="/opt/ml/processing/model"),
            ProcessingInput(source=outputs["test"].S3Output.S3Uri, destination="/opt/ml/processing/test"),
        ],
        outputs=[ProcessingOutput(output_name="evaluation", source="/opt/ml/processing/evaluation",
                                  destination=eval_prefix)],
    )
    step_eval = ProcessingStep(name="EvaluateModel", step_args=eval_args,
                               property_files=[evaluation_report])

    def metric(name):
        return JsonGet(step_name=step_eval.name, property_file=evaluation_report,
                       json_path="metrics.%s.value" % name)

    # 4a. Passing candidates are registered and wait for a human to approve them
    model = SKLearnModel(
        model_data=model_data, entry_point="inference.py", source_dir=str(SRC),
        framework_version=SKLEARN_VERSION, py_version="py3", role=role_arn,
        sagemaker_session=session,
    )
    register_args = model.register(
        content_types=["application/json"], response_types=["application/json"],
        inference_instances=["ml.m5.large"], transform_instances=["ml.m5.large"],
        model_package_group_name=model_package_group,
        approval_status="PendingManualApproval",
        model_metrics=ModelMetrics(model_statistics=MetricsSource(
            s3_uri=Join(on="/", values=[eval_prefix, "evaluation.json"]),
            content_type="application/json",
        )),
        description="Ticket routing classifier (TF-IDF + logistic regression)",
    )
    step_register = ModelStep(name="RegisterCandidate", step_args=register_args)

    # 4b. Failing candidates stop here; nothing reaches the registry
    step_fail = FailStep(
        name="RejectCandidate",
        error_message=Join(on=" ", values=[
            "Release gate failed: macro F1", metric(common.METRIC_MACRO_F1),
            "(min", min_macro_f1, "), lowest queue recall", metric(common.METRIC_MIN_CLASS_RECALL),
            "(min", min_class_recall, ")",
        ]),
    )

    step_gate = ConditionStep(
        name="ReleaseGate",
        conditions=[
            ConditionGreaterThanOrEqualTo(left=metric(common.METRIC_MACRO_F1), right=min_macro_f1),
            ConditionGreaterThanOrEqualTo(left=metric(common.METRIC_MIN_CLASS_RECALL), right=min_class_recall),
        ],
        if_steps=[step_register],
        else_steps=[step_fail],
    )

    return Pipeline(
        name=pipeline_name,
        parameters=[input_data, model_version, model_type, min_macro_f1, min_class_recall],
        steps=[step_split, step_train, step_eval, step_gate],
        sagemaker_session=session,
    )