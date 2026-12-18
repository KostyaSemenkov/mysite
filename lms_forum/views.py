"""Действия обсуждения под шагом: посты, ответы, «полезно», жалобы, скрытие автора, инбокс."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from billing.access import require_step_access
from courses.errors import LmsError
from courses.models import Step
from . import services
from .models import HiddenAuthor, Notification, Post, Reply, Report, UsefulVote

MAX_TEXT = 2000


def _step_url(step, anchor='#discussion'):
    lesson = step.lesson
    idx = services._step_index(step)
    url = reverse('courses:lesson', args=[lesson.module.course.slug, lesson.pk])
    return f'{url}?step={idx + 1}{anchor}'


def _redirect_step(step, anchor='#discussion'):
    if step is None:
        return redirect('courses:course_list')
    return redirect(_step_url(step, anchor))


@require_POST
@login_required
def post_create(request, step_id):
    step = get_object_or_404(Step.objects.select_related('lesson__module__course'), pk=step_id)
    text = (request.POST.get('text') or '').strip()[:MAX_TEXT]
    if not text:
        messages.error(request, 'Напишите текст комментария')
        return _redirect_step(step)
    try:
        require_step_access(request.user, step)
    except LmsError as exc:
        messages.error(request, exc.message)
        return _redirect_step(step)
    post = Post.objects.create(step=step, author=request.user, text=text)
    return _redirect_step(step, f'#post-{post.pk}')


@require_POST
@login_required
def post_edit(request, post_id):
    post = get_object_or_404(Post.objects.select_related('step__lesson__module__course'), pk=post_id)
    if post.author_id != request.user.pk:
        messages.error(request, 'Менять можно только свои сообщения')
        return _redirect_step(post.step)
    text = (request.POST.get('text') or '').strip()[:MAX_TEXT]
    if text:
        post.text = text
        services.mark_edited(post)
        post.save(update_fields=('text', 'edited_at'))
    return _redirect_step(post.step, f'#post-{post.pk}')


@require_POST
@login_required
def post_delete(request, post_id):
    post = get_object_or_404(Post.objects.select_related('step__lesson__module__course'), pk=post_id)
    step = post.step
    if post.author_id != request.user.pk:
        messages.error(request, 'Удалять можно только свои сообщения')
        return _redirect_step(step)
    post.delete()
    return _redirect_step(step)


@require_POST
@login_required
def reply_create(request, post_id):
    post = get_object_or_404(Post.objects.select_related('step__lesson__module__course'), pk=post_id)
    text = (request.POST.get('text') or '').strip()[:MAX_TEXT]
    if not text:
        messages.error(request, 'Напишите текст ответа')
        return _redirect_step(post.step, f'#post-{post.pk}')
    try:
        require_step_access(request.user, post.step)
    except LmsError as exc:
        messages.error(request, exc.message)
        return _redirect_step(post.step, f'#post-{post.pk}')
    reply = Reply.objects.create(post=post, author=request.user, text=text)
    services.notify_reply(post, reply)
    return _redirect_step(post.step, f'#post-{post.pk}')


@require_POST
@login_required
def reply_edit(request, reply_id):
    reply = get_object_or_404(Reply.objects.select_related('post__step__lesson__module__course'), pk=reply_id)
    if reply.author_id != request.user.pk:
        messages.error(request, 'Менять можно только свои сообщения')
        return _redirect_step(reply.post.step, f'#post-{reply.post_id}')
    text = (request.POST.get('text') or '').strip()[:MAX_TEXT]
    if text:
        reply.text = text
        services.mark_edited(reply)
        reply.save(update_fields=('text', 'edited_at'))
    return _redirect_step(reply.post.step, f'#post-{reply.post_id}')


@require_POST
@login_required
def reply_delete(request, reply_id):
    reply = get_object_or_404(Reply.objects.select_related('post__step__lesson__module__course'), pk=reply_id)
    step = reply.post.step
    post_id = reply.post_id
    if reply.author_id != request.user.pk:
        messages.error(request, 'Удалять можно только свои сообщения')
        return _redirect_step(step, f'#post-{post_id}')
    reply.delete()
    return _redirect_step(step, f'#post-{post_id}')


@require_POST
@login_required
def post_useful(request, post_id):
    post = get_object_or_404(Post.objects.select_related('step__lesson__module__course'), pk=post_id)
    services.toggle_useful(request.user, post=post)
    return _redirect_step(post.step, f'#post-{post.pk}')


@require_POST
@login_required
def reply_useful(request, reply_id):
    reply = get_object_or_404(Reply.objects.select_related('post__step__lesson__module__course'), pk=reply_id)
    services.toggle_useful(request.user, reply=reply)
    return _redirect_step(reply.post.step, f'#post-{reply.post_id}')


@require_POST
@login_required
def post_report(request, post_id):
    post = get_object_or_404(Post.objects.select_related('step__lesson__module__course'), pk=post_id)
    reason = (request.POST.get('reason') or '').strip()[:500]
    Report.objects.get_or_create(user=request.user, post=post, defaults={'reason': reason})
    messages.success(request, 'Жалоба отправлена модератору')
    return _redirect_step(post.step, f'#post-{post.pk}')


@require_POST
@login_required
def reply_report(request, reply_id):
    reply = get_object_or_404(Reply.objects.select_related('post__step__lesson__module__course'), pk=reply_id)
    reason = (request.POST.get('reason') or '').strip()[:500]
    Report.objects.get_or_create(user=request.user, reply=reply, defaults={'reason': reason})
    messages.success(request, 'Жалоба отправлена модератору')
    return _redirect_step(reply.post.step, f'#post-{reply.post_id}')


@require_POST
@login_required
def post_hide_author(request, post_id):
    post = get_object_or_404(Post.objects.select_related('step__lesson__module__course'), pk=post_id)
    if post.author_id == request.user.pk:
        messages.error(request, 'Нельзя скрыть самого себя')
    else:
        HiddenAuthor.objects.get_or_create(user=request.user, author_id=post.author_id)
        messages.success(request, 'Автор скрыт — его сообщения больше не показываются')
    return _redirect_step(post.step)


@login_required
def inbox(request):
    return render(request, 'lms_forum/inbox.html', services.inbox(request.user))


@require_POST
@login_required
def inbox_read(request):
    Notification.objects.filter(user=request.user, read_at__isnull=True).update(
        read_at=timezone.now()
    )
    return redirect('lms_inbox')
