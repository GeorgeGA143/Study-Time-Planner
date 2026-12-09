from typing import Any
from urllib.parse import urlparse

import requests
from PyQt6.QtCore import QObject, QThread, pyqtSignal

from app.core.constants import HTTP
from app.core.settings import settings


class NetworkWorker(QThread):
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(object)

    def __init__(
        self,
        url: str,
        method: HTTP | int = HTTP.GET,
        data: Any = None,
        headers: dict[str, str] | None = None,
        timeout: float = 8.0,
        params: bool = False,
        *,
        skip_auth_refresh: bool = False,
        auth_retried: bool = False,
    ):
        super().__init__()
        self.url = url
        self.method = HTTP(method)
        self.data = data
        self.request_headers = dict(headers) if headers else {}
        self.timeout = timeout
        self.params = params
        self._skip_auth_refresh = skip_auth_refresh
        self._auth_retried = auth_retried

    def set_headers(self, headers: dict[str, str]):
        self.request_headers = dict(headers)

    def run(self):
        try:
            if urlparse(self.url).scheme and urlparse(self.url).netloc:
                url = self.url
            else:
                url = settings.base_url + self.url
                if not urlparse(url).scheme or not urlparse(url).netloc:
                    raise ValueError(
                        "Адрес сервера не настроен. Убедитесь"
                        "в его наличии нажав \"Подключиться\""
                    )

            method = self.method.name
            response = requests.request(
                method,
                url,
                json=self.data if method in {"POST", "PATCH", "PUT"} and not self.params else None,
                params=self.data if method == "GET" or self.params else None,
                headers=self.request_headers,
                timeout=self.timeout,
            )
            try:
                payload = response.json() if response.content else {}
            except ValueError:
                payload = {"message": response.text or response.reason}

            if not response.ok:
                if isinstance(payload, (dict)):
                    payload.setdefault("message", response.reason)
                    payload.setdefault("status_code", response.status_code)
                    retry_after = response.headers.get("Retry-After")
                    if retry_after and "retry_after" not in payload:
                        payload["retry_after"] = retry_after
                else:
                    payload = {
                        "message": str(payload),
                        "status_code": response.status_code,
                    }
                self.failed.emit(payload)
                return

            self.succeeded.emit(payload)
        except Exception as e:
            if not self.isInterruptionRequested():
                self.failed.emit({"message": str(e)})


class WorkerManager(QObject):
    tokenRefreshed = pyqtSignal()

    _NO_REFRESH_PATHS = frozenset({"/auth/login", "/auth/refresh", "/auth/logout"})

    def __init__(self, parent=None):
        super().__init__(parent)
        self._workers = set()
        self._refreshing = False
        self._refresh_queue: list[tuple[NetworkWorker, Any, Any, Any]] = []

    def _should_retry_after_refresh(self, worker: NetworkWorker, error: Any) -> bool:
        if not isinstance(error, dict) or error.get("status_code") != 401:
            return False
        if worker._auth_retried or worker._skip_auth_refresh:
            return False
        if not settings.refresh_token:
            return False
        auth_header = worker.request_headers.get("Authorization", "")
        if not str(auth_header).startswith("Bearer "):
            return False
        path = urlparse(worker.url).path.rstrip("/")
        if path in self._NO_REFRESH_PATHS:
            return False
        return True

    def _enqueue_for_refresh(
        self, worker: NetworkWorker, on_finished, on_error, original_error: Any
    ) -> None:
        self._refresh_queue.append((worker, on_finished, on_error, original_error))
        if self._refreshing:
            return
        self._refreshing = True
        refresh_worker = NetworkWorker(
            "/auth/refresh",
            HTTP.POST,
            {"refresh_token": settings.refresh_token},
            skip_auth_refresh=True,
        )
        self.run(
            refresh_worker,
            self._on_silent_refresh_ok,
            self._on_silent_refresh_error,
        )

    def _on_silent_refresh_ok(self, response: Any) -> None:
        queue, self._refresh_queue = self._refresh_queue, []
        self._refreshing = False
        new_access = response.get("access_token") if isinstance(response, dict) else None
        if not new_access:
            for _worker, _on_ok, on_err, orig_err in queue:
                if on_err:
                    on_err(orig_err)
            return

        settings.access_token = new_access
        if isinstance(response, dict) and response.get("refresh_token"):
            settings.refresh_token = response["refresh_token"]
        self.tokenRefreshed.emit()

        for orig_worker, on_ok, on_err, _orig_err in queue:
            headers = dict(orig_worker.request_headers)
            headers["Authorization"] = f"Bearer {new_access}"
            retry_worker = NetworkWorker(
                orig_worker.url,
                orig_worker.method,
                orig_worker.data,
                headers=headers,
                timeout=orig_worker.timeout,
                params=orig_worker.params,
                auth_retried=True,
            )
            self.run(retry_worker, on_ok, on_err)

    def _on_silent_refresh_error(self, refresh_error: Any) -> None:
        queue, self._refresh_queue = self._refresh_queue, []
        self._refreshing = False
        status = refresh_error.get("status_code") if isinstance(refresh_error, dict) else None
        is_auth_rejected = status in {400, 401, 403}
        for _worker, _on_ok, on_err, orig_err in queue:
            if on_err:
                on_err(orig_err if is_auth_rejected else refresh_error)

    def run(self, worker, on_finished=None, on_error=None):
        self._workers.add(worker)

        if on_finished:
            worker.succeeded.connect(on_finished)

        def _handle_error(error, w=worker, ok_cb=on_finished, err_cb=on_error):
            if self._should_retry_after_refresh(w, error):
                self._enqueue_for_refresh(w, ok_cb, err_cb, error)
                return
            if err_cb:
                err_cb(error)

        worker.failed.connect(_handle_error)
        worker.finished.connect(lambda w=worker: self._release(w))

        worker.start()
        return worker

    def _release(self, worker):
        self._workers.discard(worker)
        worker.deleteLater()

    def cancel_all(self):
        self._refresh_queue.clear()
        self._refreshing = False
        for w in list(self._workers):
            w.requestInterruption()
        for w in list(self._workers):
            w.wait(9000)


worker_manager = WorkerManager()
