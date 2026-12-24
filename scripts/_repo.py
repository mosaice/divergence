"""scripts/*.py 共用：定位仓库根，并把 workbench/src 加进 sys.path。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WORKBENCH = os.path.join(ROOT, "workbench")
SRC = os.path.join(WORKBENCH, "src")
if os.path.isdir(SRC) and SRC not in sys.path:
    sys.path.insert(0, SRC)
