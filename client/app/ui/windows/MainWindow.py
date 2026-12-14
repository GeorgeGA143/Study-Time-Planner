from datetime import date
from pathlib import Path

from app.core.app_state import AppState
from app.core.constants import (
    ALWAYS_EDITABLE,
    APP_DIR,
    AUTH_LEVEL,
    DAYS,
    WEEK_PARITY,
)
from app.core.settings import settings
from app.database.service import ScheduleService, current_mark_week
from app.managers.auth_manager import auth_manager
from app.managers.theme_manager import Theme
from app.ui.widgets.DayWidget import DayWidget
from app.ui.widgets.GroupPanel import GroupPanel
from app.ui.widgets.minor import Button, Frame, HBox, Label, VBox
from app.ui.widgets.SettingsMenu import SettingsMenu
from app.utility.awaiter import LoadingOverlay
from app.utility.time import get_parity
from PyQt6.QtCore import QSize, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStyledItemDelegate,
    QTabBar,
    QWidget,
)


class MainWindow(QMainWindow):
    refreshRequested = pyqtSignal()

    def __init__(
        self, service: ScheduleService,
        load_for: AUTH_LEVEL, username = "\r",
    ):
        super().__init__()
        self.owner = False
        self.service = service
        self.state = AppState()
        self.role = load_for
        self.busy = False
        # The SQLite cache contains both offline and remote schedules.  A
        # window must show only the data allowed for the active role.
        self._visible_schedule_ids: list[str] = []

        self.setObjectName("main")
        Theme.set_thematic("main", self)

        self.loading = LoadingOverlay(self)
        self.schedule_tabs = QTabBar()
        self.group_list = QListWidget()
        self.day_tabs = QTabBar()
        self.group_control = GroupPanel(self.state)

        self.day_widget = DayWidget(
            load_for == AUTH_LEVEL.ADMIN,
            mark=load_for in (AUTH_LEVEL.NONE, AUTH_LEVEL.USER),
        )

        self.parity_selector = QComboBox()
        self.parity_selector.addItems(["Все недели", "Числитель", "Знаменатель"])
        self.parity_selector.setObjectName("parity")
        self.parity_selector.setItemDelegate(QStyledItemDelegate())
        self.parity_selector.setToolTip("Четность недели")

        self.refresh_button = Button("", self._on_refresh_clicked, "refresh")
        self.refresh_button.setIconSize(QSize(32, 32))
        Theme.implant("refresh", self.refresh_button)
        self.refresh_button.setToolTip("Обновить с сервера")
        self.refresh_button.setVisible(load_for in (AUTH_LEVEL.USER, AUTH_LEVEL.ADMIN))

        self.save_button = Button("", self._save_request, "save")
        self.save_button.setIconSize(QSize(32, 32))
        Theme.implant("save", self.save_button)
        self.save_button.setToolTip("Сохранить изменения")

        self.theme_style = Button('', name="theme")
        self.theme_style.setCheckable(True)
        self.theme_style.toggled.connect(self._switch_theme_mode)
        self.theme_style.setIconSize(QSize(32, 32))
        if settings.dark_bit:
            self.theme_style.setChecked(settings.dark_bit)
        else:
            self._switch_theme_mode(False)

        settings_btn = Button(
            "", self._show_settings,
            "settings",
        )
        settings_btn.setIconSize(QSize(32, 32))
        Theme.implant("settings", settings_btn)
        settings_btn.setToolTip("Настройки")

        self.greeting = Label(f"Добро пожаловать {username}!", "greeting")
        topper = Frame(HBox(
            self.greeting,
            self.parity_selector,
            self.refresh_button,
            self.save_button,
            self.theme_style,
            settings_btn,
            stretches=[0, (1, 0), 0, 0, 0]
        ), name="topper")

        self.group_list.setObjectName("groups")
        self.schedule_tabs.setObjectName("schedules")
        self.day_tabs.setObjectName("days")

        left_w = QWidget()
        left_w.setMaximumWidth(340)
        VBox(
            self.schedule_tabs,
            self.group_list,
            self.group_control,
            parent=left_w,
        ).padding(0, 0, 0, 0).setSpacing(0)

        right_w = QWidget()
        VBox(
            self.day_tabs, self.day_widget, parent=right_w
        ).padding(0, 0, 0, 0).setSpacing(0)

        downer = QWidget()
        HBox(
            left_w, right_w, parent=downer, stretches=[1, 2]
        ).padding(0, 0, 0, 0).setSpacing(20)

        central = QWidget()
        VBox(topper, downer, parent=central).padding(30, 20, 30, 30).setSpacing(20)

        self.setCentralWidget(central)

        self.setWindowTitle("Study Time Planner")
        self.resize(1300, 950)

        self._wire_signals()
        self._allow_close = False
        self._sync_for_close = False
        self._sync_for_save = False
        self._sync_for_logout = False
        self._in_close_event = False
        self._cleaned_up = False
        self._mark_week = current_mark_week()
        self._mark_week_timer = QTimer(self)
        self._mark_week_timer.setInterval(30_000)
        self._mark_week_timer.timeout.connect(self._check_mark_week)
        if self.role in (AUTH_LEVEL.NONE, AUTH_LEVEL.USER):
            self._mark_week_timer.start()
        self._load_initial_data()

        self.schedule_tabs.setUsesScrollButtons(False)
        self._set_editable_schedule()

    def resizeEvent(self, a0) -> None:
        super().resizeEvent(a0)
        self.loading.resize(self.size())

    def cleanup(self) -> None:
        if self._cleaned_up:
            return
        self._cleaned_up = True
        self._mark_week_timer.stop()
        for signal, slot in (
            (self.service.lessonsChanged, self._on_lessons_changed),
            (self.service.groupsChanged, self._reload_group_list),
            (self.service.saveFailed, self._show_save_error),
            (self.service.markRequestFailed, self._show_mark_error),
            (self.service.lessonSaved, self._autosave_if_local_lesson),
            (self.service.syncFinished, self._on_sync_finished),
            (self.service.lessonsChanged, self._autosave_if_local_group),
            (self.service.groupsChanged, self._autosave_if_local_schedule),
        ):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass

    def _wire_signals(self):
        self.schedule_tabs.currentChanged.connect(self._on_schedule_tab_changed)
        self.group_list.currentItemChanged.connect(self._on_group_selected)
        self.day_tabs.currentChanged.connect(self._on_day_tab_changed)
        self.parity_selector.currentIndexChanged.connect(self._on_parity_changed)

        self.state.groupChanged.connect(self._refresh)
        self.state.dayChanged.connect(self._refresh)
        self.state.parityChanged.connect(self._refresh)

        self.service.lessonsChanged.connect(self._on_lessons_changed)
        self.service.groupsChanged.connect(self._reload_group_list)
        self.service.saveFailed.connect(self._show_save_error)
        self.service.markRequestFailed.connect(self._show_mark_error)
        self.service.lessonSaved.connect(self._autosave_if_local_lesson)
        self.service.syncFinished.connect(self._on_sync_finished)
        self.service.lessonsChanged.connect(self._autosave_if_local_group)
        self.service.groupsChanged.connect(self._autosave_if_local_schedule)

        self.day_widget.lessonMarked.connect(
            lambda id: self._mark_lesson(id)
        )
        self.day_widget.lessonFieldEdited.connect(
            lambda id, field, value: self.service.update_lesson_field(id, field, value)
        )
        self.day_widget.lessonDeleteRequest.connect(
            lambda id: self.service.delete_lesson(id, self.state.group_id, self.state.day)
        )
        self.day_widget.lessonAddRequest.connect(
            lambda: self.service.add_lesson(self.state.group_id, self.state.day)
        )
        self.group_control.groupAddRequest.connect(
            lambda name: self.service.add_group(self.state.schedule_id, name)
        )
        self.group_control.groupRenameRequest.connect(
            lambda name: self.service.rename_group(
                self.state.schedule_id,
                self.state.group_id,
                name,
            )
        )
        self.group_control.groupDeleteRequest.connect(
            lambda: self.service.delete_group(
                self.state.group_id, self.state.schedule_id
            )
        )

    def _load_initial_data(self):
        self.schedule_tabs.blockSignals(True)
        for index, schedule in enumerate(self._schedules_for_view()):
            self.schedule_tabs.addTab(schedule.name)
            self.schedule_tabs.setTabData(index, schedule.id)

        self.schedule_tabs.blockSignals(False)

        self.day_tabs.blockSignals(True)
        for i, day in enumerate(DAYS):
            self.day_tabs.addTab(day[1])
            self.day_tabs.setTabData(i, day[0])
        self.day_tabs.blockSignals(False)

        self._hide_weekend_days(False)

        if self.schedule_tabs.count() > 0:
            self.schedule_tabs.blockSignals(True)
            self.schedule_tabs.setCurrentIndex(0)
            self.schedule_tabs.blockSignals(False)
            self._on_schedule_tab_changed(0)
        if self.day_tabs.count() > 0:
            today = date.today().weekday()
            selected_day = today
            if not self.day_tabs.isTabVisible(selected_day):
                selected_day = self._first_visible_day_index()
            if selected_day >= 0:
                self.day_tabs.blockSignals(True)
                self.day_tabs.setCurrentIndex(selected_day)
                self.day_tabs.blockSignals(False)
                self._on_day_tab_changed(selected_day)

    def _schedules_for_view(self):
        schedules_by_id = {s.id: s for s in self.service.schedules.list_all()}
        return [
            schedules_by_id[schedule_id]
            for schedule_id in self._visible_schedule_ids
            if schedule_id in schedules_by_id
        ]

    def reload_data(self, schedule_ids: list[str] | None = None):
        if schedule_ids is not None:
            self._visible_schedule_ids = list(dict.fromkeys(
                str(schedule_id) for schedule_id in schedule_ids
            ))
        current_id = self.schedule_tabs.tabData(self.schedule_tabs.currentIndex())
        self.schedule_tabs.blockSignals(True)
        while self.schedule_tabs.count():
            self.schedule_tabs.removeTab(self.schedule_tabs.count() - 1)
        for index, schedule in enumerate(self._schedules_for_view()):
            self.schedule_tabs.addTab(schedule.name)
            self.schedule_tabs.setTabData(index, schedule.id)
        self.schedule_tabs.blockSignals(False)

        self._set_editable_schedule()

        if self.schedule_tabs.count() == 0:
            self.state.set_schedule(None)
            self.state.set_group(None)
            self.group_list.clear()
            self.day_widget.set_editable(False)
            self.day_widget.update_data([])
            self._set_editable_schedule()
            return

        ids = [self.schedule_tabs.tabData(i) for i in range(self.schedule_tabs.count())]
        if current_id in ids:
            selected_id = current_id
        else:
            selected_id = next(
                (schedule_id for schedule_id in self._visible_schedule_ids if schedule_id in ids),
                ids[0],
            )

        index = ids.index(selected_id)
        self.schedule_tabs.blockSignals(True)
        self.schedule_tabs.setCurrentIndex(index)
        self.schedule_tabs.blockSignals(False)
        self._on_schedule_tab_changed(index)

    def set_busy(self, busy: bool):
        self.busy = busy
        if self.busy:
            self.loading.start_loading()
        else:
            self.loading.stop_loading()

    # slots
    def _on_schedule_tab_changed(self, index: int):
        schedule_id = self.schedule_tabs.tabData(index)
        self.state.set_schedule(schedule_id)
        self._reload_group_list(schedule_id)

    def _apply_default_parity(self, group_id: str | None):
        if self.role != AUTH_LEVEL.USER or not group_id:
            return
        group = self.service.groups.get(group_id)
        if group is None:
            return
        parity_index = int(bool(group.has_week_parity)) << int(bool(get_parity()))
        parity_key = WEEK_PARITY[parity_index][0]
        self.parity_selector.blockSignals(True)
        self.parity_selector.setCurrentIndex(parity_index)
        self.parity_selector.blockSignals(False)
        self.state.set_parity(parity_key)

    def _on_group_selected(self, current: QListWidgetItem | None, previous):
        if current is None:
            return
        self._flush_pending_edits()
        group_id = current.data(256)  # Qt.ItemDataRole.UserRole
        self.state.set_group(group_id)
        self._apply_default_parity(group_id)
        self.day_widget.set_editable(
            self.state.schedule_id == ALWAYS_EDITABLE
            or self.role == AUTH_LEVEL.ADMIN
        )
        self._refresh()

    def _on_day_tab_changed(self, index: int):
        self._flush_pending_edits()
        day = self.day_tabs.tabData(index)
        self.state.set_day(day)
        self._refresh()

    def _on_parity_changed(self, index: int):
        self._flush_pending_edits()
        parity = WEEK_PARITY[index][0]
        self.state.set_parity(parity)

    def _flush_pending_edits(self):
        w = self.focusWidget()
        if w is not None:
            w.clearFocus()

    def _refresh(self, *_):
        can_mark = self.role == AUTH_LEVEL.USER or (
            self.role == AUTH_LEVEL.NONE
            and self.state.schedule_id == ALWAYS_EDITABLE
        )
        self.day_widget.set_marking_enabled(can_mark)
        if not self.state.group_id:
            self.day_widget.update_data([])
            return
        lessons = self.service.lessons.list_for_week(
            self.state.group_id, self.state.day, self.state.parity
        )
        self.day_widget.update_data(lessons)

    def _on_lessons_changed(self, group_id: str, day: str):
        if group_id == self.state.group_id and day == self.state.day:
            self._refresh()

    def _reload_group_list(self, schedule_id: str | None = None):
        schedule_id = schedule_id or self.state.schedule_id
        previous_group_id = self.state.group_id
        self.group_list.blockSignals(True)
        self.group_list.clear()
        selected_row = 0
        if schedule_id is not None:
            for index, g in enumerate(self.service.groups.list_for_schedule(schedule_id)):
                item = QListWidgetItem(g.name)
                item.setData(256, g.id)
                self.group_list.addItem(item)
                if g.id == previous_group_id:
                    selected_row = index
        self.group_list.blockSignals(False)

        if self.group_list.count() > 0:
            self.group_list.setCurrentRow(selected_row)
            if self.state.group_id != self.group_list.item(selected_row).data(256):
                self._on_group_selected(self.group_list.item(selected_row), None)
        else:
            self.state.set_group(None)
            self.day_widget.set_editable(False)
            self.day_widget.update_data([])

        self._set_editable_schedule()
    
    def _set_editable_schedule(self):
        can_manage_groups = self.state.schedule_id is not None and (
            self.role == AUTH_LEVEL.ADMIN
            or self.state.schedule_id == ALWAYS_EDITABLE
        )
        self.group_control.setVisible(can_manage_groups)

    def _on_refresh_clicked(self, _checked: bool = False):
        if (
            self.busy
            or self._sync_for_save
            or self._sync_for_close
            or self._sync_for_logout
            or self.service.is_pushing()
        ):
            return
        self._flush_pending_edits()
        self.refreshRequested.emit()

    def _save_request(self, _):
        if (
            self._sync_for_save
            or self._sync_for_close
            or self._sync_for_logout
            or self.service.is_pushing()
        ):
            return
        self._flush_pending_edits()
        local_role = self.role in (AUTH_LEVEL.NONE, AUTH_LEVEL.USER)
        if local_role and not self._save_local_schedule():
            return
        if self.role == AUTH_LEVEL.ADMIN and self.service.has_any_unsynced():
            self._sync_for_save = True
            self.set_busy(True)
            self.setEnabled(False)
            self.service.push_all_to_server()
        else:
            QMessageBox.information(
                self,
                "Сохранение",
                "Локальное расписание сохранено." if local_role else "Нет изменений для сохранения.",
            )

    def _switch_theme_mode(self, is_dark: bool):
        settings.dark_bit = is_dark
        Theme.implant("dark-theme" if is_dark else "light-theme", self.theme_style)
        self.theme_style.setToolTip(f"{'Тёмный' if is_dark else 'Светлый'} режим")
        Theme.update()

    def _mark_lesson(self, lesson_id: str):
        if self.role not in (AUTH_LEVEL.NONE, AUTH_LEVEL.USER):
            return
        self.service.mark_lesson(
            self.state.group_id,
            self.state.day,
            lesson_id,
            self.role,
        )

    def _check_mark_week(self):
        week = current_mark_week()
        if week == self._mark_week:
            return
        self._mark_week = week
        if not self.service.reset_local_marks():
            return
        self._refresh()
        path = Path(settings.schedule_json_path).expanduser()
        if not path.is_absolute():
            path = APP_DIR / path
        try:
            self.service.save_local_schedule_json(path)
        except Exception as e:
            QMessageBox.warning(
                self,
                "Ошибка сброса отметок",
                f"Не удалось сохранить локальное расписание после сброса отметок: {e}",
            )

    def _select_local_path(self):
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить локальное расписание",
            str(settings.schedule_json_path),
            "JSON-файлы (*.json)",
        )
        if not selected:
            return None
        selected_path = Path(selected).expanduser()

        if not selected_path.is_absolute():
            selected_path = APP_DIR / selected_path
        if selected_path.suffix != ".json":
            if selected_path.name in {"", ".", ".."}:
                selected_path = selected_path / "schedule.json"
            else:
                selected_path = selected_path.with_suffix(".json")

        settings.schedule_json_path = str(selected_path)
        return selected_path

    def _schedule_json_path(self) -> Path | None:
        key = "data/schedule_json_path"
        configured_path = settings.schedule_json_path if settings.contains(key) else ""
        if str(configured_path).strip():
            selected_path = Path(configured_path).expanduser()
        else:
            selected_path = self._select_local_path()

        return selected_path

    def _save_local_schedule(self) -> bool:
        self._check_mark_week()
        path = self._schedule_json_path()
        # print("_save_local_schedule" ,path)
        if path is None:
            return False
        try:
            self.service.save_local_schedule_json(path)
        except Exception as e:
            new_path = self._select_local_path()
            if new_path:
                return self._save_local_schedule()
            QMessageBox.warning(
                self,
                "Ошибка сохранения",
                f"Не удалось сохранить локальное расписание: {e}",
            )
            return False
        return True

    def _autosave_if_local_schedule(self, schedule_id: str):
        if (
            self.role in (AUTH_LEVEL.NONE, AUTH_LEVEL.USER)
            and not self._in_close_event
            and schedule_id == ALWAYS_EDITABLE
        ):
            self._save_local_schedule()

    def _autosave_if_local_group(self, group_id: str, _day: str):
        if (
            self.role in (AUTH_LEVEL.NONE, AUTH_LEVEL.USER)
            and not self._in_close_event
            and self.service.is_local_group(group_id)
        ):
            self._save_local_schedule()

    def _autosave_if_local_lesson(self, lesson_id: str):
        if (
            self.role in (AUTH_LEVEL.NONE, AUTH_LEVEL.USER)
            and not self._in_close_event
            and self.service.is_local_lesson(lesson_id)
        ):
            self._save_local_schedule()

    def _on_sync_finished(self, success: bool, message: str):
        self.set_busy(False)
        self.setEnabled(True)
        suppress_conflict_alert = (
            not success
            and getattr(self.service, "last_push_conflicts_only", False)
            and self.service.receivers(self.service.conflictsDetected) > 0
        )
        if self._sync_for_logout:
            self._sync_for_logout = False
            if success:
                auth_manager.logout()
            elif not suppress_conflict_alert:
                QMessageBox.warning(
                    self, "Ошибка сохранения", f"Не удалось сохранить изменения: {message}"
                )
            return

        if self._sync_for_close:
            self._sync_for_close = False
            if success:
                self._allow_close = True
                self.close()
            elif not suppress_conflict_alert:
                QMessageBox.warning(
                    self, "Ошибка сохранения", f"Не удалось сохранить изменения: {message}"
                )
            return

        if self._sync_for_save:
            self._sync_for_save = False
            self.setEnabled(True)

        if success:
            QMessageBox.information(self, "Сохранение", message)
        elif not suppress_conflict_alert:
            QMessageBox.warning(
                self, "Ошибка сохранения", f"Не удалось сохранить изменения: {message}"
            )

    def _show_save_error(self, lesson_id: str, error: str):
        self.set_busy(False)
        QMessageBox.warning(
            self, "Ошибка сохранения", f"Не удалось сохранить изменения: {error}"
        )

    def _show_mark_error(self, error: str):
        QMessageBox.warning(self, "Ошибка отправки отметки", error)

    def _show_settings(self, _):
        dialog = SettingsMenu(self.role)
        dialog.usernameChanged.connect(self._on_username_changed)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            settings_data = dialog.collect()
            settings.weekend_hide = settings_data["weekend_hide"]
            self._hide_weekend_days()

            Theme.add(settings_data["theme"]["theme_path"])
            settings.theme = settings_data["theme"]["selected"]
            Theme.update()
            Theme.delete(settings_data["theme"]["delete_list"])
        elif dialog.logout_requested:
            self._request_logout()

    def _request_logout(self):
        if (
            self._sync_for_save
            or self._sync_for_close
            or self._sync_for_logout
            or self.service.is_pushing()
        ):
            return
        self._flush_pending_edits()
        if (
            self.role in (AUTH_LEVEL.NONE, AUTH_LEVEL.USER)
            and not self._save_local_schedule()
        ):
            return
        if self.role == AUTH_LEVEL.ADMIN and self.service.has_any_unsynced():
            reply = QMessageBox.question(
                self,
                "Несохранённые изменения",
                "Сохранить изменения перед выходом?",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel,
            )
            if reply == QMessageBox.StandardButton.Cancel:
                return
            if reply == QMessageBox.StandardButton.Yes:
                self._sync_for_logout = True
                self.set_busy(True)
                self.setEnabled(False)
                self.service.push_all_to_server()
                return
            self.service.clear_server_cache()
        auth_manager.logout()

    def _on_username_changed(self, new_username: str):
        self.greeting.setText(f"Добро пожаловать {new_username}!")

    def _first_visible_day_index(self) -> int:
        for i in range(self.day_tabs.count()):
            if self.day_tabs.isTabVisible(i):
                return i
        return -1

    def _hide_weekend_days(self, force_update: bool = True):
        to_hide: dict[str, bool] = settings.weekend_hide

        if to_hide:
            for i in range(self.day_tabs.count()):
                day_key = self.day_tabs.tabData(i)

                if day_key in to_hide:
                    should_hide = to_hide.get(day_key, False)
                    self.day_tabs.setTabVisible(i, not should_hide)

            if force_update:
                index = self.day_tabs.currentIndex()
                if index < 0 or not self.day_tabs.isTabVisible(index):
                    fallback = self._first_visible_day_index()
                    if fallback >= 0:
                        self.day_tabs.setCurrentIndex(fallback)

    # ---- close / sync ----
    def closeEvent(self, a0):
        if self._allow_close:
            self._allow_close = False
            self.cleanup()
            a0.accept()
            return
        if self._sync_for_save or self._sync_for_close or self._sync_for_logout:
            a0.ignore()
            return

        self._in_close_event = True
        self._flush_pending_edits()
        if (
            self.role in (AUTH_LEVEL.NONE, AUTH_LEVEL.USER)
            and not self._save_local_schedule()
        ):
            self._in_close_event = False
            a0.ignore()
            return

        if self.role == AUTH_LEVEL.ADMIN and self.service.has_any_unsynced():
            reply = QMessageBox.question(
                self, "Несохранённые изменения",
                "Сохранить изменения перед выходом?",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel,
            )
            if reply == QMessageBox.StandardButton.Cancel:
                self._in_close_event = False
                a0.ignore()
                return
            if reply == QMessageBox.StandardButton.Yes:
                self._sync_for_close = True
                self.set_busy(True)
                self.setEnabled(False)
                self._in_close_event = False
                a0.ignore()
                self.service.push_all_to_server()
                return
            self.service.clear_server_cache()
        self._in_close_event = False
        self.cleanup()
        a0.accept()
