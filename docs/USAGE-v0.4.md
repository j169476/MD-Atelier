# v0.4 · OBJ 人台、UV、材质和模拟验证

[项目主页](../README.md) · [工具参考](TOOLS.md) · [验收记录](ACCEPTANCE-v0.4.md) · [原生选项](https://developer.marvelousdesigner.com/optiontype.html) · [原生 API](https://developer.marvelousdesigner.com/list.html)

使用 `md_capabilities` 确认 `connected=true`、`pluginVersion=0.4.0`，查看 `obj.native` 和 `simulationEvidence`。通过 `md_help` 的 `avatar.import`、`uv.layout`、`md_export`、`simulate` 主题获取参数。以下 JSON 里的 `<revision>` 需要换成当前修订。

`md_plan` 只生成计划。检查计划的对象、`warnings` 和 `autoCheckpoint` 后，把 `planId` 交给 `md_apply`。每次提交或导出后使用最新的 `revision`。操作超时且状态为 `running` 时，拿原来的 `sessionId`、`jobId` 调用 `md_job`，避免重复提交。

## 把 OBJ 追加为碰撞人台

将获准使用的 OBJ 放入当前安装目录的 `inbox/`。用 `md_assets` 查询 `{"extension":"obj","query":"collider"}`。使用返回的相对路径，单独调用 `md_plan`。以下例子仅适用于源文件单位为厘米、需要将坐标变换为 (x, z, −y) 的模型。

```json
{
  "expectedRevision": "<revision>",
  "operations": [{
    "op": "avatar.import",
    "asset": "inbox/collider.obj",
    "unit": "cm",
    "axes": ["X", "Z", "-Y"],
    "translationMm": [0, 0, 0],
    "autoTranslate": false
  }]
}
```

- `unit` 可选 `mm`、`cm`、`m`、`in`、`ft`，默认毫米。自定义 `scale` 与 `unit` 互斥，范围 0.0001–1000。导入时表示每个文件单位对应多少毫米，导出时表示每毫米对应多少文件单位。
- `axes` 按输出 X、Y、Z 的顺序指定输入轴。每个字母恰好用一次，负号反转方向。默认同向 XYZ。`translationMm` 使用目标坐标系毫米，单轴范围 ±100000。精确对位时保持 `autoTranslate=false`。
- 核对计划的 `obj.sourceBounds`、`vertexCount`、`faceCount`、`scale` 和 `assetSha256`。源包围盒使用文件单位。提交前会复查输入，保存工程检查点，用 `ImportOBJW` 以 `bAdd=true`、`ImportObjectType=0` 追加。检查 `avatarCount`、既有人台、版片点位、面料分配和缝合数量。需要复核坐标时可单独导出人台，查看 `artifact.obj.bounds`。多个人台会合并统计范围。
- 碰撞几何只读取 OBJ 的 `v` 和 `f`，支持负索引和带斜线的面索引。忽略外部材质、纹理和脚本引用，不保留源 UV、骨骼、动画或 AVT 安排点。人台单独导出时可能正因缺 UV 返回 `partial`。需要原生人台时，`avatar.import` 仍接受仅含 `asset` 的 AVT 请求。

## UV 布局和导出分开执行

**沿用原 UV** 时直接 `md_export`。已有布局适合单图块时也能直接烘焙。`unifiedUV` 调用 MD 的统一 UV 导出选项。跨图块布局可能仍输出多套纹理。

**需要重新排进 0–1** 时，在允许修改 UV 的工作副本上单独提交以下 `md_plan`。这一步改变当前服装的 UV，自动保存检查点。`fit` 缩放当前排布，`pack` 重新排列版片并允许直角旋转，`margin` 是图块边长的 0–0.25 倍，默认 0.01。适配器为 MD 2025.1.107 转换了两种原生接口的间距单位。

```json
{
  "expectedRevision": "<revision>",
  "operations": [{"op":"uv.layout","mode":"pack","margin":0.01}]
}
```

在 `md_apply.results[0].uv` 中核对 `complete`、`insideUnitTile`、`bounds`。有意使用多图块的工程请跳过重排。范围检查不能证明各岛没有重叠。

**原生导出并打包** 时直接调用 `md_export`。以下请求只导出服装，生成 2K 六通道贴图。仅需统一坐标时，设 `createUnifiedTexture=false` 并移除 `maps`、`textureSize` 等烘焙选项。

```json
{
  "expectedRevision": "<revision>",
  "format": "obj",
  "unit": "mm",
  "singleObject": false,
  "includeGarment": true,
  "includeAvatar": false,
  "thin": true,
  "unifiedUV": true,
  "maps": ["diffuse", "normal", "roughness", "metalness", "opacity", "displacement"],
  "textureSize": 2048,
  "relativeMargin": true,
  "bakeMargin": 0.01,
  "fillSeamSize": 10,
  "infiniteSeams": false,
  "excludeAmbient": true,
  "diffuseColorCombined": true,
  "packageZip": true
}
```

| 选项 | 用法与边界 |
| --- | --- |
| `includeGarment`、`includeAvatar` | 默认只导出服装。只导出人台时一项设为 false，后一项设为 true。 |
| `unit`、`scale`、`axes` | 与导入使用相同的单位和轴表示方式。OBJ 默认毫米。 |
| `singleObject`、`thin` | 默认均为 true。设为 false 分别请求分组、厚网格。 |
| `includeHidden`、`includeInternal` | 对应原生隐藏对象和内部形状选项。 |
| `weld` | 默认 `native`。仅在 `obj.native.explicitWeld=true` 时尝试 `welded` 或 `unwelded`。本机 2025.1.107 未绑定可写的 `WELD_TYPE` 枚举，显式要求会报错。 |
| `unifiedUV`、`createUnifiedTexture` | 默认不启用统一 UV。启用后默认烘焙漫反射。 |
| `maps`、`textureSize` | 可选示例中的任意非空、不重复子集。尺寸为 128 到 8192 间的 2 的幂，默认 2048。 |
| `bakeMargin`、`relativeMargin` | 相对间距范围 0–1。关闭相对模式时使用绝对值，不能大于贴图边长。 |
| `fillSeamSize`、`infiniteSeams` | 填边宽度为 0 到半张贴图的整数像素，也可请求无限填边。 |
| `diffuseColorCombined`、`excludeAmbient` | 请求合并漫反射颜色、去除环境光。对已烘焙颜色避免重复施加色调，按需移除残留的 `Ka` 和 `map_Ka`。 |
| `opacityMap`、`metadata`、`exportFabric` | 转发 MD 原生选项。烘焙不透明度使用 `maps` 中的 `opacity`。各格式是否另写元数据或面料文件以 `artifact.files` 为准。 |
| `packageZip` | 为 true 时将 OBJ、MTL 和输出目录内的配套文件打入 `garment.zip`。设置、校验清单和本机工作路径不作为附加清单放入压缩包。 |

`artifact.path` 指向 OBJ，`artifact.files` 列出贴图、MTL 和可选 ZIP。`artifact.obj` 返回实际顶点数、面数、包围盒、UV 引用、面中心所在图块、材质名、各通道文件与 PNG 尺寸。插件只用本次导出目录内的文件修复引用，保留贴图参数，移除无法解析的路径并报告缺失项。单图块、仅服装且通道唯一时才补齐原生 MTL 省略的贴图指令。多图块或混合人台时不会猜测材质归属。

先查看 `artifact.obj.verification`、`warnings`、`issues`、`missingTextures`，再调用 `md_verify`，传 `{"category":"exports","id":"<artifact.id>"}` 复算最终文件的 SHA-256。哈希一致仅表示文件未变。不同导入器对 `map_Pr`、`map_Pm` 和 `disp` 的支持有差异，检查目标软件实际连接的节点。公开分享前检查原生元数据。

## 模拟证据

```json
{
  "expectedRevision": "<revision>",
  "operations": [{"op":"simulate","steps":10,"stepMode":"counted","stretchLimit":1.2}]
}
```

每个计划总计 1–300 步。`md_apply.results` 中对应 `simulate` 的项包含下列字段。一次计划可以有多个动作，顶层 `verification` 汇总整批检查。

| 字段 | 解释 |
| --- | --- |
| `requestedSteps`、`completedSteps`、`stepEvidence`、`successfulCalls` | 默认 `counted` 按 `Simulate(1)` 成功回执计数。`batch` 一次提交多步，返回布尔回执时 `completedSteps=null`。`solverCounterAvailable=false` 表明 MD 没有提供独立步数读数。 |
| `before`、`after`、`topologyMatches` | 在步骤前后各临时导出一次只含服装的薄网格，单位为毫米，包含隐藏版片。记录顶点数、面数、有序面索引的 SHA-256 和分组与面角 UV 的对应签名。临时文件在采样结束后清理。 |
| `comparable`、`displacementMm` | 只有拓扑和对应关系都通过才比较同索引顶点。统计三维欧氏距离的数量、最小值、中位数、P90、P95、P99 和最大值，分位数用线性插值。 |
| `patterns[]`、`unmatchedPatterns` | 按 OBJ 组统计，版片名唯一匹配时才给出从 0 开始的 `pattern`。重名或无法匹配时保留组数据并标明不确定性。 |
| `patterns[].stretch` | 去重网格边，计算本轮结束长度除以开始长度。`limit` 默认 1.2，允许 1–100。`aboveLimit` 为严格超过阈值的边数。`worstAboveLimit` 给出超限最严重那条边的两个临时 OBJ 顶点编号（从 1 开始）、前后长度和倍率。零长度基准边单独计数。这个指标不能代替材料应变、穿插或合身度判断。 |

`state=changed` 且逐步有回执、分组均确认时，`verification=passed`。网格静止（`stationary`）、拓扑变化（`topology_changed`）、对应关系不足（`correspondence_unverified`）、采样失败（`unavailable`）、分组歧义或多步批处理都会返回 `partial` 和 `issues`。无法比较时 `displacementMm=null`，不填零。静止可能意味着衣服已经稳定。验证通过也可能存在超限拉伸，需要单独检查。

原生调用失败时任务报错，`simulation` 中保留已确认步数、`failedCall` 和失败状态。查阅 `completed`、`checkpoint`，重新检查现场后决定如何继续。逐步执行与一次性批量执行的耗时和物理轨迹可能不同。
