"""Opt-in Windows native title-bar colors, without creating native windows early."""

import ctypes
import sys
import weakref

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtWidgets import QWidget

from .ui_app_filters import install_app_filter


class WindowFrameTheme(QObject):
    def __init__(self, app, colors):
        super().__init__(app)
        self.app, self.colors = app, colors
        self._pending = weakref.WeakSet()
        self._set_attribute = None
        if sys.platform == 'win32' and sys.getwindowsversion().build >= 22000:
            try:
                from ctypes import wintypes
                self._dwm = ctypes.WinDLL('dwmapi')
                self._set_attribute = self._dwm.DwmSetWindowAttribute
                self._set_attribute.argtypes = [wintypes.HWND, wintypes.DWORD,
                                               ctypes.c_void_p, wintypes.DWORD]
                self._set_attribute.restype = ctypes.c_long
            except (OSError, AttributeError):
                self._set_attribute = None
        if self._set_attribute is not None:
            install_app_filter(app, self)

    def apply(self, colors):
        self.colors = colors
        if self._set_attribute is not None:
            for widget in self.app.topLevelWidgets():
                self._queue(widget)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.WinIdChange,
                            QEvent.Type.WindowActivate, QEvent.Type.WindowDeactivate,
                            QEvent.Type.WindowStateChange):
            if isinstance(watched, QWidget) and watched.isWindow():
                self._queue(watched)
        return super().eventFilter(watched, event)

    def _queue(self, widget):
        if widget in self._pending:
            return
        self._pending.add(widget)
        reference = weakref.ref(widget)

        def refresh():
            window = reference()
            if window is None:
                return
            self._pending.discard(window)
            try:
                self._apply(window)
            except RuntimeError:
                # The QObject may have been deleted before the deferred update.
                pass

        # Wait until Qt finishes creating/updating the window. Calling winId()
        # during construction can recreate windows used by WebEngine previews.
        QTimer.singleShot(0, refresh)

    @staticmethod
    def _colorref(color):
        red, green, blue = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        return red | (green << 8) | (blue << 16)

    def _apply(self, window):
        if (not window.isVisible() or not window.isWindow()
                or window.windowType() not in (Qt.WindowType.Window, Qt.WindowType.Dialog, Qt.WindowType.Tool)
                or window.windowFlags() & Qt.WindowType.FramelessWindowHint
                or not window.testAttribute(Qt.WidgetAttribute.WA_WState_Created)):
            return
        colors = self.colors
        active = window.isActiveWindow()
        caption = colors['header'] if active else colors['panel']
        text = colors['text'] if active else colors['secondary']
        rgb = [int(caption[i:i + 2], 16) for i in (1, 3, 5)]
        attributes = {20: int(sum(rgb) < 384), 34: self._colorref(colors['border']),
                      35: self._colorref(caption), 36: self._colorref(text)}
        handle = int(window.winId())
        for attribute, color in attributes.items():
            value = ctypes.c_uint32(color)
            # A rejected/unsupported attribute leaves the system default intact.
            self._set_attribute(handle, attribute, ctypes.byref(value), ctypes.sizeof(value))
