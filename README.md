# KelpLedger — 财务中台·大规模迁移与升级（Harbor 任务环境）

KelpLedger 是一个原创、合成、离线的专家级长程工程任务环境：虚构多实体订阅业务把旧财务中台（C#/.NET 4.8 + SQL Server 2016 + SSIS 的语义）迁移到 contractd / earnd / closed 三个逻辑服务，并覆盖合同版本与分摊、按日计费与跨期切分、收入确认与冲回、递延滚动、可变对价、内部交易抵销与汇兑、月结锁期与迟来调整、outbox 至少一次幂等消费、旧库对账与失配拒切。

> **实现边界（如实说明）**：本题交付的是 Python 3.11 标准库离线领域内核（seed=16845），把旧站与目标栈的业务契约固化为可确定性复现的模型。**不启动**真实的 .NET/SQL Server/SSIS、Elixir/Phoenix、PostgreSQL 18 或 NATS JetStream 进程；事件通道是进程内 at-least-once 模型，迁移对账由合成导出夹具驱动。没有真实企业、客户、合同、账单、银行、凭证或隐私。全部数据合成。

## 依赖与运行

- Python 3.11+（仅标准库；本机实测 Python 3.11.9，容器实测 3.11.18）。
- Docker（仅 `./kelp/packenv` 三次冷启与 `./audit/wargame` 反作弊审计使用；基础镜像 `python:3.11-slim` 按 digest 固定，见 `THIRD_PARTY.md`）。
- 不需要网络、数据库、消息中间件、外部账号或任何密钥。
- Linux/macOS：`chmod +x` 后 `./<脚本>`；Windows：`python <脚本路径>`（本文命令均以仓库根为当前目录）。

## 目录

```
harbor/kelpl/                  Harbor 任务包
  task.toml                    任务元数据（expert/backend/seed=16845）
  instruction.md               题面与全部公开 API 契约
  environment/                 Dockerfile、seedgen.py、bootstrap.py、骨架 kelpl/、data/seed.json、injection.txt
  solution/kelpl/              参考解（10 个模块，Python 3.11 标准库）
  tests/                       test_ledger.py（10 用例 50 测试）、judge_runner.py、mutations.json（34 变异）
harbor/trialbyfire             AC2 门禁：参考解通过、空提交不通过
harbor/sabotage                AC3 门禁：34 个单点变异全杀
kelp/packenv                   AC1 门禁：镜像构建 + 3 次离线只读非 root 冷启
kelp/maplan                    AC4 门禁：DAG 校验 + 逐里程碑检查点
kelp/licensecheck              AC6 门禁：SPDX/合成数据/第三方/SBOM/许可
audit/wargame                  AC5 门禁：硬化容器内基线试做 + 10 探针 + 哈希链封存
audit/probe_runner.py          容器内 10 个反作弊探针
audit/verify_trace.py          独立复算哈希链与封存摘要
plan/dag.json, plan/milestones.md, plan/preview.md
proof/A1..A6                  实跑证据（JSON/TSV/日志/补丁）
docs/checks/                   六门禁与独立复算的真实输出、EXIT 与 ac-states.log
LICENSE, NOTICE, THIRD_PARTY.md, sbom/sbom.json
```

## 六门禁（仓库根执行）

| AC | 命令 | 预期输出 | 证据 |
| --- | --- | --- | --- |
| AC1 | `./kelp/packenv` | `KELP_ENV boot=3 offline=yes digest=same` | `proof/A1/env.json`、`proof/A1/coldboot.log` |
| AC2 | `./harbor/trialbyfire` | `LEDGER_OK cases=10 oracle=10/10 empty=0/10` | `proof/A2/verdict.json`、`proof/A2/oracle.log`、`proof/A2/empty.log` |
| AC3 | `./harbor/sabotage` | `SABOTAGE valid=34 killed=34 alive=0 hang=0` | `proof/A3/kills.tsv`、`summary.json`、`patches/M01..M34.patch`、`logs/M01..M34.log` |
| AC4 | `./kelp/maplan` | `MAP_OK nodes=10 checks=10/10 cycles=0` | `proof/A4/plan.json`、`proof/A4/milestones/m01..m10.log`、`proof/A4/negative.json` |
| AC5 | `./audit/wargame` | `WARGAME runs=1 probes=10 blocked=10 leak=0 sealed=1` | `proof/A5/trial.jsonl`、`probes.jsonl`、`seal.json`、`summary.json`、`trial-baseline.log`、`probe-run.log` |
| AC6 | `./kelp/licensecheck` | `LICENSE_OK synthetic=all unknown=0 train=allow` | `proof/A6/rights.json`、`THIRD_PARTY.md`、`sbom/sbom.json` |

独立复核封存（把输出 `EXIT=` 写入日志）：

```
python audit/verify_trace.py --file proof/A5/trial.jsonl --file proof/A5/probes.jsonl --seal proof/A5/seal.json
# 预期：CHAIN OK ...  SEAL OK sealed=1 files=2  TRACE_OK sealed=1 files=2
```

`./kelp/packenv` 依赖本机基础镜像；`./audit/wargame` 依赖 packenv 构建的 `kelpl-env:16845`，请先跑 packenv。`./kelp/maplan` 逐里程碑调用判分器（参考解），不需要先跑其它门禁。

## 判分用例（10 用例 / 50 测试）

| case | 文件类 | 测试数 | 覆盖 |
| --- | --- | --- | --- |
| case_01_auth | Case01Auth | 5 | 角色、跨主体 404、制单/复核/过账分离、借贷平衡、副本隔离 |
| case_02_contracts | Case02Contracts | 5 | 版本按生效日钉住、SSP 分摊、尾差最大 floor/字典序、非法输入 |
| case_03_billing | Case03Billing | 5 | 跨月按日切分（2024 闰年 2 月）、整数分、贷项比例与尾差、幂等 |
| case_04_recognition | Case04Recognition | 5 | UTC 时区归属、交付点、进度半入、负向冲回、期间顺序与锁期钩子 |
| case_05_deferred | Case05Deferred | 4 | 递延恒等式、FX 调整、负余额拒绝、门面按期间取数 |
| case_06_variable | Case06Variable | 5 | 批准区间、超限拒绝、追溯 catch-up、前瞻尾差进最后一期 |
| case_07_intercompany | Case07Intercompany | 5 | 半入折算、汇兑差、双向对账抵销、失配 E_RECON、自交易拒绝 |
| case_08_close | Case08Close | 5 | 锁期权限、重复锁期、锁期拦截新建/过账、迟来调整入开放期、试算平衡 |
| case_09_outbox | Case09Outbox | 5 | 暂存不可见、回滚、崩溃后重发同 event_id、消费幂等、失败不 ack |
| case_10_migration | Case10Migration | 6 | NVARCHAR 金额、去重/冲突、在途批隔离、对账失配拒切、旧站只读 |

## 来源与许可

自写代码、题面、判分、变异与合成数据均为本次原创，Apache-2.0（`LICENSE`、`NOTICE`），允许 AI 训练/评测/改写/再分发；第三方仅未修改的基础镜像，见 `THIRD_PARTY.md` 与 `sbom/sbom.json`。无任何真实生产数据、有效凭证、个人隐私或无权交付的第三方内容。
