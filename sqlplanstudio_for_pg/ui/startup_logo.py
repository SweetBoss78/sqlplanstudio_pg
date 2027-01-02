"""Tuning Booster startup artwork, drawn in device-independent pixels."""
from PySide6.QtCore import QElapsedTimer, QLineF, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel

from common.ui_icons import TABLER_DIR, svg_icon
from common.ui_startup_logo import BRAND_NAME, BRAND_TAGLINE, StartupCard
from common.ui_theme import theme_color
from ..product import PRODUCT_TITLE, VERSION
from .booster_gauge import BOOSTER_ORANGE, draw_gauge
from .cube_stack import FINISHED, GRID, draw_cubes
from .i18n import tr

_DIVIDER_BOTTOM = 277
_CUBE_AREA = QRect(30, _DIVIDER_BOTTOM, 88, 104)


class StartupLogo(StartupCard):
    ANIMATE_MASCOT = False

    def __init__(self, parent=None, *, loading=False):
        # Shown on its own before the main window exists, without a start button.
        self._progress = 0. if loading else None
        # The cubes are stacked once, by the logo that has the start button.
        self._cube_time = 0.
        self._cube_clock = QElapsedTimer()
        super().__init__(parent, title='Tuning Booster',
                         version=f'v{VERSION} Free', window_title=PRODUCT_TITLE,
                         labels={
                             'start': tr('startup.start'),
                             'open_homepage': tr('ui.startup_logo.open_homepage'),
                             'copy_email': tr('ui.startup_logo.copy_email'),
                             'browser_failed': tr('ui.startup_logo.browser_failed'),
                             'email_copied': tr('ui.startup_logo.email_copied'),
                         })
        self.setFixedSize(680, 414)
        if parent is not None:
            self.move(parent.frameGeometry().center() - self.rect().center())
        elif self.screen():
            self.move(self.screen().availableGeometry().center() - self.rect().center())
        self.homepage_button.move(582, 228)
        self.email_button.move(620, 228)
        self.start_button.setText(self._labels['start'])
        self.start_button.setGeometry(492, 317, 154, 55)
        self.start_button.setStyleSheet("""
            QPushButton {background:white; color:#BD3700; border:2px solid white;
                border-radius:12px; padding:0 34px 0 0; font: bold 17px "Segoe UI";}
            QPushButton:hover {background:#FFF5EB;}
            QPushButton:focus {border-color:#003D99;}
            QPushButton:pressed {background:#FFE6CF;}
        """)
        arrow = QLabel(self.start_button)
        arrow.setGeometry(110, 0, 32, 55)
        arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        arrow.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        arrow.setStyleSheet('background:transparent; border:none; padding:0;')
        arrow.setPixmap(self._arrow_pixmap())

        self._cube_timer = QTimer(self)
        self._cube_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._cube_timer.setInterval(16)
        self._cube_timer.timeout.connect(self._advance_cubes)

        self.start_button.setVisible(not loading)
        if loading:
            self.homepage_button.hide()
            self.email_button.hide()
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)

    def set_progress(self, value):
        """Paint at once; the caller blocks the event loop while it loads."""
        self._progress = value
        self.repaint()

    def finish_loading(self):
        self._finish()

    def _refresh_mascot(self):
        # Shared startup dialog calls this after applying the active theme.
        for button, name in ((self.homepage_button, 'home'), (self.email_button, 'mail')):
            button.setIcon(svg_icon(TABLER_DIR / f'{name}.svg',
                                    {'#52647b': '#ffffff', 'currentColor': '#ffffff'}))
            button.setStyleSheet('QToolButton {background:transparent; border:none;'
                                 'padding:2px; border-radius:5px; min-width:0; min-height:0;}'
                                 'QToolButton:hover,QToolButton:focus {background:#BD3700;}')
        self.update()

    def _arrow_pixmap(self):
        ratio = self.devicePixelRatioF()
        pixmap = QPixmap(QSize(26, 24) * ratio)
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        p = QPainter(pixmap)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(BOOSTER_ORANGE), 3, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QLineF(3, 12, 23, 12))
        p.drawPolyline([QPointF(15, 4), QPointF(23, 12), QPointF(15, 20)])
        p.end()
        return pixmap

    def showEvent(self, event):
        super().showEvent(event)
        if self._progress is None and self._cube_time == 0:
            self._cube_clock.start()
            self._cube_timer.start()

    def _advance_cubes(self):
        # A busy moment right after start-up must not skip part of the animation.
        self._cube_time = min(FINISHED, self._cube_time + min(self._cube_clock.restart(), 40) / 1000)
        if self._cube_time >= FINISHED:
            self._cube_timer.stop()
        self.update(_CUBE_AREA)

    def done(self, result):
        self._cube_timer.stop()
        super().done(result)

    def _draw_grid(self, p):
        p.save()
        p.translate(38, 316)
        p.scale(20 / GRID, 20 / GRID)
        # Cubes come out from under the divider, so they never cross the texts.
        draw_cubes(p, self._cube_time, (_DIVIDER_BOTTOM - 316) * GRID / 20)
        p.restore()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        light = QColor(theme_color('panel', '#FFFFFF')).lightness() > 128
        p.setPen(QPen(QColor('#952D00' if light else '#FFAC7C'), 1))
        p.setBrush(QColor(BOOSTER_ORANGE))
        p.drawRoundedRect(QRectF(1, 1, 678, 412), 18, 18)
        self._draw_grid(p)
        draw_gauge(p, QPointF(560, 143), 680 / 888)
        p.setPen(QColor('white'))

        def line(text, x, baseline, size, width, weight=QFont.Weight.Black, *, right=False):
            font = QFont('Segoe UI')
            font.setWeight(weight)
            font.setPixelSize(size)
            p.setFont(font)
            while p.fontMetrics().horizontalAdvance(text) > width and size > 10:
                size -= 1
                font.setPixelSize(size)
                p.setFont(font)
            if right:
                x -= p.fontMetrics().horizontalAdvance(text)
            p.drawText(x, baseline, text)

        line('TUNING', 33, 94, 82, 440)
        line('BOOSTER', 33, 168, 82, 440)
        line('for PostgreSQL', 37, 211, 32, 440, QFont.Weight.Bold)
        line(tr('startup.tagline'), 38, 251, 19, 370, QFont.Weight.Bold)
        line(self._version, 646, 40, 18, 158, QFont.Weight.Bold, right=True)
        if self._contact_status:
            line(self._contact_status, 574, 250, 13, 160, QFont.Weight.Bold, right=True)
        p.fillRect(QRectF(32, 275, 615, 2), QColor('white'))
        line('CREATE TOOL ON my.work USING AI;', 119, 323, 17, 355, QFont.Weight.Bold)
        line(BRAND_TAGLINE, 119, 349, 18, 355, QFont.Weight.Normal)
        line(BRAND_NAME, 119, 376, 20, 355, QFont.Weight.Bold)
        if self._progress is not None:
            line('Loading…', 494, 342, 22, 152, QFont.Weight.Bold)
            p.fillRect(QRectF(494, 357, 152, 6), QColor(255, 255, 255, 80))
            p.fillRect(QRectF(494, 357, 152 * self._progress, 6), QColor('white'))
        p.end()
