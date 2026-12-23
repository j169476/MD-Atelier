# MD Atelier v0.3 精细编辑指南

本版目标是准确编辑二维版型。所有精细编辑都从同一份经过核对的原生板片 JSON 开始。普通检查不会自动生成 JSON。先查看[验收状态](ACCEPTANCE-v0.3.md)，正式服装先做工作副本。

## 一次编辑的顺序

1. 调用 `md_capabilities`、`md_document`，核对连接、工程、版本和修订。读取 `editApi` 与 `editOperations`。如果当前工程重要，在首次 JSON 导出前用 md_checkpoint 建立具名检查点。
2. 如果已有当前修订的拓扑，可以直接读取。否则用 `md_export` 的 `format="json"` 及最新 expectedRevision 显式导出。此版本可能更新 UUID。记录导出后返回的 revision。
3. 调用 `md_topology`。patterns 返回边、角点、曲线中间点和原生 ID，internals 返回内部线，seams 返回带方向的完整配对。可按 pattern 过滤或用 offset、limit 翻页。
4. 用 `md_help` 查询 editTopics 或某个操作。将 1–32 项精细操作交给 `md_edit`。此时尚未修改板片。检查预览、warnings、rebuild、create、remove、indexMap、seamsBefore 和 seamsAfter。
5. 核对计划后只提交一次 `md_apply`。插件重新导出当前拓扑，识别常规修订无法看见的手动编辑。在创建或拆除任何板片前先保存独立的 ZPRJ 检查点。
6. 提交后读取 readback。工作区保留修改后的状态，使用 `md_document` 的 saveAs 计划和 `md_apply` 另存最终版本。检查点保存的是操作前的工程。

## 如何定位

- 板片可用起始场景的数字索引、工具返回的 p_ 引用或唯一选择器，例如 `{"name":"Front"}`。板片选择器始终按计划开始时的快照解析。
- 角点 j 对应 lines[j].points[0]。边的两个端点不计入 control 序号。中间点 0 对应 lines[j].points[1]。顶点、边和曲线过点也可用各自的原生 ID 字符串。
- 内部线用该板片内的序号或 ID，缝线用组序号或唯一组名。整数指每一步执行时的当前顺序。插入、移除、镜像可能改变后续序号。字符串按 ID 或组名精确匹配。
- 重新打开工程或检查点后，MD 可能为同一条边和同一个点分配新 ID。即使两次回读的坐标相同，也要重新导出并获取当前引用。不要把之前的 ID 直接用于下一次编辑。
- 板片重建后会排在保留片后面。计划返回的 indexMap 从原始索引映射到预计的新索引。seamsBefore、seamsAfter 在计划中仍用原板片编号。执行后 readback.seamPairs 使用实际的新索引。每个端点为 `[板片索引,边索引,正向布尔值]`。
- 几何点用二维世界坐标，单位 mm，Y 向上，角度单位为度。内部线点列的 `[x,y,2]` 表示曲线过点。不要在末尾重复闭合形状的首点。

## 21 项操作

| 目标 | 操作 | 说明 |
| --- | --- | --- |
| 角点 | vertex.move | 用 to 指定绝对坐标，或 dx、dy 指定位移。相邻曲线点保留世界坐标。 |
| 角点 | vertex.insert | 直边按 t 比例或 to 插点。曲边指定 control 把曲线过点转为角点。 |
| 角点 | vertex.remove | 合并相邻边，保留曲线过点。至少三个角点。 |
| 曲线 | curve.set、curve.bend | 直接替换全部过点，传空数组拉直。bend 按弦长比例 t 和左法线偏移 offsetMm 构建一个过点。 |
| 曲线 | curve.insert、curve.move、curve.remove | 按有向边的过点序号或原生 ID 调整曲线。 |
| 内部线 | internal.create、internal.set、internal.remove | 新建、替换点列或闭合属性、移除指定内部线。 |
| 内部线 | internal.move、internal.copy、internal.transform | 平移、偏移复制、绕基点变换。 |
| 缝纫 | seam.add、seam.remove | 新增整边配对或移除单对缝线组。 |
| 缝纫 | seam.set、seam.reverse | 换边、改方向、反转 a、b 或 both。切换到另一块板片时须同时指定它的边号。 |
| 板片 | pattern.transform | 一片或多片共用基点。先缩放，再镜像、逆时针旋转、平移。内部线同步。 |
| 板片 | pattern.duplicate、pattern.remove | 复制带内部线的板片并变换，不复制外部缝合。删除板片需先拆缝或指定 dropSeams。不可删除最后一片。 |

## 调用示例

以下示例相互独立。revision 需要替换为现场返回值。以 Atlantic 前领中间的曲线过点为例，向下移动 8 mm。

```json
{
  "expectedRevision":"替换为导出后的修订",
  "operations":[
    {"op":"curve.move","pattern":{"name":"Front"},"edge":1,"control":1,"dy":-8}
  ]
}
```

以覆盖 x=0–200、y=950–1200 的矩形为例，增加一条线并复制，绕新线中心旋转 5°。假定开始时没有内部线。

```json
{
  "expectedRevision":"当前修订",
  "operations":[
    {"op":"internal.create","pattern":0,"points":[[20,1100],[100,1100]]},
    {"op":"internal.copy","pattern":0,"internal":0,"dy":-40},
    {"op":"internal.transform","pattern":0,"internal":1,"degrees":5}
  ]
}
```

替换缝纫组的配对边并反转 B 侧。必须先确认目标边号。

```json
{
  "expectedRevision":"当前修订",
  "operations":[
    {"op":"seam.set","seam":0,"a":0,"edgeA":1,"b":1,"edgeB":3},
    {"op":"seam.reverse","seam":0,"side":"b"}
  ]
}
```

两片围绕共同基点旋转。scaleX 和 scaleY 是倍率，省略时各自为 1。mirror 为 x 表示翻转 X 坐标，y 表示翻转 Y 坐标。镜像同时反转轮廓顺序和相应缝边方向，保持面朝向。

```json
{
  "expectedRevision":"当前修订",
  "operations":[
    {"op":"pattern.transform","patterns":[0,1],"pivot":[0,1000],"scaleX":1.02,"scaleY":1.02,"degrees":15,"dx":50}
  ]
}
```

## 预览与执行方式

- 蓝色轮廓是拟改的版型，橙色虚线为原始位置，紫色为内部线，绿色箭头表示拟改的缝纫方向。预览采用样条近似。控制点包围尺寸和折线周长只用于比较，最终弧长以 MD 回读为准。
- strategy 为 native 时，使用既有原生操作完成平移、增加内部线、复制板片或增加缝纫。复制操作会新建板片。strategy 为 rebuild 时，MD 会在工作副本内新增目标版、核对角点与面料、移除旧版并恢复相关整边缝纫。拆缝或调整配对时也可能需要替换其中一侧。
- 新增板片后，插件在移除原片前检查现有 UUID 和新增片的名称、角点、面料。按降序移除旧片。重建后检查曲线点、内部线、配对边、方向、保留片标识和可读属性。回读失败时尝试从保存的检查点再打开独立副本。checkpoint_reopened 只确认重开和计数，仍要人工核对。程序直接退出时无法保证自动恢复。
- 变换采用二维控制点几何。未指定 pivot 时采用所有目标轮廓角点和曲线过点的包围盒中心。镜像不会自动推断新的服装结构、材质纹理或三维穿着姿态。
- 预检会拒绝重复点、过短边、折线自交、越界内部线、重复缝合、关联边被切分后失去映射等情况。曲线的自交和内部线包含检查采用控制点折线近似，不保证实际样条完全有效。
- 仅支持可解析成单组单对整边的缝合。部分边、多对组、特殊内部线和自定义折叠属性不做强制重建。需要替换的板片带有剪口、关联、缝纫线迹、特殊形状或项目含针和分级时，会按可读证据阻止不可靠的替换。无法读取的状态仍有风险。
- 重建会改变原生 ID，可能重置三维垂坠、UV、锁定、冻结等无法完整回读的属性。保留原工程并按需重新模拟。尚未提供自定义折叠角、强度、局部缝纫和三维保真编辑。

## 可重复检查

在根目录运行 `npm test` 做离线检查，`npm run preview:edit` 用已脱敏的真实板片样本生成 PNG。使用 `npm run doctor -- --codex` 核对登记命令。在新的 stdio 连接中应能看到 17 个工具，包括 md_edit。旧对话若仍持有早期工具列表，可用新对话刷新。

实机脚本 `npm run test:edit` 会操作真实 MD，只接受刚新建的空白工程。它需要本机的 inbox/Atlantic.zprj，源码包未附带此原生工程。脚本会创建、复制、移除、缝合、镜像板片，建立和恢复检查点，另存领口调整后的 Atlantic 副本，最后回到空白场景。完整通过后才写入 runtime/acceptance-v03.json。中间进度在 runtime/acceptance-v03-progress.json，查看记录时核对时间。

实测中的受控异常和另存副本重开属于独立检查，常规脚本不向 MD 注入异常。遇到 checkpoint_reopened，先核对新工程路径和数量，再导出当前 JSON，用 md_diff 对比出错时返回的 checkpoint.id，检查 includesTopology 和具体差异。即使对比相等，也应重新读取引用并核对未覆盖的三维状态。
