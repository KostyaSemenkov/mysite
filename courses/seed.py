"""Синхронизация курса из данных seed: идемпотентно, по позициям (модуль → урок → шаг)."""
from django.db import transaction

from .models import Choice, Course, GlossaryTerm, Lesson, Module, Question, Step


@transaction.atomic
def sync_course(data: dict) -> Course:
    course, _ = Course.objects.update_or_create(
        slug=data['slug'],
        defaults={key: data[key] for key in ('title', 'description', 'is_free')},
    )
    _sync_modules(course, data['modules'])
    _sync_glossary(course, data.get('glossary', ()))
    return course


def _sync_glossary(course, glossary):
    terms = [item['term'] for item in glossary]
    GlossaryTerm.objects.filter(course=course).exclude(term__in=terms).delete()
    for item in glossary:
        GlossaryTerm.objects.update_or_create(
            course=course, term=item['term'], defaults={'definition': item['definition'].strip()}
        )


def _sync_modules(course, modules):
    for index, module_data in enumerate(modules, start=1):
        module, _ = Module.objects.update_or_create(
            course=course, order=index, defaults={'title': module_data['title']}
        )
        _sync_lessons(module, module_data['lessons'])
    Module.objects.filter(course=course, order__gt=len(modules)).delete()


def _sync_lessons(module, lessons):
    for index, lesson_data in enumerate(lessons, start=1):
        lesson, _ = Lesson.objects.update_or_create(
            module=module, order=index, defaults={'title': lesson_data['title']}
        )
        _sync_steps(lesson, lesson_data['steps'])
    Lesson.objects.filter(module=module, order__gt=len(lessons)).delete()


def _sync_steps(lesson, steps):
    for index, step_data in enumerate(steps, start=1):
        step, _ = Step.objects.update_or_create(
            lesson=lesson, order=index,
            defaults={
                'kind': step_data['kind'],
                'title': step_data['title'],
                'body': step_data.get('body', ''),
            },
        )
        if step.kind == Step.Kind.QUIZ:
            _sync_question(step, step_data['question'])
        else:
            Question.objects.filter(step=step).delete()
    Step.objects.filter(lesson=lesson, order__gt=len(steps)).delete()


def _sync_question(step, data):
    question, _ = Question.objects.update_or_create(
        step=step,
        defaults={
            'kind': data['kind'],
            'text': data['text'],
            'explanation': data.get('explanation', ''),
            'answer_text': data.get('answer_text', ''),
        },
    )
    choices = data.get('choices', ())
    for index, (text, is_correct) in enumerate(choices, start=1):
        Choice.objects.update_or_create(
            question=question, order=index, defaults={'text': text, 'is_correct': is_correct}
        )
    Choice.objects.filter(question=question, order__gt=len(choices)).delete()
    question.validate_options(
        choice_count=len(choices),
        correct_count=sum(1 for _, is_correct in choices if is_correct),
    )
