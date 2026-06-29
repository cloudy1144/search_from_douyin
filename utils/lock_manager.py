"""
文件锁管理 - 防止定时任务与手动任务同时运行
"""
import logging
from pathlib import Path
from filelock import FileLock

logger = logging.getLogger(__name__)

# 锁文件路径
LOCK_FILE = Path(__file__).parent.parent / "data" / "sync.lock"


def acquire_sync_lock(timeout: int = 0) -> FileLock:
    """
    获取同步锁

    Args:
        timeout: 等待超时（秒），0 表示不等待，立即返回

    Returns:
        FileLock 实例

    Raises:
        Timeout: 如果 timeout 时间内无法获取锁
    """
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(LOCK_FILE), timeout=timeout)
    try:
        lock.acquire(timeout=timeout if timeout > 0 else 0.1)
        logger.debug("已获取同步锁: %s", LOCK_FILE)
        return lock
    except Exception:
        raise TimeoutError("无法获取同步锁，可能有另一个同步任务正在运行")


def release_sync_lock(lock: FileLock) -> None:
    """释放同步锁"""
    try:
        lock.release()
        logger.debug("已释放同步锁")
    except Exception:
        pass
