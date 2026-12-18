from django.contrib import admin

from .models import Achievement, ActivityDay, Quest, QuestReward, UserAchievement, XpEvent


@admin.register(XpEvent)
class XpEventAdmin(admin.ModelAdmin):
    list_display = ('user', 'amount', 'reason', 'key', 'created_at')
    list_select_related = ('user', 'step')
    list_filter = ('reason', 'created_at')
    search_fields = ('user__username', 'key')
    readonly_fields = ('created_at',)


@admin.register(Achievement)
class AchievementAdmin(admin.ModelAdmin):
    list_display = ('title', 'code', 'scope', 'order')
    list_filter = ('scope',)
    search_fields = ('code', 'title')


@admin.register(UserAchievement)
class UserAchievementAdmin(admin.ModelAdmin):
    list_display = ('user', 'achievement', 'earned_at')
    list_select_related = ('user', 'achievement')
    list_filter = ('achievement__scope', 'earned_at')
    search_fields = ('user__username', 'achievement__title')
    readonly_fields = ('earned_at',)


@admin.register(ActivityDay)
class ActivityDayAdmin(admin.ModelAdmin):
    list_display = ('user', 'day')
    list_select_related = ('user',)
    search_fields = ('user__username',)


@admin.register(Quest)
class QuestAdmin(admin.ModelAdmin):
    list_display = ('title', 'code', 'period', 'metric', 'target', 'xp_reward', 'order')
    list_filter = ('period', 'metric')
    search_fields = ('code', 'title')


@admin.register(QuestReward)
class QuestRewardAdmin(admin.ModelAdmin):
    list_display = ('user', 'quest', 'period_key', 'created_at')
    list_select_related = ('user', 'quest')
    list_filter = ('quest__period', 'created_at')
    search_fields = ('user__username', 'quest__title')
    readonly_fields = ('created_at',)
