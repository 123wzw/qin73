"""
终端进度条模块
支持多阶段进度显示，适用于大型文件解析和处理场景
"""

import os
import re
import sys
import time
import threading
from typing import Optional, List, Dict, Callable, Tuple


class SpinnerStyle:
    """Spinner动画样式"""
    CLASSIC = "|/-\\"
    DOTS = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    LINES = "⎺⎻⎼⎽⎼⎻⎺⎻⎼⎽"
    ARROWS = "←↖↑↗→↘↓↙"
    BARS = "▁▂▃▄▅▆▇█▇▆▅▄▃▂▁"


class Color:
    """ANSI颜色代码"""
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    CYAN = "\033[36m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    RED = "\033[31m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    WHITE = "\033[37m"
    BRIGHT_CYAN = "\033[96m"
    BRIGHT_GREEN = "\033[92m"
    BRIGHT_YELLOW = "\033[93m"
    BRIGHT_RED = "\033[91m"
    BRIGHT_BLUE = "\033[94m"
    BRIGHT_MAGENTA = "\033[95m"
    BRIGHT_WHITE = "\033[97m"


class ProgressBar:
    """
    进度条显示类

    支持三种模式:
    1. percentage: 百分比进度条（已知总进度）
    2. spinner: 旋转动画（未知进度，后台处理）
    3. multi_stage: 多阶段进度（不同阶段有不同任务）
    """

    DEFAULT_STAGES = [
        ("读取文件", 20, Color.BRIGHT_CYAN),
        ("分割条款", 20, Color.BLUE),
        ("对齐条款", 20, Color.MAGENTA),
        ("差异比对", 25, Color.YELLOW),
        ("风险审查", 10, Color.RED),
        ("生成报告", 5, Color.BRIGHT_GREEN),
    ]

    def __init__(
        self,
        use_color: bool = True,
        enabled: bool = True,
        stream=None,
        bar_width: int = 40,
        spinner_style: str = SpinnerStyle.DOTS,
    ):
        self.use_color = use_color and self._supports_ansi()
        self.enabled = enabled
        self.stream = stream or sys.stdout
        self.bar_width = bar_width
        self.spinner_style = spinner_style
        self.spinner_idx = 0
        self.last_update = 0
        self.min_update_interval = 0.05

        self.current_stage = 0
        self.stages = list(self.DEFAULT_STAGES)
        self.stage_progress = 0.0
        self.total_progress = 0.0
        self.current_message = ""

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

        self._lines_used = 0

    def _supports_ansi(self) -> bool:
        """检测终端是否支持ANSI序列"""
        if not sys.stdout.isatty():
            return False

        if sys.platform == "win32":
            try:
                import ctypes
                kernel32 = ctypes.windll.kernel32
                ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
                STD_OUTPUT_HANDLE = -11
                handle = kernel32.GetStdHandle(STD_OUTPUT_HANDLE)
                mode = ctypes.c_ulong()
                if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                    new_mode = mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING
                    kernel32.SetConsoleMode(handle, new_mode)
                    return True
            except Exception:
                pass
            return False

        term = sys.environ.get("TERM", "") if hasattr(sys, 'environ') else os.environ.get("TERM", "")
        return term != "dumb"

    def _wrap(self, text: str, color: str) -> str:
        if self.use_color:
            return f"{color}{text}{Color.RESET}"
        return text

    def _detect_width(self) -> int:
        """检测终端宽度"""
        try:
            import shutil
            cols, _ = shutil.get_terminal_size()
            return max(80, cols)
        except Exception:
            return 100

    def _get_spinner_char(self) -> str:
        char = self.spinner_style[self.spinner_idx % len(self.spinner_style)]
        self.spinner_idx += 1
        return char

    def _render_bar(self, progress: float, width: int) -> str:
        """渲染百分比进度条"""
        progress = max(0.0, min(1.0, progress))
        filled = int(width * progress)
        bar = "█" * filled + "░" * (width - filled)
        return bar

    def _render_stage_progress(self, width: int) -> str:
        """渲染多阶段进度条"""
        stage_bar = ""
        total_weight = sum(w for _, w, _ in self.stages)
        cumulative = 0.0

        for i, (name, weight, color) in enumerate(self.stages):
            stage_width = max(1, int(width * (weight / total_weight)))
            if i < self.current_stage:
                fill = self._wrap("█" * stage_width, color)
            elif i == self.current_stage:
                filled = int(stage_width * self.stage_progress)
                fill = (
                    self._wrap("█" * filled, color)
                    + self._wrap("░" * (stage_width - filled), Color.DIM)
                )
            else:
                fill = self._wrap("░" * stage_width, Color.DIM)
            stage_bar += fill

        return stage_bar

    def _render_line(self) -> str:
        """渲染当前进度行"""
        term_width = self._detect_width()

        if self.current_stage >= len(self.stages):
            stage_name = "完成"
            stage_color = Color.BRIGHT_GREEN
            stage_progress = 1.0
        else:
            stage_name, _, stage_color = self.stages[self.current_stage]
            stage_progress = self.stage_progress

        spinner = self._wrap(self._get_spinner_char(), Color.BRIGHT_CYAN)

        overall_pct = self._calculate_overall_progress()
        bar = self._render_bar(overall_pct, self.bar_width)
        pct_text = f"{overall_pct * 100:5.1f}%"

        parts = [
            f"{spinner} ",
            self._wrap(stage_name, stage_color + Color.BOLD),
            f" {bar} ",
            self._wrap(pct_text, Color.BRIGHT_CYAN + Color.BOLD),
        ]

        if self.current_message:
            msg = self.current_message
            used = sum(len(re.sub(r'\033\[[0-9;]*m', '', p)) for p in parts) + 4
            remaining = max(0, term_width - used - 1)
            if remaining > 0:
                if len(msg) > remaining:
                    msg = msg[:remaining - 3] + "..."
                parts.append(f" {self._wrap(msg, Color.DIM)}")

        return "".join(parts)

    def _calculate_overall_progress(self) -> float:
        """计算整体进度百分比"""
        total_weight = sum(w for _, w, _ in self.stages)
        completed = 0.0

        for i, (_, weight, _) in enumerate(self.stages):
            if i < self.current_stage:
                completed += weight
            elif i == self.current_stage:
                completed += weight * self.stage_progress

        return completed / total_weight if total_weight > 0 else 0.0

    def _clear_lines(self, count: int):
        """清除指定行数"""
        if not self.use_color:
            return
        for _ in range(count):
            self.stream.write("\033[F")
            self.stream.write("\033[K")

    def start(self, stages: Optional[List[Tuple[str, int, str]]] = None):
        """启动进度条"""
        if not self.enabled:
            return

        if stages is not None:
            self.stages = stages

        self.current_stage = 0
        self.stage_progress = 0.0
        self.total_progress = 0.0
        self._running = True
        self._stop_event.clear()

        self._render()

        self._thread = threading.Thread(target=self._spin_loop, daemon=True)
        self._thread.start()

    def _spin_loop(self):
        """Spinner 动画循环"""
        while not self._stop_event.is_set():
            if self._running:
                self._render()
            time.sleep(0.1)

    def _render(self):
        """渲染进度条"""
        if not self.enabled:
            return

        now = time.time()
        if now - self.last_update < self.min_update_interval:
            return
        self.last_update = now

        line = self._render_line()

        if self._lines_used > 0 and self.use_color:
            self._clear_lines(self._lines_used)

        self.stream.write("\r" + line)
        self.stream.flush()
        self._lines_used = 1

    def set_stage(self, stage_index: int, message: str = ""):
        """
        设置当前阶段

        Args:
            stage_index: 阶段索引（从0开始）
            message: 可选的描述信息
        """
        if not self.enabled:
            return

        self.current_stage = max(0, min(stage_index, len(self.stages)))
        self.stage_progress = 0.0
        self.current_message = message
        self._render()

    def update(self, progress: float, message: Optional[str] = None):
        """
        更新当前阶段的进度

        Args:
            progress: 当前阶段进度 0.0 - 1.0
            message: 可选的描述信息
        """
        if not self.enabled:
            return

        self.stage_progress = max(0.0, min(1.0, progress))
        if message is not None:
            self.current_message = message
        self._render()

    def increment(self, delta: float, message: Optional[str] = None):
        """
        增加当前阶段的进度

        Args:
            delta: 进度增量
            message: 可选的描述信息
        """
        self.update(self.stage_progress + delta, message)

    def next_stage(self, message: str = ""):
        """进入下一阶段"""
        self.set_stage(self.current_stage + 1, message)

    def complete(self, success: bool = True):
        """
        标记任务完成

        Args:
            success: 是否成功
        """
        self._running = False
        self._stop_event.set()

        if self.enabled:
            self.current_stage = len(self.stages)
            self.stage_progress = 1.0
            self._render()
            self.stream.write("\n")
            self.stream.flush()

            if self._thread and self._thread.is_alive():
                self._thread.join(timeout=0.5)

    def finish_stage(self, message: str = ""):
        """完成当前阶段，进度设为100%"""
        self.update(1.0, message)

    def hide(self):
        """隐藏进度条"""
        if self.enabled and self.use_color:
            self.stream.write("\r\033[K")
            self.stream.flush()
            self._lines_used = 0

    def show(self):
        """重新显示进度条"""
        if self.enabled:
            self._render()

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is not None:
            self.complete(success=False)
        else:
            self.complete(success=True)
        return False


def create_progress(
    use_color: bool = True,
    enabled: bool = True,
    quiet: bool = False,
) -> ProgressBar:
    """
    工厂函数：创建进度条实例

    Args:
        use_color: 是否使用颜色
        enabled: 是否启用进度条
        quiet: 安静模式（禁用进度条）

    Returns:
        ProgressBar: 进度条实例
    """
    return ProgressBar(
        use_color=use_color,
        enabled=enabled and not quiet,
    )
