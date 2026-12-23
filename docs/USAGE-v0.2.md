# MD Atelier v0.2 调用指南

示例里的工具名对应 MCP 调用，代码块只给出 arguments。工程使用二维世界坐标，Y 向上。板片、面料、顶点和边均从 0 编号，长度单位为 mm，面积单位为 mm²。普通读取不会主动导出板片 JSON。

## 先确认连接和对象

调用 `md_capabilities` 和 `md_document`，核对 `version`、`pluginVersion`、`sessionId`、`projectId`、`revision`、`path` 和 `unsaved`。在 2025.1.107 中，刚新建的工程名可能显示为字符串 `NULL`，文件路径返回 null。MD 重开插件会更新会话。通过插件新建、打开、恢复或检测到外部工作路径改变会刷新工程 ID。插件另存和自动检查点保持逻辑工程 ID。

`md_inspect` 默认展示 scene。示例读取 Front 的顶点、边、原生属性及安排信息。

```json
{"section":"geometry","pattern":{"name":"Front"}}
```

| 分区 | 可读内容 |
| --- | --- |
| scene、geometry | 名称、引用、面积、层、粒子间距、面料、布纹、缩水、网格、碰撞厚度、缝线组号等。geometry 另含 points、vertices、edges 和 arrangement。 |
| selection | 仅当前选中板片。摘要的 selected 是板片索引数组。 |
| fabrics | 面料、正面颜色和材质字段、使用它的板片索引。 |
| avatars、arrangements | 人台名和数量、原生安排点。人台名称可能为空，不能据此推断无人台。 |
| seams | 原生组名、索引、涉及板片。实际缝合区间由 md_topology 提供。 |
| simulation | 原始质量参数、动画帧、视点等，仅展示本版可读数据。 |

- 用 `query` 匹配名称，`offset`、`limit` 翻页。下一页由 `nextOffset` 给出，null 表示已结束。arrangements 未指定分页时保留旧版完整返回。板片分区可用 `fabric`、`selectedOnly` 筛选。
- 板片可用数字索引、直接的 `p_…` 引用，或仅有一个字段的 `{"name":"Front"}`、`{"ref":"…"}`、`{"uuid":"…"}`、`{"nativeId":1418}`、`{"index":0}`。面料同理，使用 `f_…`，无 nativeId。名称精确匹配，出现同名时拒绝。计划内旧式 `ref` 仍能指向同批前面创建的板片。场景选择器以计划开始时的快照解析。
- `refScope=nativeUUID` 表示引用与会话、工程、UUID 和可用的原生 ID 绑定。普通改名和平移后可复用。缺少唯一 UUID 时，`refScope=revision` 只对当次修订有效。注意该版面料往往没有可读 UUID。切换工程、重新连接、导出 JSON 或手动改动后请重读。
- null、`unavailable` 和 `gaps` 表示当前没有可靠读数。原生编号不能当作跨工程或跨会话的永久 ID。修订只覆盖可读状态，同路径重开、未公开的内部线变动及三维手动编辑未必会改变修订。

## 按边和顶点测量

以下每行分别是一次 `md_measure` 参数。角度的第二个点是顶点，返回 0 到 180 度。点可用坐标或板片角点。弧长取自 MD，边组按所列边长求和，禁止重复边号，不要求边连续。

```jsonl
{"kind":"distance","points":[{"pattern":0,"point":0},{"pattern":0,"point":1}]}
{"kind":"angle","points":[[0,0],[100,0],[100,50]]}
{"kind":"edge","pattern":{"name":"Front"},"edge":4}
{"kind":"edges","pattern":0,"edges":[0,2]}
{"kind":"perimeter","pattern":0}
{"kind":"area","pattern":0}
{"kind":"bounds","pattern":0}
{"kind":"compare","a":{"pattern":{"name":"Front"},"edges":[4]},"b":{"pattern":{"name":"Back"},"edges":[6]},"toleranceMm":0.05}
```

`compare` 的 deltaMm 为 A 减 B，absoluteMm 为绝对差。默认容差 1 mm。包围盒 widthMm、heightMm 优先用原生尺寸，cornerMin、cornerMax 仅统计角点。曲线极值可能落在角点间。读取失败时按来源字段识别角点估计。轮廓面积按 MD 返回值保留两位，轻微平移会引起浮点波动。

## 检查缝合和内部线

1. 先读 `md_diagnose` 和 `md_topology`。如后者 `available=false`，仅凭现场可知道缝线组和关联板片。若任务需要并允许导出，向 `md_export` 传 `{"format":"json","expectedRevision":"替换为当前修订"}`。此操作可能改写原生 UUID，随后重新读对象引用和修订。
2. JSON 只在导出时从同一份字节校验 SHA-256、计数、形状 ID、名称、边号、端点和可用组名。匹配后将解析结果缓存在当前插件会话，限 16 MiB。修订变更时缓存失效。导出文件可另用 `md_verify` 核对磁盘哈希。无法匹配时检查 `topologyError`。
3. `md_topology` 的 `{"section":"patterns","pattern":0}` 读取轮廓控制点和内部线。用 `{"section":"seams"}` 读取起止参数、方向、边号和长度。区间按累计原生边长换算，仅完整单边匹配时给出 edge。多边、局部或内部线缝合可能返回 null。已有缝线且缺少可靠匹配时，阻止在两块既有板片间新增缝合，避免重复。
4. `md_diagnose` 检查外轮廓、退化边、板片与面料引用、重复缝合、两侧长度差。长度差只给出警告，放量和抽褶可能需要它。曲线或超过 512 个角点的外轮廓跳过自交判定并返回 gaps。未覆盖完整三维穿插、姿态或布料物理。
5. `pattern.internal` 检查全部直线段和闭合段，允许触边，拒绝凹口穿越和明确越界。遇到曲线时默认 strict 停止。若可接受近似，先导出当前 JSON，再显式加 `"curvePolicy":"controlPolygon"`。插件用曲线点之间的折线判断并在计划中给出 warnings，无法保证实际样条完全在片内。

## 打开、另存、对比和恢复

用 `md_document` 的 status、history 读取工程和检查点。下列四种写入参数会返回计划。确认 `replacesScene`、`autoCheckpoint`、`operations` 后，给 `md_apply` 传一次 `{"planId":"计划 ID"}`。也可以通过 `md_plan` 单独提交同名的 project 操作。

```jsonl
{"action":"open","asset":"inbox/Atlantic.zprj","expectedRevision":"当前修订"}
{"action":"saveAs","name":"Atlantic-v2","expectedRevision":"当前修订"}
{"action":"restore","checkpointId":"检查点 ID","expectedRevision":"当前修订"}
{"action":"new","expectedRevision":"当前修订"}
```

- 计划不写入工程。切换前先归档。打开和恢复均从工作副本载入。saveAs 在独立目录使用指定文件名，返回当前 path 及 results[0].artifact。后续自动检查点可能再次切换工作路径。保存最终成果时确认最新 path 和归档文件。
- `md_checkpoint` 可传 `{"action":"create","label":"改袖口前","note":"原版","expectedRevision":"当前修订"}`。v0.2 另存经过哈希记录的 scene.json。history 和 list 支持 offset、limit。旧检查点仍可校验和恢复，但缺少快照时无法直接比较。
- `md_diff` 接受 `{"fromId":"检查点 ID"}`，可加 toId 对比另一检查点。优先按唯一 UUID，随后按唯一名称匹配，匹配依据见 matchedBy，无法确定的对象按移除和新增报告。比较几何、属性、分配、板片的缝线组号、数量及人台名。忽略路径、会话、选择、网格、模拟及三维姿态。可读字段相同不保证整个 ZPRJ 完全相同。
- `md_apply.readback` 合并同批后续设置，检查最终可读字段和计数。内部线、模拟、安排或某些开关仅凭调用返回值无法完整核实。出现 `possibly_partial` 时先检查 checkpoint、completed 和当前现场。未知结果禁止自动重放。

## 对照预期

下面是一次 `md_verify` 参数。seamPairs 和 internalCount 通常需要先成功绑定当前拓扑。可选 `present:false` 用于断言某对边不存在。浮点字段默认容差 0.01，面积单独使用 0.1 mm²，可用 tolerance 和 areaToleranceMm2 调整。计数、索引、布尔值和名称精确匹配。

```json
{
  "expect": {
    "patternCount": 2,
    "seamCount": 4,
    "patterns": [{"target":{"name":"Front"},"fields":{"edgeCount":8,"fabric":0}}],
    "fabrics": [{"target":0,"fields":{"color":"#17536F"}}],
    "seamPairs": [{"a":0,"edgeA":0,"b":1,"edgeB":2}]
  }
}
```

出现明确不符为 failed。所有观测都缺失为 unverified，仅部分可验证为 partial，全部匹配为 passed。诊断还需单独查看 warnings。对文件用 `{"category":"checkpoints","id":"检查点 ID"}` 或 exports，核对主文件和清单内配套文件的 SHA-256。文件完整性与场景断言分开执行。
