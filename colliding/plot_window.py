"""绘图线程只持有离屏 Agg 画布。Tk 线程只发布进度、显示最新完整位图。"""

import threading
import time
from types import SimpleNamespace

import tkinter as tk
from functools import cache
from tkinter import ttk

import cv2
import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.colors import to_hex
from matplotlib.figure import Figure

from .grid import plane_corners
from .plotting import DEFAULT_MODE, MODES, TrajectoryAnimation


class PlotRenderer:
    """单槽邮箱只合并刷新请求，轨迹始终补读全部采样点，不向采集线程发送消息。"""

    def __init__(self, xy, discs, unit):
        self.lock = threading.Condition()
        self.request = self.ready = self.error = None
        self.stopping = False
        self.thread = threading.Thread(target=self._run, args=(xy, discs, unit), name="trajectory-agg")
        self.thread.start()

    def submit(self, records, count, mode, size):
        # records 只追加，重置会替换列表。count 前的坐标已确定，差分由 PlotHistory 延迟读取。
        with self.lock:
            self.request = records, count, mode, size
            self.lock.notify()

    def take(self):
        with self.lock:
            if self.error:
                raise RuntimeError(self.error)
            result, self.ready = self.ready, None
            return result

    def _run(self, xy, discs, unit):
        try:
            fig = Figure(figsize=(6.6, 4.8), dpi=100)
            canvas = FigureCanvasAgg(fig)
            plot = TrajectoryAnimation(fig, xy, discs, unit)
            size = (660, 480)
            due = 0.0
            while True:
                with self.lock:
                    while not self.stopping:
                        delay = due - time.monotonic()
                        if self.request is not None and delay <= 0:
                            break
                        self.lock.wait(delay if delay > 0 else None)
                    if self.stopping:
                        return
                    records, count, mode, target = self.request
                    self.request = None
                due = time.monotonic() + 1 / 15
                if target != size:
                    size = target
                    fig.set_size_inches(size[0] / 100, size[1] / 100)
                    canvas.draw()
                if mode != plot.mode:
                    plot.set_mode(mode)
                plot.advance(records, count)
                rgb = cv2.cvtColor(np.asarray(canvas.buffer_rgba()), cv2.COLOR_RGBA2RGB)
                h, w = rgb.shape[:2]
                ppm = f"P6 {w} {h} 255\n".encode() + rgb.tobytes()
                with self.lock:
                    self.ready = (count, mode, ppm, plot.colors, plot.limit, records[count-1][0].timing.elapsed)
        except Exception as exc:
            with self.lock:
                self.error = str(exc) or type(exc).__name__

    def close(self):
        with self.lock:
            self.stopping = True
            self.request = self.ready = None
            self.lock.notify()
        self.thread.join()


class PlotWindow:
    @staticmethod
    @cache
    def prepare_renderer():
        # 暖启动字体和坐标轴，避免第一次按“记录”时才加载。只用离屏 Agg，
        # 不创建 Tk 子窗、追踪动画或任何实验数据；一个进程只做一次。
        fig = Figure(figsize=(3, 2), dpi=100)
        canvas = FigureCanvasAgg(fig)
        ax = fig.add_subplot()
        ax.set_xlabel("X  (mm)")
        ax.set_ylabel("Y  (mm)")
        ax.tick_params(labelsize=9)
        canvas.draw()
        fig.clear()

    def __init__(self, owner):
        self.owner = owner
        app = owner.app
        self.window = tk.Toplevel(owner.root)
        self.window.title("中心轨迹 · Matplotlib")
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", lambda event: self.close())
        self.window.minsize(490, 325)
        if owner.root.state() == "withdrawn":
            self.window.withdraw()
        self.renderer = None
        try:
            footer = tk.Frame(self.window, bg="white", padx=16, pady=8)
            footer.pack(side="bottom", fill="x")
            self.mode = ttk.Combobox(footer, width=11, values=MODES, state="readonly")
            self.mode.current(DEFAULT_MODE)
            self.mode.pack(side="left")
            self.mode.bind("<<ComboboxSelected>>", self.change)
            self.time = tk.Label(footer, bg="white", fg="#42566A", font=("Consolas", 11), width=9)
            self.time.pack(side="right")
            self.scale = tk.Canvas(footer, width=1, height="30p", bg="white", highlightthickness=0)
            self.scale.pack(side="left", padx=12, expand=True, fill="x")
            self.canvas = tk.Canvas(self.window, width=660, height=480, bg="white", highlightthickness=0)
            self.canvas.pack(fill="both", expand=True)
            self.photo = tk.PhotoImage(master=self.window)
            self.item = self.canvas.create_image(0, 0, anchor="center", image=self.photo)
            self.canvas.bind("<Configure>", self._resize)
            self.size = (660, 480)
            self.last_request = None
            self.displayed = 0
            self.legend = SimpleNamespace(mode=0, limit=0, unit=app.unit, colors=None)
            xy = plane_corners(app.corners, app.h, getattr(app, "grid", None))
            self.renderer = PlotRenderer(xy, len(app.proposals), app.unit)
            self.scale.bind("<Configure>", self._draw_scale)
        except Exception:
            self.close()
            raise

    def _resize(self, event):
        self.canvas.coords(self.item, event.width // 2, event.height // 2)
        self.size = min(1400, max(420, event.width)), min(1050, max(260, event.height))

    def change(self, event=None):
        self.last_request = None
        self.owner.refresh_plot(self.owner._displayed_count)

    def _draw_scale(self, event=None):
        # 色带只跟模式和窗口大小变化，记录时仅更新数值，不反复创建几十个 Tk 图元。
        c, p = self.scale, self.legend
        c.delete("all")
        width = c.winfo_width()
        if not p.mode or width < 30:
            return
        height = c.winfo_height()
        show_key = width >= 7 * height
        end = width - (2 * height if show_key else 4)
        bar = np.linspace(3, end, len(p.colors)).round().astype(int).tolist()
        for i, rgba in enumerate(p.colors[:-1]):
            c.create_rectangle(
                bar[i], height * 0.12, bar[i + 1], height * 0.34, fill=to_hex(rgba), outline=""
            )
        opts = dict(fill="#42566A", font=("Segoe UI", 9))
        c.create_text(3, height * 0.69, anchor="w", tags="low", **opts)
        if p.mode == 2:
            c.create_text((3 + end) / 2, height * 0.69, text="0", **opts)
        c.create_text(end, height * 0.69, anchor="e", tags="high", **opts)
        if show_key:
            x = (width + end) / 2
            c.create_line(
                x - height * 0.45,
                height * 0.23,
                x + height * 0.45,
                height * 0.23,
                width=3,
                fill=to_hex(p.colors[-1]),
            )
            c.create_text(x, height * 0.69, text="无差分", **opts)
        self._scale_limits()

    def _scale_limits(self):
        p = self.legend
        if not p.limit:
            return
        if p.mode == 1:
            low, high = "0", f"{p.limit:.3g} {p.unit}/s"
        else:
            low, high = f"−{p.limit:.3g}", f"+{p.limit:.3g} rad/s"
        self.scale.itemconfigure("low", text=low)
        self.scale.itemconfigure("high", text=high)

    def refresh(self, records, count):
        if not count:
            return
        mode = self.mode.current()
        key = count, mode, self.size
        if key != self.last_request:
            self.renderer.submit(records, *key)
            self.last_request = key
        result = self.renderer.take()
        if result is None:
            return
        n, rendered_mode, ppm, colors, limit, elapsed = result
        if rendered_mode != mode or n > count:
            return
        self.photo.configure(data=ppm, format="PPM")
        self.displayed = n
        self.time.configure(text=f"{elapsed:.3f} s")
        p = self.legend
        changed = mode != p.mode
        update = limit != p.limit
        p.mode, p.limit, p.colors = mode, limit, colors
        if changed:
            self._draw_scale()
        elif mode and update:
            self._scale_limits()

    def close(self):
        self.owner.plot_window = None
        if self.renderer is not None:
            self.renderer.close()
            self.renderer = None
        self.window.destroy()
        self.photo = None
