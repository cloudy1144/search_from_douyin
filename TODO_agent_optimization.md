# 转录文本 Agent 待优化清单

## 已完成

- [x] extractor Agent 核心主题聚焦：extract_task 第一步先锁定视频核心主题，再提取相关技术点
- [x] extractor 过滤规则：拒绝提取举例/类比/顺口提到的技术名词
- [x] DeepSeek LLM 接入 + SerperDevTool 联网搜索
- [x] Few-shot 示例注入机制
- [x] **科研搜索 API 工具集**：deep_researcher Agent 新增 5 个免费科研 API 工具
  - OpenAlexTool（100K 次/天，240M+ 论文）
  - SemanticScholarTool（1 RPS，214M 论文 + 2.49B 引用）
  - CrossRefTool（10 RPS，180M DOI）
  - ArxivTool（预印本搜索）
  - WikipediaTool（知识库查询）

## 待优化

### 高优先级

- [ ] **architect Agent 主题数量上限**：对"技术关键词扫射"型视频（一口气列举 30+ 技术关键词），architect 阶段应做优先级筛选，最多聚焦 5 个核心技术主题，其余合并为"延伸技术栈"简要列表
- [ ] **OCR 转录噪声处理**：PaddleOCR 输出存在大量识别错误（如"程序员→陈续员"、"协程→鞋程"），影响 extractor 准确率。考虑预处理阶段加入 LLM 纠错或切换 whisper 方案

### 中优先级

- [ ] **Few-shot 示例扩展**：当前仅有 1 篇 Agent 面试类示例，需补充不同风格（全景扫射型、单主题深挖型）的参考示例
- [ ] **deep_researcher 知识边界**：部分技术方向（非 AI/后端）的深度知识依赖 LLM 训练数据而非实时搜索，补充质量参差不齐

### 低优先级

- [ ] **Token 用量优化**：单篇 200K+ token 对"技术关键词扫射"型视频偏高，考虑在 architect 阶段做主题收敛减少无效展开
- [ ] **输出长度自适应**：根据原始视频覆盖的技术点数量动态调整 knowledge 拓展深度（5 个主题→300 字/点，10+ 主题→150 字/点）
- [ ] **多视频批处理**：支持一次传入多个转录文件，复用 Few-shot 示例和 LLM 上下文缓存

---

## 科研 API 工具详情

| API | 免费额度 | 覆盖范围 | 适用场景 |
|-----|---------|---------|---------|
| **OpenAlex** | 100,000 次/天 | 240M+ 论文 | 学术文献搜索 |
| **Semantic Scholar** | 1 RPS（有 key） | 214M 论文 + 2.49B 引用 | 引用网络、相关论文 |
| **CrossRef** | 10 RPS（带 email） | 180M DOI | DOI 元数据查询 |
| **arXiv** | 无明确限制 | 物理/CS/AI 预印本 | 最新研究进展 |
| **Wikipedia** | 无限制 | 全领域知识 | 概念定义、技术原理 |
| **Serper** | 2500 次/月 | Google 搜索 | 通用网络搜索 |

所有工具均无需 API Key（除 Serper），直接可用。
