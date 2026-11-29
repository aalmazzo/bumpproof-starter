"""Page 02 of the sample web app: renders one HTML view with jinja2."""

from jinja2 import Environment, FileSystemLoader, select_autoescape

env = Environment(loader=FileSystemLoader("templates/page_02"), autoescape=select_autoescape())


def render_page_02(title: str, items: list[str]) -> str:
    template = env.get_template("page_02.html")
    return template.render(title=title, items=items)
