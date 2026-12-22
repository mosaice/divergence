# 自检基线噪声归类（80 个候选）

结论：**没有发现「同规则不同行为」的真实分叉**；80 条全部归类为自检噪声/工具形状/版本内并行 API。
本轮净增 27 条（47→74）主要来自 fieldset@4 的「共享符号 + 字面量不同」证据；按以下类别逐条列出，
若后续继续增长，建议把 `src/divergence/algorithms/` 与 `scripts/` 助手排除出自检范围（本轮先说明、不隐藏基线）。

| 类别 | 数量 |
|---|---|
| 脚本与内核共享形状 | 14 |
| 适配器/注册表/档案并行 API | 13 |
| 布局/配置/设置工具形状 | 10 |
| 脚本内部共享形状 | 9 |
| 评估/基准/渲染/对比工具形状 | 10 |
| 同文件辅助函数共享形状 | 7 |
| 跨模块同名/工具函数共享形状 | 7 |
| 算法实现内部形状 | 5 |

| key | 类别 | 成员 |
|---|---|---|
| `5e427fad54b44089` | 同文件辅助函数共享形状 | src/divergence/cli.py:238-249:cmd_snapshot；src/divergence/cli.py:28-30:die；src/divergence/cli.py:302-340:cmd_demo… |
| `fc3c608286c268e8` | 同文件辅助函数共享形状 | src/divergence/judge/__init__.py:54-55:_refs_in；src/divergence/judge/__init__.py:58-67:_check_refs |
| `82cc9f10f8e35f69` | 同文件辅助函数共享形状 | src/divergence/scipdesc.py:105-118:field_owners；src/divergence/scipdesc.py:38-48:is_unit_desc；src/divergence/scipdesc.py:51-53:is_feature_desc |
| `a4adcc9d5d50a085` | 同文件辅助函数共享形状 | src/divergence/scipdesc.py:19-25:desc_of；src/divergence/scipdesc.py:28-35:split_sym |
| `384e0e227ed76fca` | 同文件辅助函数共享形状 | src/divergence/scipdesc.py:56-63:short_name；src/divergence/scipdesc.py:75-87:top_name；src/divergence/scipdesc.py:90-102:type_name |
| `d326fffa9a5fc8ae` | 同文件辅助函数共享形状 | src/divergence/store.py:131-132:work_meta_path；src/divergence/store.py:174-182:load_snapshot |
| `a4bdf574b4373c57` | 同文件辅助函数共享形状 | src/divergence/typedecl.py:174-185:_block；src/divergence/typedecl.py:188-230:render_section |
| `17d59ecb82bbc485` | 布局/配置/设置工具形状 | src/divergence/cli.py:122-145:cmd_scan；src/divergence/layout.py:56-58:bundles_json；src/divergence/layout.py:76-78:bundle_path |
| `d55a3cc94da283be` | 布局/配置/设置工具形状 | src/divergence/cli.py:369-401:cmd_config；src/divergence/diff.py:37-85:comparability；src/divergence/judge/run.py:76-125:run… |
| `d5739de69d099c24` | 布局/配置/设置工具形状 | src/divergence/config.py:110-112:with_overrides；src/divergence/config.py:87-93:get |
| `619109fa5dca741b` | 布局/配置/设置工具形状 | src/divergence/config.py:136-137:judge_key；src/divergence/settings.py:102-110:_validate_ops |
| `0d21389d031a97f1` | 布局/配置/设置工具形状 | src/divergence/demo.py:113-170:run；src/divergence/demo.py:57-110:_capabilities；src/divergence/layout.py:99-110:find_repo |
| `12f1dff4bdfa9cd8` | 布局/配置/设置工具形状 | src/divergence/demo.py:72-78:_capabilities().scan；src/divergence/layout.py:26-37:__init__；src/divergence/layout.py:95-96:exists |
| `61bac76a2a37431d` | 布局/配置/设置工具形状 | src/divergence/layout.py:40-42:scip_json；src/divergence/layout.py:44-46:index_meta；src/divergence/layout.py:89-93:ensure |
| `5d9a81821e63d62b` | 布局/配置/设置工具形状 | src/divergence/layout.py:48-50:candidates_jsonl；src/divergence/layout.py:52-54:candidates_tsv |
| `712458680c0b2eaa` | 布局/配置/设置工具形状 | src/divergence/layout.py:64-66:judged_jsonl；src/divergence/layout.py:68-70:feedback_jsonl；src/divergence/layout.py:72-74:states_json… |
| `13ce87cefaa5cc22` | 布局/配置/设置工具形状 | src/divergence/params.py:63-80:resolve；src/divergence/settings.py:113-153:resolve |
| `3d1c39301ca69d4f` | 算法实现内部形状 | src/divergence/algorithms/__init__.py:133-147:_resolve_entry；src/divergence/algorithms/contract.py:28-65:normalize_group；src/divergence/algorithms/contract.py:76-95:validate_source… |
| `217c0ddf9bebcc88` | 算法实现内部形状 | src/divergence/algorithms/__init__.py:84-85:register_layer；src/divergence/algorithms/contract.py:68-73:normalize_groups |
| `12f9dc0aa4f7b85d` | 算法实现内部形状 | src/divergence/algorithms/fieldset/core.py:131-137:_norm_number；src/divergence/algorithms/fieldset/core.py:140-151:bump_number |
| `4a4a85718e5584aa` | 算法实现内部形状 | src/divergence/algorithms/fieldset/core.py:24-101:extract；src/divergence/algorithms/fieldset/core.py:302-328:extract_literals；src/divergence/algorithms/fieldset/core.py:333-371:build_features |
| `35a5ef9bd5944669` | 算法实现内部形状 | src/divergence/algorithms/fieldset/core.py:374-499:score_pairs；src/divergence/algorithms/fieldset/core.py:502-585:cluster；src/divergence/algorithms/fieldset/core.py:588-638:run |
| `7989fc21465c3f78` | 脚本与内核共享形状 | scripts/ai_review.py:213-235:call_model；src/divergence/judge/provider.py:31-64:complete |
| `d39c4cff44902baf` | 脚本与内核共享形状 | scripts/ai_review.py:275-360:main；scripts/dataset_build.py:242-267:main；scripts/eval_sample.py:78-139:main… |
| `2b7665f2449aac11` | 脚本与内核共享形状 | scripts/ai_review.py:275-360:main；scripts/review_eval.py:104-143:main；scripts/self_check.py:51-173:main… |
| `b404f0aef73b38e3` | 脚本与内核共享形状 | scripts/ai_review.py:88-93:_git；src/divergence/demo.py:50-54:_git_or_fail |
| `57f164d4db974a2d` | 脚本与内核共享形状 | scripts/dataset_build.py:101-115:_repo_signals；src/divergence/judge/__init__.py:45-51:_member_windows |
| `fea3d9b4d4f48f71` | 脚本与内核共享形状 | scripts/dataset_build.py:118-132:_last_touch；scripts/dataset_build.py:54-77:_parse_commits；scripts/dataset_build.py:80-98:_distribution… |
| `8ed884b02697e10f` | 脚本与内核共享形状 | scripts/dataset_build.py:135-138:_member_path；scripts/synthetic_eval.py:74-110:_load_member_pool；src/divergence/eval.py:94-100:_size_bucket |
| `4104e05a9b68be58` | 脚本与内核共享形状 | scripts/dataset_build.py:198-239:build；src/divergence/typedecl.py:162-171:build |
| `b933ed414c67af90` | 脚本与内核共享形状 | scripts/dataset_build.py:242-267:main；scripts/eval_sample.py:78-139:main；scripts/synthetic_eval.py:282-307:main… |
| `1323b09440454988` | 脚本与内核共享形状 | scripts/eval_sample.py:20-22:_stratum；src/divergence/render.py:56-57:_esc |
| `142353bba7ec3193` | 脚本与内核共享形状 | scripts/review_eval.py:88-101:render_text；scripts/synthetic_eval.py:270-279:render_text；src/divergence/bench.py:306-322:render_text… |
| `dc66ae071db86bca` | 脚本与内核共享形状 | scripts/synthetic_eval.py:113-139:_resolve_members；src/divergence/algorithms/name_sim/v1.py:41-122:run；src/divergence/algorithms/samename/v1.py:24-67:run… |
| `f6f1cda9952c2ef1` | 脚本与内核共享形状 | scripts/synthetic_eval.py:142-267:run；scripts/synthetic_eval.py:270-279:render_text；src/divergence/bench.py:209-303:run |
| `da77b59f625448a6` | 脚本与内核共享形状 | scripts/synthetic_eval.py:142-267:run；src/divergence/algorithms/fieldset/core.py:588-638:run；src/divergence/bench.py:209-303:run… |
| `22021532b9914bef` | 脚本内部共享形状 | scripts/ai_review.py:117-121:collect_diff；scripts/ai_review.py:96-114:_untracked_diff |
| `0ada3e68619c388c` | 脚本内部共享形状 | scripts/ai_review.py:138-149:read_guidelines；scripts/ai_review.py:154-160:build_messages |
| `80ea45b5972086b0` | 脚本内部共享形状 | scripts/ai_review.py:163-203:parse_findings；scripts/ai_review.py:206-210:filter_findings；scripts/ai_review.py:240-261:render_markdown |
| `f7903eb6b73c0eb9` | 脚本内部共享形状 | scripts/dataset_build.py:164-195:_labels_skeleton；scripts/eval_sample.py:60-75:_skeleton_row |
| `678c9a64dbeee455` | 脚本内部共享形状 | scripts/dataset_build.py:198-239:build；scripts/dataset_build.py:44-51:_signals_for |
| `2ccb55cba1739e4a` | 脚本内部共享形状 | scripts/gate.py:101-106:_run；scripts/gate.py:67-83:changed_files |
| `a2f58ffd6121c0fd` | 脚本内部共享形状 | scripts/gate.py:109-114:run_fast；scripts/gate.py:117-121:run_full；scripts/gate.py:124-136:run_deep |
| `c5e2bed6b59cf964` | 脚本内部共享形状 | scripts/gate.py:139-162:main；scripts/gate.py:86-98:classify |
| `f980f42cb20bdb57` | 脚本内部共享形状 | scripts/review_eval.py:34-48:load_cases；scripts/review_eval.py:51-66:evaluate_case；scripts/review_eval.py:69-85:summarize… |
| `265c118373520d6f` | 评估/基准/渲染/对比工具形状 | src/divergence/algorithms/merge/overlap_v4.py:42-55:_score_position；src/divergence/eval.py:63-70:_score_bucket |
| `4e35b3107e3c7fef` | 评估/基准/渲染/对比工具形状 | src/divergence/bench.py:154-206:_labels；src/divergence/bench.py:306-322:render_text |
| `7a8f4f652fd0e6df` | 评估/基准/渲染/对比工具形状 | src/divergence/bundle.py:19-19:PARAMS；src/divergence/diff.py:18-18:PARAMS |
| `a3a0217da8fb91a9` | 评估/基准/渲染/对比工具形状 | src/divergence/cli.py:286-299:cmd_report；src/divergence/diff.py:169-174:has_action；src/divergence/judge/__init__.py:144-164:state_of… |
| `2fc3fccb076a20a6` | 评估/基准/渲染/对比工具形状 | src/divergence/diff.py:110-166:diff_forks；src/divergence/render.py:13-31:_entry_lines |
| `c261332840102dac` | 评估/基准/渲染/对比工具形状 | src/divergence/diff.py:177-220:render_text；src/divergence/eval.py:213-257:evaluate；src/divergence/eval.py:279-326:render_text… |
| `e65bd10c80e8832c` | 评估/基准/渲染/对比工具形状 | src/divergence/diff.py:92-107:_brief；src/divergence/protocol.py:46-52:count_states |
| `ffd332d6925f5e97` | 评估/基准/渲染/对比工具形状 | src/divergence/eval.py:114-127:_bucket_precision；src/divergence/eval.py:130-143:_precision；src/divergence/eval.py:196-210:_by_origin |
| `bb816f8c01f7ee22` | 评估/基准/渲染/对比工具形状 | src/divergence/eval.py:146-193:_override_stats；src/divergence/eval.py:151-153:_override_stats()._bucket |
| `c6f190875d84feac` | 跨模块同名/工具函数共享形状 | src/divergence/algorithms/contract.py:141-152:validate_candidates；src/divergence/model.py:57-59:cid_of |
| `ebe03b01639a0fa7` | 跨模块同名/工具函数共享形状 | src/divergence/algorithms/merge/overlap_v4.py:65-250:run；src/divergence/cli.py:52-69:_parse_algo_list；src/divergence/cli.py:99-117:_select_candidates… |
| `03f3096694555d72` | 跨模块同名/工具函数共享形状 | src/divergence/cli.py:205-233:cmd_verdict；src/divergence/judge/__init__.py:70-141:validate |
| `8fb2254df584f036` | 跨模块同名/工具函数共享形状 | src/divergence/cli.py:431-459:cmd_eval；src/divergence/store.py:158-171:resolve_snapshot |
| `f8ac614ec3d840a3` | 跨模块同名/工具函数共享形状 | src/divergence/indexfile.py:19-44:iter_documents；src/divergence/pipeline.py:34-40:peak_rss_mb |
| `2a86301d08c5bef7` | 跨模块同名/工具函数共享形状 | src/divergence/judge/run.py:23-42:plan；src/divergence/store.py:84-93:_fresh_ai |
| `a54ca89472fdd730` | 跨模块同名/工具函数共享形状 | src/divergence/params.py:53-60:describe；src/divergence/typedecl.py:148-159:signature_refs；src/divergence/typedecl.py:162-171:build |
| `ca6f8864d593368e` | 适配器/注册表/档案并行 API | src/divergence/adapters/__init__.py:118-148:run_tool；src/divergence/files.py:5-11:read_lines；src/divergence/store.py:30-38:git |
| `5cf39642536898f3` | 适配器/注册表/档案并行 API | src/divergence/adapters/__init__.py:21-21:REGISTRY；src/divergence/algorithms/__init__.py:38-38:REGISTRY |
| `6e99db7e48d0d955` | 适配器/注册表/档案并行 API | src/divergence/adapters/__init__.py:24-26:register；src/divergence/adapters/__init__.py:33-36:get；src/divergence/algorithms/__init__.py:100-114:get… |
| `c68ed81770b5a580` | 适配器/注册表/档案并行 API | src/divergence/adapters/__init__.py:29-30:names；src/divergence/algorithms/__init__.py:96-97:names；src/divergence/profiles.py:161-162:names |
| `fe4d8df2003f2373` | 适配器/注册表/档案并行 API | src/divergence/adapters/__init__.py:33-36:get；src/divergence/algorithms/__init__.py:100-114:get；src/divergence/profiles.py:165-170:get |
| `4de97172989fc7c8` | 适配器/注册表/档案并行 API | src/divergence/adapters/__init__.py:95-104:toolchain_bins；src/divergence/config.py:128-134:env |
| `87b61bb78e29642d` | 适配器/注册表/档案并行 API | src/divergence/adapters/prebuilt.py:31-32:version；src/divergence/doctor.py:16-59:check |
| `24e107ab340deace` | 适配器/注册表/档案并行 API | src/divergence/adapters/scip_python.py:27-33:available；src/divergence/adapters/scip_python.py:35-47:version；src/divergence/adapters/scip_python.py:49-71:build… |
| `3a1c4d14d43b87cc` | 适配器/注册表/档案并行 API | src/divergence/adapters/scip_typescript.py:23-28:available；src/divergence/adapters/scip_typescript.py:30-42:version；src/divergence/adapters/scip_typescript.py:44-66:build |
| `c7fea671643eb6ba` | 适配器/注册表/档案并行 API | src/divergence/algorithms/__init__.py:158-172:describe；src/divergence/params.py:89-90:describe |
| `2cdc0b4e1a3f5119` | 适配器/注册表/档案并行 API | src/divergence/algorithms/__init__.py:59-61:meta；src/divergence/cli.py:345-356:cmd_layers；src/divergence/diff.py:24-34:_algo_list |
| `449d1226e06737cb` | 适配器/注册表/档案并行 API | src/divergence/algorithms/fieldset/core.py:154-299:literal_tokens；src/divergence/profiles.py:113-152:scan_signature |
| `07bede78d05fa2cd` | 适配器/注册表/档案并行 API | src/divergence/profiles.py:161-162:names；src/divergence/profiles.py:165-170:get |

## 止损收口新增（基线 74 → 75）

| key | 归类 | 说明 |
|---|---|---|
| `5a1023b556c50e95` | 评估/基准/渲染/对比工具形状 | `overlap_v5.py:67-271:run` 与 `eval.py:82-91:_layer_class` 仅共享通用循环/分层形状；接受为非业务规则分叉。另 3 条因 `overlap_v5`/`provider.complete_meta` 行号/路径更新已重新绑定（无真实行为分叉）；`scripts/judge_calib.py` 加入 self-check exclude 防止脚本噪声增长。 |


## R1 实验新增（基线 75 → 80；opt-in 实验代码归类）

| key | 归类 | 说明 |
|---|---|---|
| `16f5aff3e80899b5` | 实验算法副本 | overlap_lab `_DEFAULTS` vs overlap_v5 `_DEFAULTS`（实验 merge 参数表，非业务规则分叉） |
| `402a54141365bf0a` | 实验算法副本 | fieldset_lab `_BASE` vs fieldset@4 `_BASE`（实验层参数表） |
| `628185127f1fc2fd` | 实验算法副本 | overlap_lab / overlap_v5 `_MIN_GROUPS_FOR_PERCENTILE` |
| `6b7ba0fe5dcd69e6` | 实验算法副本 | overlap_lab / overlap_v5 `_ratio` 辅助函数 |
| `bd76e113fbfbc959` | 工具/辅助形状 | name_sim@2 `_anchors` / `_unit_info`（同一模块辅助函数） |
| `d89bcbfed4ff8149` | 工具/辅助形状 | name_sim@2 `_shape_sim` / model.group_key（无共享 rule 特征） |

另有 4 条 changed（行号/路径因新增实验文件/name_sim@2 重排）已重绑基线；removed 1 条为 name_sim@1 旧实现（v2 取代）。均无「同规则不同行为」。
