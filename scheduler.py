"""
每日定时调度模块
使用 APScheduler 实现每日自动同步
"""
import logging
import time
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from config import config
from utils.lock_manager import acquire_sync_lock, release_sync_lock

logger = logging.getLogger(__name__)


def scheduled_sync() -> None:
    """定时同步任务入口"""
    from main import run_sync

    logger.info("=== 定时同步开始 ===")
    try:
        lock = acquire_sync_lock(timeout=5)
        try:
            run_sync(interactive=False)
        finally:
            release_sync_lock(lock)
    except TimeoutError:
        logger.warning("另一个同步任务正在运行，跳过本次定时同步")
    except Exception as e:
        logger.error("定时同步异常: %s", e, exc_info=True)
    logger.info("=== 定时同步结束 ===")


def start_scheduler() -> BackgroundScheduler:
    """启动后台定时调度器"""
    schedule_time = config.scheduler.schedule_time
    try:
        hour, minute = map(int, schedule_time.split(":"))
    except (ValueError, AttributeError):
        hour, minute = 2, 0
        logger.warning("无效的调度时间 '%s'，使用默认值 02:00", schedule_time)

    scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
    trigger = CronTrigger(hour=hour, minute=minute, timezone="Asia/Shanghai")
    scheduler.add_job(scheduled_sync, trigger, id="daily_douyin_sync", name="抖音收藏同步")

    scheduler.start()
    logger.info("定时调度已启动，每日 %02d:%02d 执行同步", hour, minute)

    # 打印下次执行时间
    next_run = scheduler.get_job("daily_douyin_sync").next_run_time
    if next_run:
        logger.info("下次执行时间: %s", next_run.strftime("%Y-%m-%d %H:%M:%S"))

    return scheduler


def stop_scheduler(scheduler: BackgroundScheduler) -> None:
    """停止调度器"""
    if scheduler and scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("定时调度已停止")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if not config.scheduler.enabled:
        print("调度未启用（SCHEDULE_ENABLED=false），测试单次执行...")
        scheduled_sync()
    else:
        print(f"启动调度器，每日 {config.scheduler.schedule_time} 执行...")
        sched = start_scheduler()
        try:
            while True:
                time.sleep(60)
        except KeyboardInterrupt:
            print("\n停止中...")
            stop_scheduler(sched)
