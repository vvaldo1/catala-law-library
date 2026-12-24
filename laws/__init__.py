"""Catala Law Library. Never imports PolicyEngine.

RULES_VERSION is MAJOR.MINOR.PATCH: MAJOR is the release; MINOR goes up when
any answer for a covered tax year could change; PATCH when none can.
COVERAGE lists the tax years each module answers; it must agree with each
module's own Catala year check.
"""

RULES_VERSION = "1.7.0"

COVERAGE = {
    "definitions": (2024, 2025, 2026),
    "eitc": (2025, 2026),
    "payroll": (2024, 2025, 2026),
}
