# v0.5.0 · 动画工作流实测 / Animation acceptance

[操作指南](USAGE-v0.5.md) · [原始数值](acceptance-v05.json) · [开发计划](PLAN-v0.5.md) · [English README](../README.en.md)

测试环境为 Windows、Marvelous Designer Enterprise 2025.1.107 和 Blender 5.3.1。使用空白工程、自建的八顶点 OBJ 碰撞体、两片缝合的测试布和两种 16 帧缓存。数据来自实际运行，未使用生产角色、服装或用户贴图作为动画样本。

| 实测项 | 结果 |
| --- | --- |
| 绑定到已有 OBJ 碰撞体 | MDD 与 PC2 分别绑定。第 0、7、15 帧逐点比较，MDD 最大误差 0.000001 mm，PC2 在记录精度内为 0。第 6 帧另行读出包围盒。场景保留一个人台、两片布和一条缝线。 |
| 错误输入与时间轴 | 错误单位在替换前被拒绝。MD 播放范围 0–15，插件模拟范围 3–12。两端都包含在内。 |
| 查询、取消、重录 | 录制中冲突写入被拒绝。第 5 帧取消，保留 3 帧，明确允许后才能导出部分结果。随后可开始新录制。 |
| 完整录制与原生回放 | 预备 3 帧，原生推进 12 次，正式写入第 3–12 帧，共 10 帧。记录 882 个点、1,636 个面。重新定位第 3、8、12 帧，从 MD 导出服装与 MDD 对比，最大偏差 0.0000008 mm。 |
| 迁移后重开 Blender | 完整解压到另一个目录，独立进程读取 `garment.blend`。10 帧逐点检查最大误差 0.000063 mm。2 个对象、4,908 个面角 UV、1 个材质、6 张贴图及 8 个相对路径引用。 |
| 回归 | `npm test` 通过 12 个 Node 测试和 78 个 Python 测试。依次运行 `test:live`、`test:edit`、`test:obj`、`test:animation` 通过 10 + 10 + 4 + 5 组实机检查。原工程文件哈希不变。最后恢复空白场景及原播放头和区间。 |

**限制**　本机构建的 `ImportFileW` 直接加载 MDD 返回失败。`bind` 使用后台 Blender 按 30 fps 采样为 Alembic，先保存检查点，再追加并验证动画副本，最后移除原静态人台。原 ID、骨骼、安排点与人台材质不保留。模拟范围由本次插件会话管理。导出需各帧的点序、面索引、组和 UV 保持稳定。以上验收覆盖小型测试体，尚未对大型生产场景、长片段、多材质混用或其他软件版本作性能和兼容性保证。

## English

On MD Enterprise 2025.1.107 we tested MDD and PC2 with a synthetic eight-vertex collider and two sewn panels. The plug-in checked the animated copy at frames 0, 7 and 15 before deleting the original. Playback was set to 0–15, with a session-scoped simulation interval of 3–12. Cancellation retained three frames and required explicit partial export. A second take used three pre-roll frames and stored ten frames. Native replay differed from MDD by at most 0.0000008 mm at the three checked frames.

We extracted the archive into a different directory and reopened it in a separate Blender 5.3.1 process. All ten frames and 882 vertices were checked with a maximum error of 0.000063 mm. The scene retained two objects, 4,908 UV corners, one material and six images. The four live suites passed 29 checks and the offline suite passed 90 tests. The original empty scene and timeline were restored.

Binding replaces the original collider after verification. It requires Blender, samples at 30 fps and does not preserve avatar identity, rigs, arrangement points or avatar materials. This test covers a small generated fixture. Large scenes, long clips, mixed materials and other application versions remain untested.
