"""Offline, provenance-preserving UAS calibration toolkit."""

from .fit import CalibrationDiagnostics, CalibrationOutput, fit_parameters
from .manifest import (
    CalibrationStage,
    DatasetManifest,
    ExperimentManifest,
    validate_dataset_lineage,
    validate_hierarchy,
)
from .observations import (
    DatasetIdentity,
    Observation,
    SensorCalibration,
    SplitManifest,
    align_observations,
    estimate_clock_model,
    fit_identification_only,
    group_holdout,
    validate_split_leakage,
)
from .pipeline import calibrate_platform
from .replay import ReplaySpecification, replay_input_hashes, trusted_replay
from .report import build_uas_report, error_budget, write_uas_report
from .uncertainty import UncertaintySummary, correlated_samples, validate_uncertainty
from .validation import (
    GateResult,
    evaluate_crazyflie_numerical_release,
    hard_gates,
    standard_case_catalog,
    validate_numerical_release_artifact,
)

__all__ = [
    "CalibrationDiagnostics",
    "CalibrationOutput",
    "CalibrationStage",
    "DatasetManifest",
    "ExperimentManifest",
    "Observation",
    "DatasetIdentity",
    "SensorCalibration",
    "SplitManifest",
    "align_observations",
    "estimate_clock_model",
    "fit_identification_only",
    "validate_split_leakage",
    "fit_parameters",
    "group_holdout",
    "validate_hierarchy",
    "validate_dataset_lineage",
    "calibrate_platform",
    "error_budget",
    "build_uas_report",
    "write_uas_report",
    "ReplaySpecification",
    "replay_input_hashes",
    "trusted_replay",
    "UncertaintySummary",
    "correlated_samples",
    "validate_uncertainty",
    "GateResult",
    "hard_gates",
    "evaluate_crazyflie_numerical_release",
    "validate_numerical_release_artifact",
    "standard_case_catalog",
]
