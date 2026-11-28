import pytest
from dataclasses import replace

from ductwatch.filter_inspection.contracts import Policy
from ductwatch.filter_inspection.service import recommend
from ductwatch.fan_replay.contracts import Assessment
from ductwatch.flow_subspace.contracts import Prediction
from ductwatch.duct_checklists.contracts import DuctwatchRecord
from ductwatch.shift_handover.contracts import (D_TO_DISPATCH, D_TO_WATCH,
    GROUP_PENDING, READY, TICKET_PENDING, R_FLIP, R_NON_FLIPPING, R_NO_RESULT,
    R_SAME_DAY, R_BLOCKING_SOURCE)
from ductwatch.shift_handover.service import (apply_release, counterfactual,
    empty_ledger, issue_sheet, pending_reason, sheet_evidence)

POLICY = Policy.select(12, 'balanced')
AS_OF = 96


def prediction(key, cohort='A', vals=(193, 83, 1650, 116, 18, 106), score=0.1):
    return Prediction(key, cohort, 90, score, (), (), (), None, True, tuple(vals))


def assessed(pred, uncertain=False):
    return Assessment(pred, pred.score, None, None, uncertain)


def live_record(pred, result_day=None, outcome=None):
    return DuctwatchRecord(pred.key, pred.cohort, 90, 91, 1, result_day, outcome,
                           True, *pred.input_values)


def build(keys_and_preds, result_day=None, as_of=AS_OF):
    assessments = tuple(assessed(p) for _, p in keys_and_preds)
    records = tuple(live_record(p, result_day=result_day) for _, p in keys_and_preds)
    sheet, plan = issue_sheet(assessments, records, POLICY, as_of, 'balanced')
    return sheet, plan


def test_pending_includes_same_day_result_but_not_matured():
    rec = live_record(prediction('x'))
    assert pending_reason(rec, AS_OF) == R_NO_RESULT
    assert pending_reason(replace(rec, result_day=AS_OF, outcome=1), AS_OF) == R_SAME_DAY
    assert pending_reason(replace(rec, result_day=AS_OF - 1, outcome=1), AS_OF) is None


def test_observation_ticket_flips_but_candidate_does_not():
    candidate = assessed(prediction('cand', vals=(193, 83, 1650, 116, 18, 106)))
    observer = assessed(prediction('obs', vals=(90, 74, 2264, 45, 49, 41)))
    hard = assessed(prediction('hard', vals=(291, 84, 1029, 150, 35, 50)))
    assert counterfactual(candidate, POLICY).flips is False
    assert counterfactual(observer, POLICY).flips is True
    assert counterfactual(hard, POLICY).flips is False


def test_flipping_ticket_holds_whole_source_as_group_pending():
    cand = prediction('c1', 'A', (193, 83, 1650, 116, 18, 106))
    observer = prediction('o1', 'A', (90, 74, 2264, 45, 49, 41))
    sheet, _ = build((('c1', cand), ('o1', observer)))
    by_key = {row.key: row for row in sheet.rows}
    assert all(row.category == GROUP_PENDING for row in sheet.rows)
    assert by_key['o1'].hold_reason == R_FLIP
    # 同来源的候选单被来源连带暂缓，而不是自身翻转
    assert by_key['c1'].hold_reason == R_BLOCKING_SOURCE
    assert sheet.held_sources == ('A',)
    assert not any(row.occupies_station for row in sheet.rows)


def test_stable_source_only_withholds_non_flipping_ticket():
    cand = prediction('c2', 'B', (193, 83, 1650, 116, 18, 106))
    hard = prediction('h2', 'B', (291, 84, 1029, 150, 35, 50))
    sheet, plan = build((('c2', cand), ('h2', hard)))
    by_key = {row.key: row for row in sheet.rows}
    assert sheet.held_sources == ()
    assert by_key['c2'].category == TICKET_PENDING
    assert by_key['c2'].hold_reason == R_NON_FLIPPING
    # 硬规则单同样仅扣待核，不占正式工位
    assert by_key['h2'].category == TICKET_PENDING


def test_held_source_does_not_consume_formal_station_balance():
    held_observer = assessed(prediction('o3', 'A', (90, 74, 2264, 45, 49, 41)))
    held_candidate = assessed(prediction('hc3', 'A', (193, 83, 1650, 116, 18, 106)))
    ready_cand = assessed(prediction('c3', 'B', (193, 83, 1650, 116, 18, 106)))
    records = tuple(live_record(a.raw) for a in (held_observer, held_candidate, ready_cand))
    sheet, plan = issue_sheet((held_observer, held_candidate, ready_cand), records,
                              POLICY, AS_OF, 'balanced')
    by_key = {row.key: row for row in sheet.rows}
    assert by_key['o3'].category == GROUP_PENDING
    assert by_key['c3'].category == TICKET_PENDING  # 结果未回，仍仅扣留架
    # 暂缓来源预留工位不进入正式余额
    assert sheet.formal_used == 0 and sheet.formal_balance == POLICY.capacity
    # 暂缓来源里基线候选单的工位被预留，但不扣减正式余额
    assert sheet.reserved_units == by_key['hc3'].cost
    assert by_key['hc3'].occupies_station is False


def test_matured_ticket_is_ready_and_dispatches_normally():
    cand = assessed(prediction('c4', 'C', (193, 83, 1650, 116, 18, 106)))
    records = (live_record(cand.raw, result_day=AS_OF - 2, outcome=1),)
    sheet, plan = issue_sheet((cand,), records, POLICY, AS_OF, 'balanced')
    row = sheet.rows[0]
    assert row.category == READY and row.occupies_station is True
    assert sheet.formal_used == row.cost
    assert sheet.formal_balance == POLICY.capacity - row.cost


def test_sheet_conservation_balances_stations():
    preds = [prediction(f'k{i}', 'A' if i % 2 else 'B',
                        (90, 74, 2264, 45, 49, 41) if i == 0 else (193, 83, 1650, 116, 18, 106))
             for i in range(4)]
    sheet, _ = build(tuple((p.key, p) for p in preds))
    categories = sum(1 for _ in sheet.rows)
    assert categories == 4
    assert sheet.formal_used + sheet.formal_balance == sheet.capacity
    evidence = {item['核对项']: item['数量'] for item in sheet_evidence(sheet)}
    assert evidence['准备单记录'] == (evidence['可开工'] + evidence['整组待证']
                                     + evidence['仅扣待核'])


def test_release_is_idempotent_and_records_destination():
    cand = assessed(prediction('c5', 'D', (193, 83, 1650, 116, 18, 106)))
    records = (live_record(cand.raw),)
    sheet, _ = issue_sheet((cand,), records, POLICY, AS_OF, 'balanced')
    ledger = empty_ledger(sheet)
    record = live_record(cand.raw)
    updated = apply_release(ledger, record, 1, AS_OF + 1)
    assert updated.releases[0].destination == D_TO_DISPATCH
    assert updated.releases[0].released_units == sheet.rows[0].cost
    assert updated.formal_used == sheet.formal_used + sheet.rows[0].cost
    assert updated.formal_balance == sheet.capacity - updated.formal_used
    with pytest.raises(ArithmeticError, match='只允许释放一次'):
        apply_release(updated, record, 1, AS_OF + 1)


def test_release_normal_outcome_goes_to_watch_without_station():
    observer = assessed(prediction('o6', 'E', (90, 74, 2264, 45, 49, 41)))
    records = (live_record(observer.raw),)
    sheet, _ = issue_sheet((observer,), records, POLICY, AS_OF, 'balanced')
    ledger = apply_release(empty_ledger(sheet), live_record(observer.raw), 0, AS_OF + 2)
    assert ledger.releases[0].destination == D_TO_WATCH
    assert ledger.formal_used == sheet.formal_used
    assert ledger.formal_balance == sheet.capacity


def test_release_recheck_on_hard_rule_still_goes_to_watch():
    # 硬规则暂停单即便补回实绩异常，也由硬规则处置覆盖，不新增正式工位
    hard = assessed(prediction('h6', 'E', (291, 84, 1029, 150, 35, 50)))
    sheet, _ = issue_sheet((hard,), (live_record(hard.raw),), POLICY, AS_OF, 'balanced')
    ledger = apply_release(empty_ledger(sheet), live_record(hard.raw), 1, AS_OF + 2)
    assert ledger.releases[0].destination == D_TO_WATCH
    assert ledger.releases[0].released_units == 0
    assert ledger.formal_balance == sheet.capacity


def test_release_rejects_unknown_and_ready_tickets():
    cand = assessed(prediction('c7', 'F', (193, 83, 1650, 116, 18, 106)))
    matured = live_record(cand.raw, result_day=AS_OF - 1, outcome=1)
    sheet, _ = issue_sheet((cand,), (matured,), POLICY, AS_OF, 'balanced')
    with pytest.raises(KeyError):
        apply_release(empty_ledger(sheet), live_record(prediction('zzz')), 1, AS_OF)
    with pytest.raises(ArithmeticError, match='无需补证'):
        apply_release(empty_ledger(sheet), matured, 1, AS_OF)


def test_capacity_overflow_blocks_release():
    small = Policy.select(2, 'focus')
    cand = assessed(prediction('c8', 'G', (193, 83, 1650, 116, 18, 106)))
    sheet, _ = issue_sheet((cand,), (live_record(cand.raw),), small, AS_OF, 'focus')
    ledger = empty_ledger(sheet)
    # 成本为 2 的补证单在仅剩 2 个工位时恰好放行，超额再补应被容量拦截
    first = apply_release(ledger, live_record(cand.raw), 1, AS_OF + 1)
    assert first.formal_used == 2
    other = assessed(prediction('c9', 'G', (193, 83, 1650, 116, 18, 106)))
    sheet2, _ = issue_sheet((cand, other), (live_record(cand.raw), live_record(other.raw)),
                            small, AS_OF, 'focus')
    ledger2 = empty_ledger(sheet2)
    ledger2 = apply_release(ledger2, live_record(cand.raw), 1, AS_OF + 1)
    with pytest.raises(ArithmeticError, match='工位容量'):
        apply_release(ledger2, live_record(other.raw), 1, AS_OF + 1)


def test_pipeline_handover_stage_conserves_records_and_balance():
    from ductwatch.pipeline import preview
    report = preview()
    stage = report['sections'][8]
    assert stage['key'] == 'shift_handover'
    counts = {item['核对项']: item['数量'] for item in stage['records'] if '核对项' in item}
    assert counts['准备单记录'] == len(report['rows'])
    assert (counts['可开工'] + counts['整组待证'] + counts['仅扣待核']
            == counts['准备单记录'])
    assert counts['正式已用工位'] + counts['正式工位余额'] == report['capacity']
    assert counts['正式已用工位'] == report['handover']['formal_used']
    # 暂缓预留工位与正式余额相互独立
    assert counts['暂缓预留工位'] == report['handover']['reserved_units']
    assert len(stage['handover_rows']) == counts['准备单记录']
    assert stage['release_rows'] == []


def test_late_arriving_result_keeps_feature_caliber_unchanged():
    # 晚到结果只登记为待核/补证，不进入历史拟合，特征版本与决策保持不变
    from ductwatch.pipeline import open_fixture, execute, preview
    dataset = open_fixture()
    baseline = preview()
    entries = [dict(row) for row in dataset['records']]
    target = next(row for row in entries if row['key'] == 'AF-1264' and row['day'] == 92)
    target['result_day'] = dataset['as_of']      # 截止日当天回结果，仍待核
    target['outcome'] = 1
    updated = execute(entries)
    assert updated['feature_stamp'] == baseline['feature_stamp']
    assert updated['handover']['pending_count'] == baseline['handover']['pending_count']
    stage = updated['sections'][8]
    row = next(item for item in stage['handover_rows'] if item['单号'] == 'AF-1264')
    assert row['保留原因'] in (R_FLIP, R_BLOCKING_SOURCE, R_NON_FLIPPING, R_SAME_DAY, '—')


def test_handover_stage_available_over_http():
    from ductwatch.entry import app
    client = app.test_client()
    response = client.get('/api/ductwatch/stages/shift_handover')
    assert response.status_code == 200
    payload = response.get_json()
    assert payload['key'] == 'shift_handover'
    assert payload['handover_rows'] and 'release_rows' in payload


def test_end_to_end_three_categories_and_station_settlement():
    from ductwatch.pipeline import open_fixture, execute
    dataset = open_fixture()
    entries = [dict(row) for row in dataset['records']]
    # AF-1253 为地下机房候选单，补一个早于截止日的成熟结果 -> 可开工并占工位
    matured = next(row for row in entries if row['key'] == 'AF-1253')
    matured['result_day'] = dataset['as_of'] - 2
    matured['outcome'] = 1
    report = execute(entries)
    rows = {item['单号']: item for item in report['sections'][8]['handover_rows']}
    categories = {item['交接类别'] for item in report['sections'][8]['handover_rows']}
    assert {READY, GROUP_PENDING, TICKET_PENDING} <= categories
    assert rows['AF-1253']['交接类别'] == READY
    assert rows['AF-1253']['占正式工位'] == '是'
    # 同机房仍有观察态翻转单，来源整体待证，但成熟单已先行开工
    assert report['handover']['formal_used'] == rows['AF-1253']['用量']
    assert report['handover']['formal_balance'] == report['capacity'] - report['handover']['formal_used']
    # 成熟单不再出现在待核清单
    held_rows = [item for item in report['sections'][8]['handover_rows']
                 if item['交接类别'] != READY]
    assert all(item['单号'] != 'AF-1253' for item in held_rows)
