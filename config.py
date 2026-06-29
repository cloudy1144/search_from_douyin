"""
全局配置管理模块
从 .env 文件加载所有配置项，提供类型化的配置访问接口
"""
import os
import logging
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Optional

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# 项目根目录
PROJECT_ROOT: Path = Path(__file__).resolve().parent

# 加载 .env 文件
load_dotenv(PROJECT_ROOT / ".env")


@dataclass
class DouyinConfig:
    """抖音相关配置"""
    cookie: str = field(default_factory=lambda: os.getenv("DOUYIN_COOKIE", ""))
    request_interval: float = field(
        default_factory=lambda: float(os.getenv("DOUYIN_REQUEST_INTERVAL", "2.0"))
    )


@dataclass
class DeepSeekConfig:
    """DeepSeek API 配置"""
    api_key: str = field(default_factory=lambda: os.getenv("DEEPSEEK_API_KEY", ""))
    api_base: str = field(
        default_factory=lambda: os.getenv("DEEPSEEK_API_BASE", "https://api.deepseek.com/v1")
    )
    model: str = field(
        default_factory=lambda: os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    )
    max_retries: int = field(
        default_factory=lambda: int(os.getenv("DEEPSEEK_MAX_RETRIES", "3"))
    )
    fallback: bool = field(
        default_factory=lambda: os.getenv("DEEPSEEK_FALLBACK", "true").lower() == "true"
    )


@dataclass
class FeishuConfig:
    """飞书配置"""
    app_id: str = field(default_factory=lambda: os.getenv("FEISHU_APP_ID", ""))
    app_secret: str = field(default_factory=lambda: os.getenv("FEISHU_APP_SECRET", ""))
    folder_token: str = field(
        default_factory=lambda: os.getenv("FEISHU_FOLDER_TOKEN", "")
    )
    webhook_url: str = field(
        default_factory=lambda: os.getenv("FEISHU_WEBHOOK_URL", "")
    )
    request_interval: float = field(
        default_factory=lambda: float(os.getenv("FEISHU_REQUEST_INTERVAL", "0.8"))
    )


@dataclass
class AudioConfig:
    """音频处理配置"""
    ffmpeg_path: str = field(
        default_factory=lambda: os.getenv(
            "FFMPEG_PATH",
            r"C:\Users\cloudy\Desktop\wiki\video_summary\ffmpeg\ffmpeg-master-latest-win64-gpl-shared\bin\ffmpeg.exe",
        )
    )
    whisper_cli_path: str = field(
        default_factory=lambda: os.getenv(
            "WHISPER_CLI_PATH",
            r"C:\Users\cloudy\.trae-cn\whisper.cpp\Release\whisper-cli.exe",
        )
    )
    whisper_model_path: str = field(
        default_factory=lambda: os.getenv(
            "WHISPER_MODEL_PATH",
            r"C:\Users\cloudy\.trae-cn\whisper.cpp\models\ggml-base.bin",
        )
    )


@dataclass
class SyncConfig:
    """同步配置"""
    processed_records_path: Path = field(
        default_factory=lambda: PROJECT_ROOT
        / os.getenv("PROCESSED_RECORDS_PATH", "data/processed.json")
    )


@dataclass
class SchedulerConfig:
    """调度配置"""
    schedule_time: str = field(
        default_factory=lambda: os.getenv("SCHEDULE_TIME", "02:00")
    )
    enabled: bool = field(
        default_factory=lambda: os.getenv("SCHEDULE_ENABLED", "false").lower() == "true"
    )


@dataclass
class AppConfig:
    """应用总配置"""
    douyin: DouyinConfig = field(default_factory=DouyinConfig)
    deepseek: DeepSeekConfig = field(default_factory=DeepSeekConfig)
    feishu: FeishuConfig = field(default_factory=FeishuConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    sync: SyncConfig = field(default_factory=SyncConfig)
    scheduler: SchedulerConfig = field(default_factory=SchedulerConfig)

    # 临时文件目录
    temp_audio_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "temp_audio")
    temp_images_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "temp_images")

    def __post_init__(self) -> None:
        """初始化后创建必要目录"""
        self.temp_audio_dir.mkdir(parents=True, exist_ok=True)
        self.temp_images_dir.mkdir(parents=True, exist_ok=True)
        self.sync.processed_records_path.parent.mkdir(parents=True, exist_ok=True)


def validate_config(config: AppConfig) -> List[str]:
    """验证配置完整性，返回缺失的必填项列表"""
    missing: List[str] = []

    if not config.douyin.cookie or config.douyin.cookie == "your_douyin_cookie_here":
        missing.append("DOUYIN_COOKIE - 抖音 Cookie 未设置")

    if not config.deepseek.api_key or "your-deepseek" in config.deepseek.api_key:
        missing.append("DEEPSEEK_API_KEY - DeepSeek API Key 未设置")

    if not config.feishu.app_id or "your_feishu" in config.feishu.app_id:
        missing.append("FEISHU_APP_ID - 飞书应用 App ID 未设置")

    if not config.feishu.app_secret or "your_feishu" in config.feishu.app_secret:
        missing.append("FEISHU_APP_SECRET - 飞书应用 App Secret 未设置")

    return missing


# 全局单例
_config: Optional[AppConfig] = None


def get_config() -> AppConfig:
    """获取全局配置单例"""
    global _config
    if _config is None:
        _config = AppConfig()
        issues = validate_config(_config)
        if issues:
            logger.warning("配置不完整，以下项目未设置：")
            for issue in issues:
                logger.warning(f"  - {issue}")
            logger.warning("请创建 .env 文件并填入实际值（参考 .env.example）")
    return _config


# 方便导入的快捷别名
config: AppConfig = get_config()


if __name__ == "__main__":
    # 测试配置加载
    print("=== 配置加载测试 ===")
    print(f"抖音 Cookie: {'已设置' if config.douyin.cookie and 'your_' not in config.douyin.cookie else '未设置'}")
    print(f"DeepSeek Key: {'已设置' if config.deepseek.api_key and 'your' not in config.deepseek.api_key else '未设置'}")
    print(f"飞书 App ID: {'已设置' if config.feishu.app_id and 'your_' not in config.feishu.app_id else '未设置'}")
    print(f"飞书文件夹 Token: {config.feishu.folder_token}")
    print(f"ffmpeg: {config.audio.ffmpeg_path}")
    print(f"whisper: {config.audio.whisper_cli_path}")
    print(f"模型: {config.audio.whisper_model_path}")
    issues = validate_config(config)
    if issues:
        print(f"\n⚠️ 缺失配置项 ({len(issues)}):")
        for i in issues:
            print(f"  - {i}")
    else:
        print("\n✅ 配置完整")
