# T007 本机图片时空事件与每日 Recap

用户授权：合入 main、保留 FFmpeg/OCR 修复；实现图片 30 分钟时空事件及每日 Recap；小验证通过后启动完整图片建库与评测，无需再次询问启动。原暂停 487/人物 QA 不恢复。

日期 2026-11-24。分支 codex/image-events-daily-recap；main 合并 240208ec（upstream/main 8c209ebc），FFmpeg/OCR 修复 5c9c9dc8。旧 stash 和 data/experiments/main-update-20261123 备份保留。

代码完成：时空分组（30分钟、固定200米、总跨度120分钟）、事件来源、持久化 Recap/调用审计、分批模型输入、CAS/代次/隔离保护、恢复 worker、API 和 QA 补充。默认开关不影响旧服务，本次实验显式启用。详见 docs/benchmarks/atm_image_events_recap_20261124.md。

验证：新增专项14、相关回归152，共166通过；5个新增模块strict mypy通过。主干旧工具投影11个测试断言及3个既有mypy问题仍在，报告有基线复现，不要宣称全量CI通过。

真实小测 completed：20261124-101408-atm-image-events-small-current-214fd8，5图5观察2事件2Recap，来源1/4正确，integrity ok/FK0。1题牙科日期GT命中，平台ATM式QS1/1，partial沿用现有scope_mismatch；不能认为1题代表全库质量。

实验根 data/experiments/atm-image-events-20261124。small_acceptance.json accepted=true。full数据包3759照片、image-main581题、image-hard17题；已知坏引用500f1059...排除，所有副本校验哈希。ATM原始资料不改。

完整运行已提交（代码71a9c5b5）：main run=20261124-103412-atm-image-events-full-current-4323e6，控制器PID92166，scope读full_status.json。首次f08645因开发目录无build-info而版本校验失败，0资产，已保留审计；重启仅新8195/8775，使用release-d7dcc09e+build-info.json不可变代码与config-full隔离配置，不绕过校验。核对 run_full.py 的 full_status.json 及真实 run.json，不把pending当完成。独立 API8195/PhotoBench8775，memory-full/results-full；先主集full再Hard reuse同scope。不要覆盖已存在full_status.json或重复启动。低磁盘3GiB控制器会请求取消并blocked。启动后将实际runID补到报告和此处。

运行中旧8191/8192/8193、8772/8773以及远端100/153都不切换。新小测8194/8774保留；模型8100、BGE8101、CLIP8103共用本机端点。语音8107未运行，只记录，不影响本次纯图片与文字QA。只models/geo资源共享，业务存储独立。

## 2026-11-26 修复与补跑（活动中，勿重启）

用户明确授权修复daily recap generation incomplete并补跑。修复提交10edf3b9：JSON Schema、明确title/summary文本兼容、有界格式重试；finalize/recover保留已完成事件摘要revision。专项及事件/流水线/路由回归通过；真实原始失败证据schema调用通过（6.57秒）。

已停止并更新本次空闲8195/8775，其他服务不动。代码副本release-10edf3b9，配置config-full.product_build_revision同步。数据库备份before-recap-repair-20261126.db（684MB），失败73条快照recap-failed-jobs-before-repair.json，原失败run不覆盖，调用审计保留。只将失败73条任务generation+1并重置尝试数；552条完成任务不动。

首次finalize空asset_ids被安全校验拒绝，已保留recovery_status-checkpoint-rejected.json；现使用原run.pipeline_asset_ids全部3759条，通过run_recovery_continue.py控制器PID46476持续执行真实/pipeline/finalize。不要再次重排或启动新的finalize，不要重启活动API。原repair worker仍在，advisory lock保证与finalize不重复模型调用。

进度读recovery_status.json/full_status.json及SQLite daily_recaps。最近554/625已完成（修复后2条），70pending/1running，暂无新失败。大日期需多次分批调用，不把多次daily_recap_calls误当同一任务重复执行。完成625后控制器验证FK、integrity及来源数量、GET有效Recap，再启动581题reuse QA，成功后17题Hard复用同scope。

repair-source-invariants.json已核验assets3759、observations3759、face_instances753全行哈希与备份完全一致。不得恢复旧487人物QA。原full失败记录4323e6仍保留；新QA run尚未创建，创建后读recovery_status.json.main_run_id，不误报QA已开始。

### 2026-11-26 QA恢复

14:45核625/625Recap完成，finalize无failures，但直接reuse遭400 selected scope has an incomplete build。使用已有resume API finish_incomplete_build=true+product_build_revision=10edf3b9，经原3759检查点恢复构建状态。新run=20261126-144903-atm-image-events-full-current-resume-afa725，原scope不变，当前pipeline_processing校验后自动QA。

新增最小修复：reuse只检查同scope最新构建记录；新成功恢复可以替代旧incomplete，新incomplete仍不得回退旧ready。92项suites测试通过。活动8775暂不切换，补丁待该主集运行完成且API空闲后部署到独立代码副本，只重启PhotoBench，再起17题Hard。原产品8195继续10edf3b9。旧RunStore.load_entry协议mypy报错仍存在，与本次修改无关。

复用状态修复提交1694374c，92项suites测试通过；不在活动运行中部署。watch_qa_then_hard.py控制器PID67301跟随主集resume-afa725，实时同步qa_continuation_status.json/full_status.json/recovery_status.json。主集结束且GET active-work.work为空后，仅重启PhotoBench8775到release-1694374c，再起17题Hard，产品API8195维持10edf3b9。不要重复启动此监控或误停产品API。最近主集pipeline_processing stage=finalizing，3759 processed、0pending/failed，625Recap完成，尚无QA答卷。进入qa_eval后再向用户确认已实际答题。

15点续：发现参与者刷新增加events.revision导致625个Recap仅因无关版本号变化重新排队。逐日对比备份与当前持久证据，625/625除event_revision外的所有字段完全相等。对pending中的592条，使用06:28UTC前（首次625/625已校验完成）的原最终模型调用审计，经严格当前完整fingerprint/暂停状态/任务CAS校验恢复，日志recap-verified-audit-restoration.json；未覆盖running任务。625条已全部完成，主集resume-afa725已实际进入qa_eval，无fatal_error。

后续源代码补齐：Recap证据哈希只忽略未被模型使用的通用event_revision；保留scope代次、paused、全部来源、观察revision及事件标题/摘要/类型等实际内容。兼容旧哈希的完整evidence_json比较，无内容变化时不重新调用模型。内容变化仍失效。专项22项通过。这个后续产品补丁未在活动QA期间热部署；当前API10edf3b9使用严格旧哈希和经过审计恢复的当前有效625条，勿切服务。
