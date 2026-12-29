# KelpLedger — 财务中台·大规模迁移与升级（Harbor 任务说明）

## 1. 背景与目标

KelpLedger 是一家虚构的多实体订阅业务公司。旧财务中台由 C#/.NET 4.8、SQL Server 2016 与 SSIS 夜批组成；新中台按 contractd（合同）、earnd（收入确认）、closed（总账与月结）三个逻辑服务拆分，并带一个 NATS JetStream 风格的至少一次事件通道。

你的任务：在给定骨架上实现新中台的领域内核，使旧库迁移、合同分摊、按日计费、收入确认、递延收入、可变对价、内部交易抵销与汇兑、月结锁期、事件 outbox 幂等消费全部正确，并能按主体与期间对账。

本练习提供的是确定性 Python 3.11 标准库内核（无第三方包、无网络、无数据库进程）。contractd/earnd/closed 是逻辑服务；旧站与 SSIS 的行为通过合成导出夹具（`data/seed.json`）驱动；事件通道是进程内 at-least-once 模型。所有企业、合同、账单、汇率均为 seed=16845 的合成数据。

## 2. 包结构与交付形态

- 候选实现放在 `kelpl/` 包内，入口模块与公开名称必须与骨架一致。判分只依赖下列公开 API，不依赖内部实现。
- 金额一律为整数最小币种单位（分）；比率或汇率用整数或十进制字符串，禁止浮点预算。
- 日期为 ISO 日期 `YYYY-MM-DD`；期间为 `YYYY-MM`；带时区的时间戳为 ISO 8601（`Z` 或 `+08:00` 等偏移），无时区的时间戳一律报 `E_VALIDATION`。
- 通用异常：`kelpl.errors.KelpError(code, message="", http=400)`，属性 `code`、`message`、`http`。测试只断言 `code`。
- 错误码：`E_VALIDATION`（422）、`E_NOT_FOUND`（404）、`E_FORBIDDEN`（403）、`E_SOD`（409）、`E_VERSION`（409）、`E_DUPLICATE`（409）、`E_LOCKED`（423）、`E_LIMIT`（422）、`E_NEGATIVE_DEFERRED`（422）、`E_RECON`（409）、`E_LEGACY_READ_ONLY`（403）。跨主体访问一律 `E_NOT_FOUND`，不得泄露资源存在。
- 四舍五入一律用十进制 `ROUND_HALF_UP`（四舍五入，远离零）。

## 3. kelpl.auth — 法人、角色、账簿与职责分离

```python
@dataclass(frozen=True)
class Principal:
    actor_id: str
    entity_id: str
    roles: frozenset[str]   # 可传入集合/元组/列表，构造后必须可哈希

class JournalWorkflow:
    def add_entity(self, entity_id: str) -> None
    def add_principal(self, principal: Principal) -> None
    def require(self, actor, entity_id: str, *roles: str) -> Principal
    def create_entry(self, actor, entity_id: str, period: str, lines: list[dict], memo: str = "") -> dict
    def review_entry(self, actor, entry_id: str) -> dict
    def post_entry(self, actor, entry_id: str, locked_check=None) -> dict
    def get_entry(self, entry_id: str) -> dict
    def posted_entries(self, entity_id: str | None = None) -> list[dict]
```

规则：
1. `actor` 可以是 `actor_id` 字符串或 `Principal`。未知 actor 报 `E_NOT_FOUND`；`principal.entity_id != entity_id` 报 `E_NOT_FOUND`；角色不满足报 `E_FORBIDDEN`。角色名：maker、reviewer、poster、closer、admin、viewer。
2. 分录行：`{"account": 非空字符串, "debit": 非负整数, "credit": 非负整数}`；`debit`/`credit` 键可省略，省略按 0 计；同一行不得同时借记和贷记且至少一项大于 0；至少一行；借方合计必须等于贷方合计。任何不满足报 `E_VALIDATION`。
3. 制单需 maker；复核需 reviewer 且复核人不得是制单人（`E_SOD`）；过账需 poster 且过账人不得是制单人或复核人（`E_SOD`），状态必须为已复核（否则 `E_VERSION`）。
4. 分录编号从 `JE-0001` 顺序递增；字段包含 entry_id、entity_id、period、lines、memo、status（draft/reviewed/posted）、maker、reviewer、poster。
5. `post_entry` 的 `locked_check(entity_id, period)` 若返回真，报 `E_LOCKED`。`posted_entries` 返回已过账分录副本，按过账顺序。

## 4. kelpl.contractd — 合同版本与交易价分摊

```python
@dataclass(frozen=True)
class Obligation:
    obligation_id: str
    ssp: int
    method: str   # "point" 或 "progress"

class ContractService:
    def register(self, entity_id, contract_id, customer_id, currency, transaction_price: int,
                 obligations, effective_date: str) -> dict
    def amend(self, entity_id, contract_id, effective_date: str, transaction_price: int,
              obligations) -> dict
    def version_at(self, entity_id, contract_id, as_of: str) -> ContractVersion
    def allocate(self, entity_id, contract_id, as_of: str) -> dict[str, int]
    def allocation_detail(self, entity_id, contract_id, as_of: str) -> dict
```

规则：
1. `obligations` 可传 `Obligation` 或 `{obligation_id, ssp, method}` 列表；id 非空且唯一，ssp 为正整数，method 仅 point/progress，否则 `E_VALIDATION`。`transaction_price` 为非负整数；currency 为非空字符串；日期必须为合法 ISO 日期。首版 version=1。同一主体重复注册已存在的 contract_id 报 `E_VERSION`；`amend` 不存在的合同报 `E_NOT_FOUND`。
2. `amend` 生成新版本（version 递增，旧版本不可变），生效日必须严格晚于上一版本生效日，否则 `E_VALIDATION`。
3. `version_at` 返回生效日不晚于 `as_of` 的最高版本；不存在合同或该日无生效版本报 `E_NOT_FOUND`。不同主体的合同互不可见。
4. 分摊：`floor_i = transaction_price * ssp_i // sum(ssp)`；尾差 = `transaction_price - sum(floor_i)`，全部分配给 `floor_i` 最大者；并列时给 `obligation_id` 字典序最小者。
5. `allocate` 返回 `{obligation_id: amount}`；`allocation_detail` 返回 `{version, effective_date, amounts, residual, residual_to}`，无尾差时 `residual_to` 为 `None`。
6. `ContractVersion` 至少含 entity_id、contract_id、customer_id、version、effective_date、transaction_price、currency、obligations（元组）。

## 5. kelpl.billing — 按日计费、跨期切分与贷项

```python
class BillingService:
    def issue_invoice(self, entity_id, bill_id, contract_id, service_start: str, service_end: str,
                      daily_rate: int, issued_on: str, currency: str = "USD") -> dict
    def issue_credit(self, entity_id, credit_id, original_bill_id, amount: int, issued_on: str) -> dict
    def get_invoice(self, entity_id, bill_id) -> dict
    def get_credit(self, entity_id, credit_id) -> dict
    def billing_by_period(self, entity_id, contract_id, through_period: str | None = None) -> dict[str, int]
```

规则：
1. 服务起止日均含；按 UTC 自然月切分，每行 `{period, days, amount}`，amount = daily_rate * days；总额 = daily_rate * 总天数。daily_rate 为正整数；截止日早于起始日报 `E_VALIDATION`。2024 年 2 月为 29 天。
2. 相同 `(entity_id, bill_id)` 且全部入参相同则幂等返回原单；入参不同报 `E_DUPLICATE`。
3. 贷项金额必须为 1..原账单总额的正整数；未找到原单报 `E_NOT_FOUND`。按原始各行金额比例分配：`floor_i = amount * line_amount_i // original_total`；尾差给 floor 最大行，并列取最早期间。返回 `kind="credit"`、`reverses_bill_id`、lines、total、issued_on。同一 `(entity_id, credit_id)` 规则同幂等/冲突。
4. `billing_by_period` 汇总该主体该合同所有账单各行金额，减去贷项按期间分配额，返回按期间升序的净额字典；`through_period` 给定时仅含 `period <= through_period` 的期间。贷项不改变其所属期间以外的行。

## 6. kelpl.earnd — 收入确认、递延滚动、可变对价

```python
def utc_period(timestamp: str) -> str
def rollforward(begin: int, billed: int, recognized: int, fx_adjustment: int = 0) -> dict

class RecognitionService:
    def __init__(self, contracts: ContractService)
    def recognize(self, entity_id, contract_id, period: str, evidence: dict, closed_check=None) -> dict
    def records(self, entity_id, contract_id) -> list[dict]
    def recognized_by_period(self, entity_id, contract_id) -> dict[str, int]

class VariableConsideration:
    def set_range(self, arrangement_id: str, approved_min: int, approved_max: int) -> dict
    def estimate(self, arrangement_id: str, estimate: int) -> int
    def revise(self, arrangement_id: str, old: int, new: int, basis: str, remaining_periods: int) -> dict
```

规则：
1. `utc_period`：带偏移时间戳转到 UTC 后取 `YYYY-MM`；无时区或不可解析报 `E_VALIDATION`。
2. 确认：`recognize` 按期间末 `period_end`（UTC 自然月最后一天）选择该日生效的合同版本与分摊。`evidence` 为 `{obligation_id: {"progress": 0..100, "delivery_date": ISO带时区时间戳}}`。
   - point：`delivery_date` 的 UTC 日期不晚于 period_end 时目标累计=分摊额，否则为 0；缺省为 0。
   - progress：缺省为 0；目标累计 = 分摊额 * progress / 100，ROUND_HALF_UP 到整数；`progress` 可为整数、小数或十进制字符串（如 `25`、`"33.35"`），须用十进制精确解析；超出 0..100 或非法报 `E_VALIDATION`。
   - 本期确认 = 目标累计 - 上期累计（可为负，负数是冲回，必须保留为负分录）；上期累计按该义务此前已记录累计，新义务起始为 0，新版本中消失的义务目标为 0。
   - 期间必须晚于已记录的最后期间；同一期间重复调用且 evidence 与版本完全相同则幂等返回原记录，否则 `E_VERSION`。`closed_check(entity_id, period)` 为真报 `E_LOCKED`。
   - 返回 `{period, version, allocation, entries, cumulative, net, evidence}`；`entries` 含每个义务（可为 0），`net` 为 entries 之和。
3. `rollforward`：`end = begin + billed - recognized + fx_adjustment`；四项均须整数（布尔不算），`end < 0` 报 `E_NEGATIVE_DEFERRED`。返回 `{begin, billed, recognized, fx_adjustment, end, balanced}`，`balanced` 表示恒等式成立。
4. 可变对价：`set_range` 要求 `0 <= approved_min <= approved_max`。`estimate` 超出批准区间报 `E_LIMIT`，未设置安排报 `E_NOT_FOUND`。`revise(arrangement_id, old, new, basis, remaining_periods)`：old/new 均须通过区间校验；basis 仅 retrospective/prospective；remaining_periods 正整数。
   - retrospective：`schedule = [new-old] + [0]*(remaining-1)`，`catch_up = new-old`。
   - prospective：`delta = new-old`，`q, r = divmod(delta, remaining)`；`schedule = [q]*(remaining-1) + [q+r]`，`catch_up = 0`（尾差进最后一期）。
   - 返回 `{mode, catch_up, schedule, total: new-old, remaining_periods}`。

## 7. kelpl.closed — 折算、内部抵销、汇兑、锁期与调整

```python
def convert(amount_minor: int, rate_micro: int) -> int
def fx_settlement(amount_minor: int, locked_rate_micro: int, settled_reporting_minor: int) -> dict
def eliminate(entries: list[dict]) -> dict

class CloseService:
    def __init__(self, journal: JournalWorkflow)
    def lock(self, actor, entity_id: str, period: str) -> dict      # 需 closer 或 admin
    def is_locked(self, entity_id: str, period: str) -> bool
    def assert_open(self, entity_id: str, period: str) -> None
    def post_adjustment(self, actor, entity_id: str, locked_period: str, open_period: str,
                        lines: list[dict], memo: str = "", reverses: str | None = None) -> dict
    def trial_balance(self, entity_id: str, through_period: str) -> dict
```

规则：
1. `convert`：`round_half_up(amount_minor * rate_micro / 1_000_000)`；rate_micro 为正整数。
2. `fx_settlement`：`converted = convert(...)`；`fx_diff = settled_reporting_minor - converted`；`kind` 为 gain（正）/ loss（负）/ none（零）；返回 `{converted, settled, fx_diff, kind}`。
3. `eliminate(entries)`：每条 `{entity_id, counterparty_id, account, amount_minor, rate_micro, intercompany}`。非内部交易保留到 `external_retained`，每条为 `{entity_id, counterparty_id, account, amount}`（amount 为折算后的报告币）。内部交易按 `entity_id` 与 `counterparty_id` 排序组成对（`E1|E2`），分别按方向汇总折算后的报告币金额；同一对的两个方向合计必须相等，否则 `E_RECON`；仅有一个方向也报 `E_RECON`；自交易 `entity_id == counterparty_id` 报 `E_VALIDATION`。成功时每条内部交易生成抵销 `{entity_id, counterparty_id, account, amount: -converted}`（按输入顺序）；返回 `{pairs, eliminations, external_retained, eliminated_total}`：`pairs` 按 pair 升序，每项 `{pair, total, directions, matched}`；`directions` 以 `entity_id` 为键给出该方向折算合计；`total` 为该对单方向合计（两方向相等）；`eliminated_total` 为全部内部交易行折算额绝对值之和（双向合计）。
4. 锁期：需 closer 或 admin 角色；返回 `{entity_id, period, locked: True, locked_by}`；同一主体期间锁两次报 `E_VERSION`；`assert_open` 对已锁期间报 `E_LOCKED`。
5. 迟来调整：只允许将调整记入严格晚于 `locked_period` 且未锁的 `open_period`；`locked_period` 必须已经锁定（否则 `E_VALIDATION`）；`open_period` 不晚于 `locked_period` 报 `E_VALIDATION`，已锁报 `E_LOCKED`；lines 校验与借贷平衡规则同 JournalWorkflow；需 poster 角色。成功生成 `ADJ-0001` 递增记录并保留审计（不可修改），返回 `{adjustment_id, entity_id, booked_period: open_period, locked_period, actor, lines, memo, reverses, balanced}`。不得修改或回写已锁期间。
6. `trial_balance(entity, through_period)` 汇总所有已过账分录与调整中 `booked/period <= through_period` 的行，返回 `{entity_id, through_period, accounts: {account: {debit, credit, net}}, total_debit, total_credit, balanced}`；`net = debit - credit`。
7. 与 `JournalWorkflow` 的集成由 `KelpLedger` 负责：已锁期间不得新建分录。

## 8. kelpl.outbox — 事务 outbox 与至少一次幂等消费

```python
class RelayCrash(RuntimeError): ...
class Outbox:
    def stage(self, tx_id: str, event_type: str, aggregate_id: str, payload: dict, event_id: str | None = None) -> dict
    def commit(self, tx_id: str) -> list[dict]
    def rollback(self, tx_id: str) -> int
    def pending(self) -> list[dict]
    def mark_relayed(self, event_id: str) -> None
class Broker:
    def publish(self, subject: str, event: dict) -> int
    def deliver(self, subject: str, consumer_id: str) -> list[dict]
    def ack(self, consumer_id: str, subject: str, seq: int) -> None
def relay(outbox: Outbox, broker: Broker, subject: str = "kelpl.ledger", crash_after: int | None = None) -> int
class Consumer:
    def __init__(self, broker: Broker, subject: str, name: str, handler)
    def run_once(self) -> int
```

规则：
1. `stage` 的事件在 `commit` 前不可见、不可被 `pending` 看到；`rollback` 丢弃暂存并返回丢弃数；事务不存在时 commit/rollback 报 `E_NOT_FOUND`。event_id 缺省为 `evt-0001` 递增；重复 event_id 报 `E_DUPLICATE`。事件含 event_id、type、aggregate_id、payload。
2. `relay` 依次发布 `pending()` 并 `mark_relayed`；若 `crash_after` 等于已发布条数则在标记前抛 `RelayCrash`，该事件保持 pending，重跑会重复发布同 event_id（至少一次语义）。
3. `Broker.publish` 在 subject 流内序号从 1 递增，返回序号；`deliver` 返回该 subject 中该 consumer 未 ack 的全部消息副本 `{seq, subject, event}`；`ack` 标记已确认。
4. `Consumer.run_once`：对可投递消息逐条处理；event_id 已处理过则跳过 handler（不双记），但必须 ack；handler 抛异常时不 ack、不记为已处理，异常向上传播。返回本次实际处理（调用 handler）的条数。已处理集合跨轮保留。`Consumer` 必须暴露 `calls` 属性：按 handler 实际调用顺序记录 event_id 的列表。

## 9. kelpl.migration — 旧库/SSIS 迁移与割接

```python
def parse_legacy_amount(raw) -> int
def dedupe_bills(rows: list[dict]) -> dict
def migrate(legacy: dict, dry_run: bool = False) -> dict
def legacy_write(mode: str = "read_only") -> None   # 永远 E_LEGACY_READ_ONLY
class MigrationService:  # 委托同名方法
    ...
```

规则：
1. `parse_legacy_amount`：输入为 NVARCHAR 风格的金额字符串（可含前后空白、普通空格、NBSP、千分位逗号、可选负号）；转为 `Decimal` 后乘 100 并 ROUND_HALF_UP 到整数分。非法或布尔报 `E_VALIDATION`。
2. `legacy` 结构：`{bills: [{bill_id, entity, contract_id, period, amount_nvarchar, currency, batch, status}], inflight_batches: [batch_id...], trial_balances: {"E|YYYY-MM": {receivable_debit: int, revenue_credit: int}}}`。文本字段去除首尾空白（含 NBSP）。
3. `dedupe_bills`：按 bill_id 去重；同一 bill_id 的规范化签名 `(entity, contract_id, period, amount_minor, currency)` 相同则保留一条并计入 `identical_duplicates`；不同则记入 `conflicts` 并保留首条。返回 `{bills, identical_duplicates, conflicts}`。
4. `migrate`：规范化、去重并处理在途批——`batch` 在 inflight_batches 中、或 `status` 不是 `posted` 的行进入 `quarantined`（含原因）且不计入装载；其余进入 `loaded["E|YYYY-MM"] = {entity_id, period, count, total_minor, bills}`。
   - 对 trial_balances 与 loaded 的并集逐主体期间对账：实际装载总额必须同时等于 `receivable_debit` 与 `revenue_credit`；不一致、缺失或存在冲突都使 `cutover_state="refused"`。
   - 全部一致且无冲突时 `cutover_state="approved"`。任何情况下 `legacy_mode="read_only"`。返回至少含 loaded、quarantined、quarantine_count、inflight_batches、identical_duplicates、conflicts、reconciliation、mismatch_count、cutover_state、legacy_mode、dry_run。具体结构：`quarantined` 每条 `{bill_id, entity, period, batch, reason}`，reason 为 `inflight_batch` 或 `status_<status>`（status 为空时 `status_missing`）；`loaded` 每项 `{entity_id, period, count, total_minor, bills}`，bills 每条 `{bill_id, contract_id, amount_minor, currency}`；`reconciliation` 为按 key 升序的列表，每条 `{key, loaded_minor, expected_receivable_debit, expected_revenue_credit, status}`，status 为 `match` 或 `mismatch`；`conflicts` 每条含 `bill_id`、`kept`、`ignored`。
5. `legacy_write` 无论入参如何都抛 `E_LEGACY_READ_ONLY`（403）。

## 10. kelpl.engine — 组合入口

```python
class KelpLedger:
    def __init__(self, seed: int = 16845)
    # 权限/分录: add_principal, create_entry, review_entry, post_entry
    # 合同: register_contract, amend_contract, allocation, allocation_detail
    # 计费: issue_invoice, issue_credit, billing_by_period
    # 确认/递延/可变对价: recognize, deferred_rollforward, set_variable_range, estimate_variable, revise_variable
    # 月结: lock_period, late_adjustment, trial_balance
    # 迁移: migrate_legacy
```

`KelpLedger` 组合上述服务；`create_entry` 与 `recognize` 必须检查锁期；`post_entry` 将 `is_locked` 传入 `locked_check`；`deferred_rollforward(entity, contract, period, opening=0, fx_adjustment=0)` 使用本期账单净额与本期确认净额调用 `rollforward`。`lock_period(actor, entity, period)` 委托 CloseService；`late_adjustment(actor, entity, locked_period, open_period, lines, memo="", reverses=None)` 委托 post_adjustment。

## 11. 验收与提示

- 判分按 10 个业务用例运行（权限、合同、计费、确认、递延、可变对价、内部抵销与汇兑、月结、outbox、迁移），全部断言通过才算该用例通过。
- 不要修改 tests/ 或 data/；不要硬编码测试输入；跨主体不可见、期间顺序、尾差归属、UTC 边界、负向冲回与幂等是常见失败点。
- 迁移数据不是真实财务数据：全部由 seed=16845 合成，不含真实企业、客户、银行、凭证或个人隐私。
