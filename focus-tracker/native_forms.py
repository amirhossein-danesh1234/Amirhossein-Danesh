from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QScrollArea, QTextEdit, QVBoxLayout, QWidget)

from native_view import action
from performance import FORM_FIELDS


class OptionalForm:
    def __init__(self, definition, layout, values):
        self.items = {}
        for key, spec in definition.items():
            previous = values.get(key)
            kind = spec["type"]
            if kind in ("score", "choice"):
                widget = QComboBox()
                widget.addItem("انتخاب نشده", None)
                options = spec.get("choices") or {i: str(i) for i in range(1, 6)}
                for value, name in options.items():
                    widget.addItem(name, value)
                widget.setCurrentIndex(max(0, widget.findData(previous)))
                getter = widget.currentData
            elif kind in ("number", "integer"):
                widget = QLineEdit(str(previous) if previous is not None else "")
                widget.setPlaceholderText("اختیاری")
                widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                getter = widget.text
            elif kind == "datetime":
                widget = QLineEdit()
                widget.setPlaceholderText("YYYY-MM-DD HH:MM")
                widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                if previous is not None:
                    from core import TEHRAN
                    from datetime import datetime
                    widget.setText(datetime.fromtimestamp(previous, TEHRAN).strftime("%Y-%m-%d %H:%M"))
                getter = widget.text
            elif kind == "textarea":
                widget = QTextEdit(previous or "")
                widget.setFixedHeight(58)
                getter = widget.toPlainText
            else:
                widget = QLineEdit(previous or "")
                getter = widget.text
            self.items[key] = getter
            layout.addRow(spec["label"], widget)

    def value(self):
        return {key: getter() for key, getter in self.items.items()}


def observation(owner, form, title, values=None, categories=None, on_save=None):
    dialog = QDialog(owner if owner.isVisible() and not owner.isMinimized() else owner.floating)
    dialog.setWindowTitle(title)
    dialog.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    dialog.setStyleSheet(owner.styleSheet())
    dialog.setMinimumWidth(390)
    layout = QVBoxLayout(dialog)
    description = QLabel("هر فیلد اختیاری است. می‌توانید ثبت را رد کنید." if form != "event" else "زمان رویداد هنگام ثبت ذخیره می‌شود.")
    description.setObjectName("caption")
    layout.addWidget(description)
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QScrollArea.Shape.NoFrame)
    fields = QWidget()
    fields.setObjectName("main")
    controls = QFormLayout(fields)
    if categories:
        category = QComboBox()
        for row in categories:
            category.addItem(row["name"], row["id"])
        controls.addRow("دستهٔ رویداد", category)
    else:
        category = None
    definition = FORM_FIELDS[form]
    if form == "pre":
        quick = ("energy", "mood", "mental_clarity", "fatigue", "notes")
        definition = {**{key: definition[key] for key in quick}, **definition}
    form_fields = OptionalForm(definition, controls, values or {})
    area.setWidget(fields)
    layout.addWidget(area)
    buttons = QHBoxLayout()
    buttons.addWidget(action("ذخیره", lambda: save(), "primary"), 1)
    buttons.addWidget(action("رد کردن", dialog.reject))
    layout.addLayout(buttons)
    dialog.resize(425, 570 if len(definition) > 10 else 330)
    pending = {}

    def save():
        pending.update(fields=form_fields.value())
        if category:
            pending["category_id"] = category.currentData()
        if on_save:
            try:
                on_save(pending)
            except (ValueError, TypeError) as exc:
                owner.error(exc)
                return
        dialog.accept()

    return pending if dialog.exec() else None
