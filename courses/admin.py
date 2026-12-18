from django import forms
from django.contrib import admin
from django.db import models
from django.forms.models import BaseInlineFormSet
from django.urls import reverse
from django.utils.html import format_html

from .models import (
    Attempt, Choice, Course, CourseCertificate, CoursePosition, CourseReview,
    GlossaryTerm, Lesson, Module, Progress, Question, Step,
)


class ModuleInline(admin.TabularInline):
    model = Module
    extra = 0
    ordering = ('order',)


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ('title', 'slug', 'is_free', 'updated_at')
    list_filter = ('is_free',)
    search_fields = ('title', 'slug')
    prepopulated_fields = {'slug': ('title',)}
    inlines = (ModuleInline,)


class StepInline(admin.StackedInline):
    model = Step
    extra = 0
    ordering = ('order',)
    fields = ('order', 'kind', 'title', 'body')


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ('title', 'module', 'order')
    list_filter = ('module__course',)
    search_fields = ('title',)
    inlines = (StepInline,)


@admin.register(Step)
class StepAdmin(admin.ModelAdmin):
    """Шаги правятся внутри своего урока; здесь — только обзор и переход к вопросу."""

    list_display = ('order', 'title', 'kind', 'lesson', 'question_link')
    list_filter = ('kind', 'lesson__module__course')
    search_fields = ('title',)
    list_select_related = ('lesson', 'question')
    readonly_fields = ('lesson', 'order', 'kind', 'title', 'body')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return request.method == 'GET' and super().has_change_permission(request, obj)

    @admin.display(description='Вопрос')
    def question_link(self, obj):
        question = getattr(obj, 'question', None)
        if question is None:
            return '—'
        return format_html('<a href="{}">открыть</a>',
                           reverse('admin:courses_question_change', args=[question.pk]))


class ChoiceInlineFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        kept = [form for form in self.forms if form.cleaned_data and not form.cleaned_data.get('DELETE')]
        self.instance.validate_options(
            choice_count=len(kept),
            correct_count=sum(1 for form in kept if form.cleaned_data.get('is_correct')),
        )


class ChoiceInline(admin.TabularInline):
    model = Choice
    formset = ChoiceInlineFormSet
    extra = 3
    ordering = ('order',)


class QuestionForm(forms.ModelForm):
    class Meta:
        model = Question
        fields = ('step', 'kind', 'text', 'answer_text', 'explanation')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['step'].queryset = Step.objects.filter(kind=Step.Kind.QUIZ).select_related('lesson__module')


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    form = QuestionForm
    formfield_overrides = {models.TextField: {'widget': admin.widgets.AdminTextareaWidget}}
    list_display = ('__str__', 'kind', 'step')
    list_filter = ('kind', 'step__lesson__module__course')
    list_select_related = ('step',)
    radio_fields = {'kind': admin.HORIZONTAL}
    inlines = (ChoiceInline,)


@admin.register(GlossaryTerm)
class GlossaryTermAdmin(admin.ModelAdmin):
    list_display = ('term', 'course')
    list_filter = ('course',)
    search_fields = ('term', 'definition')


@admin.register(CourseReview)
class CourseReviewAdmin(admin.ModelAdmin):
    list_display = ('course', 'user', 'rating', 'updated_at')
    list_filter = ('course', 'rating')
    search_fields = ('user__username', 'text')


@admin.register(CourseCertificate)
class CourseCertificateAdmin(admin.ModelAdmin):
    list_display = ('number', 'user', 'course', 'with_honors', 'issued_at')
    list_filter = ('with_honors', 'course')
    search_fields = ('number', 'user__username')
    raw_id_fields = ('user', 'course')
    readonly_fields = ('issued_at',)


@admin.register(Progress)
class ProgressAdmin(admin.ModelAdmin):
    list_display = ('user', 'step', 'learned_at')
    list_select_related = ('user', 'step')
    list_filter = ('learned_at',)
    search_fields = ('user__username', 'step__title')
    raw_id_fields = ('user', 'step')
    readonly_fields = ('learned_at',)


@admin.register(CoursePosition)
class CoursePositionAdmin(admin.ModelAdmin):
    list_display = ('user', 'course', 'step', 'updated_at')
    list_select_related = ('user', 'course', 'step')
    search_fields = ('user__username',)
    raw_id_fields = ('user', 'course', 'step')


@admin.register(Attempt)
class AttemptAdmin(admin.ModelAdmin):
    list_display = ('user', 'step', 'is_correct', 'created_at')
    list_select_related = ('user', 'step')
    list_filter = ('is_correct', 'created_at')
    search_fields = ('user__username', 'step__title')
    raw_id_fields = ('user', 'step')
    readonly_fields = ('created_at',)
