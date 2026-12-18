"""Чтение и запись обсуждения под шагом: посты, ответы, «полезно», инбокс."""
from django.db.models import Count, Prefetch, Q
from django.utils import timezone

from courses.models import Step
from .models import HiddenAuthor, Notification, Post, Reply, UsefulVote


def display_name(user) -> str:
    full = (user.get_full_name() or '').strip()
    return full or user.get_username()


def author_payload(user) -> dict:
    return {'id': user.pk, 'name': display_name(user)}


def hidden_author_ids(user) -> set[int]:
    """Кого скрыл этот пользователь: их посты и ответы ему не показываем."""
    if not getattr(user, 'is_authenticated', False):
        return set()
    return set(HiddenAuthor.objects.filter(user=user).values_list('author_id', flat=True))


def _vote_stats(votes, user) -> tuple[int, bool]:
    voters = list(votes)
    by_me = bool(getattr(user, 'is_authenticated', False) and any(vote.user_id == user.pk for vote in voters))
    return len(voters), by_me


def _reply_dict(reply: Reply, user) -> dict:
    count, by_me = _vote_stats(reply.votes.all(), user)
    return {
        'id': reply.pk,
        'post_id': reply.post_id,
        'text': reply.text,
        'author': author_payload(reply.author),
        'created_at': reply.created_at,
        'edited_at': reply.edited_at,
        'useful_count': count,
        'useful_by_me': by_me,
        'can_edit': getattr(user, 'is_authenticated', False) and user.pk == reply.author_id,
    }


def _post_dict(post: Post, user, replies: list[dict]) -> dict:
    count, by_me = _vote_stats(post.votes.all(), user)
    return {
        'id': post.pk,
        'text': post.text,
        'author': author_payload(post.author),
        'pinned': post.pinned,
        'created_at': post.created_at,
        'edited_at': post.edited_at,
        'replies_count': len(replies),
        'useful_count': count,
        'useful_by_me': by_me,
        'can_edit': getattr(user, 'is_authenticated', False) and user.pk == post.author_id,
        'replies': replies,
    }


def step_discussion(step: Step, user, sort: str = 'new') -> dict:
    """Посты шага с ветками ответов. Закреплённые сверху; скрытые авторы исключены."""
    hidden = hidden_author_ids(user)
    replies_qs = (
        Reply.objects.exclude(author_id__in=hidden)
        .select_related('author')
        .prefetch_related('votes')
        .order_by('created_at', 'id')
    )
    posts = (
        Post.objects.filter(step=step)
        .exclude(author_id__in=hidden)
        .select_related('author')
        .prefetch_related('votes', Prefetch('replies', queryset=replies_qs))
        .annotate(
            replies_count=Count('replies', filter=~Q(replies__author_id__in=hidden), distinct=True),
            useful_count=Count('votes', distinct=True),
        )
    )
    if sort == 'useful':
        ordered = posts.order_by('-pinned', '-useful_count', '-created_at', '-id')
    elif sort == 'old':
        ordered = posts.order_by('-pinned', 'created_at', 'id')
    else:
        ordered = posts.order_by('-pinned', '-created_at', '-id')
    items = []
    for post in ordered:
        replies = [_reply_dict(reply, user) for reply in post.replies.all()]
        items.append(_post_dict(post, user, replies))
    return {'items': items, 'sort': sort}


def notify_reply(post: Post, reply: Reply) -> Notification | None:
    """Ответ на чужой пост — уведомление автору поста; ответ на свой пост не уведомляет."""
    if post.author_id == reply.author_id:
        return None
    return Notification.objects.create(
        user_id=post.author_id, actor_id=reply.author_id,
        kind=Notification.Kind.REPLY, post=post, reply=reply,
    )


def _step_index(step: Step) -> int:
    ids = list(
        Step.objects.filter(lesson_id=step.lesson_id).order_by('order', 'id').values_list('pk', flat=True)
    )
    return ids.index(step.pk) if step.pk in ids else 0


def inbox(user) -> dict:
    """Инбокс: уведомления пользователя (свежие сверху) и число непрочитанных."""
    notifications = list(
        Notification.objects.filter(user=user)
        .select_related('actor', 'reply', 'post__step__lesson__module__course')
        .order_by('-created_at', '-id')[:50]
    )
    items = []
    indexes = {}
    for item in notifications:
        step = item.post.step
        if step.pk not in indexes:
            indexes[step.pk] = _step_index(step)
        items.append({
            'id': item.pk,
            'read': item.read_at is not None,
            'created_at': item.created_at,
            'actor': author_payload(item.actor),
            'post_id': item.post_id,
            'reply_text': item.reply.text,
            'step_id': step.pk,
            'lesson_id': step.lesson_id,
            'course': step.lesson.module.course,
            'step_index': indexes[step.pk],
        })
    return {
        'items': items,
        'unread_count': Notification.objects.filter(user=user, read_at__isnull=True).count(),
    }


def toggle_useful(user, *, post: Post | None = None, reply: Reply | None = None) -> bool:
    """Поставить или снять отметку «Полезно»; возвращает True, если отметка теперь стоит."""
    if post is not None:
        vote, created = UsefulVote.objects.get_or_create(user=user, post=post)
        if not created:
            vote.delete()
        return created
    vote, created = UsefulVote.objects.get_or_create(user=user, reply=reply)
    if not created:
        vote.delete()
    return created


def step_of_post(post_id: int) -> Step | None:
    post = Post.objects.select_related('step__lesson__module__course').filter(pk=post_id).first()
    return post.step if post else None


def mark_edited(obj):
    obj.edited_at = timezone.now()
