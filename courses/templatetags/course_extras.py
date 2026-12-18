"""Шаблонные фильтры обучения: безопасный Markdown."""
import markdown as md
from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def markdown(text):
    """Markdown → HTML. Исходный HTML экранируется (без сырых тегов и скриптов)."""
    source = escape(str(text or ''))
    return mark_safe(md.markdown(source, extensions=['fenced_code', 'sane_lists', 'tables']))
