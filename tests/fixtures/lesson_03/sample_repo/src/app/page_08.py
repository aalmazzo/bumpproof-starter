"""Page 08 of the sample web app: renders one HTML view with jinja2."""

from jinja2 import Environment, FileSystemLoader, select_autoescape

env = Environment(loader=FileSystemLoader("templates/page_08"), autoescape=select_autoescape())


def render_page_08(title: str, items: list[str]) -> str:
    template = env.get_template("page_08.html")
    return template.render(title=title, items=items)
