from django.db import models
from django.utils.safestring import mark_safe
from markdown_it import MarkdownIt

MARKDOWN_RENDERER = MarkdownIt("commonmark", {"html": True, "linkify": False})


class MarkdownField(models.TextField):
    def render(self, value):
        # Post bodies are edited by trusted staff and may include inline HTML.
        return mark_safe(MARKDOWN_RENDERER.render(value or ""))  # noqa: S308
