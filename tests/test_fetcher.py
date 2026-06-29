"""
抓取器模块单元测试
重点测试纯函数逻辑：Cookie 解析、aweme 解析、增量过滤
"""
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from fetcher import (
    _parse_cookies,
    _default_query_params,
    DouyinFetcher,
    load_processed_records,
    save_processed_records,
    filter_new_items,
    mark_processed,
)


class TestParseCookies:
    """Cookie 解析测试"""

    def test_empty_string(self) -> None:
        result = _parse_cookies("")
        assert result == {}

    def test_single_cookie(self) -> None:
        result = _parse_cookies("sessionid=abc123")
        assert result == {"sessionid": "abc123"}

    def test_multiple_cookies(self) -> None:
        result = _parse_cookies("a=1; b=2; c=3")
        assert result == {"a": "1", "b": "2", "c": "3"}

    def test_cookies_with_spaces(self) -> None:
        result = _parse_cookies(" a = 1 ; b = 2 ")
        assert result == {"a": "1", "b": "2"}

    def test_cookies_with_extra_equals(self) -> None:
        """包含额外等号的 Cookie 值（如 base64 token）"""
        result = _parse_cookies("token=a=b=c; uid=123")
        assert result == {"token": "a=b=c", "uid": "123"}


class TestDefaultQueryParams:
    """默认查询参数测试"""

    def test_returns_dict(self) -> None:
        params = _default_query_params()
        assert isinstance(params, dict)

    def test_contains_required_fields(self) -> None:
        params = _default_query_params()
        assert "aid" in params
        assert "device_platform" in params
        assert params["device_platform"] == "webapp"
        assert params["platform"] == "PC"


class TestParseAweme:
    """作品解析测试"""

    def test_video_aweme(self) -> None:
        """解析视频类型作品"""
        raw = {
            "aweme_id": "123456789",
            "desc": "Python 异步编程入门",
            "media_type": 4,  # video
            "author": {"nickname": "技术达人", "uid": "uid_001"},
            "create_time": 1718000000,
            "video": {
                "duration": 300000,
                "cover": {"url_list": ["https://example.com/cover.jpg"]},
                "play_addr": {"url_list": ["https://example.com/play.mp4"]},
            },
        }
        result = DouyinFetcher.parse_aweme(raw)
        assert result["aweme_id"] == "123456789"
        assert result["media_type"] == "video"
        assert result["desc"] == "Python 异步编程入门"
        assert result["author_name"] == "技术达人"
        assert result["author_id"] == "uid_001"
        assert result["create_time"] == 1718000000
        assert result["video_cover"] == "https://example.com/cover.jpg"
        assert result["video_play_url"] == "https://example.com/play.mp4"
        assert result["duration"] == 300000
        assert result["images"] == []
        assert "video" in result["share_url"]

    def test_image_aweme(self) -> None:
        """解析图文类型作品（含 images 字段）"""
        raw = {
            "aweme_id": "987654321",
            "desc": "设计灵感合集",
            "media_type": 2,  # image
            "author": {"nickname": "设计师小王", "uid": "uid_002"},
            "create_time": 1718000001,
            "images": [
                {"url_list": ["https://example.com/img1.jpg"]},
                {"url_list": ["https://example.com/img2.jpg"]},
            ],
        }
        result = DouyinFetcher.parse_aweme(raw)
        assert result["media_type"] == "image"
        assert result["images"] == ["https://example.com/img1.jpg", "https://example.com/img2.jpg"]
        assert "note" in result["share_url"]

    def test_image_by_media_type(self) -> None:
        """通过 media_type=2 判断图文（无 images 字段）"""
        raw = {
            "aweme_id": "111",
            "desc": "纯文字",
            "media_type": 2,
            "author": {"nickname": "用户A", "uid": "u1"},
            "create_time": 1718000000,
        }
        result = DouyinFetcher.parse_aweme(raw)
        assert result["media_type"] == "image"

    def test_missing_author(self) -> None:
        """作品缺少作者信息"""
        raw = {
            "aweme_id": "222",
            "desc": "测试",
            "create_time": 1718000000,
        }
        result = DouyinFetcher.parse_aweme(raw)
        assert result["author_name"] == ""
        assert result["author_id"] == ""

    def test_empty_video_field(self) -> None:
        """作品缺少 video 字段"""
        raw = {
            "aweme_id": "333",
            "desc": "无视频",
            "author": {},
            "create_time": 0,
        }
        result = DouyinFetcher.parse_aweme(raw)
        assert result["video_cover"] == ""
        assert result["video_play_url"] == ""
        assert result["duration"] == 0

    def test_missing_desc(self) -> None:
        """作品缺少描述"""
        raw = {
            "aweme_id": "444",
            "author": {"nickname": "匿名"},
            "create_time": 1718000000,
        }
        result = DouyinFetcher.parse_aweme(raw)
        assert result["desc"] == ""

    def test_images_with_missing_urls(self) -> None:
        """图片列表中有缺失 url_list 的项"""
        raw = {
            "aweme_id": "555",
            "desc": "部分图缺失",
            "media_type": 2,
            "author": {},
            "create_time": 0,
            "images": [
                {"url_list": ["https://example.com/good.jpg"]},
                {"no_url": True},
                {},
            ],
        }
        result = DouyinFetcher.parse_aweme(raw)
        assert len(result["images"]) == 1
        assert result["images"][0] == "https://example.com/good.jpg"


class TestProcessedRecords:
    """已处理记录管理测试"""

    def test_load_empty(self) -> None:
        """加载不存在的记录文件"""
        from config import config as cfg
        with tempfile.TemporaryDirectory() as tmpdir:
            filepath = Path(tmpdir) / "nonexistent.json"
            original_path = cfg.sync.processed_records_path
            cfg.sync.processed_records_path = filepath
            try:
                result = load_processed_records()
                assert result == {}
            finally:
                cfg.sync.processed_records_path = original_path

    def test_save_and_load(self) -> None:
        """保存并重新加载记录"""
        from config import config as cfg
        with tempfile.TemporaryDirectory() as tmpdir:
            filepath = Path(tmpdir) / "processed.json"
            original_path = cfg.sync.processed_records_path
            cfg.sync.processed_records_path = filepath
            try:
                records = {"abc": {"doc_id": "d1", "category": "AI"}}
                save_processed_records(records)
                loaded = load_processed_records()
                assert loaded == records
            finally:
                cfg.sync.processed_records_path = original_path

    def test_load_corrupted(self) -> None:
        """加载损坏的记录文件"""
        from config import config as cfg

        with tempfile.TemporaryDirectory() as tmpdir:
            filepath = Path(tmpdir) / "corrupted.json"
            filepath.write_text("not valid json {{", encoding="utf-8")

            original_path = cfg.sync.processed_records_path
            cfg.sync.processed_records_path = filepath
            try:
                result = load_processed_records()
                assert result == {}
            finally:
                cfg.sync.processed_records_path = original_path


class TestFilterNewItems:
    """增量过滤测试"""

    def test_all_new(self) -> None:
        items = [
            {"aweme_id": "1", "desc": "a"},
            {"aweme_id": "2", "desc": "b"},
        ]
        result = filter_new_items(items, {})
        assert len(result) == 2

    def test_all_processed(self) -> None:
        items = [
            {"aweme_id": "1", "desc": "a"},
            {"aweme_id": "2", "desc": "b"},
        ]
        records = {"1": {}, "2": {}}
        result = filter_new_items(items, records)
        assert len(result) == 0

    def test_partial_processed(self) -> None:
        items = [
            {"aweme_id": "1", "desc": "a"},
            {"aweme_id": "2", "desc": "b"},
            {"aweme_id": "3", "desc": "c"},
        ]
        records = {"1": {}, "3": {}}
        result = filter_new_items(items, records)
        assert len(result) == 1
        assert result[0]["aweme_id"] == "2"

    def test_items_without_aweme_id(self) -> None:
        """跳过没有 aweme_id 的项目"""
        items = [
            {"desc": "no id"},
            {"aweme_id": "1", "desc": "has id"},
        ]
        result = filter_new_items(items, {})
        assert len(result) == 1
        assert result[0]["aweme_id"] == "1"


class TestMarkProcessed:
    """标记已处理测试"""

    def test_mark_new_item(self) -> None:
        records: dict = {}
        updated = mark_processed("aweme_001", records, doc_id="doc_abc")
        assert "aweme_001" in updated
        assert updated["aweme_001"]["doc_id"] == "doc_abc"
        assert "synced_at" in updated["aweme_001"]
        assert "synced_time" in updated["aweme_001"]

    def test_mark_overwrites_existing(self) -> None:
        records = {"aweme_001": {"doc_id": "old"}}
        updated = mark_processed("aweme_001", records, doc_id="new_doc")
        assert updated["aweme_001"]["doc_id"] == "new_doc"

    def test_mark_with_empty_optional_fields(self) -> None:
        records: dict = {}
        updated = mark_processed("aweme_002", records)
        assert updated["aweme_002"]["doc_id"] == ""
