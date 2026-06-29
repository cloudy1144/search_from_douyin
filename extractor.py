"""
视频音频提取模块
通过浏览器拦截音频 URL → 下载 → ffmpeg 转 WAV → whisper.cpp 转录
复用 douyin-video-summary skill 的本地工具链
"""
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Dict, Optional, Any

import requests

from config import config

logger = logging.getLogger(__name__)


class VideoExtractor:
    """视频音频提取与转录"""

    def __init__(self) -> None:
        self.ffmpeg_path = config.audio.ffmpeg_path
        self.whisper_cli = config.audio.whisper_cli_path
        self.whisper_model = config.audio.whisper_model_path
        self.temp_dir = config.temp_audio_dir

        # 验证工具是否存在
        self._ffmpeg_available = os.path.exists(self.ffmpeg_path)
        self._whisper_available = os.path.exists(self.whisper_cli) and os.path.exists(self.whisper_model)

        if not self._ffmpeg_available:
            logger.warning("ffmpeg 不可用: %s", self.ffmpeg_path)
        if not self._whisper_available:
            logger.warning("whisper.cpp 不可用: %s 或 %s", self.whisper_cli, self.whisper_model)

    def is_available(self) -> bool:
        """检查工具链是否可用"""
        return self._ffmpeg_available and self._whisper_available

    def extract_audio(self, video_url: str, aweme_id: str) -> Optional[Path]:
        """
        从视频 URL 下载音频

        Args:
            video_url: 视频播放地址
            aweme_id: 作品 ID（用于文件命名）

        Returns:
            下载的音频文件路径，失败返回 None
        """
        output_path = self.temp_dir / f"{aweme_id}_audio.mp4"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"
            ),
            "Referer": "https://www.douyin.com/",
        }

        try:
            logger.info("下载音频: %s", aweme_id)
            resp = requests.get(video_url, headers=headers, timeout=60, stream=True, proxies={"http": None, "https": None})
            if resp.status_code != 200:
                logger.warning("音频下载失败 HTTP %s: %s", resp.status_code, aweme_id)
                return None

            with open(output_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    f.write(chunk)

            file_size = output_path.stat().st_size
            if file_size == 0:
                logger.warning("下载的音频文件为空: %s", aweme_id)
                output_path.unlink(missing_ok=True)
                return None

            logger.info("音频下载完成: %s (%.1f MB)", aweme_id, file_size / 1024 / 1024)
            return output_path

        except requests.RequestException as e:
            logger.error("音频下载异常: %s, %s", aweme_id, e)
            return None

    def convert_to_wav(self, audio_path: Path, aweme_id: str) -> Optional[Path]:
        """
        使用 ffmpeg 将音频转为 16kHz 单声道 WAV

        Args:
            audio_path: 输入音频文件路径
            aweme_id: 作品 ID

        Returns:
            WAV 文件路径，失败返回 None
        """
        wav_path = self.temp_dir / f"{aweme_id}.wav"
        cmd = [
            self.ffmpeg_path,
            "-y",
            "-i", str(audio_path),
            "-ar", "16000",
            "-ac", "1",
            "-c:a", "pcm_s16le",
            str(wav_path),
        ]

        try:
            logger.info("转换 WAV: %s", aweme_id)
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode != 0:
                logger.error("ffmpeg 转换失败: %s\n%s", aweme_id, result.stderr[:500])
                return None

            if wav_path.exists() and wav_path.stat().st_size > 0:
                return wav_path
            return None

        except subprocess.TimeoutExpired:
            logger.error("ffmpeg 转换超时: %s", aweme_id)
            return None
        except Exception as e:
            logger.error("ffmpeg 转换异常: %s, %s", aweme_id, e)
            return None

    def transcribe(self, wav_path: Path, aweme_id: str) -> Optional[str]:
        """
        使用 whisper.cpp 转录音频

        Args:
            wav_path: WAV 音频文件路径
            aweme_id: 作品 ID

        Returns:
            转录文本，失败返回 None
        """
        output_prefix = self.temp_dir / aweme_id
        cmd = [
            self.whisper_cli,
            "-m", self.whisper_model,
            "-l", "zh",
            "-f", str(wav_path),
            "-otxt",
            "-of", str(output_prefix),
        ]

        try:
            logger.info("whisper 转录: %s", aweme_id)
            # 不捕获 stderr（whisper 进度输出会撑满管道缓冲区导致挂死）
            # whisper 输出文件由 -otxt 参数指定，直接从文件读取结果
            result = subprocess.run(
                cmd,
                capture_output=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=600,  # 大文件可能需要更多时间
            )

            txt_path = Path(str(output_prefix) + ".txt")
            if txt_path.exists():
                transcript = txt_path.read_text(encoding="utf-8").strip()
                if transcript:
                    logger.info("转录完成: %s (%d 字符)", aweme_id, len(transcript))
                    return transcript

            logger.warning("whisper 转录未生成结果文件: %s", aweme_id)
            return None

        except subprocess.TimeoutExpired:
            logger.error("whisper 转录超时: %s", aweme_id)
            return None
        except Exception as e:
            logger.error("whisper 转录异常: %s, %s", aweme_id, e)
            return None

    def process_video(self, aweme_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        完整处理一个视频：下载音频 → 转 WAV → 转录

        Args:
            aweme_data: 由 fetcher.parse_aweme() 返回的结构化数据

        Returns:
            添加了 transcript 字段的 aweme_data
        """
        aweme_id = aweme_data.get("aweme_id", "")
        result: Dict[str, Any] = {**aweme_data, "transcript": "", "extraction_status": "skipped"}

        if aweme_data.get("media_type") != "video":
            logger.debug("非视频内容，跳过音频提取: %s", aweme_id)
            return result

        if not self.is_available():
            logger.warning("音频工具链不可用，跳过: %s", aweme_id)
            result["extraction_status"] = "tools_unavailable"
            return result

        video_url = aweme_data.get("video_play_url", "")
        if not video_url:
            logger.warning("无播放地址，跳过: %s", aweme_id)
            result["extraction_status"] = "no_url"
            return result

        # Step 1: 下载音频
        audio_path = self.extract_audio(video_url, aweme_id)
        if not audio_path:
            result["extraction_status"] = "download_failed"
            return result

        try:
            # Step 2: 转 WAV
            wav_path = self.convert_to_wav(audio_path, aweme_id)
            if not wav_path:
                result["extraction_status"] = "convert_failed"
                return result

            try:
                # Step 3: whisper 转录
                transcript = self.transcribe(wav_path, aweme_id)
                if transcript:
                    result["transcript"] = transcript
                    result["extraction_status"] = "success"
                else:
                    result["extraction_status"] = "transcribe_failed"
            finally:
                # 清理 WAV 文件
                wav_path.unlink(missing_ok=True)
        finally:
            # 清理原始音频文件
            audio_path.unlink(missing_ok=True)

        return result

    def cleanup(self, aweme_id: str) -> None:
        """清理指定作品的临时文件"""
        patterns = [
            f"{aweme_id}_audio.mp4",
            f"{aweme_id}.wav",
            f"{aweme_id}.txt",
        ]
        for pattern in patterns:
            path = self.temp_dir / pattern
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    extractor = VideoExtractor()
    print(f"ffmpeg: {'可用' if extractor._ffmpeg_available else '不可用'}")
    print(f"whisper: {'可用' if extractor._whisper_available else '不可用'}")
