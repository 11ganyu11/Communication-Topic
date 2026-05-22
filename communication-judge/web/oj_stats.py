"""Small statistics helpers used by the communication-problem prototype."""
from __future__ import annotations

DIFFICULTY_OPTIONS = ("", "入门", "普及", "提高", "省选")


def pass_rate(ac_users: int, submit_users: int) -> float | None:
    if submit_users <= 0:
        return None
    return 100.0 * ac_users / submit_users
