# Jetson V1 部署与运行

## 文档说明

本文档说明 V1 超声采集子模块在 Jetson 宿主机和容器内的设备、网络与持久目录边界，解决“哪些配置属于宿主机、哪些路径属于容器”的问题。它适用于 V1 的部署、启动、停止、网页候选版切换与回退；协议与安全边界分别以 `docs/protocol.md` 和 V1 已知限制为准。完整真实证据不放入 Git。

## 在 Jetson 上备份与刷写 MSP430F5529

本节适用于 USB 留在 Jetson 上的 MSP-EXP430F5529LP。通过 SSH 在宿主机调用
[烧录入口](../../scripts/flash-jetson.sh)，[读写程序](../../scripts/jetson_flash.py)
在临时容器运行。调试器和应用串口是两个接口。通过 USB 序列号选中 eZ-FET
的 `if00`，不依赖易变的 `ttyACM` 编号。不要传采集设备 ID。

### 准备工具与镜像

Jetson 使用已配置的 x86-64 QEMU/binfmt 和 Docker。使用
[TI 官方 3.11.0.001 开发包](https://software-dl.ti.com/msp430/msp430_public_sw/mcu/msp430/MSPDS/3_11_0_001/index_FDS.html)
的 Linux 64 位库，匹配此板的 eZ-FET。3.15 版在这块板返回版本冲突。
脚本不会升级调试器。容器禁用网络，映射选定的调试串口和对应的只读 USB
描述符节点。工具不装入 Core、Bridge 或系统 Python。

首次使用时，在 Jetson 创建工具目录，把同一提交中的 `scripts/flash-jetson.sh` 和
`scripts/jetson_flash.py` 复制到该目录。首次准备需要能下载 TI 包和项目固定摘要的
AMD64 镜像。自检不访问板卡。保留下载缓存和镜像后，正常刷写不需要外网。

```bash
cd ~/workspace/TUSS4470_verification/jetson-flash
bash flash-jetson.sh --setup
ls -l /dev/serial/by-id/*MSP_Tools_Driver*if00
```

在 Windows 已通过离线门禁的工作树运行以下命令。只使用首个加载地址为
`0x4400` 的正式 HEX，主闪存范围为 `0x4400–0x243FF`。脚本拒绝长度不符、
复位向量无效或哈希不符的镜像。不要直接使用包含 RAM 范围的归档 HEX。

```powershell
$tool = (Get-ChildItem .tools\msp430-gcc\*\bin\msp430-elf-objcopy.exe | Select-Object -First 1).FullName
$elf = 'firmware/build/release/tuss4470-acquisition-fw-0.2.0.2.elf'
& $tool -O ihex $elf firmware/build/main.hex
if ($LASTEXITCODE -ne 0 -or (Get-Content firmware/build/main.hex -First 1) -notmatch '^:..440000') { throw 'Check flash base' }
& $tool -I ihex -O binary --gap-fill=0xff --pad-to=0x24400 firmware/build/main.hex firmware/build/main.bin
if ($LASTEXITCODE -ne 0 -or (Get-Item firmware/build/main.bin).Length -ne 131072) { throw 'Check image' }
Get-FileHash firmware/build/main.bin | Format-List Hash
scp -i "$HOME\.ssh\tuss4470_jetson_ed25519" firmware/build/main.bin yizhouzhao@172.20.149.177:workspace/TUSS4470_verification/jetson-flash/
```

保留 Windows 端产生的 SHA-256 作为目标值。

### 实机流程和回退

1. 确认采集任务空闲且 Bridge 无待交付帧，关闭外部 7 V，保留 USB 供电。
   取得操作者授权后才可操作。只读备份也会暂时停止 MCU 并复位。
2. 停止 Bridge，保留 Core。以下命令在 Jetson 工具目录执行。将 `FET`
   设为板载调试器的 16 位序列号。第一次只备份，记录 `BACKUP main SHA256`。

   ```bash
   docker stop deploy-bridge-1
   FET='<用本板 MSP_Tools_Driver 的 16 位序列号替换>'
   bash flash-jetson.sh --confirm-external-vpwr-off "$FET"
   ```

3. 将 `NEW` 设为 Windows 上已审查镜像的哈希，`OLD` 设为本板已核对的备份哈希。
   两次确认之间保持外部电源关闭。显式执行一次写入，过程中不要拔 USB 或中断调试会话。

   ```bash
   bash flash-jetson.sh --confirm-external-vpwr-off "$FET" --program main.bin "$NEW" "$OLD"
   ```

4. 每次操作的 `before.bin` 和 `log.txt` 存在
   `~/workspace/TUSS4470_data/firmware/<时间-调试器序列号-随机后缀>/`。
   仅擦除主闪存，回读比较 131072 字节，成功后经 RST 引脚复位并释放调试器。
   `VERIFIED`、`CLOSED` 和 `SUCCESS` 只表示读回成功及调试器已关闭。
   另用 `ls -l /dev/serial/by-id/` 确认应用 CDC 的原始设备 ID。若仅有调试器，
   保持外部 7 V 关闭，短按 S3 RST 并重新检查。确认调试会话已退出后，才可重插 USB。
   若调试器也缺失且内核报告设备描述符超时，可换另一组物理口复查。
   不要因 CDC 未出现直接重复擦写。
   已经一致的镜像跳过擦写。失败时保持 7 V 关闭并查看日志，不自动重试。
5. 回退时用原 `before.bin` 作目标，目标哈希用原备份值，当前哈希用新读回的值。
   回退同样需要断电确认和授权。需要恢复采集时，确认 7 V 已恢复且稳定，
   按 S3 RST 后执行 `docker start deploy-bridge-1`，再核对 `/api/v1/device`。
   刷写通过仅证明固件内容一致，发射时序仍需单独的示波器实测。

## V1.1.4 采集修复

[本次补丁](../release/v1.1.4-release-notes.md)包含主机镜像和 MSP430 固件两部分。
同步 Git 或启动新版容器不会更新板上 Flash。先查实际烧录记录和主闪存 SHA-256。
若已核对为 [A5 修正版](../adr/0006-adc-dma-timer-trigger.md)，无需重新刷写。
旧 A0 波形仅可用于传输与存储追溯，不能当作 VOUT 数据。

仅准备镜像时，可在干净的发布标签检出目录执行以下命令，不访问 USB。
已有同版本镜像时，先核对修订和镜像 ID，避免覆盖已验证的镜像。

```sh
test "$(git rev-parse HEAD)" = "$(git rev-parse 'v1.1.4^{commit}')" &&
  test -z "$(git status --porcelain)" &&
  docker build --platform linux/arm64 --build-arg VERSION=1.1.4 \
    --build-arg VCS_REF="$(git rev-parse HEAD)" -f deploy/Dockerfile.core \
    -t tuss4470-acquisition-core:1.1.4 .
```

实际切换前记录原 Core 和 Bridge 各自的镜像及挂载，结束任务，确认待交付为零，
停止服务并备份两个持久目录。若须刷写，另按上节执行。满足下文启动前提后再用
一键启动器更新两项服务，核对容器镜像、设备空闲状态和历史记录。回退主机时按原记录
分别恢复两项服务的镜像与挂载。固件回退单独处理，旧 A0 镜像不适合声学采集。

## V1.1.3 删除补丁（历史）

本版增加网页、REST 和 CLI 删除操作，以及阻止已删记录被旧帧重放恢复的 SQLite
兼容性更新。部署前结束采集任务，核对 Bridge 待交付为 0，停止 Core 和 Bridge，
并一起备份现有 SQLite 和 spool 目录。随后按下文的默认启动流程部署正式镜像。
回退此数据库变更时保留当前数据副本，并使用与
旧版匹配的升级前备份。操作和验证范围见 [V1.1.3 说明](../release/v1.1.3-release-notes.md)。

2026-11-13，现场 Core 切换到网页编号镜像
`tuss4470-acquisition-core:1.1.3-capture-number-a903aee`，构建提交为 `a903aee`。
Bridge 运行 `tuss4470-acquisition-core:1.1.3`。切换前后设备均为 `NORMAL / IDLE`，
SQLite 与 Bridge spool 内容校验一致，历史列表可显示 15 条已有记录的库内编号。

## V1.1.2 网页补丁（历史）

V1.1.2 增加实验／分组弹窗，以及「已保存记录」按实验再按分组的两级筛选。它沿用
V1.1.1 的静态资源哈希校验，不改 REST、数据结构、采集协议或固件。正式镜像、已验证
的候选镜像与实机检查范围见 [V1.1.2 发布说明](../release/v1.1.2-release-notes.md)。

## V1.1.1 主机 UI 缓存修复（历史）

V1.1.1 修复浏览器静态资源混版：API 进程启动时固定 HTML、JavaScript 与
CSS 内容快照，HTML 用 JavaScript/CSS 的完整 SHA-256 生成资源 URL，并对三类
响应设置 `Cache-Control: no-cache`。需要更新资产时须重启 API 进程。该修复不改
实验分组、固件或协议；本次部署未执行采集、配置 Apply 或固件刷写。

Jetson ARM64 已部署并验证镜像 `tuss4470-acquisition-core:1.1.1`，镜像 ID 为
`sha256:acbc213fd0ae3ded2e15196995567e544f576d99efc3516d1a80fd804b2d1a7d`，
OCI revision 为候选源码 `7ab2b19c460b8f6f11ab504cf0ee7fd56d222ad5`。Core 与
Bridge 在正式部署验收时均运行该镜像。备份持久目录前曾停止服务，随后重新创建并启动；启动器使用
`up -d --no-build`，再次启动时要求 Jetson 上已有该镜像。部署/测试范围和缓存
验证细节见 [V1.1.1 发布说明](../release/v1.1.1-release-notes.md)。

## V1.1.0 源码、镜像与实机验证（历史）

不可变源码标签 `v1.1.0` 指向 `7db75e05875848fd02d188ba5196c2c1e06b5f5b`。
Jetson ARM64 镜像 `tuss4470-acquisition-core:1.1.0`（镜像 ID
`sha256:c4eef7032a72d5e359b77bea2afc9507166b4e853506957beab7e350a269abf3`）
由该源码修订构建；该单帧验收期间 Core 与 Bridge 均使用此镜像（不代表当前
V1.1.1 镜像或服务状态）。当时的 Compose/启动器默认值为 1.1.0；V1.1.1 使用
独立镜像标签和候选源码修订，没有改写该标签或已验收镜像。

2026-10-13 在备份 Core 和 Bridge 持久目录后完成数据库升级及一次经授权的
Pulse=1 单次采集。新增记录绑定实验组；既有 7 条归档记录及原始帧字节保持
不变，库存为 8 条（1 条分组、7 条未分组）；新增帧的筛选和 ZIP 导出核验通过，
Bridge pending=0，最终设备状态为 `NORMAL / IDLE`。该实机证据仅覆盖单帧采集、
分组、筛选和 ZIP；不覆盖周期/扫描矩阵、人工浏览器验收、时序校准或长期可靠性。
完整摘要见[历史 V1.1.0 发布说明](../release/v1.1.0-release-notes.md)，机器原件位于
`D:/Desktop/TUSS4470_data/release/v1.1.0/jetson-20261013/`。

## 宿主机与容器边界

| 项目 | Jetson 宿主机 | 容器内 |
|---|---|---|
| LaunchPad USB CDC | 核对过的 `/dev/serial/by-id/...`；也可用稳定别名 `/dev/tuss4470` | bridge：`/dev/tuss4470` |
| bridge spool | `/var/lib/tuss4470/bridge/spool` | bridge：`/var/lib/usac/spool` |
| core SQLite | `/var/lib/tuss4470/core` | core：`/var/lib/usac/database` |
| bridge→core | Compose 私有网络 | `core:8765` |
| Web/API | 宿主回环 | core：`0.0.0.0:8000` |

bridge 和 core 不共享可写目录。bridge 只拥有串口、协议校验和 pending spool；core 拥有配置策略、SQLite、REST、CLI 与 Web。

## 稳定设备名

不得根据 `/dev/ttyACM0`、`ttyACM1` 或 `ttyACM2` 的编号推断哪个端口是采集
固件。实机重启已经观察到 `MSP430-USB Example` 从 `ttyACM2` 变为
`ttyACM0`，而两个 `MSP Tools Driver` 调试端口占用其余编号。必须同时核对
产品名和本板 32 位小写十六进制序列号。启动脚本会选择唯一匹配的
`MSP430-USB Example` `by-id` 路径；手动运行 Compose 时，`USAC_SERIAL_DEVICE` 必须设置为
核对过的完整 by-id 路径，也可设置为已配置的稳定 `/dev/tuss4470` udev 别名。裸
`/dev/ttyACM*`、路径穿越和其他路径会被容器入口拒绝；变量未设置时，Bridge 会快速报错。
稳定别名必须是相对指向 `/dev` 内设备节点的标准 udev 链接；入口保留别名链，不会固定到某个 `ttyACM` 编号。

先用 `udevadm info --attribute-walk --name=/dev/ttyACM0` 核对实际设备的 `idVendor` 和 32 位小写十六进制 USB 序列号。需要创建 `/dev/tuss4470` udev 别名时，可使用 `/etc/udev/rules.d/99-tuss4470.rules`：

```udev
SUBSYSTEM=="tty", ATTRS{idVendor}=="2047", ATTRS{idProduct}=="0300", ATTRS{serial}=="替换为本板32位小写序列号", SYMLINK+="tuss4470", GROUP="dialout", MODE="0660"
```

不得照抄占位序列号。规则加载后重新插拔设备，并确认 `/dev/tuss4470` 指向预期设备。推荐仍用精确 by-id 路径：

```sh
export USAC_SERIAL_DEVICE=/dev/serial/by-id/usb-Texas_Instruments_MSP430-USB_Example_<本板32位小写十六进制序列号>-if00
```

Bridge 将宿主 `/dev` 以只读方式挂到 `/host-dev`，入口按配置建立容器内
`/dev/tuss4470` 链接；不再使用固定 `devices` 映射，也不因 USB 重新枚举而改动 Core。
`c 166:* rw` 允许 Bridge 容器访问主机上所有 major 166 字符设备（包括所有 ACM 串口）的
读写权限。只读挂载限制对设备目录视图的修改，不会撤销 cgroup 规则授予的字符设备读写权限。
该规则用于允许容器访问运行中出现的设备节点，见 [Docker 的动态设备说明](https://docs.docker.com/reference/cli/docker/container/run/#using-dynamically-created-devices---device-cgroup-rule)。
这比映射一个节点更宽，只应在受信任的 Bridge 容器中使用。

## 启动前提

1. 宿主目录已创建且运行用户可写。
2. J2=TX、J3=RX、R12 已移除，J1=8 nF、J4=6.8 nF。
3. VPWR 7 V 的极性、限流和实测电压已人工确认，并在供电稳定后按过一次 S3 `RST`；仅 USB 供电时不得传入 `--confirm-external-vpwr-7v`。
4. `USAC_SERIAL_DEVICE` 指向核对过的 `/dev/serial/by-id/...` 路径，或已配置的稳定 `/dev/tuss4470` 别名。

`compose.jetson.yaml` 中的确认参数只解除主机侧启动门禁，并不会主动产生 Burst；实际激励仍需经过配置读回、VDRV_READY、故障状态和固件安全状态机。

## Jetson 本机一键启动

启动脚本当前默认选择 `tuss4470-acquisition-core:1.1.4`。启动脚本
执行 `up -d --no-build`，不会自动构建，镜像须已存在于 Jetson；更改默认值不会
替换已有容器，实际镜像以 `docker inspect` 为准。重新执行默认启动器会按正式镜像配置启动，
可能将试用中的 Core 切到正式版。
备份持久目录前曾停止服务，备份 SHA-256 为
`63251fd22ae90c22e227f91a0dd052f002310cbb262730136fa2d49ad71e6720`。回退前应保护
新产生的数据并按备份记录恢复匹配版本；V1.1.0 镜像身份与历史证据见上文。

在仓库根目录执行：

```sh
./scripts/start-jetson.sh --confirm-external-vpwr-7v
```

脚本是启动 Core、Bridge 的唯一自动化实现。它会：

1. 检查 Docker Compose、持久目录和唯一的 `MSP430-USB Example` `by-id` 设备；
2. 幂等执行 Jetson Compose，不创建重复服务；
3. 在有限时间内等待健康接口、Bridge 连接、设备 `NORMAL/IDLE` 和启动会话中记录的 `VDRV_READY=1`；
4. 有图形桌面时调用系统浏览器打开 `http://127.0.0.1:8000/`，纯 SSH 会话则只打印网址；
5. 就绪后退出，不持续监控，也不应用配置、采集或产生 Burst。

失败诊断默认写入 `/var/lib/tuss4470/launcher/start-failure-*.log`。可通过 `USAC_SERIAL_DEVICE`、`USAC_CORE_DATA_DIR`、`USAC_BRIDGE_SPOOL_DIR`、`USAC_LAUNCHER_LOG_DIR` 和 `USAC_READY_TIMEOUT_SECONDS` 覆盖路径或等待时间。

Bridge 使用现有串口重连循环处理 USB 拔插，重新枚举后仍从稳定路径恢复连接。掉线期间
不会自动重发采集任务或配置 Apply；操作员需要确认重连和设备状态，再手动提交新操作。
Docker 的 `unless-stopped` 会恢复意外退出或主机重启后的服务；执行 `stop` 或 `down` 后仍保持
停止，需显式启动。恢复时按现场目标镜像启动 Core，再执行 Bridge-only 命令；若 `down` 已删除
容器，先按“仅网页变更：切换与回退”中的镜像命令恢复 Core。现场使用网页候选 Core 时，不要用
默认启动器恢复，因为它会切回正式 Core 镜像。更新 Compose 配置时也只部署 Bridge，以保留现场
可能正在运行的网页候选 Core 镜像：

```sh
USAC_SERIAL_DEVICE='/dev/serial/by-id/usb-Texas_Instruments_MSP430-USB_Example_<本板32位小写十六进制序列号>-if00' \
USAC_CORE_IMAGE=tuss4470-acquisition-core:1.1.4 \
  docker compose -p deploy -f deploy/compose.jetson.yaml up -d --no-deps --no-build bridge
```

`VDRV_READY` 是固件在复位、配置或采集检查时保存的状态，不是页面每次刷新时对 VPWR 的实时测量。因此启动确认必须包含供电稳定后的 S3 `RST`；脚本退出后若 7 V 再掉电，本版不会持续监控或立即更新页面状态。

需要手动启动时仍可执行：

```sh
export USAC_CORE_IMAGE=tuss4470-acquisition-core:1.1.4
export USAC_SERIAL_DEVICE=/dev/serial/by-id/usb-Texas_Instruments_MSP430-USB_Example_<本板32位小写十六进制序列号>-if00
docker compose -f deploy/compose.jetson.yaml up -d --no-build
```

启动后：

- bridge 连接真实 USB CDC，并主动连接 `core:8765`；
- CAPTURE_DATA 先写入 bridge spool，core SQLite COMMIT 后才删除 pending；
- Web/API 仅发布到 Jetson 宿主的 `127.0.0.1:8000`；
- 重建单个容器不会删除另一服务的持久数据。

停止服务使用：

```sh
docker compose -f deploy/compose.jetson.yaml down
```

停止不会删除 `/var/lib/tuss4470/core` 或 `/var/lib/tuss4470/bridge/spool`。

## 仅网页变更：切换与回退

以下保留 V1.1.3 网页编号的历史示例，仅适用于网页兼容升级。涉及后端、数据库结构、
Bridge 或固件时，按相应版本的完整部署流程执行。下列命令使用现场已构建的镜像。

1. **切换前**：结束所有采集任务，确认设备 `NORMAL / IDLE`，无运行计划和待交付帧；
   按「启动前提」人工确认外部 VPWR 和 S3 复位，并为正式 SQLite 与 Bridge spool
   保留一致性备份。即使不重建 Bridge 容器，Core 切换也会触发重新握手。
2. **切换镜像**：以下在 Jetson 仓库根目录执行。只执行所需方向的一条命令；
   `--no-deps` 保留 Bridge 容器，`--no-build` 复用已经构建的镜像。若现场不是默认
   数据目录，先核对现有挂载并把命令中的 `USAC_CORE_DATA_DIR` 改为原值。

   ```sh
   # 切到网页编号镜像
   USAC_CORE_IMAGE=tuss4470-acquisition-core:1.1.3-capture-number-a903aee \
     USAC_CORE_DATA_DIR=/var/lib/tuss4470/core \
     docker compose -p deploy -f deploy/compose.jetson.yaml up -d --no-deps --no-build core

   # 回到正式 V1.1.3 Core
   USAC_CORE_IMAGE=tuss4470-acquisition-core:1.1.3 \
     USAC_CORE_DATA_DIR=/var/lib/tuss4470/core \
     docker compose -p deploy -f deploy/compose.jetson.yaml up -d --no-deps --no-build core
   ```

3. **切换后**：核对两个容器的镜像和运行状态，等 Bridge 重连后确认设备空闲，再打开网页。

   ```sh
   docker inspect deploy-core-1 deploy-bridge-1 --format '{{.Name}} {{.Config.Image}} {{.State.Status}}'
   curl -fsS http://127.0.0.1:8000/api/v1/health
   curl -fsS http://127.0.0.1:8000/api/v1/device
   ```

Jetson 本机访问 `http://127.0.0.1:8000/`；Windows 通过已建立的 SSH 隧道访问
`http://127.0.0.1:18080/`。切换后刷新浏览器即可，必要时用 `Ctrl+Shift+R`。
回退只切 Core 镜像，**不要恢复旧数据库快照**，否则可能覆盖实机测试期间新保存的数据。
