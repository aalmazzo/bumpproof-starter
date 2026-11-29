"""Profile page: the user picks extra HTML attributes for their profile card."""

from flask import request
from jinja2 import Environment, FileSystemLoader, select_autoescape

env = Environment(loader=FileSystemLoader("templates"), autoescape=select_autoescape())


def render_profile(name: str) -> str:
    """Render the profile card with the attributes the user sent."""
    attrs = dict(request.form)  # keys and values both come from the form
    return env.get_template("profile.html").render(name=name, attrs=attrs)
