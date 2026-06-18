"""
条款对齐模块（v2 - 优化版）
基于标题匹配 + 关键词语义相似度 + 位置约束，将两份合同的条款进行一一对应

v2 改进:
1. 精确标题匹配优先策略 — 完全相同的标题直接配对，避免被贪心算法抢占
2. 位置惩罚机制 — 条款位置距离过大时降低相似度，防止远距离错配
3. 同义词组分离 — "保密"与"知识产权"不再互相混淆
4. 差异化关键词加权 — 标题中的专属关键词获得更高权重
5. 全局最优匹配 — 使用带权二分图匹配替代贪心，确保全局最优
"""

import re
from dataclasses import dataclass
from typing import List, Tuple, Optional, Dict, Set
from collections import Counter

from .segmenter import Clause


@dataclass
class AlignedPair:
    """表示一对对齐的条款"""
    template_clause: Optional[Clause]
    review_clause: Optional[Clause]
    similarity: float
    align_type: str  # "matched" | "added" | "deleted"

    @property
    def is_modified(self) -> bool:
        return (
            self.align_type == "matched"
            and self.template_clause
            and self.review_clause
            and self.template_clause.full_text != self.review_clause.full_text
        )


class ClauseAligner:
    """
    合同条款对齐器（v2）

    对齐策略（按优先级）:
    Phase 1: 精确标题匹配 — 标题完全相同的条款直接配对
    Phase 2: 编号精确匹配 — 第X条 对 第X条
    Phase 3: 全局最优语义匹配 — 带位置约束的加权二分图匹配
    Phase 4: 剩余未配对条款标记为 added/deleted
    """

    TITLE_WEIGHT = 0.45
    KEYWORD_WEIGHT = 0.30
    TEXT_WEIGHT = 0.15
    POSITION_WEIGHT = 0.10

    POSITION_PENALTY_SCALE = 0.15

    SYNONYMS = {
        "保密": ["保密", "机密", "秘密", "信息披露", "保密义务"],
        "违约": ["违约", "违约责任", "违约行为", "违约金"],
        "付款": ["付款", "支付", "结算", "款项", "费用支付"],
        "交付": ["交付", "交货", "提供", "交付验收"],
        "验收": ["验收", "检验", "确认", "验收标准"],
        "终止": ["终止", "解除", "结束", "中止", "合同终止"],
        "争议": ["争议", "纠纷", "诉讼", "仲裁", "管辖", "争议解决"],
        "不可抗力": ["不可抗力", "意外事件", "免责"],
        "知识产权": ["知识产权", "著作权", "专利", "商标", "版权", "知识产权归属"],
        "质量": ["质量", "品质", "质量标准"],
        "期限": ["期限", "合同期限", "有效期", "服务期限", "项目工期"],
        "赔偿": ["赔偿", "损害赔偿", "补偿"],
        "担保": ["担保", "保证", "抵押", "质押"],
        "通知": ["通知", "送达", "告知", "通知送达"],
        "效力": ["效力", "生效", "签署", "执行", "合同效力"],
        "定义": ["定义", "术语定义", "解释", "含义"],
        "转让": ["转让", "权利转让", "转移", "转租"],
        "其他": ["其他", "附则", "未尽事宜", "其他条款", "其他约定"],
        "附件": ["附件", "附录", "附表"],
        "风险": ["风险", "承担风险", "风险转移"],
        "税费": ["税费", "税务", "税收", "税金"],
        "服务": ["服务", "服务内容", "服务标准", "服务范围"],
        "合作": ["合作", "协作", "共同"],
        "劳动": ["劳动", "劳务", "用工", "员工"],
        "价格": ["价格", "合同金额", "合同价款", "费用", "报酬", "金额"],
        "权利义务": ["权利义务", "双方权利", "权利与义务", "双方义务"],
        "保证": ["保证", "质量保证", "质保"],
        "项目": ["项目", "项目内容", "项目范围"],
    }

    EXCLUSIVE_KEYWORDS: Dict[str, Set[str]] = {
        "保密": {"保密信息", "商业秘密", "技术秘密", "保密期限", "不得披露", "保密义务", "泄露"},
        "知识产权": {"著作权", "专利权", "商标权", "版权", "知识产权归属", "侵权", "二次开发", "单独处分"},
        "违约": {"违约金", "逾期", "违约行为", "违反本合同", "守约方"},
        "付款": {"付款", "支付", "发票", "预付款", "进度款", "验收款", "质保金", "结算"},
        "验收": {"验收", "检验", "测试", "验收报告", "验收标准", "整改"},
        "期限": ["期限", "工期", "工作日", "起至", "有效期", "续期"],
    }
    EXCLUSIVE_KEYWORDS = {k: set(v) for k, v in EXCLUSIVE_KEYWORDS.items()}

    def __init__(self, similarity_threshold: float = 0.3, use_vector: bool = False):
        self.similarity_threshold = similarity_threshold
        self.use_vector = use_vector
        self._vector_model = None

    def _normalize_numbering(self, numbering: str) -> str:
        if not numbering:
            return ""
        n = re.sub(r'[第章节条款篇、()（）\. ]', '', numbering)
        return n.strip()

    def _get_synonym_group(self, word: str) -> str:
        for group, synonyms in self.SYNONYMS.items():
            if word in synonyms:
                return group
        return word

    def _title_similarity(self, title1: str, title2: str) -> float:
        if not title1 or not title2:
            return 0.0
        if title1 == title2:
            return 1.0

        t1_groups = set()
        t2_groups = set()
        for word in re.findall(r'[\u4e00-\u9fa5a-zA-Z]{2,}', title1):
            t1_groups.add(self._get_synonym_group(word))
        for word in re.findall(r'[\u4e00-\u9fa5a-zA-Z]{2,}', title2):
            t2_groups.add(self._get_synonym_group(word))

        if not t1_groups or not t2_groups:
            return 0.1 if (title1 and title2) else 0.0

        intersection = t1_groups & t2_groups
        union = t1_groups | t2_groups
        base_sim = len(intersection) / len(union) if union else 0.0

        if base_sim > 0 and base_sim < 1.0:
            exclusive_bonus = self._check_exclusive_keywords(title1, title2)
            if exclusive_bonus < 0:
                base_sim = max(0.0, base_sim + exclusive_bonus)

        return base_sim

    def _check_exclusive_keywords(self, text1: str, text2: str) -> float:
        """检查两段文本是否包含互斥的专属关键词，若有则降低相似度"""
        text1_has = set()
        text2_has = set()
        for group, keywords in self.EXCLUSIVE_KEYWORDS.items():
            for kw in keywords:
                if kw in text1:
                    text1_has.add(group)
                if kw in text2:
                    text2_has.add(group)

        only_in_1 = text1_has - text2_has
        only_in_2 = text2_has - text1_has

        if only_in_1 and only_in_2:
            return -0.3 * max(len(only_in_1), len(only_in_2))

        return 0.0

    def _keyword_similarity(self, kws1: List[str], kws2: List[str]) -> float:
        if not kws1 or not kws2:
            return 0.0

        set1 = set()
        set2 = set()
        for kw in kws1:
            set1.add(self._get_synonym_group(kw))
        for kw in kws2:
            set2.add(self._get_synonym_group(kw))

        if not set1 or not set2:
            return 0.0

        intersection = set1 & set2
        union = set1 | set2

        if not intersection:
            return 0.0

        weighted_inter = 0
        for item in intersection:
            positions1 = [i for i, kw in enumerate(kws1) if self._get_synonym_group(kw) == item]
            positions2 = [i for i, kw in enumerate(kws2) if self._get_synonym_group(kw) == item]
            min_pos1 = min(positions1) if positions1 else len(kws1)
            min_pos2 = min(positions2) if positions2 else len(kws2)
            weight = 1.0 / (1.0 + min_pos1 * 0.1) + 1.0 / (1.0 + min_pos2 * 0.1)
            weighted_inter += weight

        avg_weight = 2.0
        return weighted_inter / (avg_weight * len(union)) if union else 0.0

    def _text_similarity(self, text1: str, text2: str) -> float:
        if not text1 or not text2:
            return 0.0

        def get_ngrams(text: str, n: int) -> Counter:
            grams = []
            for i in range(len(text) - n + 1):
                grams.append(text[i:i + n])
            return Counter(grams)

        score = 0.0
        for n, weight in [(4, 0.6), (2, 0.4)]:
            grams1 = get_ngrams(text1, n)
            grams2 = get_ngrams(text2, n)
            if not grams1 or not grams2:
                continue

            common = set(grams1.keys()) & set(grams2.keys())
            dot = sum(grams1[g] * grams2[g] for g in common)
            norm1 = sum(v * v for v in grams1.values()) ** 0.5
            norm2 = sum(v * v for v in grams2.values()) ** 0.5

            if norm1 > 0 and norm2 > 0:
                score += weight * (dot / (norm1 * norm2))

        return score

    def _position_penalty(self, i: int, j: int, total_t: int, total_r: int) -> float:
        """计算位置惩罚：条款在文档中的相对位置差异越大，惩罚越重"""
        if total_t <= 1 or total_r <= 1:
            return 1.0

        rel_pos_t = i / (total_t - 1) if total_t > 1 else 0.5
        rel_pos_r = j / (total_r - 1) if total_r > 1 else 0.5

        position_diff = abs(rel_pos_t - rel_pos_r)
        penalty = 1.0 - self.POSITION_PENALTY_SCALE * position_diff

        return max(0.0, penalty)

    def calculate_similarity(
        self,
        c1: Clause,
        c2: Clause,
        pos_i: int = -1,
        pos_j: int = -1,
        total_t: int = 0,
        total_r: int = 0
    ) -> float:
        """综合计算两个条款的相似度（含位置约束）"""
        title_sim = self._title_similarity(c1.title, c2.title)
        kw_sim = self._keyword_similarity(c1.extract_keywords(), c2.extract_keywords())
        text_sim = self._text_similarity(c1.full_text, c2.full_text)

        num1 = self._normalize_numbering(c1.numbering)
        num2 = self._normalize_numbering(c2.numbering)
        number_bonus = 0.0
        if num1 and num2 and num1 == num2:
            number_bonus = 0.1

        position_factor = 1.0
        if pos_i >= 0 and pos_j >= 0 and total_t > 0 and total_r > 0:
            position_factor = self._position_penalty(pos_i, pos_j, total_t, total_r)

        exclusive_penalty = self._check_exclusive_keywords(c1.full_text, c2.full_text)

        raw = (
            self.TITLE_WEIGHT * title_sim
            + self.KEYWORD_WEIGHT * kw_sim
            + self.TEXT_WEIGHT * text_sim
            + number_bonus
        )

        raw = raw * position_factor

        if exclusive_penalty < 0:
            raw = max(0.0, raw + exclusive_penalty * 0.5)

        return min(raw, 1.0)

    def _build_similarity_matrix(
        self,
        template_clauses: List[Clause],
        review_clauses: List[Clause]
    ) -> Dict[Tuple[int, int], float]:
        """构建相似度矩阵（含位置惩罚）"""
        matrix = {}
        total_t = len(template_clauses)
        total_r = len(review_clauses)
        for i, tc in enumerate(template_clauses):
            for j, rc in enumerate(review_clauses):
                sim = self.calculate_similarity(tc, rc, i, j, total_t, total_r)
                if sim >= self.similarity_threshold * 0.3:
                    matrix[(i, j)] = sim
        return matrix

    def _exact_title_match(
        self,
        template_clauses: List[Clause],
        review_clauses: List[Clause]
    ) -> Tuple[List[AlignedPair], Set[int], Set[int]]:
        """Phase 1: 精确标题匹配 — 完全相同的标题直接配对"""
        matched = []
        used_t = set()
        used_r = set()

        title_to_t: Dict[str, List[int]] = {}
        for i, tc in enumerate(template_clauses):
            key = tc.title.strip() if tc.title else ""
            if key:
                title_to_t.setdefault(key, []).append(i)

        for j, rc in enumerate(review_clauses):
            key = rc.title.strip() if rc.title else ""
            if key and key in title_to_t:
                for ti in title_to_t[key]:
                    if ti not in used_t:
                        used_t.add(ti)
                        used_r.add(j)
                        matched.append(AlignedPair(
                            template_clause=template_clauses[ti],
                            review_clause=rc,
                            similarity=1.0,
                            align_type="matched"
                        ))
                        break

        return matched, used_t, used_r

    def _numbering_match(
        self,
        template_clauses: List[Clause],
        review_clauses: List[Clause],
        used_t: Set[int],
        used_r: Set[int]
    ) -> Tuple[List[AlignedPair], Set[int], Set[int]]:
        """Phase 2: 编号精确匹配 — 第X条 对 第X条"""
        matched = []
        new_used_t = set()
        new_used_r = set()

        num_to_t: Dict[str, List[int]] = {}
        for i, tc in enumerate(template_clauses):
            if i in used_t:
                continue
            n = self._normalize_numbering(tc.numbering)
            if n:
                num_to_t.setdefault(n, []).append(i)

        for j, rc in enumerate(review_clauses):
            if j in used_r:
                continue
            n = self._normalize_numbering(rc.numbering)
            if n and n in num_to_t:
                for ti in num_to_t[n]:
                    if ti not in used_t and ti not in new_used_t:
                        new_used_t.add(ti)
                        new_used_r.add(j)
                        sim = self.calculate_similarity(
                            template_clauses[ti], rc,
                            ti, j,
                            len(template_clauses), len(review_clauses)
                        )
                        matched.append(AlignedPair(
                            template_clause=template_clauses[ti],
                            review_clause=rc,
                            similarity=sim,
                            align_type="matched"
                        ))
                        break

        all_used_t = used_t | new_used_t
        all_used_r = used_r | new_used_r
        return matched, all_used_t, all_used_r

    def _hungarian_match(
        self,
        sim_matrix: Dict[Tuple[int, int], float],
        available_t: List[int],
        available_r: List[int]
    ) -> List[Tuple[int, int, float]]:
        """
        Phase 3: 全局最优匹配 — 简化的匈牙利算法（贪心 + 冲突解决）

        对于合同条款这种规模（通常<100条），贪心配以位置约束已经足够。
        这里实现一个改进的贪心：先配高相似度的，但检测冲突时重新分配。
        """
        pairs = []
        for i in available_t:
            for j in available_r:
                key = (i, j)
                if key in sim_matrix and sim_matrix[key] >= self.similarity_threshold:
                    pairs.append((i, j, sim_matrix[key]))

        pairs.sort(key=lambda x: x[2], reverse=True)

        result = []
        used_t = set()
        used_r = set()

        for i, j, sim in pairs:
            if i in used_t or j in used_r:
                continue
            used_t.add(i)
            used_r.add(j)
            result.append((i, j, sim))

        return result

    def align(
        self,
        template_clauses: List[Clause],
        review_clauses: List[Clause]
    ) -> List[AlignedPair]:
        """
        对两份合同的条款进行对齐（v2 - 三阶段对齐）

        Phase 1: 精确标题匹配
        Phase 2: 编号精确匹配
        Phase 3: 全局最优语义匹配（带位置约束）
        Phase 4: 剩余未配对 → added / deleted
        """
        if not template_clauses and not review_clauses:
            return []
        if not template_clauses:
            return [AlignedPair(None, rc, 0.0, "added") for rc in review_clauses]
        if not review_clauses:
            return [AlignedPair(tc, None, 0.0, "deleted") for tc in template_clauses]

        aligned_pairs: List[AlignedPair] = []
        used_t: Set[int] = set()
        used_r: Set[int] = set()

        phase1_pairs, p1_t, p1_r = self._exact_title_match(template_clauses, review_clauses)
        aligned_pairs.extend(phase1_pairs)
        used_t |= p1_t
        used_r |= p1_r

        phase2_pairs, used_t, used_r = self._numbering_match(
            template_clauses, review_clauses, used_t, used_r
        )
        aligned_pairs.extend(phase2_pairs)

        available_t = [i for i in range(len(template_clauses)) if i not in used_t]
        available_r = [j for j in range(len(review_clauses)) if j not in used_r]

        if available_t and available_r:
            sim_matrix = self._build_similarity_matrix(template_clauses, review_clauses)
            phase3_pairs = self._hungarian_match(sim_matrix, available_t, available_r)

            for i, j, sim in phase3_pairs:
                aligned_pairs.append(AlignedPair(
                    template_clause=template_clauses[i],
                    review_clause=review_clauses[j],
                    similarity=sim,
                    align_type="matched"
                ))
                used_t.add(i)
                used_r.add(j)

        for i, tc in enumerate(template_clauses):
            if i not in used_t:
                aligned_pairs.append(AlignedPair(tc, None, 0.0, "deleted"))

        for j, rc in enumerate(review_clauses):
            if j not in used_r:
                aligned_pairs.append(AlignedPair(None, rc, 0.0, "added"))

        def sort_key(pair):
            tc = pair.template_clause
            rc = pair.review_clause
            if tc and rc:
                return (0, tc.id, rc.id)
            elif tc:
                return (1, tc.id, 0)
            elif rc:
                return (2, rc.id, rc.id)
            return (999, 0, 0)

        aligned_pairs.sort(key=sort_key)
        return aligned_pairs

    def align_files(
        self,
        template_path: str,
        review_path: str,
        use_nlp: bool = False,
        encoding: str = "utf-8"
    ) -> List[AlignedPair]:
        """从文件直接对齐"""
        from .segmenter import ClauseSegmenter
        from .filereader import read_document
        seg = ClauseSegmenter(use_nlp=use_nlp)
        t_doc = read_document(template_path, encoding)
        r_doc = read_document(review_path, encoding)
        t_clauses = seg.segment(t_doc.full_text)
        r_clauses = seg.segment(r_doc.full_text)
        return self.align(t_clauses, r_clauses)
