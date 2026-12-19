#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2025-2026 AUTO-MAS Team
#   SPDX-License-Identifier: AGPL-3.0-or-later

"""托管执行和停用保护。"""

from .manager import MSSManager

_RUNNING = set()


def running_count() -> int:
    return len(_RUNNING)


class MSSExpander(MSSManager):
    async def main_task(self):
        _RUNNING.add(self)
        try:
            await super().main_task()
        finally:
            _RUNNING.discard(self)


async def prefetch_check(config) -> list:
    return await MSSManager.check_prefetch(config)
