"""Cancelable AI worker lifecycle shared by Tuning Booster tasks."""
import socket
import threading

from PySide6.QtCore import QThread


class AIRequestWorker(QThread):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._cancel = threading.Event()
        self._connection = self._socket = None
        self._connection_lock = threading.Lock()
        self.cancelled = False

    @property
    def request_options(self):
        return {'cancellation': self._cancel, 'connection_ready': self._connection_ready}

    def _connection_ready(self, connection):
        with self._connection_lock:
            self._connection = connection
            self._socket = getattr(connection, 'sock', None)
            cancelled = self._cancel.is_set()
        if cancelled and connection is not None:
            self._close_connection(connection, self._socket)

    @staticmethod
    def _close_connection(connection, connected_socket):
        if connected_socket is not None:
            try:connected_socket.shutdown(socket.SHUT_RDWR)
            except OSError:pass
        if connection is not None:
            try:connection.close()
            except OSError:pass

    def request_cancel(self):
        self._cancel.set()
        with self._connection_lock:
            connection, connected_socket = self._connection, self._socket
        self._close_connection(connection, connected_socket)

    def finish_request(self):
        self.cancelled = self._cancel.is_set()
        if self.cancelled:
            self.result, self.error = None, ''
