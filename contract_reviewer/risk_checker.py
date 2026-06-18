"""
风险审查模块
内置风险关键词库，自动扫描合同条款，识别风险点并判定风险等级
"""

import re
from dataclasses import dataclass, field
from typing import List, Dict, Set, Tuple, Optional
from collections import Counter
from enum import Enum


class RiskLevel(Enum):
    """风险等级"""
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def label(self) -> str:
        return {
            RiskLevel.HIGH: "高风险",
            RiskLevel.MEDIUM: "中风险",
            RiskLevel.LOW: "低风险",
        }[self]

    @property
    def color(self) -> str:
        return {
            RiskLevel.HIGH: "bright_red",
            RiskLevel.MEDIUM: "bright_yellow",
            RiskLevel.LOW: "bright_blue",
        }[self]

    @property
    def icon(self) -> str:
        return {
            RiskLevel.HIGH: "🔴",
            RiskLevel.MEDIUM: "🟡",
            RiskLevel.LOW: "🔵",
        }[self]

    @property
    def markdown_color(self) -> str:
        return {
            RiskLevel.HIGH: "#dc3545",
            RiskLevel.MEDIUM: "#fd7e14",
            RiskLevel.LOW: "#0d6efd",
        }[self]


@dataclass
class RiskKeyword:
    """风险关键词定义"""
    keyword: str
    level: RiskLevel
    category: str
    description: str = ""
    weight: float = 1.0

    def matches(self, text: str) -> bool:
        """检查关键词是否在文本中出现"""
        return self.keyword in text


@dataclass
class RiskHit:
    """单个风险命中记录"""
    keyword: RiskKeyword
    matched_text: str
    position: int
    clause_title: str = ""
    clause_id: int = -1


@dataclass
class ClauseRiskResult:
    """单条条款的风险审查结果"""
    clause_id: int
    clause_title: str
    risk_level: RiskLevel
    hits: List[RiskHit] = field(default_factory=list)
    risk_score: float = 0.0

    @property
    def has_risk(self) -> bool:
        return len(self.hits) > 0

    @property
    def high_risk_count(self) -> int:
        return sum(1 for h in self.hits if h.keyword.level == RiskLevel.HIGH)

    @property
    def medium_risk_count(self) -> int:
        return sum(1 for h in self.hits if h.keyword.level == RiskLevel.MEDIUM)

    @property
    def low_risk_count(self) -> int:
        return sum(1 for h in self.hits if h.keyword.level == RiskLevel.LOW)


@dataclass
class RiskReport:
    """完整的风险审查报告"""
    total_clauses: int = 0
    clauses_with_risk: int = 0
    high_risk_clauses: int = 0
    medium_risk_clauses: int = 0
    low_risk_clauses: int = 0
    total_risk_hits: int = 0
    clause_results: List[ClauseRiskResult] = field(default_factory=list)
    generated_at: str = ""

    @property
    def overall_risk_level(self) -> RiskLevel:
        """综合风险等级判定"""
        if self.high_risk_clauses > 0:
            return RiskLevel.HIGH
        elif self.medium_risk_clauses > 0:
            return RiskLevel.MEDIUM
        elif self.low_risk_clauses > 0:
            return RiskLevel.LOW
        return RiskLevel.LOW

    @property
    def sorted_clauses(self) -> List[ClauseRiskResult]:
        """按风险等级排序的条款列表"""
        level_order = {RiskLevel.HIGH: 0, RiskLevel.MEDIUM: 1, RiskLevel.LOW: 2}
        return sorted(
            self.clause_results,
            key=lambda r: (level_order[r.risk_level], -r.risk_score, r.clause_id)
        )


class RiskChecker:
    """
    合同风险审查器

    风险类别:
    - 责任类：无限责任、单方责任、连带责任等
    - 权利类：单方决定权、单方变更权等
    - 期限类：永久、无限期、长期等
    - 金额类：巨额赔偿、十倍赔偿、全额赔偿等
    - 违约类：自动续约、自动解除、单方解约权等
    - 保密类：永久保密、无限保密义务等
    - 诉讼类：对方所在地管辖、唯一管辖法院等
    """

    DEFAULT_KEYWORDS: List[RiskKeyword] = [
        # ===== 高风险 =====
        RiskKeyword("无限责任", RiskLevel.HIGH, "责任", "承担无限连带责任，风险极大", 2.0),
        RiskKeyword("无限连带责任", RiskLevel.HIGH, "责任", "承担无限连带责任，风险极大", 2.5),
        RiskKeyword("单方决定权", RiskLevel.HIGH, "权利", "对方拥有单方决定权，我方完全被动", 2.0),
        RiskKeyword("单方变更权", RiskLevel.HIGH, "权利", "对方可单方变更合同内容", 2.0),
        RiskKeyword("单方修改权", RiskLevel.HIGH, "权利", "对方可单方修改合同条款", 2.0),
        RiskKeyword("单方解除权", RiskLevel.HIGH, "违约", "对方可随时单方解除合同，无需理由", 2.0),
        RiskKeyword("巨额赔偿", RiskLevel.HIGH, "金额", "赔偿金额可能远超实际损失", 1.8),
        RiskKeyword("十倍赔偿", RiskLevel.HIGH, "金额", "十倍惩罚性赔偿条款", 2.0),
        RiskKeyword("全额赔偿", RiskLevel.HIGH, "金额", "全额赔偿包括间接损失，风险极大", 1.8),
        RiskKeyword("永久保密", RiskLevel.HIGH, "保密", "永久性保密义务，无期限限制", 2.0),
        RiskKeyword("无限保密", RiskLevel.HIGH, "保密", "无限期保密义务", 2.0),
        RiskKeyword("自动续约", RiskLevel.HIGH, "违约", "合同自动续约，可能造成被动延续", 1.5),
        RiskKeyword("自动续期", RiskLevel.HIGH, "违约", "合同自动续期，可能造成被动延续", 1.5),
        RiskKeyword("对方所在地", RiskLevel.HIGH, "诉讼", "约定对方所在地管辖，诉讼成本高", 1.5),
        RiskKeyword("唯一管辖法院", RiskLevel.HIGH, "诉讼", "限制管辖法院选择权", 1.5),
        RiskKeyword("不得异议", RiskLevel.HIGH, "权利", "剥夺异议权利", 1.8),
        RiskKeyword("不得抗辩", RiskLevel.HIGH, "权利", "剥夺抗辩权利", 2.0),
        RiskKeyword("放弃抗辩权", RiskLevel.HIGH, "权利", "主动放弃抗辩权利", 2.0),
        RiskKeyword("放弃上诉权", RiskLevel.HIGH, "权利", "主动放弃上诉权利", 2.0),
        RiskKeyword("放弃追索权", RiskLevel.HIGH, "权利", "主动放弃追索权利", 2.0),
        RiskKeyword("全部责任", RiskLevel.HIGH, "责任", "承担全部责任，排除对方责任", 1.8),
        RiskKeyword("一切责任", RiskLevel.HIGH, "责任", "承担一切责任，排除对方责任", 1.8),

        # ===== 中风险 =====
        RiskKeyword("连带责任", RiskLevel.MEDIUM, "责任", "承担连带责任，需谨慎评估", 1.2),
        RiskKeyword("单方调整", RiskLevel.MEDIUM, "权利", "对方可单方调整价格或内容", 1.2),
        RiskKeyword("长期", RiskLevel.MEDIUM, "期限", "长期合同，期限不明确", 0.8),
        RiskKeyword("不超过合同总额", RiskLevel.MEDIUM, "金额", "赔偿上限为合同总额，需关注总额", 0.8),
        RiskKeyword("保密期限为合同终止后", RiskLevel.MEDIUM, "保密", "保密期限较长，需关注具体年限", 0.8),
        RiskKeyword("逾期付款违约金", RiskLevel.MEDIUM, "违约", "逾期付款需支付违约金，需关注比例", 0.6),
        RiskKeyword("逾期交付违约金", RiskLevel.MEDIUM, "违约", "逾期交付需支付违约金，需关注比例", 0.6),
        RiskKeyword("违约金上限", RiskLevel.MEDIUM, "金额", "违约金有上限约定", 0.5),
        RiskKeyword("因不可抗力", RiskLevel.MEDIUM, "违约", "不可抗力条款，需关注免责范围", 0.4),
        RiskKeyword("有权随时", RiskLevel.MEDIUM, "权利", "对方有权随时采取行动", 1.0),
        RiskKeyword("不得转让", RiskLevel.MEDIUM, "权利", "限制合同权利转让", 0.6),
        RiskKeyword("不得分包", RiskLevel.MEDIUM, "权利", "限制分包", 0.6),
        RiskKeyword("书面同意", RiskLevel.MEDIUM, "权利", "需对方书面同意，可能被刁难", 0.5),
        RiskKeyword("最终解释权", RiskLevel.MEDIUM, "权利", "对方拥有最终解释权", 1.2),
        RiskKeyword("单方确定", RiskLevel.MEDIUM, "权利", "由对方单方确定标准", 1.2),

        # ===== 低风险（建议关注）=====
        RiskKeyword("未尽事宜", RiskLevel.LOW, "其他", "未尽事宜条款，建议补充约定", 0.3),
        RiskKeyword("另行协商", RiskLevel.LOW, "其他", "需另行协商，存在不确定性", 0.3),
        RiskKeyword("另行约定", RiskLevel.LOW, "其他", "需另行约定，存在不确定性", 0.3),
        RiskKeyword("视情况", RiskLevel.LOW, "其他", "视情况而定，存在不确定性", 0.4),
        RiskKeyword("适当方式", RiskLevel.LOW, "其他", "方式不明确，建议具体化", 0.3),
        RiskKeyword("合理期限", RiskLevel.LOW, "期限", "期限约定不明确，建议具体", 0.3),
        RiskKeyword("相应的", RiskLevel.LOW, "其他", "表述模糊，建议明确", 0.2),
        RiskKeyword("等相关费用", RiskLevel.LOW, "金额", "费用范围不明确", 0.4),
        RiskKeyword("包括但不限于", RiskLevel.LOW, "其他", "开放式列举，需关注范围", 0.2),
        RiskKeyword("不少于", RiskLevel.LOW, "金额", "最低限额约定", 0.3),
        RiskKeyword("不低于", RiskLevel.LOW, "金额", "最低标准约定", 0.3),
        RiskKeyword("不高于", RiskLevel.LOW, "金额", "最高标准约定", 0.3),
    ]

    def __init__(self, custom_keywords: Optional[List[RiskKeyword]] = None):
        self.keywords: List[RiskKeyword] = []
        self.keywords.extend(self.DEFAULT_KEYWORDS)
        if custom_keywords:
            self.keywords.extend(custom_keywords)

        self._category_map: Dict[str, List[RiskKeyword]] = {}
        for kw in self.keywords:
            self._category_map.setdefault(kw.category, []).append(kw)

    @property
    def categories(self) -> List[str]:
        """获取所有风险类别"""
        return sorted(self._category_map.keys())

    def get_keywords_by_category(self, category: str) -> List[RiskKeyword]:
        """按类别获取关键词"""
        return self._category_map.get(category, [])

    def check_text(self, text: str) -> List[RiskHit]:
        """扫描一段文本，找出所有风险关键词命中"""
        hits = []
        if not text:
            return hits

        for kw in self.keywords:
            pos = 0
            while True:
                found = text.find(kw.keyword, pos)
                if found == -1:
                    break
                matched_text = kw.keyword
                context_start = max(0, found - 10)
                context_end = min(len(text), found + len(kw.keyword) + 10)
                context = text[context_start:context_end]

                hit = RiskHit(
                    keyword=kw,
                    matched_text=context,
                    position=found,
                )
                hits.append(hit)
                pos = found + len(kw.keyword)

        return hits

    def check_clause(self, clause) -> ClauseRiskResult:
        """审查单条条款"""
        hits = self.check_text(clause.full_text)

        if not hits:
            return ClauseRiskResult(
                clause_id=clause.id,
                clause_title=clause.title or "(无标题)",
                risk_level=RiskLevel.LOW,
                hits=[],
                risk_score=0.0
            )

        has_high = any(h.keyword.level == RiskLevel.HIGH for h in hits)
        has_medium = any(h.keyword.level == RiskLevel.MEDIUM for h in hits)
        has_low = any(h.keyword.level == RiskLevel.LOW for h in hits)

        if has_high:
            level = RiskLevel.HIGH
        elif has_medium:
            level = RiskLevel.MEDIUM
        elif has_low:
            level = RiskLevel.LOW
        else:
            level = RiskLevel.LOW

        score = sum(h.keyword.weight for h in hits)

        result = ClauseRiskResult(
            clause_id=clause.id,
            clause_title=clause.title or "(无标题)",
            risk_level=level,
            hits=hits,
            risk_score=score
        )

        for hit in hits:
            hit.clause_id = clause.id
            hit.clause_title = clause.title or "(无标题)"

        return result

    def check_clauses(self, clauses: List) -> RiskReport:
        """审查所有条款，生成完整风险报告"""
        from datetime import datetime

        report = RiskReport(
            total_clauses=len(clauses),
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )

        for clause in clauses:
            result = self.check_clause(clause)
            report.clause_results.append(result)

            if result.has_risk:
                report.clauses_with_risk += 1
                report.total_risk_hits += len(result.hits)

                if result.risk_level == RiskLevel.HIGH:
                    report.high_risk_clauses += 1
                elif result.risk_level == RiskLevel.MEDIUM:
                    report.medium_risk_clauses += 1
                elif result.risk_level == RiskLevel.LOW:
                    report.low_risk_clauses += 1

        return report


def get_risk_keywords_count() -> Dict[str, int]:
    """获取各等级风险关键词数量统计"""
    counts = {
        "high": sum(1 for kw in RiskChecker.DEFAULT_KEYWORDS if kw.level == RiskLevel.HIGH),
        "medium": sum(1 for kw in RiskChecker.DEFAULT_KEYWORDS if kw.level == RiskLevel.MEDIUM),
        "low": sum(1 for kw in RiskChecker.DEFAULT_KEYWORDS if kw.level == RiskLevel.LOW),
    }
    counts["total"] = sum(counts.values())
    return counts
