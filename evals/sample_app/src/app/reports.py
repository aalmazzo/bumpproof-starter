"""Monthly report: a fixed template string written by the team."""

from jinja2 import Template

REPORT = Template("Orders in {{ month }}: {{ count }}")


def monthly_report(month: str, count: int) -> str:
    """Render the monthly report."""
    return REPORT.render(month=month, count=count)
