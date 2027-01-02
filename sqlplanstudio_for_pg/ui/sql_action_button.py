"""Consistent frames and content alignment for the SQL split buttons."""
from PySide6.QtCore import QRect,QRectF,Qt
from PySide6.QtGui import QColor,QIcon,QPainter,QPainterPath,QPen
from PySide6.QtWidgets import QStyle,QStyleOptionToolButton,QToolButton

from common.ui_theme import theme_color


def neutral_action_surface(colors):
    header=QColor(colors['header'])
    surface=header.lighter(125) if header.lightness()<128 else QColor(colors['panel'])
    border=QColor(colors['button_border'])
    if surface.lightness()>160:
        border=border.darker(110)
    return surface,border


class SqlActionButton(QToolButton):
    """Retain native split-menu input/accessibility, draw both faces identically."""
    def __init__(self,parent=None,*,primary=False):
        super().__init__(parent)
        self._primary=primary

    def paintEvent(self,event):
        option=QStyleOptionToolButton()
        self.initStyleOption(option)
        hovered=bool(option.state & QStyle.StateFlag.State_MouseOver)
        pressed=self.isDown()
        if self._primary:
            background=QColor(theme_color('active' if pressed else 'accent'))
            if hovered and not pressed:
                background=background.lighter(110)
            border=QColor(theme_color('accent'))
            foreground=QColor(theme_color('on_active'))
        else:
            background,border=neutral_action_surface({role:theme_color(role)
                for role in ('header','panel','button_border')})
            if pressed:
                background=QColor(theme_color('hover'))
            if hovered or self.hasFocus():
                border=QColor(theme_color('accent'))
            foreground=QColor(theme_color('text'))
        if not self.isEnabled():
            background=QColor(theme_color('disabled'))
            border=QColor(theme_color('border'))
            foreground=QColor(theme_color('disabled_text'))
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # A solid accent face looks larger than an outline of the same size.
        # Keep equal hit areas, optically inset the primary face by 1px vertically.
        vertical_inset=1 if self._primary else 0
        painter.setPen(QPen(border,1))
        painter.setBrush(background)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5,.5+vertical_inset,-.5,-.5-vertical_inset),5,5)
        menu_width=22 if self.menu() is not None else 0
        if menu_width:
            x=self.width()-menu_width
            divider=QColor(foreground if self._primary else border)
            if self._primary:
                divider.setAlpha(65)
            painter.setPen(QPen(divider,1))
            painter.drawLine(x,5,x,self.height()-6)
            center=x+menu_width/2
            y=self.height()/2
            arrow=QPainterPath()
            arrow.moveTo(center-3,y-1)
            arrow.lineTo(center,y+2)
            arrow.lineTo(center+3,y-1)
            painter.setPen(QPen(foreground,1.5,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(arrow)
        font=self.font()
        font.setBold(True)
        painter.setFont(font)
        metrics=painter.fontMetrics()
        content=QRect(12,1,max(0,self.width()-menu_width-24),self.height()-2)
        icon_width=self.iconSize().width() if not self.icon().isNull() else 0
        gap=6 if icon_width else 0
        text=metrics.elidedText(self.text(),Qt.TextElideMode.ElideRight,max(0,content.width()-icon_width-gap))
        width=icon_width+gap+metrics.horizontalAdvance(text)
        left=content.left()+max(0,(content.width()-width)//2)
        painter.setClipRect(content)
        if icon_width:
            icon_rect=QRect(left,(self.height()-self.iconSize().height())//2,
                            icon_width,self.iconSize().height())
            self.icon().paint(painter,icon_rect,Qt.AlignmentFlag.AlignCenter,
                              QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled)
        painter.setPen(foreground)
        painter.drawText(QRect(left+icon_width+gap,content.top(),max(0,content.right()-left-icon_width-gap+1),content.height()),
                         Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,text)
