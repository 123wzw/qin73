"""
命令行接口模块
提供完整的命令行参数解析和工作流程控制
"""

import argparse
import os
import sys
import time
from typing import List, Tuple, Optional
from pathlib import Path

from .segmenter import ClauseSegmenter, Clause
from .aligner import ClauseAligner, AlignedPair
from .differ import ClauseDiffer, ClauseDiffResult
from .reporter import Reporter
from .filereader import read_document, is_supported_format, get_format_name, DocumentContent
from .risk_checker import RiskChecker, RiskReport, RiskLevel, get_risk_keywords_count
from .version_manager import VersionManager, ReviewRecord, FileVersion
from .progress import ProgressBar, create_progress, Color


def print_progress(message: str, use_color: bool = True):
    """打印进度信息"""
    if use_color:
        print(f"\033[36m[进度]\033[0m {message}", flush=True)
    else:
        print(f"[进度] {message}", flush=True)


def print_success(message: str, use_color: bool = True):
    """打印成功信息"""
    if use_color:
        print(f"\033[32m[成功]\033[0m {message}", flush=True)
    else:
        print(f"[成功] {message}", flush=True)


def print_warning(message: str, use_color: bool = True):
    """打印警告信息"""
    if use_color:
        print(f"\033[33m[警告]\033[0m {message}", flush=True)
    else:
        print(f"[警告] {message}", flush=True)


def print_error(message: str, use_color: bool = True):
    """打印错误信息"""
    if use_color:
        print(f"\033[31m[错误]\033[0m {message}", flush=True, file=sys.stderr)
    else:
        print(f"[错误] {message}", flush=True, file=sys.stderr)


def create_parser() -> argparse.ArgumentParser:
    """创建命令行参数解析器"""
    parser = argparse.ArgumentParser(
        prog="contract-reviewer",
        description="合同审查工具 - 快速比对标准合同模板与待审查合同的差异",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  %(prog)s template.txt contract_to_review.txt
  %(prog)s template.docx review.pdf -o report.md
  %(prog)s -t template.docx -r contract.pdf -o report.md
  %(prog)s --nlp --show-unchanged template.txt contract.txt
  %(prog)s -g word -s 0.4 template.docx review.docx
        """
    )

    parser.add_argument(
        "template",
        nargs="?",
        help="标准合同模板文件路径（支持 .txt/.doc/.docx/.pdf）",
    )
    parser.add_argument(
        "review",
        nargs="?",
        help="待审查合同文件路径（支持 .txt/.doc/.docx/.pdf）",
    )

    parser.add_argument(
        "-t", "--template",
        dest="template_opt",
        help="标准合同模板文件路径（支持 .txt/.doc/.docx/.pdf）",
    )
    parser.add_argument(
        "-r", "--review",
        dest="review_opt",
        help="待审查合同文件路径（支持 .txt/.doc/.docx/.pdf）",
    )

    parser.add_argument(
        "-o", "--output",
        help="Markdown报告输出路径（默认: contract_diff_report_{时间戳}.md）",
        default=None,
    )

    parser.add_argument(
        "--no-report",
        action="store_true",
        help="不生成Markdown报告文件，仅在终端显示",
    )

    parser.add_argument(
        "-e", "--encoding",
        help="文件编码（默认: utf-8）",
        default="utf-8",
    )

    parser.add_argument(
        "-s", "--similarity-threshold",
        type=float,
        help="条款对齐相似度阈值 0.0-1.0（默认: 0.3）",
        default=0.3,
    )

    parser.add_argument(
        "-g", "--granularity",
        choices=["char", "word", "sentence"],
        help="文本对比粒度: char(字符级), word(词组级), sentence(句子级)（默认: char）",
        default="char",
    )

    parser.add_argument(
        "--nlp",
        action="store_true",
        help="启用NLP增强（需要安装jieba库），提升关键词提取质量",
    )

    parser.add_argument(
        "--show-unchanged",
        action="store_true",
        help="显示未修改的条款（默认隐藏）",
    )

    parser.add_argument(
        "--no-color",
        action="store_true",
        help="禁用终端颜色输出",
    )

    parser.add_argument(
        "--no-progress",
        action="store_true",
        help="禁用终端进度条显示",
    )

    parser.add_argument(
        "--no-risk-check",
        action="store_true",
        help="禁用风险审查功能",
    )

    parser.add_argument(
        "--no-save-history",
        action="store_true",
        help="不保存本次审查记录到历史",
    )

    parser.add_argument(
        "--history",
        action="store_true",
        help="查看审查历史记录",
    )

    parser.add_argument(
        "--history-limit",
        type=int,
        default=10,
        help="历史记录显示数量限制（默认: 10）",
    )

    parser.add_argument(
        "--list-versions",
        metavar="FILENAME",
        nargs="?",
        const="*",
        help="列出所有文件版本，可选指定文件名过滤",
    )

    parser.add_argument(
        "--version-info",
        metavar="FILEPATH",
        help="查看指定文件的版本信息",
    )

    parser.add_argument(
        "--notes",
        default="",
        help="为本次审查添加备注信息",
    )

    parser.add_argument(
        "-q", "--quiet",
        action="store_true",
        help="安静模式，仅输出报告，不输出进度信息",
    )

    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="详细模式，输出更多调试信息",
    )

    parser.add_argument(
        "--version",
        action="version",
        version="Contract Reviewer v3.0.0",
        help="显示版本信息并退出",
    )

    parser.add_argument(
        "--demo",
        action="store_true",
        help="使用内置示例合同运行演示",
    )

    return parser


def validate_args(args: argparse.Namespace) -> Optional[str]:
    """验证命令行参数"""
    if args.demo:
        return None

    if args.history or args.list_versions or args.version_info:
        return None

    template_path = args.template or args.template_opt
    review_path = args.review or args.review_opt

    if not template_path:
        return "必须指定标准合同模板文件路径"
    if not review_path:
        return "必须指定待审查合同文件路径"

    if not os.path.exists(template_path):
        return f"模板文件不存在: {template_path}"
    if not os.path.exists(review_path):
        return f"待审文件不存在: {review_path}"

    if not os.path.isfile(template_path):
        return f"模板路径不是文件: {template_path}"
    if not os.path.isfile(review_path):
        return f"待审路径不是文件: {review_path}"

    if not is_supported_format(template_path):
        ext = os.path.splitext(template_path)[1]
        return f"不支持的模板文件格式: {ext}（支持: .txt, .doc, .docx, .pdf）"
    if not is_supported_format(review_path):
        ext = os.path.splitext(review_path)[1]
        return f"不支持的待审文件格式: {ext}（支持: .txt, .doc, .docx, .pdf）"

    if args.similarity_threshold < 0.0 or args.similarity_threshold > 1.0:
        return "相似度阈值必须在 0.0 到 1.0 之间"

    if os.path.getsize(template_path) == 0:
        return f"模板文件为空: {template_path}"
    if os.path.getsize(review_path) == 0:
        return f"待审文件为空: {review_path}"

    return None


def print_history(
    vm: VersionManager,
    limit: int = 10,
    file_filter: Optional[str] = None,
    use_color: bool = True
):
    """显示审查历史记录"""
    records = vm.get_history(file_filter=file_filter, limit=limit)

    if not records:
        print_warning("暂无审查历史记录", use_color)
        return

    title = f"审查历史记录（最近 {len(records)} 条）"
    if use_color:
        print(f"\n{Color.BOLD}{Color.CYAN}{'=' * 60}{Color.RESET}")
        print(f"{Color.BOLD}{Color.CYAN}  {title}{Color.RESET}")
        print(f"{Color.BOLD}{Color.CYAN}{'=' * 60}{Color.RESET}\n")
    else:
        print(f"\n{'=' * 60}")
        print(f"  {title}")
        print(f"{'=' * 60}\n")

    header = f"{'序号':<4} {'时间':<20} {'模板文件':<25} {'待审文件':<25} {'变更':<8} {'风险':<8}"
    if use_color:
        print(f"{Color.BOLD}{Color.DIM}{header}{Color.RESET}")
        print(f"{Color.DIM}{'-' * 90}{Color.RESET}")
    else:
        print(header)
        print('-' * 90)

    for idx, r in enumerate(records, 1):
        t_base = os.path.basename(r.template_file)
        r_base = os.path.basename(r.review_file)
        t_base = t_base[:22] + "..." if len(t_base) > 25 else t_base
        r_base = r_base[:22] + "..." if len(r_base) > 25 else r_base

        changes = f"+{r.added_clauses}/-{r.deleted_clauses}/~{r.modified_clauses}"

        risk_str = ""
        if r.high_risk_clauses > 0:
            risk_str = f"🔴 {r.high_risk_clauses}"
        elif r.medium_risk_clauses > 0:
            risk_str = f"🟡 {r.medium_risk_clauses}"
        elif r.low_risk_clauses > 0:
            risk_str = f"🔵 {r.low_risk_clauses}"
        else:
            risk_str = "⚪ 0"

        line = f"{idx:<4} {r.date_str:<20} {t_base:<25} {r_base:<25} {changes:<10} {risk_str}"
        print(line)

    print()


def print_versions(
    vm: VersionManager,
    filename_filter: Optional[str] = None,
    limit: int = 20,
    use_color: bool = True
):
    """显示文件版本列表"""
    versions = vm.list_versions(filename_filter=filename_filter, limit=limit)

    if not versions:
        print_warning("暂无文件版本记录", use_color)
        return

    title = f"文件版本记录（共 {len(versions)} 个版本）"
    if use_color:
        print(f"\n{Color.BOLD}{Color.CYAN}{'=' * 70}{Color.RESET}")
        print(f"{Color.BOLD}{Color.CYAN}  {title}{Color.RESET}")
        print(f"{Color.BOLD}{Color.CYAN}{'=' * 70}{Color.RESET}\n")
    else:
        print(f"\n{'=' * 70}")
        print(f"  {title}")
        print(f"{'=' * 70}\n")

    header = f"{'文件名':<30} {'大小':<12} {'审查次数':<10} {'首次查看':<20} {'最近查看':<20}"
    if use_color:
        print(f"{Color.BOLD}{Color.DIM}{header}{Color.RESET}")
        print(f"{Color.DIM}{'-' * 95}{Color.RESET}")
    else:
        print(header)
        print('-' * 95)

    for v in versions:
        name = v.file_name[:27] + "..." if len(v.file_name) > 30 else v.file_name
        size = vm.format_size(v.file_size)
        line = f"{name:<30} {size:<12} {v.review_count:<10} {v.first_seen_str:<20} {v.last_reviewed_str:<20}"
        print(line)

    print()


def print_version_info(
    vm: VersionManager,
    filepath: str,
    use_color: bool = True
):
    """显示指定文件的版本详情"""
    version = vm.get_version_info(filepath)

    if not version:
        print_error(f"未找到文件版本信息: {filepath}", use_color)
        return

    if use_color:
        print(f"\n{Color.BOLD}{Color.CYAN}{'=' * 60}{Color.RESET}")
        print(f"{Color.BOLD}{Color.CYAN}  文件版本详情{Color.RESET}")
        print(f"{Color.BOLD}{Color.CYAN}{'=' * 60}{Color.RESET}\n")
    else:
        print(f"\n{'=' * 60}")
        print(f"  文件版本详情")
        print(f"{'=' * 60}\n")

    info_items = [
        ("文件名", version.file_name),
        ("文件哈希", version.file_hash[:32] + "..."),
        ("文件大小", vm.format_size(version.file_size)),
        ("首次查看", version.first_seen_str),
        ("最近查看", version.last_reviewed_str),
        ("审查次数", str(version.review_count)),
    ]

    for k, v in info_items:
        if use_color:
            key = f"{Color.CYAN}  {k}:{Color.RESET}"
            val = f"{Color.WHITE}{v}{Color.RESET}"
        else:
            key = f"  {k}:"
            val = v
        print(f"{key:<30} {val}")

    if version.review_ids:
        if use_color:
            print(f"\n{Color.MAGENTA}  相关审查记录:{Color.RESET}")
        else:
            print(f"\n  相关审查记录:")

        for rid in version.review_ids[-5:]:
            record = vm.get_record_by_id(rid)
            if record:
                other = os.path.basename(record.review_file)
                if record.review_file == filepath or record.review_hash == version.file_hash:
                    other = os.path.basename(record.template_file)
                print(f"    - {rid}（与 {other} 对比）")

    print()


def _print_risk_summary(risk_report: RiskReport, use_color: bool = True):
    """在终端显示风险审查汇总"""
    if not risk_report or risk_report.clauses_with_risk == 0:
        return

    level = risk_report.overall_risk_level

    if use_color:
        print(f"\n{Color.BOLD}{Color.RED}{'=' * 60}{Color.RESET}")
        print(f"{Color.BOLD}{Color.RED}  ⚠️  风险审查结果{Color.RESET}")
        print(f"{Color.BOLD}{Color.RED}{'=' * 60}{Color.RESET}\n")
    else:
        print(f"\n{'=' * 60}")
        print(f"  ⚠️  风险审查结果")
        print(f"{'=' * 60}\n")

    overall_str = f"综合风险等级: {level.icon} {level.label}"
    if use_color:
        color_map = {
            RiskLevel.HIGH: Color.BRIGHT_RED,
            RiskLevel.MEDIUM: Color.BRIGHT_YELLOW,
            RiskLevel.LOW: Color.BRIGHT_BLUE,
        }
        overall_str = f"{Color.BOLD}{color_map.get(level, Color.WHITE)}{overall_str}{Color.RESET}"
    print(f"  {overall_str}")
    print()

    stats_items = [
        ("🔴 高风险条款", risk_report.high_risk_clauses, RiskLevel.HIGH),
        ("🟡 中风险条款", risk_report.medium_risk_clauses, RiskLevel.MEDIUM),
        ("🔵 低风险条款", risk_report.low_risk_clauses, RiskLevel.LOW),
    ]

    for label, count, lvl in stats_items:
        if count > 0 or lvl == RiskLevel.LOW:
            if use_color:
                color_map = {
                    RiskLevel.HIGH: Color.BRIGHT_RED,
                    RiskLevel.MEDIUM: Color.BRIGHT_YELLOW,
                    RiskLevel.LOW: Color.BRIGHT_BLUE,
                }
                count_str = f"{Color.BOLD}{color_map.get(lvl, Color.WHITE)}{count}{Color.RESET}"
            else:
                count_str = str(count)
            print(f"  {label}: {count_str} 条")

    print(f"  📊 总风险命中: {risk_report.total_risk_hits} 处")
    print()

    if risk_report.sorted_clauses:
        print("  📋 风险条款详情:")
        print()

        for result in risk_report.sorted_clauses:
            if not result.has_risk:
                continue

            lvl = result.risk_level
            lvl_str = f"{lvl.icon} {lvl.label}"
            if use_color:
                color_map = {
                    RiskLevel.HIGH: Color.BRIGHT_RED,
                    RiskLevel.MEDIUM: Color.BRIGHT_YELLOW,
                    RiskLevel.LOW: Color.BRIGHT_BLUE,
                }
                lvl_str = f"{color_map.get(lvl, Color.WHITE)}{lvl_str}{Color.RESET}"

            title = result.clause_title or "(无标题)"
            print(f"    {lvl_str} 条款 #{result.clause_id}: {title}")

            for hit in result.hits[:3]:
                kw = hit.keyword
                kw_str = f"{kw.keyword}"
                if use_color:
                    kw_color = {
                        RiskLevel.HIGH: Color.BRIGHT_RED,
                        RiskLevel.MEDIUM: Color.BRIGHT_YELLOW,
                        RiskLevel.LOW: Color.BRIGHT_BLUE,
                    }
                    kw_str = f"{Color.BOLD}{kw_color.get(kw.level, Color.WHITE)}{kw.keyword}{Color.RESET}"
                desc = f" - {kw.description}" if kw.description else ""
                print(f"       • {kw_str}{desc}")

            if len(result.hits) > 3:
                print(f"       ... 还有 {len(result.hits) - 3} 个风险点")

            print()


def get_demo_contracts() -> Tuple[str, str, str, str]:
    """获取示例合同内容"""
    template_content = """服务合同（标准模板）

甲方：标准公司
乙方：服务商有限公司

第一条 服务内容
1.1 乙方应按照本合同约定为甲方提供专业的技术咨询服务。
1.2 服务范围包括但不限于：系统架构设计、代码审查、性能优化。
1.3 服务地点为甲方指定的办公场所。

第二条 服务期限
2.1 本合同服务期限自2024年1月1日起至2024年12月31日止。
2.2 如双方均无异议，合同到期后自动续期一年。

第三条 服务费用与支付
3.1 服务费用总额为人民币壹佰万元整（￥1,000,000.00）。
3.2 甲方应按季度支付服务费用，每季度支付人民币贰拾伍万元整。
3.3 乙方应在每季度初5个工作日内开具等额合法有效的发票。

第四条 保密条款
4.1 双方对在履行本合同过程中获知的对方商业秘密承担保密义务。
4.2 保密期限为合同终止后5年。
4.3 未经对方书面同意，任何一方不得向第三方披露任何保密信息。

第五条 违约责任
5.1 任何一方违反本合同约定的，应向守约方支付合同总额10%的违约金。
5.2 因违约给对方造成损失的，违约方还应承担相应的赔偿责任。
5.3 乙方逾期交付服务成果的，每逾期一日按合同总额的0.1%支付违约金。

第六条 不可抗力
6.1 因不可抗力导致本合同无法履行的，遭遇不可抗力一方不承担违约责任。
6.2 遭遇不可抗力的一方应在15日内书面通知对方。

第七条 争议解决
7.1 因本合同发生的争议，双方应友好协商解决。
7.2 协商不成的，任何一方可向甲方所在地人民法院提起诉讼。

第八条 其他条款
8.1 本合同一式两份，甲乙双方各执一份，具有同等法律效力。
8.2 本合同自双方法定代表人签字并盖章之日起生效。
"""

    review_content = """服务合同（待审查版本）

甲方：某某科技有限公司
乙方：供应商有限公司

第一条 服务内容
1.1 乙方应按照本合同约定为甲方提供专业的技术咨询服务。
1.2 服务范围包括但不限于：系统架构设计、代码审查、性能优化、安全评估。
1.3 服务地点为甲方指定的办公场所或远程线上服务。

第二条 服务期限
2.1 本合同服务期限自2024年3月1日起至2025年2月28日止。
2.2 如双方均无异议，合同到期后自动续期一年。续期费用由双方另行协商确定。

第三条 服务费用与支付
3.1 服务费用总额为人民币捌拾万元整（￥800,000.00）。
3.2 甲方应按月度支付服务费用，每月支付人民币陆万陆仟陆佰陆拾柒元整。
3.3 乙方应在每月初10个工作日内开具等额合法有效的增值税专用发票。
3.4 如甲方逾期支付，应按日万分之三支付滞纳金。

第四条 保密条款
4.1 双方对在履行本合同过程中获知的对方商业秘密承担保密义务。
4.2 保密期限为合同终止后3年。
4.3 未经对方书面同意，任何一方不得向第三方披露任何保密信息。但法律法规要求披露的除外。

第五条 知识产权
5.1 乙方在服务过程中产生的所有知识产权归甲方所有。
5.2 乙方不得将服务过程中产生的成果用于其他客户或项目。

第六条 违约责任
6.1 任何一方违反本合同约定的，应向守约方支付合同总额20%的违约金。
6.2 因违约给对方造成损失的，违约方还应承担相应的赔偿责任，包括但不限于直接损失和间接损失。
6.3 乙方逾期交付服务成果的，每逾期一日按合同总额的0.5%支付违约金。
6.4 甲方逾期付款超过30日的，乙方有权单方解除本合同。

第七条 不可抗力
7.1 因不可抗力导致本合同无法履行的，遭遇不可抗力一方不承担违约责任。
7.2 遭遇不可抗力的一方应在7日内书面通知对方，并提供相关证明文件。

第八条 争议解决
8.1 因本合同发生的争议，双方应友好协商解决。
8.2 协商不成的，任何一方可向北京仲裁委员会申请仲裁。

第九条 通知与送达
9.1 双方因履行本合同发出的通知应以书面形式作出。
9.2 通知以专人递送、快递或电子邮件方式送达。

第十条 其他条款
10.1 本合同一式四份，甲乙双方各执两份，具有同等法律效力。
10.2 本合同自双方法定代表人签字并盖章之日起生效。
10.3 本合同未尽事宜，双方可签订补充协议。补充协议与本合同具有同等法律效力。
"""

    return template_content, review_content, "示例模板合同.txt", "示例待审合同.txt"


def run_review(
    template_path: str,
    review_path: str,
    output_path: Optional[str] = None,
    encoding: str = "utf-8",
    similarity_threshold: float = 0.3,
    granularity: str = "char",
    use_nlp: bool = False,
    show_unchanged: bool = False,
    use_color: bool = True,
    quiet: bool = False,
    verbose: bool = False,
    demo_mode: bool = False,
    no_report: bool = False,
    enable_risk_check: bool = True,
    enable_progress: bool = True,
    save_history: bool = True,
    notes: str = "",
) -> int:
    """
    执行合同审查的主工作流程

    Returns:
        int: 退出码，0表示成功，非0表示失败
    """
    start_time = time.time()

    progress = create_progress(
        use_color=use_color,
        enabled=enable_progress,
        quiet=quiet,
    )

    vm = None
    if save_history and not demo_mode:
        try:
            vm = VersionManager()
        except Exception:
            vm = None

    risk_report: Optional[RiskReport] = None

    try:
        progress.start()

        if demo_mode:
            template_text, review_text, t_name, r_name = get_demo_contracts()
            template_path = t_name
            review_path = r_name
            template_tables = 0
            review_tables = 0
        else:
            progress.set_stage(0, os.path.basename(template_path))
            fmt = get_format_name(template_path)
            t_doc = read_document(template_path, encoding)
            template_text = t_doc.full_text
            template_tables = len(t_doc.tables)
            progress.finish_stage(f"提取了 {template_tables} 个表格")

            progress.set_stage(0, os.path.basename(review_path))
            fmt = get_format_name(review_path)
            r_doc = read_document(review_path, encoding)
            review_text = r_doc.full_text
            review_tables = len(r_doc.tables)
            progress.finish_stage(f"提取了 {review_tables} 个表格")

            if not quiet:
                if template_tables > 0:
                    print_success(f"  从模板合同中提取了 {template_tables} 个表格", use_color)
                if review_tables > 0:
                    print_success(f"  从待审合同中提取了 {review_tables} 个表格", use_color)

        progress.next_stage("条款分割中...")

        segmenter = ClauseSegmenter(use_nlp=use_nlp)
        template_clauses = segmenter.segment(template_text)
        progress.update(0.5, "模板合同已分割")
        review_clauses = segmenter.segment(review_text)
        progress.finish_stage(f"{len(template_clauses)} + {len(review_clauses)} 条")

        if not quiet:
            print_success(
                f"模板合同分割为 {len(template_clauses)} 条，待审合同分割为 {len(review_clauses)} 条",
                use_color
            )

        if verbose:
            for c in template_clauses:
                print(f"  [模板] #{c.id} {c.title or '(无标题)'} ({len(c.full_text)}字符)")
            for c in review_clauses:
                print(f"  [待审] #{c.id} {c.title or '(无标题)'} ({len(c.full_text)}字符)")

        progress.next_stage("条款对齐中...")

        aligner = ClauseAligner(similarity_threshold=similarity_threshold)
        aligned_pairs = aligner.align(template_clauses, review_clauses)

        matched_count = sum(1 for p in aligned_pairs if p.align_type == "matched")
        added_count = sum(1 for p in aligned_pairs if p.align_type == "added")
        deleted_count = sum(1 for p in aligned_pairs if p.align_type == "deleted")
        progress.finish_stage(f"{matched_count} 匹配/{added_count} 新增/{deleted_count} 删除")

        if not quiet:
            print_success(
                f"对齐完成: {matched_count} 条匹配，{added_count} 条新增，{deleted_count} 条删除",
                use_color
            )

        progress.next_stage("差异比对中...")

        differ = ClauseDiffer(granularity=granularity)
        diff_results = []
        total_pairs = len(aligned_pairs)
        for idx, pair in enumerate(aligned_pairs):
            diff = differ.diff_aligned_pair(pair)
            diff_results.append((diff, pair))
            if total_pairs > 0:
                progress.update(idx / total_pairs, f"处理 {idx + 1}/{total_pairs}")

        changed_count = sum(1 for d, _ in diff_results if d.has_changes)
        progress.finish_stage(f"{changed_count} 条有变更")

        if not quiet:
            print_success(f"差异分析完成: {changed_count} 条条款存在变更", use_color)

        if enable_risk_check:
            progress.next_stage("风险审查中...")

            kw_counts = get_risk_keywords_count()
            if not quiet:
                print_progress(
                    f"风险关键词库: {kw_counts['high']} 高风险 / {kw_counts['medium']} 中风险 / {kw_counts['low']} 低风险",
                    use_color
                )

            risk_checker = RiskChecker()
            progress.update(0.5, "扫描待审合同...")
            risk_report = risk_checker.check_clauses(review_clauses)
            progress.finish_stage(f"{risk_report.clauses_with_risk} 条含风险")

            if not quiet:
                if risk_report.clauses_with_risk > 0:
                    level = risk_report.overall_risk_level
                    print_warning(
                        f"风险审查完成: {risk_report.clauses_with_risk} 条存在风险，综合等级: {level.icon} {level.label}",
                        use_color
                    )
                else:
                    print_success("风险审查完成: 未发现风险点", use_color)

        progress.next_stage("生成报告中...")

        reporter = Reporter(
            use_color=use_color,
            show_unchanged=show_unchanged,
            show_context=True
        )

        if not demo_mode and not quiet:
            reporter.print_to_terminal(diff_results, template_path, review_path, risk_report)
        elif demo_mode:
            reporter.print_to_terminal(diff_results, template_path, review_path, risk_report)

        if enable_risk_check and risk_report and not quiet:
            _print_risk_summary(risk_report, use_color)

        if not no_report:
            if output_path is None:
                timestamp = time.strftime("%Y%m%d_%H%M%S")
                output_path = f"contract_diff_report_{timestamp}.md"

            try:
                reporter.save_markdown_report(
                    output_path,
                    diff_results,
                    template_path,
                    review_path,
                    risk_report
                )
                abs_output = os.path.abspath(output_path)
                print_success(f"Markdown报告已保存至: {abs_output}", use_color)
            except Exception as e:
                print_error(f"保存Markdown报告失败: {e}", use_color)

        if vm and not demo_mode:
            diff_stats = {
                "total": len(aligned_pairs),
                "matched": matched_count,
                "added": added_count,
                "deleted": deleted_count,
                "modified": sum(1 for d, _ in diff_results if d.change_type == "modified"),
                "unchanged": sum(1 for d, _ in diff_results if d.change_type == "unchanged"),
            }
            risk_stats = {}
            if risk_report:
                risk_stats = {
                    "high": risk_report.high_risk_clauses,
                    "medium": risk_report.medium_risk_clauses,
                    "low": risk_report.low_risk_clauses,
                }

            try:
                record = vm.save_review(
                    template_path,
                    review_path,
                    output_path if output_path else "",
                    diff_stats,
                    risk_stats,
                    notes
                )
                if not quiet:
                    print_success(f"审查记录已保存（ID: {record.id}）", use_color)
            except Exception as e:
                if verbose:
                    print_warning(f"保存历史记录失败: {e}", use_color)

        progress.complete()

        elapsed = time.time() - start_time
        if not quiet:
            print_success(f"审查完成，耗时 {elapsed:.2f} 秒", use_color)

        total_changes = sum(1 for d, _ in diff_results if d.has_changes)
        has_risk = risk_report is not None and risk_report.clauses_with_risk > 0
        if total_changes == 0 and not has_risk:
            return 0
        elif has_risk and risk_report and risk_report.overall_risk_level == RiskLevel.HIGH:
            return 2
        else:
            return 1

    except KeyboardInterrupt:
        print_warning("\n用户中断操作", use_color)
        return 130
    except Exception as e:
        print_error(f"执行失败: {e}", use_color)
        if verbose:
            import traceback
            traceback.print_exc()
        return 1


def main(argv: Optional[List[str]] = None) -> int:
    """主入口函数"""
    parser = create_parser()
    args = parser.parse_args(argv)

    use_color = not args.no_color
    quiet = args.quiet

    if args.history or args.list_versions or args.version_info:
        try:
            vm = VersionManager()
        except Exception as e:
            print_error(f"初始化版本管理器失败: {e}", use_color)
            return 1

        if args.history:
            print_history(vm, limit=args.history_limit, use_color=use_color)
            return 0

        if args.list_versions is not None:
            filter_file = None if args.list_versions == "*" else args.list_versions
            print_versions(vm, filename_filter=filter_file, use_color=use_color)
            return 0

        if args.version_info:
            print_version_info(vm, args.version_info, use_color=use_color)
            return 0

    if args.demo:
        return run_review(
            template_path="",
            review_path="",
            output_path=args.output,
            encoding=args.encoding,
            similarity_threshold=args.similarity_threshold,
            granularity=args.granularity,
            use_nlp=args.nlp,
            show_unchanged=args.show_unchanged,
            use_color=use_color,
            quiet=quiet,
            verbose=args.verbose,
            demo_mode=True,
            no_report=args.no_report,
            enable_risk_check=not args.no_risk_check,
            enable_progress=not args.no_progress,
            save_history=not args.no_save_history,
            notes=args.notes,
        )

    error = validate_args(args)
    if error:
        print_error(error, use_color)
        parser.print_help()
        return 2

    template_path = args.template or args.template_opt
    review_path = args.review or args.review_opt

    return run_review(
        template_path=template_path,
        review_path=review_path,
        output_path=args.output,
        encoding=args.encoding,
        similarity_threshold=args.similarity_threshold,
        granularity=args.granularity,
        use_nlp=args.nlp,
        show_unchanged=args.show_unchanged,
        use_color=use_color,
        quiet=quiet,
        verbose=args.verbose,
        demo_mode=False,
        no_report=args.no_report,
        enable_risk_check=not args.no_risk_check,
        enable_progress=not args.no_progress,
        save_history=not args.no_save_history,
        notes=args.notes,
    )


if __name__ == "__main__":
    sys.exit(main())
