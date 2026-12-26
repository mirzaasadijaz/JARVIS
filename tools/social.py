"""@tool post_to_instagram, post_to_facebook_page: Meta Graph API.

Plain REST calls to Meta's documented endpoints. Not tested against a real page or
account. The API version is META_GRAPH_VERSION in .env; Meta retires each version
about two years after release (v21.0, the earlier default, ends on 21 January 2027).
"""

import requests
from langchain_core.tools import tool

from config import settings

BASE_URL = f"https://graph.facebook.com/{settings.meta_graph_version}"


@tool
def post_to_instagram(caption: str, image_url: str) -> str:
    """Post an image to Instagram.

    Args:
        caption: The post caption
        image_url: A publicly reachable URL to the image (Instagram's
            API fetches it directly — it can't be a local file path)
    """
    if not image_url.startswith("https://"):
        return "Error: image_url must be a public https:// address."
    settings.require("meta_page_access_token", "instagram_business_account_id")
    token = settings.meta_page_access_token
    ig_id = settings.instagram_business_account_id

    # Step 1: create a media container
    container = requests.post(
        f"{BASE_URL}/{ig_id}/media",
        data={"image_url": image_url, "caption": caption, "access_token": token},
        timeout=30,
    )
    container.raise_for_status()
    creation_id = container.json()["id"]

    # Step 2: publish it
    publish = requests.post(
        f"{BASE_URL}/{ig_id}/media_publish",
        data={"creation_id": creation_id, "access_token": token},
        timeout=30,
    )
    publish.raise_for_status()
    return f"Posted to Instagram: {publish.json().get('id', 'ok')}"


@tool
def post_to_facebook_page(message: str) -> str:
    """Post a text update to the linked Facebook Page.

    Args:
        message: The post text
    """
    settings.require("meta_page_access_token")
    token = settings.meta_page_access_token

    response = requests.post(
        f"{BASE_URL}/me/feed",
        data={"message": message, "access_token": token},
        timeout=30,
    )
    response.raise_for_status()
    return f"Posted to Facebook Page: {response.json().get('id', 'ok')}"
