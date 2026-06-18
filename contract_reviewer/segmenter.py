"""
条款智能分割模块
使用规则匹配 + 可选的NLP增强，将合同文本分割为独立的条款
"""

import re
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class Clause:
    """表示一个独立的合同条款"""
    id: int
    title: str
    content: str
    numbering: str = ""
    level: int = 0
    keywords: List[str] = field(default_factory=list)

    @property
    def full_text(self) -> str:
        if self.title:
            return f"{self.title}\n{self.content}".strip()
        return self.content.strip()

    def extract_keywords(self) -> List[str]:
        """从条款标题和内容中提取关键词"""
        if self.keywords:
            return self.keywords

        title_keywords = re.findall(
            r'[\u4e00-\u9fa5]{2,}', self.title
        ) if self.title else []

        content_keywords = re.findall(
            r'[\u4e00-\u9fa5]{2,}', self.content
        ) if self.content else []

        keyword_freq = {}
        for kw in title_keywords:
            keyword_freq[kw] = keyword_freq.get(kw, 0) + 3
        for kw in content_keywords:
            keyword_freq[kw] = keyword_freq.get(kw, 0) + 1

        sorted_kws = sorted(keyword_freq.items(), key=lambda x: x[1], reverse=True)
        self.keywords = [kw for kw, _ in sorted_kws[:20]]
        return self.keywords


class ClauseSegmenter:
    """
    合同条款智能分割器
    
    支持的编号格式:
    - 第X条 / 第XX条（中文数字或阿拉伯数字）
    - 第一条 / 第二条
    - 一、 二、 三、
    - 1.  2.  3. 
    - 1.1 1.2 2.1
    - （一） （二） （三）
    """

    CLAUSE_TITLE_KEYWORDS = [
        "保密", "违约", "责任", "付款", "结算", "交付", "验收", "质量",
        "期限", "终止", "解除", "争议", "管辖", "法律", "适用", "不可抗力",
        "知识产权", "转让", "变更", "修改", "补充", "通知", "送达",
        "生效", "签署", "效力", "解释", "其他", "附件", "定义", "服务",
        "合作", "技术", "货物", "产品", "价格", "报酬", "费用", "税费",
        "担保", "保证", "保险", "赔偿", "补偿", "损失", "机密", "信息",
        "员工", "人员", "劳务", "劳动", "权利", "义务", "标的", "数量",
        "地点", "方式", "标准", "检验", "包装", "运输", "风险", "所有权"
    ]

    NUMBERING_PATTERNS = [
        r'^第[零一二三四五六七八九十百千万\d]+[章节条款篇]',
        r'^[一二三四五六七八九十]+、',
        r'^\d+(\.\d+)*[\.、\s]',
        r'^[（(][一二三四五六七八九十\d]+[）)]',
        r'^[①②③④⑤⑥⑦⑧⑨⑩]',
        r'^[㈠㈡㈢㈣㈤㈥㈦㈧㈨㈩]',
    ]

    def __init__(self, use_nlp: bool = False):
        self.use_nlp = use_nlp
        self._nlp_initialized = False
        self._stopwords = None

        if self.use_nlp:
            self._init_nlp()

    def _init_nlp(self):
        """初始化NLP组件（延迟加载）"""
        try:
            import jieba
            self._jieba = jieba
            self._nlp_initialized = True
        except ImportError:
            print("警告: 未安装jieba，将使用基础分词方法。可运行: pip install jieba")
            self.use_nlp = False

        self._stopwords = set([
            "的", "了", "和", "与", "或", "及", "等", "在", "是", "有",
            "为", "以", "对", "向", "按", "本", "该", "此", "其", "各",
            "每", "一", "二", "三", "不", "可", "应", "当", "需", "须",
            "得", "将", "会", "要", "就", "都", "也", "并", "但", "而",
            "如", "若", "因", "所", "则", "且", "或", "者", "于", "上",
            "下", "中", "内", "外", "前", "后", "间", "时", "期", "日",
            "月", "年", "方", "双", "甲", "乙", "丙", "丁", "公司",
            "合同", "条款", "约定", "规定", "应当", "必须", "可以",
            "不得", "不能", "不会", "同意", "确认", "遵守", "履行",
            "根据", "按照", "依据", "关于", "对于", "包括", "涉及",
            "相关", "相应", "因此", "所以", "但是", "然而", "尽管",
        ])

    def _match_numbering(self, line: str) -> Optional[str]:
        """匹配行首的编号模式"""
        for pattern in self.NUMBERING_PATTERNS:
            match = re.match(pattern, line.strip())
            if match:
                return match.group()
        return None

    def _is_likely_title(self, line: str, numbering: Optional[str]) -> bool:
        """判断一行是否可能是条款标题"""
        stripped = line.strip()
        if not stripped:
            return False

        if numbering:
            title_part = stripped[len(numbering):].strip()
            if len(title_part) <= 30 and len(title_part) >= 2:
                if not re.search(r'[，。；！？,.!?;]', title_part):
                    return True
                for kw in self.CLAUSE_TITLE_KEYWORDS:
                    if kw in title_part:
                        return True

        for kw in self.CLAUSE_TITLE_KEYWORDS:
            if re.search(rf'^{kw}[条款章节]?[:：]?$', stripped):
                return True
            if re.search(rf'^{kw}协议$', stripped):
                return True

        return False

    def _extract_title(self, line: str, numbering: Optional[str]) -> str:
        """从一行中提取标题文本"""
        stripped = line.strip()
        if numbering:
            title = stripped[len(numbering):].strip()
            title = re.sub(r'^[\s:：一、]*', '', title)
            return title.strip(" :：")
        return stripped

    def _segment_lines(self, text: str) -> List[Clause]:
        """按行扫描进行基础分割"""
        lines = text.split('\n')
        clauses: List[Clause] = []
        current_clause: Optional[Clause] = None
        clause_id = 0

        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue

            numbering = self._match_numbering(line)
            is_title = self._is_likely_title(line, numbering)

            if is_title or (numbering and not current_clause):
                if current_clause:
                    current_clause.content = current_clause.content.strip()
                    clauses.append(current_clause)

                clause_id += 1
                title = self._extract_title(line, numbering) if is_title else ""

                level = self._calculate_level(numbering) if numbering else 0

                current_clause = Clause(
                    id=clause_id,
                    title=title,
                    content="",
                    numbering=numbering or "",
                    level=level
                )
            elif current_clause:
                current_clause.content += stripped + "\n"
            else:
                clause_id += 1
                current_clause = Clause(
                    id=clause_id,
                    title="前言/首部",
                    content=stripped + "\n"
                )

        if current_clause:
            current_clause.content = current_clause.content.strip()
            clauses.append(current_clause)

        return clauses

    def _calculate_level(self, numbering: str) -> int:
        """计算条款层级"""
        if not numbering:
            return 0
        if re.match(r'^第.+(章|篇)', numbering):
            return 0
        if re.match(r'^第.+(节)', numbering):
            return 1
        if re.match(r'^第.+条', numbering):
            return 2
        if re.match(r'^[一二三四五六七八九十]+、', numbering):
            return 2
        if re.match(r'^\d+\.', numbering):
            parts = numbering.split('.')
            return min(len([p for p in parts if p]), 5)
        if re.match(r'^[（(]', numbering):
            return 4
        return 3

    def _merge_short_clauses(self, clauses: List[Clause]) -> List[Clause]:
        """合并过短的无标题条款到前一条款"""
        if len(clauses) <= 1:
            return clauses

        merged: List[Clause] = []
        for clause in clauses:
            if (merged
                    and not clause.title
                    and len(clause.content) < 50
                    and len(clause.numbering) == 0):
                last = merged[-1]
                last.content += "\n" + clause.content
            else:
                merged.append(clause)
        return merged

    def _is_subclause_numbering(self, numbering: str) -> bool:
        """判断编号是否为子条款级别的编号"""
        if not numbering:
            return False
        if re.match(r'^\d+\.\d+', numbering):
            return True
        if re.match(r'^[（(]', numbering):
            return True
        if re.match(r'^[①②③④⑤⑥⑦⑧⑨⑩]', numbering):
            return True
        if re.match(r'^[㈠㈡㈢㈣㈤㈥㈦㈧㈨㈩]', numbering):
            return True
        if re.match(r'^[一二三四五六七八九十]+、', numbering):
            return False
        if re.match(r'^\d+[\.、\s]', numbering):
            m = re.match(r'^(\d+)[\.、\s]', numbering)
            if m:
                num = int(m.group(1))
                return num > 10
        return False

    def _merge_subclauses(self, clauses: List[Clause]) -> List[Clause]:
        """将子条款（1.1, 1.2, (1), (2)等）合并到上一级主条款"""
        if len(clauses) <= 1:
            return clauses

        merged: List[Clause] = []
        for clause in clauses:
            is_sub = self._is_subclause_numbering(clause.numbering)

            if merged and is_sub:
                last = merged[-1]
                sub_content = clause.numbering
                if clause.title:
                    sub_content += " " + clause.title
                if clause.content:
                    if sub_content.strip():
                        sub_content += "\n"
                    sub_content += clause.content
                if last.content and not last.content.endswith("\n"):
                    last.content += "\n"
                last.content += sub_content.strip()
            else:
                merged.append(clause)
        return merged

    def _enhance_with_nlp(self, clauses: List[Clause]) -> List[Clause]:
        """使用NLP增强分割结果（提取关键词等）"""
        for clause in clauses:
            if self._nlp_initialized and self.use_nlp:
                words = self._jieba.lcut(clause.full_text)
                filtered = [
                    w for w in words
                    if len(w) >= 2
                    and w not in (self._stopwords or set())
                    and re.match(r'^[\u4e00-\u9fa5a-zA-Z]+$', w)
                ]
                freq = {}
                for w in filtered:
                    freq[w] = freq.get(w, 0) + 1
                sorted_w = sorted(freq.items(), key=lambda x: x[1], reverse=True)
                clause.keywords = [w for w, _ in sorted_w[:20]]
            else:
                clause.extract_keywords()
        return clauses

    def segment(self, text: str) -> List[Clause]:
        """
        主分割方法：将合同文本分割为条款列表
        
        Args:
            text: 合同全文本
            
        Returns:
            List[Clause]: 分割后的条款列表
        """
        if not text or not text.strip():
            return []

        clauses = self._segment_lines(text)
        clauses = self._merge_subclauses(clauses)
        clauses = self._merge_short_clauses(clauses)
        clauses = self._enhance_with_nlp(clauses)

        return clauses

    def segment_from_file(self, filepath: str, encoding: str = "utf-8") -> List[Clause]:
        """从文件读取并分割"""
        with open(filepath, 'r', encoding=encoding, errors='ignore') as f:
            text = f.read()
        return self.segment(text)
