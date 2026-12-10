"""Where the app is running: deployed on AWS Lambda, or locally."""

import os


def deployed() -> bool:
    """Whether the app runs on Lambda, which always sets AWS_LAMBDA_FUNCTION_NAME."""
    return bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME"))


def app_origins() -> set[str]:
    """The origins handler actions may come from locally, from APP_ORIGINS
    (comma-separated). Unset allows none."""
    listed = os.getenv("APP_ORIGINS", "").split(",")
    return {origin.strip().rstrip("/") for origin in listed if origin.strip()}
