"""Theme files: store an uploaded theme under the name the customer chose, then load it by that name."""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

THEMES = Path("uploads/themes")
loader_env = Environment(loader=FileSystemLoader(THEMES), autoescape=True)


def save_and_render(filename: str, body: str) -> str:
    """Save the uploaded theme file and render it."""
    (THEMES / filename).write_text(body, encoding="utf-8")
    return loader_env.get_template(filename).render()
