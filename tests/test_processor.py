"""
AI 处理器模块单元测试
测试纯函数逻辑：JSON 解析、时长格式化、文档生成
"""
import json
from unittest.mock import patch, MagicMock

import pytest

from processor import (
    ContentProcessor,
    KeyPoint,
    VideoNote,
)


class TestParseJsonResponse:
    """_parse_json_response 方法测试"""

    def test_valid_json(self) -> None:
        text = '{"one_line_summary": "测试", "tags": ["tag1"]}'
        result = ContentProcessor._parse_json_response(text)
        assert result is not None
        assert result["one_line_summary"] == "测试"

    def test_json_in_code_block(self) -> None:
        text = '''```json
{"one_line_summary": "代码块中的JSON", "tags": ["编程"]}
```'''
        result = ContentProcessor._parse_json_response(text)
        assert result is not None
        assert result["one_line_summary"] == "代码块中的JSON"

    def test_json_in_plain_code_block(self) -> None:
        text = '''```
{"one_line_summary": "无语言标记", "tags": ["通用"]}
```'''
        result = ContentProcessor._parse_json_response(text)
        assert result is not None
        assert result["one_line_summary"] == "无语言标记"

    def test_json_with_surrounding_text(self) -> None:
        text = '''这是分析结果：
{"one_line_summary": "核心观点", "tags": ["市场"]}
以上是结构化输出。'''
        result = ContentProcessor._parse_json_response(text)
        assert result is not None
        assert result["one_line_summary"] == "核心观点"
        assert result["tags"] == ["市场"]

    def test_invalid_text(self) -> None:
        result = ContentProcessor._parse_json_response("这不是JSON")
        assert result is None

    def test_empty_string(self) -> None:
        result = ContentProcessor._parse_json_response("")
        assert result is None

    def test_incomplete_json(self) -> None:
        """不完整的 JSON（截断）"""
        result = ContentProcessor._parse_json_response('{"one_line_summary": "截断')
        assert result is None

    def test_json_with_nested_objects(self) -> None:
        """包含嵌套对象的 JSON（如 key_points）"""
        text = '''```json
{
  "one_line_summary": "测试嵌套",
  "tags": ["AI", "效率"],
  "key_points": [
    {"title": "要点1", "detail": "详细说明1"},
    {"title": "要点2", "detail": "详细说明2"}
  ],
  "extended_reading": ["主题A", "主题B"],
  "actionable_insight": "可以尝试使用cursor"
}
```'''
        result = ContentProcessor._parse_json_response(text)
        assert result is not None
        assert len(result["key_points"]) == 2
        assert result["key_points"][0]["title"] == "要点1"
        assert result["extended_reading"] == ["主题A", "主题B"]


class TestFormatDuration:
    """_format_duration 方法测试"""

    def test_zero(self) -> None:
        processor = ContentProcessor()
        assert processor._format_duration(0) == "未知"

    def test_seconds_only(self) -> None:
        processor = ContentProcessor()
        assert processor._format_duration(45000) == "45秒"

    def test_minutes_and_seconds(self) -> None:
        processor = ContentProcessor()
        assert processor._format_duration(185000) == "3分5秒"

    def test_exact_minute(self) -> None:
        processor = ContentProcessor()
        assert processor._format_duration(60000) == "1分0秒"

    def test_long_duration(self) -> None:
        processor = ContentProcessor()
        result = processor._format_duration(3600000)
        assert result == "60分0秒"


class TestBuildContent:
    """_build_content 方法测试"""

    def test_video_with_transcript(self) -> None:
        processor = ContentProcessor()
        data = {
            "desc": "Python 教程",
            "media_type": "video",
            "transcript": "今天我们讲 Python 基础",
        }
        content = processor._build_content(data)
        assert "【标题/文案】" in content
        assert "【语音转录】" in content
        assert "Python 教程" in content
        assert "今天我们讲 Python 基础" in content

    def test_video_without_transcript(self) -> None:
        processor = ContentProcessor()
        data = {
            "desc": "音乐视频",
            "media_type": "video",
            "transcript": "",
        }
        content = processor._build_content(data)
        assert "无（可能是纯音乐或转录失败）" in content

    def test_image_with_combined_text(self) -> None:
        processor = ContentProcessor()
        data = {
            "desc": "设计灵感",
            "media_type": "image",
            "combined_text": "图片中的文字内容...",
        }
        content = processor._build_content(data)
        assert "【标题/文案】" in content
        assert "【图文内容】" in content

    def test_image_same_desc_and_text(self) -> None:
        """图文 OCR 结果与描述相同时不重复"""
        processor = ContentProcessor()
        data = {
            "desc": "相同内容",
            "media_type": "image",
            "combined_text": "相同内容",
        }
        content = processor._build_content(data)
        assert "【图文内容】" not in content  # 不重复

    def test_empty_content(self) -> None:
        processor = ContentProcessor()
        data = {"desc": "", "media_type": "video", "transcript": ""}
        content = processor._build_content(data)
        # 视频即使无转录也添加占位提示
        assert "无（可能是纯音乐或转录失败）" in content


class TestGenerateDocument:
    """generate_document 静态方法测试"""

    def test_full_video_document(self) -> None:
        data = {
            "aweme_id": "v001",
            "desc": "Python asyncio 实战",
            "author_name": "Python大师",
            "share_url": "https://www.douyin.com/video/v001",
            "create_time": 1718000000,
            "media_type": "video",
            "duration": 300000,
            "note": {
                "one_line_summary": "asyncio可大幅提升IO密集型任务性能",
                "tags": ["Python", "异步编程"],
                "key_points": [
                    {"title": "事件循环原理", "detail": "单线程事件循环调度协程"},
                    {"title": "实战技巧", "detail": "使用gather并发执行多个任务"},
                ],
                "extended_reading": ["Python GIL", "Node.js事件循环对比"],
                "actionable_insight": "将项目中所有requests调用改为aiohttp",
            },
        }
        doc = ContentProcessor.generate_document(data)
        assert "# [" in doc
        assert "Python asyncio 实战" in doc
        assert "asyncio可大幅提升IO密集型任务性能" in doc
        assert "事件循环原理" in doc
        assert "Python GIL" in doc
        assert "aiohttp" in doc

    def test_image_document(self) -> None:
        data = {
            "aweme_id": "i001",
            "desc": "UI设计趋势2026",
            "author_name": "设计达人",
            "share_url": "https://www.douyin.com/note/i001",
            "create_time": 0,
            "media_type": "image",
            "duration": 0,
            "note": {
                "one_line_summary": "2026年UI设计三大趋势",
                "tags": ["UI", "趋势"],
                "key_points": [],
                "extended_reading": [],
                "actionable_insight": "",
            },
        }
        doc = ContentProcessor.generate_document(data)
        assert "UI" in doc
        assert "2026年UI设计三大趋势" in doc

    def test_minimal_note(self) -> None:
        """最小化 note（降级场景）"""
        data = {
            "aweme_id": "m001",
            "desc": "最小测试",
            "author_name": "测试",
            "share_url": "#",
            "create_time": 0,
            "media_type": "video",
            "duration": 0,
            "note": {
                "one_line_summary": "最小摘要",
                "tags": [],
                "key_points": [],
                "extended_reading": [],
                "actionable_insight": "",
            },
        }
        doc = ContentProcessor.generate_document(data)
        assert "最小测试" in doc
        assert "最小摘要" in doc

    def test_no_note(self) -> None:
        """note 为 None 时的降级"""
        data = {
            "aweme_id": "n001",
            "desc": "无笔记",
            "author_name": "匿名",
            "share_url": "#",
            "create_time": 0,
            "media_type": "video",
            "duration": 0,
            "note": None,
        }
        doc = ContentProcessor.generate_document(data)
        assert "无笔记" in doc  # 降级到使用标题


class TestVideoNoteModel:
    """VideoNote Pydantic 模型测试"""

    def test_valid_model(self) -> None:
        note = VideoNote(
            one_line_summary="核心观点摘要",
            tags=["Python", "异步"],
            key_points=[
                KeyPoint(title="要点1", detail="详情1"),
                KeyPoint(title="要点2", detail="详情2"),
            ],
            extended_reading=["延伸主题"],
            actionable_insight="可操作建议",
        )
        assert note.one_line_summary == "核心观点摘要"
        assert len(note.key_points) == 2

    def test_model_json_serialization(self) -> None:
        note = VideoNote(
            one_line_summary="测试",
            tags=["AI"],
            key_points=[],
            extended_reading=[],
            actionable_insight="",
        )
        json_str = note.model_dump_json()
        parsed = json.loads(json_str)
        assert parsed["one_line_summary"] == "测试"
        assert parsed["tags"] == ["AI"]
