"""Page 10 of the sample web app: renders one HTML view with jinja2."""

from jinja2 import Environment, FileSystemLoader, select_autoescape

env = Environment(loader=FileSystemLoader("templates/page_10"), autoescape=select_autoescape())


def render_page_10(title: str, items: list[str]) -> str:
    template = env.get_template("page_10.html")
    return template.render(title=title, items=items)
