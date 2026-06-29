# 抖音收藏夹 → 飞书知识库 同步系统

![Python Version](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![DeepSeek](https://img.shields.io/badge/LLM-DeepSeek-orange)

一个全自动化内容同步流水线，实现从抖音收藏夹到飞书知识库的完整内容迁移与深度加工。

## ✨ 核心功能

- **抖音收藏夹抓取**：支持视频和图文内容，增量同步
- **智能内容提取**：OCR 硬字幕 + Whisper 语音转录双路并行，按完整性择优
- **AI 深度研究**：DeepSeek 三阶段流水线（研究问题提取 → 论据分析 → 报告生成）
- **飞书同步**：自动创建文档、目录管理、每日摘要推送
- **定时调度**：支持每日自动同步

## 🚀 快速开始

### 环境要求

- Python 3.10+
- ffmpeg（音频处理）
- whisper.cpp（语音转录）

### 安装依赖

```bash
pip install -r requirements.txt
```

### 配置环境变量

复制 `.env.example` 为 `.env` 并填写配置：

```bash
cp .env.example .env
```

**关键配置项：**

| 配置项 | 说明 |
|--------|------|
| `DOUYIN_COOKIE` | 抖音浏览器 Cookie |
| `DEEPSEEK_API_KEY` | DeepSeek API Key |
| `FEISHU_APP_ID` / `FEISHU_APP_SECRET` | 飞书应用凭证 |
| `FEISHU_FOLDER_TOKEN` | 飞书目标文件夹 Token |
| `FFMPEG_PATH` | ffmpeg 可执行文件路径 |
| `WHISPER_CLI_PATH` | whisper.cpp 路径 |
| `WHISPER_MODEL_PATH` | whisper 模型路径 |

### 运行方式

```bash
# 交互模式：列出收藏夹，选择同步
python main.py

# 指定收藏夹同步
python main.py --collection "我的AI收藏"

# 列出所有收藏夹
python main.py --list

# 启动定时调度（每日 02:00 自动同步）
python main.py --schedule

# 技能离线批处理 - 阶段1：仅转录保存
python main.py --save-transcripts --collection "面试"

# 技能离线批处理 - 阶段2：同步到飞书
python main.py --sync-from-files --collection "面试"

# 调试模式
python main.py --debug
```

## 🔄 工作流程

```
抖音收藏夹 → 抓取 → 内容提取 → AI深度加工 → 飞书同步 → 记录管理
                    │
           ┌────────┴────────┐
           ▼                 ▼
       OCR硬字幕        Whisper语音
       (PaddleOCR)      (whisper.cpp)
           │                 │
           └───────┬─────────┘
                   ▼
              完整性择优
```

### AI 深度研究流水线

1. **Phase 1 - 研究问题提取**：识别核心研究问题和子问题
2. **Phase 2 - 论据提取**：提取关键主张和支撑论据
3. **Phase 3 - 报告生成**：综合生成结构化研究报告

## 📁 项目结构

```
search_wiki/
├── main.py              # 主入口
├── config.py            # 全局配置管理
├── fetcher.py           # 抖音 API 抓取模块
├── ocr_extractor.py     # 视频内容提取（OCR + Whisper）
├── image_extractor.py   # 图文内容提取
├── deep_research_processor.py  # AI 深度研究处理器
├── feishu_sync.py       # 飞书同步模块
├── scheduler.py         # 定时调度模块
├── utils/
│   ├── lock_manager.py  # 文件锁管理
│   └── xbogus.py        # XBogus 签名生成
├── tests/               # 测试文件
├── transcript_to_doc/   # CrewAI 转录处理子包
└── requirements.txt     # 依赖列表
```

## 🎯 技能离线批处理模式

系统支持与 Trae IDE 技能链协同工作：

**阶段1：转录保存**
```bash
python main.py --save-transcripts --collection "面试"
```
输出：`temp_audio/{aweme_id}_transcript.md`

**阶段2：使用 Trae 技能处理**
1. 使用 `deep-research` 技能生成研究报告
2. 使用 `baoyu-format-markdown` 技能格式化排版
3. 保存为 `*_formatted.md`

**阶段3：同步到飞书**
```bash
python main.py --sync-from-files --collection "面试"
```

## 🧪 测试

```bash
pytest tests/
```

## 📝 许可证

MIT License

---

**项目维护者**：cloudy1144