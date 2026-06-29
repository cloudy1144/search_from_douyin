"""
配置模块单元测试
"""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from config import (
    AppConfig,
    DouyinConfig,
    DeepSeekConfig,
    FeishuConfig,
    AudioConfig,
    SyncConfig,
    SchedulerConfig,
    validate_config,
    PROJECT_ROOT,
)


class TestDouyinConfig:
    """抖音配置测试"""

    def test_default_values(self) -> None:
        cfg = DouyinConfig()
        assert cfg.request_interval == 2.0

    def test_from_env(self) -> None:
        cfg = DouyinConfig()
        assert cfg.cookie == "test_cookie"


class TestDeepSeekConfig:
    """DeepSeek 配置测试"""

    def test_default_values(self) -> None:
        cfg = DeepSeekConfig()
        assert cfg.api_base == "https://api.deepseek.com/v1"
        assert cfg.model == "deepseek-chat"
        assert cfg.max_retries == 3
        assert cfg.fallback is True

    def test_from_env(self) -> None:
        cfg = DeepSeekConfig()
        assert cfg.api_key == "sk-test-key"


class TestFeishuConfig:
    """飞书配置测试"""

    def test_default_values(self) -> None:
        cfg = FeishuConfig()
        assert cfg.request_interval == 0.8

    def test_from_env(self) -> None:
        cfg = FeishuConfig()
        assert cfg.app_id == "cli_test"
        assert cfg.app_secret == "test_secret"


class TestAudioConfig:
    """音频配置测试"""

    def test_has_default_paths(self) -> None:
        cfg = AudioConfig()
        assert cfg.ffmpeg_path != ""
        assert cfg.whisper_cli_path != ""
        assert cfg.whisper_model_path != ""


class TestSyncConfig:
    """同步配置测试"""

    def test_processed_records_path(self) -> None:
        cfg = SyncConfig()
        assert "processed.json" in str(cfg.processed_records_path)


class TestSchedulerConfig:
    """调度配置测试"""

    def test_default_values(self) -> None:
        cfg = SchedulerConfig()
        assert cfg.schedule_time == "02:00"
        assert cfg.enabled is False


class TestAppConfig:
    """应用总配置测试"""

    def test_create_creates_directories(self) -> None:
        cfg = AppConfig()
        assert cfg.douyin is not None
        assert cfg.deepseek is not None
        assert cfg.feishu is not None
        assert cfg.audio is not None
        assert cfg.sync is not None
        assert cfg.scheduler is not None

    def test_temp_directories_created(self) -> None:
        cfg = AppConfig()
        assert cfg.temp_audio_dir.exists()
        assert cfg.temp_images_dir.exists()

    def test_project_root_is_path(self) -> None:
        assert isinstance(PROJECT_ROOT, Path)
        assert PROJECT_ROOT.exists()


class TestValidateConfig:
    """配置验证测试"""

    def test_incomplete_config(self) -> None:
        cfg = AppConfig(
            douyin=DouyinConfig(cookie=""),
            deepseek=DeepSeekConfig(api_key=""),
            feishu=FeishuConfig(app_id="", app_secret=""),
        )
        issues = validate_config(cfg)
        assert len(issues) >= 3

    def test_complete_config(self) -> None:
        cfg = AppConfig(
            douyin=DouyinConfig(cookie="real_cookie_xxx"),
            deepseek=DeepSeekConfig(api_key="sk-real-key"),
            feishu=FeishuConfig(app_id="cli_real", app_secret="real_secret"),
        )
        issues = validate_config(cfg)
        assert len(issues) == 0

    def test_placeholder_detection(self) -> None:
        """检测占位符值"""
        cfg = AppConfig(
            douyin=DouyinConfig(cookie="your_douyin_cookie_here"),
            deepseek=DeepSeekConfig(api_key="your-deepseek-api-key"),
            feishu=FeishuConfig(app_id="your_feishu_app_id", app_secret="your_feishu_app_secret"),
        )
        issues = validate_config(cfg)
        assert len(issues) == 4
