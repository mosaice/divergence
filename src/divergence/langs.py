"""源码围栏语言名：扩展名 -> Markdown 代码块标注。"""
import os

FENCE_LANG = {
    # TS / JS
    "ts": "ts", "tsx": "tsx", "js": "js", "jsx": "jsx", "mjs": "js", "cjs": "js",
    # 其它常见语言
    "py": "python", "java": "java", "scala": "scala", "kt": "kotlin",
    "go": "go", "rs": "rust", "rb": "ruby", "php": "php", "cs": "csharp",
    "c": "c", "h": "c", "cc": "cpp", "cpp": "cpp", "hpp": "cpp", "swift": "swift",
}


def fence_lang(path):
    """相对路径 -> 代码块语言标注（不认识返回空串）。"""
    return FENCE_LANG.get(os.path.splitext(path)[1].lstrip(".").lower(), "")
