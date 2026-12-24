# MD Atelier

**简体中文** · [English](README.en.md)

让 **Codex 操作 Marvelous Designer（MD）**。用自然语言告诉 Codex 想怎么改衣服，它就能在你打开的 MD 工程里读取版片、量尺寸、修改轮廓和缝纫，再把实际改动展示给你。

MD Atelier 通过本地 MCP 服务连接 Codex 和 MD。你可以先看计划和预览，再决定是否写入工程。

## 可以这样跟 Codex 说

> 看一下当前工程，列出前后片的侧缝长度，告诉我左右各差多少毫米。先不要改动。

> 把前领口的中心点下移 8 mm，保持肩线和后片不动。先给我看修改前后的轮廓。

> 在空白工程里做一块 200 × 250 mm 的口袋版片，距上边 20 mm 加一条内部线。

> 检查缝合方向，模拟 40 帧，给我看正面效果。另存工程，再导出一份不含人台的 GLB。

> 把 inbox 里的 collider.obj 按厘米追加为碰撞人台。它用 Z 轴朝上，请按 X、Z、负 Y 换轴，保留当前衣服和人台。

> 模拟 10 步，告诉我前后片各自的位移中位数、最大值，以及有哪些网格边拉长了 20% 以上。

> 在工作副本中把衣服的 UV 排进 0–1，烘焙六张 2K 贴图。检查 OBJ 的 UV、MTL 和贴图链接，打成 ZIP。

> 给当前 OBJ 碰撞人台绑定 inbox 里的 walk.mdd。播放范围设为 0–90 帧。前 10 帧让衣服稳定，第 10–90 帧录制服装。把材质和 UV 一起导出，给我一份解压后能在 Blender 播放的工程。

## v0.5 的动画工作流

- **人台动画。** `md_animation` 的 `bind` 将 MDD 或 PC2 缓存应用到指定的 OBJ 碰撞人台。插件检查原始点序，保存检查点，追加动画副本并在首、中、末帧核对坐标。通过后才移除原静态碰撞体。替换会改变人台标识，不能保留骨骼和原人台材质。
- **时间轴和录制。** `range` 设置 MD 原生播放范围和当前插件会话的模拟范围。`seek` 定位并回读指定帧。`record` 支持预备段，`progress` 查询进度，`cancel` 在帧边界停止。预备段不写入成品。
- **动态交付。** `md_export` 的 `format=animation` 输出有序 OBJ、MDD、MTL、纹理和帧信息。选择 `makeBlend=true` 还会生成分件的 `garment.blend`。解压整个 ZIP 后打开，保留同目录的缓存和纹理文件。

**依赖**　这版 MD 的 Python 接口未提供直接绑定 MDD 的入口。缓存转换和生成 `.blend` 使用本机 Blender 后台进程，实测版本为 5.3.1。插件会查找 Windows 标准安装目录，也可在启动 MD 前设置 `MD_ATELIER_BLENDER` 为 `blender.exe` 的完整路径。已有动画的定位、录制和基础 OBJ + MDD 导出可独立运行。

[动画指南与示例](docs/USAGE-v0.5.md) · [实机验收记录](docs/ACCEPTANCE-v0.5.md) · [逐帧回读数据](docs/acceptance-v05.json)

## v0.4 的 OBJ 和模拟工作流

- **追加人台。** `avatar.import` 可将 OBJ 顶点和面作为碰撞几何追加。支持单位、缩放、轴向与毫米偏移。材质和骨骼不随碰撞几何导入。
- **导出贴图。** `md_export` 可沿用已有 UV，或设置 `unifiedUV` 并选择漫反射、法线、粗糙度、金属度、不透明度和置换贴图。需要单图块时，先单独提交 `uv.layout`，它会保存检查点并修改 UV。导出后检查 `artifact.obj`。
- **核对模拟。** `simulate` 默认按 `Simulate(1)` 成功回执逐步计数，比较前后拓扑、位移分位数和各版片的边长变化。此版本 MD 不提供独立求解器计数器。静止、拓扑变化或批量步数无法核实时返回 `partial` 和原因。

详见 [使用示例和参数](docs/USAGE-v0.4.md) · [MD 实机验收](docs/ACCEPTANCE-v0.4.md) · [模拟和导出回读](docs/acceptance-v04.json)。

## 快速开始

需要 Windows、支持 Python 插件的 Marvelous Designer、Node.js 22 或更高版本，以及可在终端运行的 Codex CLI。已在 Windows 上使用 MD Enterprise 2025.1.107 和 Node.js 24 实测。

### 1. 安装并注册 MCP

```powershell
git clone https://github.com/j169476/MD-Atelier.git
cd MD-Atelier
npm ci --ignore-scripts
npm run setup
npm run register
```

`setup` 会生成 `runtime/MD_Atelier.py`，`register` 会向 Codex 注册 `md_atelier`。MD 插件使用内置 Python，无需另装 Python 包。

### 2. 在 MD 中启动插件

1. 登录 MD，进入主界面。
2. 打开 **脚本 → 插件管理器 → +**，选择刚生成的 `runtime/MD_Atelier.py`，确认添加。
3. 选择 **脚本 → 插件 → MD_Atelier**。每次重启 MD 后执行这一步即可。

如果插件菜单为空，打开插件管理器，确认已有的 MD_Atelier 条目，再回到插件菜单。移动仓库目录后需要重新生成启动文件并更新注册路径。

### 3. 在 Codex 中验证连接

新开一个 Codex 对话，试着说「连接 MD，告诉我当前工程有几块版片、几组缝合和几个人台」。也可以在仓库目录运行以下命令检查连接。

```powershell
npm run doctor -- --codex
```

连接成功时会列出 18 个工具，并显示 MD 版本和当前工程状态。

从旧版升级时，在原安装目录更新源码和依赖，重新运行 `npm run setup`，并在 MD 中重新启动插件。确认 Codex 的注册路径指向同一安装目录，在新对话中检查 `md_capabilities.pluginVersion` 为 `0.5.0`。

## 工作副本和编辑范围

- **先看再改。** Codex 可以读取当前工程、测量、诊断、生成修改计划和二维预览。精细编辑提交前保存检查点，提交后重新读取 MD 的几何数据。
- **保留原件。** 使用重要工程时先备份。将可信的 ZPRJ 放进 `inbox/`，通过插件打开时会创建独立工作副本。另存、检查点和导出文件保存在 `runtime/` 中。
- **留意三维效果。** 部分编辑会重建版片，可能改变原生 ID、UV 和三维垂坠。当前支持普通内部线和单对整边缝合，自定义折叠参数限读取。必要时重新模拟。
- **分享前检查文件。** MD 原生工程可能包含账号名或本机路径。仓库不包含服装工程、人台、素材库或运行记录。

## 示例与文档

- [Atlantic 无袖连衣裙](examples/atlantic.json) 可用 `npm run demo` 在 MD 中创建。该命令会修改当前工程，需要全新空白场景和本机的 `FV2.1_Mannequin.avt` 人台。
- [操作指南](docs/USAGE-v0.2.md) · [精细编辑](docs/USAGE-v0.3.md) · [工具参考](docs/TOOLS.md) · [Codex 工作流程](skills/md-workbench/SKILL.md)
- [v0.3 实机验收](docs/ACCEPTANCE-v0.3.md) · [回读数据](docs/acceptance-v03.json) · [v0.2 实机验收](docs/ACCEPTANCE-v0.2.md)
- `npm test` 和 `npm run preview:edit` 在离线环境运行，需要单独安装 Python 3.11 或更高版本。`npm run test:live` 和 `npm run test:edit` 会操作真实 MD，需要空白工程和本地 `inbox/Atlantic.zprj`。
- `npm run test:obj` 在真实 MD 的全新空白工程中生成测试版片和 OBJ，验收追加人台、模拟和贴图包，结束后重新核对空白场景。无需外部模型。
- `npm run test:animation` 在全新空白 MD 工程中生成测试体、MDD 和 PC2，检验绑定、定位、预备段、中途取消、连续录制和 Blender 回读。需要 Blender。

## 许可

[MIT](LICENSE) © 2026 Ning_Yi
