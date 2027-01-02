"""Qt 애플리케이션 생성과 이벤트 루프 진입점."""

import sys
from pathlib import Path

from PySide6.QtCore import QEventLoop, QTimer, QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication


from common.ui_app_filters import defer_app_filters, start_app_filters
from common.ui_main_thread_gc import MainThreadGc

from .ui.startup_logo import StartupLogo
from .product import PRODUCT_NAME, PRODUCT_TITLE


def _application_icon() -> QIcon:
    """Prepare small/native title-bar and taskbar sizes from the shipped ICO."""
    source = QIcon(str(Path(__file__).resolve().parent / 'resources' / 'sqlplanstudio.ico'))
    if source.isNull():
        raise RuntimeError('Tuning Booster application icon could not be loaded.')
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256):
        icon.addPixmap(source.pixmap(QSize(size, size)))
    return icon


def _bring_to_front(window):
    """Put the window and its logo above other programs once, without pinning them.

    Windows opens the main window behind the active program when that program
    took the focus while this one was loading.
    """
    if sys.platform == 'win32':
        import ctypes
        from ctypes import wintypes

        set_position = ctypes.WinDLL('user32').SetWindowPos
        set_position.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, wintypes.UINT]
        for order in (-1, -2):  # HWND_TOPMOST, then HWND_NOTOPMOST
            set_position(int(window.winId()), order, 0, 0, 0, 0, 0x13)  # NOSIZE|NOMOVE|NOACTIVATE


def _build_window(app, icon):
    """Show the logo first, then load the heavy modules and build the window."""
    loading = StartupLogo(loading=True)
    loading.setWindowIcon(icon)
    loading.show()

    def step(value):
        loading.set_progress(value)
        # Keep Windows from marking the logo as not responding between steps.
        app.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    try:
        step(.1)
        import common.sql_parser  # noqa: F401  Loaded here to show progress.
        step(.25)
        from .ui.main_window import MainWindow
        step(.5)
        defer_app_filters()
        try:
            window = MainWindow()
        finally:
            start_app_filters()
        loading.set_progress(1.)
    except BaseException:
        loading.hide()  # The logo stays on top and would cover an error message.
        raise
    return window, loading


def main() -> int:
    """기본 창을 표시하고 마지막 창이 닫히면 종료한다."""
    if sys.platform == "win32":
        import ctypes

        identity = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        identity.argtypes = [ctypes.c_wchar_p]
        identity.restype = ctypes.c_long
        identity("DBForge.SQLPlanStudio.PG")
    app = QApplication(sys.argv)
    MainThreadGc(app)
    app.setApplicationName(PRODUCT_NAME)
    app.setApplicationDisplayName(PRODUCT_TITLE)
    icon = _application_icon()
    app.setWindowIcon(icon)
    app.setQuitOnLastWindowClosed(True)

    window, loading = _build_window(app, icon)
    window.setWindowIcon(icon)
    window.showMaximized()
    splash = StartupLogo(window)
    splash.setWindowIcon(icon)
    splash.move(loading.pos())

    def refresh_native_icon():
        # Qt has created the HWND now; also cover the taskbar's native QWindow.
        window.setWindowIcon(icon)
        handle = window.windowHandle()
        if handle is not None:
            handle.setIcon(icon)

    QTimer.singleShot(0, refresh_native_icon)
    splash.finished.connect(lambda _result:refresh_native_icon())

    def replace_loading_logo():
        splash.open()
        _bring_to_front(window)
        loading.finish_loading()
        splash.activateWindow()

    QTimer.singleShot(0, replace_loading_logo)
    return app.exec()
