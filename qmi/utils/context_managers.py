"""Context managers for QMI RPC protocol contexts."""
from contextlib import contextmanager
from typing import Iterator, Protocol, TypeVar

from qmi.core.pubsub import QMI_SignalReceiver, QMI_SignalSubscriber


class StartStoppable(Protocol):
    """Protocol for start_stop context class"""
    def start(self, *args, **kwargs) -> None: ...
    def stop(self) -> None: ...


class OpenClosable(Protocol):
    """Protocol for open_close context class. None of the `open` implementations take arguments."""
    def open(self) -> None: ...
    def close(self) -> None: ...


class LockUnlockable(Protocol):
    """Protocol for lock_unlock context class. None of the `lock` implementations take arguments."""
    def lock(self, *args, **kwargs) -> None: ...
    def unlock(self, *args, **kwargs) -> None: ...


_SS = TypeVar("_SS", bound=StartStoppable)
_OC = TypeVar("_OC", bound=OpenClosable)
_LU = TypeVar("_LU", bound=LockUnlockable)


@contextmanager
def start_stop(thing: _SS, *args, **kwargs) -> Iterator[_SS]:
    """Generic context manager for an object with `start()`/`stop()` methods that is not a context manager itself,
    such as an instrument with an acquisition or output start/stop (e.g. `Tektronix_Awg5014`, `Yokogawa_DLM4038`)
    or an ADwin process (`qmi.utils.adwin_manager.AdwinProcess`). It calls `thing.start(*args, **kwargs)` on enter
    and `thing.stop()` on exit, guaranteeing the latter even if the code in the `with` block raises an error.

    For QMI contexts, tasks and instruments, prefer their own context manager instead: `with qmi.start(...)`,
    `with <QMI_Context>`, `with qmi.make_task(...)` or `with qmi.make_instrument(...)`.
    """
    thing.start(*args, **kwargs)
    try:
        yield thing
    finally:
        thing.stop()


@contextmanager
def open_close(thing: _OC) -> Iterator[_OC]:
    """Generic context manager for an object with `open()`/`close()` methods that is not a context manager itself,
    such as a transport (e.g. `QMI_UdpTransport`, `QMI_TcpTransport`). It calls `thing.open()` on enter and
    `thing.close()` on exit, guaranteeing the latter even if the code in the `with` block raises an error.

    For QMI contexts, tasks and instruments, prefer their own context manager instead: `with qmi.start(...)`,
    `with <QMI_Context>`, `with qmi.make_task(...)` or `with qmi.make_instrument(...)`.
    """
    thing.open()
    try:
        yield thing
    finally:
        thing.close()


@contextmanager
def lock_unlock(thing: _LU, *args, **kwargs) -> Iterator[_LU]:
    thing.lock(*args, **kwargs)
    try:
        yield thing
    finally:
        thing.unlock()


@contextmanager
def subscribe_unsubscribe(
        signal: QMI_SignalSubscriber, receiver: QMI_SignalReceiver | None
    ) -> Iterator[QMI_SignalReceiver]:
    receiver = receiver if receiver is not None else QMI_SignalReceiver()
    signal.subscribe(receiver)
    try:
        yield receiver
    finally:
        signal.unsubscribe(receiver)

