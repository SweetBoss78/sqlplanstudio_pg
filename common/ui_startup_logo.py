"""Theme-colored pixel mascot with a recurring sunglasses glint."""

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QToolButton
from common.ui_theme import theme_color, on_theme_changed
from .ui_icons import set_button_icon as apply_button_icon
from .pixel_mascot import GRID_WIDTH, GRID_HEIGHT, THEME_PALETTES, mascot_pixels
from .ui_theme import theme_manager
from .ui_startup_backdrop import StartupBackdrop


def themed_mascot_pixels():
    manager = theme_manager()
    return mascot_pixels(THEME_PALETTES[manager.theme_id if manager else "white"])


BACKGROUND_COLOR = '#f6fbf8'
HOMEPAGE_URL = 'https://sweetdatastory.oopy.io'
HOMEPAGE_TEXT = 'sweetdatastory.oopy.io'
CONTACT_EMAIL = 'sweetdatastory@gmail.com'
BRAND_NAME = 'Sweet Data Story'
BRAND_TAGLINE = 'Designed by SweetBoss. Built with AI.'




class StartupCard(QDialog):
    ANIMATE_MASCOT = True
    DRAW_MS = 700
    SHINE_DELAY_MS = 80
    SHINE_MS = 450
    SHINE_PAUSE_MS = 1800

    def __init__(self, parent=None, *, title, version, labels=None, window_title=None,
                 expressive_branding=False):
        self._title = title
        self._version = version
        self._expressive_branding = expressive_branding
        self._labels = {"start": "Get started", "open_homepage": "Open homepage",
                        "copy_email": "Copy email", "browser_failed": "Could not open the browser.",
                        "email_copied": "Email address copied."}
        self._labels.update(labels or {})
        # The owner remains the taskbar/Alt+Tab entry while the modal logo is up.
        flags = Qt.WindowType.Tool if parent is not None else Qt.WindowType.Dialog
        super().__init__(parent, flags | Qt.WindowType.FramelessWindowHint)
        self.setWindowModality(Qt.WindowModality.WindowModal if parent is not None else Qt.WindowModality.ApplicationModal)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setWindowTitle(window_title or title)
        self.setAccessibleName(title + " startup logo")
        self.setFixedSize(680, 320)
        self._backdrop = None
        self._contact_status = ''
        self._contact_status_timer = QTimer(self)
        self._contact_status_timer.setSingleShot(True)
        self._contact_status_timer.timeout.connect(self._clear_contact_status)
        self.homepage_button = QToolButton(self)
        apply_button_icon(self.homepage_button, 'home', icon_only=True,
                          tooltip=self._labels['open_homepage'], size=20)
        self.homepage_button.clicked.connect(self._open_homepage)
        self.email_button = QToolButton(self)
        apply_button_icon(self.email_button, 'mail', icon_only=True,
                          tooltip=self._labels['copy_email'], size=20)
        self.email_button.clicked.connect(self._copy_email)
        self.homepage_button.setGeometry(568, 207, 32, 30)
        self.email_button.setGeometry(610, 207, 32, 30)
        self.homepage_button.setToolTip(self._labels['open_homepage'] + '\n' + HOMEPAGE_URL)
        self.email_button.setToolTip(self._labels['copy_email'] + '\n' + CONTACT_EMAIL)
        self.start_button = QPushButton(self._labels['start'] + '  →', self)
        self.start_button.setGeometry(268, 255, 374, 40)
        self.start_button.setAutoDefault(False)
        self.start_button.setDefault(False)
        self.start_button.clicked.connect(self._finish)
        self._pixels = themed_mascot_pixels() if self.ANIMATE_MASCOT else []
        on_theme_changed(self, self._refresh_mascot)
        self._visible = 0
        self._shine = -1.
        self._finished = False
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance)
        screen = parent.screen() if parent is not None else QApplication.primaryScreen()
        if parent is not None:
            self.move(parent.frameGeometry().center() - self.rect().center())
        elif screen is not None:
            self.move(screen.availableGeometry().center() - self.rect().center())

    def _refresh_mascot(self):
        self._pixels = themed_mascot_pixels()
        accent = theme_color('accent', '#2563eb')
        button_text = '#10233b' if QColor(accent).lightnessF() > .6 else '#ffffff'
        self.start_button.setStyleSheet(
            'QPushButton {background:' + accent + ';color:' + button_text +
            ';border:none;border-radius:10px;font-family:"Segoe UI";font-size:11pt;font-weight:600;}'
            'QPushButton:hover {border:2px solid ' + theme_color('text', '#1f2937') + ';}')
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self.parentWidget() is not None and self._backdrop is None:
            self._backdrop = StartupBackdrop(self.parentWidget())
            self._backdrop.show()
            self._backdrop.raise_()
            self.raise_()
        self._refresh_mascot()
        if self.ANIMATE_MASCOT and not self._clock.isValid():
            self._clock.start()
            self._timer.start()

    def _advance(self):
        elapsed = self._clock.elapsed()
        self._visible = min(len(self._pixels), int(len(self._pixels) * elapsed / self.DRAW_MS))
        shine_elapsed = elapsed - self.DRAW_MS - self.SHINE_DELAY_MS
        phase = shine_elapsed % (self.SHINE_MS + self.SHINE_PAUSE_MS) if shine_elapsed >= 0 else -1
        self._shine = phase / self.SHINE_MS if 0 <= phase < self.SHINE_MS else -1.
        self.update()
        # Sleep between sweeps rather than repainting at 60 FPS while idle.
        self._timer.setInterval(self.SHINE_MS + self.SHINE_PAUSE_MS - phase
                                if phase >= self.SHINE_MS else 16)

    def _finish(self):
        if not self._finished:
            self._finished = True
            self._timer.stop()
            self._contact_status_timer.stop()
            self.accept()

    def _clear_backdrop(self):
        if self._backdrop is not None:
            self._backdrop.dismiss()
            self._backdrop = None

    def done(self, result):
        self._timer.stop()
        self._contact_status_timer.stop()
        self._clear_backdrop()
        super().done(result)

    def _show_contact_status(self, text):
        self._contact_status = text
        self._contact_status_timer.start(2000)
        self.update()

    def _clear_contact_status(self):
        self._contact_status = ''
        self.update()

    def _open_homepage(self):
        if not QDesktopServices.openUrl(QUrl(HOMEPAGE_URL)):
            self._show_contact_status(self._labels['browser_failed'])

    def _copy_email(self):
        QApplication.clipboard().setText(CONTACT_EMAIL)
        self._show_contact_status(self._labels['email_copied'])

    def mousePressEvent(self, event):
        event.accept()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Space):
            event.accept()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        if not self._finished:
            event.ignore()
            return
        self._clear_backdrop()
        self._timer.stop()
        self._contact_status_timer.stop()
        self._finished = True
        super().closeEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(theme_color('border', '#d5e5dc')), 1))
        painter.setBrush(QColor(theme_color('panel', BACKGROUND_COLOR)))
        painter.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 18, 18)
        card_clip = QPainterPath()
        card_clip.addRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 18, 18)
        painter.save()
        painter.setClipPath(card_clip)
        backdrop = QLinearGradient(0, 0, 240, 320)
        backdrop.setColorAt(0, QColor('#243c5d'))
        backdrop.setColorAt(1, QColor('#101a2c'))
        painter.fillRect(QRectF(1, 1, 239, 318), backdrop)
        # Quiet faceted tiles give the mascot panel depth without image assets.
        for y in range(0, 320, 16):
            for x in range(0, 240, 16):
                tile = QLinearGradient(x, y, x + 16, y + 16)
                tile.setColorAt(0, QColor(124, 172, 228, 18))
                tile.setColorAt(1, QColor(0, 0, 0, 24))
                painter.fillRect(QRectF(x, y, 16, 16), tile)
        glow = QRadialGradient(QPointF(120, 166), 110)
        glow.setColorAt(0, QColor(115, 177, 242, 65))
        glow.setColorAt(1, QColor(115, 177, 242, 0))
        painter.fillRect(QRectF(1, 1, 239, 318), glow)
        cell = 4
        left, top = (240 - GRID_WIDTH * cell) / 2, (320 - GRID_HEIGHT * cell) / 2
        for x, y, color in self._pixels[:self._visible]:
            painter.fillRect(QRectF(left + x * cell, top + y * cell, cell - 0.65, cell - 0.65), QColor(color))
        if self._shine >= 0:
            self._paint_sunglasses_shine(painter, left, top, cell)
        painter.restore()
        painter.setPen(QColor(theme_color('text', '#264b3a')))
        title_font = QFont('Segoe UI', 25 if self._expressive_branding else 21, QFont.Weight.Bold)
        painter.setFont(title_font)
        while painter.fontMetrics().horizontalAdvance(self._title) > 374 and title_font.pointSize() > 12:
            title_font.setPointSize(title_font.pointSize() - 1)
            painter.setFont(title_font)
        alignment = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(QRectF(268, 20, 374, 48), alignment, self._title)
        painter.setFont(QFont('Segoe UI', 9, QFont.Weight.DemiBold))
        for rect, text, role in (
                (QRectF(268, 77, 106, 25), 'PostgreSQL', 'accent'),
                (QRectF(384, 77, painter.fontMetrics().horizontalAdvance(self._version) + 20, 25), self._version, 'secondary')):
            color = QColor(theme_color(role, '#2563eb'))
            background = QColor(color)
            background.setAlpha(20)
            painter.setPen(QPen(QColor(theme_color('border', '#d5e5dc')), 1))
            painter.setBrush(background)
            painter.drawRoundedRect(rect, 6, 6)
            painter.setPen(color)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        if self._expressive_branding:
            self._paint_brand_tagline(painter, alignment)
        else:
            painter.setFont(QFont('Segoe UI', 10))
            painter.setPen(QColor(theme_color('secondary', '#4a6656')))
            painter.drawText(QRectF(268, 122, 374, 26), alignment, BRAND_TAGLINE)
        painter.fillRect(QRectF(268, 181, 374, 1), QColor(theme_color('border', '#e0ede5')))
        progress = self._visible / len(self._pixels)
        if progress < 1:
            painter.fillRect(QRectF(268, 181, 374 * progress, 2), QColor(theme_color('accent', '#4d9970')))
        painter.setFont(QFont('Segoe UI', 12 if self._expressive_branding else 11, QFont.Weight.DemiBold))
        painter.setPen(QColor(theme_color('accent', '#2563eb')))
        painter.drawText(QRectF(268, 207, 286, 30), alignment, BRAND_NAME)
        painter.setFont(QFont('Segoe UI', 9))
        painter.setPen(QColor(theme_color('secondary', '#4a6656')))
        painter.drawText(QRectF(268, 237, 374, 16), alignment, self._contact_status)

    def _paint_brand_tagline(self, painter, alignment):
        """Bold word accents stay readable in the existing horizontal card."""
        segments = (('Expert', 'accent'), ('-designed.', 'text'),
                    ('  ', 'text'), ('AI', 'success_text'), ('-built.', 'text'))
        font = QFont('Segoe UI', 15, QFont.Weight.Bold)
        painter.setFont(font)
        while painter.fontMetrics().horizontalAdvance(BRAND_TAGLINE.replace('. ', '.  ')) > 374 and font.pointSize() > 10:
            font.setPointSize(font.pointSize() - 1)
            painter.setFont(font)
        x = 268
        for text, role in segments:
            width = painter.fontMetrics().horizontalAdvance(text)
            painter.setPen(QColor(theme_color(role, '#2563eb' if role == 'accent' else '#264b3a')))
            painter.drawText(QRectF(x, 119, width + 2, 38), alignment, text)
            x += width

    def _paint_sunglasses_shine(self, painter, left, top, cell):
        """A single soft sweep clipped to the two pixel lenses."""
        phase = self._shine
        lenses = QPainterPath()
        for x in (8, 26):
            lenses.addRect(QRectF(left + x * cell, top + 24 * cell, 14 * cell, 7 * cell))
            lenses.addRect(QRectF(left + (x + 1) * cell, top + 31 * cell, 12 * cell, cell))
            lenses.addRect(QRectF(left + (x + 3) * cell, top + 32 * cell, 8 * cell, cell))
        sweep_x = left + (2 + 44 * phase) * cell
        gradient = QLinearGradient(sweep_x - 3 * cell, top + 23 * cell,
                                   sweep_x + 3 * cell, top + 33 * cell)
        gradient.setColorAt(0, QColor(255, 255, 255, 0))
        gradient.setColorAt(.5, QColor(255, 255, 255, round(200 * (1 - abs(2 * phase - 1)))))
        gradient.setColorAt(1, QColor(255, 255, 255, 0))
        painter.save()
        painter.setClipPath(lenses)
        painter.fillRect(lenses.boundingRect(), gradient)
        painter.restore()
        # A small finishing glint at the outer corner, without a full-screen flash.
        sparkle = max(0., 1 - abs(phase - .78) / .18)
        if sparkle > 0:
            x, y = left + 37 * cell, top + 25 * cell
            radius = cell * (0.5 + sparkle)
            painter.save()
            painter.setPen(QPen(QColor(255, 255, 255, round(240 * sparkle)), 1.6))
            painter.drawLine(QPointF(x - radius, y), QPointF(x + radius, y))
            painter.drawLine(QPointF(x, y - radius), QPointF(x, y + radius))
            painter.restore()
