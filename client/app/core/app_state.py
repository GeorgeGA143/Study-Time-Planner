from PyQt6.QtCore import QObject, pyqtSignal


class AppState(QObject):
    scheduleChanged = pyqtSignal(str)          # schedule_id
    groupChanged = pyqtSignal(str)             # group_id
    dayChanged = pyqtSignal(str)               # 'monday'...
    parityChanged = pyqtSignal(str)            # 'all' | 'odd' | 'even'
    editModeChanged = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        self._schedule_id: str | None = None
        self._group_id: str | None = None
        self._day: str = "monday"
        self._parity: str = "all"
        self._allow_edit: bool = False

    # -- simple symmetric setters, each a no-op if value unchanged --
    def set_schedule(self, schedule_id: str):
        if schedule_id != self._schedule_id:
            self._schedule_id = schedule_id
            self._group_id = None
            self.scheduleChanged.emit(schedule_id)

    def set_group(self, group_id: str):
        if group_id != self._group_id:
            self._group_id = group_id
            self.groupChanged.emit(group_id)

    def set_day(self, day: str):
        if day != self._day:
            self._day = day
            self.dayChanged.emit(day)

    def set_parity(self, parity: str):
        if parity != self._parity:
            self._parity = parity
            self.parityChanged.emit(parity)

    def allow_edit_mode(self, enabled: bool):
        if enabled != self._allow_edit:
            self._allow_edit = enabled
            self.editModeChanged.emit(enabled)

    @property
    def schedule_id(self): return self._schedule_id
    @property
    def group_id(self): return self._group_id
    @property
    def day(self): return self._day
    @property
    def parity(self): return self._parity
    @property
    def edit_mode(self): return self._allow_edit