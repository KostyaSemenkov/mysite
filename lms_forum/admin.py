from django.contrib import admin
from django.utils.html import format_html

from .models import HiddenAuthor, Notification, Post, Reply, Report, UsefulVote


class ReplyInline(admin.TabularInline):
    model = Reply
    extra = 0
    raw_id_fields = ('author',)


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    list_display = ('id', 'author', 'step', 'short_text', 'pinned', 'created_at')
    list_select_related = ('author', 'step')
    list_filter = ('pinned', 'created_at')
    search_fields = ('text', 'author__username')
    raw_id_fields = ('author', 'step')
    readonly_fields = ('created_at', 'edited_at')
    inlines = (ReplyInline,)

    @admin.display(description='текст')
    def short_text(self, post):
        return format_html('{}', post.text[:60])


@admin.register(Reply)
class ReplyAdmin(admin.ModelAdmin):
    list_display = ('id', 'author', 'post', 'short_text', 'created_at')
    list_select_related = ('author', 'post')
    search_fields = ('text', 'author__username')
    raw_id_fields = ('author', 'post')
    readonly_fields = ('created_at', 'edited_at')

    @admin.display(description='текст')
    def short_text(self, reply):
        return format_html('{}', reply.text[:60])


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'target', 'reason', 'status', 'created_at')
    list_select_related = ('user', 'post', 'reply')
    list_filter = ('status', 'created_at')
    search_fields = ('reason', 'user__username')
    raw_id_fields = ('user', 'post', 'reply')
    readonly_fields = ('created_at',)

    @admin.display(description='на что')
    def target(self, report):
        return f'пост {report.post_id}' if report.post_id else f'ответ {report.reply_id}'


@admin.register(UsefulVote)
class UsefulVoteAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'post', 'reply', 'created_at')
    list_select_related = ('user', 'post', 'reply')
    raw_id_fields = ('user', 'post', 'reply')
    readonly_fields = ('created_at',)


@admin.register(HiddenAuthor)
class HiddenAuthorAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'author', 'created_at')
    list_select_related = ('user', 'author')
    raw_id_fields = ('user', 'author')
    readonly_fields = ('created_at',)


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'actor', 'kind', 'post', 'created_at', 'read_at')
    list_select_related = ('user', 'actor', 'post')
    raw_id_fields = ('user', 'actor', 'post', 'reply')
    readonly_fields = ('created_at',)
