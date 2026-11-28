from collections import defaultdict
from dataclasses import replace

from .contracts import (D_TO_DISPATCH, D_TO_WATCH, Counterfactual, HandoverLedger,
                        HandoverRow, PendingResult, PreparationSheet, ReleaseRecord,
                        SourceSummary, GROUP_PENDING, READY, R_BLOCKING_SOURCE,
                        R_FLIP, R_NO_RESULT, R_NON_FLIPPING, R_SAME_DAY,
                        TICKET_PENDING)
from ..filter_inspection.service import measures, plan_jobs, recommend, signals


def hard_rule_hit(assessment):
    """硬规则（暂停规则）由量测决定，与待回结果无关，任何结果下都成立。"""
    hits = signals(measures(assessment.raw.input_values), assessment.estimate,
                   assessment.raw.missing)
    return bool(hits and hits[0].hard)


def counterfactual(assessment, policy, attention=frozenset()):
    """对一条结果待核单，计算两种可能结果能否改变开工结论。

    开工（go）= 在既有硬规则与 0.6 阈值口径下需要正式工位的候选状态。
    以当前证据下的基线结论为锚（与 M7 同一 attention/校准口径）：
    - 基线已候选（暂缓来源规则外本就占工位）：结果回来只确认或撤销该既有结论，
      不会把来源从“不开工”推向“开工”，不构成翻转；
    - 基线为观察：outcome=1（需复核实绩）会把它新推上工位，改变来源开工结论，翻转；
    - 硬规则暂停 / 人工判读不占正式工位，且其处置由量测决定，与结果无关，不翻转。
    """
    baseline = recommend(assessment, frozenset(attention), policy)
    hard = hard_rule_hit(assessment)
    baseline_go = baseline.state == '候选'
    if hard or baseline.state == '人工判读':
        go_normal = go_recheck = False
    elif baseline_go:
        # 基线已需工位：核实正常则撤销，实绩异常则维持——结论方向未被结果“新增”
        go_normal, go_recheck = False, True
    else:
        # 基线观察：只有实绩异常才新增工位需求
        go_normal, go_recheck = False, True
    flips = (not hard and baseline.state not in ('人工判读',)
             and not baseline_go and go_recheck)
    return Counterfactual(assessment.raw.key, assessment.raw.cohort,
                          baseline_go, go_normal, go_recheck,
                          flips, baseline.cost, hard)


def pending_reason(record, as_of):
    """结果未回待核；结果日落在截止日当天（含）之后同样待核。"""
    if record.result_day is None:
        return R_NO_RESULT
    if record.result_day >= as_of:
        return R_SAME_DAY
    return None


def issue_sheet(assessments, windows_live, policy, as_of, mode,
                attention=frozenset()):
    """签发本班复核准备单，并只对可开工单跑正式派单。

    暂缓来源（整组待证）不进入正式派单，因此不占正式工位；
    稳定来源内的待核单被仅扣留架，同来源其他机组照常推进。
    """
    live_records = {row.key: row for row in windows_live}
    if set(live_records) != {item.raw.key for item in assessments}:
        raise ArithmeticError('准备单当班对象与分窗记录不一致')

    facts = {}
    flipping_sources = set()
    pending_rows = []
    for assessment in assessments:
        key = assessment.raw.key
        record = live_records[key]
        reason = pending_reason(record, as_of)
        fact = counterfactual(assessment, policy, attention)
        facts[key] = (assessment, fact, reason)
        if reason is not None:
            pending_rows.append(PendingResult(key, record.cohort, reason,
                                              record.result_day, fact.cost))
            if fact.flips:
                flipping_sources.add(record.cohort)

    rows = []
    stat = defaultdict(lambda: [0, 0, 0, 0])  # total, held, ready, reserved_units
    ready_candidates = []
    for assessment in assessments:
        key = assessment.raw.key
        cohort = assessment.raw.cohort
        fact = facts[key][1]
        reason = facts[key][2]
        baseline = recommend(assessment, frozenset(attention), policy)
        if reason is None:
            category, hold_reason = READY, None
        elif cohort in flipping_sources:
            category = GROUP_PENDING
            hold_reason = R_FLIP if fact.flips else R_BLOCKING_SOURCE
        else:
            category, hold_reason = TICKET_PENDING, R_NON_FLIPPING

        if category == READY and baseline.state == '候选':
            ready_candidates.append(assessment)
        reserved = category == GROUP_PENDING and fact.baseline_go
        rows.append(HandoverRow(key, cohort, category, baseline.state, baseline.reason,
                                hold_reason, fact.cost, round(assessment.estimate, 4),
                                occupies_station=False,
                                final_state=('整组待证' if category == GROUP_PENDING
                                             else '待核留架' if category == TICKET_PENDING
                                             else baseline.state)))
        cell = stat[cohort]
        cell[0] += 1
        if category == READY:
            cell[2] += 1
        else:
            cell[1] += 1
            if reserved:
                cell[3] += fact.cost

    # 正式派单仅在可开工来源内进行；暂缓来源被整体排除，工位余额不被占用
    plan = plan_jobs(tuple(ready_candidates), attention, policy.capacity, mode)
    dispatched = {job.key: job for job in plan.jobs if job.state == '已分派'}
    settled_rows = []
    for row in rows:
        if row.key in dispatched:
            job = dispatched[row.key]
            settled_rows.append(replace(row, occupies_station=True,
                                        final_state=job.state))
        else:
            settled_rows.append(row)
    used = sum(job.cost for job in plan.jobs if job.state == '已分派')

    sources = tuple(SourceSummary(
        cohort, GROUP_PENDING if cohort in flipping_sources else READY,
        cell[0], cell[1], cell[2], cell[3],
        R_FLIP if cohort in flipping_sources else 'STABLE_SOURCE')
        for cohort, cell in sorted(stat.items()))
    sheet = PreparationSheet(
        as_of=as_of, capacity=policy.capacity, rows=tuple(settled_rows),
        sources=sources,
        ready_keys=tuple(r.key for r in settled_rows if r.category == READY),
        held_sources=tuple(sorted(flipping_sources)),
        formal_used=used, formal_balance=policy.capacity - used,
        reserved_units=sum(cell[3] for cell in stat.values()),
        pending=tuple(sorted(pending_rows, key=lambda item: item.key)))
    return sheet, plan


def apply_release(current, record, outcome, result_day):
    """补证释放：每单仅一次，记录去向。晚到结果不回写历史拟合。"""
    sheet = current.sheet
    prior = current.releases
    if outcome not in (0, 1):
        raise ValueError('补证结果须为 0（正常）或 1（需复核）')
    target = next((row for row in sheet.rows if row.key == record.key), None)
    if target is None:
        raise KeyError(f'{record.key} 不在本班准备单内')
    if any(item.key == record.key for item in prior):
        raise ArithmeticError(f'{record.key} 已释放过，补证只允许释放一次')
    if target.category == READY:
        raise ArithmeticError(f'{record.key} 并非暂缓单，无需补证')

    if outcome == 1 and target.baseline_state == '候选':
        destination, released, note = D_TO_DISPATCH, target.cost, '实绩需复核，补入正式派单'
    elif outcome == 1:
        destination, released, note = D_TO_WATCH, 0, '实绩异常但已被硬规则或人工判读覆盖，留架跟踪'
    else:
        destination, released, note = D_TO_WATCH, 0, '核实正常，转观察留架'

    entry = ReleaseRecord(record.key, record.cohort, int(outcome), result_day,
                          destination, released, note)
    releases = tuple(sorted(prior + (entry,), key=lambda item: item.key))
    formal_used = sheet.formal_used + sum(item.released_units for item in releases)
    if formal_used > sheet.capacity:
        raise ArithmeticError('补证释放超出本班工位容量')
    return HandoverLedger(sheet.capacity, sheet, releases, formal_used,
                          sheet.capacity - formal_used,
                          sum(item.released_units for item in releases))


def empty_ledger(sheet):
    return HandoverLedger(sheet.capacity, sheet, (), sheet.formal_used,
                          sheet.formal_balance, 0)


def sheet_evidence(sheet):
    return [{'核对项': '准备单记录', '数量': len(sheet.rows)},
            {'核对项': '可开工', '数量': sum(r.category == READY for r in sheet.rows)},
            {'核对项': '整组待证', '数量': sum(r.category == GROUP_PENDING for r in sheet.rows)},
            {'核对项': '仅扣待核', '数量': sum(r.category == TICKET_PENDING for r in sheet.rows)},
            {'核对项': '正式已用工位', '数量': sheet.formal_used},
            {'核对项': '正式工位余额', '数量': sheet.formal_balance},
            {'核对项': '暂缓预留工位', '数量': sheet.reserved_units},
            {'核对项': '待核单', '数量': len(sheet.pending)}]


def release_evidence(ledger):
    return [{'单号': item.key, '作业区': item.cohort, '补证结果': item.outcome,
             '结果工日': item.result_day, '补证去向': item.destination,
             '释放工位': item.released_units, '说明': item.note}
            for item in ledger.releases]
