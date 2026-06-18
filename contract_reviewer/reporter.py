"""
报告生成模块
支持终端高亮显示和Markdown格式报告输出
"""

import os
import sys
import re
from dataclasses import dataclass
from datetime import datetime
from typing import List, Tuple, Optional, Dict, Any

from .differ import DiffType, DiffSegment, ClauseDiffResult
from .aligner import AlignedPair
from .risk_checker import RiskReport, RiskLevel


class ColorCode:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    UNDERLINE = "\033[4m"

    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    WHITE = "\033[37m"

    RED_BG = "\033[41m"
    GREEN_BG = "\033[42m"
    YELLOW_BG = "\033[43m"
    BLUE_BG = "\033[44m"
    CYAN_BG = "\033[46m"

    BRIGHT_RED = "\033[91m"
    BRIGHT_GREEN = "\033[92m"
    BRIGHT_YELLOW = "\033[93m"
    BRIGHT_BLUE = "\033[94m"
    BRIGHT_MAGENTA = "\033[95m"
    BRIGHT_CYAN = "\033[96m"
    BRIGHT_WHITE = "\033[97m"


@dataclass
class ReportSummary:
    """差异报告汇总统计"""
    total_pairs: int = 0
    matched_pairs: int = 0
    added_clauses: int = 0
    deleted_clauses: int = 0
    modified_clauses: int = 0
    unchanged_clauses: int = 0

    insert_segments: int = 0
    delete_segments: int = 0
    replace_segments: int = 0

    template_file: str = ""
    review_file: str = ""
    generated_at: str = ""

    @property
    def total_changed(self) -> int:
        return self.added_clauses + self.deleted_clauses + self.modified_clauses


class Reporter:
    """
    差异报告生成器
    支持终端彩色输出和Markdown格式文件输出
    """

    CHANGE_TYPE_LABELS = {
        "unchanged": ("未修改", ColorCode.BRIGHT_WHITE),
        "modified": ("已修改", ColorCode.BRIGHT_YELLOW),
        "added": ("新  增", ColorCode.BRIGHT_GREEN),
        "deleted": ("删  除", ColorCode.BRIGHT_RED),
    }

    CHANGE_TYPE_ICONS = {
        "unchanged": "=",
        "modified": "~",
        "added": "+",
        "deleted": "-",
    }

    def __init__(
        self,
        use_color: bool = True,
        show_unchanged: bool = False,
        show_context: bool = True
    ):
        self.use_color = use_color and self._supports_color()
        self.show_unchanged = show_unchanged
        self.show_context = show_context
        self._terminal_width = self._detect_terminal_width()

    def _supports_color(self) -> bool:
        """检测终端是否支持ANSI颜色"""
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
            if os.environ.get("ANSICON") or os.environ.get("ConEmuANSI"):
                return True
            return False

        if not sys.stdout.isatty():
            return False
        term = os.environ.get("TERM", "")
        if term == "dumb":
            return False
        return True

    def _detect_terminal_width(self) -> int:
        """检测终端宽度"""
        try:
            cols = os.get_terminal_size().columns
            return max(80, min(cols, 140))
        except (OSError, ValueError):
            return 100

    def _wrap_color(self, text: str, color_code: str) -> str:
        """包装颜色"""
        if self.use_color:
            return f"{color_code}{text}{ColorCode.RESET}"
        return text

    def _segments_to_colored(
        self,
        segments: List[DiffSegment],
        inline: bool = False
    ) -> str:
        """将差异片段转换为带颜色的文本"""
        parts = []
        for seg in segments:
            if seg.diff_type == DiffType.EQUAL:
                if self.show_context or not inline:
                    parts.append(seg.text)
                else:
                    text = seg.text
                    if len(text) > 60:
                        text = text[:25] + "..." + text[-25:]
                    parts.append(self._wrap_color(text, ColorCode.DIM))
            elif seg.diff_type == DiffType.INSERT:
                marked = self._wrap_color(seg.text, ColorCode.BRIGHT_GREEN + ColorCode.BOLD)
                if not inline:
                    marked = self._wrap_color(marked, ColorCode.GREEN_BG)
                parts.append(marked)
            elif seg.diff_type == DiffType.DELETE:
                marked = self._wrap_color(seg.text, ColorCode.BRIGHT_RED + ColorCode.BOLD + ColorCode.UNDERLINE)
                if not inline:
                    marked = self._wrap_color(marked, ColorCode.RED_BG)
                parts.append(marked)
            elif seg.diff_type == DiffType.REPLACE:
                if seg.text.startswith(seg.text[:len(seg.text) // 2]) and False:
                    pass
                marked = self._wrap_color(seg.text, ColorCode.BRIGHT_MAGENTA + ColorCode.BOLD)
                parts.append(marked)
        return "".join(parts)

    def _segments_to_markdown(
        self,
        segments: List[DiffSegment]
    ) -> str:
        """将差异片段转换为Markdown格式"""
        parts = []
        for seg in segments:
            text = seg.text.replace("\\", "\\\\").replace("`", "\\`")

            if seg.diff_type == DiffType.EQUAL:
                parts.append(text)
            elif seg.diff_type == DiffType.INSERT:
                parts.append(
                    f'<span style="background-color:#d4edda;color:#155724;padding:2px 4px;'
                    f'border-radius:3px;font-weight:bold;">+{text}</span>'
                )
            elif seg.diff_type == DiffType.DELETE:
                parts.append(
                    f'<span style="background-color:#f8d7da;color:#721c24;padding:2px 4px;'
                    f'border-radius:3px;font-weight:bold;text-decoration:line-through;">-{text}</span>'
                )
            elif seg.diff_type == DiffType.REPLACE:
                parts.append(
                    f'<span style="background-color:#fff3cd;color:#856404;padding:2px 4px;'
                    f'border-radius:3px;font-weight:bold;">~{text}</span>'
                )
        return "".join(parts)

    def _print_separator(self, char: str = "=", label: Optional[str] = None) -> str:
        """生成分隔线"""
        width = self._terminal_width
        if label:
            label_len = len(label) + 4
            side_len = max(0, (width - label_len) // 2)
            line = (char * side_len) + f" {label} " + (char * (width - side_len - label_len))
        else:
            line = char * width
        return line

    def _print_header(self) -> List[str]:
        """打印报告头部"""
        lines = []
        lines.append("")
        lines.append(self._wrap_color(
            self._print_separator("=", "合同差异审查报告"),
            ColorCode.BRIGHT_CYAN + ColorCode.BOLD
        ))
        lines.append("")
        return lines

    def _format_clause_header(
        self,
        index: int,
        change_type: str,
        old_title: str,
        new_title: str,
        similarity: float = 0.0
    ) -> str:
        """格式化条款标题行"""
        label, color = self.CHANGE_TYPE_LABELS.get(
            change_type, ("未知", ColorCode.WHITE)
        )
        icon = self.CHANGE_TYPE_ICONS.get(change_type, "?")

        title = new_title if change_type == "added" else old_title
        if not title:
            title = "(无标题)"

        header = f" [{icon}] [{label}] "
        header = self._wrap_color(header, color + ColorCode.BOLD)

        title_str = f"第{index}条: {title}"
        if change_type not in ("added", "deleted"):
            if old_title != new_title and old_title and new_title:
                title_str = f"第{index}条: {old_title} → {new_title}"
        title_str = self._wrap_color(title_str, ColorCode.BRIGHT_WHITE + ColorCode.BOLD)

        sim_str = ""
        if change_type == "matched" or change_type == "modified":
            sim_str = f" [相似度: {similarity:.2%}]"
            sim_str = self._wrap_color(sim_str, ColorCode.BRIGHT_BLUE)

        return f"{header}{title_str}{sim_str}"

    def _format_side_by_side(
        self,
        title_diff: List[DiffSegment],
        content_diff: List[DiffSegment],
        change_type: str
    ) -> List[str]:
        """格式化左右对比视图"""
        lines = []

        half_width = (self._terminal_width - 7) // 2

        left_header = self._wrap_color(" 模板合同 (原文) ", ColorCode.BRIGHT_RED + ColorCode.BOLD)
        right_header = self._wrap_color(" 待审合同 (修改) ", ColorCode.BRIGHT_GREEN + ColorCode.BOLD)
        sep = self._wrap_color(" │ ", ColorCode.DIM + ColorCode.BRIGHT_CYAN)

        header_line = (
            left_header.ljust(half_width + len(ColorCode.BRIGHT_RED + ColorCode.BOLD + ColorCode.RESET) - 2)
            + sep
            + right_header
        )
        lines.append("")
        lines.append(" " + header_line)
        lines.append(" " + self._wrap_color("─" * half_width + "─┼─" + "─" * half_width, ColorCode.DIM))

        def split_segments_old_new(segs):
            old_text_parts = []
            new_text_parts = []
            for seg in segs:
                if seg.diff_type == DiffType.EQUAL:
                    old_text_parts.append(seg.text)
                    new_text_parts.append(seg.text)
                elif seg.diff_type == DiffType.INSERT:
                    new_text_parts.append(seg.text)
                elif seg.diff_type == DiffType.DELETE:
                    old_text_parts.append(seg.text)
                elif seg.diff_type == DiffType.REPLACE:
                    old_text_parts.append(seg.text)
                    new_text_parts.append(seg.text)
            return "".join(old_text_parts), "".join(new_text_parts)

        def render_content(text: str, is_old: bool) -> str:
            if is_old:
                return self._wrap_color(text, ColorCode.DIM)
            return self._wrap_color(text, ColorCode.DIM)

        title_old, title_new = split_segments_old_new(title_diff)
        content_old, content_new = split_segments_old_new(content_diff)

        full_old = (title_old + "\n" + content_old).strip()
        full_new = (title_new + "\n" + content_new).strip()

        old_lines = full_old.split("\n")
        new_lines = full_new.split("\n")
        max_lines = max(len(old_lines), len(new_lines))

        for i in range(max_lines):
            ol = old_lines[i] if i < len(old_lines) else ""
            nl = new_lines[i] if i < len(new_lines) else ""

            ol_stripped = ol[:half_width]
            nl_stripped = nl[:half_width]

            ol_padded = ol_stripped.ljust(half_width)
            nl_padded = nl_stripped.ljust(half_width)

            line = (
                " " + render_content(ol_padded, True)
                + sep
                + render_content(nl_padded, False)
            )
            lines.append(line)

        lines.append("")
        return lines

    def generate_terminal_report(
        self,
        diff_results: List[Tuple[ClauseDiffResult, AlignedPair]],
        template_file: str = "",
        review_file: str = "",
        risk_report: Optional[RiskReport] = None
    ) -> str:
        """
        生成终端格式的差异报告（彩色输出）
        """
        summary = self._build_summary(diff_results, template_file, review_file)
        output_lines = []

        output_lines.extend(self._print_header())

        output_lines.extend(self._format_summary_terminal(summary))

        if risk_report and risk_report.clauses_with_risk > 0:
            output_lines.extend(self._format_risk_summary_terminal(risk_report))

        output_lines.append("")
        output_lines.append(self._wrap_color(
            self._print_separator("-", "详细差异"),
            ColorCode.CYAN + ColorCode.BOLD
        ))

        clause_idx = 0
        for diff, pair in diff_results:
            if not self.show_unchanged and diff.change_type == "unchanged":
                continue

            clause_idx += 1

            output_lines.append("")

            similarity = pair.similarity if pair else diff.similarity
            header = self._format_clause_header(
                clause_idx,
                diff.change_type,
                diff.title_old,
                diff.title_new,
                similarity
            )
            output_lines.append(header)

            output_lines.append(" " + self._wrap_color(
                "─" * (self._terminal_width - 2),
                ColorCode.DIM
            ))

            inline_view = self._segments_to_colored(
                diff.title_diff + diff.content_diff,
                inline=False
            )

            for line in inline_view.split("\n"):
                wrapped_lines = self._wrap_long_line(line, self._terminal_width - 4)
                for wl in wrapped_lines:
                    output_lines.append("   " + wl)

            output_lines.append("")

        output_lines.append("")
        output_lines.append(self._wrap_color(
            self._print_separator("=", "报告结束"),
            ColorCode.BRIGHT_CYAN + ColorCode.BOLD
        ))
        output_lines.append("")

        output_lines.extend(self._format_legend_terminal())
        output_lines.append("")

        return "\n".join(output_lines)

    def _wrap_long_line(self, line: str, max_width: int) -> List[str]:
        """对过长行进行简单的换行处理"""
        if len(re.sub(r'\033\[[0-9;]*m', '', line)) <= max_width:
            return [line]

        result = []
        current = ""
        current_len = 0
        i = 0
        while i < len(line):
            if line[i:].startswith('\033['):
                end = line.find('m', i)
                if end != -1:
                    current += line[i:end + 1]
                    i = end + 1
                    continue
            if current_len >= max_width:
                result.append(current)
                current = ""
                current_len = 0
            current += line[i]
            current_len += 1
            i += 1
        if current:
            result.append(current)
        return result

    def _build_summary(
        self,
        diff_results: List[Tuple[ClauseDiffResult, AlignedPair]],
        template_file: str,
        review_file: str
    ) -> ReportSummary:
        """构建汇总统计"""
        summary = ReportSummary(
            template_file=template_file,
            review_file=review_file,
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            total_pairs=len(diff_results)
        )

        for diff, pair in diff_results:
            summary.insert_segments += diff.insert_count
            summary.delete_segments += diff.delete_count
            summary.replace_segments += diff.replace_count

            if diff.change_type == "added":
                summary.added_clauses += 1
            elif diff.change_type == "deleted":
                summary.deleted_clauses += 1
            elif diff.change_type == "modified":
                summary.modified_clauses += 1
            elif diff.change_type == "unchanged":
                summary.unchanged_clauses += 1

            if pair and pair.align_type == "matched":
                summary.matched_pairs += 1

        return summary

    def _format_summary_terminal(self, summary: ReportSummary) -> List[str]:
        """格式化汇总统计（终端）"""
        lines = []
        w = self._terminal_width

        lines.append("")
        lines.append(self._wrap_color(" 📋 审查信息 ", ColorCode.BRIGHT_CYAN + ColorCode.BOLD))
        info_items = [
            ("模板文件", summary.template_file or "(未指定)"),
            ("待审文件", summary.review_file or "(未指定)"),
            ("生成时间", summary.generated_at),
            ("条款总数", str(summary.total_pairs)),
        ]
        for k, v in info_items:
            key_str = self._wrap_color(f"   {k}: ", ColorCode.CYAN)
            val_str = self._wrap_color(v, ColorCode.WHITE)
            lines.append(key_str + val_str)

        lines.append("")
        lines.append(self._wrap_color(" 📊 差异统计 ", ColorCode.BRIGHT_MAGENTA + ColorCode.BOLD))

        if summary.total_changed == 0:
            lines.append("   " + self._wrap_color(
                "✅ 太棒了！两份合同完全一致，未发现差异。",
                ColorCode.BRIGHT_GREEN + ColorCode.BOLD
            ))
        else:
            stats_items = [
                ("新增条款", summary.added_clauses, ColorCode.BRIGHT_GREEN),
                ("删除条款", summary.deleted_clauses, ColorCode.BRIGHT_RED),
                ("修改条款", summary.modified_clauses, ColorCode.BRIGHT_YELLOW),
                ("未变条款", summary.unchanged_clauses, ColorCode.BRIGHT_WHITE),
            ]
            for name, count, color in stats_items:
                bar_len = int((count / max(summary.total_pairs, 1)) * 40)
                bar = "█" * bar_len + "░" * (40 - bar_len)
                name_str = self._wrap_color(f"{name}", color + ColorCode.BOLD)
                bar_str = self._wrap_color(bar, color)
                count_str = self._wrap_color(f"{count:>3}", color + ColorCode.BOLD)
                pct = count / max(summary.total_pairs, 1) * 100
                pct_str = self._wrap_color(f"({pct:5.1f}%)", ColorCode.DIM)
                lines.append(f"   {name_str:<12} {bar_str} {count_str} {pct_str}")

            seg_items = [
                ("新增片段", summary.insert_segments, ColorCode.BRIGHT_GREEN),
                ("删除片段", summary.delete_segments, ColorCode.BRIGHT_RED),
                ("替换片段", summary.replace_segments, ColorCode.BRIGHT_MAGENTA),
            ]
            lines.append("")
            lines.append(self._wrap_color(
                f"   文本差异: 共 {summary.insert_segments + summary.delete_segments + summary.replace_segments} 处变更",
                ColorCode.WHITE
            ))
            for name, count, color in seg_items:
                if count > 0:
                    name_str = self._wrap_color(f"     - {name}", color)
                    count_str = self._wrap_color(f"{count} 处", color + ColorCode.BOLD)
                    lines.append(f"{name_str}: {count_str}")

        return lines

    def _format_risk_summary_terminal(self, risk_report: RiskReport) -> List[str]:
        """格式化风险审查汇总（终端）"""
        lines = []
        level = risk_report.overall_risk_level

        lines.append("")
        lines.append(self._wrap_color(" ⚠️  风险审查 ", ColorCode.BRIGHT_RED + ColorCode.BOLD))

        overall_str = f"综合风险等级: {level.icon} {level.label}"
        color_map = {
            RiskLevel.HIGH: ColorCode.BRIGHT_RED,
            RiskLevel.MEDIUM: ColorCode.BRIGHT_YELLOW,
            RiskLevel.LOW: ColorCode.BRIGHT_BLUE,
        }
        overall_color = color_map.get(level, ColorCode.WHITE)
        lines.append("   " + self._wrap_color(overall_str, overall_color + ColorCode.BOLD))
        lines.append("")

        risk_items = [
            ("高风险条款", risk_report.high_risk_clauses, ColorCode.BRIGHT_RED),
            ("中风险条款", risk_report.medium_risk_clauses, ColorCode.BRIGHT_YELLOW),
            ("低风险条款", risk_report.low_risk_clauses, ColorCode.BRIGHT_BLUE),
        ]

        for name, count, color in risk_items:
            if count > 0:
                bar_len = int((count / max(risk_report.clauses_with_risk, 1)) * 30)
                bar = "█" * bar_len + "░" * (30 - bar_len)
                name_str = self._wrap_color(f"{name}", color + ColorCode.BOLD)
                bar_str = self._wrap_color(bar, color)
                count_str = self._wrap_color(f"{count:>3} 条", color + ColorCode.BOLD)
                lines.append(f"   {name_str:<12} {bar_str} {count_str}")

        lines.append("")
        lines.append(self._wrap_color(f"   📊 总风险命中: {risk_report.total_risk_hits} 处", ColorCode.WHITE))

        if risk_report.sorted_clauses:
            lines.append("")
            lines.append(self._wrap_color("   📋 风险条款详情:", ColorCode.BRIGHT_MAGENTA + ColorCode.BOLD))
            lines.append("")

            for result in risk_report.sorted_clauses[:10]:
                if not result.has_risk:
                    continue

                lvl = result.risk_level
                lvl_str = f"{lvl.icon} {lvl.label}"
                lvl_color = color_map.get(lvl, ColorCode.WHITE)
                title = result.clause_title or "(无标题)"

                header = f"   {self._wrap_color(lvl_str, lvl_color)} 条款 #{result.clause_id}: {self._wrap_color(title, ColorCode.BRIGHT_WHITE + ColorCode.BOLD)}"
                lines.append(header)

                for hit in result.hits[:2]:
                    kw = hit.keyword
                    kw_color = color_map.get(kw.level, ColorCode.WHITE)
                    kw_str = self._wrap_color(kw.keyword, kw_color + ColorCode.BOLD)
                    desc = f" - {kw.description}" if kw.description else ""
                    lines.append(f"     • {kw_str}{desc}")

                if len(result.hits) > 2:
                    lines.append(f"     ... 还有 {len(result.hits) - 2} 个风险点")

                lines.append("")

        return lines

    def _format_legend_terminal(self) -> List[str]:
        """格式化图例说明"""
        lines = []
        lines.append(self._wrap_color(" 图例说明: ", ColorCode.BRIGHT_CYAN + ColorCode.BOLD))
        legend_items = [
            ("新增内容", ColorCode.BRIGHT_GREEN + ColorCode.BOLD + ColorCode.GREEN_BG, "+文本+"),
            ("删除内容", ColorCode.BRIGHT_RED + ColorCode.BOLD + ColorCode.UNDERLINE + ColorCode.RED_BG, "-文本-"),
            ("未变内容", ColorCode.DIM, "文本"),
        ]
        for name, color, sample in legend_items:
            lines.append(
                f"   {self._wrap_color(sample, color)}  →  {self._wrap_color(name, ColorCode.WHITE)}"
            )
        return lines

    def generate_markdown_report(
        self,
        diff_results: List[Tuple[ClauseDiffResult, AlignedPair]],
        template_file: str = "",
        review_file: str = "",
        risk_report: Optional[RiskReport] = None,
        title: str = "合同差异审查报告"
    ) -> str:
        """
        生成Markdown格式的差异报告
        """
        summary = self._build_summary(diff_results, template_file, review_file)
        lines = []

        lines.append(f"# {title}")
        lines.append("")
        lines.append(f"> 生成时间: {summary.generated_at}")
        lines.append("")

        lines.append("## 📋 审查信息")
        lines.append("")
        lines.append("| 项目 | 内容 |")
        lines.append("|------|------|")
        lines.append(f"| 模板文件 | `{summary.template_file or '(未指定)'}` |")
        lines.append(f"| 待审文件 | `{summary.review_file or '(未指定)'}` |")
        lines.append(f"| 条款总数 | {summary.total_pairs} 条 |")
        lines.append(f"| 匹配条款 | {summary.matched_pairs} 条 |")
        lines.append("")

        if risk_report and risk_report.clauses_with_risk > 0:
            lines.extend(self._format_risk_summary_markdown(risk_report))

        lines.append("## 📊 差异统计")
        lines.append("")

        total = summary.total_pairs or 1
        lines.append("| 变更类型 | 数量 | 占比 | 说明 |")
        lines.append("|----------|------|------|------|")
        lines.append(
            f"| 🟢 **新增条款** | {summary.added_clauses} | "
            f"{summary.added_clauses / total * 100:.1f}% | 待审合同中新增的条款 |"
        )
        lines.append(
            f"| 🔴 **删除条款** | {summary.deleted_clauses} | "
            f"{summary.deleted_clauses / total * 100:.1f}% | 待审合同中删除的条款 |"
        )
        lines.append(
            f"| 🟡 **修改条款** | {summary.modified_clauses} | "
            f"{summary.modified_clauses / total * 100:.1f}% | 待审合同中有修改的条款 |"
        )
        lines.append(
            f"| ⚪ **未变条款** | {summary.unchanged_clauses} | "
            f"{summary.unchanged_clauses / total * 100:.1f}% | 完全一致的条款 |"
        )
        lines.append("")

        if summary.total_changed == 0:
            lines.append("### ✅ 审查结论")
            lines.append("")
            lines.append("两份合同完全一致，未发现任何差异。")
            lines.append("")
        else:
            lines.append(f"### ⚠️ 审查结论")
            lines.append("")
            lines.append(
                f"共发现 **{summary.total_changed}** 处条款级差异（"
                f"新增 {summary.added_clauses}，"
                f"删除 {summary.deleted_clauses}，"
                f"修改 {summary.modified_clauses}），"
                f"涉及 **{summary.insert_segments + summary.delete_segments + summary.replace_segments}** 处文本变更。"
            )
            lines.append("")
            lines.append("**建议法务人员重点关注以下高亮部分：**")
            lines.append("")

            for diff, pair in diff_results:
                if diff.change_type == "added" and diff.title_new:
                    lines.append(f"- 🆕 新增条款: **{diff.title_new}**")
                elif diff.change_type == "deleted" and diff.title_old:
                    lines.append(f"- ❌ 删除条款: **{diff.title_old}**")
                elif diff.change_type == "modified":
                    t = diff.title_new or diff.title_old
                    if t:
                        lines.append(f"- ✏️ 修改条款: **{t}**")

            lines.append("")

        lines.append("## 🔍 详细差异")
        lines.append("")

        clause_idx = 0
        for diff, pair in diff_results:
            if not self.show_unchanged and diff.change_type == "unchanged":
                continue

            clause_idx += 1

            change_label = {
                "added": "🟢 新增",
                "deleted": "🔴 删除",
                "modified": "🟡 修改",
                "unchanged": "⚪ 未变",
            }.get(diff.change_type, "未知")

            title = diff.title_new or diff.title_old or "(无标题条款)"
            lines.append(f"### {clause_idx}. {change_label}: {title}")
            lines.append("")

            if pair and pair.align_type == "matched":
                lines.append(f"> 相似度: {pair.similarity:.2%}")
                lines.append("")

            title_md = self._segments_to_markdown(diff.title_diff)
            content_md = self._segments_to_markdown(diff.content_diff)

            if title_md:
                lines.append(f"**条款标题:**")
                lines.append("")
                lines.append(f"> {title_md}")
                lines.append("")

            if content_md:
                lines.append(f"**条款内容:**")
                lines.append("")
                lines.append("```diff")
                lines.append(self._segments_to_diff_format(
                    diff.title_diff + diff.content_diff
                ))
                lines.append("```")
                lines.append("")

            lines.append(f"**变更详情:**")
            lines.append("")
            lines.append("| 项目 | 内容 |")
            lines.append("|------|------|")
            insertions = sum(
                len(s.text) for s in diff.title_diff + diff.content_diff
                if s.diff_type == DiffType.INSERT
            )
            deletions = sum(
                len(s.text) for s in diff.title_diff + diff.content_diff
                if s.diff_type == DiffType.DELETE
            )
            lines.append(f"| 新增字符数 | {insertions} |")
            lines.append(f"| 删除字符数 | {deletions} |")
            lines.append(f"| 文本相似度 | {diff.similarity:.2%} |")
            lines.append("")

            lines.append("---")
            lines.append("")

        lines.append("## 📝 图例说明")
        lines.append("")
        lines.append("| 样式 | 含义 |")
        lines.append("|------|------|")
        lines.append("| <span style=\"background-color:#d4edda;color:#155724;padding:2px 4px;border-radius:3px;font-weight:bold;\">+绿色高亮</span> | 新增内容 |")
        lines.append("| <span style=\"background-color:#f8d7da;color:#721c24;padding:2px 4px;border-radius:3px;font-weight:bold;text-decoration:line-through;\">-红色删除线</span> | 删除内容 |")
        lines.append("| <span style=\"background-color:#fff3cd;color:#856404;padding:2px 4px;border-radius:3px;font-weight:bold;\">~黄色高亮</span> | 替换内容 |")
        lines.append("| 普通文本 | 未变内容 |")
        lines.append("")

        lines.append("---")
        lines.append("")
        lines.append(f"*本报告由 Contract Reviewer v3.0 自动生成于 {summary.generated_at}*")

        return "\n".join(lines)

    def _format_risk_summary_markdown(self, risk_report: RiskReport) -> List[str]:
        """格式化风险审查汇总（Markdown）"""
        lines = []
        level = risk_report.overall_risk_level

        lines.append("## ⚠️ 风险审查")
        lines.append("")

        lines.append(f"### 综合风险等级: <span style=\"color:{level.markdown_color};font-weight:bold;\">{level.icon} {level.label}</span>")
        lines.append("")

        lines.append("| 风险等级 | 条款数量 | 说明 |")
        lines.append("|----------|----------|------|")
        lines.append(
            f"| 🔴 **高风险** | {risk_report.high_risk_clauses} | "
            f"可能造成重大损失的条款，需立即关注 |"
        )
        lines.append(
            f"| 🟡 **中风险** | {risk_report.medium_risk_clauses} | "
            f"需要谨慎评估的条款，建议修改 |"
        )
        lines.append(
            f"| 🔵 **低风险** | {risk_report.low_risk_clauses} | "
            f"建议关注的条款，可根据情况调整 |"
        )
        lines.append("")

        lines.append(f"**总风险命中: {risk_report.total_risk_hits} 处**")
        lines.append("")

        if risk_report.sorted_clauses:
            lines.append("### 📋 风险条款详情")
            lines.append("")

            for result in risk_report.sorted_clauses:
                if not result.has_risk:
                    continue

                lvl = result.risk_level
                title = result.clause_title or "(无标题)"

                lines.append(f"#### {lvl.icon} {lvl.label} - 条款 #{result.clause_id}: {title}")
                lines.append("")

                lines.append("| 关键词 | 风险等级 | 类别 | 说明 |")
                lines.append("|--------|----------|------|------|")

                for hit in result.hits:
                    kw = hit.keyword
                    color = kw.level.markdown_color
                    kw_str = f"<span style=\"color:{color};font-weight:bold;\">{kw.keyword}</span>"
                    lines.append(
                        f"| {kw_str} | {kw.level.icon} {kw.level.label} | "
                        f"{kw.category} | {kw.description} |"
                    )

                lines.append("")

                if result.hits:
                    lines.append("**上下文片段:**")
                    lines.append("")
                    lines.append("```")
                    shown = set()
                    for hit in result.hits[:3]:
                        if hit.matched_text not in shown:
                            lines.append(f"  ...{hit.matched_text}...")
                            shown.add(hit.matched_text)
                    lines.append("```")
                    lines.append("")

        return lines

    def _segments_to_diff_format(self, segments: List[DiffSegment]) -> str:
        """转换为diff格式用于Markdown代码块"""
        lines = []
        for seg in segments:
            if seg.diff_type == DiffType.EQUAL:
                for line in seg.text.split("\n"):
                    if line.strip():
                        lines.append(f"  {line}")
            elif seg.diff_type == DiffType.INSERT:
                for line in seg.text.split("\n"):
                    if line.strip():
                        lines.append(f"+ {line}")
            elif seg.diff_type == DiffType.DELETE:
                for line in seg.text.split("\n"):
                    if line.strip():
                        lines.append(f"- {line}")
            elif seg.diff_type == DiffType.REPLACE:
                for line in seg.text.split("\n"):
                    if line.strip():
                        lines.append(f"~ {line}")
        return "\n".join(lines)

    def save_markdown_report(
        self,
        filepath: str,
        diff_results: List[Tuple[ClauseDiffResult, AlignedPair]],
        template_file: str = "",
        review_file: str = "",
        risk_report: Optional[RiskReport] = None
    ) -> str:
        """保存Markdown报告到文件"""
        report = self.generate_markdown_report(
            diff_results, template_file, review_file, risk_report
        )
        os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(report)
        return filepath

    def print_to_terminal(
        self,
        diff_results: List[Tuple[ClauseDiffResult, AlignedPair]],
        template_file: str = "",
        review_file: str = "",
        risk_report: Optional[RiskReport] = None
    ) -> None:
        """打印报告到终端"""
        report = self.generate_terminal_report(
            diff_results, template_file, review_file, risk_report
        )
        print(report)
