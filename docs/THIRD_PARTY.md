# 第三方组件

APC（AzurPromiliaCopilot）以 **GPL-3.0** 发布（见仓库根目录 `LICENSE`）。APC 移植了
[StarRailCopilot](https://github.com/LmeSzinc/StarRailCopilot)（GPL-3.0）的部分代码，
例如 `module/ui/switch.py`。下表是桌面包（`deploy/assemble.py` 的产物）里实际携带的第三方组件，
各组件保留各自的许可与声明，本项目不变更其许可条件。

## 框架与运行时

| 组件 | 版本 / 来源 | 许可 | 包内位置 |
| --- | --- | --- | --- |
| Alasio（后端、Web 前端、Electron 外壳） | [LmeSzinc/Alasio](https://github.com/LmeSzinc/Alasio) 固定在 `591a8ac2173bcb83f101aba7e837ed39a79ca4d5`（v2.0.7+34），见 `deploy/alasio.lock`；加上下文的 APC 补丁和品牌替换，由 `deploy/build_alasio.py` 构建 | 上游在该提交未声明许可证；本项目不代为授予或修改许可，保留作者与来源 | `toolkit/**/site-packages/alasio/`，外壳 `resources/app.asar` |
| Electron / Chromium | Electron 22.3.27（Alasio 固定的版本），由 electron-builder 26.18.0 打包 | MIT；Chromium 及其依赖见随附清单 | `LICENSE.electron.txt`、`LICENSES.chromium.html`（macOS 在 `.app/Contents/Resources/`） |
| CPython | 3.13.18，[python-build-standalone](https://github.com/astral-sh/python-build-standalone) `20261124` 的 `install_only_stripped` 构建，SHA256 按上游 `SHA256SUMS` 校验 | PSF-2.0；构建内含的 OpenSSL、SQLite、zlib、xz、libffi 等按各自许可（构建脚本 MPL-2.0） | `toolkit/`，许可文本 `toolkit/lib/python3.13/LICENSE.txt`（Windows：`toolkit/LICENSE.txt`） |
| MaaTouch | `bin/MaaTouch/maatouch`，取自 StarRailCopilot 仓库；原项目 [MaaAssistantArknights/MaaTouch](https://github.com/MaaAssistantArknights/MaaTouch) | Apache-2.0 | `bin/MaaTouch/` |
| scrcpy-server | `bin/scrcpy-server.jar`，取自 [Genymobile/scrcpy](https://github.com/Genymobile/scrcpy) v5.1 发布包的 `scrcpy-server-v5.1` | Apache-2.0 | `bin/scrcpy-server.jar` |

### APC 对 Alasio 的修改

全部由 `deploy/build_alasio.py` 在固定提交之上自动应用，不手工改动：

| 文件 | 内容 |
| --- | --- |
| `deploy/patches/0001-alasio-register-task-running-topic.patch` | 注册已实现但漏注册的 websocket topic `TaskRunning`，调度面板的“当前任务”一栏才有数据 |
| `deploy/patches/0002-alasio-supervisor-socket-stdin.patch` | Linux / macOS 上 Electron 的 stdin 是 socketpair 而不是 FIFO，外壳被强杀后后端不退出、继续占用端口；把 socket 也视为管道 |
| `deploy/patches/0003-alasio-gen-sorted-nav-order.patch` | 配置生成器按排序后的目录顺序遍历 nav，生成的索引文件不再随文件系统顺序变化 |
| `deploy/branding/apply_branding.py` | 仅改 `webapp/` 与 `frontend/` 的显示文字和图标：产品名 `AzurPromiliaCopilot`、appId `com.xzerol.apc`、窗口/托盘/标题栏文字、网页标题、图标、侧栏 Mod 图标；启动页保留 “Built on Alasio by LmeSzinc” 署名。框架页面（登录页、Alasio 工具、Alasio 设置）保持上游文字 |

图标（`deploy/branding/icons/`）由 `deploy/branding/make_icons.py` 用 Pillow 绘制，随 APC 以 GPL-3.0 发布。

## Python 依赖

完整固定列表见 `requirements.txt`，每个包的许可文本保留在 `toolkit/**/site-packages/*.dist-info/` 中。主要组件：

| 组件 | 版本 | 许可 | 用途 |
| --- | --- | --- | --- |
| RapidOCR | 3.10.0 | Apache-2.0 | OCR；wheel 内含 PaddleOCR 的 PP-OCRv6 small 检测/识别模型与 PP-OCR 方向分类模型（PaddleOCR，Apache-2.0） |
| ONNX Runtime | 1.23.2 | MIT | OCR 推理 |
| OpenCV (opencv-python-headless) | 5.0.0.93 | Apache-2.0；wheel 内附带的第三方库按其各自许可 | 图像匹配 |
| PyAV (av) | 15.1.0 | BSD-3-Clause；wheel 内附带的 FFmpeg 等第三方库按其各自许可 | scrcpy 视频流 H.264 解码 |
| NumPy | 2.5.5 | BSD-3-Clause 等 | 图像数组 |
| Pillow | 13.0.0 | MIT-CMU | 图像读写 |
| Shapely / pyclipper | 2.2.0 / 1.4.0 | BSD-3-Clause / MIT | RapidOCR 文本框后处理 |
| Hypercorn / Trio / Starlette / PyJWT | 0.18.0 / 0.35.0 / 1.10.0 / 2.15.1 | MIT / MIT 或 Apache-2.0 / BSD-3-Clause / MIT | Alasio 后端（`alasio[mod]` extras） |
| msgspec / PyYAML / zstandard / psutil / rich / httpx2 | 见 `requirements.txt` | BSD-3-Clause / MIT / BSD-3-Clause / BSD-3-Clause / MIT / BSD-3-Clause | Alasio 核心依赖 |
| SymPy / mpmath / protobuf / flatbuffers 等 | 见 `requirements.txt` | BSD / BSD / BSD-3-Clause / Apache-2.0 | onnxruntime 的依赖 |
| certifi / tqdm | 见 `requirements.txt` | MPL-2.0 / MPL-2.0 且 MIT | RapidOCR 的间接依赖 |

## 设计参考

ALAS（[LmeSzinc/AzurLaneAutoScript](https://github.com/LmeSzinc/AzurLaneAutoScript)）与 SRC 的写法和目录约定是 APC 的设计参考；
除上面注明的移植代码与 MaaTouch 外，未复制这两个项目的其他文件。

## 游戏内容

游戏名称、截图中的图像和裁剪模板属于各自权利人。运行包只携带识别所需的模板图片，
不提供游戏 APK、完整游戏资源、账号或下载缓存。整张截图资源（`assets/**/~*`）和回放测试截图
（`collection/`）不随桌面包分发。
