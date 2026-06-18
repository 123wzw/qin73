"""
文件读取模块
支持 .txt / .docx / .pdf 格式的合同文件自动识别与文本提取
同时提取文档中的表格内容，转换为结构化文本
"""

import os
import re
from typing import List, Tuple, Optional, Dict
from dataclasses import dataclass, field


@dataclass
class TableData:
    """表示一个提取出的表格"""
    rows: List[List[str]] = field(default_factory=list)
    caption: str = ""

    def to_text(self) -> str:
        if not self.rows:
            return ""
        lines = []
        if self.caption:
            lines.append(f"[表格: {self.caption}]")
        else:
            lines.append("[表格]")
        for row in self.rows:
            cells = [cell.strip().replace('\n', ' ') for cell in row]
            lines.append("| " + " | ".join(cells) + " |")
        return "\n".join(lines)

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def cell_count(self) -> int:
        return sum(len(row) for row in self.rows)


@dataclass
class DocumentContent:
    """从文件中提取的完整文档内容"""
    text: str = ""
    tables: List[TableData] = field(default_factory=list)
    source_file: str = ""
    source_format: str = ""

    @property
    def full_text(self) -> str:
        return self.text

    @property
    def has_tables(self) -> bool:
        return len(self.tables) > 0


def _read_txt(filepath: str, encoding: str = "utf-8") -> DocumentContent:
    """读取纯文本文件"""
    with open(filepath, 'r', encoding=encoding, errors='ignore') as f:
        text = f.read()
    return DocumentContent(
        text=text,
        source_file=filepath,
        source_format="txt"
    )


def _read_docx(filepath: str) -> DocumentContent:
    """读取 .docx 文件，提取段落文本和表格"""
    from docx import Document
    from docx.table import Table as DocxTable

    doc = Document(filepath)
    text_parts = []
    tables = []

    body = doc.element.body
    prev_was_table = False

    for child in body:
        tag = child.tag.split('}')[-1] if '}' in child.tag else child.tag

        if tag == 'p':
            from docx.text.paragraph import Paragraph
            para = Paragraph(child, doc)
            text = para.text.strip()
            if text:
                text_parts.append(text)
                prev_was_table = False

        elif tag == 'tbl':
            for table_obj in doc.tables:
                if table_obj._element is child:
                    table_data = _extract_docx_table(table_obj)
                    if table_data.rows:
                        tables.append(table_data)
                        text_parts.append(table_data.to_text())
                    break
            prev_was_table = True

    return DocumentContent(
        text="\n".join(text_parts),
        tables=tables,
        source_file=filepath,
        source_format="docx"
    )


def _extract_docx_table(table_obj) -> TableData:
    """从 python-docx 的 Table 对象中提取表格数据"""
    rows_data = []
    for row in table_obj.rows:
        cells = []
        for cell in row.cells:
            cell_text = cell.text.strip().replace('\n', ' ')
            cells.append(cell_text)
        if any(c for c in cells):
            rows_data.append(cells)

    max_cols = max((len(r) for r in rows_data), default=0)
    normalized = []
    for row in rows_data:
        while len(row) < max_cols:
            row.append("")
        normalized.append(row[:max_cols])

    return TableData(rows=normalized)


def _read_pdf(filepath: str) -> DocumentContent:
    """读取 .pdf 文件，提取文本和表格"""
    import pdfplumber

    text_parts = []
    tables = []

    with pdfplumber.open(filepath) as pdf:
        for page_num, page in enumerate(pdf.pages):
            page_text = page.extract_text()
            if page_text:
                cleaned = _clean_pdf_text(page_text)
                if cleaned:
                    text_parts.append(cleaned)

            page_tables = page.extract_tables()
            for table_rows in page_tables:
                if table_rows and len(table_rows) > 0:
                    cleaned_rows = []
                    for row in table_rows:
                        cleaned_row = []
                        for cell in (row or []):
                            cell_text = (cell or "").strip().replace('\n', ' ')
                            cleaned_row.append(cell_text)
                        if any(c for c in cleaned_row):
                            cleaned_rows.append(cleaned_row)

                    if cleaned_rows:
                        max_cols = max((len(r) for r in cleaned_rows), default=0)
                        normalized = []
                        for row in cleaned_rows:
                            while len(row) < max_cols:
                                row.append("")
                            normalized.append(row[:max_cols])
                        table_data = TableData(
                            rows=normalized,
                            caption=f"第{page_num + 1}页"
                        )
                        tables.append(table_data)
                        text_parts.append(table_data.to_text())

    return DocumentContent(
        text="\n\n".join(text_parts),
        tables=tables,
        source_file=filepath,
        source_format="pdf"
    )


def _clean_pdf_text(text: str) -> str:
    """清理PDF提取的文本，处理常见的排版问题"""
    if not text:
        return ""

    lines = text.split('\n')
    cleaned = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        stripped = re.sub(r'\s+', ' ', stripped)
        cleaned.append(stripped)

    return "\n".join(cleaned)


def read_document(
    filepath: str,
    encoding: str = "utf-8"
) -> DocumentContent:
    """
    自动识别文件格式并提取文本和表格

    支持格式: .txt, .docx, .pdf

    Args:
        filepath: 文件路径
        encoding: 文本文件编码（仅对.txt有效）

    Returns:
        DocumentContent: 包含文本和表格的文档内容对象
    """
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"文件不存在: {filepath}")

    ext = os.path.splitext(filepath)[1].lower()

    if ext == '.txt':
        return _read_txt(filepath, encoding)
    elif ext == '.docx':
        return _read_docx(filepath)
    elif ext == '.doc':
        return _read_doc_legacy(filepath)
    elif ext == '.pdf':
        return _read_pdf(filepath)
    else:
        return _read_txt(filepath, encoding)


def _read_doc_legacy(filepath: str) -> DocumentContent:
    """
    读取旧版 .doc 文件
    尝试多种方式，按优先级：python-docx（有时能读）-> textract -> 纯文本回退
    """
    try:
        return _read_docx(filepath)
    except Exception:
        pass

    try:
        import subprocess
        result = subprocess.run(
            ['antiword', filepath],
            capture_output=True, text=True, timeout=30
        )
        if result.returncode == 0 and result.stdout.strip():
            return DocumentContent(
                text=result.stdout,
                source_file=filepath,
                source_format="doc"
            )
    except Exception:
        pass

    try:
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            raw = f.read()
        clean = re.sub(r'[^\u4e00-\u9fa5a-zA-Z0-9\s，。；：、！？""''（）【】《》\n\r\t。，、；：？！""''（）—…·￥%]', ' ', raw)
        clean = re.sub(r' +', ' ', clean)
        clean = re.sub(r'\n\s*\n', '\n', clean)
        lines = [l.strip() for l in clean.split('\n') if l.strip()]
        return DocumentContent(
            text="\n".join(lines),
            source_file=filepath,
            source_format="doc"
        )
    except Exception as e:
        raise RuntimeError(f"无法读取 .doc 文件 '{filepath}'，建议先转换为 .docx 格式。错误: {e}")


def is_supported_format(filepath: str) -> bool:
    """检查文件格式是否受支持"""
    ext = os.path.splitext(filepath)[1].lower()
    return ext in ('.txt', '.doc', '.docx', '.pdf')


def get_format_name(filepath: str) -> str:
    """获取文件格式名称"""
    ext = os.path.splitext(filepath)[1].lower()
    format_map = {
        '.txt': '纯文本',
        '.doc': 'Word文档(旧版)',
        '.docx': 'Word文档',
        '.pdf': 'PDF文档',
    }
    return format_map.get(ext, '未知格式')
