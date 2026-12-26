"""Qt 애플리케이션 생성과 이벤트 루프 진입점."""

import sys
from pathlib import Path

from PyQt6.QtCore import QTimer, QSize
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication


from .ui.main_window import MainWindow
from .ui.startup_logo import StartupLogo
from .product import PRODUCT_NAME, PRODUCT_TITLE


def _application_icon() -> QIcon:
    """Prepare small/native title-bar and taskbar sizes from the shipped ICO."""
    source = QIcon(str(Path(__file__).resolve().parent / 'resources' / 'sqlplanstudio.ico'))
    if source.isNull():
        raise RuntimeError('SQL Plan Studio application icon could not be loaded.')
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256):
        icon.addPixmap(source.pixmap(QSize(size, size)))
    return icon


def main() -> int:
    """기본 창을 표시하고 마지막 창이 닫히면 종료한다."""
    if sys.platform == "win32":
        import ctypes

        identity = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        identity.argtypes = [ctypes.c_wchar_p]
        identity.restype = ctypes.c_long
        identity("DBForge.SQLPlanStudio.PG")
    app = QApplication(sys.argv)
    app.setApplicationName(PRODUCT_NAME)
    app.setApplicationDisplayName(PRODUCT_TITLE)
    icon = _application_icon()
    app.setWindowIcon(icon)
    app.setQuitOnLastWindowClosed(True)

    window = MainWindow()
    window.setWindowIcon(icon)
    window.showMaximized()
    splash = StartupLogo(window)
    splash.setWindowIcon(icon)

    def refresh_native_icon():
        # Qt has created the HWND now; also cover the taskbar's native QWindow.
        window.setWindowIcon(icon)
        handle = window.windowHandle()
        if handle is not None:
            handle.setIcon(icon)

    QTimer.singleShot(0, refresh_native_icon)
    splash.finished.connect(lambda _result:refresh_native_icon())
    QTimer.singleShot(0, splash.open)
    return app.exec()
