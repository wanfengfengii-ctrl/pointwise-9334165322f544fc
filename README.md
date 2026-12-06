# 社区科学馆数字显微镜讲解服务

制备员登记数字切片的可观察格。讲解员校样并冻结路线，值班员按清单装台。现场以独立横纵轴逐格推进，闭场员把观众实际看到的镜心和来源交给下一班。

## 运行

使用 Python 3.11 标准库。在项目根目录运行以下命令。控制台物化项目时提供 `check_project.py`。

```sh
python3 -B check_project.py
python3 -B -m tests.test_day
python3 -B -m viewer.http_service --db microscope.sqlite3 --port 8765
```

演示在测试临时目录中启动环回服务，提交 `samples/slide.json` 和 `samples/lesson.json`，完成装台、双轴移镜、闭场及领册。服务命令使用 `127.0.0.1`，可用 `--port 0` 让系统分配端口。重开同一库保留切片、场次、申请、实显及领册。初始化只创建缺失表。样例由调用者登记。

## JSON HTTP

成功返回 HTTP 200。POST 请求体是 JSON 对象，GET 使用表中所列查询参数。标识符是非空字符串。坐标由两个有符号 64 位整数 `[x,y]` 组成，轴目标是对应坐标分量。

| 方法与路径 | 输入字段 | 成功结果 |
| --- | --- | --- |
| POST `/slides` | `slide_id`, `version`, `bounds`（含 `min_x`, `max_x`, `min_y`, `max_y`）, `observable`（镜心数组） | `registered` 或 `reused`，附切片号和版号 |
| POST `/lessons` | `session`, `slide_id`, `version`, `origin`, `route`（按序排列的 `{axis,start,end}`） | `frozen` 和 `manifest`，同场同清单复领 |
| POST `/load` | `manifest`（冻结返回的完整对象） | `loaded`、场次、切片版、实际镜心和活动轴 |
| POST `/moves` | `session`, `request_id`, `axis`, `target` | `started` 和 `receipt`，或 `waiting`、`pending` |
| GET `/moves` | `session`, `request_id` | 按原号查回 `started`、`waiting` 或 `pending` |
| POST `/step` | `session`, `axis` | `stepped` 和 `observation`，空闲时为 `idle` |
| GET `/view` | `session` | 实际 `center`、切片版、`active` 轨迹及 `stopped` |
| POST `/close` | `session`, `receipt_id` | `closing_pending`，或 `signed` 和固定 `record` |
| GET `/records` | `receipt_id` | 固定 `record` |

`axis` 为 `x` 或 `y`。格界含两端。遮罩次序及重复格不改变切片版内容，空遮罩可登记。路线先校样起点。每段从上段终点接续，起止处沿指定轴排列，并按移动方向逐格校样。失败响应包含 `issue`，其中 `segment` 为从 1 起算的段号，起点问题为 `null`，`cell` 是问题所处坐标。未通过校样的输入无法装台。

画面端按实际剩余走法判定起步。目标轴空闲且所有可达镜心都可观察时，实际起步后才发 `started`。等候时可用原号同参重投。`pending` 表示开始结局待查。查询核回事实但不投递。同参复领的 `receipt` 固定含 `session`、`request_id`、`axis`、`target`、`center` 和场内 `start_sequence`。起步画面是实际起步时的镜心。目标等于目前该轴坐标时，确认起步后立即结束且不追加走格。

每次步进以 `observation` 返回场内 `sequence`、实际 `center`、轨迹 `request_id` 和 `axis`。领册包含 `receipt_id`、`session`、`through_sequence`、按序的 `walk`、按 `(x,y)` 升序的 `coverage` 及 `coverage_count`。走格保留折返的重复到访。装载起点在实显步进到访时才计入复盘。场次有活动轴时闭场报待结，仍可走完。停场后既有首执仍可复领。

失败返回 `error` 和 `message`。400 表示无效字段或请求，404 表示指定对象不存在，409 表示不可覆盖的绑定或场次状态冲突，422 表示路线校样失败。重复装载同一活动场次返回现场状态。一个台位仅允许一个活动场次，每个停场场次固定签存一个领册号。
