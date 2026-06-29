"""
pytest conftest - 在所有测试模块导入前统一设置环境变量
覆盖 .env 文件中的真实值，确保测试环境一致
"""
import os


def pytest_configure() -> None:
    """在 pytest 收集测试之前设置环境变量"""
    os.environ["DOUYIN_COOKIE"] = "test_cookie"
    os.environ["DEEPSEEK_API_KEY"] = "sk-test-key"
    os.environ["FEISHU_APP_ID"] = "cli_test"
    os.environ["FEISHU_APP_SECRET"] = "test_secret"
    os.environ["FEISHU_FOLDER_TOKEN"] = "fld_test123"
    os.environ["FEISHU_WEBHOOK_URL"] = "https://hook.example.com/webhook"
