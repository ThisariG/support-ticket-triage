"""Deployment refuses anything that is not an approved, completed version of our model group."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "deploy", Path(__file__).resolve().parents[1] / "scripts" / "deploy.py")
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)

GROUP = "ticket-triage-models"


def package(status="Approved", state="Completed", group=GROUP):
    return {"ModelPackageArn": "arn:aws:sagemaker:us-east-1:111122223333:model-package/%s/3" % group,
            "ModelPackageGroupName": group, "ModelApprovalStatus": status, "ModelPackageStatus": state}


def test_approved_package_is_deployable():
    deploy.check_deployable(package(), GROUP)


@pytest.mark.parametrize("kwargs", [
    {"status": "PendingManualApproval"}, {"status": "Rejected"}, {"state": "InProgress"}, {"group": "other-group"},
])
def test_other_packages_are_blocked(kwargs):
    with pytest.raises(deploy.DeployError):
        deploy.check_deployable(package(**kwargs), GROUP)


def test_resource_names_fit_sagemaker_limit():
    name = deploy.resource_name("a" * 70, 12)
    assert len(name) <= 63


def test_group_can_be_given_as_name_or_arn():
    arn = "arn:aws:sagemaker:ap-south-1:111122223333:model-package-group/ticket-triage-models"
    assert deploy.group_name(arn) == GROUP
    assert deploy.group_name(GROUP) == GROUP
    deploy.check_deployable(package(), deploy.group_name(arn))