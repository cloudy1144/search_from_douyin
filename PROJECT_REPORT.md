# 抖音收藏夹 → 飞书知识库 同步系统 - 项目报告

## 一、项目概述

本项目是一个**全自动化内容同步流水线**，实现从抖音收藏夹到飞书知识库的完整内容迁移与深度加工。

### 核心价值

| 维度 | 说明 |
|------|------|
| **数据来源** | 抖音个人收藏夹（视频 + 图文） |
| **处理能力** | OCR 硬字幕提取 + Whisper 语音转录 + DeepSeek AI 深度研究 |
| **输出目标** | 飞书云文档（结构化研究报告） |
| **运行模式** | 交互式同步 / 指定收藏夹 / 定时调度 / 技能离线批处理 |

### 典型使用场景

1. **知识沉淀**：将刷到的优质技术视频自动转化为可搜索的飞书文档
2. **团队分享**：定时同步收藏内容到团队知识库，实现知识共享
3. **深度研究**：利用 AI 流水线对视频内容进行结构化分析和报告生成

---

## 二、系统架构

### 模块划分

```
┌─────────────────┐    ┌──────────────────┐    ┌──────────────────────┐
│   DouyinFetcher │───>│ OCRVideoExtractor │───>│ DeepResearchProcessor│
│     (抓取模块)    │    │   ImageExtractor  │    │     (AI 深度加工)      │
└─────────────────┘    └──────────────────┘    └──────────────────────┘
                                                        │
                                                        v
┌─────────────────┐    ┌──────────────────┐    ┌──────────────────────┐
│   FeishuSyncer  │<───│    Scheduler     │<───│      config.py       │
│   (飞书同步)     │    │   (定时调度)      │    │   (全局配置管理)      │
└─────────────────┘    └──────────────────┘    └──────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                       utils/                                │
│  ├── lock_manager.py  (文件锁，防止并发)                     │
│  └── xbogus.py        (XBogus 签名生成)                      │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                    transcript_to_doc/                       │
│  ├── src/transcript_to_doc/                                 │
│  │   ├── config/agents.yaml     (CrewAI Agent 配置)         │
│  │   ├── config/tasks.yaml      (CrewAI Task 配置)          │
│  │   ├── tools/research_tools.py (科研搜索工具集)            │
│  │   ├── crew.py                (CrewAI 编排)               │
│  │   └── main.py                (入口)                      │
│  └── examples/                  (示例数据)                  │
└─────────────────────────────────────────────────────────────┘
```

### 模块职责表

| 模块 | 文件 | 核心职责 |
|------|------|---------|
| **抓取模块** | [fetcher.py](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/fetcher.py) | 抖音 API 调用、收藏夹列表获取、增量过滤、已处理记录管理 |
| **视频提取** | [ocr_extractor.py](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/ocr_extractor.py) | 视频下载、OCR 硬字幕提取、Whisper 语音转录、双路择优合并 |
| **图文提取** | [image_extractor.py](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/image_extractor.py) | 图片下载、EasyOCR 识别、文案合并 |
| **AI 加工** | [deep_research_processor.py](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/deep_research_processor.py) | DeepSeek 三阶段研究流水线（RQ→Evidence→Report） |
| **飞书同步** | [feishu_sync.py](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/feishu_sync.py) | 文档创建、目录管理、Markdown 转 blocks、每日摘要推送 |
| **定时调度** | [scheduler.py](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/scheduler.py) | APScheduler 每日自动同步、文件锁防并发 |
| **配置管理** | [config.py](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/config.py) | `.env` 加载、类型化配置、完整性校验 |

---

## 三、核心流程

### 3.1 完整同步流程（默认模式）

```
抖音收藏夹
    │
    ▼
┌─────────────────────────────────────────────────────────────┐
│  Step 1: 抓取 (DouyinFetcher)                               │
│  ├─ list_collections() → 获取收藏夹列表                      │
│  ├─ get_collection_items() → 获取收藏夹内容                  │
│  └─ filter_new_items() → 增量过滤（仅处理新作品）            │
└─────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────┐
│  Step 2: 内容提取 (Extractor)                               │
│  ├─ 视频 → OCRVideoExtractor.process_video()               │
│  │   ├─ 下载视频                                            │
│  │   ├─ OCR 提取硬字幕 (PaddleOCR + EasyOCR 回退)          │
│  │   ├─ Whisper.cpp 语音转录                               │
│  │   └─ 按完整性择优选择                                    │
│  └─ 图文 → ImageExtractor.process_images()                 │
│      ├─ 下载图片                                            │
│      └─ EasyOCR 识别合并                                    │
└─────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────┐
│  Step 3: AI 深度加工 (DeepResearchProcessor)                │
│  ├─ Phase 1: 提取研究问题 (RQ Agent)                       │
│  │   └─ primary_question + sub_questions + context          │
│  ├─ Phase 2: 提取论据与发现 (Evidence Agent)               │
│  │   └─ claims + evidence + strength + category            │
│  ├─ Phase 3: 综合生成报告 (Report Compiler)                │
│  │   └─ 执行摘要 + 核心发现 + 实践启示                      │
│  └─ generate_document() → 生成飞书 Markdown 文档            │
└─────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────┐
│  Step 4: 飞书同步 (FeishuSyncer)                            │
│  ├─ ensure_folder_path() → 确保目录结构存在                  │
│  ├─ import_document() → 创建 Docx 并写入 blocks            │
│  ├─ sync_item() → 同步单个作品                              │
│  └─ send_daily_summary() → 发送同步日报                      │
└─────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────┐
│  Step 5: 记录管理                                           │
│  ├─ mark_processed() → 标记为已处理                         │
│  └─ save_processed_records() → 持久化到 JSON 文件           │
└─────────────────────────────────────────────────────────────┘
```

### 3.2 技能离线批处理模式

为支持 Trae IDE 技能链处理，系统提供两阶段离线模式：

**阶段1：转录保存**
```bash
python main.py --save-transcripts --collection "面试"
```
- 仅执行 Step 1 + Step 2
- 输出：`temp_audio/{aweme_id}_transcript.md`（带 YAML frontmatter）
- 后续可在 Trae IDE 中使用 `deep-research` + `baoyu-format-markdown` 技能处理

**阶段2：同步到飞书**
```bash
python main.py --sync-from-files --collection "面试"
```
- 读取 `temp_audio/*_formatted.md`
- 执行 Step 4 + Step 5

### 3.3 定时调度模式

```bash
python main.py --schedule
```
- 使用 APScheduler 每日定时执行（默认 02:00）
- 文件锁防止并发执行
- 非交互模式自动同步所有收藏夹

---

## 四、技术亮点

### 4.1 XBogus 签名机制

[xbogus.py](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/utils/xbogus.py) 实现了抖音 API 的 X-Bogus 签名生成：

- RC4 加密 + MD5 嵌套 + 自定义 Base64 编码
- 支持动态 User-Agent（模拟 Chrome 139）
- 单例模式，避免重复初始化

### 4.2 双路转录择优策略

[ocr_extractor.py](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/ocr_extractor.py) 采用 **OCR 硬字幕 + Whisper 语音转录** 双路并行：

| 场景 | 选择策略 | 原因 |
|------|---------|------|
| OCR 与语音长度相近 | 使用 OCR | 硬字幕准确率更高 |
| 语音转录更长（>30%） | 使用语音 | 硬字幕可能仅覆盖部分内容 |
| 仅 OCR 有结果 | 使用 OCR | Whisper 不可用 |
| 仅语音有结果 | 使用语音 | OCR 识别失败 |

### 4.3 OCR 后处理优化

- **模糊去重**：相邻行相似度 > 0.80 视为同一字幕的 OCR 变体，保留较长版本
- **形近字纠错**：内置 60+ 组常见纠错映射（如"犬家→大家"、"忝敢→不敢"）
- **符号清理**：保留中文、英文、数字和基本标点

### 4.4 DeepSeek 三阶段研究流水线

[deep_research_processor.py](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/deep_research_processor.py) 基于 deep-research Skill 的 13 Agent 方法论：

**Phase 1：研究问题提取（RQ Agent）**
- 识别核心研究问题（1个主问题 + 2-3个子问题）
- 概括背景上下文
- 判断内容视角/立场

**Phase 2：论据提取（Evidence Agent）**
- 提取关键主张（claim）
- 为每个主张找出支撑论据
- 评估论证强度（强/中/弱）

**Phase 3：报告生成（Report Compiler）**
- 执行摘要（120-180字）
- 核心发现（按主题组织）
- 实践启示（60-100字）
- 总长度控制在 800-1500 字

### 4.5 增量同步与并发控制

- **增量过滤**：通过 `data/processed.json` 记录已处理作品，仅同步新增内容
- **文件锁**：[lock_manager.py](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/utils/lock_manager.py) 使用 `filelock` 防止定时任务与手动任务同时运行
- **请求限流**：抖音 API 2秒间隔，飞书 API 0.8秒间隔

### 4.6 飞书文档管理

[feishu_sync.py](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/feishu_sync.py) 实现：

- **目录结构自动创建**：按收藏夹名称自动创建子文件夹
- **Markdown 转 blocks**：通过飞书 Open API 将 Markdown 转换为文档 blocks
- **分批写入**：API 限制每批最多 50 个 blocks，自动分批处理
- **每日摘要推送**：通过 Webhook 发送同步日报到飞书群

---

## 五、配置与依赖

### 5.1 配置项（.env）

| 配置分类 | 关键项 | 说明 |
|---------|--------|------|
| **抖音** | `DOUYIN_COOKIE` | 浏览器 Cookie 字符串 |
| **DeepSeek** | `DEEPSEEK_API_KEY` | API Key |
| **飞书** | `FEISHU_APP_ID/SECRET` | 应用凭证 |
| **飞书** | `FEISHU_FOLDER_TOKEN` | 目标文件夹 Token |
| **音频处理** | `FFMPEG_PATH` | ffmpeg 可执行文件路径 |
| **音频处理** | `WHISPER_CLI_PATH` | whisper.cpp 路径 |
| **音频处理** | `WHISPER_MODEL_PATH` | 模型文件路径 |
| **调度** | `SCHEDULE_TIME` | 每日同步时间 |

配置文件参考：[.env.example](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/.env.example)

### 5.2 核心依赖

| 依赖 | 版本 | 用途 |
|------|------|------|
| `requests` | >=2.31.0 | HTTP 请求 |
| `python-dotenv` | >=1.0.0 | 环境变量加载 |
| `langchain` | >=0.0.351 | LLM 框架 |
| `langchain-openai` | >=0.0.8 | DeepSeek API 适配 |
| `pydantic` | >=2.0.0 | 类型验证 |
| `tqdm` | >=4.66.0 | 进度条 |
| `schedule` | >=1.2.0 | 定时调度 |
| `filelock` | >=3.13.0 | 文件锁 |
| `easyocr` | >=1.7.0 | 图文 OCR |
| `colorlog` | >=6.8.0 | 日志着色 |
| `PyYAML` | >=6.0 | YAML 解析 |
| `pytest` | >=8.0.0 | 单元测试 |

---

## 六、测试覆盖

测试文件位于 [tests/](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/tests/) 目录：

| 测试文件 | 覆盖范围 |
|---------|---------|
| `test_config.py` | 配置加载与验证 |
| `test_feishu_sync.py` | 飞书同步模块 |
| `test_fetcher.py` | 抖音抓取模块 |
| `test_processor.py` | 深度研究处理器 |
| `test_smoke.py` | 冒烟测试（端到端） |
| `conftest.py` | 测试配置与夹具 |

---

## 七、扩展能力

### transcript_to_doc 子包

[transcript_to_doc/](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/transcript_to_doc/) 是基于 CrewAI 的独立转录处理模块：

- **Agent 配置**：`config/agents.yaml` 定义 extractor、deep_researcher、architect、writer 四个 Agent
- **Task 配置**：`config/tasks.yaml` 定义任务编排流程
- **科研工具集**：支持 OpenAlex、SemanticScholar、CrossRef、ArXiv、Wikipedia 等免费科研 API

### 待优化项

参考 [TODO_agent_optimization.md](file:///C:/Users/cloudy/Desktop/wiki/search_wiki/TODO_agent_optimization.md)：

| 优先级 | 优化项 |
|-------|--------|
| 高 | Architect Agent 主题数量上限（最多 5 个核心技术主题） |
| 高 | OCR 转录噪声处理（LLM 纠错或切换 whisper） |
| 中 | Few-shot 示例扩展（补充不同风格参考） |
| 中 | deep_researcher 知识边界优化 |
| 低 | Token 用量优化、输出长度自适应、多视频批处理 |

---

## 八、运行方式

```bash
# 交互模式：列出收藏夹，选择同步
python main.py

# 指定收藏夹同步
python main.py --collection "我的AI收藏"

# 列出所有收藏夹
python main.py --list

# 启动定时调度
python main.py --schedule

# 技能离线批处理 - 阶段1：仅转录保存
python main.py --save-transcripts --collection "面试"

# 技能离线批处理 - 阶段2：同步到飞书
python main.py --sync-from-files --collection "面试"

# 调试模式
python main.py --debug
```

---

**文档生成时间**：2026-06-29
**项目根目录**：`/path/to/project`