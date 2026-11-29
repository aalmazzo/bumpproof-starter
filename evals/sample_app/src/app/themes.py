"""Custom themes: a customer uploads the template text for their storefront."""

from jinja2.sandbox import SandboxedEnvironment

sandbox = SandboxedEnvironment()


def render_theme(uploaded_source: str, shop: dict[str, str]) -> str:
    """Render a theme the customer uploaded, inside the sandbox."""
    template = sandbox.from_string(uploaded_source)
    return template.render(shop=shop)
