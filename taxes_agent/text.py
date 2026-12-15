"""Простая нормализация текста (без внешних библиотек): токены, «стемминг» по префиксу, предложения."""
from __future__ import annotations

import re

STOP = set("""
и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по только ее мне было вот от меня еще
нет о из ему теперь когда даже ну ли если уже или ни быть был него до вас нибудь опять уж вам ведь там потом себя
ничего ей может они тут где есть надо ней для мы тебя их чем была сам чтоб без будто чего раз тоже себе под будет ж
тогда кто этот того потому этого какой совсем ним здесь этом один почти мой тем чтобы нее сейчас были куда зачем
всех никогда можно при наконец два об другой хоть после над больше тот через эти нас про всего них какая много
разве три эту моя впрочем хорошо свою этой перед иногда лучше чуть том нельзя такой им более всегда конечно всю
между сколько почему какие каких какое это the a an of is are was what how why to in for and or do does can on
with at by from it its be as that this which who
""".split())

_WORD = re.compile(r"[a-zа-я0-9]+")


def norm(s: str) -> str:
    return s.lower().replace("ё", "е")


def stem(w: str) -> str:
    """Грубый стемминг: фиксированный префикс из 4 букв, чтобы формы слова совпадали
    («попугаи», «попугаев», «попугайчик» → «попу»). Для демо достаточно; в проде — pymorphy/snowball."""
    return w if len(w) <= 4 else w[:4]


def tokens(s: str) -> list[str]:
    return [stem(w) for w in _WORD.findall(norm(s)) if w not in STOP and len(w) > 1]


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-ZА-ЯЁ0-9«\"(])", text.strip())
    return [p.strip() for p in parts if len(p.strip()) > 20]


def overlap(a: str, b: str) -> float:
    """Доля значимых токенов из a, встречающихся в b."""
    ta = set(tokens(a))
    if not ta:
        return 0.0
    return len(ta & set(tokens(b))) / len(ta)
