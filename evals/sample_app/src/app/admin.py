"""Admin page: shows one field of an order, chosen from a fixed list."""

FIELDS = ("status", "total", "created")


def order_field(order: object, field: str) -> str:
    """Return one allowed field of an order."""
    if field not in FIELDS:
        raise ValueError(field)
    return str(getattr(order, field))
