"""后台任务调度（线程 + 队列），保证 Tk 主线程永远不阻塞。

为什么必须这样：validate/pack/inspect 都可能跑几秒到几分钟（真实卡 100 MB 级，
TASKS.md 已把「打包耗时长」列为风险）。如果在 Tk 事件循环里同步调用，窗口会
被系统标记「未响应」，进度条也不会动 —— 这正是需求里禁止的「假死」。

约定：
* 工作函数跑在 daemon 线程里，只允许往 queue.Queue 放事件，不碰任何 Tk 对象；
* 主线程用 root.after(interval) 轮询队列，所有 UI 回调都在主线程执行；
* 进度回调按轮询节流：队列里堆积的进度事件只保留最后一条，避免 2000 个文件
  时刷爆事件循环（文件级 progress 可能每几毫秒一次）。
"""

from __future__ import annotations

import queue
import threading
import traceback

import tkinter as tk


class BackgroundTask:
    """把一个阻塞调用放到子线程，回调统一回到 Tk 主线程。"""

    def __init__(
        self,
        owner: tk.Misc,
        work,
        *,
        on_done=None,
        on_error=None,
        on_progress=None,
        interval_ms: int = 80,
        name: str = "cardstudio-task",
    ):
        self._owner = owner
        self._work = work
        self._on_done = on_done
        self._on_error = on_error
        self._on_progress = on_progress
        self._interval = max(20, int(interval_ms))
        self._name = name

        self._queue: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._finished = False

    # ---- 对外接口 -----------------------------------------------------

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
        self._thread.start()
        self._schedule()

    def cancel(self) -> bool:
        """请求取消。工作函数通过 is_cancelled() 轮询这个标志。"""
        if self._finished:
            return False
        self._cancel.set()
        return True

    @property
    def running(self) -> bool:
        return not self._finished

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    # ---- 线程侧 -------------------------------------------------------

    def _run(self) -> None:
        try:
            result = self._work(
                progress=self._queue_progress, is_cancelled=self._cancel.is_set
            )
        except BaseException as exc:  # noqa: BLE001 - 任何异常都要变成 UI 可读信息
            self._queue.put(("error", (exc, traceback.format_exc())))
        else:
            self._queue.put(("done", result))

    def _queue_progress(self, *args) -> None:
        self._queue.put(("progress", args))

    # ---- 主线程侧 -----------------------------------------------------

    def _schedule(self) -> None:
        try:
            self._owner.after(self._interval, self._poll)
        except tk.TclError:
            # 窗口已销毁：任务自然结束，不再回调
            self._finished = True

    def _poll(self) -> None:
        latest_progress = None
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "progress":
                    latest_progress = payload  # 只保留最后一条，天然节流
                elif kind == "done":
                    self._finished = True
                    if self._on_progress is not None and latest_progress is not None:
                        self._safe_call(self._on_progress, *latest_progress)
                    self._safe_call(self._on_done, payload)
                    return
                elif kind == "error":
                    self._finished = True
                    exc, tb = payload  # type: ignore[misc]
                    self._safe_call(self._on_error, exc, tb)
                    return
        except queue.Empty:
            pass

        if latest_progress is not None and self._on_progress is not None:
            self._safe_call(self._on_progress, *latest_progress)

        if not self._finished:
            self._schedule()

    def _safe_call(self, fn, *args) -> None:
        """回调里抛异常不能拖垮 Tk 事件循环，打印到控制台便于排查。"""
        try:
            fn(*args)
        except Exception:  # noqa: BLE001
            traceback.print_exc()


__all__ = ["BackgroundTask"]
