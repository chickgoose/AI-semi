"""Memory-bounded UZH loss assay for the scale240 reference architecture."""

from .assay import (
    AssayConfig,
    AssayError,
    EventDrivenAssay,
    build_matrix_manifest,
    canonical_result_json,
    run_assay,
    validate_result,
)

__all__ = (
    "AssayConfig",
    "AssayError",
    "EventDrivenAssay",
    "build_matrix_manifest",
    "canonical_result_json",
    "run_assay",
    "validate_result",
)
