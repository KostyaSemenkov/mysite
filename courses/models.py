"""Курсы, уроки, шаги, вопросы, прогресс и сертификаты курсов."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils import timezone


class Course(models.Model):
    slug = models.SlugField('slug', max_length=100, unique=True, help_text='Часть адреса курса: /courses/<slug>/')
    title = models.CharField('название', max_length=200)
    description = models.TextField('краткое описание', blank=True)
    is_free = models.BooleanField('бесплатный', default=True)
    created_at = models.DateTimeField('создан', default=timezone.now)
    updated_at = models.DateTimeField('изменён', auto_now=True)

    class Meta:
        verbose_name = 'курс'
        verbose_name_plural = 'курсы'
        ordering = ('id',)

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse('courses:course_detail', args=[self.slug])


class Module(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='modules', verbose_name='курс')
    title = models.CharField('название', max_length=200)
    order = models.PositiveSmallIntegerField('порядок')

    class Meta:
        verbose_name = 'модуль'
        verbose_name_plural = 'модули'
        ordering = ('order', 'id')
        constraints = [
            models.UniqueConstraint(fields=('course', 'order'), name='courses_module_unique_order'),
        ]

    def __str__(self):
        return self.title


class Lesson(models.Model):
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name='lessons', verbose_name='модуль')
    title = models.CharField('название', max_length=200)
    order = models.PositiveSmallIntegerField('порядок')

    class Meta:
        verbose_name = 'урок'
        verbose_name_plural = 'уроки'
        ordering = ('order', 'id')
        constraints = [
            models.UniqueConstraint(fields=('module', 'order'), name='courses_lesson_unique_order'),
        ]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse('courses:lesson', args=[self.module.course.slug, self.pk])


class Step(models.Model):
    class Kind(models.TextChoices):
        THEORY = 'theory', 'теория'
        QUIZ = 'quiz', 'испытание'

    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name='steps', verbose_name='урок')
    kind = models.CharField('тип шага', max_length=10, choices=Kind.choices)
    title = models.CharField('заголовок', max_length=200)
    order = models.PositiveSmallIntegerField('порядок')
    body = models.TextField('текст (Markdown)', blank=True)

    class Meta:
        verbose_name = 'шаг'
        verbose_name_plural = 'шаги'
        ordering = ('order', 'id')
        constraints = [
            models.UniqueConstraint(fields=('lesson', 'order'), name='courses_step_unique_order'),
        ]

    def __str__(self):
        return self.title

    def clean(self):
        super().clean()
        if self.kind == self.Kind.THEORY and not self.body.strip():
            raise ValidationError({'body': 'Шаг с теорией должен содержать текст'})


SINGLE_ANSWER_ERROR = 'В вопросе с одним ответом должен быть ровно один правильный вариант'
AT_LEAST_ONE_CORRECT_ERROR = 'Отметьте хотя бы один правильный вариант'
AT_LEAST_TWO_CHOICES_ERROR = 'Добавьте не меньше двух вариантов ответа'
TEXT_HAS_CHOICES_ERROR = 'У текстового вопроса не должно быть вариантов ответа'


class Question(models.Model):
    class Kind(models.TextChoices):
        SINGLE = 'single', 'один вариант'
        MULTI = 'multi', 'несколько вариантов'
        TEXT = 'text', 'свободный ответ'

    step = models.OneToOneField(Step, on_delete=models.CASCADE, related_name='question', verbose_name='шаг')
    kind = models.CharField('тип вопроса', max_length=10, choices=Kind.choices, default=Kind.SINGLE)
    text = models.TextField('вопрос')
    explanation = models.TextField('пояснение', blank=True, help_text='Показывается после ответа')
    answer_text = models.CharField(
        'эталонный ответ', max_length=200, blank=True,
        help_text='Только для свободного ответа; сверяется без учёта регистра и пробелов по краям',
    )

    class Meta:
        verbose_name = 'вопрос'
        verbose_name_plural = 'вопросы'

    def __str__(self):
        return f'{self.step} — вопрос'

    def clean(self):
        super().clean()
        if self.step_id and self.step.kind != Step.Kind.QUIZ:
            raise ValidationError({'step': 'Вопрос можно добавить только шагу-испытанию'})
        has_answer = bool(self.answer_text.strip())
        if self.kind == self.Kind.TEXT and not has_answer:
            raise ValidationError({'answer_text': 'Задайте эталонный ответ'})
        if self.kind != self.Kind.TEXT and has_answer:
            raise ValidationError({'answer_text': 'Эталонный ответ задаётся только вопросу со свободным ответом'})

    def validate_options(self, *, choice_count: int, correct_count: int) -> None:
        if self.kind == self.Kind.TEXT:
            if choice_count:
                raise ValidationError(TEXT_HAS_CHOICES_ERROR)
            return
        if choice_count < 2:
            raise ValidationError(AT_LEAST_TWO_CHOICES_ERROR)
        if not correct_count:
            raise ValidationError(AT_LEAST_ONE_CORRECT_ERROR)
        if self.kind == self.Kind.SINGLE and correct_count != 1:
            raise ValidationError(SINGLE_ANSWER_ERROR)


class Choice(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='choices', verbose_name='вопрос')
    text = models.CharField('текст', max_length=500)
    order = models.PositiveSmallIntegerField('порядок')
    is_correct = models.BooleanField('правильный', default=False)

    class Meta:
        verbose_name = 'вариант ответа'
        verbose_name_plural = 'варианты ответа'
        ordering = ('order', 'id')
        constraints = [
            models.UniqueConstraint(fields=('question', 'order'), name='courses_choice_unique_order'),
        ]

    def __str__(self):
        return self.text


class GlossaryTerm(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='glossary', verbose_name='курс')
    term = models.CharField('термин', max_length=120)
    definition = models.TextField('определение')

    class Meta:
        verbose_name = 'термин глоссария'
        verbose_name_plural = 'глоссарий'
        ordering = ('id',)
        constraints = [
            models.UniqueConstraint(fields=('course', 'term'), name='courses_glossary_unique_course_term'),
        ]

    def __str__(self):
        return self.term


class CourseReview(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='reviews', verbose_name='курс')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='course_reviews', verbose_name='пользователь'
    )
    rating = models.PositiveSmallIntegerField('оценка')
    text = models.TextField('отзыв', blank=True)
    created_at = models.DateTimeField('создан', default=timezone.now)
    updated_at = models.DateTimeField('изменён', auto_now=True)

    class Meta:
        verbose_name = 'отзыв о курсе'
        verbose_name_plural = 'отзывы о курсах'
        ordering = ('-updated_at', '-id')
        constraints = [
            models.UniqueConstraint(fields=('course', 'user'), name='courses_review_unique_course_user'),
            models.CheckConstraint(condition=models.Q(rating__gte=1, rating__lte=5), name='courses_review_rating_1_5'),
        ]

    def __str__(self):
        return f'{self.course} · {self.user} · {self.rating}'


class Progress(models.Model):
    """Засчитанный пользователю шаг: теория — по отметке, испытание — после правильного ответа."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='lms_progress', verbose_name='пользователь'
    )
    step = models.ForeignKey(Step, on_delete=models.CASCADE, related_name='+', verbose_name='шаг')
    learned_at = models.DateTimeField('засчитан', default=timezone.now)

    class Meta:
        verbose_name = 'засчитанный шаг'
        verbose_name_plural = 'засчитанные шаги'
        constraints = [
            models.UniqueConstraint(fields=('user', 'step'), name='courses_progress_unique_user_step'),
        ]

    def __str__(self):
        return f'{self.user} · {self.step}'


class CoursePosition(models.Model):
    """Где пользователь остановился в курсе: последний открытый шаг."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='course_positions', verbose_name='пользователь'
    )
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='+', verbose_name='курс')
    step = models.ForeignKey(Step, on_delete=models.CASCADE, related_name='+', verbose_name='шаг')
    updated_at = models.DateTimeField('изменена', auto_now=True)

    class Meta:
        verbose_name = 'позиция в курсе'
        verbose_name_plural = 'позиции в курсе'
        constraints = [
            models.UniqueConstraint(fields=('user', 'course'), name='courses_position_unique_user_course'),
        ]

    def __str__(self):
        return f'{self.user} · {self.course} · {self.step}'


class Attempt(models.Model):
    """Ответ на испытание: что ответил пользователь и зачли ли его. Попытки считаются по шагу."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='lms_attempts', verbose_name='пользователь'
    )
    step = models.ForeignKey(Step, on_delete=models.CASCADE, related_name='attempts', verbose_name='шаг')
    answer = models.JSONField('ответ', help_text='Что ответил: {choiceIds: […]} или {text: «…»}')
    is_correct = models.BooleanField('засчитан')
    created_at = models.DateTimeField('создана', default=timezone.now)

    class Meta:
        verbose_name = 'попытка'
        verbose_name_plural = 'попытки'
        ordering = ('-created_at', '-id')
        indexes = [models.Index(fields=('user', 'step'), name='courses_attempt_user_step')]

    def __str__(self):
        return f'{self.user} · {self.step} · {"верно" if self.is_correct else "неверно"}'


class CourseCertificate(models.Model):
    """Сертификат о прохождении курса: номер для публичной проверки, слушатель, курс и уровень."""

    number = models.CharField('номер', max_length=32, unique=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='course_certificates',
        verbose_name='пользователь',
    )
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='certificates', verbose_name='курс')
    with_honors = models.BooleanField('с отличием', default=False)
    issued_at = models.DateTimeField('выдан', default=timezone.now)

    class Meta:
        verbose_name = 'сертификат курса'
        verbose_name_plural = 'сертификаты курсов'
        ordering = ('-issued_at', '-id')
        constraints = [
            models.UniqueConstraint(fields=('user', 'course'), name='courses_certificate_unique_user_course'),
        ]

    def __str__(self):
        return f'{self.number} · {self.user}'
