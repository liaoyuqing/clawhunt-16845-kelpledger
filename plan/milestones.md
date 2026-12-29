# 里程碑拆解与检查点（KelpLedger / 16845）

账务迁移为主线，配套收入确认升级。10 个里程碑均映射到可执行检查点，判分入口统一为 `harbor/kelpl/tests/judge_runner.py`（10 个业务用例、50 个断言测试）；每个检查点真实运行并写入 `proof/A4/milestones/mXX.log`。`kelp/maplan` 读取 `plan/dag.json`，校验缺项/环，按拓扑序执行全部检查点并输出 `MAP_OK nodes=10 checks=10/10 cycles=0`。

## 依赖图（箭头：前置 → 后续）

```
m01 旧站冻结 → m02 权限职责分离 → m03 合同版本与分摊 → m04 按日计费与贷项 → m05 收入确认
m01 → m03
m05 → m06 递延滚动 → m07 可变对价 → m08 内部交易与汇兑 → m09 月结与事件幂等 → m10 迁移割接
m02 → m09
m01 → m10
```

最长链：m01→m02→m03→m04→m05→m06→m07→m08→m09→m10（10 节点）。

## 检查点一览

| 里程碑 | 能力/产物 | 依赖 | 验证命令（仓库根） | 通过线 | 证据 |
| --- | --- | --- | --- | --- | --- |
| M01 旧站冻结 | 合成基线 seed=16845、旧站只读导出、seed 重放 | — | `python harbor/kelpl/environment/bootstrap.py --check` | exit=0，`seed_replay_equal=true`、`synthetic=true` | `proof/A4/milestones/m01.log`、`proof/A1/env.json` |
| M02 权限与职责分离 | 法人隔离、跨主体 404、制单/复核/过账分离、借贷平衡 | M01 | `python harbor/kelpl/tests/judge_runner.py --solution harbor/kelpl/solution --case case_01_auth` | case PASS，exit=0 | `proof/A4/milestones/m02.log` |
| M03 合同版本与分摊 | 版本按生效日钉住、SSP 比例、尾差规则 | M01,M02 | `... --case case_02_contracts` | case PASS，exit=0 | `proof/A4/milestones/m03.log` |
| M04 计费与贷项 | 跨 UTC 月按日切分、整数分、贷项重算、幂等 | M03 | `... --case case_03_billing` | case PASS，exit=0 | `proof/A4/milestones/m04.log` |
| M05 收入确认 | 进度/交付点、UTC 边界、调整与冲回、期间顺序 | M04 | `... --case case_04_recognition` | case PASS，exit=0 | `proof/A4/milestones/m05.log` |
| M06 递延滚动 | 期初+账单-确认+折算差、负余额拒 | M05 | `... --case case_05_deferred` | case PASS，exit=0 | `proof/A4/milestones/m06.log` |
| M07 可变对价 | 批准区间、超限拒、追溯/前瞻修订、尾差 | M06 | `... --case case_06_variable` | case PASS，exit=0 | `proof/A4/milestones/m07.log` |
| M08 内部交易与汇兑 | 标记、双向对账抵销、锁定汇率、汇兑差 | M07 | `... --case case_07_intercompany` | case PASS，exit=0 | `proof/A4/milestones/m08.log` |
| M09 月结与事件幂等 | 锁期、迟来调整、试算平衡、outbox 至少一次、消费去重 | M02,M08 | `... --case case_08_close,case_09_outbox` | 两个 case PASS，exit=0 | `proof/A4/milestones/m09.log` |
| M10 迁移割接 | NVARCHAR 金额、重复账单、在途批、逐主体期间对账拒切、旧站只读 | M01,M09 | `... --case case_10_migration` | case PASS，exit=0 | `proof/A4/milestones/m10.log` |

说明：上表 `...` 均省略 `python harbor/kelpl/tests/judge_runner.py --solution harbor/kelpl/solution` 前缀。对账差异可定位：M10 的 `reconciliation` 逐 `E|YYYY-MM` 给出 loaded/expected/status；任一失配使 `cutover_state=refused`。

## 记录字段

`proof/A4/plan.json` 逐节点记录 `started_utc`、`elapsed_ms`、`wait_ms`、`token_count`（本地评测运行不暴露模型 token，按实记 null，不编造）、`exit_code`、`passed`、日志 `sha256`；`audit` 试做记录另见 `proof/A5/trial.jsonl`。
