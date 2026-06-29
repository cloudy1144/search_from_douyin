"""
AI 处理器模块
使用 LangChain + DeepSeek 对提取的内容进行深度加工：
- 结构化笔记生成
- 自动分类标签
- 知识体系归类
"""
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from pydantic import BaseModel, Field
from langchain_openai import ChatOpenAI
from langchain_core.output_parsers import PydanticOutputParser
from pydantic import BaseModel, Field

from config import config

logger = logging.getLogger(__name__)

# ---------- 结构化输出模型 ----------

class KeyPoint(BaseModel):
    """内容要点"""
    title: str = Field(description="要点标题")
    detail: str = Field(description="详细论述")


class VideoNote(BaseModel):
    """视频结构化笔记"""
    one_line_summary: str = Field(description="一句话核心观点（30字以内）")
    tags: List[str] = Field(description="标签列表（2-4个）")
    key_points: List[KeyPoint] = Field(description="内容要点列表")
    extended_reading: List[str] = Field(description="延伸阅读主题")
    actionable_insight: str = Field(description="具体可操作的启发建议")


# ---------- 提示词模板 ----------

SYSTEM_PROMPT = """你是一个专业的知识管理助手，负责将短视频/图文内容提炼为结构化的知识笔记。

## 输出要求

基于提供的视频标题、描述、转录文本（或图文 OCR 文本），生成以下结构化内容。同时给出 2-4 个 tags。

## 质量标准

1. 每个要点必须有具体信息，禁止空泛总结
2. 禁止使用「值得注意的是」「深入探讨」「至关重要」等 AI 痕迹词汇
3. 应用启发必须是可操作的、具体的下一步建议
4. 一句话核心观点控制在 30 字以内
5. 延伸思考提供真实相关的主题，不是泛泛而谈

## 输入格式

标题: {title}
作者: {author}
时长: {duration}
内容: {content}

{format_instructions}"""


# ---------- 处理器 ----------

class ContentProcessor:
    """内容深度加工处理器（LangChain + DeepSeek）"""

    def __init__(self) -> None:
        self.llm = ChatOpenAI(
            model=config.deepseek.model,
            openai_api_key=config.deepseek.api_key,
            openai_api_base=config.deepseek.api_base,
            temperature=0.7,
            max_tokens=4096,
            http_client=httpx.Client(transport=httpx.HTTPTransport(proxy=None)),
        )
        self.max_retries = config.deepseek.max_retries
        self.fallback_enabled = config.deepseek.fallback

        # 加载提示词模板
        prompt_path = Path(__file__).parent / "prompts" / "video_note.md"
        if prompt_path.exists():
            self._prompt_template = prompt_path.read_text(encoding="utf-8")

    def _build_prompt(self, title: str, author: str, duration: str, content: str) -> str:
        """构建完整提示词"""
        parser = PydanticOutputParser(pydantic_object=VideoNote)

        return SYSTEM_PROMPT.format(
            title=title or "无标题",
            author=author or "未知",
            duration=duration or "未知",
            content=content[:8000],  # 截断过长的内容
            format_instructions=parser.get_format_instructions(),
        )

    def _format_duration(self, millis: int) -> str:
        """格式化时长（毫秒 → 可读格式）"""
        if not millis:
            return "未知"
        seconds = millis // 1000
        minutes = seconds // 60
        secs = seconds % 60
        if minutes > 0:
            return f"{minutes}分{secs}秒"
        return f"{secs}秒"

    def _build_content(self, aweme_data: Dict[str, Any]) -> str:
        """构建要处理的文本内容"""
        parts = []

        desc = aweme_data.get("desc", "").strip()
        if desc:
            parts.append(f"【标题/文案】{desc}")

        media_type = aweme_data.get("media_type", "")
        if media_type == "video":
            transcript = aweme_data.get("transcript", "").strip()
            if transcript:
                parts.append(f"【语音转录】{transcript}")
            else:
                parts.append("【语音转录】无（可能是纯音乐或转录失败）")
        elif media_type == "image":
            combined = aweme_data.get("combined_text", "").strip()
            if combined and combined != desc:
                parts.append(f"【图文内容】{combined}")
            # 如果没有 combined_text，就用 desc

        return "\n\n".join(parts)

    def process(self, aweme_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        处理单个作品，生成结构化笔记

        Args:
            aweme_data: 包含 title/desc/author/transcript/combined_text 等字段的数据

        Returns:
            添加了 note 字段的 aweme_data（包含 VideoNote 结构化数据）
        """
        aweme_id = aweme_data.get("aweme_id", "")
        result: Dict[str, Any] = {**aweme_data, "note": None, "process_status": "skipped"}

        # 构建内容
        content = self._build_content(aweme_data)
        if not content or content == aweme_data.get("desc", ""):
            # 没有任何可处理的内容
            result["process_status"] = "no_content"
            return result

        title = aweme_data.get("desc", "无标题")[:100]  # 标题可能过长
        author = aweme_data.get("author_name", "未知")
        duration = self._format_duration(aweme_data.get("duration", 0))

        prompt = self._build_prompt(title, author, duration, content)

        for attempt in range(self.max_retries):
            try:
                logger.info("DeepSeek 处理: %s (第 %d/%d 次)", aweme_id, attempt + 1, self.max_retries)
                response = self.llm.invoke(prompt)
                text = response.content if hasattr(response, "content") else str(response)

                # 尝试解析 JSON
                note_data = self._parse_json_response(text)
                if note_data:
                    result["note"] = note_data
                    result["process_status"] = "success"
                    return result

                logger.warning("DeepSeek 响应解析失败，重试...")
                if attempt < self.max_retries - 1:
                    time.sleep(2)

            except Exception as e:
                logger.error("DeepSeek 调用异常: %s (第 %d/%d 次)", e, attempt + 1, self.max_retries)
                if attempt < self.max_retries - 1:
                    time.sleep(3)

        # 所有重试失败
        if self.fallback_enabled:
            logger.warning("DeepSeek 处理失败，降级为仅保留原始内容: %s", aweme_id)
            # 创建一个最小化的 note
            result["note"] = {
                "one_line_summary": aweme_data.get("desc", "无标题")[:30],
                "tags": [],
                "key_points": [],
                "extended_reading": [],
                "actionable_insight": "",
            }
            result["process_status"] = "fallback"
        else:
            result["process_status"] = "failed"

        return result

    @staticmethod
    def _parse_json_response(text: str) -> Optional[Dict[str, Any]]:
        """从 LLM 响应中提取 JSON"""
        # 尝试直接解析
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # 尝试提取 ```json ... ``` 代码块
        import re
        json_match = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', text, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group(1))
            except json.JSONDecodeError:
                pass

        # 尝试查找 JSON 对象 { ... }
        json_match = re.search(r'\{.*\}', text, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group(0))
            except json.JSONDecodeError:
                pass

        return None

    @staticmethod
    def generate_document(aweme_data: Dict[str, Any]) -> str:
        """
        将结构化数据生成为飞书文档 Markdown

        Returns:
            完整的 Markdown 格式文档内容
        """
        note = aweme_data.get("note") or {}
        title = aweme_data.get("desc", "无标题")
        author = aweme_data.get("author_name", "未知")
        share_url = aweme_data.get("share_url", "#")
        create_time = aweme_data.get("create_time", 0)
        media_type = aweme_data.get("media_type", "video")
        duration = aweme_data.get("duration", 0)
        tags = note.get("tags", [])

        # 格式化时间
        time_str = ""
        if create_time:
            import datetime
            time_str = datetime.datetime.fromtimestamp(create_time).strftime("%Y-%m-%d %H:%M")

        # 格式化时长
        dur_str = ""
        if duration:
            secs = duration // 1000
            minutes = secs // 60
            s = secs % 60
            dur_str = f"{minutes}分{s}秒" if minutes > 0 else f"{s}秒"

        # 媒体类型标识
        type_emoji = "🎬" if media_type == "video" else "🖼️"
        type_name = "视频" if media_type == "video" else "图文"

        doc = []
        doc.append(f"# [{type_emoji} {type_name}] {note.get('one_line_summary', title[:30])} — {author}\n")

        # 元信息
        meta_parts = [f"**来源**：[{title}]({share_url})"]
        meta_parts.append(f"**作者**：@{author}")
        meta_parts.append(f"**类型**：{type_name}")
        if time_str:
            meta_parts.append(f"**发布时间**：{time_str}")
        if dur_str:
            meta_parts.append(f"**时长**：{dur_str}")
        if tags:
            meta_parts.append(f"**标签**：{' '.join('#' + t for t in tags)}")
        doc.append(" | ".join(meta_parts))
        doc.append("\n---\n")

        # 核心观点
        if note.get("one_line_summary"):
            doc.append(f"## 🎯 核心观点\n\n{note['one_line_summary']}\n")

        # 结构化笔记
        key_points = note.get("key_points", [])
        if key_points:
            doc.append("## 📋 内容结构化笔记\n")
            for i, kp in enumerate(key_points, 1):
                title_text = kp.get("title", "")
                detail_text = kp.get("detail", "")
                doc.append(f"### {i}. {title_text}\n")
                doc.append(f"{detail_text}\n")

        # 延伸思考
        extended = note.get("extended_reading", [])
        if extended:
            doc.append("## 🔗 延伸思考\n")
            for item in extended:
                doc.append(f"- {item}")
            doc.append("")

        # 应用启发
        insight = note.get("actionable_insight", "")
        if insight:
            doc.append(f"## 💡 应用启发\n\n{insight}\n")

        # 完整转录原文（视频和图文都保留原始内容供参考）
        raw_content = ""
        if media_type == "video":
            transcript = aweme_data.get("transcript", "").strip()
            if transcript:
                raw_content = transcript
        elif media_type == "image":
            combined = aweme_data.get("combined_text", "").strip()
            if combined:
                raw_content = combined

        if raw_content:
            doc.append("---\n")
            doc.append("## 📝 完整原始内容\n")
            doc.append("> 以下为视频/图文的完整转录原文，供深度阅读和搜索定位使用。\n")
            # 合并为最大5个段落块，防止飞书 API block 数量超限（限制50个/请求）
            lines = [l.strip() for l in raw_content.strip().split('\n') if l.strip()]
            total_lines = len(lines)
            # 目标块数不超过5，每块行数 = 总行数 / 5 向上取整
            chunk_count = min(5, max(1, total_lines))
            chunk_size = (total_lines + chunk_count - 1) // chunk_count
            for i in range(0, total_lines, chunk_size):
                chunk = lines[i:i + chunk_size]
                doc.append(f"\n{''.join(chunk)}\n")

        # 脚注
        doc.append("\n---\n")
        doc.append(f"> 📌 自动生成于 {time.strftime('%Y-%m-%d %H:%M')} | 由 DeepSeek 驱动\n")

        return "\n".join(doc)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    # 测试处理器（需要有效的 DeepSeek API Key）
    processor = ContentProcessor()

    test_data = {
        "aweme_id": "test123",
        "desc": "Python 异步编程入门指南",
        "author_name": "技术达人",
        "duration": 300000,
        "media_type": "video",
        "transcript": "今天我们来聊聊 Python 的异步编程。asyncio 是 Python 的异步框架，可以让我们用协程来写并发代码。关键概念包括事件循环、协程、Future 和 Task。",
    }

    print("测试处理器...")
    result = processor.process(test_data)
    print(f"处理状态: {result.get('process_status')}")
    if result.get("note"):
        doc = processor.generate_document(result)
        print("\n=== 生成的文档 ===\n")
        print(doc)
