"""Common CLI and manifest contract."""
CODES = {"SUCCESS": 0, "PARTIAL": 2, "SOURCE_FAILED": 3, "VALIDATION_FAILED": 4, "SCHEMA_CHANGED": 5}


def outcome(problems):
    return max((p["status"] for p in problems), default="SUCCESS", key=CODES.get)
