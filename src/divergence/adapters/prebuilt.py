"""适配器：prebuilt —— 直接用一个现成的 SCIP JSON。

用途：
- 别的语言的 indexer 自己产出 SCIP JSON（scip-java / scip-python / scip-clang …），
  把它喂进来，后面的候选层、材料包、判断、快照全部照常工作；
- 测试和复现用一份固定的索引。
"""
import os
import shutil

from . import Adapter, AdapterError, check_scip, register, write_meta


@register
class Prebuilt(Adapter):
    name = "prebuilt"
    help = "用一个现成的 SCIP JSON（adapter.path，或仓库根目录 index.json）"

    def _source(self, repo, cfg):
        path = cfg.get("adapter.path") or ""
        if not path:
            path = os.path.join(repo, "index.json")
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(path):
            raise AdapterError("prebuilt 找不到索引：%s（配 adapter.path 或放 index.json）" % path)
        return path

    def available(self, cfg):
        path = cfg.get("adapter.path") or ""
        if path:
            resolved = os.path.abspath(os.path.expanduser(path))
            if not os.path.isfile(resolved):
                return False, "prebuilt 找不到索引：%s" % resolved
        return True, ""

    def version(self, cfg):
        return "prebuilt"

    def build(self, repo, out_dir, cfg, log):
        src = self._source(repo, cfg)
        dst = os.path.join(out_dir, "scip.json")
        if os.path.abspath(src) != os.path.abspath(dst):
            shutil.copyfile(src, dst)
        check_scip(dst)
        real_repo = os.path.realpath(repo)
        real_src = os.path.realpath(src)
        try:
            in_repo = os.path.commonpath([real_repo, real_src]) == real_repo
        except ValueError:
            in_repo = False
        meta = {
            "adapter": self.name,
            "adapter_version": self.version(cfg),
            "source": os.path.relpath(real_src, real_repo) if in_repo else os.path.basename(src),
        }
        write_meta(out_dir, meta)
        return meta
