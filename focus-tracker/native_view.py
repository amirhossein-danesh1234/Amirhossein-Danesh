from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QCursor, QFont
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QToolButton, QVBoxLayout, QWidget)

THEME = {
    "dark": dict(bg="#18181a", panel="#212124", soft="#28282c", ink="#f4f4f6", mute="#a7a7b0", border="#38383d",
                 hover="#333338", accent="#e8e8ec", on="#19191d", accent_hover="#ffffff", hint="#a1affc", floating="#222225"),
    "light": dict(bg="#f7f7f8", panel="#ffffff", soft="#f2f2f4", ink="#222227", mute="#5d5d69", border="#dcdce2",
                  hover="#eeeeF2", accent="#26262e", on="#ffffff", accent_hover="#3b3b46", hint="#4455ad", floating="#ffffff"),
}
BASE = """
QWidget { color:%(ink)s; font-family:'Segoe UI'; font-size:13px; }
QWidget#main, QDialog { background:%(bg)s; }
QFrame#card, QFrame#floatCard { background:%(panel)s; border:1px solid %(border)s; border-radius:17px; }
QFrame#floatCard { background:%(floating)s; border-radius:15px; }
QFrame#modeBar { background:%(soft)s; border:1px solid %(border)s; border-radius:9px; }
QFrame#separator { background:%(border)s; max-height:1px; border:none; }
QLabel { background:transparent; }
QLabel#brand { font-size:17px; font-weight:650; }
QLabel#minutesToday { font-size:21px; font-weight:650; }
QLabel#caption { color:%(mute)s; font-size:12px; }
QLabel#state { color:%(hint)s; font-size:13px; font-weight:600; }
QLabel#clock { font-family:Consolas; font-size:62px; font-weight:600; }
QLabel#floatClock { font-family:Consolas; font-size:27px; font-weight:700; }
QPushButton, QToolButton { background:transparent; border:1px solid transparent; border-radius:8px; padding:7px 10px; }
QPushButton:hover, QToolButton:hover { background:%(hover)s; }
QPushButton:focus, QToolButton:focus, QComboBox:focus, QLineEdit:focus, QSpinBox:focus { border-color:%(hint)s; }
QPushButton:disabled, QToolButton:disabled { color:%(mute)s; }
QPushButton#primary { background:%(accent)s; color:%(on)s; font-weight:650; min-height:24px; }
QPushButton#primary:hover { background:%(accent_hover)s; }
QPushButton#mode:checked, QPushButton#preset:checked { background:%(panel)s; border-color:%(border)s; font-weight:650; }
QPushButton#quiet { border-color:%(border)s; background:%(soft)s; }
QPushButton#stop { background:#bc4050; color:white; font-weight:650; }
QPushButton#stop:hover { background:#d24c5d; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QDateTimeEdit, QTextEdit {
    background:%(panel)s; border:1px solid %(border)s; border-radius:7px; padding:4px 7px; min-height:24px;
}
QMenu { background:%(panel)s; border:1px solid %(border)s; }
QMenu::item { padding:5px 16px; }
QMenu::item:selected { background:%(soft)s; }
"""


def stylesheet(night):
    return BASE % THEME["dark" if night else "light"]


def label(text="", name="", parent=None):
    item = QLabel(text, parent)
    item.setObjectName(name)
    return item


def action(text, callback, name=""):
    item = QPushButton(text)
    item.setObjectName(name)
    item.clicked.connect(callback)
    return item


def line(spacing=8):
    layout = QHBoxLayout()
    layout.setSpacing(spacing)
    return layout


def card(name):
    item = QFrame()
    item.setObjectName(name)
    return item


def middle(widget):
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return widget


def build_window(window, spin):
    window.setObjectName("main")
    window.setMinimumWidth(420)
    window.resize(448, 1)
    window.layout = QVBoxLayout(window)
    window.layout.setContentsMargins(17, 15, 17, 15)
    window.layout.setSpacing(12)

    header = line()
    logo = label()
    logo.setPixmap(window.windowIcon().pixmap(32, 32))
    logo.setFixedSize(32, 32)
    header.addWidget(logo)
    title = label("Focus Tracker", "brand")
    title.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
    header.addWidget(title)
    header.addStretch()
    settings = action("تنظیمات", window.settings)
    settings.setAccessibleName("تنظیمات Focus Tracker")
    header.addWidget(settings)
    window.layout.addLayout(header)

    today_row = line()
    metadata = QVBoxLayout()
    metadata.setSpacing(1)
    metadata.addWidget(label("تمرکز امروز", "caption"))
    window.today = label("00:00:00", "minutesToday")
    window.today.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
    metadata.addWidget(window.today, alignment=Qt.AlignmentFlag.AlignRight)
    today_row.addLayout(metadata)
    today_row.addStretch()
    dash = action("داشبورد", window.dashboard, "quiet")
    today_row.addWidget(dash)
    window.layout.addLayout(today_row)

    session_card = card("card")
    controls = QVBoxLayout(session_card)
    controls.setContentsMargins(13, 12, 13, 13)
    controls.setSpacing(9)
    mode_bar = card("modeBar")
    modes = line(3)
    modes.setContentsMargins(3, 3, 3, 3)
    mode_bar.setLayout(modes)
    window.mode = QComboBox(window)
    window.mode.hide()
    group = QButtonGroup(window)
    window.mode_buttons = []
    for index, (caption, code) in enumerate((("تایمر", "timer"), ("کرنومتر", "stopwatch"))):
        window.mode.addItem(caption, code)
        item = action(caption, lambda checked=False, selected=index: window.mode.setCurrentIndex(selected), "mode")
        item.setCheckable(True)
        item.setChecked(index == 0)
        group.addButton(item)
        modes.addWidget(item, 1)
        window.mode_buttons.append(item)
    controls.addWidget(mode_bar)
    window.mode.currentIndexChanged.connect(window.update_mode)

    window.display = middle(label("00:25:00", "clock"))
    window.display.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
    controls.addWidget(window.display)
    window.state = middle(label("آمادهٔ شروع", "state"))
    controls.addWidget(window.state)

    window.countdown = QWidget()
    countdown = line(4)
    countdown.setContentsMargins(0, 0, 0, 0)
    window.countdown.setLayout(countdown)
    countdown.setDirection(QHBoxLayout.Direction.LeftToRight)
    window.preset_buttons = []
    for value in (25, 45, 60, 90):
        item = action(str(value), lambda checked=False, amount=value: window.quick(amount), "preset")
        item.setCheckable(True)
        item.setToolTip(f"{value} دقیقه")
        countdown.addWidget(item)
        window.preset_buttons.append((value, item))
    countdown.addStretch()
    window.hours, window.minutes = spin(24), spin(59, 25)
    for dial, unit in ((window.hours, "ساعت"), (window.minutes, "دقیقه")):
        dial.setToolTip(unit)
        dial.setAccessibleName(unit)
        dial.setSuffix(" " + unit)
        dial.setMinimumWidth(74)
        dial.valueChanged.connect(window.update_mode)
        countdown.addWidget(dial)
    controls.addWidget(window.countdown)

    transport = line()
    window.primary = action("شروع تمرکز", window.toggle, "primary")
    window.stop_button = action("پایان", window.finish, "stop")
    window.reset_button = action("پاک‌کردن جلسه", window.reset)
    transport.addWidget(window.primary, 1)
    transport.addWidget(window.stop_button)
    transport.addWidget(window.reset_button)
    controls.addLayout(transport)
    window.layout.addWidget(session_card)

    tools = line(4)
    tools.addWidget(action("ثبت دستی", window.manual))
    tools.addWidget(action("ثبت وضعیت", window.daily_checkin))
    tools.addWidget(action("رویداد", window.context_event))
    tools.addStretch()
    tools.addWidget(action("جزئیات جلسه", window.context))
    window.layout.addLayout(tools)
    footer = line(4)
    footer.addWidget(action("مرکز داده و خروجی", window.performance_center, "quiet"))
    footer.addStretch()
    window.sync_status = label("", "caption")
    footer.addWidget(window.sync_status)
    window.layout.addLayout(footer)


class FloatingTimer(QWidget):
    def __init__(self, owner):
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags)
        self.owner = owner
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("Focus Tracker · Timer")
        self.setAccessibleName("تایمر شناور Focus Tracker")
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        self.panel = card("floatCard")
        shell.addWidget(self.panel)
        layout = line(6)
        layout.setContentsMargins(10, 7, 9, 7)
        self.panel.setLayout(layout)
        grip = label("⠿", "caption")
        grip.setToolTip("برای جابه‌جایی بکشید")
        grip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.led = label("●", "state")
        self.led.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.clock = label("00:00:00", "floatClock")
        self.clock.setMinimumWidth(120)
        self.clock.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(grip)
        layout.addWidget(self.led)
        layout.addWidget(self.clock)
        self.pause_button = action("Ⅱ", owner.toggle)
        self.pause_button.setFixedWidth(32)
        layout.addWidget(self.pause_button)
        self.stop_button = action("■", owner.finish, "stop")
        self.stop_button.setFixedWidth(34)
        self.stop_button.setAccessibleName("پایان و ذخیرهٔ جلسه")
        self.stop_button.setToolTip(self.stop_button.accessibleName())
        layout.addWidget(self.stop_button)
        expand = action("↗", owner.activate)
        expand.setFixedWidth(33)
        expand.setAccessibleName("باز کردن پنجرهٔ اصلی")
        expand.setToolTip(expand.accessibleName())
        layout.addWidget(expand)
        self.drag_origin = None
        self.positioned = False

    def reveal(self):
        if not self.positioned:
            self.adjustSize()
            self.ensure_on_screen()
            self.positioned = True
        self.show()
        self.raise_()

    def ensure_on_screen(self):
        saved = self.owner.store.setting("floating_position")
        point = QPoint(*saved) if saved else None
        if point and any(screen.availableGeometry().contains(point + QPoint(self.width() - 12, self.height() - 12))
                         and screen.availableGeometry().contains(point + QPoint(8, 8)) for screen in QApplication.screens()):
            self.move(point)
            return
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        self.move(geo.right() - self.width() - 20, geo.top() + 22)

    def update_state(self, time_text, running, status):
        self.clock.setText(time_text)
        self.led.setText("●" if running else "○")
        self.led.setToolTip(status)
        self.pause_button.setText("Ⅱ" if running else "▶")
        self.pause_button.setAccessibleName("مکث" if running else "ادامه")
        self.pause_button.setToolTip(self.pause_button.accessibleName())

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_origin = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self.drag_origin is not None:
            self.move(event.globalPosition().toPoint() - self.drag_origin)
            event.accept()

    def mouseReleaseEvent(self, event):
        if self.drag_origin is not None:
            self.drag_origin = None
            self.owner.store.set("floating_position", [self.x(), self.y()])
            event.accept()

    def closeEvent(self, event):
        event.ignore()
        self.owner.activate()
