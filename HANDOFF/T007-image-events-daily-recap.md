# T007 本机图片时空事件与每日 Recap

用户授权：合入 main、保留 FFmpeg/OCR 修复；实现图片 30 分钟时空事件及每日 Recap；小验证通过后启动完整图片建库与评测，无需再次询问启动。原暂停 487/人物 QA 不恢复。

日期 2026-11-24。分支 codex/image-events-daily-recap；main 合并 240208ec（upstream/main 8c209ebc），FFmpeg/OCR 修复 5c9c9dc8。旧 stash 和 data/experiments/main-update-20261123 备份保留。

代码完成：时空分组（30分钟、固定200米、总跨度120分钟）、事件来源、持久化 Recap/调用审计、分批模型输入、CAS/代次/隔离保护、恢复 worker、API 和 QA 补充。默认开关不影响旧服务，本次实验显式启用。详见 docs/benchmarks/atm_image_events_recap_20261124.md。

验证：新增专项14、相关回归152，共166通过；5个新增模块strict mypy通过。主干旧工具投影11个测试断言及3个既有mypy问题仍在，报告有基线复现，不要宣称全量CI通过。

真实小测 completed：20261124-101408-atm-image-events-small-current-214fd8，5图5观察2事件2Recap，来源1/4正确，integrity ok/FK0。1题牙科日期GT命中，平台ATM式QS1/1，partial沿用现有scope_mismatch；不能认为1题代表全库质量。

实验根 data/experiments/atm-image-events-20261124。small_acceptance.json accepted=true。full数据包3759照片、image-main581题、image-hard17题；已知坏引用500f1059...排除，所有副本校验哈希。ATM原始资料不改。

完整运行已提交（代码71a9c5b5）：main run=20261124-103412-atm-image-events-full-current-4323e6，控制器PID92166，scope读full_status.json。首次f08645因开发目录无build-info而版本校验失败，0资产，已保留审计；重启仅新8195/8775，使用release-d7dcc09e+build-info.json不可变代码与config-full隔离配置，不绕过校验。核对 run_full.py 的 full_status.json 及真实 run.json，不把pending当完成。独立 API8195/PhotoBench8775，memory-full/results-full；先主集full再Hard reuse同scope。不要覆盖已存在full_status.json或重复启动。低磁盘3GiB控制器会请求取消并blocked。启动后将实际runID补到报告和此处。

运行中旧8191/8192/8193、8772/8773以及远端100/153都不切换。新小测8194/8774保留；模型8100、BGE8101、CLIP8103共用本机端点。语音8107未运行，只记录，不影响本次纯图片与文字QA。只models/geo资源共享，业务存储独立。
