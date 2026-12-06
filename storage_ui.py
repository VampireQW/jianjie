"""统一存储设置与启动迁移进度。"""
import os
import threading

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton

import common as C
import glass_ui as G
import storage
from widgets import CardDialog


class StorageDialog(CardDialog):
    def __init__(self, settings, parent=None, theme=None):
        resolved_theme = theme or (settings.get("theme", "light") if isinstance(settings, dict) else "light")
        super().__init__("存", "存储位置", parent=parent, theme=resolved_theme)
        self.setFixedWidth(600)
        self.paths = {}
        self._title_labels = []
        self._note_labels = []
        locations = (("save_dir", "截图、长截图、GIF 与录屏", C.output_dir(False),
                      "成品直接保存到所选文件夹"),
                     ("data_dir", "应用数据", C.data_dir(),
                      "任务清单、设置、快记、文件索引与投屏组件"),
                     ("receive_dir", "收到的互传文件", C.transfers_dir(False),
                      "图片和文件自动保留，关闭软件后仍可查看"))
        for key, title, path, description in locations:
            label = QLabel(title, self.body)
            self._title_labels.append(label)
            self.content_lay.addWidget(label)
            row = QHBoxLayout()
            field = QLineEdit(path, self.body)
            field.setReadOnly(True)
            field.setAccessibleName(title + "位置")
            field.setToolTip(path)
            row.addWidget(field, 1)
            open_button = QPushButton("打开", self.body)
            open_button.setCursor(Qt.PointingHandCursor)
            open_button.clicked.connect(lambda _=False, f=field: self.open_directory(f.text()))
            row.addWidget(open_button)
            choose = QPushButton("更改", self.body)
            choose.setCursor(Qt.PointingHandCursor)
            choose.clicked.connect(lambda _=False, f=field, t=title: self.choose_directory(f, t))
            row.addWidget(choose)
            self.content_lay.addLayout(row)
            note = QLabel(description, self.body)
            self._note_labels.append(note)
            self.content_lay.addWidget(note)
            self.paths[key] = field
        self._behavior_lbl = QLabel("Enter / 对号：复制到剪贴板　　下载：保存文件", self.body)
        self.content_lay.addWidget(self._behavior_lbl)
        self._migrate_note = QLabel("更改位置会自动迁移历史数据，并重新启动简截。", self.body)
        self.content_lay.addWidget(self._migrate_note)
        self.error = QLabel(self.body)
        self.error.setWordWrap(True)
        self.error.hide()
        self.content_lay.addWidget(self.error)
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("取消", self.body)
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存", self.body)
        save.setObjectName("primary")
        save.clicked.connect(self.accept)
        for button in (cancel, save):
            button.setCursor(Qt.PointingHandCursor)
            row.addWidget(button)
        self.content_lay.addLayout(row)
        self.apply_theme(self._theme)

    def apply_theme(self, theme="dark"):
        super().apply_theme(theme)
        if not hasattr(self, "paths"):
            return
        t = G.tokens(self._theme)
        is_dark = t["is_dark"]
        for lbl in self._title_labels:
            lbl.setStyleSheet(f"color:{t['tx']};font-size:13px;font-weight:600;margin-top:8px;background:transparent;")
        field_qss = (
            f"background:{t['input_bg_css']};color:{t['tx']};"
            f"border:1px solid {t['input_border_css']};border-radius:8px;padding:8px 10px;font-size:12px;"
        )
        for field in self.paths.values():
            field.setStyleSheet(field_qss)
        for note in self._note_labels:
            note.setStyleSheet(f"color:{t['tx2']};font-size:11px;background:transparent;")
        self._behavior_lbl.setStyleSheet(f"color:{t['tx2']};font-size:12px;margin-top:10px;background:transparent;")
        self._migrate_note.setStyleSheet(f"color:{t['tx3']};font-size:11px;margin-top:2px;background:transparent;")
        self.error.setStyleSheet(f"color:{'#fb7185' if is_dark else '#dc2626'};font-size:12px;background:transparent;")

    def choose_directory(self, field, title):
        path = QFileDialog.getExistingDirectory(self, "选择" + title + "的位置", field.text())
        if path:
            field.setText(path)
            field.setToolTip(path)

    def open_directory(self, path):
        try:
            if not os.path.isdir(path):
                raise OSError("该目录尚未创建；首次保存文件时会自动创建")
            os.startfile(path)
        except OSError as error:
            self.error.setText(str(error))
            self.error.show()

    def values(self):
        return {**{key: field.text() for key, field in self.paths.items()},
                "storage_layout": 2}


def migrate_on_startup():
    while True:
        try:
            if not storage.pending_change():
                settings = C.load_settings()
                changes = {}
                output_sources = []
                transfer_source = None
                if storage.needs_brand_migration():
                    directory = storage.bootstrap_dir()
                    os.makedirs(directory, exist_ok=True)
                    changes["data_dir"] = directory
                    # 旧默认数据目录内部的保存、接收目录跟随迁移，不留下失效路径。
                    for key, path in (("save_dir", C.output_dir(False)),
                                      ("receive_dir", C.transfers_dir(False))):
                        if storage.nested_paths(C.data_dir(), path):
                            relative = os.path.relpath(path, C.data_dir())
                            if relative == os.pardir or relative.startswith(os.pardir + os.sep):
                                continue
                            relocated = os.path.join(directory, relative)
                            os.makedirs(relocated, exist_ok=True)
                            changes[key] = relocated
                            if key == "save_dir":
                                output_sources = C.historical_output_dirs()
                            else:
                                transfer_source = path
                if settings.get("storage_layout") != 2:
                    # 升级时自动找回旧分类目录里的成品；不创建“新建”文件夹。
                    if "save_dir" not in changes:
                        changes["save_dir"] = C.output_dir()
                    changes["storage_layout"] = 2
                    output_sources = C.historical_output_dirs()
                    transfer_source = C.transfers_dir(False)
                if not changes:
                    storage.adopt_locator()
                    storage.retire_legacy_bootstrap()
                    C.refresh_data_paths()
                    return
                storage.prepare_change(settings, changes, output_sources, transfer_source)
        except OSError as error:
            _migration_failed(error)
            C.refresh_data_paths()
            return
        if not _apply_pending_with_dialog():
            return


def _migration_failed(error):
    theme = C.load_settings().get("theme", "light")
    failure = CardDialog("存", "存储迁移未完成", theme=theme)
    failure.setFixedWidth(460)
    text = QLabel("原文件仍保留在原位置。\n" + str(error), failure.body)
    text.setWordWrap(True)
    failure.content_lay.addWidget(text)
    button = QPushButton("使用原位置", failure.body)
    button.setObjectName("primary")
    button.setCursor(Qt.PointingHandCursor)
    button.clicked.connect(failure.accept)
    failure.content_lay.addWidget(button)
    failure.exec()


def _apply_pending_with_dialog():
    theme = C.load_settings().get("theme", "light")
    t = G.tokens(theme)
    dialog = CardDialog("存", "正在整理存储位置", theme=theme)
    dialog.setFixedWidth(420)
    message = QLabel("正在准备迁移…", dialog.body)
    message.setWordWrap(True)
    message.setStyleSheet(f"color:{t['tx2']};font-size:12px;padding:12px 0;background:transparent;")
    dialog.content_lay.addWidget(message)
    # 迁移期间不允许关闭窗口或重复启动业务。
    from PySide6.QtWidgets import QToolButton
    for button in dialog.head.findChildren(QToolButton):
        button.hide()
    dialog.reject = lambda: None
    result = {"done": False, "message": "正在准备迁移…", "error": None}

    def run():
        try:
            storage.apply_pending(lambda text: result.update(message=text))
        except Exception as error:
            result["error"] = str(error)
        finally:
            result["done"] = True

    timer = QTimer(dialog)
    timer.setInterval(120)

    def tick():
        message.setText(result["message"])
        if result["done"]:
            timer.stop()
            dialog.accept()

    timer.timeout.connect(tick)
    threading.Thread(target=run, name="JianJieStorageMigration", daemon=True).start()
    timer.start()
    dialog.exec()
    if result["error"]:
        # 保留原位置与迁移计划；下一次可重试，绝不展示一套空任务。
        _migration_failed(result["error"])
    C.refresh_data_paths()
    return result["error"] is None
