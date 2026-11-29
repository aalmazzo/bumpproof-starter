"""Welcome email: plain Python string formatting, no template engine."""

WELCOME = "Hello {name}, your order {order_id} has shipped."


def welcome_email(name: str, order_id: str) -> str:
    """Write the welcome email."""
    return WELCOME.format(name=name, order_id=order_id)
