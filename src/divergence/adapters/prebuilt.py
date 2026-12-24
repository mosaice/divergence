"""适配器：prebuilt —— 直接用一个现成的二进制 SCIP 索引（`index.scip`）。

用途：
- 别的语言的 indexer 自己产出二进制 `index.scip`（scip-java / scip-python / scip-clang / rust-analyzer …），
  把它喂进来，后面的候选层、材料包、判断、快照全部照常工作；
- 测试和复现用一份固定的索引。
"""
import os
import shutil

from . import Adapter, AdapterError, check_scip, register, write_meta


@register
class Prebuilt(Adapter):
    name = "prebuilt"
    help = "用一个现成的二进制 SCIP 索引（adapter.path，或仓库根目录 index.scip）"

    def _resolve_path(self, cfg, default_repo=None):
        path = cfg.get("adapter.path") or ""
        if not path:
            if default_repo is None:
                return None, ""
            path = os.path.join(default_repo, "index.scip")
        resolved = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(resolved):
            return None, "prebuilt 找不到索引：%s（配 adapter.path 或放 index.scip）" % resolved
        return resolved, ""

    def _source(self, repo, cfg):
        resolved, err = self._resolve_path(cfg, default_repo=repo)
        if not resolved:
            raise AdapterError(err)
        return resolved

    def available(self, cfg):
        _resolved, err = self._resolve_path(cfg)
        if err:
            return False, err
        return True, ""

    def version(self, cfg):
        return "prebuilt"

    def build(self, repo, out_dir, cfg, log):
        src = self._source(repo, cfg)
        dst = os.path.join(out_dir, "index.scip")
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
