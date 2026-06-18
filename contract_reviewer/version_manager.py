"""
历史版本管理模块
记录合同审查历史，支持版本列表查询和历史记录回溯
"""

import os
import json
import hashlib
import shutil
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Optional, Tuple
from datetime import datetime
from pathlib import Path


@dataclass
class ReviewRecord:
    """单次审查记录"""
    id: str
    timestamp: str
    template_file: str
    template_hash: str
    review_file: str
    review_hash: str
    output_report: str = ""
    total_clauses: int = 0
    matched_clauses: int = 0
    added_clauses: int = 0
    deleted_clauses: int = 0
    modified_clauses: int = 0
    unchanged_clauses: int = 0
    high_risk_clauses: int = 0
    medium_risk_clauses: int = 0
    low_risk_clauses: int = 0
    notes: str = ""

    @property
    def date_str(self) -> str:
        try:
            dt = datetime.strptime(self.timestamp, "%Y%m%d_%H%M%S")
            return dt.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            return self.timestamp

    @property
    def total_changes(self) -> int:
        return self.added_clauses + self.deleted_clauses + self.modified_clauses


@dataclass
class FileVersion:
    """单个文件的版本信息"""
    file_hash: str
    file_name: str
    file_size: int
    first_seen: str
    last_reviewed: str
    review_count: int
    review_ids: List[str] = field(default_factory=list)

    @property
    def first_seen_str(self) -> str:
        try:
            dt = datetime.strptime(self.first_seen, "%Y%m%d_%H%M%S")
            return dt.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            return self.first_seen

    @property
    def last_reviewed_str(self) -> str:
        try:
            dt = datetime.strptime(self.last_reviewed, "%Y%m%d_%H%M%S")
            return dt.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            return self.last_reviewed


class VersionManager:
    """
    合同版本管理器

    数据存储结构:
    contract_reviewer_data/
    ├── history.json           # 审查历史记录列表
    ├── versions.json          # 文件版本索引（按文件哈希）
    ├── archive/               # 归档的合同文件副本
    │   ├── {hash}_{filename}
    └── reports/               # 历史报告归档
        └── {timestamp}_{name}.md
    """

    def __init__(self, base_dir: Optional[str] = None):
        if base_dir is None:
            base_dir = os.path.join(
                os.path.expanduser("~"),
                ".contract_reviewer",
                "data"
            )

        self.base_dir = base_dir
        self.history_file = os.path.join(base_dir, "history.json")
        self.versions_file = os.path.join(base_dir, "versions.json")
        self.archive_dir = os.path.join(base_dir, "archive")
        self.reports_dir = os.path.join(base_dir, "reports")

        self._ensure_dirs()
        self._load_data()

    def _ensure_dirs(self):
        """确保必要的目录存在"""
        for d in [self.base_dir, self.archive_dir, self.reports_dir]:
            os.makedirs(d, exist_ok=True)

        for f in [self.history_file, self.versions_file]:
            if not os.path.exists(f):
                self._save_json(f, [])

    def _load_data(self):
        """加载数据"""
        self.history: List[ReviewRecord] = []
        self.versions: Dict[str, FileVersion] = {}

        try:
            history_data = self._load_json(self.history_file)
            for item in history_data:
                self.history.append(ReviewRecord(**item))
        except Exception:
            self.history = []

        try:
            versions_data = self._load_json(self.versions_file)
            for file_hash, item in versions_data.items():
                self.versions[file_hash] = FileVersion(**item)
        except Exception:
            self.versions = {}

    @staticmethod
    def _load_json(filepath: str):
        if not os.path.exists(filepath):
            return []
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)

    def _save_json(self, filepath: str, data):
        tmp_file = filepath + ".tmp"
        with open(tmp_file, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_file, filepath)

    @staticmethod
    def calculate_file_hash(filepath: str) -> str:
        """计算文件SHA256哈希"""
        hasher = hashlib.sha256()
        with open(filepath, 'rb') as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                hasher.update(chunk)
        return hasher.hexdigest()

    @staticmethod
    def _generate_id() -> str:
        """生成记录ID"""
        return datetime.now().strftime("%Y%m%d_%H%M%S")

    def _archive_file(self, filepath: str, file_hash: str) -> str:
        """归档文件副本到数据目录"""
        if not os.path.exists(filepath):
            return ""

        filename = os.path.basename(filepath)
        archive_name = f"{file_hash[:16]}_{filename}"
        archive_path = os.path.join(self.archive_dir, archive_name)

        if not os.path.exists(archive_path):
            try:
                shutil.copy2(filepath, archive_path)
            except Exception:
                pass

        return archive_path

    def save_review(
        self,
        template_path: str,
        review_path: str,
        output_report: str = "",
        diff_stats: Optional[Dict] = None,
        risk_stats: Optional[Dict] = None,
        notes: str = ""
    ) -> ReviewRecord:
        """
        保存一次审查记录

        Args:
            template_path: 模板文件路径
            review_path: 待审查文件路径
            output_report: 输出报告路径
            diff_stats: 差异统计字典
            risk_stats: 风险统计字典
            notes: 备注信息

        Returns:
            ReviewRecord: 保存的审查记录
        """
        record_id = self._generate_id()
        timestamp = record_id

        template_hash = self.calculate_file_hash(template_path) if os.path.exists(template_path) else ""
        review_hash = self.calculate_file_hash(review_path) if os.path.exists(review_path) else ""

        record = ReviewRecord(
            id=record_id,
            timestamp=timestamp,
            template_file=os.path.abspath(template_path),
            template_hash=template_hash,
            review_file=os.path.abspath(review_path),
            review_hash=review_hash,
            output_report=os.path.abspath(output_report) if output_report else "",
            notes=notes,
        )

        if diff_stats:
            record.total_clauses = diff_stats.get("total", 0)
            record.matched_clauses = diff_stats.get("matched", 0)
            record.added_clauses = diff_stats.get("added", 0)
            record.deleted_clauses = diff_stats.get("deleted", 0)
            record.modified_clauses = diff_stats.get("modified", 0)
            record.unchanged_clauses = diff_stats.get("unchanged", 0)

        if risk_stats:
            record.high_risk_clauses = risk_stats.get("high", 0)
            record.medium_risk_clauses = risk_stats.get("medium", 0)
            record.low_risk_clauses = risk_stats.get("low", 0)

        self._archive_file(template_path, template_hash)
        self._archive_file(review_path, review_hash)

        self.history.append(record)
        self._update_version(record, template_path, template_hash, True)
        self._update_version(record, review_path, review_hash, False)

        self._save_history()
        self._save_versions()

        return record

    def _update_version(
        self,
        record: ReviewRecord,
        filepath: str,
        file_hash: str,
        is_template: bool
    ):
        """更新文件版本信息"""
        if not file_hash:
            return

        file_size = os.path.getsize(filepath) if os.path.exists(filepath) else 0
        file_name = os.path.basename(filepath)
        timestamp = record.timestamp

        if file_hash in self.versions:
            version = self.versions[file_hash]
            version.last_reviewed = timestamp
            version.review_count += 1
            if record.id not in version.review_ids:
                version.review_ids.append(record.id)
        else:
            self.versions[file_hash] = FileVersion(
                file_hash=file_hash,
                file_name=file_name,
                file_size=file_size,
                first_seen=timestamp,
                last_reviewed=timestamp,
                review_count=1,
                review_ids=[record.id]
            )

    def _save_history(self):
        """保存历史记录"""
        data = [asdict(r) for r in self.history]
        self._save_json(self.history_file, data)

    def _save_versions(self):
        """保存版本索引"""
        data = {h: asdict(v) for h, v in self.versions.items()}
        self._save_json(self.versions_file, data)

    def get_history(
        self,
        file_filter: Optional[str] = None,
        limit: int = 0,
        reverse: bool = True
    ) -> List[ReviewRecord]:
        """
        查询审查历史

        Args:
            file_filter: 文件名过滤（可选）
            limit: 返回数量限制（0表示不限制）
            reverse: 是否按时间倒序

        Returns:
            List[ReviewRecord]: 审查记录列表
        """
        records = list(self.history)

        if file_filter:
            records = [
                r for r in records
                if file_filter in os.path.basename(r.template_file)
                or file_filter in os.path.basename(r.review_file)
            ]

        if reverse:
            records.reverse()

        if limit > 0:
            records = records[:limit]

        return records

    def get_reviews_for_file(
        self,
        filepath_or_hash: str
    ) -> List[ReviewRecord]:
        """
        查询某个文件的所有审查记录

        Args:
            filepath_or_hash: 文件路径或文件哈希

        Returns:
            List[ReviewRecord]: 涉及该文件的审查记录
        """
        if os.path.exists(filepath_or_hash):
            file_hash = self.calculate_file_hash(filepath_or_hash)
        else:
            file_hash = filepath_or_hash

        results = []
        for r in self.history:
            if r.template_hash == file_hash or r.review_hash == file_hash:
                results.append(r)
        results.sort(key=lambda r: r.timestamp, reverse=True)
        return results

    def get_version_info(
        self,
        filepath_or_hash: str
    ) -> Optional[FileVersion]:
        """
        获取文件的版本信息

        Args:
            filepath_or_hash: 文件路径或文件哈希

        Returns:
            Optional[FileVersion]: 版本信息（如果存在）
        """
        if os.path.exists(filepath_or_hash):
            file_hash = self.calculate_file_hash(filepath_or_hash)
        else:
            file_hash = filepath_or_hash

        return self.versions.get(file_hash)

    def list_versions(
        self,
        filename_filter: Optional[str] = None,
        limit: int = 0
    ) -> List[FileVersion]:
        """
        列出所有文件版本

        Args:
            filename_filter: 文件名过滤
            limit: 返回数量限制

        Returns:
            List[FileVersion]: 文件版本列表
        """
        versions = list(self.versions.values())
        versions.sort(key=lambda v: v.last_reviewed, reverse=True)

        if filename_filter:
            versions = [
                v for v in versions
                if filename_filter.lower() in v.file_name.lower()
            ]

        if limit > 0:
            versions = versions[:limit]

        return versions

    def get_record_by_id(self, record_id: str) -> Optional[ReviewRecord]:
        """根据ID获取审查记录"""
        for r in self.history:
            if r.id == record_id:
                return r
        return None

    def delete_record(self, record_id: str) -> bool:
        """删除指定的审查记录"""
        for i, r in enumerate(self.history):
            if r.id == record_id:
                del self.history[i]
                self._save_history()
                return True
        return False

    def clear_history(self) -> int:
        """
        清空所有历史记录（保留归档文件）

        Returns:
            int: 删除的记录数量
        """
        count = len(self.history)
        self.history = []
        self.versions = {}
        self._save_history()
        self._save_versions()
        return count

    def stats(self) -> Dict:
        """获取版本管理统计信息"""
        return {
            "total_reviews": len(self.history),
            "total_versions": len(self.versions),
            "archive_dir_size": self._get_dir_size(self.archive_dir),
            "reports_dir_size": self._get_dir_size(self.reports_dir),
            "base_dir": self.base_dir,
        }

    def _get_dir_size(self, dirpath: str) -> int:
        """获取目录大小（字节）"""
        total = 0
        for dirpath, _, filenames in os.walk(dirpath):
            for f in filenames:
                fp = os.path.join(dirpath, f)
                try:
                    total += os.path.getsize(fp)
                except Exception:
                    pass
        return total

    def format_size(self, size_bytes: int) -> str:
        """格式化大小显示"""
        if size_bytes < 1024:
            return f"{size_bytes} B"
        elif size_bytes < 1024 * 1024:
            return f"{size_bytes / 1024:.1f} KB"
        elif size_bytes < 1024 * 1024 * 1024:
            return f"{size_bytes / (1024 * 1024):.1f} MB"
        else:
            return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"
