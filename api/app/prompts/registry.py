from __future__ import annotations

from pathlib import Path
from jinja2 import Environment, FileSystemLoader, StrictUndefined


class PromptRegistry:
    def __init__(self, template_dir: Path | None = None) -> None:
        root = template_dir or Path(__file__).parent / "templates"
        self.env = Environment(loader=FileSystemLoader(str(root)), autoescape=False, strictundefined=StrictUndefined)

    def render(self, name: str, **context: object) -> str:
        return self.env.get_template(name).render(**context)
