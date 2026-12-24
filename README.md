# BettaScape-S3｜赛博斗鱼固件

BettaScape-S3 是面向 Waveshare ESP32-S3-LCD-1.54（SKU 33867）的赛博斗鱼项目，也是一款可互动的电子斗鱼展示屏固件。设备启动后显示斗鱼动画，手机连接设备 Wi-Fi 后可以切换主题和配色，并通过投喂交互控制鱼的动作。适合搜索赛博斗鱼、电子斗鱼、ESP32-S3 斗鱼屏和斗鱼电子宠物的用户。

## 动画演示

[![赛博斗鱼游动与投喂 GIF 演示](species-packs/betta-glow-base/preview/swim-feed.gif)](species-packs/betta-glow-base/preview/swim-feed.mp4)

[打开 MP4 视频演示](species-packs/betta-glow-base/preview/swim-feed.mp4)

## 一键烧录

1. 使用可传数据的 USB 线连接 33867。
2. 在桌面版 Chrome 或 Edge 中打开所选鱼种对应的 `dist/BettaScape-S3-33867-<slug>-v<version>-WebFlasher.html`。
3. 点击选择串口并烧录，在浏览器的串口选择框中选择设备。
4. 再次确认后等待页面显示完成，期间保持 USB 连接。

烧录器完全离线运行，内置 esptool-js 和全部固件镜像。烧录前会校验所有镜像的长度和 SHA-256，并全片擦除 16 MiB Flash。原固件、NVS、Wi-Fi 信息、配色及敲击投喂设置都会被清除。此操作无法撤销。

Web Serial 需要桌面版 Chrome 或 Edge。手机端浏览器用于连接设备后的斗鱼控制页，不用于 USB 烧录。

Windows 命令行方式可运行 `Flash-33867.cmd`。若电脑没有 esptool，脚本会创建本地 `.flash-tools` Python 环境并尝试安装 esptool 4.9.0。

## 固件构建与打包

```powershell
pio run -e betta_33867
python -m unittest discover -s test -v
python scripts/release.py
```

PlatformIO 构建时会从 `themes.json` 生成固件配色表和嵌入式手机页。`release.py --species <slug>` 将当前应用固件与指定的单鱼种资源结合，生成 manifest、独立网页、Flash ZIP 和 Source ZIP。目标仅为 SKU 33867。

## 鱼种资源包

Codex 技能 `$make-fish-species-pack` 根据上传的鱼图生成资源包，沿用默认斗鱼资源的转向姿态、嘴部锚点和共享投喂行为。流程不做鱼种识别或习性研究。预览确认后，技能才发布资源包并生成完整固件。

本机图片处理环境位于 `.fish-tools`，依赖清单是 `requirements-fish-tools.txt`。单张侧视图片会通过 rembg/U²-Net 去背景、OpenCV 清理轮廓，再把默认 168 帧动作模板迁移到图像鱼体，包含转向姿态、尾部形变和嘴部锚点。运行时仍使用固件的共享游动与投喂逻辑。U²-Net 权重约 176 MB，首次运行会缓存在用户目录。单图只能变形照片可见的一侧，不能补出隐藏的另一侧或完整体积模型。

```powershell
winget install --id BlenderFoundation.Blender
python -m venv .fish-tools
.\.fish-tools\Scripts\python.exe -m pip install -r requirements-fish-tools.txt
```

照片分割和动画生成在本机执行，rembg 使用 U²-Net 权重，不会把图片发送到外部服务。流程会保留预览确认步骤。

当前基础资源包 slug 为 `betta-glow-base`。每次构建只把一个 `species-packs/<slug>/fish.pack` 放入固件，通用主题和投喂设置继续共用。

```powershell
python scripts/species_pack.py validate --species betta-glow-base
python scripts/build_assets.py --species betta-glow-base
python -B -m unittest discover -s test -v
pio run -e betta_33867
python scripts/release.py --species betta-glow-base
```

未确认预览的新包保存在 `species-packs/.drafts/<slug>`。收到用户明确确认后，执行 `python scripts/species_pack.py publish --species <slug>` 才能供固件构建选择。发布清单会记录鱼种 ID 和鱼帧包 SHA-256。

当前一个固件包包含两个主题，每个主题六款配色。手机页先选择主题，再选择配色。添加后续主题时重新构建并烧录新版完整固件包即可。

## 设备控制

烧录后设备启动 Wi-Fi 热点 `BettaScape-S3`。初始密码为 `12345678`。手机连接后访问 `http://192.168.4.1/`。

## 发布文件

- `dist/BettaScape-S3-33867-<slug>-v<version>-WebFlasher.html` 是对应鱼种的独立烧录网页。
- `dist/BettaScape-S3-33867-<slug>-v<version>-Flash.zip` 包含网页、镜像、主题清单和命令行烧录脚本。
- `dist/BettaScape-S3-33867-<slug>-v<version>-Source.zip` 包含固件源码、鱼种资源和构建脚本。
- `dist/SHA256SUMS-<slug>-v<version>.txt` 提供发布文件哈希。

## 来源与许可

项目的鱼体、骨骼和渲染参考 Chase Lean 的 [Deskworlds / Bettascape](https://github.com/chaseleantj/deskworlds/tree/6c0676c400026191ac5aa0d95ca3976239c7658c/scenes/bettascape)，斗鱼资源来自 [clocteck/holocubic-betta-glow](https://github.com/clocteck/holocubic-betta-glow)。保留上游的[原始 MIT 许可](https://github.com/clocteck/holocubic-betta-glow/blob/main/package/LICENSE)，许可文本见 `assets/BETTA-GLOW-LICENSE.txt`。Deskworlds 和 Three.js 的许可文本分别保存在 `reference/deskworlds/LICENSE` 和 `reference/deskworlds/THREE-LICENSE`。

应用将渲染姿势编码为 RGB565 帧包，设备固件负责实时游动和投喂控制。

## 新增主题与配色

主题和六款配色统一登记在 `themes.json`。纯配色使用鱼身与鱼鳍各四个亮度停靠色，渲染器在设备端生成 RGB565 查找表。手机页的主题和配色按钮由固件 API 读取这份清单对应的生成数据。

1. 在 `themes.json` 为现有主题补充配色，或增加一个新主题。每个主题固定六款配色。
2. 每款配色提供 `body` 和 `fins` 两组四个十六进制颜色值。编译时会检查名称唯一、配色数量和颜色格式。
3. 若添加花纹，登记遮罩定义，并在 `scripts/build_assets.py` 增加花纹生成规则，在 `src/betta.cpp` 指定遮罩颜色和配色关联。普通颜色主题不需要逐帧遮罩。
4. 运行 `pio run -e betta_33867`、测试，再运行 `python scripts/release.py` 生成包含全部主题的新版完整固件包。

当前两主题十二款配色共用同一组 168 姿态动画。泰国主题包含一款冰蓝蝶翼花纹，碧潮绿松为纯配色。逐帧遮罩随资源包校验 CRC，固件会检查遮罩边界与姿态尺寸。

## 生成显示预览

```powershell
python scripts/render_preview.py
```

脚本会从斗鱼帧包、主题注册表、花纹遮罩和当前游动、配色、投喂逻辑生成 9 秒 MP4、GIF、首帧和十二款配色对照图，保存到 `preview/`。视频每 0.75 秒切换一款配色以便比较，实机配色由手机页面选择。
