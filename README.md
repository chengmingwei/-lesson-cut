# 录课快剪 (LessonCut)

面向在线教育讲师与内容创作者的 **OBS 智能录课助手 Windows 桌面应用**。
一站式集成「定时录制管控、智能静音与首尾裁剪、片头片尾合成、版权水印、硬件加速压缩」五大能力，
通过 **单次滤镜链 (Single-Pass Filtergraph)** 动态指令合并技术，实现「录课即成品」的自动化流水线。

- 版本：V1.2 (架构优化版)

- 平台：Windows 10 (1809+) / 11 x64

- 前端：pywebview + Edge WebView2 + 原生 HTML5/CSS3/ES Modules

- 后端：Python 3.11 + obs-websocket v5 客户端 + FFmpeg

- 打包：PyInstaller onedir + Inno Setup

- 安装包下载：https://gitee.com/cmw/lesson-cut/releases/tag/V1.2

  

## 目录概览

```
lesson-cut/
├── app/                # Python 后端与桥接层
├── web/                # WebView 内嵌的前端资源
├── resources/          # 图标、默认提示音、字体等
├── vendor/ffmpeg/bin/  # 打包前放置 ffmpeg.exe / ffprobe.exe（不入库）
├── installer/          # Inno Setup 脚本
├── scripts/            # 构建 / 环境检测 / 抓取 FFmpeg 脚本
├── requirements.txt
├── pyproject.toml
└── README.md
```

## 开发者快速开始

1. 安装 Python 3.11 x64。
2. 建议使用虚拟环境：
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
3. 放置 FFmpeg 二进制到 `vendor/ffmpeg/bin/`（`ffmpeg.exe`、`ffprobe.exe`）。
   可运行 `scripts/fetch_ffmpeg.ps1` 从 gyan.dev 自动抓取指定版本 static 构建。
4. 启动 OBS（≥ 28.0），在 `工具 → obs-websocket 设置` 中启用服务，默认 `ws://127.0.0.1:4455`。
5. 运行开发模式：
   ```powershell
   .\scripts\run_dev.bat
   ```

## 运行单测

```powershell
pytest -q
```

## 构建安装包

```powershell
.\scripts\build_app.bat        # PyInstaller onedir
.\scripts\build_installer.bat  # Inno Setup 生成 LessonCut-Setup-x64.exe
```

## 分阶段交付

- 阶段 1：基础设施（配置 / 日志 / OBS 客户端 / FFmpeg 检测 / pywebview 骨架）
- 阶段 2：定时录制管控
- 阶段 3：FFmpeg 单次渲染引擎
- 阶段 4：全局设置 + 打包 + E2E 收敛

## 录课快剪功能预览

- ### 1.2 产品定位

  面向教育讲师与内容创作者的 OBS 录课全流程效率工具插件[cite: 1]。聚焦录课时长管控、智能剪辑、品牌化包装、硬件加速画质压缩四大核心场景[cite: 1]，轻量化无额外软件依赖，前端采用 OBS 原生嵌入网页（Custom Browser Dock）保证界面稳定与丰富交互，后台由 Python + FFmpeg 驱动，可高效输出标准化的成品课件[cite: 1]。

  ### 1.3 目标用户

  - 在线教育讲师、职业培训录课教师[cite: 1]。
  - 知识付费课程创作者、自媒体博主[cite: 1]。
  - 需要标准化品牌输出与版权保护的教育机构运营人员[cite: 1]。
  - 需要分段录制、快速出片的内容生产者[cite: 1]。

  ### 1.4 核心目标

  1. **精准管控录制时长**：支持自定义单段录制时长，到点自动提醒并暂停/停止录制，替代人工卡点[cite: 1]。
  2. **快速完成智能剪辑**：支持首尾时长裁剪、画面区域裁剪[cite: 1]，以及自动识别切除静音无声片段，一键去除录课冗余。
  3. **标准化品牌合成**：支持品牌片头、片尾素材一键拼接，自动对齐视频参数与动态计算转场，输出统一规格的品牌化课件[cite: 1]。
  4. **一键叠加版权水印**：支持图片 Logo 与文字水印，可自定义位置样式，批量添加版权标识，保护课程内容[cite: 1]。
  5. **高效画质与体积压缩**：支持高画质 CRF 压缩及“限制目标体积”压缩，全线引入 GPU 硬件加速编码，大幅缩短导出耗时[cite: 1]。
  6. **全流程单次渲染闭环**：无需切换外部软件，所有配置在 OBS 内完成[cite: 1]。全自动流水线将“裁剪-合成-水印-压缩”合并为一条 FFmpeg 指令一次性输出，拒绝重复编解码，秒级出片[cite: 1]。

  ------

  ## 二、核心功能介绍

  录课快剪插件围绕录课全流程的效率提升需求，打造五大核心处理能力与一套单次渲染自动化流水线，无需借助外部剪辑、压缩软件，在OBS内即可完成从录制到成品课件的全链路处理[cite: 1]。

  ### 2.1 智能定时录制管控

  针对录课时长管控场景，提供自定义时长倒计时、分级提醒、循环分段录制能力[cite: 1]。支持与OBS原生录制按钮联动，到点自动暂停/停止录制，替代人工卡点，帮助讲师把控授课节奏，避免超时录制[cite: 1]。

  ### 2.2 视频智能裁剪

  支持首尾时长裁剪、画面区域裁剪以及**智能静音切除**三种模式[cite: 1]。可一键去除录课开头设备调试、结尾收尾的冗余片段[cite: 1]；裁掉画面边缘的多余窗口或黑边[cite: 1]；自动检测并切除讲师授课过程中的长时间停顿、喝水等无声尴尬片段，秒级完成基础剪辑。

  ### 2.3 片头片尾智能合成

  支持品牌介绍、版权声明、关注引导等片头片尾素材管理[cite: 1]。提供多模板保存、参数自动对齐、动态时间戳计算的淡入淡出转场等能力[cite: 1]，录制完成后自动拼接素材，输出统一品牌风格的成品课件[cite: 1]。

  ### 2.4 版权水印一键叠加

  同时支持图片Logo水印与文字水印[cite: 1]。可自定义位置、大小、透明度、样式，支持多水印同时叠加与模板化管理[cite: 1]，一键为课件添加版权标识，保护课程内容，适配机构品牌化与防盗录需求[cite: 1]。

  ### 2.5 硬件加速与体积压缩

  内置高清、均衡、极致压缩三档画质预设，并特别提供**“目标体积硬限制”压缩模式**（如单视频限制在二百兆字节内）。支持全面调用 NVIDIA/AMD/Intel/Apple 显卡进行**硬件加速编码（HWACCEL）**，在保证课件观感的前提下极大缩短处理时间，减少存储占用与上传耗时[cite: 1]。

  ### 2.6 单次渲染流水线调度

  提供统一任务队列与可配置流水线，支持「裁剪 → 智能静音切除 → 合成 → 水印 → 压缩」全流程自动流转[cite: 1]。后台核心引擎自动将各环节的滤镜参数融合成单条 FFmpeg 指令进行 **Single-Pass（一次性编解码）渲染**，录制结束后静默处理，兼顾极限画质与极致速度[cite: 1]。

  ---![![定时录制](https://foruda.gitee.com/images/1784082048482502544/b4df6307_337375.png)]
  ![视频裁剪](https://foruda.gitee.com/images/1784082105945435197/6a6363e7_337375.png)
  ![视频压缩](https://foruda.gitee.com/images/1784082139983866715/2d45059c_337375.png)
  ![视频加水印](https://foruda.gitee.com/images/1784082169941425398/29c8af9d_337375.png)
  ![多视频合成](https://foruda.gitee.com/images/1784082199560242700/25dd6626_337375.png)
  ![设置与OBS连接](https://foruda.gitee.com/images/1784082230924994452/75f6e252_337375.png)
  ![OBS_服务器设置](https://foruda.gitee.com/images/1784082283621059438/a3b595ba_337375.png)



### 开源不易，一杯奶茶钱助我继续创作的动力：



| <img src="prod_pics/%E6%94%AF%E4%BB%98%E5%AE%9D%E6%94%B6%E6%AC%BE%E7%A0%81.jpg" alt="支付宝收款码" style="zoom:25%;" /> | <img src="prod_pics/%E7%8C%B4%E5%93%A5AI_%E5%BE%AE%E4%BF%A1%E6%94%B6%E6%AC%BE%E7%A0%81.jpg" alt="微信收款码" style="zoom:25%;" /> |
| :----------------------------------------------------------: | :----------------------------------------------------------- |

## 实时关注了解软件最新动态，扫码加WX: wx_hougeai ，备注：录课快剪。

<img src="prod_pics/%E7%8C%B4%E5%93%A5AI%E5%BE%AE%E4%BF%A1%E5%8F%B7.png" alt="猴哥AI微信号" style="zoom:25%;" />
