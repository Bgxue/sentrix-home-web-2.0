# ATM 图片时空事件与每日 Recap：实现及验证

日期：2026-11-24，分支 `codex/image-events-daily-recap`。基于 upstream/main 8c209ebc 合并结果 240208ec；此前 FFmpeg 末帧恢复和 OCR 有界重试保留在 5c9c9dc8。

## 范围与策略

仅图片：3759 张原图，主集 581 题、Hard 17 题。主集原始纯图片题 582 题，排除已有坏媒体引用的 500f1059-8d20-4bd7-be43-32ef39bee511。不是含视频和邮件的官方 1013 题全量成绩；487 题旧任务不恢复。

独立照片按相邻时间不超过 30 分钟、距离固定首张参考点不超过 200 米、总跨度不超过 120 分钟归事件。同一 scope 才可归并；时区偏移分组，未知偏移不与已知偏移混算。没有拍摄时间或 GPS 时保守创建独立事件。视频及派生帧仍用原策略。人工纠正的事件不接纳自动追加。不会主动重分组历史事件。

事件持有明确的 asset/observation 成员及来源元数据；复用现有事件总结器生成标题、类型、活动和摘要。成员新增会使自动总结待刷新。当前为按导入顺序在线归组，乱序和边界样本可能得到不同分组；不是全库最优离线聚类。

每日 Recap 按拍摄当地日期，从当前可读的独立照片观察汇总。保存完整来源、观察/事件 revision、scope generation 和证据哈希；模型不使用旧 Recap 作为事实输入。大日分批汇总再合并，完整来源保存在数据库，单份超预算证据会明确失败而不是静默截断。无 Caption 不调用模型生成虚假回顾。没有拍摄日期的素材不能归入某天。

Recap 本身是派生信息，不保证模型每个细节都正确。问答工具在原有召回候选上附加对应日期的有效 Recap，原候选不裁剪、不降低召回范围；内部保留来源 ID，模型侧使用候选 handle。没有新增 Recap 向量或专门前端页面。

## 代码与持久化

- `domain/memories/spacetime.py`：时空准入规则。
- `infrastructure/persistence/repositories/photo_events.py`：事务内归组、来源清单、重复归属幂等。
- `0041_daily_recaps.sql`：daily_recaps、daily_recap_calls；无指向可删除源记录的外键。
- `repositories/daily_recaps.py`：队列、代次、租约/重试、CAS 发布、读侧证据哈希校验。
- `application/memories/daily_recaps.py`：有界输入、分批模型汇总；保留 prompt、原始输出、tokens 与耗时。
- `bootstrap/recap_wiring.py`、`main.py`：scope 后处理与崩溃任务恢复 worker。
- `bootstrap/import_wiring.py`、`api/routes/timeline.py`：两条实际建库链路接入。
- `assistant/tools.py`、`bootstrap/assistant_wiring.py`：检索结果补充 Recap。
- `photobench/config.py`：API 自动重启时保留新开关，避免测评中切回旧策略。

启用变量：`SENTRIX_IMAGE_EVENT_STRATEGY=spacetime`、`SENTRIX_IMAGE_EVENT_GAP_MINUTES=30`、`SENTRIX_IMAGE_EVENT_RADIUS_M=200`、`SENTRIX_IMAGE_EVENT_MAX_SPAN_MINUTES=120`、`SENTRIX_DAILY_RECAPS_ENABLED=true`。默认仍 legacy/关闭，用于保护旧运行；本次实验全部显式开启。

API：`GET /api/v1/timeline/recaps?scope_id=...&limit=31`，只交付当前仍有效的 completed 记录。证据修订、隔离、删除或 scope 代次改变后，旧记录不会作为有效结果返回。发布使用 SQLite 事务及证据快照比较；重复请求不重复调用已完成模型，失败最多 3 次，运行租约 10 分钟。删除暂停期禁止发布。更新后的重建由后处理重新排队，不改删除生命周期。

## 隔离与数据保护

根目录：`data/experiments/atm-image-events-20261124/`。

- 数据集：`datasets/atm-image-events-small` 与 `datasets/atm-image-events-full`。
- 小测：`memory-small/{sentrix.db,qdrant,media,previews}`；API 8194、PhotoBench 8774。
- 全量：`memory-full/{sentrix.db,qdrant,media,previews}`；API 8195、PhotoBench 8775。
- 仅 models、geo 复用模型/地理资源；业务库、索引、文件与答卷各自独立。
- 原图逐文件复制并核验 SHA256，不改 EXIF；ATM 地点缓存通过 source-metadata.jsonl 导入，未将 QA/答案注入产品记忆。
- `audit/copy-hashes.json` 与 `audit/validation.json` 保留所有副本及题目引用校验。
- 不连接或部署远端服务器。没有恢复原来暂停的 487/人物 QA。

## 自动化与真实小测

新增专项测试 14 项通过，事件/迁移/删除/撤证/重建回归 152 项通过，共 166 项。新 5 个实现模块 strict mypy 通过，改动 Python 文件 ruff 通过。

额外运行旧 AssistantToolbox 全文件时有 11 项旧断言失败：main 已经精简第一页模型投影，旧测试仍要求 total/result_set_id/can_inspect/scene_hint 等。使用合并提交 240208ec 的原始 _page_outcome 复测 total、scene_hint 两项，同样失败，属于既有契约/测试不同步，未为本次通过而恢复旧投影。扩大 mypy 还报告既有 ImportJobRepository 两个缺失协议方法与 main 的未标注 build_import_executor；本次新增模块无类型错误。不宣称仓库全量 CI 通过。

真实小测运行：`20261124-101408-atm-image-events-small-current-214fd8`，状态 completed。

| 检查 | 结果 |
|---|---|
| 独立照片 / 有 Caption 的观察 | 5 / 5 |
| 事件 | 2，成员分别 1 与 4 |
| 当日 Recap | 2 / 2 completed，全部来源可追踪 |
| SQLite integrity / foreign_key_check | ok / 0 条 |
| SQLite memory_vectors / text_vectors | 8 / 12 |
| 原图内容 | 5 张原始 SHA256 保持 |
| 1 道牙科日期 QA | 正确交付 GT 图片，日期与 GT 2022-09-06 一致 |
| 图片交付 precision / recall | 1 / 1，仅 1 题，不代表全库指标 |
| 平台 ATM 式 QS | 1 / 1，豆包 seed-2.1-lite，非官方评分器 |

实例：4 张米兰照片（11:43:28 至 11:56:26）归为“米兰学术展览参观”；另一张剑桥牙科账单不混入。两个 Recap 分别保留 4 份和 1 份图片/观察来源。

| 小测阶段 | 墙钟秒 |
|---|---:|
| 模型/产品准备 | 34.944 |
| 图片导入 | 1.000 |
| 流水线总计 | 440.601 |
| 事件总结 | 18.592 |
| 每日 Recap | 26.566 |
| 其中两次 Recap 模型请求 | 7.992 / 18.516 |
| 记忆图 | 0.122 |
| 家庭关系 | 4.187 |
| 人物画像 | 0.010 |
| QA + 评分阶段 | 146.900 |

阶段有包含关系，不能把所有行相加当总耗时。并行 source_memory_prepare 的累计值不等于墙钟时间。原始阶段/模型记录见 small_acceptance.json、run.json、daily_recap_calls。

问答仍是 partial/answered_with_gap：现有任务绑定器报告 scope_mismatch，日期需求虽然已经满足，部分结构化绑定仍未收敛。本轮按此前用户要求不处理 Agent partial。回答把拍摄时刻描述成就诊时刻也仍需谨慎，不能据此宣称时刻精度正确。本次通过条件是来源隔离、归组/Recap 有效、日期与目标媒体正确，不是所有自动推断都已得到人工核验。

## 完整运行与恢复

首次完整启动 f08645 在模型/产品版本校验阶段失败，尚未导入任何图片。原因是开发目录没有 build-info.json；产品只读取构建清单，不读取 SENTRIX_BUILD_REVISION 环境变量，而 PhotoBench 已预期具体提交号。保留失败 run 及 full_status-attempt1-version-mismatch.json，没有绕过校验。

修正方式：从 d7dcc09e 已提交代码导出独立 release-d7dcc09e，生成真实构建清单，产品和 PhotoBench 使用同一代码副本与 PYTHONPATH。配置也独立复制到 config-full（凭据文件600），明确 split_text_image、模型地址和产品地址。只重启本次8195/8775，不改旧服务或主工作区构建版本。后续主工作区修改不影响这份运行代码。


小测验收记录：`small_acceptance.json`，accepted=true。业务代码提交 `71a9c5b5`；完整运行使用包含该代码及报告的不可变代码副本 `release-d7dcc09e`。

已通过真实 API 提交完整主集任务：`20261124-103412-atm-image-events-full-current-4323e6`，`scope=PhotoBench-20261124-103437-atm-image-events-full-current`。入口 http://127.0.0.1:8775 。已实测 model_deploy=done，gamma_sync.ok=true，产品报告构建版本 d7dcc09e，与预期一致；随后进入 photo_import。真实小测 trace 中也已确认 daily_recaps 进入检索结果和模型可见投影。这是正在进行的运行，不是最终成绩。完整运行控制器为 `run_full.py`；先 full 建库并测 image-main，成功后 image-hard 使用同一 scope 执行 reuse，不重复建库。各 run ID、阶段与当前进度持久化到 `full_status.json`，答卷保存在 results-full。启动和状态以该文件及服务实际活动为准，不把排队当完成。

每 30 秒检查任务和磁盘；可用空间低于 3 GiB 时请求取消并持久化 blocked，不擅自删除旧数据。不凭终端进程存在推断任务健康。失败后保留数据库、检查点与错误，禁止重复启动控制器覆盖同一状态。

限制：没有做整库重分组、周/月回顾或新前端；大相册耗时和最终召回待完整运行产出。时空相近仅是事件候选规则，不保证真实语义事件一定相同。所有推断仍以可追踪的原始观察为依据，质量需人工抽查。

## 2026-11-26 Recap 格式失败修复与补跑

原完整任务因每日 Recap 未全部成功返回409：3759素材/3759观察已保存，1838事件，625个日期中552完成、73失败；失败均为输出格式错误，达到原3次上限。失败记录和原始模型输出保留，不覆盖原失败答卷。

修复：优先复用 StructuredChatModel 的 JSON Schema 约束；只兼容明确的两字段 title:/summary: 文本，不猜补任意损坏JSON。格式无效或截断时基于相同原始证据进行一次有界再生成，调用逐次留痕。恢复最终后处理时保留已完成事件摘要及revision，避免1838个事件重写后使552个已完成Recap全部失效。正常主动事件总结仍可重新执行。

补跑只重排失败Recap：先备份数据库与73行任务快照，递增任务代次后重置重试额度；原调用审计不删除。调用真实pipeline/finalize补齐后处理，验证625项当前有效、源记录不变及数据库完整性，随后同scope进行581题QA和17题Hard，不重新处理3759张图片。

修复提交10edf3b9已部署到独立release-10edf3b9；真实失败证据使用schema生成验证通过（6.57秒）。补跑控制器run_recovery_continue.py正在使用原pipeline_asset_ids执行finalize，尚未启动新QA。恢复最初空检查点被安全拒绝，已按原3759项检查点重试，没有移除校验。最近554/625完成，70pending/1running，无新失败。大日期有多批次请求。

原库备份before-recap-repair-20261126.db，任务快照与调用审计保留；repair-source-invariants.json验证3759资产、3759观察、753人脸实例的全行哈希与备份一致。实时状态与后续QA ID见recovery_status.json。此处记录启动和已核验进度，不代表补跑已经全部完成。

### QA接续修复

直接reuse的400由旧scope_build=incomplete历史记录触发。通过已有resume finish_incomplete_build安全恢复检查点，随后发现参与者刷新只增加event_revision，触发整批Recap过期。625天完整证据对比证明除该版本号外全部字段一致。592条pending结果按已有最终调用审计恢复，逐条通过当前完整证据fingerprint、scope暂停和任务CAS检查；running任务不覆盖，恢复明细持久化。恢复后625/625完成，run 20261126-144903-atm-image-events-full-current-resume-afa725已进入qa_eval，581题主集；不是重新导入图片。

代码修复一：1694374c的复用逻辑选择同scope最新构建记录，保留最新incomplete和嵌入不匹配的拒绝规则，92项测试通过；活动主集期间不更新PhotoBench，待空闲后再部署并启动Hard。

代码修复二：Recap按实际输入内容判断变更，忽略通用event_revision但保留完整来源、观察revision、scope代次与事件实际文本；兼容旧哈希证据比较。22项专项通过。该后续产品补丁未热部署到当前QA，当前API仍使用原严格fingerprint。
