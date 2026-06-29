"""科研搜索工具集：OpenAlex、Semantic Scholar、CrossRef、arXiv、Wikipedia"""
from crewai.tools import BaseTool
from pydantic import BaseModel, Field
from typing import Type, Optional
import requests
import urllib.parse
import xml.etree.ElementTree as ET


class OpenAlexSearchInput(BaseModel):
    """OpenAlex 搜索参数"""
    query: str = Field(..., description="搜索关键词，如论文标题、作者、主题")
    max_results: int = Field(default=5, description="返回结果数量，默认5")


class OpenAlexTool(BaseTool):
    """OpenAlex 学术文献搜索工具
    
    免费 API，100,000 次/天，覆盖 240M+ 论文。
    支持按标题、作者、主题搜索学术论文。
    """
    name: str = "openalex_search"
    description: str = "搜索学术论文。输入关键词，返回论文标题、作者、摘要、DOI、引用数等。适用于查找学术文献和研究进展。"
    args_schema: Type[BaseModel] = OpenAlexSearchInput
    
    def _run(self, query: str, max_results: int = 5) -> str:
        """执行 OpenAlex 搜索"""
        # OpenAlex API: https://api.openalex.org/works?search=xxx
        email = "research@example.com"  # 加 email 可获得更高限额
        url = f"https://api.openalex.org/works?search={urllib.parse.quote(query)}&per_page={max_results}&mailto={email}"
        
        try:
            resp = requests.get(url, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            
            results = data.get("results", [])
            if not results:
                return f"未找到相关论文：{query}"
            
            output = []
            for i, work in enumerate(results[:max_results], 1):
                title = work.get("title", "无标题")
                authors = ", ".join([a.get("author", {}).get("display_name", "") for a in work.get("authorships", [])[:3]])
                doi = work.get("doi", "无DOI")
                year = work.get("publication_year", "未知年份")
                cited = work.get("cited_by_count", 0)
                abstract = work.get("abstract_inverted_index")
                # 从 inverted index 恢复摘要
                abstract_text = ""
                if abstract:
                    words = sorted(abstract.items(), key=lambda x: min(x[1]))
                    abstract_text = " ".join([w[0] for w in words[:100]])  # 取前100词
                
                output.append(f"{i}. **{title}**\n   作者: {authors} | 年份: {year} | 引用: {cited}\n   DOI: {doi}\n   摘要: {abstract_text[:200]}...")
            
            return "\n\n".join(output)
        except Exception as e:
            return f"OpenAlex 搜索失败: {str(e)}"


class SemanticScholarSearchInput(BaseModel):
    """Semantic Scholar 搜索参数"""
    query: str = Field(..., description="搜索关键词")
    max_results: int = Field(default=5, description="返回结果数量")


class SemanticScholarTool(BaseTool):
    """Semantic Scholar 学术图谱搜索工具
    
    免费 API，有 key 时 1 RPS，覆盖 214M 论文 + 2.49B 引用。
    支持论文搜索、引用网络、相关论文推荐。
    """
    name: str = "semantic_scholar_search"
    description: str = "搜索学术论文并获取引用网络。输入关键词，返回论文详情、引用数、相关论文。适用于深度学术研究。"
    args_schema: Type[BaseModel] = SemanticScholarSearchInput
    
    def _run(self, query: str, max_results: int = 5) -> str:
        """执行 Semantic Scholar 搜索"""
        url = f"https://api.semanticscholar.org/graph/v1/paper/search?query={urllib.parse.quote(query)}&limit={max_results}&fields=title,authors,year,abstract,citationCount,referenceCount,doi"
        
        try:
            resp = requests.get(url, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            
            papers = data.get("data", [])
            if not papers:
                return f"未找到相关论文：{query}"
            
            output = []
            for i, paper in enumerate(papers[:max_results], 1):
                title = paper.get("title", "无标题")
                authors = ", ".join([a.get("name", "") for a in paper.get("authors", [])[:3]])
                year = paper.get("year", "未知")
                cited = paper.get("citationCount", 0)
                refs = paper.get("referenceCount", 0)
                doi = paper.get("doi", "无DOI")
                abstract = paper.get("abstract", "")[:200] if paper.get("abstract") else "无摘要"
                
                output.append(f"{i}. **{title}**\n   作者: {authors} | 年份: {year}\n   引用: {cited} | 参考文献: {refs}\n   DOI: {doi}\n   摘要: {abstract}...")
            
            return "\n\n".join(output)
        except Exception as e:
            return f"Semantic Scholar 搜索失败: {str(e)}"


class CrossRefSearchInput(BaseModel):
    """CrossRef 搜索参数"""
    query: str = Field(..., description="搜索关键词或 DOI")


class CrossRefTool(BaseTool):
    """CrossRef DOI 元数据查询工具
    
    免费 API，polite pool 10 RPS（带 email），覆盖 180M DOI。
    支持按 DOI、标题、作者查询论文元数据。
    """
    name: str = "crossref_search"
    description: str = "查询论文 DOI 元数据。输入 DOI 或关键词，返回论文标题、作者、出版信息、引用数。适用于验证文献信息。"
    args_schema: Type[BaseModel] = CrossRefSearchInput
    
    def _run(self, query: str) -> str:
        """执行 CrossRef 搜索"""
        email = "research@example.com"
        
        # 如果是 DOI 格式，直接查询
        if query.startswith("10.") and "/" in query:
            url = f"https://api.crossref.org/v1/works/{urllib.parse.quote(query)}?mailto={email}"
        else:
            url = f"https://api.crossref.org/v1/works?query.bibliographic={urllib.parse.quote(query)}&rows=5&mailto={email}"
        
        try:
            resp = requests.get(url, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            
            # 单条结果
            if "message" in data and "title" in data["message"]:
                msg = data["message"]
                title = msg.get("title", ["无标题"])[0]
                authors = ", ".join([a.get("given", "") + " " + a.get("family", "") for a in msg.get("author", [])[:3]])
                year = msg.get("published-print", {}).get("date-parts", [[None]])[0][0] or msg.get("created", {}).get("date-parts", [[None]])[0][0]
                doi = msg.get("DOI", "无DOI")
                journal = msg.get("container-title", ["未知期刊"])[0]
                cited = msg.get("is-referenced-by-count", 0)
                
                return f"**{title}**\n作者: {authors}\n年份: {year}\n期刊: {journal}\nDOI: {doi}\n引用数: {cited}"
            
            # 多条结果
            items = data.get("message", {}).get("items", [])
            if not items:
                return f"未找到相关文献：{query}"
            
            output = []
            for i, item in enumerate(items[:5], 1):
                title = item.get("title", ["无标题"])[0]
                authors = ", ".join([a.get("given", "") + " " + a.get("family", "") for a in item.get("author", [])[:3]])
                year = item.get("published-print", {}).get("date-parts", [[None]])[0][0] or item.get("created", {}).get("date-parts", [[None]])[0][0]
                doi = item.get("DOI", "无DOI")
                
                output.append(f"{i}. {title}\n   作者: {authors} | 年份: {year} | DOI: {doi}")
            
            return "\n\n".join(output)
        except Exception as e:
            return f"CrossRef 搜索失败: {str(e)}"


class ArxivSearchInput(BaseModel):
    """arXiv 搜索参数"""
    query: str = Field(..., description="搜索关键词")
    max_results: int = Field(default=5, description="返回结果数量")


class ArxivTool(BaseTool):
    """arXiv 预印本搜索工具
    
    免费 API，无明确限制。覆盖物理、数学、CS、AI 等领域预印本。
    """
    name: str = "arxiv_search"
    description: str = "搜索 arXiv 预印本论文。输入关键词，返回论文标题、作者、摘要、arXiv ID。适用于查找最新研究进展。"
    args_schema: Type[BaseModel] = ArxivSearchInput
    
    def _run(self, query: str, max_results: int = 5) -> str:
        """执行 arXiv 搜索"""
        url = f"http://export.arxiv.org/api/query?search_query=all:{urllib.parse.quote(query)}&start=0&max_results={max_results}"
        
        try:
            resp = requests.get(url, timeout=15)
            resp.raise_for_status()
            
            # 解析 XML
            root = ET.fromstring(resp.text)
            entries = root.findall("entry")
            
            if not entries:
                return f"未找到相关预印本：{query}"
            
            output = []
            for i, entry in enumerate(entries[:max_results], 1):
                title = entry.find("title").text.strip() if entry.find("title") else "无标题"
                authors = ", ".join([a.find("name").text for a in entry.findall("author")[:3]])
                arxiv_id = entry.find("id").text.split("/")[-1] if entry.find("id") else "无ID"
                summary = entry.find("summary").text.strip()[:200] if entry.find("summary") else "无摘要"
                published = entry.find("published").text[:10] if entry.find("published") else "未知日期"
                
                output.append(f"{i}. **{title}**\n   作者: {authors} | 发布: {published}\n   arXiv: {arxiv_id}\n   摘要: {summary}...")
            
            return "\n\n".join(output)
        except Exception as e:
            return f"arXiv 搜索失败: {str(e)}"


class WikipediaSearchInput(BaseModel):
    """Wikipedia 搜索参数"""
    query: str = Field(..., description="搜索关键词")


class WikipediaTool(BaseTool):
    """Wikipedia 知识库查询工具
    
    免费 API，无限制。适合查询概念定义、历史背景、技术原理。
    """
    name: str = "wikipedia_search"
    description: str = "查询 Wikipedia 知识库。输入关键词，返回词条摘要。适用于查询概念定义、技术原理、历史背景。"
    args_schema: Type[BaseModel] = WikipediaSearchInput
    
    def _run(self, query: str) -> str:
        """执行 Wikipedia 搜索"""
        # 使用 Wikipedia API 的 opensearch 或 summary
        url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(query)}"
        
        try:
            resp = requests.get(url, timeout=10)
            if resp.status_code == 404:
                # 尝试中文 Wikipedia
                url_zh = f"https://zh.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(query)}"
                resp = requests.get(url_zh, timeout=10)
            
            resp.raise_for_status()
            data = resp.json()
            
            title = data.get("title", "无标题")
            extract = data.get("extract", "无内容")
            url_link = data.get("content_urls", {}).get("desktop", {}).get("page", "")
            
            return f"**{title}**\n\n{extract}\n\n来源: {url_link}"
        except Exception as e:
            return f"Wikipedia 搜索失败: {str(e)}"


# 导出所有工具
RESEARCH_TOOLS = [
    OpenAlexTool(),
    SemanticScholarTool(),
    CrossRefTool(),
    ArxivTool(),
    WikipediaTool(),
]