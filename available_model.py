"""Lists the Gemini models your GOOGLE_API_KEY can use for text generation.

    python available_model.py
"""

import sys

import requests

from config import settings

URL = "https://generativelanguage.googleapis.com/v1beta/models"


def main() -> int:
    if not settings.google_api_key:
        print("GOOGLE_API_KEY is not set in .env.")
        return 1
    try:
        # The key goes in a header, because URLs end up in logs and error messages.
        response = requests.get(URL, headers={"x-goog-api-key": settings.google_api_key}, params={"pageSize": 1000}, timeout=20)
    except requests.RequestException as exc:
        print(f"Could not reach Google: {type(exc).__name__}")
        return 1
    if not response.ok:
        print(f"Google answered with HTTP {response.status_code}.")
        return 1
    for model in response.json().get("models", []):
        if "generateContent" in model.get("supportedGenerationMethods", []):
            print(model["name"].removeprefix("models/"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
