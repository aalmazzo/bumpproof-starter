"""Calls the shipping provider's API."""

import requests

TIMEOUT = 10


def track(order_id: str) -> dict[str, str]:
    """Fetch an order's tracking status."""
    response = requests.get(f"https://shipping.example.com/track/{order_id}", timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()
