"""
视频转录 → 深度技术文档 四 Agent Crew 编排
Agent 流程：信息提取 → 结构组织 → 知识深研 → 复审润色
"""
import os
from pathlib import Path
from typing import List

from crewai import Agent, Crew, Process, Task, LLM
from crewai.project import CrewBase, agent, crew, task, before_kickoff
from crewai.agents.agent_builder.base_agent import BaseAgent
from crewai_tools import SerperDevTool
from dotenv import load_dotenv

from .tools import RESEARCH_TOOLS

# 加载环境变量（override=True 确保 .env 文件值优先于系统环境变量）
load_dotenv(Path(__file__).parent.parent.parent / ".env", override=True)

# 共享 LLM 实例（DeepSeek 是 CrewAI 原生支持的 provider）
shared_llm = LLM(
    model="deepseek/deepseek-chat",
    api_key=os.getenv("DEEPSEEK_API_KEY", ""),
    base_url="https://api.deepseek.com",
    temperature=0.3,
    max_tokens=8000,
)

# 示例文件路径
EXAMPLES_DIR = Path(__file__).parent.parent.parent / "examples"


def _load_few_shot(max_chars: int = 4000) -> str:
    """加载 Few-shot 示例，截断到指定长度以便注入 prompt。"""
    examples = []
    for f in sorted(EXAMPLES_DIR.glob("*.md")):
        content = f.read_text(encoding="utf-8")
        # 取每个示例的前 max_chars 字符作为格式参考
        examples.append(content[:max_chars])
    if not examples:
        return "（暂无参考示例）"
    return "\n\n---\n\n".join(examples)


@CrewBase
class TranscriptToDocCrew:
    """视频转录 → 深度文档生成 Crew"""

    agents: List[BaseAgent]
    tasks: List[Task]

    agents_config = "config/agents.yaml"
    tasks_config = "config/tasks.yaml"

    # ---- Agents ----

    @agent
    def extractor(self) -> Agent:
        return Agent(
            config=self.agents_config["extractor"],  # type: ignore[index]
            llm=shared_llm,
        )

    @agent
    def architect(self) -> Agent:
        return Agent(
            config=self.agents_config["architect"],  # type: ignore[index]
            llm=shared_llm,
        )

    @agent
    def deep_researcher(self) -> Agent:
        return Agent(
            config=self.agents_config["deep_researcher"],  # type: ignore[index]
            llm=shared_llm,
            tools=[SerperDevTool()] + RESEARCH_TOOLS,  # Serper + 科研搜索工具
        )

    @agent
    def reviewer(self) -> Agent:
        return Agent(
            config=self.agents_config["reviewer"],  # type: ignore[index]
            llm=shared_llm,
        )

    # ---- Tasks ----

    @task
    def extract_task(self) -> Task:
        return Task(
            config=self.tasks_config["extract_task"],  # type: ignore[index]
        )

    @task
    def architect_task(self) -> Task:
        return Task(
            config=self.tasks_config["architect_task"],  # type: ignore[index]
            context=[self.extract_task()],
        )

    @task
    def deep_research_task(self) -> Task:
        return Task(
            config=self.tasks_config["deep_research_task"],  # type: ignore[index]
            context=[self.architect_task()],
        )

    @task
    def review_task(self) -> Task:
        return Task(
            config=self.tasks_config["review_task"],  # type: ignore[index]
            context=[self.deep_research_task()],
            output_file="output/document.md",
        )

    # ---- Crew ----

    @crew
    def crew(self) -> Crew:
        return Crew(
            agents=self.agents,
            tasks=self.tasks,
            process=Process.sequential,
            verbose=True,
        )

    # ---- Lifecycle ----

    @before_kickoff
    def inject_few_shot(self, inputs: dict) -> dict:
        """在 kickoff 前将 Few-shot 示例注入到 inputs 中。"""
        inputs.setdefault("few_shot_examples", _load_few_shot())
        return inputs
