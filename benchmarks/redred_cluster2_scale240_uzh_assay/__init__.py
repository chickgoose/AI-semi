"""Memory-bounded UZH loss assay for the scale240 reference architecture."""

from .assay import (
    ABLATION_RESULT_SCHEMA,
    AssayConfig,
    AssayError,
    D2_BATCH_OV4,
    D2_NO_SHARED_ABLATION,
    EventDrivenAssay,
    LeafArchitecture,
    build_matrix_manifest,
    canonical_ablation_result_json,
    canonical_result_json,
    run_ablation_comparison,
    run_assay,
    validate_ablation_result,
    validate_result,
)

__all__ = (
    "ABLATION_RESULT_SCHEMA",
    "AssayConfig",
    "AssayError",
    "D2_BATCH_OV4",
    "D2_NO_SHARED_ABLATION",
    "EventDrivenAssay",
    "LeafArchitecture",
    "build_matrix_manifest",
    "canonical_ablation_result_json",
    "canonical_result_json",
    "run_ablation_comparison",
    "run_assay",
    "validate_ablation_result",
    "validate_result",
)
