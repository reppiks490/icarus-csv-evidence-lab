"""CSV structure checks. A clean report is not proof of market provenance."""

from .audit import audit_file, audit_paths
from .pointintime import decision_frame

__all__ = ["audit_file", "audit_paths", "decision_frame"]
