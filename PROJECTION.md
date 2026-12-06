# 外屏追帧与停讲

镜台每次走格产生一个可显示的数字画面，以本场原 `observation.sequence` 和 `center` 确定出处。同一坐标的折返是另一个画面。装台起点在实际走到之前没有实走序号。每场在装台后、首次走格前可启用一个外屏，每场最多获准一个停讲指定。镜台继续按原入口走格，屏台可以一次追到已取得办理依据的最新可显帧。外屏用 `/projection/show` 成功返回的画面表示实际出画，每次首次实显的原序号严格递增。外屏凭已装且足以办理的依据可以在镜台停机时出画。重复和迟到件不能造成倒退。

指定使用本场已走的序号。已获准的帧在外屏能够显示任何更晚帧前必须有自己的实显原执。尚停在目标帧且已具该帧原执时，该次实显可以兑现指定。允许跳过其他普通帧。全服务公布并采用同一个截止口径。以不可撤回的追帧许可为截止时，已被签发许可越过的目标帧拒办，已装许可在断联时仍可兑现。以实际出画为截止时，已提供的待显帧仍可因先成立的停讲指定而改向，先已出画并越过目标时拒办，尚无确定结果时待核。无冲突且具备办理依据的合法指定应获准。

## JSON HTTP 办理

采用 README 中已有的 JSON 及场次约定。下表的字段为办理入口的外部约定。交接件和原执作为完整 JSON 对象原样转交。两角色各用自己的 SQLite 库，交接经 HTTP 完成。

| 角色与入口 | 输入 | 可观察结果 |
| --- | --- | --- |
| 镜台 `POST /projection` | `session` | 启用返回 `status: enabled`，同场重投返回同一启用结果 |
| 镜台 `POST /projection/hold` | `session`, `request_id`, `sequence` | 获准返回 `status: accepted`、`request_id` 和 `sequence`，冲突响应给出已定的冲突依据 |
| 镜台 `POST /projection/offer` | `session`, `offer_id` | 返回 `offer` 交接件，暂无可提供的追帧依据时待核 |
| 外屏 `POST /projection/install` | `session`, `offer` | 办成返回 `status: installed`。串场或不相容的交接件冲突 |
| 外屏 `POST /projection/show` | `session`, `show_id` | 出画返回 `status: shown` 和 `receipt`。原执至少可读出 `session`、`show_id`、实显的 `sequence` 和 `center`。暂不能出画时待核 |
| 外屏 `GET /projection/receipts` | `session` | 返回 `receipts`，按实际出画次序列本场原执 |
| 镜台 `POST /projection/reconcile` | `session`, `receipt` | 每次核回一份实显原执，已收返回 `status: recorded`。允许乱序核回，重复核回只计同一原执 |
| 镜台 `GET /projection` | `session` | 返回 `center`、`policy`、`hold`、`verified_sequences` 和 `pending`，查询不推进 |

`sequence` 是正整数。`policy` 取 `offer` 或 `show`，分别表示按签出许可或按实际出画截止。`hold` 是 `null` 或带 `request_id`、`sequence` 和 `status` 的当前待核或已获准指定。`verified_sequences` 是镜台已核实显的原序号升序列表。仍有停讲裁决待核，或当前走格对应的末帧及其前序实显证据尚未核齐时，`pending` 为真。屏端尚未回报的走格只能出现在镜台自己的位置或走格记录中。

新增办理成功返回 200。待核返回 202 和 `status: pending`，未定的操作可按原参数续办。成功办理失答或重开后按同号同参复领，已经取得的实显原执在原号复领时不再出画。改参、串场或明确失格返回 409，未知引用返回 404，字段错误返回 400。同一原执只证明它自身对应的那次出画。

## 闭场与缺件

沿 `POST /close` 办理。启用外屏后，原有的活动轴限制仍有效。走过格的场次须核实本次末帧已经实显且此前所有实际出画的原执已齐。欠据时返回 HTTP 202 和 `status: closing_pending`，镜台仍可继续原业务。无走格的场次可签空实显。启用场的新册保留原 `walk`、`coverage` 等字段，增加 `projection` 对象，其中 `hold_sequence` 是获准的指定序号或 `null`，`receipts` 是本场按实际顺序排列的实显原执。原签册号重投和 `GET /records` 都复领同一份正式记录。普通场和旧册按原行为办理。

## 三格演练

- 取 `projection_lab.prepare` 给出的三格场。在第一笔走格前启用外屏，让镜台走出 1、2。先获准指定 1，再把可追到 2 的进度交给外屏。镜台可以已经在 `[2,0]`，外屏须先显示 1，再显示 2。同样的普通外屏场没有指定时，可以只显示 2，两场签册的走格均为 `[1,2]`。
- 第 2 帧追帧件先签出，屏端还未实际出画，这时提交第 1 帧停讲。以签出许可为截止且该许可会越过 1 时，指定冲突，已装许可可断联显示 2。以实际出画为截止时，先获准指定须让外屏先显示 1。若屏端先已显示 2，后来指定 1 冲突。迟到件不能倒退。增加一次折返到 `[1,0]` 时，后来的同坐标帧也不能抵第 1 帧。
- 外屏实际显示 1 和 2，先核回 2，暂扣 1 的原执。此时闭场待核。把第 2 帧成功回包丢掉并重开屏端，按原 `show_id` 可取同一原执。补齐核回后签出实显 `[1,2]`。仅显示 2 的对照场凭完整实显依据可签出 `[2]`。重开镜台后按原册号复读。

## 启动与验证

使用 Python 3.11 或兼容的较新版本。`python3 -B projection_host.py stage --db stage.sqlite3 --port 8765` 启动镜台。`python3 -B projection_host.py screen --db screen.sqlite3 --port 8766` 启动外屏。两角色各有 `/health`，返回 `status` 及 `role`。`--peer` 可传对端的 HTTP 地址。原 `python3 -B -m viewer.http_service` 启动方式仍可用于普通业务。

`projection_lab.Node` 启动或重开同一个本地角色。`Relay` 允许用 `arm(method, path, "pause")` 暂停一次请求，放开该门的 `release` 后继续转发。用 `arm(method, path, "drop")` 可以在收齐上游成功回包后让客户端失答。转发目标可在角色重开后更新。外屏基线启动成功即可查就绪。三格数据、转发和重开夹具可用于增加新业务核验。

`.pointwise-runtime.json` 登记接口服务的 `start`、`readiness_path`、`setup`、`verify` 和 `demo`。初始核验先运行原套件，再运行三格普通场及两端转发演练。交付时更新核验与演示入口，使其实际调用停讲、出画和签册，并继续执行原回归。核验失败以非零退出码结束。
