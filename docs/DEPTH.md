# 新风滤网压差复标验证目录

AI/ML · 传统ML · 中型

修改业务链路时先检查受影响模块的测试，再运行整套 `pytest`。回归记录须能够定位到具体单据或计算值。

## 功能模块

| 编号 | 功能 | 核对内容 | 核心文件 | 独立测试 |
|---|---|---|---|---|
| M1 | 机组点检 | 单据版次与隔离 | `src/ductwatch/duct_checklists/service.py` | `tests/test_duct_checklists.py` |
| M2 | 压力时段 | 截止日和成熟标签 | `src/ductwatch/pressure_epochs/service.py` | `tests/test_pressure_epochs.py` |
| M3 | 送排风因素 | 原始数据到特征 | `src/ductwatch/ventilation_factors/service.py` | `tests/test_ventilation_factors.py` |
| M4 | 子空间残差 | 训练及可重复推断 | `src/ductwatch/flow_subspace/service.py` | `tests/test_flow_subspace.py` |
| M5 | 标定回放 | 回放误差及可信区间 | `src/ductwatch/fan_replay/service.py` | `tests/test_fan_replay.py` |
| M6 | 机房分组 | 差异定位和外推审查 | `src/ductwatch/building_cohorts/service.py` | `tests/test_building_cohorts.py` |
| M7 | 过滤复标 | 硬规则与额度分配 | `src/ductwatch/filter_inspection/service.py` | `tests/test_filter_inspection.py` |
| M8 | 设备核销 | 单据及额度证据 | `src/ductwatch/hvac_reconciliation/service.py` | `tests/test_hvac_reconciliation.py` |
| M9 | 交接准备单 | 待核翻转、暂缓来源与补证释放 | `src/ductwatch/shift_handover/service.py` | `tests/test_shift_handover.py` |

## 深度登记

| 编号 | 边界 | 判断 | 处理位置 | 测试定位 |
|---|---|---|---|---|
| TRAP-14 | 同版不同读数 | 两条都隔离，换序结论一致 | `src/ductwatch/duct_checklists/service.py` | `tests/test_duct_checklists.py::test_conflicting_same_version_is_order_independent` |
| TRAP-19 | 多个规则或外推标记重叠 | 硬约束优先，保留全部命中码 | `src/ductwatch/filter_inspection/service.py` | `tests/test_filter_inspection.py::test_hard_rule_precedes_outside_reference` |
| TRAP-23 | 标签落在窗口的终点 | 终点进入隔离段，窗口为半开区间 | `src/ductwatch/pressure_epochs/service.py` | `tests/test_pressure_epochs.py::test_half_open_days` |
| TRAP-32 | 大偏移细方差与常数列 | 中心化后累加，常数列尺度为一 | `src/ductwatch/ventilation_factors/service.py` | `tests/test_ventilation_factors.py::test_cancellation_safe_scaling` |
| TRAP-42 | 拟合窗口后才回传结果 | 依标签成熟时间屏蔽，未来数据不参与拟合 | `src/ductwatch/pressure_epochs/service.py` | `tests/test_pressure_epochs.py::test_mature_label_cannot_cross_partition` |
| TRAP-43 | 回放没有成熟记录 | 记录未定义状态，避免以零误差替代 | `src/ductwatch/fan_replay/service.py` | `tests/test_fan_replay.py::test_no_outcome_gets_undefined_metrics` |
| TRAP-44 | 校准样本不足 | 分派前转人工判读并保留原因 | `src/ductwatch/fan_replay/service.py` | `tests/test_fan_replay.py::test_empty_calibration_requires_review` |
| TRAP-53 | 单条推断与混批 | 复用冻结参数，各条估计完全一致 | `src/ductwatch/flow_subspace/service.py` | `tests/test_flow_subspace.py::test_input_batch_invariance` |
| TRAP-54 | 特征版本与模型不配对 | 拒绝继续推断并要求重拟合 | `src/ductwatch/flow_subspace/service.py` | `tests/test_flow_subspace.py::test_mismatched_model_input_version_fails` |
| TRAP-61 | 截止日当天回结果 | 结果日 `>= as_of` 仍登记待核，不视为证据齐全 | `src/ductwatch/shift_handover/service.py` | `tests/test_shift_handover.py::test_pending_includes_same_day_result_but_not_matured` |
| TRAP-62 | 待核结果能否改变开工结论 | 仅观察态单被实绩异常推上工位才算翻转；候选/硬规则不翻转 | `src/ductwatch/shift_handover/service.py` | `tests/test_shift_handover.py::test_observation_ticket_flips_but_candidate_does_not` |
| TRAP-63 | 翻转单拖累整组 | 翻转来源整体暂缓，同来源候选单连带不占正式工位 | `src/ductwatch/shift_handover/service.py` | `tests/test_shift_handover.py::test_flipping_ticket_holds_whole_source_as_group_pending` |
| TRAP-64 | 暂缓来源占用工位 | 预留工位独立于正式余额，正式工位只给可开工来源 | `src/ductwatch/shift_handover/service.py` | `tests/test_shift_handover.py::test_held_source_does_not_consume_formal_station_balance` |
| TRAP-65 | 补证重复释放 | 同一单号二次补证被拒，释放后工位余额仍守恒 | `src/ductwatch/shift_handover/service.py` | `tests/test_shift_handover.py::test_release_is_idempotent_and_records_destination` |
| TRAP-66 | 晚到结果进入历史拟合 | 补证不回写冻结特征，特征版本与既有决策保持不变 | `src/ductwatch/pipeline.py` | `tests/test_shift_handover.py::test_late_arriving_result_keeps_feature_caliber_unchanged` |
