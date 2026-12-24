# MD Atelier 工具参考

[返回项目主页](../README.md) · [基础操作参数](../core/operations.json) · [精细编辑参数](../core/edits.json) · [v0.2 计划](PLAN-v0.2.md) · [v0.3 计划](PLAN-v0.3.md)

MD Atelier 参考 [PS-Atelier](https://github.com/j169476/PS-Atelier) 的分层设计，将 MCP 服务、应用插件和工作流程分开。插件运行于 MD 内置的 Python 环境。其他支持 stdio 的客户端也可以运行 `node <绝对路径>/apps/mcp/main.mjs`。

## 工具

| 工具 | 用法 |
| --- | --- |
| `md_capabilities` | 确认连接、MD 版本、会话、活动工程、修订和支持的操作。 |
| `md_help` | 空参数返回主题列表。传 `topic` 获取字段、限制和示例，包括 `avatar.import`、`uv.layout`、`md_export` 与 `simulate`。离线也能使用。 |
| `md_inspect` | 默认读取板片、面积、面料和缝线。`section` 取 `geometry` 读取角点及边长，取 `arrangements` 读取人台安排点。用 `pattern` 指定单片或用 `offset`、`limit` 翻页。 |
| `md_assets` | 在 `inbox/` 和本机 MD 公共素材库中按 `extension`、`query` 搜索 AVT、OBJ、MDD、PC2、ZFAB、ZPAC、ZPRJ。 |
| `md_animation` | `status` 读取时间轴，`bind`、`range`、`seek`、`record` 生成单独计划，`progress` 和 `cancel` 按 `recordingId` 查询或停止。详见[动画工作流](USAGE-v0.5.md)。 |
| `md_view` | 默认返回 MD 原生 3D PNG。`view="2d"` 根据活动工程角点绘制轮廓。另传 JSON 的 `exportId` 可读取已校验的导出数据，近似绘制样条。 |
| `md_plan` | 校验参数、几何、引用、输入文件和当前修订。创建板片时返回初始轮廓预演，不做物理求解。 |
| `md_apply` | 消耗一次性 `planId`，按顺序操作 MD，返回检查点和更新后的修订。`results` 中的 `simulate` 项包含步数依据、网格签名、位移和分片拉伸。 |
| `md_job` | 用 `sessionId` 和 `jobId` 查询任务，不重新执行。 |
| `md_checkpoint` | `action="create"` 且提供 `expectedRevision` 时保存 ZPRJ。`action="list"` 列出最近 30 个。 |
| `md_export` | 传 `expectedRevision` 和 `format`，可选 `zprj`、`zpac`、`obj`、`fbx`、`glb`、`png`、`json`、`animation`。动态包需 `recordingId`，可选 `makeBlend`。静态网格默认只导出服装，OBJ、FBX 默认毫米，GLB 默认米。参见 [OBJ 轴向、UV、材质、贴图包和检查](USAGE-v0.4.md)。 |
| `md_verify` | 传 `expect` 核对场景字段，或传 `category` 与 `id` 比对导出物或检查点的 SHA-256，含配套文件。 |

### 工程、拓扑和精细编辑

| 工具 | 用法 |
| --- | --- |
| **md_edit** | 基于同一修订已导出的板片 JSON 生成编辑计划，返回二维预览、受影响板片、重建列表和缝合映射。用 md_apply 提交。参见[精细编辑指南](USAGE-v0.3.md)。 |
| **md_document** | 查看状态或历史。new、open、saveAs、restore 生成单独计划，用 md_apply 提交。工作路径与归档副本分开。 |
| **md_topology** | 读取当前修订已验证的板片 JSON，提供曲线点、内部线、剪口、缝纫区间、边号及方向。没有匹配文件时返回 available=false。 |
| **md_measure** | 点距、角度、原生单边或多边弧长、周长、面积、包围尺寸及边组长度差。 |
| **md_diagnose** | 检查轮廓、面料分配、引用、重复缝纫、缝边长度差，分列错误、警告与未覆盖项。 |
| **md_diff** | 从一个检查点对比当前场景或另一检查点。只比较可观测字段，不切换工程。 |
| md_inspect | 支持 selection、fabrics、avatars、simulation、seams 等分区和分页。板片可用索引、唯一名称、原生编号、UUID 或返回的 ref 寻址。 |
| md_checkpoint | 创建时可加 label、note。归档包含场景快照及哈希。list 和 md_document 的 history 支持翻页，默认最近 30 项。 |
| md_apply、md_verify | 检查提交后的 readback，再按字段、内部线数量、缝纫配对或文件哈希复核。区分 passed、partial、failed、unverified。 |

### 一个最小计划

调用 `md_inspect` 后，把返回的 `revision` 填入 `md_plan`。下例创建一个 200 × 250 毫米的板片，`ref` 用于同一计划内的引用。

```json
{
  "expectedRevision": "替换成上一步返回的修订",
  "operations": [
    {
      "op": "pattern.create",
      "name": "Pocket",
      "ref": "pocket",
      "points": [[-100,1200],[100,1200],[100,950],[-100,950]]
    },
    {"op": "pattern.set", "pattern": "pocket", "particleDistance": 10}
  ]
}
```

核对计划后，将 `planId` 传给 `md_apply`。板片和边索引从 0 起算，二维坐标使用毫米，Y 向上。`[x,y,2]` 是样条点。末尾不重复起点。每个计划最多 32 项，10 分钟内有效，总模拟步数最多 300。ZPRJ 打开和恢复、其他素材导入分别单独计划。需要恢复时使用 `{"op":"project.restore","checkpointId":"检查点 ID"}`。

### 完整样例

在无板片、无人台、仅一块默认面料且无未保存更改的空白工程中运行 `npm run demo`。该命令会实际修改当前场景。它先保存空白检查点，再载入本地 `FV2.1_Mannequin.avt`，创建前后片，摆放并缝合两肩与两侧，先模拟 110 帧，再把粒子间距从 15 调到 10 毫米并模拟 120 帧，最后保存并校验 ZPRJ、PNG 和 GLB。模拟结果可能因设置与硬件略有差别。

## 工作副本、恢复和边界

- Codex 通过本地 stdio 调用 Node 服务，服务与 MD 插件通过 `runtime/sessions/` 交换 JSON。插件在 MD 主线程每 150 毫秒最多接收一个任务。没有监听网络端口，也没有向模型开放任意 Python 执行。只在可信、非公共可写的目录使用。MCP 客户端可能将预览、路径和返回数据发送给模型。
- 实机测试发现，MD 会在 ZPRJ 和 ZPAC 中写入账号名，工程内还可能含本机路径。分享前请检查原生文件的元数据。公开分享时请检查所有配套文件。
- 修改已有板片或人台前，通常会自动保存检查点。以计划的 `autoCheckpoint` 为准。MD 的 ZPRJ 导出会改变当前保存路径，因此插件先保存到 `runtime/work/`，再复制到 `runtime/checkpoints/` 或 `runtime/exports/`。按 Ctrl+S 更新工作副本。重要成果请保留 `artifact.path` 所指文件及配套资源。
- 打开 `inbox/` 中的 ZPRJ 和恢复检查点都会切换工程，实际载入的是独立副本。只导入可信素材。外部纹理等引用仍依赖原工程的资源组织。
- `revision` 汇总当前会话、写入序号、工程路径、板片几何和属性、面料、模特名及缝线等可读字段。它无法覆盖所有手动 3D 调整、姿态和物理参数。执行计划时避免同步手动编辑。这个版本导出板片 JSON 可能重分配板片 UUID，导出后应使用最新修订。部分人台返回空名称。
- 原生批量调用无法保证整体回滚。出现 `possibly_partial` 时先查 `completed` 和 `checkpoint`，再检查现场。在约 18 秒后仍未完成的请求可用 `md_job` 继续查询。`unknown` 表示暂时无法判断，避免重放。MD 长时间模拟或弹窗期间心跳可能暂停。重开插件前先确认没有进行中的任务。
- `runtime/` 包含运行记录、预览、检查点及工作副本，文件会累积。整理前先确认活动路径、备份需要的文件并关闭 MD，保留 `runtime/MD_Atelier.py`。取消注册可执行 `codex mcp remove md_atelier` 并在 MD 插件管理器里移除对应条目。
- 目前聚焦 Windows 2025.1.107。2D 图是结构示意图。对复杂曲线、缝合方向和穿插情况，以 MD 中的几何回读和模拟结果为准。

### 开发参考

[MD 版本变更](https://developer.marvelousdesigner.com/changelog.html) · [Python 编辑器](https://developer.marvelousdesigner.com/python.html) · [插件注册](https://developer.marvelousdesigner.com/register.html) · [原生 API](https://developer.marvelousdesigner.com/list.html) · [选项类型](https://developer.marvelousdesigner.com/optiontype.html)
