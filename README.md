# 青禾社区电台访谈返听服务

导播让两间访谈室和远端来宾进入同一场节目。甲室值班员按隔断状态返听，录音员在交班时对照台外声和现场实播。

## 运行

使用 Python 3.11 标准库。在项目根目录运行平台提供的完整回归入口。

```sh
python3 -B check_project.py
```

演示会在测试临时目录启动两个环回服务，用 `examples/shift.json` 工作剧本完成三路试音、节目混音、点收、停桥返听、复盘和原号读回。演示先核对结果，再输出 `POINTWISE_SCENARIO` 行。

```sh
python3 -B -m tests.test_workflow
```

手动运行时，在两个终端分别启动服务。请使用不同的 SQLite 文件。服务绑定 `127.0.0.1`，启动后输出实际监听地址。原库重开保留场次、隔断和历史记录。

```sh
python3 -B -m bridge.http_service --db bridge.sqlite3 --port 8081
python3 -B -m receiving.http_service --db floor.sqlite3 --port 8082 --bridge http://127.0.0.1:8081
```

## 请求

POST 使用 UTF-8 JSON 对象。GET 使用查询参数。表中的字段均为必填，`program` 的单拍和范围参数二选一。场号、线路号和请求号为非空可打印字符串，首尾无空白。拍号和闭区间端点为正的 SQLite 64 位整数。角色为 `a`、`b`、`remote`，分别对应甲室、乙室和远端。

| 服务 | 请求 | 参数 | 成功结果 |
|---|---|---|---|
| 桥 | POST `/patch` | `session, line, role` | 线路登记 |
| 桥 | POST `/soundcheck` | `session, line, samples` | 原试音结果 |
| 桥 | POST `/open` | `session` | 场号、`sources` 和 `open_id` |
| 桥 | POST `/audio` | `session, beat, source, samples` | 原声及来源角色 |
| 桥 | POST `/seal` | `session, beat` | `program` 和 `envelope` |
| 桥 | GET `/program` | `session, beat` 或 `session, first, last` | 单拍对象或 `session, first, last, beats` |
| 现场 | POST `/receive` | `session, beat, envelope` | 原场、原拍、封拍号和点收号 |
| 现场 | POST `/partition` | `session, state` | 生效状态 `closed` 或 `open` |
| 现场 | POST `/play` | `session, beat, request_id` | 固定实播原执 |
| 现场 | GET `/receipt` | `session, request_id` | 固定实播原执 |
| 现场 | POST `/close` | `session, first, last, report_id` | 固定复盘报告 |
| 现场 | GET `/report` | `session, report_id` | 固定复盘报告 |

`source` 是开场映射中的线路号。试音只用于开场。试音及未封拍的原声允许同值重送，异值覆盖拒绝。开场后拒绝挂线和试音。正式拍内三路等长，`samples` 是非空的有符号整数数组。明确静音使用零向量。节目 `sound` 是三路逐样点之和，每份来源都单独计入。冻结件 `version` 为 1，含 `session, beat, open_id, seal_id, sources, program, tracks`。从 `/seal` 复制整个 `envelope` 交给 `/receive`。`tracks` 的键为声源角色。现场核对开场和封拍出处、角色、向量结构及同拍总声。首次有效点收识别场次，初始隔断为 `closed`，后续点收保留隔断状态。

隔断关闭时甲室听乙室与远端，打开时只听远端。成功实播原执有 `session, beat, request_id, seal_id, partition, sound, sequence`。实播序按场从 1 递增。待件未占用实播号或实播序。成功后原号同参重试、读回和重开均保持原执，异参拒绝。已点收拍的实播无需桥端在线。

报告有 `session, report_id, first, last, program, plays, unplayed`。正式节目按原拍序，返听按实际实播序。`unplayed` 只列范围内无实播原执的拍。新封存须从桥端确认完整的节目范围。原封存号及同范围可直接复领，异范围冲突，后续实播不改原报告。

200 表示成功。202 的 `error` 为 `pending_open`、`pending_audio` 或 `pending_copy`，补齐后可续办。400 表示不合法的请求或冻结件。404 表示所请求的节目、原执、报告或线路不存在，或隔断的场次尚未识别。409 表示覆盖、身份冲突或当前阶段不允许的操作。503 表示新封存时无法联系桥端。回复中 `detail` 说明原因，缺试音或缺原声的待办还带缺少的 `roles`。
