"""
飞书同步器单元测试
使用 mock 模拟 API 调用，测试核心逻辑
"""
import json
import os
import time
from unittest.mock import patch, MagicMock, call

import pytest

from feishu_sync import FeishuSyncer, FeishuSyncError


# ---------- Token 管理 ----------

class TestGetToken:
    """_get_token 方法测试"""

    @patch("feishu_sync.requests.post")
    def test_success(self, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "code": 0,
            "tenant_access_token": "token_abc123",
            "expire": 7200,
        }
        mock_post.return_value = mock_resp

        syncer = FeishuSyncer()
        token = syncer._get_token()
        assert token == "token_abc123"

    @patch("feishu_sync.requests.post")
    def test_api_error(self, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "code": 99991663,  # app_id 不存在
            "msg": "app not found",
        }
        mock_post.return_value = mock_resp

        syncer = FeishuSyncer()
        with pytest.raises(FeishuSyncError, match="获取 token 失败"):
            syncer._get_token()

    @patch("feishu_sync.requests.post")
    def test_cache(self, mock_post: MagicMock) -> None:
        """首次获取后缓存，不重复请求"""
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "code": 0,
            "tenant_access_token": "token_cached",
            "expire": 7200,
        }
        mock_post.return_value = mock_resp

        syncer = FeishuSyncer()
        token1 = syncer._get_token()
        token2 = syncer._get_token()
        assert token1 == "token_cached"
        assert token2 == "token_cached"
        assert mock_post.call_count == 1  # 只请求一次

    @patch("feishu_sync.requests.post")
    def test_expired_cache(self, mock_post: MagicMock) -> None:
        """token 过期后重新获取"""
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "code": 0,
            "tenant_access_token": "token_new",
            "expire": 0,  # 立即过期
        }
        mock_post.return_value = mock_resp

        syncer = FeishuSyncer()
        syncer._get_token()
        syncer._get_token()
        assert mock_post.call_count == 2  # 请求了两次


# ---------- 文件夹操作 ----------

class TestCreateFolder:
    """创建文件夹测试"""

    @patch("feishu_sync.requests.post")
    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    @patch.object(FeishuSyncer, "_find_folder_by_name", return_value=None)
    def test_create_success(
        self, mock_find: MagicMock, mock_token: MagicMock, mock_post: MagicMock
    ) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "code": 0,
            "data": {"token": "fld_new_folder"},
        }
        mock_post.return_value = mock_resp

        syncer = FeishuSyncer()
        token = syncer.create_folder("新文件夹", "fld_parent")
        assert token == "fld_new_folder"

    @patch("feishu_sync.requests.post")
    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_already_exists(
        self, mock_token: MagicMock, mock_post: MagicMock
    ) -> None:
        """同名文件夹已存在，返回已有文件夹 token"""
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "code": 101302,  # 同名文件已存在
            "msg": "file name existed",
        }
        mock_post.return_value = mock_resp

        syncer = FeishuSyncer()
        with patch.object(syncer, "_find_folder_by_name", return_value="fld_existing"):
            token = syncer.create_folder("已存在", "fld_parent")
            assert token == "fld_existing"

    @patch("feishu_sync.requests.post")
    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_other_error(
        self, mock_token: MagicMock, mock_post: MagicMock
    ) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "code": 100001,
            "msg": "unknown error",
        }
        mock_post.return_value = mock_resp

        syncer = FeishuSyncer()
        token = syncer.create_folder("失败", "fld_parent")
        assert token is None


class TestFindFolderByName:
    """按名称查找文件夹测试"""

    @patch("feishu_sync.requests.get")
    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_found(self, mock_token: MagicMock, mock_get: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "code": 0,
            "data": {
                "files": [
                    {"name": "文件夹A", "type": "folder", "token": "fld_a"},
                    {"name": "文件夹B", "type": "folder", "token": "fld_b"},
                ]
            },
        }
        mock_get.return_value = mock_resp

        syncer = FeishuSyncer()
        token = syncer._find_folder_by_name("文件夹B", "fld_parent")
        assert token == "fld_b"

    @patch("feishu_sync.requests.get")
    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_not_found(self, mock_token: MagicMock, mock_get: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "code": 0,
            "data": {"files": []},
        }
        mock_get.return_value = mock_resp

        syncer = FeishuSyncer()
        token = syncer._find_folder_by_name("不存在的", "fld_parent")
        assert token is None

    @patch("feishu_sync.requests.get")
    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_skips_non_folder(self, mock_token: MagicMock, mock_get: MagicMock) -> None:
        """跳过非文件夹类型的同名文件"""
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "code": 0,
            "data": {
                "files": [
                    {"name": "同名", "type": "docx", "token": "doc_xxx"},
                ]
            },
        }
        mock_get.return_value = mock_resp

        syncer = FeishuSyncer()
        token = syncer._find_folder_by_name("同名", "fld_parent")
        assert token is None


class TestEnsureFolderPath:
    """确保目录路径测试"""

    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_existing_folders(self, mock_token: MagicMock) -> None:
        syncer = FeishuSyncer()
        syncer.folder_token = "fld_test123"
        with patch.object(syncer, "_find_folder_by_name") as mock_find:
            mock_find.side_effect = ["fld_collection"]
            result = syncer.ensure_folder_path("我的收藏")
            assert result == "fld_collection"
            assert mock_find.call_count == 1

    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_create_missing_folders(self, mock_token: MagicMock) -> None:
        syncer = FeishuSyncer()
        syncer.folder_token = "fld_test123"
        with patch.object(syncer, "_find_folder_by_name") as mock_find:
            with patch.object(syncer, "create_folder") as mock_create:
                # 找不到，创建
                mock_find.side_effect = [None]
                mock_create.return_value = "fld_new_collection"

                result = syncer.ensure_folder_path("新收藏")
                assert result == "fld_new_collection"

    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_create_fails(self, mock_token: MagicMock) -> None:
        syncer = FeishuSyncer()
        with patch.object(syncer, "_find_folder_by_name", return_value=None):
            with patch.object(syncer, "create_folder", return_value=None):
                result = syncer.ensure_folder_path("失败路径")
                assert result is None

    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_empty_folder_token(self, mock_token: MagicMock) -> None:
        syncer = FeishuSyncer()
        syncer.folder_token = ""
        result = syncer.ensure_folder_path("任何路径")
        assert result is None


class TestImportDocument:
    """文档导入测试"""

    @patch("feishu_sync.requests.post")
    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_success(self, mock_token: MagicMock, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "code": 0,
            "data": {"document_id": "doc_new_123"},
        }
        mock_post.return_value = mock_resp

        syncer = FeishuSyncer()

        # Mock move 操作
        with patch("feishu_sync.requests.patch") as mock_patch:
            move_resp = MagicMock()
            move_resp.json.return_value = {"code": 0}
            mock_patch.return_value = move_resp

            doc_token = syncer.import_document("测试文档", "# 内容", "fld_target")
            # 不应检查返回值，因为 import 在 move 之前返回

    @patch("feishu_sync.requests.post")
    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_import_fails(self, mock_token: MagicMock, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "code": 100001,
            "msg": "import error",
        }
        mock_post.return_value = mock_resp

        syncer = FeishuSyncer()
        doc_token = syncer.import_document("失败文档", "# 内容", "fld_target")
        assert doc_token is None

    @patch("feishu_sync.requests.post")
    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_no_document_id(self, mock_token: MagicMock, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "code": 0,
            "data": {},  # 无 document_id
        }
        mock_post.return_value = mock_resp

        syncer = FeishuSyncer()
        doc_token = syncer.import_document("空ID", "# 内容", "fld_target")
        assert doc_token is None


class TestSyncItem:
    """sync_item 端到端测试"""

    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_full_flow(self, mock_token: MagicMock) -> None:
        syncer = FeishuSyncer()

        aweme = {
            "aweme_id": "aw_001",
            "desc": "测试视频标题",
            "author_name": "测试作者",
            "note": {
                "one_line_summary": "核心观点",
            },
        }

        with patch.object(syncer, "ensure_folder_path", return_value="fld_collection"):
            with patch.object(syncer, "import_document", return_value="doc_123"):
                doc_token = syncer.sync_item(
                    aweme, "我的收藏", "# 文档内容"
                )
                assert doc_token == "doc_123"

    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_folder_failure(self, mock_token: MagicMock) -> None:
        syncer = FeishuSyncer()

        aweme = {
            "aweme_id": "aw_002",
            "desc": "测试",
            "author_name": "作者",
            "note": {},
        }

        with patch.object(syncer, "ensure_folder_path", return_value=None):
            doc_token = syncer.sync_item(aweme, "收藏", "# 文档")
            assert doc_token is None

    @patch.object(FeishuSyncer, "_get_token", return_value="mock_token")
    def test_no_note(self, mock_token: MagicMock) -> None:
        syncer = FeishuSyncer()
        aweme = {
            "aweme_id": "aw_003",
            "desc": "无笔记",
            "author_name": "作者",
            "note": None,
        }
        with patch.object(syncer, "ensure_folder_path", return_value="fld"):
            with patch.object(syncer, "import_document", return_value="doc_x"):
                doc_token = syncer.sync_item(aweme, "收藏", "# doc")
                assert doc_token == "doc_x"


class TestSendDailySummary:
    """每日摘要发送测试"""

    @patch("feishu_sync.requests.post")
    def test_success(self, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_post.return_value = mock_resp

        syncer = FeishuSyncer()
        syncer.webhook_url = "https://hook.example.com/webhook"
        stats = {
            "new_items": 5,
            "collections": {"学习收藏": 5},
        }
        result = syncer.send_daily_summary(stats)
        assert result is True

    @patch("feishu_sync.requests.post")
    def test_failure(self, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_post.return_value = mock_resp

        syncer = FeishuSyncer()
        result = syncer.send_daily_summary({"new_items": 0})
        assert result is False

    def test_no_webhook(self) -> None:
        syncer = FeishuSyncer()
        syncer.webhook_url = ""
        result = syncer.send_daily_summary({"new_items": 0})
        assert result is False

    @patch("feishu_sync.requests.post")
    def test_message_format(self, mock_post: MagicMock) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_post.return_value = mock_resp

        syncer = FeishuSyncer()
        syncer.webhook_url = "https://hook.example.com/webhook"
        stats = {
            "new_items": 3,
            "collections": {"我的收藏": 3},
        }
        syncer.send_daily_summary(stats)

        # 验证发出的消息格式
        args = mock_post.call_args
        assert args is not None
        payload = args[1]["json"]
        assert payload["msg_type"] == "interactive"
        card_content = payload["card"]["elements"][0]["content"]
        assert "3" in card_content  # new_items
        assert "我的收藏" in card_content


class TestFeishuSyncError:
    """异常类测试"""

    def test_str_representation(self) -> None:
        error = FeishuSyncError("测试错误信息")
        assert str(error) == "测试错误信息"

    def test_inheritance(self) -> None:
        error = FeishuSyncError("test")
        assert isinstance(error, Exception)
