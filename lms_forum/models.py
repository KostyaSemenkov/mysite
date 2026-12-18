"""Обсуждение под шагом урока: посты, ответы, «полезно», жалобы, уведомления."""
from django.conf import settings
from django.db import models
from django.utils import timezone

from courses.models import Step


class Post(models.Model):
    """Комментарий к шагу (верхний уровень обсуждения)."""

    step = models.ForeignKey(Step, on_delete=models.CASCADE, related_name='forum_posts', verbose_name='шаг')
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='forum_posts', verbose_name='автор'
    )
    text = models.TextField('текст')
    pinned = models.BooleanField('закреплён', default=False)
    created_at = models.DateTimeField('создан', default=timezone.now)
    edited_at = models.DateTimeField('изменён', null=True, blank=True)

    class Meta:
        verbose_name = 'пост'
        verbose_name_plural = 'посты'
        ordering = ('-created_at', '-id')
        indexes = [models.Index(fields=('step', 'created_at'), name='lmsforum_post_step_created')]

    def __str__(self):
        return f'{self.author} · {self.text[:40]}'


class Reply(models.Model):
    """Ответ в ветке поста."""

    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='replies', verbose_name='пост')
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='forum_replies', verbose_name='автор'
    )
    text = models.TextField('текст')
    created_at = models.DateTimeField('создан', default=timezone.now)
    edited_at = models.DateTimeField('изменён', null=True, blank=True)

    class Meta:
        verbose_name = 'ответ'
        verbose_name_plural = 'ответы'
        ordering = ('created_at', 'id')
        indexes = [models.Index(fields=('post', 'created_at'), name='lmsforum_reply_post_created')]

    def __str__(self):
        return f'{self.author} · {self.text[:40]}'


def _one_target(post_field: str, reply_field: str, name: str):
    """Ровно одна цель у записи: либо пост, либо ответ."""
    return models.CheckConstraint(
        condition=(models.Q(**{f'{post_field}__isnull': False}) & models.Q(**{f'{reply_field}__isnull': True}))
        | (models.Q(**{f'{post_field}__isnull': True}) & models.Q(**{f'{reply_field}__isnull': False})),
        name=name,
    )


class UsefulVote(models.Model):
    """Отметка «Полезно»: один голос пользователя на пост или ответ."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='forum_votes', verbose_name='пользователь'
    )
    post = models.ForeignKey(
        Post, on_delete=models.CASCADE, null=True, blank=True, related_name='votes', verbose_name='пост'
    )
    reply = models.ForeignKey(
        Reply, on_delete=models.CASCADE, null=True, blank=True, related_name='votes', verbose_name='ответ'
    )
    created_at = models.DateTimeField('поставлена', default=timezone.now)

    class Meta:
        verbose_name = 'отметка «полезно»'
        verbose_name_plural = 'отметки «полезно»'
        constraints = [
            models.UniqueConstraint(
                fields=('post', 'user'), condition=models.Q(post__isnull=False),
                name='lms_forum_vote_unique_post_user',
            ),
            models.UniqueConstraint(
                fields=('reply', 'user'), condition=models.Q(reply__isnull=False),
                name='lms_forum_vote_unique_reply_user',
            ),
            _one_target('post', 'reply', 'lms_forum_vote_one_target'),
        ]

    def __str__(self):
        return f'{self.user} → {self.post_id or f"reply {self.reply_id}"}'


class Report(models.Model):
    """Жалоба-тикет для модерации: одна на пользователя и сообщение."""

    class Status(models.TextChoices):
        OPEN = 'open', 'открыта'
        RESOLVED = 'resolved', 'разобрана'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='forum_reports', verbose_name='заявитель'
    )
    post = models.ForeignKey(
        Post, on_delete=models.CASCADE, null=True, blank=True, related_name='reports', verbose_name='пост'
    )
    reply = models.ForeignKey(
        Reply, on_delete=models.CASCADE, null=True, blank=True, related_name='reports', verbose_name='ответ'
    )
    reason = models.CharField('причина', max_length=500, blank=True, default='')
    status = models.CharField('статус', max_length=10, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField('создана', default=timezone.now)

    class Meta:
        verbose_name = 'жалоба'
        verbose_name_plural = 'жалобы'
        ordering = ('-created_at', '-id')
        constraints = [
            models.UniqueConstraint(
                fields=('post', 'user'), condition=models.Q(post__isnull=False),
                name='lms_forum_report_unique_post_user',
            ),
            models.UniqueConstraint(
                fields=('reply', 'user'), condition=models.Q(reply__isnull=False),
                name='lms_forum_report_unique_reply_user',
            ),
            _one_target('post', 'reply', 'lms_forum_report_one_target'),
        ]

    def __str__(self):
        return f'{self.user} → {self.post_id or f"reply {self.reply_id}"} ({self.status})'


class HiddenAuthor(models.Model):
    """Личное скрытие автора: его посты и ответы не показываются только этому пользователю."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='hidden_authors', verbose_name='кто скрыл'
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='hidden_by', verbose_name='кого скрыли'
    )
    created_at = models.DateTimeField('скрыт', default=timezone.now)

    class Meta:
        verbose_name = 'скрытый автор'
        verbose_name_plural = 'скрытые авторы'
        constraints = [
            models.UniqueConstraint(fields=('user', 'author'), name='lms_forum_hidden_unique_user_author'),
            models.CheckConstraint(condition=~models.Q(user=models.F('author')), name='lms_forum_hidden_not_self'),
        ]

    def __str__(self):
        return f'{self.user} скрыл {self.author}'


class Notification(models.Model):
    """Уведомление в инбокс: кто-то ответил на мой комментарий."""

    class Kind(models.TextChoices):
        REPLY = 'reply', 'ответ на комментарий'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='lms_notifications', verbose_name='получатель'
    )
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+', verbose_name='кто')
    kind = models.CharField('вид', max_length=10, choices=Kind.choices, default=Kind.REPLY)
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='notifications', verbose_name='пост')
    reply = models.ForeignKey(Reply, on_delete=models.CASCADE, related_name='notifications', verbose_name='ответ')
    created_at = models.DateTimeField('создано', default=timezone.now)
    read_at = models.DateTimeField('прочитано', null=True, blank=True)

    class Meta:
        verbose_name = 'уведомление'
        verbose_name_plural = 'уведомления'
        ordering = ('-created_at', '-id')
        indexes = [models.Index(fields=('user', 'read_at'), name='lmsforum_notif_user_read')]

    def __str__(self):
        return f'{self.user} ← {self.actor} ({self.kind})'
