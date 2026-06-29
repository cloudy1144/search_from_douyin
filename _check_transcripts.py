import json, os

data = json.load(open("data/processed.json", "r", encoding="utf-8"))
targets = ["7624497653069516083", "7633982528327969893", "7711472016930094900", "7724295256661755551"]

for t in targets:
    if t in data:
        d = data[t]
        desc = d.get("desc", "?")[:80]
        has_t = d.get("has_transcript", "?")
        print(f"{t}: desc={desc}, has_transcript={has_t}")
    else:
        print(f"{t}: not in processed.json")

    # 检查本地文件
    for suffix in ["_ocr_transcript.txt", ".txt", "_transcript.md"]:
        fpath = os.path.join("temp_audio", t + suffix)
        if os.path.exists(fpath):
            size = os.path.getsize(fpath)
            print(f"  本地文件: {suffix} ({size} bytes)")
