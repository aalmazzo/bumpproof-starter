"""Page 03 of the sample web app: renders one HTML view with jinja2."""

from jinja2 import Environment, FileSystemLoader, select_autoescape

env = Environment(loader=FileSystemLoader("templates/page_03"), autoescape=select_autoescape())


def render_page_03(title: str, items: list[str]) -> str:
    template = env.get_template("page_03.html")
    return template.render(title=title, items=items)
