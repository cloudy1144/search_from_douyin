"""
入口：从视频转录文本生成深度技术文档，并自动导入飞书对应文件夹。
用法：
    python main.py <转录文件路径> --collection <收藏夹名>
    python main.py <转录文件路径> --collection <收藏夹名> --output output/my_doc.md
    python main.py <转录文件路径> --collection <收藏夹名> --no-sync  # 仅生成不导入
"""
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from transcript_to_doc.crew import TranscriptToDocCrew

# 收藏夹名 → 飞书文件夹 token 映射
COLLECTION_FOLDER_MAP: dict[str, str] = {
    "AI工具": "NRXFf4nNblYwd3dpB3IcdR8HnDg",
    "面试": "U2Nof1hTOls13UdxMxFcT6PbnUd",
}


def sync_to_feishu(file_path: str, folder_token: str, title: str) -> bool:
    """将生成的文档导入飞书对应文件夹。

    lark-cli 要求 --file 必须是相对路径，此函数自动将绝对路径转为相对路径。
    """
    # lark-cli 要求相对路径，计算相对于项目根目录的路径
    script_dir = Path(__file__).resolve().parent.parent.parent  # transcript_to_doc/
    abs_file = Path(file_path).resolve()
    try:
        rel_file = abs_file.relative_to(script_dir)
    except ValueError:
        # 如果文件不在 transcript_to_doc 子目录下，尝试用项目根目录
        project_root = script_dir.parent
        rel_file = abs_file.relative_to(project_root)

    cmd = [
        "lark-cli", "drive", "+import",
        "--type", "docx",
        "--file", str(rel_file),
        "--folder-token", folder_token,
        "--as", "bot",
        "--name", title,
    ]

    print(f"\n📤 正在导入飞书 [{title}] ...")
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            cwd=str(script_dir.parent),  # 项目根目录 search_wiki/
        )
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                if "feishu.cn/docx/" in line:
                    url_match = line.strip().strip('"')
                    print(f"🔗 飞书文档: {url_match}")
                    break
            print("✅ 导入成功")
            return True
        else:
            print(f"❌ 导入失败: {result.stderr[:500]}")
            return False
    except subprocess.TimeoutExpired:
        print("❌ 导入超时")
        return False
    except FileNotFoundError:
        print("❌ 未找到 lark-cli 命令，请确认已安装")
        return False


def run(
    transcript_path: str,
    output_path: str = "output/document.md",
    collection: str = "",
    sync: bool = True,
) -> str:
    """执行文档生成流水线，可选自动导入飞书。

    Args:
        transcript_path: 转录文本文件路径
        output_path: 输出 Markdown 文档路径
        collection: 收藏夹名称（用于确定飞书目标文件夹）
        sync: 是否自动导入飞书
    """
    # 读取转录文本
    transcript_file = Path(transcript_path)
    if not transcript_file.exists():
        raise FileNotFoundError(f"转录文件不存在: {transcript_path}")

    transcript_text = transcript_file.read_text(encoding="utf-8")

    # 确保输出目录存在
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)

    print(f"📄 转录文件: {transcript_file.name} ({len(transcript_text)} 字符)")
    if collection:
        print(f"📁 目标收藏夹: {collection}")
    print(f"🤖 启动 4-Agent Crew 流水线...")
    print(f"   1️⃣ 信息提取 → 2️⃣ 结构组织 → 3️⃣ 知识深研 → 4️⃣ 复审润色")
    print("-" * 50)

    # 执行 Crew
    inputs = {
        "transcript": transcript_text,
    }

    result = TranscriptToDocCrew().crew().kickoff(inputs=inputs)

    # 写入输出文件
    output_file.write_text(result.raw, encoding="utf-8")

    print("-" * 50)
    print(f"✅ 文档生成完成: {output_file}")
    print(f"📊 Token 用量: {result.token_usage}")

    # 自动导入飞书
    if sync and collection:
        folder_token = COLLECTION_FOLDER_MAP.get(collection)
        if folder_token:
            sync_to_feishu(str(output_file), folder_token, output_file.stem)
        else:
            print(f"⚠️ 未找到收藏夹 [{collection}] 的飞书文件夹映射，跳过导入")
    elif sync and not collection:
        print("⚠️ 未指定 --collection，跳过飞书导入")

    return result.raw


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python main.py <转录文件路径> [--collection <收藏夹名>] [--output <输出路径>] [--no-sync]")
        sys.exit(1)

    transcript_arg = sys.argv[1]
    output_arg = "output/document.md"
    collection_arg = ""
    do_sync = True

    args = sys.argv[2:]
    i = 0
    while i < len(args):
        if args[i] == "--output" and i + 1 < len(args):
            output_arg = args[i + 1]
            i += 2
        elif args[i] == "--collection" and i + 1 < len(args):
            collection_arg = args[i + 1]
            i += 2
        elif args[i] == "--no-sync":
            do_sync = False
            i += 1
        else:
            i += 1

    run(transcript_arg, output_arg, collection_arg, do_sync)
