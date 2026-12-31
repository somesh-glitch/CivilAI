"""Canonical domain enums shared across API, DB, and frontend contracts."""

from enum import StrEnum


class UserRole(StrEnum):
    OWNER = "OWNER"
    ENGINEER = "ENGINEER"
    COORDINATOR = "COORDINATOR"
    ESTIMATOR = "ESTIMATOR"
    VIEWER = "VIEWER"


class RevisionStatus(StrEnum):
    DRAFT = "DRAFT"
    IN_REVIEW = "IN_REVIEW"
    APPROVED = "APPROVED"
    SUPERSEDED = "SUPERSEDED"
    REJECTED = "REJECTED"


class ValidationStatus(StrEnum):
    NOT_RUN = "NOT_RUN"
    DRAFT_COMPUTED = "DRAFT_COMPUTED"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    ENGINEER_REVIEW_REQUIRED = "ENGINEER_REVIEW_REQUIRED"
    APPROVED_BY_ENGINEER = "APPROVED_BY_ENGINEER"
    REJECTED_BY_ENGINEER = "REJECTED_BY_ENGINEER"
    STALE_SUPERSEDED = "STALE_SUPERSEDED"


class DataOrigin(StrEnum):
    USER_UPLOAD = "USER_UPLOAD"
    USER_MANUAL_INPUT = "USER_MANUAL_INPUT"
    PARAMETRIC_GENERATOR_UNVERIFIED = "PARAMETRIC_GENERATOR_UNVERIFIED"
    SYNTHETIC_DEMO = "SYNTHETIC_DEMO"
    EXTERNAL_INTEGRATION = "EXTERNAL_INTEGRATION"


class ModuleName(StrEnum):
    PROJECTS = "projects"
    BIM = "bim"
    GIS = "gis"
    STRUCTURAL = "structural"
    PHOTOGRAMMETRY = "photogrammetry"
    QTO_COST = "qto_cost"
    SCHEDULE_4D = "schedule_4d"
    AI_ASSISTANT = "ai_assistant"
    COORDINATION = "coordination"
    VALIDATION = "validation"
    REPORTING = "reporting"


class ElementChangeType(StrEnum):
    ADDED = "ADDED"
    MODIFIED = "MODIFIED"
    REMOVED = "REMOVED"
    UNCHANGED = "UNCHANGED"


class QtoSource(StrEnum):
    IFC_QTO_PSET = "IFC_QTO_PSET"
    GEOMETRY_DERIVED = "GEOMETRY_DERIVED"
    MANUAL_OVERRIDE = "MANUAL_OVERRIDE"


class IssueStatus(StrEnum):
    OPEN = "OPEN"
    IN_REVIEW = "IN_REVIEW"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


class IssueSeverity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"
