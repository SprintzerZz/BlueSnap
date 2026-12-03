"""Dedicated background asyncio event-loop thread bridged safely to Qt."""

from __future__ import annotations

import asyncio
import ctypes
import threading
from collections.abc import Callable, Coroutine
from concurrent.futures import Future
from typing import Any, TypeVar

T = TypeVar("T")

COINIT_MULTITHREADED = 0x0


class AsyncBridge:
    """Hosts an asyncio loop in a daemon MTA thread so WinRT never blocks Qt UI."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="bluesnap-winrt-loop",
            daemon=True,
        )
        self._thread.start()
        self._ready.wait(timeout=5.0)

    def _run_loop(self) -> None:
        # Ensure MTA COM apartment for WinRT async APIs on this worker thread
        try:
            ctypes.windll.ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
        except Exception:
            pass

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.close()
            try:
                ctypes.windll.ole32.CoUninitialize()
            except Exception:
                pass

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None:
            raise RuntimeError("AsyncBridge loop is not initialized")
        return self._loop

    def submit(
        self,
        coro: Coroutine[Any, Any, T],
        on_done: Callable[[T], None] | None = None,
        on_error: Callable[[BaseException], None] | None = None,
    ) -> Future[T]:
        future: Future[T] = asyncio.run_coroutine_threadsafe(coro, self.loop)

        if on_done is not None or on_error is not None:
            def _handle(fut: Future[T]) -> None:
                if fut.cancelled():
                    return
                exc = fut.exception()
                if exc is not None:
                    if on_error is not None:
                        on_error(exc)
                    return
                if on_done is not None:
                    on_done(fut.result())

            future.add_done_callback(_handle)
        return future

    def call_soon(self, func: Callable[..., Any], *args: Any) -> None:
        if self._loop and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(func, *args)

    def shutdown(self) -> None:
        if self._loop and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)
