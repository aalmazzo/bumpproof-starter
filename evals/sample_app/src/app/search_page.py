"""Search page: renders the results with a template from the repository."""

from jinja2 import Environment, FileSystemLoader, select_autoescape

env = Environment(loader=FileSystemLoader("templates"), autoescape=select_autoescape())


def render_search(query: str, results: list[str]) -> str:
    """Render the search results page."""
    return env.get_template("search.html").render(query=query, results=results)
