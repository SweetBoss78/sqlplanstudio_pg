"""순환 참조 정리(GC)를 화면 스레드에서만 돌린다.

파이썬의 자동 GC는 한도를 넘긴 스레드에서 바로 돈다. 작업 스레드에서 돌면 화면 스레드가 그리고 있는 Qt 객체까지
건드려 프로그램이 비정상 종료될 수 있다(PySide6). 자동 GC를 끄고, 화면 스레드의 타이머가 같은 한도로 대신 돌린다.
"""

from __future__ import annotations

import gc

from PySide6.QtCore import QObject, QTimer

INTERVAL_MS = 200


class MainThreadGc(QObject):
    """화면 스레드에서 만들고, 프로그램이 끝날 때까지 참조를 유지한다."""

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._limits = gc.get_threshold()
        gc.disable()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._collect)
        self._timer.start(INTERVAL_MS)

    def _collect(self) -> None:
        """한도를 넘은 가장 오래된 세대까지 정리한다."""
        counts = gc.get_count()
        for generation in (2, 1, 0):
            if self._limits[generation] and counts[generation] > self._limits[generation]:
                gc.collect(generation)
                return
