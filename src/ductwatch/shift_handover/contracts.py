from dataclasses import dataclass

# 交接准备单的处置类别
READY = '可开工'
GROUP_PENDING = '整组待证'
TICKET_PENDING = '仅扣待核'

# 保留原因码
R_NO_RESULT = 'RESULT_NOT_RETURNED'        # 结果尚未回传
R_SAME_DAY = 'RESULT_DUE_ON_CUTOFF'        # 结果落在截止日当天，仍待核
R_FLIP = 'RESULT_CAN_FLIP_DECISION'        # 可能结果能改变开工结论，拖住整组
R_BLOCKING_SOURCE = 'SOURCE_HELD'          # 来源内有待证单，整组暂缓
R_NON_FLIPPING = 'RESULT_CANNOT_FLIP'      # 可能结果不改变结论，仅扣本单

# 补证去向码
D_TO_DISPATCH = '转入正式派单'             # 释放后占用正式工位
D_TO_WATCH = '转入观察留架'                # 释放后无需工位


@dataclass(frozen=True, slots=True)
class Counterfactual:
    """一条待核单在两种可能结果下的开工结论。"""
    key: str
    cohort: str
    baseline_go: bool
    go_if_normal: bool
    go_if_recheck: bool
    flips: bool
    cost: int
    hard_rule: bool


@dataclass(frozen=True, slots=True)
class PendingResult:
    key: str
    cohort: str
    reason: str
    result_day: int | None
    cost: int


@dataclass(frozen=True, slots=True)
class HandoverRow:
    key: str
    cohort: str
    category: str
    baseline_state: str
    baseline_reason: str
    hold_reason: str | None
    cost: int
    estimate: float
    occupies_station: bool
    final_state: str


@dataclass(frozen=True, slots=True)
class SourceSummary:
    cohort: str
    category: str
    total: int
    held: int
    ready: int
    reserved_units: int
    reason: str


@dataclass(frozen=True, slots=True)
class PreparationSheet:
    as_of: int
    capacity: int
    rows: tuple[HandoverRow, ...]
    sources: tuple[SourceSummary, ...]
    ready_keys: tuple[str, ...]
    held_sources: tuple[str, ...]
    formal_used: int
    formal_balance: int
    reserved_units: int
    pending: tuple[PendingResult, ...]


@dataclass(frozen=True, slots=True)
class ReleaseRecord:
    key: str
    cohort: str
    outcome: int
    result_day: int
    destination: str
    released_units: int
    note: str


@dataclass(frozen=True, slots=True)
class HandoverLedger:
    """补证释放台账：每单只允许释放一次。"""
    capacity: int
    sheet: PreparationSheet
    releases: tuple[ReleaseRecord, ...]
    formal_used: int
    formal_balance: int
    released_units: int

    def __post_init__(self):
        keys = [item.key for item in self.releases]
        if len(keys) != len(set(keys)):
            raise ArithmeticError('补证只允许释放一次，存在重复补证单')
        if self.formal_used + self.formal_balance != self.capacity:
            raise ArithmeticError('补证后正式工位余额不平')
        sheet_keys = {row.key for row in self.sheet.rows}
        unknown = [key for key in keys if key not in sheet_keys]
        if unknown:
            raise KeyError(f'补证单不在本班准备单内: {unknown}')
