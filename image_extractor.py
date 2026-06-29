"""
图文内容提取模块
下载图片 → EasyOCR 识别 → 合并文案
"""
import logging
import os
from pathlib import Path
from typing import Dict, List, Any, Optional

import requests

from config import config

logger = logging.getLogger(__name__)

# EasyOCR 延迟导入（首次加载模型较慢）
_reader = None


def _get_reader():
    """获取 EasyOCR Reader 实例（懒加载）"""
    global _reader
    if _reader is None:
        try:
            import easyocr
            _reader = easyocr.Reader(["ch_sim", "en"], gpu=False, verbose=False)
            logger.info("EasyOCR 初始化完成")
        except Exception as e:
            logger.error("EasyOCR 初始化失败: %s", e)
            raise
    return _reader


class ImageExtractor:
    """图文内容提取器"""

    def __init__(self) -> None:
        self.temp_dir = config.temp_images_dir
        self._available: Optional[bool] = None

    def is_available(self) -> bool:
        """检查 EasyOCR 是否可用"""
        if self._available is not None:
            return self._available
        try:
            _get_reader()
            self._available = True
        except Exception:
            self._available = False
        return self._available

    def download_images(self, image_urls: List[str], aweme_id: str) -> List[Path]:
        """
        下载图文内容中的所有图片

        Args:
            image_urls: 图片 URL 列表
            aweme_id: 作品 ID

        Returns:
            下载成功的图片文件路径列表
        """
        downloaded: List[Path] = []
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"
            ),
            "Referer": "https://www.douyin.com/",
        }

        for idx, url in enumerate(image_urls):
            if not url:
                continue
            output_path = self.temp_dir / f"{aweme_id}_{idx}.jpg"
            try:
                resp = requests.get(url, headers=headers, timeout=30, proxies={"http": None, "https": None})
                if resp.status_code == 200 and resp.content:
                    with open(output_path, "wb") as f:
                        f.write(resp.content)
                    if output_path.stat().st_size > 0:
                        downloaded.append(output_path)
                    else:
                        output_path.unlink(missing_ok=True)
                else:
                    logger.debug("图片下载失败 HTTP %s: %s/%d", resp.status_code, aweme_id, idx)
            except requests.RequestException as e:
                logger.debug("图片下载异常: %s/%d, %s", aweme_id, idx, e)

        logger.info("图片下载: %s → %d/%d 张", aweme_id, len(downloaded), len(image_urls))
        return downloaded

    def ocr_images(self, image_paths: List[Path]) -> str:
        """
        对图片进行 OCR 识别

        Args:
            image_paths: 图片文件路径列表

        Returns:
            合并后的 OCR 文本
        """
        if not image_paths:
            return ""

        try:
            reader = _get_reader()
        except Exception:
            logger.error("EasyOCR 不可用，跳过 OCR")
            return ""

        all_text: List[str] = []
        for img_path in image_paths:
            try:
                results = reader.readtext(str(img_path))
                text = " ".join([item[1] for item in results if item[1] and item[1].strip()])
                if text:
                    all_text.append(text)
            except Exception as e:
                logger.warning("OCR 识别失败: %s, %s", img_path.name, e)

        return "\n".join(all_text)

    def process_images(self, aweme_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        处理图文内容：下载图片 → OCR → 合并文案

        Args:
            aweme_data: 由 fetcher.parse_aweme() 返回的结构化数据

        Returns:
            添加了 ocr_text 和 combined_text 字段的 aweme_data
        """
        aweme_id = aweme_data.get("aweme_id", "")
        result: Dict[str, Any] = {
            **aweme_data,
            "ocr_text": "",
            "combined_text": aweme_data.get("desc", ""),
            "ocr_status": "skipped",
        }

        if aweme_data.get("media_type") != "image":
            logger.debug("非图文内容，跳过 OCR: %s", aweme_id)
            return result

        if not self.is_available():
            logger.warning("EasyOCR 不可用，跳过: %s", aweme_id)
            result["ocr_status"] = "tools_unavailable"
            return result

        image_urls = aweme_data.get("images", [])
        if not image_urls:
            logger.warning("无图片 URL，跳过: %s", aweme_id)
            result["ocr_status"] = "no_images"
            return result

        # Step 1: 下载图片
        image_paths = self.download_images(image_urls, aweme_id)
        if not image_paths:
            result["ocr_status"] = "download_failed"
            return result

        try:
            # Step 2: OCR 识别
            ocr_text = self.ocr_images(image_paths)
            if ocr_text:
                result["ocr_text"] = ocr_text
                # 合并文案与 OCR 文本
                desc = aweme_data.get("desc", "")
                if desc and ocr_text:
                    result["combined_text"] = f"{desc}\n\n[图片文字]\n{ocr_text}"
                elif ocr_text:
                    result["combined_text"] = ocr_text
                result["ocr_status"] = "success"
            else:
                result["ocr_status"] = "ocr_empty"
        finally:
            # 清理下载的图片
            for path in image_paths:
                path.unlink(missing_ok=True)

        return result

    def cleanup(self, aweme_id: str) -> None:
        """清理指定作品的临时图片"""
        for f in self.temp_dir.glob(f"{aweme_id}_*.jpg"):
            f.unlink(missing_ok=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    extractor = ImageExtractor()
    print(f"EasyOCR: {'可用' if extractor.is_available() else '不可用'}")
