"""将题面 Markdown 转为 HTML（供 Jinja 过滤器使用）。"""
from __future__ import annotations

import markdown as md_lib
from markupsafe import Markup

_extensions = ["fenced_code", "tables", "sane_lists", "nl2br"]
_renderer = md_lib.Markdown(extensions=_extensions, output_format="html5")


def render_markdown(text: str | None) -> Markup:
    if not text:
        return Markup("")
    _renderer.reset()
    return Markup(_renderer.convert(text))
