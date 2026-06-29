"""
冒烟测试 - 验证所有模块可正常导入且基本功能可用
"""
import os


class TestModuleImports:
    """验证所有核心模块均可导入"""

    def test_import_config(self) -> None:
        from config import AppConfig, DouyinConfig, DeepSeekConfig, validate_config
        cfg = AppConfig()
        assert cfg is not None

    def test_import_fetcher(self) -> None:
        from fetcher import DouyinFetcher, _parse_cookies, filter_new_items
        result = _parse_cookies("a=1; b=2")
        assert result == {"a": "1", "b": "2"}

    def test_import_processor(self) -> None:
        from processor import ContentProcessor, VideoNote, KeyPoint
        note = VideoNote(
            one_line_summary="测试",
            tags=[],
            key_points=[],
            extended_reading=[],
            actionable_insight="",
        )
        assert note.one_line_summary == "测试"

    def test_import_feishu_sync(self) -> None:
        from feishu_sync import FeishuSyncer, FeishuSyncError
        syncer = FeishuSyncer()
        assert syncer.app_id == "cli_test"

    def test_import_extractor(self) -> None:
        from extractor import VideoExtractor
        extractor = VideoExtractor()
        assert extractor is not None

    def test_import_image_extractor(self) -> None:
        from image_extractor import ImageExtractor
        extractor = ImageExtractor()
        assert extractor is not None


class TestConfigIntegration:
    """配置端到端集成"""

    def test_all_configs_together(self) -> None:
        from config import AppConfig
        cfg = AppConfig()
        # 验证所有子配置可访问
        _ = cfg.douyin
        _ = cfg.deepseek
        _ = cfg.feishu
        _ = cfg.audio
        _ = cfg.sync
        _ = cfg.scheduler
        # 验证临时目录已创建
        assert cfg.temp_audio_dir.exists()
        assert cfg.temp_images_dir.exists()


class TestEndToEndPipeline:
    """管道端到端测试（纯逻辑，无外部 API）"""

    def test_parse_process_generate(self) -> None:
        """验证：解析 → AI 处理（fallback）→ 文档生成 管道畅通"""
        from fetcher import DouyinFetcher
        from processor import ContentProcessor

        # Step 1: 解析作品
        raw = {
            "aweme_id": "pipe001",
            "desc": "端到端测试视频",
            "media_type": 4,
            "author": {"nickname": "测试用户", "uid": "u_pipe"},
            "create_time": 1718000000,
            "video": {"duration": 120000},
        }
        parsed = DouyinFetcher.parse_aweme(raw)
        assert parsed["aweme_id"] == "pipe001"

        # Step 2: AI 处理（fallback - 不调用真实 API）
        parsed["transcript"] = "这是测试转录文本"
        from unittest.mock import patch
        with patch.object(ContentProcessor, "process", return_value={
            **parsed,
            "note": {
                "one_line_summary": "管道测试摘要",
                "tags": ["Python"],
                "key_points": [{"title": "要点", "detail": "测试详情"}],
                "extended_reading": [],
                "actionable_insight": "",
            },
            "process_status": "success",
        }):
            processor = ContentProcessor()
            result = processor.process(parsed)
            assert result["process_status"] == "success"

        # Step 3: 生成文档
        doc = ContentProcessor.generate_document(result)
        assert "管道测试摘要" in doc
        assert "测试用户" in doc
        assert "端到端测试视频" in doc


class TestIncrementalSync:
    """增量同步端到端测试"""

    def test_full_incremental_flow(self) -> None:
        from fetcher import (
            filter_new_items,
            mark_processed,
            load_processed_records,
            save_processed_records,
        )
        from pathlib import Path
        from config import config as cfg
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            filepath = Path(tmpdir) / "processed.json"

            # 保存原始路径以便恢复
            original_path = cfg.sync.processed_records_path

            # 直接修改 dataclass 字段
            object.__setattr__(cfg.sync, "processed_records_path", filepath)

            try:
                # 初始状态：无记录
                records = load_processed_records()
                assert records == {}

                # 模拟一批作品（3个）
                items = [
                    {"aweme_id": "id_1", "desc": "作品1"},
                    {"aweme_id": "id_2", "desc": "作品2"},
                    {"aweme_id": "id_3", "desc": "作品3"},
                ]

                # 全部都是新内容
                new_items = filter_new_items(items, records)
                assert len(new_items) == 3

                # 标记第一个和第二个已处理
                records = mark_processed("id_1", records, doc_id="doc_a")
                records = mark_processed("id_2", records, doc_id="doc_b")
                save_processed_records(records)

                # 重新加载，只剩 id_3 是新的
                records = load_processed_records()
                assert len(records) == 2
                new_items = filter_new_items(items, records)
                assert len(new_items) == 1
                assert new_items[0]["aweme_id"] == "id_3"
            finally:
                # 恢复原始路径
                object.__setattr__(cfg.sync, "processed_records_path", original_path)
