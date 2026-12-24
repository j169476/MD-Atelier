# v0.5 · 动画人台、时间轴与动态服装

[首页](../README.md) · [实测记录](ACCEPTANCE-v0.5.md) · [静态 OBJ 与 UV](USAGE-v0.4.md) · [工具表](TOOLS.md)

## 连接和依赖

先读 `md_capabilities`、`md_help({"topic":"md_animation"})` 和 `md_animation({"action":"status"})`。确认 `pluginVersion` 为 `0.5.0`，检查 `animation.native` 和 `animation.blenderAvailable`。本版以 Windows MD Enterprise 2025.1.107 为验收目标。

- `bind` 使用本机 Blender 把点缓存转换为 Alembic，`makeBlend=true` 使用同一后台程序生成可播放工程。支持 Windows 标准安装路径。自定义安装请在启动 MD 前设置环境变量 `MD_ATELIER_BLENDER`，值为 `blender.exe` 的绝对路径。实测 Blender 5.3.1，需包含 NumPy 和 Alembic 支持。
- 已有动画的帧定位、录制、查询、取消以及基础 OBJ + MDD 交付不要求 Blender。转换进程以出厂设置和隔离的用户目录运行。MCP 不接收可执行文件路径或脚本文本。
- `bind`、`range`、`seek`、`record` 分别请求 `md_animation` 的计划。把例子中的 `<revision>` 换成最新修订，审阅计划及警告后用 `md_apply({"planId":"<planId>"})` 单次提交。`status`、`progress` 和 `cancel` 直接调用。若长任务先返回 `running`，用同一个 `sessionId` 和 `jobId` 查询 `md_job`，等待计划提交完成，再获取 `recordingId`。不要重复提交。

## 1. 给已有 OBJ 碰撞人台加载缓存

先用 `md_inspect` 的 `avatars` 分区确认目标索引。将可信模型和缓存放进当前安装目录的 `inbox/`，通过 `md_assets` 找到相对路径。缺少静态人台时，先用 v0.4 的 `avatar.import` 追加它。以下请求假设人台使用毫米和 MD 的 Y 向上坐标系。

```json
{
  "action": "bind",
  "expectedRevision": "<revision>",
  "avatar": 0,
  "asset": "inbox/walk.mdd",
  "referenceObj": "inbox/body.obj",
  "unit": "mm",
  "axes": ["X", "Y", "Z"],
  "translationMm": [0, 0, 0]
}
```

- `avatar` 从 0 起算。只选可按连续顶点与面块分离的 OBJ 碰撞人台。多个人台的网格块数量与人台数量不一致时拒绝操作，建议在独立工作副本中保留目标人台。
- MDD 使用大端标准点缓存和文件内时间戳。PC2 使用小端 v1 格式，另传 `fps` 指明源帧率（1–240）。时间从第一份样本算起，依时间戳线性插值到 30 fps。原时间偏移不会变成 MD 的负帧。支持 2–100000 个样本、3–4000000 个点，转换后的时间轴最多 100000 帧。
- `unit` 和 `scale` 二选一。`axes` 依次指定输出坐标取自哪根输入轴，可带负号。偏移始终使用毫米。缓存和参考 OBJ 应使用一致的源坐标系。若静态人台曾自动对齐地面，应先核准平移量。
- 默认逐点核对首帧与当前静态碰撞体。首帧姿势不同可提供 `referenceObj`，此时用参考模型比对静态人台。缓存本身没有点 ID，必须来自相同点序的模型。仅点数相等不足以证明对应关系。
- 本机构建的通用 `ImportFileW` 直接导入 MDD 返回失败。插件先核对输入和当前几何，再用原网格的面与点序在后台生成动画副本。保存检查点后调用 MD 原生 `ImportAlembic` 追加，首、中、末帧分别导出人台并检查点位和面。最大坐标距离须在 0.05 mm 内。通过后按原索引移除静态人台，重新读回剩余人台、版片和缝合数。查看 `samples`、`avatar`、`checkpoint`、`timeline`，后续使用新索引。
- 这是替换式绑定。原人台的 ID、材质、骨骼和安排点不保留。不要将它用在需要完整角色属性的 AVT 上。动画转换和打包各有 30 分钟的后台进程超时。出现 `possibly_partial` 时先查看检查点和实际场景，避免重复追加。

## 2. 播放、模拟和定位

```json
{
  "action": "range",
  "expectedRevision": "<revision>",
  "playback": [0, 90],
  "simulation": [10, 80]
}
```

两个区间均含首尾帧，起点必须小于终点，使用 0–99999 的整数。播放区间由 MD 原生起止帧接口写入和回读。模拟区间仅在当前插件会话和工程中有效，必须包含在播放区间内。只设置播放区间会让模拟区间同步到该范围。重连插件或切换工程后重新检查区间。

```json
{"action":"seek","expectedRevision":"<revision>","frame":25}
```

`MoveAnimationFrame` 会定位已有动画，返回 `timeline.frame`。定位不会为尚未录制的服装补算物理运动。`timeline.fps` 表示人台转换采样率及默认导出帧率。当前 API 没有提供工程帧率的独立读数。

## 3. 预备段、连续录制、进度和中途取消

先准备好服装、缝合、起始姿势和 UV。需要重新排入一个图块时，先在工作副本上执行 `uv.layout`。在录制阶段选定静态材质与烘焙参数，所有帧共享首个正式帧的拓扑、材质和 UV。

```json
{
  "action": "record",
  "expectedRevision": "<revision>",
  "preRoll": 10,
  "outputFps": 30,
  "unifiedUV": true,
  "textureSize": 1024,
  "maps": ["diffuse", "normal", "roughness", "metalness", "opacity", "displacement"]
}
```

本例从第 0 帧开始预备，推进 10 次后，保存第 10–80 帧，共 71 帧。预备段必须放得进播放范围。`preRoll=0` 时直接收录起始姿势。`outputFps` 取 1–240 的整数，默认 30，只设置导出时间基准，不改变 MD 求解参数。未启用 `unifiedUV` 时省略烘焙参数。

提交前会创建工作副本和检查点。录制会写入原生服装动画缓存，可能覆盖原有动画。`md_apply` 返回的 `recordingId` 用于跟踪这次录制。提交成功时仍处于进行中，核对最终结果请读进度。

```json
{"action":"progress","recordingId":"<recordingId>"}
```

- `preroll` 为预备段，`recording` 为正式采样，`completed` 为结束，`cancelled` 为已取消，`failed` 和 `interrupted` 需要检查现场。`progress` 是 0–1 的总进度。`currentFrame`、`preRollCompleted`、`nativeAdvances`、`capturedFrames` 和 `lastCapturedFrame` 分别表示当前帧、已推进的预备段、原生帧推进次数、已写入的帧数及最后一帧。
- 在 MD 主线程每个处理周期调用一次原生录制接口，核对播放头恰好前进一帧。正式帧均核对有序面索引、组名和面角 UV。检查失败时停止，不会把不可比数据拼成点缓存。帧采样和贴图烘焙需要时间，运行速度不等同于时间轴帧率。
- 录制期间避免手动编辑、切换工程或拖动播放头。MCP 拒绝冲突写操作。若原生调用耗时，取消会在当前工作单元完成后执行。
- 停止时直接调用以下请求，复查状态和帧数。工程中的原生录制结果和磁盘上的已完成帧保留。重新录制会创建新的 ID。

```json
{"action":"cancel","recordingId":"<recordingId>"}
```

## 4. 导出并在 Blender 中使用

使用完成后的最新修订调用 `md_export`。只想要基础包时省略 `makeBlend`。对有至少两个正式帧的已取消录制，可明确传 `allowPartial=true`，导出会注明实际末帧和 `partial` 状态。失败或中断的录制不能按成品导出。

```json
{
  "expectedRevision": "<revision>",
  "format": "animation",
  "recordingId": "<recordingId>",
  "makeBlend": true
}
```

`artifact.path` 是动画 ZIP。检查 `artifact.animation.verification`、`issues` 和 `warnings`。用 `md_verify` 的 `category=exports` 和 `id=artifact.id` 复核最终清单哈希。解压整个包，再打开 `garment.blend`。

| 文件 | 含义 |
| --- | --- |
| `garment.obj`、`garment.mtl`、贴图 | 仅薄服装网格，包含隐藏版片，毫米、Y 向上。保留原组、点序、面角 UV 和材质。 |
| `garment.mdd` | 按上述 OBJ 的原始顶点顺序输出每帧绝对坐标，时间戳从 0 开始。独立导入时禁止焊点、重排或更改点数。 |
| `motion.json` | 记录 MD 首末帧、帧率、预备段、顶点及面数、两种签名和材质信息。 |
| `garment.blend`、`piece-*.mdd`、`blender.json` | 启用 `makeBlend` 时生成。按 OBJ 组分件，每件用独立相对路径的 Mesh Cache 修改器。Blender 使用米、Z 向上，`md_vertex_index` 属性保留原始零基顶点编号。 |

Blender 工程重建常见 MTL 颜色和六种 PBR 贴图连接。源文件没有置换的物理尺度，置换节点默认强度为 0。需要实际位移时根据资产调整。逐帧几何验证不保证渲染器材质外观完全相同。大型工程要为缓存、工作副本、临时转换和 ZIP 预留磁盘空间。分享前检查素材权限及工程元数据。

### 开发与复核

空白 MD 中运行 `npm run test:animation`。将生成的 ZIP 解压到其他目录，再用独立 Blender 验证每一帧。下例假设 `blender` 在 PATH 上。

```powershell
blender --background --factory-startup --disable-autoexec --python-exit-code 1 --python scripts/verify-blend.py -- "D:\GarmentTest"
```

[MD 动画文件导入](https://support.marvelousdesigner.com/hc/en-us/articles/47358364600601-Animation-Import) · [MD Python API](https://developer.marvelousdesigner.com/list.html) · [Blender Alembic 导出](https://docs.blender.org/api/5.0/bpy.ops.wm.html) · [Blender Mesh Cache](https://docs.blender.org/api/main/bpy.types.MeshCacheModifier.html)
