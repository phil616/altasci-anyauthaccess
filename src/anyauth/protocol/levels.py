"""Authentication strength shared by policy, protocol and business integrations."""

from typing import Literal

AuthLevel = Literal["confirm", "password", "bio"]
LEVELS = ("confirm", "password", "bio")
LEVEL_RANK = {level: index for index, level in enumerate(LEVELS)}
LEVEL_METHOD = {"confirm": "approval", "password": "password", "bio": "biometric"}
METHOD_LEVEL = {method: level for level, method in LEVEL_METHOD.items()}
REAL_METHODS = tuple(METHOD_LEVEL)


def meets_level(actual, minimum):
    return (
        actual in LEVEL_RANK and minimum in LEVEL_RANK and LEVEL_RANK[actual] >= LEVEL_RANK[minimum]
    )
