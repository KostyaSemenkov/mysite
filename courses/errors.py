"""Ошибка бизнес-логики обучения: сообщение показывается пользователю как есть."""


class LmsError(Exception):
    def __init__(self, message: str, code: str = 'invalid'):
        super().__init__(message)
        self.message = message
        self.code = code
