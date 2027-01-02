"""프로젝트 루트에서 python -m sqlplanstudio_for_pg로 실행한다."""

import sys


def _show_error():
    """Without a console (pythonw) a failed start would leave no trace."""
    import ctypes
    import traceback

    ctypes.windll.user32.MessageBoxW(
        None, traceback.format_exc()[-1500:], 'Tuning Booster', 0x10 | 0x10000)


def run() -> int:
    try:
        from .app import main
        return main()
    except Exception:
        if sys.stderr is not None or sys.platform != 'win32':
            raise
        _show_error()
        return 1


if __name__ == "__main__":
    raise SystemExit(run())
