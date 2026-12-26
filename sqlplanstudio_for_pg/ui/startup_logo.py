"""SQL Plan Studio startup artwork, drawn in device-independent pixels."""
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QLabel

from common.ui_icons import TABLER_DIR, svg_icon
from common.ui_startup_logo import BRAND_NAME, BRAND_TAGLINE, StartupCard
from common.ui_theme import theme_color
from ..product import PRODUCT_TITLE, VERSION
from .i18n import tr


class StartupLogo(StartupCard):
    ANIMATE_MASCOT = False

    def __init__(self, parent=None):
        super().__init__(parent, title='SQL Plan Studio',
                         version=f'v{VERSION} Free', window_title=PRODUCT_TITLE,
                         labels={
                             'start': tr('startup.start'),
                             'open_homepage': tr('ui.startup_logo.open_homepage'),
                             'copy_email': tr('ui.startup_logo.copy_email'),
                             'browser_failed': tr('ui.startup_logo.browser_failed'),
                             'email_copied': tr('ui.startup_logo.email_copied'),
                         })
        self.setFixedSize(680, 420)
        if parent is not None:
            self.move(parent.frameGeometry().center() - self.rect().center())
        elif self.screen():
            self.move(self.screen().availableGeometry().center() - self.rect().center())
        self.homepage_button.move(584, 224)
        self.email_button.move(619, 224)
        self.start_button.setText(self._labels['start'])
        self.start_button.setGeometry(494, 319, 154, 52)
        self.start_button.setStyleSheet("""
            QPushButton {background:white; color:#BD3700; border:2px solid white;
                border-radius:12px; padding:0 28px 0 0; font: bold 18px "Segoe UI";}
            QPushButton:hover {background:#FFF5EB;}
            QPushButton:focus {border-color:#003D99;}
            QPushButton:pressed {background:#FFE6CF;}
        """)
        arrow = QLabel('➜', self.start_button)
        arrow.setGeometry(117, 4, 32, 44)
        arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        arrow.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        arrow.setStyleSheet('background:transparent; border:none; padding:0; color:#FF902E;'
                            'font: bold 24px "Segoe UI Symbol";')

    def _refresh_mascot(self):
        # Shared startup dialog calls this after applying the active theme.
        for button, name in ((self.homepage_button, 'home'), (self.email_button, 'mail')):
            button.setIcon(svg_icon(TABLER_DIR / f'{name}.svg',
                                    {'#52647b': '#ffffff', 'currentColor': '#ffffff'}))
            button.setStyleSheet('QToolButton {background:transparent; border:none;'
                                 'padding:2px; border-radius:5px; min-width:0; min-height:0;}'
                                 'QToolButton:hover,QToolButton:focus {background:#BD3700;}')
        self.update()

    @staticmethod
    def _draw_grid(p):
        p.save()
        p.translate(46, 322)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#003D99'))
        for row in range(3):
            for col in range(2 if row == 0 else 3):
                p.drawRect(QRectF(col * 21, row * 21, 18, 18))
        p.translate(56, -1)
        p.rotate(-19)
        p.setPen(QPen(QColor('white'), 1))
        p.setBrush(QColor('#007C60'))
        p.drawRect(QRectF(-9, -9, 18, 18))
        p.restore()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        light = QColor(theme_color('panel', '#FFFFFF')).lightness() > 128
        p.setPen(QPen(QColor('#952D00' if light else '#FFAC7C'), 1))
        p.setBrush(QColor('#FF4F00'))
        p.drawRoundedRect(QRectF(1, 1, 678, 418), 15, 15)
        self._draw_grid(p)
        p.setPen(QColor('white'))

        def line(text, x, baseline, size, width, weight=QFont.Weight.Black):
            font = QFont('Segoe UI')
            font.setWeight(weight)
            font.setPixelSize(size)
            p.setFont(font)
            while p.fontMetrics().horizontalAdvance(text) > width and size > 10:
                size -= 1
                font.setPixelSize(size)
                p.setFont(font)
            p.drawText(x, baseline, text)

        line('SQL PLAN', 37, 102, 80, 490)
        line('STUDIO', 37, 184, 80, 490)
        line('for PostgreSQL', 40, 238, 39, 450, QFont.Weight.Bold)
        line(self._version, 496, 44, 22, 158, QFont.Weight.Bold)
        if self._contact_status:
            line(self._contact_status, 370, 243, 14, 206, QFont.Weight.Bold)
        p.fillRect(QRectF(26, 271, 628, 2), QColor('white'))
        line('CREATE TOOL ON my.work USING AI;', 136, 321, 19, 345, QFont.Weight.Bold)
        line(BRAND_TAGLINE, 136, 352, 20, 345, QFont.Weight.Normal)
        line(BRAND_NAME, 136, 383, 22, 345, QFont.Weight.Bold)
        p.end()
