---
name: make-fish-species-pack
description: Use when a user provides a fish image and asks to create a BettaScape-S3 fish resource pack or firmware. Transfer the default fish-pack actions to the supplied image without species identification or habit research.
---

# 制作鱼种资源包

从用户提供的一张鱼图启动 BettaScape-S3 作者工作流。Codex 标准调用名是 `$make-fish-species-pack`。提取图片中的鱼体外观，并套用默认资源包的动作和固件共享行为。不要识别生物学鱼种、观赏型或生活习性，也不要查询相关资料。

本机已安装 Blender 5.3.1，项目虚拟环境 `.fish-tools` 已安装 OpenCV、rembg/U²-Net、Pillow、NumPy、SciPy、Trimesh 和 glTF 工具。U²-Net 权重约 176 MB，用户已选择本地使用该模型。鱼图默认只在本机处理，不发送到外部服务。

## 工作顺序

1. **确认输入和项目**
   - 使用对话中实际可见的鱼图，或用户明确给出的本机图片路径。若图片不可读，说明具体原因并请求重新上传。
   - 从当前工作区定位 `BettaScape-S3`。先只读检查 `README.md`、资源打包脚本、帧资源、预览脚本、固件资源读取代码和分区表。
   - 每次运行把中间结果写到独立临时目录或 `species-packs/.drafts/<slug>`。不得覆盖已发布资源、主题或固件。用户明确要求返工时，只更新对应未发布草稿。

2. **读取鱼图外观**
   - 只处理图像里可见的鱼体外观。定位鱼体、鱼头方向和嘴部锚点供姿态对齐与投喂碰撞使用。这些是图像几何处理，不形成物种或习性判断。
   - 默认使用一张图。仅当图片不可读、鱼体被严重遮挡或无法定位嘴部时，请求补充素材。
   - 保留原图可见的颜色和形态，不根据鱼种或所谓习性改写外观与行为参数。

3. **迁移动作并预览**
   - 使用 rembg/U²-Net 去背景并用 OpenCV 清理轮廓。读取 `betta-glow-base` 的 168 帧姿态、转向、尾部变化和逐帧嘴部锚点，迁移到输入图片鱼体。
   - 固件共享游动、触发投喂、按键、敲击和手机设置逻辑。资源包提供外观帧与嘴部位置，不新增鱼种特有习性参数。
   - 单张照片只能支持 2.5D 形变。转向时不可见的一侧不会凭空重建，若转身变形明显，应如实展示预览，不宣称完整 3D。
   - 编码后运行 `.fish-tools\Scripts\python.exe scripts/species_pack.py validate --species <slug> --draft`，再生成 PNG、GIF、MP4 和动作时间轴缩略图预览。

4. **预览并等待确认**
   - 展示输入图处理结果、默认动作迁移结果、动画预览和包大小。用户必须明确确认，才可把草稿发布为可选资源包或构建固件。
   - 预览不合格时根据反馈返工。不得把 Codex 自己的检查当作用户确认。

5. **创建和校验资源包**
   - 预览确认前只写入 `species-packs/.drafts/<slug>`。确认后运行 `python scripts/species_pack.py publish --species <slug>` 发布到独立鱼种目录，不改写其他鱼种。每个包保留 `species.json`、来源与参数说明、预览文件、168 张透明姿态 PNG 和已编码帧包。
   - `species.json` 记录 schema 版本、slug、显示名、输入图哈希、默认动作模板、动画参数、帧数、尺寸和内容校验值。不得加入鱼种识别或习性资料。源图默认不复制进最终包。
   - 兼容当前显示器的动画需符合现有渲染约束。先从代码确认帧顺序、画布范围、朝向、偏移和逐帧嘴部坐标定义，再编码。斗鱼当前格式使用 168 帧，帧索引记录为 `<IIhhBBbb>`，帧体采用 RGB565 条带数据。编码后必须重新解码并检查每帧和嘴部坐标。
   - 实际统计包体积并与固件分区预算核对。失败时保留草稿并说明超限或格式错误，不发布为可用资源。

6. **按所选鱼种生成完整固件**
   - 在调用构建器前检查它是否支持从资源目录选择一个包，并把该鱼图帧与共享设置一起编入完整固件。
   - 使用 `python scripts/build_assets.py --species <slug>` 构建单鱼种 BSC3 资源。运行完整 unittest、`pio run -e betta_33867`，再运行 `python scripts/release.py --species <slug>`。
   - 将最终固件包、所选鱼种、包大小与校验值一起列出。不得自动烧录设备。

## 当前项目的已知边界

项目文件会变化，因此每次都重新核对。当前已实现的接口包括：

- `scripts/species_pack.py` 管理草稿、发布、格式校验和预览前确认。
- `scripts/photo_to_species_frames.py` 本地生成 168 帧和嘴部锚点，`scripts/render_species_preview.py` 生成 PNG/GIF/MP4。
- `scripts/build_assets.py --species <slug>` 和 `scripts/release.py --species <slug>` 只把选中的一套鱼帧编入固件。
- 固件使用 BSC3 资源头，运行时加载一个 `PackView` 和该鱼种对应的主题遮罩。
- 鱼包格式为 168 帧 RGB565 条带数据，每帧记录绘制偏移和嘴部坐标。包校验包含帧数据、资源 CRC 和鱼包 SHA-256。

默认资源包提供动作模板，输入图只提供鱼的可见外观。新包按模板生成姿态帧，固件沿用默认共享游动和投喂逻辑。单图动作迁移属于 2.5D，不能恢复照片中不可见的鱼体侧面。

## 面向用户的结果格式

使用中文汇报，保持可核验：

- 输入图处理状态与动作模板来源。
- 动画资源状态，说明转向、尾部变化、嘴部锚点、预览文件和检查结果。
- 预览确认状态。
- 资源包目录、校验与大小，或停止原因。
- 完整固件状态、所选鱼种，或当前构建器缺少的接口。
