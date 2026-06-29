"""
飞书同步模块
将结构化文档导入飞书云文档并组织到知识库目录结构中

通过飞书 Open API:
- 获取 tenant_access_token
- 导入 Markdown 创建 Docx 文档
- 创建/管理文件夹层级
- 移动文档到指定文件夹
- 发送每日摘要通知
"""
import json
import logging
import time
from typing import Any, Dict, List, Optional

import requests

from config import config

logger = logging.getLogger(__name__)

# 系统代理绕过（避免 requests 走错了代理导致连接失败）
_PROXY_NONE = {"http": None, "https": None}

# 飞书 Open API 基础 URL
FEISHU_BASE = "https://open.feishu.cn/open-apis"


class FeishuSyncError(Exception):
    """飞书同步异常"""
    pass


class FeishuSyncer:
    """飞书同步器 - 负责文档创建与知识库组织"""

    def __init__(self) -> None:
        self.app_id = config.feishu.app_id
        self.app_secret = config.feishu.app_secret
        self.folder_token = config.feishu.folder_token
        self.webhook_url = config.feishu.webhook_url
        self.request_interval = config.feishu.request_interval
        self._tenant_token: Optional[str] = None
        self._token_expire: float = 0.0

    def _get_token(self) -> str:
        """获取 tenant_access_token（带缓存）"""
        if self._tenant_token and time.time() < self._token_expire:
            return self._tenant_token

        url = f"{FEISHU_BASE}/auth/v3/tenant_access_token/internal"
        data = {
            "app_id": self.app_id,
            "app_secret": self.app_secret,
        }

        try:
            resp = requests.post(url, json=data, timeout=15, proxies=_PROXY_NONE)
            resp.raise_for_status()
            result = resp.json()
            code = result.get("code", -1)
            if code != 0:
                raise FeishuSyncError(f"获取 token 失败: code={code}, msg={result.get('msg', '')}")

            self._tenant_token = result["tenant_access_token"]
            self._token_expire = time.time() + result.get("expire", 7200) - 300  # 提前5分钟过期
            logger.info("飞书 token 获取成功，有效期 %d 秒", result.get("expire", 7200))
            return self._tenant_token

        except requests.RequestException as e:
            raise FeishuSyncError(f"获取飞书 token 网络异常: {e}")

    def _api_headers(self) -> Dict[str, str]:
        """构建 API 请求头"""
        return {
            "Authorization": f"Bearer {self._get_token()}",
            "Content-Type": "application/json",
        }

    def _rate_limit(self) -> None:
        """请求限流"""
        time.sleep(self.request_interval)

    def delete_document(self, doc_token: str) -> bool:
        """
        删除指定飞书文档

        Args:
            doc_token: 文档 token (docx document_id)

        Returns:
            是否成功
        """
        url = f"{FEISHU_BASE}/drive/v1/files/{doc_token}?type=docx"
        self._rate_limit()

        try:
            resp = requests.delete(url, headers=self._api_headers(), timeout=15, proxies=_PROXY_NONE)
            result = resp.json()
            code = result.get("code", -1)
            if code == 0:
                logger.info("文档已删除: %s", doc_token)
                return True
            else:
                logger.warning("删除文档失败: %s, code=%s, msg=%s", doc_token, code, result.get("msg", ""))
                return False
        except requests.RequestException as e:
            logger.error("删除文档网络异常: %s, %s", doc_token, e)
            return False

    def create_folder(self, name: str, parent_token: str) -> Optional[str]:
        """
        在指定父文件夹下创建子文件夹

        Args:
            name: 文件夹名称
            parent_token: 父文件夹的 token

        Returns:
            新文件夹的 token，失败返回 None
        """
        url = f"{FEISHU_BASE}/drive/v1/files/create_folder"
        data = {
            "name": name,
            "folder_token": parent_token,
        }

        try:
            resp = requests.post(url, headers=self._api_headers(), json=data, timeout=15, proxies=_PROXY_NONE)
            result = resp.json()
            code = result.get("code", -1)

            if code == 0:
                folder_token = result.get("data", {}).get("token", "")
                logger.info("文件夹创建成功: %s (token=%s)", name, folder_token)
                return folder_token
            elif code == 101302:  # 同名文件已存在
                logger.debug("文件夹已存在: %s", name)
                return self._find_folder_by_name(name, parent_token)
            else:
                logger.warning("创建文件夹失败: %s, code=%s, msg=%s", name, code, result.get("msg", ""))
                return None

        except requests.RequestException as e:
            logger.error("创建文件夹网络异常: %s, %s", name, e)
            return None

    def _find_folder_by_name(self, name: str, parent_token: str) -> Optional[str]:
        """按名称查找子文件夹"""
        url = f"{FEISHU_BASE}/drive/v1/files"
        params = {
            "folder_token": parent_token,
            "page_size": 50,
        }

        try:
            resp = requests.get(url, headers=self._api_headers(), params=params, timeout=15, proxies=_PROXY_NONE)
            result = resp.json()
            if result.get("code") == 0:
                files = result.get("data", {}).get("files", [])
                for f in files:
                    if f.get("name") == name and f.get("type") == "folder":
                        return f.get("token", "")
        except Exception as e:
            logger.debug("查找文件夹异常: %s", e)

        return None

    def import_document(self, title: str, content: str, folder_token: str) -> Optional[str]:
        """
        将 Markdown 内容导入为飞书 Docx 文档

        流程: 创建空文档 → Markdown 转 blocks → 写入 blocks
        文档直接创建在目标文件夹内，无需事后移动。

        Args:
            title: 文档标题
            content: Markdown 格式内容
            folder_token: 目标文件夹 token

        Returns:
            文档 token，失败返回 None
        """
        safe_title = title[:250]  # 飞书标题长度限制

        # Step 1: 在目标文件夹创建空 Docx 文档
        self._rate_limit()
        create_url = f"{FEISHU_BASE}/docx/v1/documents"
        create_data = {"title": safe_title, "folder_token": folder_token}

        try:
            resp = requests.post(create_url, headers=self._api_headers(), json=create_data,
                                 timeout=15, proxies=_PROXY_NONE)
            result = resp.json()

            if result.get("code") != 0:
                logger.error("创建文档失败: %s, code=%s, msg=%s",
                             title, result.get("code"), result.get("msg", ""))
                return None

            doc_id = result.get("data", {}).get("document", {}).get("document_id", "")
            if not doc_id:
                logger.error("创建文档成功但未返回 document_id: %s", title)
                return None

        except requests.RequestException as e:
            logger.error("创建文档网络异常: %s, %s", title, e)
            return None

        # Step 2: 将 Markdown 转换为文档 blocks
        self._rate_limit()
        convert_url = f"{FEISHU_BASE}/docx/v1/documents/blocks/convert"

        try:
            resp = requests.post(convert_url, headers=self._api_headers(),
                                 json={"content": content, "content_type": "markdown"},
                                 timeout=30, proxies=_PROXY_NONE)
            result = resp.json()

            if result.get("code") != 0:
                logger.error("Markdown 转 blocks 失败: %s, code=%s, msg=%s",
                             title, result.get("code"), result.get("msg", ""))
                return doc_id  # 空文档已创建，仍返回 token

            blocks = result.get("data", {}).get("blocks", [])
            if not blocks:
                logger.warning("Markdown 转 blocks 返回空列表: %s", title)
                return doc_id

        except requests.RequestException as e:
            logger.error("Markdown 转 blocks 网络异常: %s, %s", title, e)
            return doc_id  # 空文档已创建，仍返回 token

        # Step 3: 将 blocks 分批写入文档（API 限制每批最多 50 个）
        self._rate_limit()
        children_url = f"{FEISHU_BASE}/docx/v1/documents/{doc_id}/blocks/{doc_id}/children"

        batch_size = 50
        total_batches = (len(blocks) + batch_size - 1) // batch_size

        try:
            all_ok = True
            for batch_idx in range(total_batches):
                start = batch_idx * batch_size
                end = start + batch_size
                batch = blocks[start:end]

                # index=-1 表示追加到末尾
                batch_data = {"children": batch, "index": -1}
                resp = requests.post(children_url, headers=self._api_headers(),
                                     json=batch_data, timeout=30, proxies=_PROXY_NONE)
                result = resp.json()

                if result.get("code") != 0:
                    logger.warning("写入第 %d/%d 批 blocks 失败: %s, code=%s, msg=%s",
                                   batch_idx + 1, total_batches, title,
                                   result.get("code"), result.get("msg", ""))
                    all_ok = False
                else:
                    logger.debug("写入第 %d/%d 批 blocks 成功 (%d 个)", batch_idx + 1, total_batches, len(batch))

            if all_ok:
                logger.info("文档创建成功: %s (token=%s, blocks=%d, batches=%d)",
                            title, doc_id, len(blocks), total_batches)
            else:
                logger.warning("部分 blocks 写入失败: %s (空文档已创建)", title)

        except requests.RequestException as e:
            logger.warning("写入文档内容网络异常: %s, %s (空文档已创建)", title, e)

        return doc_id

    def ensure_folder_path(self, *folder_names: str) -> Optional[str]:
        """
        确保目录路径存在，逐层创建缺失的文件夹

        Args:
            folder_names: 文件夹名称序列，如 ("收藏夹A", "AI工具")

        Returns:
            最深层文件夹的 token，失败返回 None
        """
        current_token = self.folder_token
        if not current_token:
            logger.error("未配置飞书目标文件夹 token")
            return None

        for name in folder_names:
            if not name:
                continue
            # 查找已有文件夹
            existing = self._find_folder_by_name(name, current_token)
            if existing:
                current_token = existing
                logger.debug("使用已有文件夹: %s", name)
            else:
                # 创建新文件夹
                new_token = self.create_folder(name, current_token)
                if not new_token:
                    return None
                current_token = new_token
                self._rate_limit()

        return current_token

    def sync_item(
        self,
        aweme_data: Dict[str, Any],
        collection_name: str,
        document: str,
    ) -> Optional[str]:
        """
        同步单个作品到飞书

        Args:
            aweme_data: 处理后的作品数据
            collection_name: 收藏夹名称
            document: Markdown 格式的文档内容

        Returns:
            doc_token - 文档 token，失败返回 None
        """
        note = aweme_data.get("note") or {}
        research = aweme_data.get("research_report") or {}
        rq = research.get("phase1_rq", {}) or {}
        title = aweme_data.get("desc", "无标题")[:100]
        aweme_id = aweme_data.get("aweme_id", "")

        # 确保目录路径: collection_name
        folder_token = self.ensure_folder_path(collection_name)
        if not folder_token:
            logger.error("无法创建目录路径: %s", collection_name)
            return None

        # 文档标题格式：核心研究问题 — 作者（优先使用研究问题，其次旧版摘要）
        author = aweme_data.get("author_name", "未知")
        summary = rq.get("primary_question", "") or note.get("one_line_summary", title[:30])
        safe_title = f"{summary} — @{author}"[:250]

        # 导入文档
        doc_token = self.import_document(safe_title, document, folder_token)
        return doc_token

    def send_daily_summary(self, stats: Dict[str, Any]) -> bool:
        """
        发送每日同步摘要到飞书群/webhook

        Args:
            stats: 统计信息 {"new_items": N, "collections": {...}}
        """
        if not self.webhook_url:
            logger.info("未配置飞书 webhook，跳过消息推送")
            return False

        new_items = stats.get("new_items", 0)
        collections = stats.get("collections", {})

        # 构建消息卡片
        content_lines = [
            "## 抖音收藏同步日报\n",
            f"**同步时间**：{time.strftime('%Y-%m-%d %H:%M')}\n",
            f"**新增内容**：{new_items} 篇\n",
        ]

        if collections:
            content_lines.append("### 收藏夹分布")
            for name, count in collections.items():
                content_lines.append(f"- {name}：{count} 篇")
            content_lines.append("")

        content_lines.append(f"> 查看知识库：[打开飞书文件夹](https://zcn3f5vdfk1f.feishu.cn/drive/folder/{self.folder_token})\n")

        message = {
            "msg_type": "interactive",
            "card": {
                "header": {
                    "title": {"tag": "plain_text", "content": "抖音收藏同步日报"},
                    "template": "blue",
                },
                "elements": [
                    {
                        "tag": "markdown",
                        "content": "\n".join(content_lines),
                    }
                ],
            },
        }

        try:
            resp = requests.post(self.webhook_url, json=message, timeout=15, proxies=_PROXY_NONE)
            if resp.status_code == 200:
                logger.info("每日摘要已发送")
                return True
            else:
                logger.warning("发送摘要失败: HTTP %s", resp.status_code)
                return False
        except requests.RequestException as e:
            logger.error("发送摘要网络异常: %s", e)
            return False


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    syncer = FeishuSyncer()
    if not syncer.app_id or "your_" in syncer.app_id:
        print("请先在 .env 中设置 FEISHU_APP_ID 和 FEISHU_APP_SECRET")
        exit(1)

    print(f"目标文件夹: {syncer.folder_token}")
    print(f"飞书 App: {syncer.app_id[:10]}...")

    # 测试 token 获取
    try:
        token = syncer._get_token()
        print(f"Token 获取成功: {token[:20]}...")
    except FeishuSyncError as e:
        print(f"Token 获取失败: {e}")
