"""同字段层：跨文件的定义单元共享同一批稀有字段 / 属性 / 常量。

调用 fieldset_core，把它的分组转成统一格式；层内分数沿用加权重叠系数（0~1），
证据是组内共享字段短名。参数在配置 fieldset 一节。
"""
from . import fieldset_core, register


@register
class Fieldset(object):
    NAME = "fieldset"
    ORDER = 2
    TITLE = "多个函数读写同一批稀有字段"

    @staticmethod
    def run(ctx):
        p = ctx.cfg.get("fieldset") or {}
        res = fieldset_core.run(
            ctx.scip_json, ctx.layer_dir(Fieldset.NAME),
            keep=ctx.kept, iter_docs=ctx.documents,
            min_shared=int(p.get("min_shared", 2)),
            max_df=float(p.get("max_df", 0.0002)),
            max_df_abs=int(p.get("max_df_abs", 500)),
            df_floor=int(p.get("df_floor", 8)),
            top=int(p.get("top", 2000)),
            max_group=int(p.get("max_group", 30)),
            log=ctx.log,
        )
        groups = []
        for g in res["groups"]:
            shared = []
            for s in g.get("shared") or []:
                if s not in shared:
                    shared.append(s)
            groups.append({
                "members": ["%s:%d-%d:%s" % (p_, s, e, n) for p_, s, e, n in g["members"]],
                "score": round(min(1.0, max(0.0, float(g["score"]))), 4),
                "evidence": "fields:" + ",".join(shared[:10]),
            })
        ctx.log.info("[fieldset] units=%d 组=%d"
                     % (res["stats"].get("units", 0), len(groups)))
        return groups
