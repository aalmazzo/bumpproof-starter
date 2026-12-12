"""A one-function app: render a greeting from a template string."""

from jinja2 import Template


def greet(name: str) -> str:
    """Render the greeting for name."""
    return Template("Hello, {{ name }}!").render(name=name)
