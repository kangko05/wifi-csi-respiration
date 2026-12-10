"""Presence seat. Judge(links, presence=f) calls f(update time) -> Presence; without it the room is PRESENT."""
from enum import Enum


class Presence(Enum):
    PRESENT = "있음"
    ABSENT = "없음"
