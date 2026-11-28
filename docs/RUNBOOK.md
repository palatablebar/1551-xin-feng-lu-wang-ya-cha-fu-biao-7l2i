# AIR / SERVICE运行手册

更换班次或复算派单时使用。先确认 `/health` 返回 `ok`，再检查以下入口和凭证中的 `run_id`。

| 文档或路由 | 用途 |
|---|---|
| `sample_data/duct_checklists_sample.json` | 同时提供拟合、校准、回放和当班的样例 |
| `GET /api/ductwatch/overview` | 默认额度和样例处置 |
| `POST /api/ductwatch/run` | 用 `capacity` 和 `strategy` 调整派单，也可同时提供 `records` 与 `as_of` |
| `GET /api/ductwatch/stages/<环节>` | 样例的分环节核对，可传相同额度、策略 |

导入 JSON 对象时 `records` 为 1–2500 条单据，`as_of` 为整数工日；默认第 96 日。额度接受 1–60，策略接受 `balanced` 或 `focus`。入站异常保留于第一环节。整批缺少成熟窗口时响应 422 并给出原因。

```sh
docker compose exec -T app python -m ductwatch.entry evaluate --input sample_data/duct_checklists_sample.json --capacity 9
```

在网页筛选单号、作业区或原因，点击结果中的单号查看完整字段与处置证据。下载 JSON 可检视结果、对照原始资料摘要和模型特征版本。

## 交接准备单

第 9 环节 `shift_handover` 给出本班可开工、整组待证、仅扣待核三类分流。环节顶部核对正式工位余额与暂缓预留工位，明细表保留每条单的保留原因和「占正式工位」标记，底部「补证释放台账」登记补证去向；台账为空时显示本班尚无释放记录。

```sh
docker compose exec -T app python -m pytest tests/test_shift_handover.py -q
```

补证释放为一次性操作，同一单号二次补证会被 `ArithmeticError` 拒收；释放导致正式工位超出容量时同样拒签。晚到结果不回写拟合，特征版本（`feature_stamp`）在补证前后保持不变。
