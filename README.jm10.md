# 亿嘉和 YJH-JM10 飞牛 OS 适配

板型为 `yjh-jm10-3588`（RK3588）。构建基于飞牛官方 CM3588 NAS ARM64 1.2.1011 镜像，内核为 `6.18.18.c1202-trim`。JM10 实机已经通过 OTA 升级至 **1.2.1202（6.18.18.c1276-trim）**，并完成 GPU、VPU、RGA、NPU 和 RT5651 的硬件测试。

设备树及引导程序来自 [YJH-JM10 Armbian](https://github.com/faninx/yjh-jm10-armbian) 的 `current` 6.18.68 编译产物。适配保留飞牛的官方内核、原生 `boot.scr`、GPT、分区 UUID、EXT4 BOOT 分区、Btrfs 根分区、扩容及 OTA 脚本。

## 完整硬件版镜像

本地输出目录 `fnnas/out/` 按用途组织。

```text
fnnas/out/
├── images/
│   └── fnnas_rockchip_yjh-jm10-3588_fnos-1.2.1011_k6.18.18.c1202-trim.img
└── patches/
    ├── dtb/
    │   └── rk3588-yjh-jm10.dtb
    └── rt5651/
        ├── 6.18.18.c1202-trim/snd-soc-rt5651.ko
        └── 6.18.18.c1276-trim/snd-soc-rt5651.ko
```

每个镜像、设备树及模块均附带同名 `.sha256` 校验文件。正式镜像统一采用 `fnnas_rockchip_<board>_fnos-<version>_k<kernel>.img` 命名。

镜像已集成适配后设备树、Mali 用户态驱动、RKNN Runtime 及匹配内核的 RT5651 模块。完整镜像通过 SHA256、BOOT 和 Btrfs 文件系统检查，挂载后确认 DTB 与实机使用的设备树逐字节一致。该完整镜像尚未重新刷入实机，以下功能测试在已经升级至 1.2.1202 并安装相同硬件补丁的 JM10 上完成。

## 实机验证结果

| 功能 | 验证结果 |
| --- | --- |
| eMMC、Btrfs | 成功启动、首次根分区扩容至 28.4 GiB、GPT 检查通过 |
| 有线网络、Web | 正常，已通过系统 OTA 升级至 1.2.1202 |
| GPU（Mali-G610） | `/dev/mali0`、OpenCL、Vulkan，65536 元素向量计算通过 |
| VPU（Rockchip MPP） | H.264/H.265 硬件编解码、AV1 硬件解码、JPEG 硬件编解码通过 |
| RGA | RGA3 两个核心与 RGA2 缩放像素校验通过 |
| 4K 转码 | 3840×2160 HEVC 硬件解码、RGA 缩放、1920×1080 H.264 硬件编码通过 |
| NPU | RKNN 2.5.0 和飞牛官方 RKNN 2.3.2 均通过三个核心的 MobileNet v1 推理，最高类别 156，置信度约 0.897 |
| RT5651 | ALSA 声卡注册，播放与录音设备枚举，48 kHz 双声道 PCM 播放通过 |
| 飞牛相册、影音 | 用户确认两处网页设置均识别 `Rockchip RKMPP`，`media.gpuInfo` 返回 `working=true`、`enable=true`、`state=2` |
| 飞牛相册 AI | 官方 AI 引擎 `trim.ai-runtime-rk3588` 1.0.1 已安装，自带 640×640 人脸检测模型在 NPU 上实际执行，9 个输出张量数值校验通过 |
| Wi-Fi | BCM43752/2 通用 PCIe 固件加载成功，接口 `wlP2p33s0` 注册 |

VPU 和 RGA 的 11 项校验全部通过。最终 DTB 启动及 4K 转码测试未发现 kernel Oops。用户已确认相册和影音网页识别硬解设备。实际相册图库的人脸与智能识别流程、模拟音频物理出声与录音、Wi-Fi 关联与传输、风扇和 SATA/USB 外设尚需对应的使用场景验证。

驱动日志仍有 GPU leakage、NPU PVTPLL/IOMMU 资源重叠、部分 VPU devfreq 供电及 MPP client 12/内存池警告，上表所列测试均正常完成。长期负载稳定性待持续使用验证。

## 硬件适配实现

- `make-fnnas/scripts/patch-jm10-gpu` 将主线 GPU 绑定转换为飞牛内核使用的 `rkgpu_bifrost_csf` 厂商绑定，复用 JM10 的中断、时钟、供电与 OPP 电压。
- `make-fnnas/scripts/patch-jm10-media.py` 移植官方 RK3588 的 MPP、RGA、NPU、IOMMU 及 OPP 节点，重映射 phandle 至 JM10 的时钟、复位、供电和 SRAM，并处理厂商驱动探测顺序及冲突节点。
- `make-fnnas/scripts/install-jm10-hardware` 安装 [Mali-G610 G24P0 用户态库](https://github.com/ginkage/libmali-rockchip/releases/tag/v1.9-1-04f8711)、[RKNN Runtime 2.5.0](https://github.com/airockchip/rknn-toolkit2/tree/2c723177a94fac65cbc036d722907ddbc91980cf) 和与内核版本匹配的 RT5651 模块。NPU 库及头文件放在 `/opt/jm10-rknn/`，应用可按需链接该运行库。MPP 与 RGA 用户态库直接使用飞牛内置版本。
- `make-fnnas/scripts/build-jm10-rt5651` 使用 Linux 6.18.18 RT5651 源码、飞牛对应版本内核头文件与配置，以及 Armbian 的无 IRQ 修复编译缺失的编解码器模块。当前模块使用 GCC 12.2 构建。

## 构建

需要 Linux ARM64、root 权限及 `parted`、`util-linux`、`device-tree-compiler`、`dpkg`、`gzip`、`kmod`、`python3`。缺少硬件缓存时还需要网络访问、`curl`，编译 RT5651 时需要 GCC 12、`make`、`patch` 以及当前飞牛官方内核头文件。

1. 从 [飞牛官方 ARM 下载页](https://fnnas.com/download-arm) 获取 CM3588 NAS 镜像。
   - [1.2.1011 下载地址](https://iso.liveupdate.fnnas.com/arm/image/1.2.1011/cm3588-nas/fnos_Mainland-PE_arm_1.2.1011_cm3588-nas_3132.img.gz)
   - 若该节点返回 403，可使用官网同页提供的[备用下载地址](http://thunder.liveupdate.fnnas.com:8080/arm/image/1.2.1011/cm3588-nas/fnos_Mainland-PE_arm_1.2.1011_cm3588-nas_3132.img.gz)。
   - 文件名为 `fnos_Mainland-PE_arm_1.2.1011_cm3588-nas_3132.img.gz`，官方 MD5 为 `e2bca28c398280eac1e906af0edd580c`。放在 `fnnas-arm64/` 下，也可以直接传入解压后的 IMG。
2. 从相邻的 Armbian 构建目录取得 JM10 DTB 与 U-Boot 包。
3. 执行构建命令。

```bash
sudo ./build-jm10 \
  fnnas-arm64/fnos_Mainland-PE_arm_1.2.1011_cm3588-nas_3132.img.gz \
  ../armbian-build/output/debs/linux-dtb-current-rockchip64*.deb \
  ../armbian-build/output/debs/linux-u-boot-yjh-jm10-3588-current*.deb
```

如果有多个版本的 DEB 包，请使用对应的精确文件名。镜像输出目录为 `fnnas/out/images/`。默认从 `fnnas/hardware/` 读取硬件依赖缓存，可通过环境变量 `JM10_HARDWARE_DIR` 指定其它缓存目录。脚本自动下载并校验 Mali 和 RKNN 依赖，RT5651 模块按完整内核版本缓存且校验 SHA256 和 vermagic。

### macOS

本地已准备完整的硬件缓存，可直接使用 ARM64 Armbian Docker 构建环境离线构建。容器的 loop 分区及文件系统挂载需要特权模式。

```bash
docker run --rm --privileged --network none \
  -v "$PWD:/work" \
  -v "$(cd ../armbian-build/output/debs && pwd):/debs:ro" \
  -w /work --entrypoint bash \
  ghcr.io/armbian/docker-armbian-build:armbian-debian-trixie-latest \
  -ec './build-jm10 fnnas-arm64/fnos_Mainland-PE_arm_1.2.1011_cm3588-nas_3132.img.gz /debs/linux-dtb-current-rockchip64*.deb /debs/linux-u-boot-yjh-jm10-3588-current*.deb'
```

首次构建、缓存缺失时，需要启用容器网络，并将相邻 `armbian-build` 挂载至 `/armbian-build:ro`，以便自动获取硬件依赖和 RT5651 IRQ 补丁。若官方镜像未包含内核头文件，请先针对其内核版本单独构建 RT5651 模块放入缓存。

## 飞牛相册 AI 引擎

飞牛相册的 NPU 加速还需要在飞牛应用中心安装官方 **飞牛AI引擎(RK358X(s))**，应用 ID 为 `trim.ai-runtime-rk3588`。该应用由飞牛提供模型、Python 环境和 RKNN 2.3.2 运行库，安装在已创建的存储空间上。完整镜像已具备 NPU 驱动与通用 RKNN 2.5.0 库，官方 AI 引擎在首次创建存储空间后安装。当前实机已经完成该步骤。

```bash
sudo appcenter-cli install trim.ai-runtime-rk3588
appcenter-cli check trim.ai-runtime-rk3588
```

官方运行时组件没有独立常驻进程，安装回调将匹配的 RKNN 2.3.2 库复制至 `/usr/lib/librknnrt.so` 并创建 Python 环境。实机安装完成后，该组件自带的状态检查返回 0，`ai_manager.service` 正常运行。已分别用官方 RKNN 库测试三个 NPU 核心，并运行其 `face_det.rk3588.rknn` 模型（合成输入，NPU 耗时约 172 ms）。相册模型启用和实际图库识别通过飞牛网页配置，参见 [飞牛 AI 相册功能说明](https://help.fnnas.com/articles/v1/photo/photo-ai)。

## 已安装系统的补丁与 OTA

仓库提供经过验证的 [JM10 设备树](make-fnnas/dtbs/rockchip/rk3588-yjh-jm10.dtb) 和 [SHA256 校验文件](make-fnnas/dtbs/rockchip/rk3588-yjh-jm10.dtb.sha256)，可用于单独更新 JM10 的飞牛设备树。文件名与 `model_database.conf` 和镜像中的设备树一致。该文件与完整镜像内的设备树及实机 1.2.1202（6.18.18.c1276-trim）使用的设备树一致，对应 1.2.1011（6.18.18.c1202-trim）和 1.2.1202 的官方 RK3588 设备树具有相同的厂商节点布局。构建脚本仍从指定的官方镜像和 JM10 Armbian 设备树生成适配结果。

此设备树面向飞牛 6.18.18 trim 内核的厂商 GPU、VPU、RGA 和 NPU 驱动绑定。Armbian 的 `current`、`edge`、`vendor` 和 `legacy` 应使用 [JM10 Armbian 项目](https://github.com/faninx/yjh-jm10-armbian) 内对应内核分支的设备树，以保证驱动绑定和硬件资源描述匹配。

本地两份已编译的声卡模块分别位于 `fnnas/out/patches/rt5651/6.18.18.c1202-trim/` 和 `fnnas/out/patches/rt5651/6.18.18.c1276-trim/`，应根据 `uname -r` 选择。

实机已安装该 DTB、Mali 驱动、RKNN Runtime 和 c1276 声卡模块，并保留了原始启动配置及 DTB 供恢复。可用下列命令检查驱动和飞牛影音的识别结果。

```bash
uname -r
findmnt -no SOURCE,FSTYPE /
findmnt -no SOURCE,FSTYPE /boot
ls -l /dev/mali0 /dev/mpp_service /dev/rga /dev/dri/renderD128
clinfo -l
cat /proc/asound/cards
curl -fsS --unix-socket /var/run/mediasrv.socket \
  -H 'Content-Type: application/json' \
  -d '{"req":"media.gpuInfo","reqid":"1"}' http://localhost/api/v1/media
```

OTA 更新到新内核后，应检查 `/boot/fnEnv.txt` 选中的 JM10 DTB、`/boot/dtb/rockchip/` 及新内核 `/usr/lib/linux-image-$(uname -r)/rockchip/` 内的设备树文件。新内核可能改变驱动绑定或覆盖自定义设备树，所以每次内核升级均需重新验证。以新内核匹配的头文件重新编译 RT5651 模块，以下命令中的头文件路径和配置必须对应同一内核版本。

```bash
./make-fnnas/scripts/build-jm10-rt5651 \
  /usr/src/linux-headers-$(uname -r) \
  /boot/config-$(uname -r) \
  fnnas/hardware/rt5651/$(uname -r)
```

成功构建后，在对应内核上安装模块并执行 `depmod -a`，重启或加载 `snd-soc-rt5651`。目前构建脚本支持飞牛 6.18.18 trim 系列，新内核系列需要重新核对源码及 ABI。

板型在 `model_database.conf` 中注册为实验板型（`BUILD=no`），当前使用 `build-jm10` 直接适配官方完整镜像。上游默认批量构建尚未接入此流程。
