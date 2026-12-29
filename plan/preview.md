# 拆解预览与首个里程碑样例（M01 旧站冻结）

对应买方消息「中标后当天先交拆解预览与首个里程碑样例确认」；本轮交付已把预览与样例纳入同一仓库，可独立复核。

## 1) 方向确认

- 侧重点：**对账迁移**为主线（旧站冻结→合同/账单迁移装载→逐主体期间对账→失配拒切→旧站只读），**报表升级**为配套（收入确认、递延滚动、可变对价、内部抵销/汇兑、月结试算）。接口版本切换不在本题范围（逻辑服务契约以 `instruction.md` 固定）。
- 任务说明：`harbor/kelpl/instruction.md`；环境：`harbor/kelpl/environment/`；参考解：`harbor/kelpl/solution/`；判分：`harbor/kelpl/tests/`。
- 10 节点里程碑与依赖图：`plan/dag.json`、`plan/milestones.md`；检查点实跑结果：`proof/A4/plan.json`。

## 2) 首个里程碑样例：M01 旧站冻结

- 输入/样例文件：`harbor/kelpl/environment/data/seed.json` 的 `legacy_export`（虚构 SQL Server 2016/SSIS 夜批导出：NVARCHAR 金额、带空白主体、重复账单、在途批、按主体期间试算余额），全部由 seed=16845 确定性生成。
- 通过条件：`bootstrap.py --check` 输出 JSON 中 `seed_replay_equal=true` 且 `synthetic=true`；容器冷启三次摘要一致、断网、只读、非 root。
- 验证命令：`python harbor/kelpl/environment/bootstrap.py --check`；`./kelp/packenv`。
- 实测：`proof/A4/milestones/m01.log`（EXIT=0）；`proof/A1/env.json`（`KELP_ENV boot=3 offline=yes digest=same`）。
- 样例含义：后续里程碑依赖该冻结基线；M10 迁移中任一 `E|YYYY-MM` 对账失配即 `cutover_state=refused`，旧站任何写操作固定 `E_LEGACY_READ_ONLY`（case_10_migration 断言）。

## 3) 后续依赖

m01→m02 权限→m03 合同→m04 计费→m05 确认→m06 递延→m07 可变对价→m08 内部抵销/汇兑→m09 月结与 outbox→m10 迁移割接；另有 m01→m03、m02→m09、m01→m10 的跨域前置边。每段在 `plan/dag.json` 绑定了命令、通过线与证据路径。
