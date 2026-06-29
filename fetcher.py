"""
抖音收藏夹抓取模块
通过 Cookie 登录 → 调用抖音 API → 拉取收藏夹列表及视频/图文内容
"""
import json
import logging
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode

import requests

from config import config
from utils.xbogus import XBogus

logger = logging.getLogger(__name__)

# 抖音 API 基础 URL
BASE_URL = "https://www.douyin.com"

# 浏览器 User-Agent（Chrome 139）
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"
)

# XBogus 签名器（单例）
_signer = XBogus(USER_AGENT)


def _parse_cookies(cookie_str: str) -> Dict[str, str]:
    """解析 Cookie 字符串为字典"""
    cookies: Dict[str, str] = {}
    if not cookie_str:
        return cookies
    for item in cookie_str.split(";"):
        item = item.strip()
        if "=" in item:
            key, _, value = item.partition("=")
            cookies[key.strip()] = value.strip()
    return cookies


def _default_query_params() -> Dict[str, str]:
    """生成默认查询参数（模拟 Web 端请求）"""
    return {
        "device_platform": "webapp",
        "aid": "6383",
        "channel": "channel_pc_web",
        "update_version_code": "170400",
        "pc_client_type": "1",
        "pc_libra_divert": "Windows",
        "version_code": "290100",
        "version_name": "29.1.0",
        "cookie_enabled": "true",
        "screen_width": "1536",
        "screen_height": "864",
        "browser_language": "zh-CN",
        "browser_platform": "Win32",
        "browser_name": "Chrome",
        "browser_version": "139.0.0.0",
        "browser_online": "true",
        "engine_name": "Blink",
        "engine_version": "139.0.0.0",
        "os_name": "Windows",
        "os_version": "10",
        "cpu_core_num": "16",
        "device_memory": "8",
        "platform": "PC",
        "downlink": "10",
        "effective_type": "4g",
        "round_trip_time": "200",
        "support_h265": "1",
        "support_dash": "1",
        "uifid": "",
    }


def _build_signed_url(path: str, params: Dict[str, Any]) -> str:
    """构建带 X-Bogus 签名的完整 URL"""
    query = urlencode(params)
    base_url = f"{BASE_URL}{path}"
    unsigned = f"{base_url}?{query}"
    signed_url, _, ua = _signer.build(unsigned)
    return signed_url


def _api_request(
    path: str,
    params: Dict[str, Any],
    cookies: Dict[str, str],
    max_retries: int = 3,
) -> Dict[str, Any]:
    """发送签名的 API 请求，支持重试"""
    signed_url = _build_signed_url(path, params)
    headers = {
        "User-Agent": USER_AGENT,
        "Referer": "https://www.douyin.com/?recommend=1",
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    for attempt in range(max_retries):
        try:
            resp = requests.get(
                signed_url,
                headers=headers,
                cookies=cookies,
                timeout=30,
                proxies={"http": None, "https": None},
            )
            if resp.status_code == 200:
                if not resp.content:
                    logger.warning("API 返回空内容 (anti-bot)，重试 %d/%d", attempt + 1, max_retries)
                    time.sleep(2 if attempt == 0 else 5)
                    continue
                try:
                    data = resp.json()
                except Exception:
                    logger.warning("非 JSON 响应，长度=%d，内容=%r", len(resp.content), resp.content[:200])
                    return {}
                if isinstance(data, dict):
                    return data
                return {}
            elif resp.status_code < 500:
                logger.debug("API 请求失败: %s, status=%s", path, resp.status_code)
                return {}
            time.sleep(2 if attempt == 0 else 5)
        except requests.RequestException as e:
            logger.debug("API 请求异常: %s, %s", path, e)
            if attempt < max_retries - 1:
                time.sleep(2)

    logger.error("API 请求失败（已重试 %d 次）: %s", max_retries, path)
    return {}


class DouyinFetcher:
    """抖音收藏夹抓取器"""

    def __init__(self, cookie_str: Optional[str] = None):
        """
        初始化抓取器

        Args:
            cookie_str: Cookie 字符串，不传则从配置读取
        """
        self.cookie_str = cookie_str or config.douyin.cookie
        self.cookies = _parse_cookies(self.cookie_str)
        self.request_interval = config.douyin.request_interval
        self._sec_uid: Optional[str] = None
        self._self_info: Optional[Dict[str, Any]] = None

    def get_self_info(self) -> Dict[str, Any]:
        """获取当前登录用户信息（含 sec_uid）"""
        if self._self_info:
            return self._self_info

        params = _default_query_params()
        data = _api_request("/aweme/v1/web/user/profile/self/", params, self.cookies)
        user = data.get("user", {}) if data else {}

        self._self_info = user
        self._sec_uid = user.get("sec_uid", "")
        return user

    @property
    def sec_uid(self) -> str:
        """当前用户的 sec_uid"""
        if not self._sec_uid:
            self.get_self_info()
        return self._sec_uid or ""

    def list_collections(self) -> List[Dict[str, Any]]:
        """
        获取当前用户的所有收藏夹列表

        Returns:
            [{collects_id, collects_name, collects_count, ...}, ...]
        """
        collections: List[Dict[str, Any]] = []
        cursor = 0
        has_more = True

        while has_more:
            params = _default_query_params()
            params.update({
                "cursor": cursor,
                "count": 10,
                "version_code": "170400",
                "version_name": "17.4.0",
            })

            data = _api_request("/aweme/v1/web/collects/list/", params, self.cookies)
            if not data:
                break

            collects_list = data.get("collects_list", [])
            if not isinstance(collects_list, list):
                break

            for item in collects_list:
                if isinstance(item, dict):
                    collections.append(item)

            has_more_val = data.get("has_more", False)
            try:
                has_more = bool(int(has_more_val))
            except (TypeError, ValueError):
                has_more = bool(has_more_val)

            next_cursor = int(data.get("cursor", 0) or 0)
            if has_more and next_cursor == cursor:
                break
            cursor = next_cursor

            if has_more:
                time.sleep(self.request_interval)

        logger.info("获取到 %d 个收藏夹", len(collections))
        return collections

    def get_collection_items(
        self,
        collects_id: str,
        max_pages: int = 0,
    ) -> List[Dict[str, Any]]:
        """
        获取指定收藏夹内的所有内容（视频+图文）

        Args:
            collects_id: 收藏夹 ID
            max_pages: 最大翻页数，0 表示不限

        Returns:
            作品列表，每项包含 aweme_id、desc、author、images（图文）、video（视频）等字段
        """
        items: List[Dict[str, Any]] = []
        seen_ids: set[str] = set()
        cursor = 0
        has_more = True
        page_count = 0

        while has_more:
            if max_pages > 0 and page_count >= max_pages:
                break

            params = _default_query_params()
            params.update({
                "collects_id": str(collects_id),
                "cursor": cursor,
                "count": 20,
                "version_code": "170400",
                "version_name": "17.4.0",
            })

            data = _api_request("/aweme/v1/web/collects/video/list/", params, self.cookies)
            if not data:
                break

            aweme_list = data.get("aweme_list", [])
            if not isinstance(aweme_list, list) or not aweme_list:
                break

            for aweme in aweme_list:
                if not isinstance(aweme, dict):
                    continue
                aweme_id = str(aweme.get("aweme_id", ""))
                if not aweme_id or aweme_id in seen_ids:
                    continue
                seen_ids.add(aweme_id)
                items.append(aweme)

            has_more_val = data.get("has_more", False)
            try:
                has_more = bool(int(has_more_val))
            except (TypeError, ValueError):
                has_more = bool(has_more_val)

            next_cursor = int(data.get("cursor", 0) or 0)
            if has_more and next_cursor == cursor:
                logger.warning("收藏夹 %s 游标未前进，退出翻页", collects_id)
                break
            cursor = next_cursor
            page_count += 1

            if has_more:
                time.sleep(self.request_interval)

        logger.info("收藏夹 %s 获取到 %d 个作品", collects_id, len(items))
        return items

    @staticmethod
    def parse_aweme(aweme: Dict[str, Any]) -> Dict[str, Any]:
        """
        从 API 原始数据中提取结构化信息

        Returns:
            {
                aweme_id: str,        # 作品 ID
                media_type: str,      # "video" 或 "image"
                desc: str,            # 标题/描述
                author_name: str,     # 作者昵称
                author_id: str,       # 作者 ID
                create_time: int,     # 发布时间戳
                video_cover: str,     # 封面图 URL（视频）
                video_play_url: str,  # 播放地址（视频）
                images: [str],        # 图片 URL 列表（图文）
                share_url: str,       # 分享链接
                duration: int,        # 时长（毫秒，视频）
            }
        """
        is_image = bool(aweme.get("images")) or aweme.get("media_type") == 2

        author = aweme.get("author", {}) or {}
        video = aweme.get("video", {}) or {}

        # 提取图片列表（图文）
        images: List[str] = []
        raw_images = aweme.get("images", [])
        if isinstance(raw_images, list):
            for img in raw_images:
                if isinstance(img, dict):
                    url_list = img.get("url_list", [])
                    if url_list:
                        images.append(str(url_list[0]))

        # 提取视频封面
        cover = ""
        cover_info = video.get("cover", {}) or {}
        if isinstance(cover_info, dict):
            cover_list = cover_info.get("url_list", [])
            if cover_list:
                cover = str(cover_list[0])

        # 视频播放地址
        play_url = ""
        play_addr = video.get("play_addr", {}) or {}
        if isinstance(play_addr, dict):
            play_list = play_addr.get("url_list", [])
            if play_list:
                play_url = str(play_list[0])

        # 分享链接
        aweme_id = str(aweme.get("aweme_id", ""))
        share_url = f"https://www.douyin.com/video/{aweme_id}" if not is_image else f"https://www.douyin.com/note/{aweme_id}"

        return {
            "aweme_id": aweme_id,
            "media_type": "image" if is_image else "video",
            "desc": str(aweme.get("desc", "")),
            "author_name": str(author.get("nickname", "")),
            "author_id": str(author.get("uid", "")),
            "create_time": int(aweme.get("create_time", 0)),
            "video_cover": cover,
            "video_play_url": play_url,
            "images": images,
            "share_url": share_url,
            "duration": int(video.get("duration", 0)),
        }


# ---------- 增量处理管理 ----------

def load_processed_records() -> Dict[str, Any]:
    """加载已处理记录"""
    path = config.sync.processed_records_path
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        logger.warning("已处理记录文件损坏，将重新创建")
        return {}


def save_processed_records(records: Dict[str, Any]) -> None:
    """保存已处理记录"""
    path = config.sync.processed_records_path
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)


def filter_new_items(items: List[Dict[str, Any]], records: Dict[str, Any]) -> List[Dict[str, Any]]:
    """过滤出未处理的新作品"""
    new_items = []
    for item in items:
        aweme_id = str(item.get("aweme_id", ""))
        if aweme_id and aweme_id not in records:
            new_items.append(item)
    return new_items


def mark_processed(
    aweme_id: str,
    records: Dict[str, Any],
    doc_id: str = "",
) -> Dict[str, Any]:
    """标记作品为已处理"""
    records[aweme_id] = {
        "doc_id": doc_id,
        "synced_at": int(time.time()),
        "synced_time": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    return records


if __name__ == "__main__":
    # 测试：列出收藏夹
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    fetcher = DouyinFetcher()

    if not fetcher.cookie_str or "your_" in fetcher.cookie_str:
        print("请先在 .env 中设置 DOUYIN_COOKIE")
        exit(1)

    # 获取用户信息
    user = fetcher.get_self_info()
    print(f"当前用户: {user.get('nickname', '未知')} (sec_uid={fetcher.sec_uid})")

    # 列出收藏夹
    collections = fetcher.list_collections()
    print(f"\n收藏夹列表 ({len(collections)} 个):")
    for c in collections:
        cid = c.get("collects_id", "")
        cname = c.get("collects_name", "未命名")
        ccount = c.get("total", 0)
        print(f"  [{cid}] {cname} ({ccount} 个作品)")

    if collections:
        # 测试：获取第一个收藏夹的前 5 个作品
        first = collections[0]
        cid = str(first.get("collects_id", ""))
        print(f"\n测试获取收藏夹: {first.get('collects_name', '')}")
        items = fetcher.get_collection_items(cid, max_pages=1)
        for item in items[:3]:
            parsed = DouyinFetcher.parse_aweme(item)
            print(f"  [{parsed['media_type']}] {parsed['desc'][:50]}... by @{parsed['author_name']}")
