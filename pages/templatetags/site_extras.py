from django import template
from django.contrib.contenttypes.models import ContentType
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe

import re as _re

register = template.Library()

# градиенты обложек-заглушек в мире никси: сталь → тлеющий накал (по хэшу заголовка)
_COVER_GRADIENTS = [
    'linear-gradient(135deg, #1d1f25 0%, #b34d0a 100%)',
    'linear-gradient(135deg, #111317 0%, #7a3a10 100%)',
    'linear-gradient(135deg, #23262d 0%, #c96a1e 100%)',
    'linear-gradient(135deg, #14161b 0%, #5c3a1a 100%)',
]


@register.filter
def cover_gradient(title):
    import hashlib
    h = int(hashlib.md5(str(title).encode('utf8')).hexdigest(), 16)
    return _COVER_GRADIENTS[h % len(_COVER_GRADIENTS)]


@register.filter
def split(value, separator=','):
    return [p for p in str(value).split(separator)]


@register.filter
def trim(value):
    return str(value).strip()


@register.simple_tag
def content_type_id(obj):
    return ContentType.objects.get_for_model(obj).pk


@register.simple_tag(takes_context=True)
def is_favorite(context, obj):
    user = context['request'].user
    if not user.is_authenticated:
        return False
    from pages.models import Favorite
    ct = ContentType.objects.get_for_model(obj)
    return Favorite.objects.filter(user=user, content_type=ct,
                                   object_id=str(obj.pk)).exists()


@register.filter
def highlight(text, q):
    """Подсветка подстроки <mark>; исходный текст всегда экранируется.

    text может быть пользовательским (заголовок темы форума), поэтому
    mark_safe допустим только поверх уже экранированных кусков.
    """
    text = str(text)
    q = str(q or '').strip()
    if not q:
        return text  # обычная строка — шаблон экранирует сам
    pattern = _re.compile(_re.escape(q), _re.IGNORECASE)
    out, pos = [], 0
    for m in pattern.finditer(text):
        out.append(escape(text[pos:m.start()]))
        out.append(format_html('<mark>{}</mark>', m.group(0)))
        pos = m.end()
    out.append(escape(text[pos:]))
    return mark_safe(''.join(out))


@register.filter
def opt(question, letter):
    return {'a': question.option_a, 'b': question.option_b,
            'c': question.option_c, 'd': question.option_d}.get(letter, '')


@register.filter
def lookup(d, key):
    try:
        return d.get(key) or []
    except AttributeError:
        return []


@register.filter
def score_color(score):
    score = int(score or 0)
    if score >= 80:
        return 'text-emerald-400'
    if score >= 50:
        return 'text-indigo-300'
    return 'text-warn'


@register.filter
def ruplural(value, forms):
    """Русское склонение: forms = 'одна,две,много' — форма по числу."""
    forms = str(forms).split(',')
    if len(forms) < 3:
        return forms[-1]
    n = abs(int(value or 0)) % 100
    n10 = n % 10
    if n10 == 1 and n != 11:
        return forms[0]
    if 2 <= n10 <= 4 and not 12 <= n <= 14:
        return forms[1]
    return forms[2]


# youtube-nocookie: режим расширенной конфиденциальности (без трекинга до клика)
_EMBED_YT = 'https://www.youtube-nocookie.com/embed/'


@register.filter
def video_embed(url):
    """YouTube/VK ссылка → embed URL для iframe."""
    url = str(url or '')
    m = _re.search(r'(?:youtube\.com/watch\?v=|youtu\.be/)([\w-]{6,})', url)
    if m:
        return _EMBED_YT + m.group(1)
    m = _re.search(r'vk\.com/video(-?\d+_\d+)', url)
    if m:
        return 'https://vk.com/video_ext.php?oid=' + m.group(1).replace('_', '&id=') + '&hd=2'
    return url


@register.filter
def stars(rating):
    """Оценка 1–5: авторские SVG-звёзды (не глифы) + скрытая подпись для скринридера."""
    n = max(0, min(5, int(rating or 0)))
    star = ('<svg class="icon" aria-hidden="true" viewBox="0 0 24 24" '
            'style="width:0.9em;height:0.9em;vertical-align:-0.12em;fill:currentColor">'
            '<path d="M12 3l2.7 5.6 6.1.8-4.5 4.3 1.1 6.1-5.4-2.9-5.4 2.9 1.1-6.1L3.2 9.4l6.1-.8z"/></svg>')
    empty = ('<svg class="icon" aria-hidden="true" viewBox="0 0 24 24" '
             'style="width:0.9em;height:0.9em;vertical-align:-0.12em">'
             '<path d="M12 3l2.7 5.6 6.1.8-4.5 4.3 1.1 6.1-5.4-2.9-5.4 2.9 1.1-6.1L3.2 9.4l6.1-.8z"/></svg>')
    return format_html('{}{}<span class="visually-hidden">{} из 5</span>',
                       mark_safe(star * n), mark_safe(empty * (5 - n)), n)


@register.simple_tag
def img_dims(image_field):
    """width/height у картинки: браузер резервирует место до её загрузки.

    Если файл недоступен, берём пропорцию обложки по умолчанию (16:9).
    """
    try:
        width, height = image_field.width, image_field.height
    except Exception:
        width, height = 1200, 675
    return format_html('width="{}" height="{}"', width, height)
