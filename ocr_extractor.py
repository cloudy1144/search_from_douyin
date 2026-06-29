"""
混合模式视频字幕提取模块
OCR 提取画面硬字幕 + whisper.cpp 语音转录双路并行，按完整性择优

工作流程:
    1. 下载完整视频
    2. OCR 提取硬字幕（优先识别画面内嵌字幕，准确率高）
    3. whisper.cpp 语音转录（覆盖全部语音内容，确保完整性）
    4. 比较两者长度，优先选更完整的一方（避免仅部分硬字幕导致内容残缺）
    5. OCR 后处理：模糊去重 + 形近字纠错
"""
import logging
import os
import re
import shutil
import subprocess
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, Optional, Any, List, Tuple

import cv2
import numpy as np
import requests

from config import config

logger = logging.getLogger(__name__)

# 懒加载 OCR 引擎（只初始化一次）
_paddle_ocr = None
_easyocr_reader = None


def _get_paddle_ocr():
    """获取 PaddleOCR 单例（主引擎，使用 PP-OCRv4 中文模型）"""
    global _paddle_ocr
    if _paddle_ocr is None:
        from paddleocr import PaddleOCR
        logger.info("正在初始化 PaddleOCR PP-OCRv4（首次加载模型...）")
        _paddle_ocr = PaddleOCR(lang='ch', show_log=False)
        logger.info("PaddleOCR 初始化完成")
    return _paddle_ocr


def _get_easyocr_reader():
    """获取 EasyOCR Reader 单例（回退引擎）"""
    global _easyocr_reader
    if _easyocr_reader is None:
        import easyocr
        logger.info("正在初始化 EasyOCR（首次加载模型...）")
        _easyocr_reader = easyocr.Reader(['ch_sim', 'en'], gpu=False, verbose=False)
        logger.info("EasyOCR 初始化完成")
    return _easyocr_reader


# 常见 OCR 形近字纠错映射
CHAR_CORRECTIONS = {
    "犬家": "大家", "失家": "大家",
    "忝讥": "不认", "忝笕": "不亢", "忝卑忝冗": "不卑不亢",
    "逡介": "这个", "这介": "这个",
    "洼意": "注意",
    "卅么": "什么",
    "乔敢": "不敢", "乔自信": "不自信",
    "寇谗": "先说",
    "琪实": "其实",
    "我涠": "我用", "我圃": "我用",
    "戬们": "我们",
    "拯佳": "扛起",
    "h作": "工作", "I作": "工作",
    "窟面试": "在面试", "街面试": "在面试",
    "面试申": "面试中",
    "娑恣": "姿态", "娑-": "姿态",
    "反宜觉": "反直觉",
    "份么": "什么", "似么": "什么",
    "舆微": "卑微",
    "傲幔": "傲慢",
    "韭篱": "非常",
    "突际": "实际",
    "厮[": "所以",
    "我建讽": "我建议",
    "茼句话": "一句话",
    "笕落大方": "亢落落大方",
    "蓧": "笑",
    "忝会": "不会",
    "忝敢": "不敢",
    "忝停": "不停",
    "忝釜": "不会",
    "忝盆": "不会",
    "他世忝釜": "他也不会",
    "乔停": "不停",
    "既-": "既",
    "既不:": "既不",
    "就既-": "就既不",
    "洹": "过",
    "卛": "率",
    "诂": "话",
    "逡": "这",
    "讦": "计",
    "泟": "泣",
    "它盆": "可能",
    "舭": "职",
    "煭": "怂",
    "冘": "冗",
    "舧": "职",
    "泑": "洗",
    "洺": "名",
    "舣": "艘",
}


def _postprocess_ocr(text: str) -> str:
    """
    OCR 后处理纠错
    1. 清除明显错误碎片
    2. 形近字纠错
    """
    if not text:
        return text

    text = text.strip()

    # 应用纠错映射
    for wrong, correct in CHAR_CORRECTIONS.items():
        text = text.replace(wrong, correct)

    # 清理残留的非常见符号（保留中文、英文、数字、基本标点）
    text = re.sub(r'[^\u4e00-\u9fff\w\s,，.。!！?？;；:：()（）""''、—…-]', '', text)
    return text.strip()


def _text_similarity(a: str, b: str) -> float:
    """计算两段文本的相似度 (0.0 ~ 1.0)，使用 SequenceMatcher"""
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _fuzzy_deduplicate(texts: List[str]) -> List[str]:
    """
    模糊去重合并：
    - 相邻行相似度 > 0.80 视为同一字幕的 OCR 变体
    - 保留较长的（OCR 识别更完整）
    """
    if not texts:
        return []

    result: List[str] = [texts[0]]
    for text in texts[1:]:
        curr = text.strip()
        if not curr:
            continue
        prev = result[-1].strip()
        if curr == prev:
            continue
        if _text_similarity(curr, prev) > 0.80:
            # 保留较长的
            if len(curr) > len(prev):
                result[-1] = text
            continue
        result.append(text)

    return result


class OCRVideoExtractor:
    """
    基于 OCR 的视频硬字幕提取器 + whisper.cpp 语音转录双路并行

    工作流程:
        1. 下载完整视频文件（MP4）
        2. OCR 提取硬字幕（PaddleOCR + EasyOCR 回退）
        3. whisper.cpp 语音转录（确保完整覆盖）
        4. 按完整性择优选择最终转录结果
        5. OCR 后处理：模糊去重 + 形近字纠错
    """

    # 字幕区域：画面底部 35% 高度
    SUBTITLE_BOTTOM_RATIO = 0.35

    # 帧采样间隔（秒），字幕通常持续 1-3 秒
    FRAME_INTERVAL = 1.0

    # 帧变化检测阈值（越高越敏感，默认 0.92 仅字幕变化时才识别为新帧）
    FRAME_CHANGE_THRESHOLD = 0.92

    def __init__(self) -> None:
        self.ffmpeg_path = config.audio.ffmpeg_path
        self.whisper_cli = config.audio.whisper_cli_path
        self.whisper_model = config.audio.whisper_model_path
        self.temp_dir = config.temp_audio_dir

        self._ffmpeg_available = os.path.exists(self.ffmpeg_path)
        self._whisper_available = (
            os.path.exists(self.whisper_cli) and os.path.exists(self.whisper_model)
        )

        if not self._ffmpeg_available:
            logger.warning("ffmpeg 不可用: %s", self.ffmpeg_path)
        if not self._whisper_available:
            logger.warning("whisper.cpp 不可用: %s 或 %s", self.whisper_cli, self.whisper_model)

    def is_available(self) -> bool:
        """检查工具链是否可用（至少需要一种）"""
        return self._ffmpeg_available

    def _convert_to_wav(self, video_path: Path, aweme_id: str) -> Optional[Path]:
        """从视频中提取音频并转换为 WAV"""
        wav_path = self.temp_dir / f"{aweme_id}.wav"
        cmd = [
            self.ffmpeg_path,
            "-y",
            "-i", str(video_path),
            "-vn",
            "-ar", "16000",
            "-ac", "1",
            "-c:a", "pcm_s16le",
            str(wav_path),
        ]

        try:
            logger.info("提取音频: %s", aweme_id)
            result = subprocess.run(
                cmd,
                capture_output=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=120,
            )
            if result.returncode != 0:
                logger.error("ffmpeg 提取音频失败: %s", aweme_id)
                return None

            if wav_path.exists() and wav_path.stat().st_size > 0:
                return wav_path
            return None

        except subprocess.TimeoutExpired:
            logger.error("ffmpeg 提取音频超时: %s", aweme_id)
            return None
        except Exception as e:
            logger.error("ffmpeg 提取音频异常: %s, %s", aweme_id, e)
            return None

    def _transcribe_audio(self, wav_path: Path, aweme_id: str) -> Optional[str]:
        """使用 whisper.cpp 转录音频"""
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
            result = subprocess.run(
                cmd,
                capture_output=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=600,
            )

            txt_path = Path(str(output_prefix) + ".txt")
            if txt_path.exists():
                transcript = txt_path.read_text(encoding="utf-8").strip()
                if transcript:
                    logger.info("语音转录完成: %s (%d 字符)", aweme_id, len(transcript))
                    return transcript

            logger.warning("whisper 转录未生成结果: %s", aweme_id)
            return None

        except subprocess.TimeoutExpired:
            logger.error("whisper 转录超时: %s", aweme_id)
            return None
        except Exception as e:
            logger.error("whisper 转录异常: %s, %s", aweme_id, e)
            return None

    def download_video(self, video_url: str, aweme_id: str) -> Optional[Path]:
        """下载完整视频文件"""
        output_path = self.temp_dir / f"{aweme_id}_video.mp4"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"
            ),
            "Referer": "https://www.douyin.com/",
        }

        try:
            logger.info("下载视频: %s", aweme_id)
            resp = requests.get(
                video_url, headers=headers, timeout=120,
                stream=True, proxies={"http": None, "https": None}
            )
            if resp.status_code != 200:
                logger.warning("视频下载失败 HTTP %s: %s", resp.status_code, aweme_id)
                return None

            with open(output_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    f.write(chunk)

            file_size = output_path.stat().st_size
            if file_size == 0:
                logger.warning("下载的视频文件为空: %s", aweme_id)
                output_path.unlink(missing_ok=True)
                return None

            logger.info("视频下载完成: %s (%.1f MB)", aweme_id, file_size / 1024 / 1024)
            return output_path

        except requests.RequestException as e:
            logger.error("视频下载异常: %s, %s", aweme_id, e)
            return None

    def _crop_subtitle_region(self, frame: np.ndarray) -> np.ndarray:
        """裁剪画面底部字幕区域"""
        h, w = frame.shape[:2]
        crop_top = int(h * (1 - self.SUBTITLE_BOTTOM_RATIO))
        return frame[crop_top:h, 0:w]

    def _frame_has_changed(
        self, prev_frame: Optional[np.ndarray], curr_frame: np.ndarray,
        threshold: float = 0.95
    ) -> bool:
        """判断字幕区域是否发生变化（像素相似度低于阈值视为变化）"""
        if prev_frame is None:
            return True

        prev_gray = cv2.cvtColor(prev_frame, cv2.COLOR_BGR2GRAY)
        curr_gray = cv2.cvtColor(curr_frame, cv2.COLOR_BGR2GRAY)
        score = cv2.matchTemplate(curr_gray, prev_gray, cv2.TM_CCOEFF_NORMED)[0][0]
        return score < threshold

    def extract_frames(self, video_path: Path, aweme_id: str) -> List[Tuple[Path, float]]:
        """从视频中提取关键帧（仅裁剪字幕区域）"""
        frames_dir = self.temp_dir / f"{aweme_id}_frames"
        frames_dir.mkdir(exist_ok=True)

        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            logger.error("无法打开视频: %s", aweme_id)
            return []

        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration = total_frames / fps if fps > 0 else 0

        logger.info("视频: %s, FPS=%.1f, 总帧=%d, 时长=%.1fs",
                     aweme_id, fps, total_frames, duration)

        frame_interval = max(1, int(fps * self.FRAME_INTERVAL))
        frame_results: List[Tuple[Path, float]] = []
        frame_idx = 0
        prev_subtitle: Optional[np.ndarray] = None

        while True:
            ret, frame = cap.read()
            if not ret:
                break

            if frame_idx % frame_interval == 0:
                subtitle_region = self._crop_subtitle_region(frame)

                if not self._frame_has_changed(prev_subtitle, subtitle_region):
                    frame_idx += 1
                    continue

                prev_subtitle = subtitle_region.copy()

                timestamp = frame_idx / fps
                frame_path = frames_dir / f"f_{frame_idx:06d}_{timestamp:.1f}s.jpg"
                cv2.imwrite(str(frame_path), subtitle_region)
                frame_results.append((frame_path, timestamp))

            frame_idx += 1

        cap.release()
        logger.info("提取帧完成: %s, 有效帧 %d/%d",
                     aweme_id, len(frame_results), total_frames // frame_interval + 1)
        return frame_results

    def _ocr_single_frame(self, frame_path: Path) -> str:
        """对单帧字幕区域进行 OCR（PaddleOCR 主引擎 + EasyOCR 回退）"""
        # 优先 PaddleOCR（PP-OCRv4，中文准确率极高）
        paddle = _get_paddle_ocr()
        try:
            r = paddle.ocr(str(frame_path), cls=False)
            if r and r[0]:
                texts = [line[1][0] for line in r[0]]
                return "".join(t.strip() for t in texts if t.strip())
        except Exception as e:
            logger.debug("PaddleOCR 帧失败: %s, %s", frame_path.name, e)

        # 回退 EasyOCR
        reader = _get_easyocr_reader()
        try:
            results = reader.readtext(str(frame_path), detail=0, paragraph=False)
            if not results:
                return ""
            return "".join(t.strip() for t in results if t.strip())
        except Exception as e:
            logger.debug("EasyOCR 帧失败: %s, %s", frame_path.name, e)
            return ""

    def extract_subtitles(self, video_path: Path, aweme_id: str) -> Optional[str]:
        """
        从视频中提取硬字幕文本

        Args:
            video_path: 视频文件路径
            aweme_id: 作品 ID

        Returns:
            提取的字幕文本（逐行），失败返回 None
        """
        # Step 1: 提取帧
        frames = self.extract_frames(video_path, aweme_id)
        if not frames:
            logger.warning("未提取到有效帧: %s", aweme_id)
            return None

        # Step 2: OCR 逐帧识别
        all_texts: List[str] = []
        logger.info("OCR 识别中: %s, 共 %d 帧", aweme_id, len(frames))

        for fp, ts in frames:
            text = self._ocr_single_frame(fp)
            if text:
                all_texts.append(text)

        logger.debug("原始 OCR 行数: %d", len(all_texts))

        # Step 3: 后处理 - 单行纠错
        corrected = [_postprocess_ocr(t) for t in all_texts]
        corrected = [t for t in corrected if t]  # 移除空行

        # Step 4: 模糊去重合并
        deduped = _fuzzy_deduplicate(corrected)

        transcript = "\n".join(deduped)

        if transcript:
            logger.info("OCR 提取完成: %s (%d 行 -> %d 行, %d 字符)",
                         aweme_id, len(all_texts), len(deduped), len(transcript))
            # 自动保存转录到临时文件
            txt_path = self.temp_dir / f"{aweme_id}_ocr_transcript.txt"
            txt_path.write_text(transcript, encoding="utf-8")
        else:
            logger.warning("OCR 未识别到文字: %s", aweme_id)

        return transcript or None

    def cleanup_frames(self, aweme_id: str) -> None:
        """清理帧临时文件夹"""
        frames_dir = self.temp_dir / f"{aweme_id}_frames"
        if frames_dir.exists():
            shutil.rmtree(frames_dir, ignore_errors=True)

    def process_video(self, aweme_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        完整处理流程: 下载视频 -> OCR 提取硬字幕 + 语音转录双路并行 -> 按完整性择优

        status 值:
            - success: OCR 提取成功且内容更完整（硬字幕覆盖充分）
            - merge_audio: OCR 有结果但语音转录更长，使用语音转录（视频仅部分硬字幕）
            - fallback_audio: OCR 无结果，使用语音转录
            - ocr_only: whisper 不可用，仅 OCR 结果
            - audio_only: OCR 失败，仅语音转录结果（同 fallback_audio）
            - ocr_empty: OCR 和语音转录都失败
            - tools_unavailable: ffmpeg 不可用
            - download_failed: 视频下载失败
            - skipped: 非视频内容
        """
        # 语音转录比 OCR 长此比例以上时，优先使用语音转录
        WHISPER_PREFER_RATIO = 0.30

        aweme_id = aweme_data.get("aweme_id", "")
        result: Dict[str, Any] = {
            **aweme_data,
            "transcript": "",
            "extraction_status": "skipped",
        }

        if aweme_data.get("media_type") != "video":
            logger.debug("非视频内容，跳过: %s", aweme_id)
            return result

        if not self.is_available():
            logger.warning("ffmpeg 不可用，跳过: %s", aweme_id)
            result["extraction_status"] = "tools_unavailable"
            return result

        video_url = aweme_data.get("video_play_url", "")
        if not video_url:
            logger.warning("无播放地址，跳过: %s", aweme_id)
            result["extraction_status"] = "no_url"
            return result

        # Step 1: 下载视频（OCR 和语音转录共用同一文件）
        video_path = self.download_video(video_url, aweme_id)
        if not video_path:
            result["extraction_status"] = "download_failed"
            return result

        ocr_transcript: Optional[str] = None
        audio_transcript: Optional[str] = None

        try:
            # Step 2: OCR 提取硬字幕
            ocr_transcript = self.extract_subtitles(video_path, aweme_id)
            ocr_len = len(ocr_transcript) if ocr_transcript else 0
            logger.info("OCR 结果: %s, 字符数=%d", aweme_id, ocr_len)

            # Step 3: 语音转录（无论 OCR 是否有结果，始终执行以保障完整性）
            if self._whisper_available:
                wav_path = self._convert_to_wav(video_path, aweme_id)
                if wav_path:
                    try:
                        audio_transcript = self._transcribe_audio(wav_path, aweme_id)
                    finally:
                        wav_path.unlink(missing_ok=True)

            audio_len = len(audio_transcript) if audio_transcript else 0
            logger.info("语音转录结果: %s, 字符数=%d", aweme_id, audio_len)

            # Step 4: 按完整性择优选择最终转录
            if ocr_transcript and audio_transcript:
                # 双路都有结果，比较完整性
                if audio_len > ocr_len * (1 + WHISPER_PREFER_RATIO):
                    # 语音转录显著更长，说明仅部分硬字幕，使用语音转录
                    logger.info(
                        "语音转录更完整 (%d > %d, +%.0f%%)，使用语音转录: %s",
                        audio_len, ocr_len,
                        (audio_len - ocr_len) / max(ocr_len, 1) * 100,
                        aweme_id,
                    )
                    result["transcript"] = audio_transcript
                    result["extraction_status"] = "merge_audio"
                else:
                    # 长度相近，OCR 准确率更高，使用 OCR 结果
                    logger.info(
                        "OCR 与语音转录长度相近 (%d vs %d)，使用 OCR 结果: %s",
                        ocr_len, audio_len, aweme_id,
                    )
                    result["transcript"] = ocr_transcript
                    result["extraction_status"] = "success"
            elif ocr_transcript:
                # 仅 OCR 有结果（whisper 不可用或失败）
                logger.info("仅有 OCR 结果，使用 OCR: %s (%d 字符)", aweme_id, ocr_len)
                result["transcript"] = ocr_transcript
                result["extraction_status"] = "ocr_only"
            elif audio_transcript:
                # 仅语音转录有结果
                logger.info("OCR 无结果，使用语音转录: %s (%d 字符)", aweme_id, audio_len)
                result["transcript"] = audio_transcript
                result["extraction_status"] = "fallback_audio"
            else:
                # 双路都失败
                logger.warning("OCR 和语音转录均无结果: %s", aweme_id)
                result["extraction_status"] = "ocr_empty"

        finally:
            video_path.unlink(missing_ok=True)
            self.cleanup_frames(aweme_id)

        return result

    def cleanup(self, aweme_id: str) -> None:
        """清理指定作品的临时文件"""
        video_path = self.temp_dir / f"{aweme_id}_video.mp4"
        video_path.unlink(missing_ok=True)
        self.cleanup_frames(aweme_id)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    extractor = OCRVideoExtractor()
    print(f"ffmpeg: {'可用' if extractor._ffmpeg_available else '不可用'}")
    print("EasyOCR 将在首次使用时加载")
