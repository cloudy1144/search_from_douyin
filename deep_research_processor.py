"""
深度研究处理器模块
基于 deep-research Skill 的 13 Agent 方法论，使用 DeepSeek 多步流水线：
    1. 研究问题提取 (RQ Agent)
    2. 论据与发现提取 (Evidence Agent)
    3. 综合与报告生成 (Synthesis + Report Compiler)
    4. 生成飞书 Markdown 文档

取代原有的 ContentProcessor（单次 JSON 结构化笔记模式）
"""
import json
import logging
import time
from typing import Any, Dict, List, Optional

import httpx
from langchain_openai import ChatOpenAI

from config import config

logger = logging.getLogger(__name__)

# ---------- 各阶段 System Prompt ----------

PHASE1_RQ_PROMPT = """你是一位资深研究问题制定专家（Research Question Agent），擅长从各种内容中提炼出核心研究问题。

给定一段视频转录文本，请完成以下任务：
1. 识别这段内容试图回答的核心问题（1个主问题 + 2-3个子问题）
2. 概括内容的背景和上下文
3. 判断内容的视角/立场

输出纯 JSON（不要用 Markdown 代码块包裹）：
{
  "primary_question": "核心研究问题",
  "sub_questions": ["子问题1", "子问题2", "子问题3"],
  "context": "内容背景与上下文概述（100字以内）",
  "perspective": "内容采用的视角或立场（50字以内）"
}"""

PHASE2_EVIDENCE_PROMPT = """你是一位严谨的论据提取专家（Evidence Agent），擅长从文本中提取关键主张和支撑论据。

给定一段视频转录文本和研究问题，请：
1. 提取所有关键主张（claim）
2. 为每个主张找出支撑论据或例子
3. 评估每个主张的论证强度（强/中/弱）

输出纯 JSON（不要用 Markdown 代码块包裹）：
{
  "findings": [
    {
      "claim": "主张内容",
      "evidence": "支撑论据或具体例子",
      "strength": "强/中/弱",
      "category": "所属主题类别"
    }
  ],
  "total_claims": 3,
  "dominant_theme": "最主要讨论的主题"
}"""

PHASE3_REPORT_PROMPT = """你是一位资深研究报告撰写人（Report Compiler Agent），负责将分散的研究发现综合成一份严谨、可读的研究报告。

给定以下信息，撰写一份结构化研究报告：

- 研究问题
- 背景上下文
- 所有关键发现和论据
- 原始转录文本

## 报告结构（严格按此顺序，不要额外添加章节）

### 执行摘要（120-180字）
概括研究问题的答案和最重要的发现。

### 核心发现
按主题组织，每个发现直接用小标题 + 段落呈现。格式：
**主题标题**：核心主张 + 支撑论据（论证强度）

### 实践启示（60-100字）
对读者有什么可操作的启发。

## 质量要求
1. 报告总长度控制在 800-1500 字
2. 使用学术但不晦涩的语言
3. 每个主张必须有论据支撑
4. 明确指出论证的局限性
5. 禁止 AI 痕迹词汇（"值得注意的是""深入探讨""至关重要"等）
6. 总共不要超过 3 个 H2 标题（执行摘要、核心发现、实践启示）
7. 不要添加"参考文献""研究背景与方法""讨论"等独立章节

输出格式：直接输出 Markdown，不需要 JSON 包裹。"""


# ---------- 深度研究处理器 ----------

class DeepResearchProcessor:
    """深度研究处理器 - 多步 DeepSeek 流水线"""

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

    # ---------- 工具方法 ----------

    @staticmethod
    def _format_duration(millis: int) -> str:
        """格式化时长（毫秒 → 可读格式）"""
        if not millis:
            return "未知"
        seconds = millis // 1000
        minutes = seconds // 60
        secs = seconds % 60
        if minutes > 0:
            return f"{minutes}分{secs}秒"
        return f"{secs}秒"

    @staticmethod
    def _build_input_text(aweme_data: Dict[str, Any]) -> str:
        """构建处理用的输入文本"""
        parts = []
        desc = aweme_data.get("desc", "").strip()
        if desc:
            parts.append(f"标题/文案：{desc}")

        author = aweme_data.get("author_name", "").strip()
        if author:
            parts.append(f"作者：{author}")

        media_type = aweme_data.get("media_type", "")
        if media_type == "video":
            transcript = aweme_data.get("transcript", "").strip()
            if transcript:
                parts.append(f"转录内容：\n{transcript}")
        elif media_type == "image":
            combined = aweme_data.get("combined_text", "").strip()
            if combined:
                parts.append(f"图文内容：\n{combined}")

        return "\n\n".join(parts)

    @staticmethod
    def _parse_phase_json(text: str) -> Optional[Dict[str, Any]]:
        """从 LLM 响应中提取 JSON"""
        # 直接解析
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # 提取代码块
        import re
        m = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(1))
            except json.JSONDecodeError:
                pass

        # 查找 JSON 对象
        m = re.search(r'\{.*\}', text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass

        return None

    def _call_deepseek(self, system_prompt: str, user_content: str,
                       expect_json: bool = True) -> Optional[Dict[str, Any]]:
        """调用 DeepSeek，带重试"""
        from langchain_core.messages import SystemMessage, HumanMessage

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_content),
        ]

        for attempt in range(self.max_retries):
            try:
                response = self.llm.invoke(messages)
                text = response.content if hasattr(response, "content") else str(response)

                if expect_json:
                    result = self._parse_phase_json(text)
                    if result:
                        return result
                    logger.warning("JSON 解析失败，重试 (%d/%d)", attempt + 1, self.max_retries)
                    if attempt < self.max_retries - 1:
                        time.sleep(2)
                else:
                    return {"report_markdown": text}

            except Exception as e:
                logger.error("DeepSeek 调用异常: %s (%d/%d)", e, attempt + 1, self.max_retries)
                if attempt < self.max_retries - 1:
                    time.sleep(3)

        return None

    # ---------- 研究流水线 ----------

    def phase1_extract_rq(self, input_text: str) -> Dict[str, Any]:
        """阶段1：提取研究问题"""
        logger.info("Phase 1/3: 提取研究问题...")
        result = self._call_deepseek(PHASE1_RQ_PROMPT, input_text)
        if result:
            return result
        return {"primary_question": "无", "sub_questions": [], "context": "", "perspective": ""}

    def phase2_extract_evidence(self, input_text: str, rq_result: Dict[str, Any]) -> Dict[str, Any]:
        """阶段2：提取论据与发现"""
        logger.info("Phase 2/3: 提取论据与发现...")
        prompt = f"""研究问题：{rq_result.get('primary_question', '')}

子问题：
{chr(10).join('- ' + q for q in rq_result.get('sub_questions', []))}

内容文本：
{input_text}"""
        result = self._call_deepseek(PHASE2_EVIDENCE_PROMPT, prompt)
        if result:
            return result
        return {"findings": [], "total_claims": 0, "dominant_theme": ""}

    def phase3_compile_report(self, input_text: str, rq_result: Dict[str, Any],
                                evidence_result: Dict[str, Any],
                                aweme_data: Dict[str, Any]) -> str:
        """阶段3：综合生成研究报告"""
        logger.info("Phase 3/3: 生成研究报告...")
        prompt = f"""## 研究问题
{json.dumps(rq_result, ensure_ascii=False, indent=2)}

## 关键发现
{json.dumps(evidence_result, ensure_ascii=False, indent=2)}

## 原始内容
{input_text[:6000]}

## 来源信息
标题：{aweme_data.get('desc', '无')}
作者：{aweme_data.get('author_name', '未知')}
时长：{self._format_duration(aweme_data.get('duration', 0))}
类型：{'视频' if aweme_data.get('media_type') == 'video' else '图文'}"""

        result = self._call_deepseek(PHASE3_REPORT_PROMPT, prompt, expect_json=False)
        if result:
            return result.get("report_markdown", "")
        return ""

    # ---------- 主入口 ----------

    def process(self, aweme_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        执行完整深度研究流水线

        Args:
            aweme_data: 包含 transcript/desc/author 等字段的数据

        Returns:
            添加了 research_report 字段的 aweme_data
        """
        aweme_id = aweme_data.get("aweme_id", "")
        result: Dict[str, Any] = {**aweme_data, "research_report": None, "process_status": "skipped"}

        input_text = self._build_input_text(aweme_data)
        if not input_text or input_text == aweme_data.get("desc", ""):
            result["process_status"] = "no_content"
            return result

        try:
            # Phase 1: 提取研究问题
            rq = self.phase1_extract_rq(input_text)

            # Phase 2: 提取论据
            evidence = self.phase2_extract_evidence(input_text, rq)

            # Phase 3: 生成报告
            report = self.phase3_compile_report(input_text, rq, evidence, aweme_data)

            if report:
                result["research_report"] = {
                    "phase1_rq": rq,
                    "phase2_evidence": evidence,
                    "phase3_report": report,
                }
                result["process_status"] = "success"
                logger.info("深度研究报告生成成功: %s", aweme_id)
            else:
                result["process_status"] = "failed"
                logger.warning("报告生成失败: %s", aweme_id)

        except Exception as e:
            logger.error("研究流水线异常: %s, %s", aweme_id, e, exc_info=True)
            if self.fallback_enabled:
                # 降级：保留原始内容
                result["research_report"] = {
                    "phase3_report": f"# 研究报告生成失败\n\n> 详细内容请查看下方完整原始转录。\n\n错误信息：{e}",
                }
                result["process_status"] = "fallback"
            else:
                result["process_status"] = "failed"

        return result

    # ---------- 文档生成 ----------

    @staticmethod
    def generate_document(aweme_data: Dict[str, Any]) -> str:
        """
        将深度研究报告生成为飞书文档 Markdown

        结构：
        1. 元信息标题行
        2. 深度研究报告正文（DeepSeek 生成）
        3. 完整原始转录（附录）
        """
        research = aweme_data.get("research_report") or {}
        report_text = research.get("phase3_report", "")
        rq = research.get("phase1_rq", {}) or {}

        title = aweme_data.get("desc", "无标题")
        author = aweme_data.get("author_name", "未知")
        share_url = aweme_data.get("share_url", "#")
        create_time = aweme_data.get("create_time", 0)
        media_type = aweme_data.get("media_type", "video")
        duration = aweme_data.get("duration", 0)

        # 格式化
        time_str = ""
        if create_time:
            import datetime
            time_str = datetime.datetime.fromtimestamp(create_time).strftime("%Y-%m-%d %H:%M")

        dur_str = ""
        if duration:
            secs = duration // 1000
            minutes = secs // 60
            s = secs % 60
            dur_str = f"{minutes}分{s}秒" if minutes > 0 else f"{s}秒"

        type_emoji = "🎬" if media_type == "video" else "🖼️"
        type_name = "视频" if media_type == "video" else "图文"

        # 从报告第一个 H1 提取标题，或使用研究问题
        report_title = f"{title} — @{author}"
        primary_q = rq.get("primary_question", "")
        if primary_q and primary_q != "无":
            report_title = primary_q

        doc = []
        doc.append(f"# [{type_emoji} {type_name}] {report_title}\n")

        # 元信息
        meta_parts = [f"**来源**：[{title}]({share_url})"]
        meta_parts.append(f"**作者**：@{author}")
        meta_parts.append(f"**类型**：{type_name}")
        if time_str:
            meta_parts.append(f"**发布时间**：{time_str}")
        if dur_str:
            meta_parts.append(f"**时长**：{dur_str}")
        doc.append(" | ".join(meta_parts))
        doc.append("\n---\n")

        # 深度研究报告正文
        if report_text:
            doc.append(report_text)
        else:
            doc.append("## 研究报告\n\n> 报告生成失败，请查看下方完整原始转录。\n")

        # 完整原始转录（附录）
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
            doc.append("\n---\n")
            doc.append("## 📝 附录：完整原始转录\n")
            doc.append("> 以下为视频/图文的完整转录原文，供深度阅读和搜索定位使用。\n")
            lines = [l.strip() for l in raw_content.strip().split('\n') if l.strip()]
            total_lines = len(lines)
            chunk_count = min(5, max(1, total_lines))
            chunk_size = (total_lines + chunk_count - 1) // chunk_count
            for i in range(0, total_lines, chunk_size):
                chunk = lines[i:i + chunk_size]
                doc.append(f"\n{''.join(chunk)}\n")

        # 脚注
        doc.append("\n---\n")
        doc.append(f"> 📌 深度研究报告 | 生成于 {time.strftime('%Y-%m-%d %H:%M')} | DeepSeek 驱动 | deep-research 方法论\n")

        return "\n".join(doc)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

    processor = DeepResearchProcessor()

    test_data = {
        "aweme_id": "test123",
        "desc": "Python 异步编程入门指南",
        "author_name": "技术达人",
        "duration": 300000,
        "media_type": "video",
        "transcript": "今天我们来聊聊 Python 的异步编程。asyncio 是 Python 的异步框架，可以让我们用协程来写并发代码。关键概念包括事件循环、协程、Future 和 Task。",
    }

    print("测试深度研究处理器...")
    result = processor.process(test_data)
    print(f"处理状态: {result.get('process_status')}")
    if result.get("research_report"):
        doc = processor.generate_document(result)
        print("\n=== 生成的文档 ===\n")
        print(doc)
