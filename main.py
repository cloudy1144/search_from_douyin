"""
主入口 - 抖音收藏夹 → 飞书知识库同步系统

用法:
    # 交互模式：列出收藏夹，选择要同步的（完整流程：转录→AI处理→飞书）
    python main.py

    # 指定收藏夹名称同步（完整流程）
    python main.py --collection "我的AI收藏"

    # 【技能离线批处理模式】仅转录保存，跳过 AI 处理和飞书同步
    # 转录文件保存为 temp_audio/{id}_transcript.md（含 YAML 元信息）
    python main.py --save-transcripts --collection "面试"

    # 【技能离线批处理模式】读取技能处理后的文件，同步到飞书
    # 读取 temp_audio/*_formatted.md，上传到飞书
    python main.py --sync-from-files --collection "面试"

    # 列出所有收藏夹（不执行同步）
    python main.py --list

    # 启动定时调度（守护进程模式）
    python main.py --schedule
"""
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from tqdm import tqdm

from config import config, validate_config
from fetcher import (
    DouyinFetcher,
    filter_new_items,
    load_processed_records,
    mark_processed,
    save_processed_records,
)
from ocr_extractor import OCRVideoExtractor
from image_extractor import ImageExtractor
from deep_research_processor import DeepResearchProcessor
from feishu_sync import FeishuSyncer

logger = logging.getLogger(__name__)


def setup_logging(level: str = "INFO") -> None:
    """配置日志"""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def check_prerequisites() -> bool:
    """检查前置条件"""
    issues = validate_config(config)
    if issues:
        logger.error("配置不完整，无法运行:")
        for issue in issues:
            logger.error("  - %s", issue)
        logger.error("请创建 .env 文件（参考 .env.example）")
        return False
    return True


def list_collections(fetcher: DouyinFetcher) -> List[Dict[str, Any]]:
    """列出所有收藏夹"""
    collections = fetcher.list_collections()
    if not collections:
        print("未找到任何收藏夹，请检查 Cookie 是否有效")
        return []

    print(f"\n收藏夹列表 ({len(collections)} 个):\n")
    for i, c in enumerate(collections, 1):
        cname = c.get("collects_name", "未命名")
        ccount = c.get("total_number", 0)
        cid = c.get("collects_id", "")
        print(f"  [{i}] {cname} ({ccount} 个作品) - ID: {cid}")

    return collections


def select_collections(collections: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """交互式选择收藏夹"""
    if not collections:
        return []

    print("\n请输入要同步的收藏夹编号（多个用逗号分隔，输入 a 全选）:")
    choice = input("> ").strip()

    if choice.lower() == "a":
        return collections

    try:
        indices = [int(x.strip()) - 1 for x in choice.split(",")]
        return [collections[i] for i in indices if 0 <= i < len(collections)]
    except (ValueError, IndexError):
        print("输入无效，已取消")
        return []


# ---------- 技能离线批处理工具函数 ----------

TRANSCRIPT_DIR: Path = config.temp_audio_dir


def save_transcript_for_skill(
    aweme_data: Dict[str, Any],
    collection_name: str,
    output_dir: Path,
) -> Path:
    """
    将转录文本保存为带 YAML 元信息的 Markdown 文件，供 deep-research / baoyu-format-markdown 技能处理。

    文件格式：
        ---
        aweme_id: "xxx"
        desc: "视频标题"
        author_name: "作者"
        collection_name: "收藏夹名"
        share_url: "https://..."
        media_type: "video"
        duration: 120000
        create_time: 1234567890
        ---

        转录文本内容...
    """
    aweme_id = str(aweme_data.get("aweme_id", ""))

    frontmatter: Dict[str, Any] = {
        "aweme_id": aweme_id,
        "desc": aweme_data.get("desc", ""),
        "author_name": aweme_data.get("author_name", ""),
        "collection_name": collection_name,
        "share_url": aweme_data.get("share_url", ""),
        "media_type": aweme_data.get("media_type", "video"),
        "duration": aweme_data.get("duration", 0),
        "create_time": aweme_data.get("create_time", 0),
    }

    # 获取转录文本
    transcript = ""
    if aweme_data.get("media_type") == "video":
        transcript = aweme_data.get("transcript", "").strip()
    else:
        transcript = aweme_data.get("combined_text", "").strip()

    # 写入 Markdown 文件（YAML frontmatter + 正文）
    file_path = output_dir / f"{aweme_id}_transcript.md"
    with open(file_path, "w", encoding="utf-8") as f:
        f.write("---\n")
        yaml.dump(frontmatter, f, allow_unicode=True, default_flow_style=False, sort_keys=False)
        f.write("---\n\n")
        f.write(transcript)

    logger.info("转录已保存: %s", file_path.name)
    return file_path


def load_skill_processed(input_dir: Path) -> List[Dict[str, Any]]:
    """
    读取技能处理后的 *_formatted.md 文件，解析 YAML frontmatter 和正文。

    Returns:
        [{"meta": {...}, "content": "Markdown 正文", "file_path": Path}, ...]
    """
    results: List[Dict[str, Any]] = []
    for file_path in sorted(input_dir.glob("*_formatted.md")):
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                raw = f.read()

            meta: Dict[str, Any] = {}
            body = raw
            if raw.startswith("---"):
                parts = raw.split("---", 2)
                if len(parts) >= 3:
                    parsed = yaml.safe_load(parts[1])
                    if isinstance(parsed, dict):
                        meta = parsed
                    body = parts[2].strip()

            results.append({
                "meta": meta,
                "content": body,
                "file_path": file_path,
            })
            logger.info("已加载技能处理结果: %s", file_path.name)
        except Exception as e:
            logger.warning("加载文件失败: %s, %s", file_path.name, e)

    return results


def run_save_transcripts(collection_name: Optional[str] = None) -> Dict[str, Any]:
    """
    【技能离线批处理 - 阶段1】仅提取转录内容，保存为 Markdown 文件，不执行 AI 处理和飞书同步。

    输出文件：temp_audio/{aweme_id}_transcript.md
    """
    stats: Dict[str, Any] = {"transcripts_saved": 0, "failed": 0, "skipped": 0}

    fetcher = DouyinFetcher()
    video_extractor = OCRVideoExtractor()
    image_extractor = ImageExtractor()

    records = load_processed_records()
    logger.info("已处理记录: %d 条", len(records))

    # 获取收藏夹
    collections = fetcher.list_collections()
    if not collections:
        logger.error("未找到任何收藏夹")
        return stats

    # 选择目标
    if collection_name:
        target = [c for c in collections if c.get("collects_name", "") == collection_name]
        if not target:
            logger.error("未找到收藏夹: %s", collection_name)
            return stats
    else:
        print("\n请选择要保存转录的收藏夹（输入 a 全选）:")
        list_collections(fetcher)
        target = select_collections(collections)
        if not target:
            return stats

    TRANSCRIPT_DIR.mkdir(parents=True, exist_ok=True)

    for coll in target:
        coll_name = coll.get("collects_name", "未命名")
        coll_id = str(coll.get("collects_id", ""))
        logger.info("开始提取收藏夹: %s", coll_name)

        items = fetcher.get_collection_items(coll_id)
        if not items:
            logger.info("收藏夹 %s 无内容", coll_name)
            continue

        new_items = filter_new_items(items, records)
        logger.info("收藏夹 %s: 总计 %d, 新增 %d", coll_name, len(items), len(new_items))

        if not new_items:
            logger.info("收藏夹 %s 无新内容", coll_name)
            continue

        pbar = tqdm(new_items, desc=f"提取 {coll_name}", unit="篇")
        for raw_aweme in pbar:
            aweme_id = str(raw_aweme.get("aweme_id", ""))
            pbar.set_postfix_str(f"ID: {aweme_id[:8]}...")

            try:
                parsed = DouyinFetcher.parse_aweme(raw_aweme)
                media_type = parsed.get("media_type", "video")

                if media_type == "video":
                    extracted = video_extractor.process_video(parsed)
                else:
                    extracted = image_extractor.process_images(parsed)

                # 保存转录文件
                save_transcript_for_skill(extracted, coll_name, TRANSCRIPT_DIR)

                # 标记已处理（避免下次重复提取）
                records = mark_processed(aweme_id, records, doc_id="pending_skill")
                save_processed_records(records)
                stats["transcripts_saved"] += 1

            except KeyboardInterrupt:
                logger.info("用户中断，保存进度...")
                save_processed_records(records)
                pbar.close()
                return stats
            except Exception as e:
                logger.error("提取异常: %s, %s", aweme_id, e, exc_info=True)
                stats["failed"] += 1
                records = mark_processed(aweme_id, records, doc_id="extract_error")
                save_processed_records(records)

            time.sleep(config.douyin.request_interval)

        pbar.close()

    logger.info("转录保存完成: 成功 %d, 失败 %d", stats["transcripts_saved"], stats["failed"])
    return stats


def run_sync_from_files(collection_name: Optional[str] = None) -> Dict[str, Any]:
    """
    【技能离线批处理 - 阶段2】读取技能处理后的 *_formatted.md 文件，同步到飞书知识库。

    使用 deep-research → baoyu-format-markdown 技能处理完后，运行此命令上传。
    """
    stats: Dict[str, Any] = {"synced": 0, "failed": 0, "skipped": 0}

    processed_files = load_skill_processed(TRANSCRIPT_DIR)
    if not processed_files:
        logger.warning("未找到任何 *_formatted.md 文件，请先用技能处理转录文件")
        logger.warning("预期文件路径: %s/*_formatted.md", TRANSCRIPT_DIR)
        return stats

    logger.info("找到 %d 个技能处理结果", len(processed_files))

    syncer = FeishuSyncer()
    records = load_processed_records()

    pbar = tqdm(processed_files, desc="同步到飞书", unit="篇")
    for item in pbar:
        meta = item["meta"]
        content = item["content"]
        aweme_id = str(meta.get("aweme_id", ""))
        item_collection = str(meta.get("collection_name", ""))

        # 按收藏夹过滤
        if collection_name and item_collection != collection_name:
            stats["skipped"] += 1
            continue

        pbar.set_postfix_str(f"ID: {aweme_id[:8]}...")

        try:
            if not content:
                logger.warning("内容为空: %s", aweme_id)
                stats["failed"] += 1
                continue

            # 构建飞书文档使用的 aweme_data
            aweme_data: Dict[str, Any] = {
                "aweme_id": aweme_id,
                "desc": meta.get("desc", ""),
                "author_name": meta.get("author_name", ""),
                "share_url": meta.get("share_url", ""),
                "media_type": meta.get("media_type", "video"),
                "duration": meta.get("duration", 0),
                "create_time": meta.get("create_time", 0),
                "research_report": {
                    "phase3_report": content,
                    "phase1_rq": {},
                },
            }

            # 上传到飞书
            doc_token = syncer.sync_item(aweme_data, item_collection, content)
            if not doc_token:
                logger.warning("飞书同步失败: %s", aweme_id)
                stats["failed"] += 1
                continue

            # 标记已处理
            records = mark_processed(aweme_id, records, doc_id=doc_token)
            save_processed_records(records)
            stats["synced"] += 1

        except Exception as e:
            logger.error("同步异常: %s, %s", aweme_id, e, exc_info=True)
            stats["failed"] += 1

    pbar.close()

    if stats["synced"] > 0:
        syncer.send_daily_summary(stats)

    logger.info("飞书同步完成: 成功 %d, 失败 %d, 跳过 %d",
                stats["synced"], stats["failed"], stats["skipped"])
    return stats


def run_sync(
    interactive: bool = True,
    collection_name: Optional[str] = None,
) -> Dict[str, Any]:
    """
    执行完整同步流程（默认模式：转录 → DeepSeek AI → 飞书）

    Args:
        interactive: 是否交互模式（选择收藏夹）
        collection_name: 指定收藏夹名称（非交互模式）

    Returns:
        同步统计信息
    """
    # 统计
    stats: Dict[str, Any] = {
        "new_items": 0,
        "synced": 0,
        "failed": 0,
        "skipped": 0,
        "collections": {},
    }

    # 初始化各模块
    fetcher = DouyinFetcher()
    video_extractor = OCRVideoExtractor()
    image_extractor = ImageExtractor()
    processor = DeepResearchProcessor()
    syncer = FeishuSyncer()

    # 加载已处理记录
    records = load_processed_records()
    logger.info("已处理记录: %d 条", len(records))

    # 列出收藏夹
    collections = fetcher.list_collections()
    if not collections:
        logger.error("未找到任何收藏夹")
        return stats

    # 选择目标收藏夹
    if collection_name:
        # 按名称匹配
        target = [c for c in collections if c.get("collects_name", "") == collection_name]
        if not target:
            logger.error("未找到收藏夹: %s", collection_name)
            return stats
    elif interactive:
        list_collections(fetcher)
        target = select_collections(collections)
        if not target:
            logger.info("未选择收藏夹，退出")
            return stats
    else:
        # 非交互模式：同步所有收藏夹
        target = collections

    # 遍历每个收藏夹
    for coll in target:
        coll_name = coll.get("collects_name", "未命名")
        coll_id = str(coll.get("collects_id", ""))
        logger.info("开始同步收藏夹: %s (%s)", coll_name, coll_id)

        # 获取收藏夹内容
        items = fetcher.get_collection_items(coll_id)
        if not items:
            logger.info("收藏夹 %s 无内容", coll_name)
            continue

        # 增量过滤
        new_items = filter_new_items(items, records)
        logger.info("收藏夹 %s: 总计 %d, 新增 %d", coll_name, len(items), len(new_items))

        if not new_items:
            logger.info("收藏夹 %s 无新内容", coll_name)
            continue

        stats["new_items"] += len(new_items)
        coll_count = 0

        # 逐条处理
        pbar = tqdm(new_items, desc=f"同步 {coll_name}", unit="篇")
        for raw_aweme in pbar:
            aweme_id = str(raw_aweme.get("aweme_id", ""))
            pbar.set_postfix_str(f"ID: {aweme_id[:8]}...")

            try:
                # Step 1: 解析基本信息
                parsed = DouyinFetcher.parse_aweme(raw_aweme)
                media_type = parsed.get("media_type", "video")

                # Step 2: 内容提取
                if media_type == "video":
                    extracted = video_extractor.process_video(parsed)
                else:
                    extracted = image_extractor.process_images(parsed)

                # Step 3: AI 深度加工
                processed = processor.process(extracted)
                if processed.get("process_status") not in ("success", "fallback"):
                    logger.warning("AI 处理失败: %s, 跳过", aweme_id)
                    stats["failed"] += 1
                    continue

                # Step 4: 生成文档
                document = processor.generate_document(processed)

                # Step 5: 同步到飞书
                doc_token = syncer.sync_item(processed, coll_name, document)
                if not doc_token:
                    logger.warning("飞书同步失败: %s", aweme_id)
                    stats["failed"] += 1
                    # 即使飞书失败也标记已处理，避免反复重试
                    records = mark_processed(aweme_id, records, doc_id="sync_failed")
                    save_processed_records(records)
                    continue

                # Step 6: 标记已处理
                records = mark_processed(aweme_id, records, doc_id=doc_token)
                save_processed_records(records)

                # 更新统计
                stats["synced"] += 1
                coll_count += 1

            except KeyboardInterrupt:
                logger.info("用户中断，保存进度...")
                save_processed_records(records)
                pbar.close()
                return stats
            except Exception as e:
                logger.error("处理异常: %s, %s", aweme_id, e, exc_info=True)
                stats["failed"] += 1
                # 标记已处理（避免反复失败）
                records = mark_processed(aweme_id, records, doc_id="error")
                save_processed_records(records)

            # 限流
            time.sleep(config.douyin.request_interval)

        pbar.close()
        stats["collections"][coll_name] = coll_count
        logger.info("收藏夹 %s 同步完成: %d 篇", coll_name, coll_count)

    # 发送每日摘要
    if stats["synced"] > 0:
        syncer.send_daily_summary(stats)

    return stats


def main() -> None:
    """主函数"""
    import argparse

    parser = argparse.ArgumentParser(description="抖音收藏夹 → 飞书知识库 同步系统")
    parser.add_argument("--collection", "-c", type=str, help="指定收藏夹名称")
    parser.add_argument("--list", "-l", action="store_true", help="列出所有收藏夹")
    parser.add_argument("--schedule", "-s", action="store_true", help="启动定时调度")
    parser.add_argument("--debug", action="store_true", help="调试模式")
    parser.add_argument(
        "--save-transcripts",
        action="store_true",
        help="技能离线批处理模式-阶段1：仅提取转录保存为 Markdown，等待技能处理",
    )
    parser.add_argument(
        "--sync-from-files",
        action="store_true",
        help="技能离线批处理模式-阶段2：读取技能处理后的 *_formatted.md 文件，同步到飞书",
    )
    args = parser.parse_args()

    # 互斥检查
    if args.save_transcripts and args.sync_from_files:
        print("错误: --save-transcripts 和 --sync-from-files 不能同时使用")
        print("  阶段1: python main.py --save-transcripts --collection \"面试\"")
        print("  然后用技能处理 temp_audio/*_transcript.md")
        print("  阶段2: python main.py --sync-from-files --collection \"面试\"")
        return

    setup_logging("DEBUG" if args.debug else "INFO")

    if not check_prerequisites():
        return

    # 仅列出收藏夹
    if args.list:
        fetcher = DouyinFetcher()
        list_collections(fetcher)
        return

    # 定时调度模式
    if args.schedule:
        from scheduler import start_scheduler, stop_scheduler

        sched = start_scheduler()
        print(f"调度器已启动，每日 {config.scheduler.schedule_time} 执行同步")
        print("按 Ctrl+C 停止...")
        try:
            while True:
                time.sleep(60)
        except KeyboardInterrupt:
            print("\n停止中...")
            stop_scheduler(sched)
        return

    # ---- 技能离线批处理模式 ----

    if args.save_transcripts:
        print("=" * 60)
        print("  技能离线批处理 - 阶段1：转录保存")
        print("=" * 60)
        print(f"  输出目录: {TRANSCRIPT_DIR}")
        print()

        start_time = time.time()
        stats = run_save_transcripts(collection_name=args.collection)
        elapsed = time.time() - start_time

        print("\n" + "=" * 60)
        print("  转录保存完成")
        print("=" * 60)
        print(f"  保存成功: {stats.get('transcripts_saved', 0)} 篇")
        print(f"  失败:     {stats.get('failed', 0)} 篇")
        print(f"  耗时:     {elapsed:.0f} 秒")
        print(f"\n  下一步：在 Trae IDE 中使用技能处理转录文件")
        print(f"    1. 打开 {TRANSCRIPT_DIR}/*_transcript.md")
        print(f"    2. 使用 deep-research 技能生成研究报告")
        print(f"    3. 使用 baoyu-format-markdown 技能格式化排版")
        print(f"    4. 保存为 *_formatted.md")
        print(f"    5. 运行: python main.py --sync-from-files --collection \"{args.collection or '你的收藏夹'}\"")
        return

    if args.sync_from_files:
        print("=" * 60)
        print("  技能离线批处理 - 阶段2：同步到飞书")
        print("=" * 60)
        print(f"  读取目录: {TRANSCRIPT_DIR}/*_formatted.md")
        print()

        start_time = time.time()
        stats = run_sync_from_files(collection_name=args.collection)
        elapsed = time.time() - start_time

        print("\n" + "=" * 60)
        print("  飞书同步完成")
        print("=" * 60)
        print(f"  成功同步: {stats.get('synced', 0)} 篇")
        print(f"  失败:     {stats.get('failed', 0)} 篇")
        print(f"  跳过:     {stats.get('skipped', 0)} 篇")
        print(f"  耗时:     {elapsed:.0f} 秒")
        if stats.get("synced", 0) > 0:
            print(f"  目标文件夹: https://zcn3f5vdfk1f.feishu.cn/drive/folder/{config.feishu.folder_token}")
        return

    # ---- 默认模式：完整流程 ----

    print("=" * 60)
    print("  抖音收藏夹 → 飞书知识库 同步系统")
    print("=" * 60)

    start_time = time.time()
    stats = run_sync(
        interactive=(args.collection is None),
        collection_name=args.collection,
    )
    elapsed = time.time() - start_time

    print("\n" + "=" * 60)
    print("  同步完成")
    print("=" * 60)
    print(f"  新增内容: {stats.get('new_items', 0)} 篇")
    print(f"  成功同步: {stats.get('synced', 0)} 篇")
    print(f"  失败:     {stats.get('failed', 0)} 篇")
    print(f"  跳过:     {stats.get('skipped', 0)} 篇")
    print(f"  耗时:     {elapsed:.0f} 秒")
    print(f"  目标文件夹: https://zcn3f5vdfk1f.feishu.cn/drive/folder/{config.feishu.folder_token}")


if __name__ == "__main__":
    main()
