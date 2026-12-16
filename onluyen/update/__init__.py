"""Safe staged self-update, SHA-256 manifest verification, rollout gating, and rollback."""

from .checker import UpdateManager
from .installer import stage_and_apply_bundle
from .manifest import UpdateManifest, parse_version_tuple, should_participate_in_rollout, validate_manifest
from .rollback import get_bad_versions, mark_bad_version, rollback_to_previous

__all__ = [
    "UpdateManager",
    "UpdateManifest",
    "get_bad_versions",
    "mark_bad_version",
    "parse_version_tuple",
    "rollback_to_previous",
    "should_participate_in_rollout",
    "stage_and_apply_bundle",
    "validate_manifest",
]
