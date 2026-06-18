"""
差异比对模块
对已对齐的条款进行精细差异对比，找出新增、删除、修改的内容
"""

import re
import difflib
from dataclasses import dataclass, field
from typing import List, Tuple, Optional, Dict, Any
from enum import Enum


class DiffType(Enum):
    EQUAL = "equal"
    INSERT = "insert"
    DELETE = "delete"
    REPLACE = "replace"


@dataclass
class DiffSegment:
    """一个差异片段"""
    diff_type: DiffType
    text: str
    start_pos_old: int = 0
    start_pos_new: int = 0

    @property
    def is_change(self) -> bool:
        return self.diff_type != DiffType.EQUAL


@dataclass
class ClauseDiffResult:
    """单条条款的完整差异结果"""
    change_type: str  # "unchanged" | "modified" | "added" | "deleted"
    title_old: str = ""
    title_new: str = ""
    title_diff: List[DiffSegment] = field(default_factory=list)
    content_diff: List[DiffSegment] = field(default_factory=list)
    similarity: float = 0.0
    stats: Dict[str, int] = field(default_factory=dict)

    @property
    def has_changes(self) -> bool:
        return self.change_type != "unchanged"

    @property
    def insert_count(self) -> int:
        return self.stats.get("insert", 0)

    @property
    def delete_count(self) -> int:
        return self.stats.get("delete", 0)

    @property
    def replace_count(self) -> int:
        return self.stats.get("replace", 0)


class ClauseDiffer:
    """
    条款差异对比器

    支持多种粒度的对比：
    - 字符级（最精细）
    - 词组级
    - 句子级
    """

    SENTENCE_SPLIT_RE = re.compile(r'(?<=[。；;!?！？\n])')
    PUNCTUATION = set('，。；：；、！？,.!?;:()（）""「」『』\n\t ')

    def __init__(self, granularity: str = "char"):
        self.granularity = granularity

    def _split_tokens(self, text: str) -> List[str]:
        if self.granularity == "sentence":
            return self._split_sentences(text)
        elif self.granularity == "word":
            return self._split_words(text)
        else:
            return list(text)

    def _join_tokens(self, tokens: List[str]) -> str:
        if self.granularity == "sentence":
            return "".join(tokens)
        elif self.granularity == "word":
            return "".join(tokens)
        else:
            return "".join(tokens)

    def _split_sentences(self, text: str) -> List[str]:
        """按句子切分"""
        raw = self.SENTENCE_SPLIT_RE.split(text)
        result = []
        buffer = ""
        for part in raw:
            buffer += part
            if len(buffer) > 0:
                result.append(buffer)
                buffer = ""
        if buffer:
            result.append(buffer)
        return [s for s in result if s]

    def _split_words(self, text: str) -> List[str]:
        """按词组切分（中文按字符序列+标点分开）"""
        tokens = []
        current = ""
        for ch in text:
            if ch in self.PUNCTUATION:
                if current:
                    tokens.append(current)
                    current = ""
                tokens.append(ch)
            else:
                current += ch
        if current:
            tokens.append(current)
        return tokens

    def _diff_sequences(
        self,
        old_tokens: List[str],
        new_tokens: List[str]
    ) -> List[Tuple[str, int, int, int, int]]:
        """使用SequenceMatcher获取差异序列"""
        matcher = difflib.SequenceMatcher(
            None, old_tokens, new_tokens, autojunk=False
        )
        return list(matcher.get_opcodes())

    def _build_diff_segments(
        self,
        opcodes,
        old_tokens: List[str],
        new_tokens: List[str]
    ) -> List[DiffSegment]:
        """将opcodes转换为DiffSegment列表"""
        segments = []
        for tag, i1, i2, j1, j2 in opcodes:
            if tag == "equal":
                if i2 > i1:
                    text = self._join_tokens(old_tokens[i1:i2])
                    segments.append(DiffSegment(DiffType.EQUAL, text, i1, j1))
            elif tag == "insert":
                text = self._join_tokens(new_tokens[j1:j2])
                segments.append(DiffSegment(DiffType.INSERT, text, i1, j1))
            elif tag == "delete":
                text = self._join_tokens(old_tokens[i1:i2])
                segments.append(DiffSegment(DiffType.DELETE, text, i1, j1))
            elif tag == "replace":
                text_old = self._join_tokens(old_tokens[i1:i2])
                text_new = self._join_tokens(new_tokens[j1:j2])
                segments.append(DiffSegment(DiffType.REPLACE, text_old, i1, j1))
                segments.append(DiffSegment(DiffType.REPLACE, text_new, i1, j1))
        return segments

    def _merge_small_segments(
        self,
        segments: List[DiffSegment],
        min_equal_length: int = 3
    ) -> List[DiffSegment]:
        """合并过短的equal片段，使其上下文，防止碎片化"""
        if len(segments) <= 2:
            return segments

        merged: List[DiffSegment] = []
        i = 0
        while i < len(segments):
            seg = segments[i]
            if (seg.diff_type == DiffType.EQUAL and len(seg.text) < min_equal_length and merged and i + 1 < len(segments)):
                prev = merged[-1]
                next_seg = segments[i + 1]

                if prev.diff_type in (DiffType.DELETE, DiffType.REPLACE):
                    prev.text += seg.text
                    if next_seg.diff_type in (DiffType.INSERT, DiffType.REPLACE):
                        next_seg.text = prev.text[:len(prev.text)]
                        next_seg.text += seg.text + next_seg.text
                        merged[-1] = DiffSegment(
                            prev.diff_type,
                            prev.text + seg.text,
                            prev.start_pos_old,
                            prev.start_pos_new
                        )
                        segments[i + 1] = DiffSegment(
                            next_seg.diff_type,
                            next_seg.text,
                            next_seg.start_pos_old,
                            next_seg.start_pos_new
                        )
                    else:
                        merged[-1] = DiffSegment(
                            prev.diff_type,
                            prev.text + seg.text,
                            prev.start_pos_old,
                            prev.start_pos_new
                        )
                    i += 1
                    continue
                elif next_seg.diff_type in (DiffType.INSERT, DiffType.REPLACE):
                    segments[i + 1] = DiffSegment(
                        next_seg.diff_type,
                        seg.text + next_seg.text,
                        next_seg.start_pos_old,
                        next_seg.start_pos_new
                    )
                    i += 1
                    continue

            merged.append(seg)
            i += 1

        return merged

    def diff_text(self, old_text: str, new_text: str) -> List[DiffSegment]:
        """对比两段文本，得到差异片段"""
        if old_text == new_text:
            if old_text:
                return [DiffSegment(DiffType.EQUAL, old_text, 0, 0)]
            return []

        old_tokens = self._split_tokens(old_text)
        new_tokens = self._split_tokens(new_text)

        if not old_tokens and not new_tokens:
            return []
        if not old_tokens:
            return [DiffSegment(DiffType.INSERT, new_text, 0, 0)]
        if not new_tokens:
            return [DiffSegment(DiffType.DELETE, old_text, 0, 0)]

        opcodes = self._diff_sequences(old_tokens, new_tokens)
        segments = self._build_diff_segments(opcodes, old_tokens, new_tokens)
        return segments

    def _calc_similarity(self, text1: str, text2: str) -> float:
        """计算两段文本相似度"""
        if not text1 and not text2:
            return 1.0
        if not text1 or not text2:
            return 0.0
        if text1 == text2:
            return 1.0
        return difflib.SequenceMatcher(None, text1, text2).ratio()

    def _calc_stats(self, segments: List[DiffSegment]) -> Dict[str, int]:
        """统计差异类型数量"""
        stats = {"equal": 0, "insert": 0, "delete": 0, "replace": 0}
        for seg in segments:
            if seg.diff_type == DiffType.EQUAL:
                stats["equal"] += 1
            elif seg.diff_type == DiffType.INSERT:
                stats["insert"] += 1
            elif seg.diff_type == DiffType.DELETE:
                stats["delete"] += 1
            elif seg.diff_type == DiffType.REPLACE:
                stats["replace"] += 1
        return stats

    def diff_clause_pair(
        self,
        old_title: str,
        old_content: str,
        new_title: str,
        new_content: str
    ) -> ClauseDiffResult:
        """
        对比一对条款（标题和内容分开对比）
        """
        title_diff = self.diff_text(old_title, new_title)
        content_diff = self.diff_text(old_content, new_content)

        full_old = f"{old_title}\n{old_content}"
        full_new = f"{new_title}\n{new_content}"
        similarity = self._calc_similarity(full_old, full_new)

        all_segments = title_diff + content_diff
        stats = self._calc_stats(all_segments)

        any_title_changed = any(
            s.is_change for s in title_diff
        )
        any_content_changed = any(
            s.is_change for s in content_diff
        )

        if any_title_changed or any_content_changed:
            change_type = "modified"
        else:
            change_type = "unchanged"

        return ClauseDiffResult(
            change_type=change_type,
            title_old=old_title,
            title_new=new_title,
            title_diff=title_diff,
            content_diff=content_diff,
            similarity=similarity,
            stats=stats
        )

    def diff_aligned_pair(
        self,
        aligned_pair
    ) -> ClauseDiffResult:
        """根据对齐结果进行差异对比"""
        from .aligner import AlignedPair

        tc = aligned_pair.template_clause
        rc = aligned_pair.review_clause

        if aligned_pair.align_type == "added" and rc:
            full = ClauseDiffResult(
                change_type="added",
                title_old="",
                title_new=rc.title,
                title_diff=[DiffSegment(DiffType.INSERT, rc.title, 0, 0)] if rc.title else [],
                content_diff=[DiffSegment(DiffType.INSERT, rc.content, 0, 0)] if rc.content else [],
                similarity=0.0,
                stats=self._calc_stats(
                    ([DiffSegment(DiffType.INSERT, rc.title)] if rc.title else [])
                    + ([DiffSegment(DiffType.INSERT, rc.content)] if rc.content else [])
                )
            )
            return full

        if aligned_pair.align_type == "deleted" and tc:
            result = ClauseDiffResult(
                change_type="deleted",
                title_old=tc.title,
                title_new="",
                title_diff=[DiffSegment(DiffType.DELETE, tc.title, 0, 0)] if tc.title else [],
                content_diff=[DiffSegment(DiffType.DELETE, tc.content, 0, 0)] if tc.content else [],
                similarity=0.0,
                stats=self._calc_stats(
                    ([DiffSegment(DiffType.DELETE, tc.title)] if tc.title else [])
                    + ([DiffSegment(DiffType.DELETE, tc.content)] if tc.content else [])
                )
            )
            return result

        if tc and rc:
            return self.diff_clause_pair(
                tc.title,
                tc.content,
                rc.title,
                rc.content
            )

        return ClauseDiffResult(change_type="unchanged")

    def diff_all(
        self,
        aligned_pairs: List
    ) -> List[ClauseDiffResult]:
        """对所有对齐结果批量对比"""
        results = []
        for pair in aligned_pairs:
            diff = self.diff_aligned_pair(pair)
            results.append(diff)
        return results
