# 全局单曲去重

全局单曲去重是可选功能，用于审核跨专辑、跨目录及同目录的重复录音。原有专辑去重仍是默认模式，两种模式分别保存审核决定。页面可在右上角切换简体中文和 English；[English guide](global-tracks.en.md) 可单独阅读。

## 扫描与匹配

在已配置 `--library` 的 Dashboard 中打开「全局单曲去重」，点击「扫描全库单曲」。也可以使用 CLI 扫描，再用 `musicdedup serve` 打开计划：

```sh
musicdedup scan /library --global-tracks --workers 2 --cache /data/fingerprints.db -o /data/plan.json
```

扫描会核对当前文件与缓存，仅为新增或变化的文件重新计算指纹。「扫描前缓存覆盖率」指扫描开始时直接复用有效缓存的比例；有效指纹数量也包含本次新计算的结果。匹配歌曲数、匹配关系数与建议移走的文件数含义不同，不能互相替代。普通扫描会生成仅供专辑模式使用的快照；CLI 的 Apply 仍针对专辑计划。

分组只使用与最终保留文件存在直接 `same` 指纹匹配的录音。若 A 与 B、B 与 C 匹配，但 A 与 C 不匹配，规划器可能保留额外副本。Variant、Gap 与信息不足的弱匹配不会成为默认安全清理依据，可单独试听复核。每个文件最多进入一个待审核分组。

## 审核

可按曲名、艺人、专辑搜索，并用筛选和排序缩小范围。左右方向键切换分组；「A/B 试听对比」使用同步播放器与波形。「改为保留此版本」会同时选择该文件并确认该组；「全部保留」跳过该组；「撤销审核决定」恢复未审核状态。批量审核只接收当前可见、尚未决定的低风险分组。带风险提示的分组需要逐组确认。

推荐顺序会考虑解码状态、编码信息、标签完整度及目录情况；目录中已观察到的曲目数仅用于同等条件下的比较。采样率、位深、文件大小和「无损」扩展名都不能证明母带来源，也不能识别升采样或有损转无损。标题及艺人标签可能缺失或错误。遇到 Live、Remix、伴奏、语言版本等疑点时，请查看路径并试听；没有版本标记也不代表一定是同一演出。

## 模拟执行、移动与撤销

执行区统计的是**所有已确认分组**，包括当前筛选条件隐藏的分组。先核对待移走文件清单、隔离目录和受影响的专辑，再运行「模拟执行」。模拟执行不会移动文件。正式移动前需确认专辑影响；单曲模式只移动已审核的音频文件，保留目录、共用封面、歌词及其他附属文件。若保留版本位于另一目录，原专辑仍会缺少该曲目。

移动记录可在「操作历史」中撤销。恢复目标路径已有文件时，应先解决冲突再重试。建议使用支持排他性重命名的文件系统，避免隔离目录同名文件被覆盖。若隔离目录与音乐库位于同一磁盘，移动不会释放磁盘空间。

## 现有安装迁移

沿用原有扫描目录、实际操作路径映射、缓存、计划文件和运行用户的状态目录。保留容器的用户、挂载权限、认证设置及资源限制。在**现有容器内**运行下面的命令确认状态位置：

```sh
python3 -c 'from musicdedup.state import default_state_dir; print(default_state_dir())'
```

现有审核与历史文件会原位读取；新增单曲审核文件按扫描 ID 独立保存。每次新的全局扫描都需要重新审核单曲方案。两种模式共用文件快照、隔离目录、操作锁与历史记录。指纹缓存沿用 2.1.2 的 SQLite 结构（`user_version` 为 3）；未知结构会由原扫描器重建。备份前先停止服务，完整复制数据目录，包含可能存在的 SQLite WAL、SHM 文件，并保留隔离目录中的操作记录。备份应放在源码仓库外。

## Linux ARM64 Docker

仓库的 Dockerfile 会打包已构建的 Web 页面。默认运行镜像安装 Debian 的 FFmpeg 和 Chromaprint。可在目标设备构建，也可用支持 `linux/arm64` 的构建环境。若已有包含 `python3`、`numpy`、`mutagen`、`tqdm`、`ffmpeg` 和 `fpcalc` 的运行镜像，可在构建时加上 `--build-arg RUNTIME_IMAGE=YOUR_LOCAL_IMAGE`。替换现有服务前应核对最终镜像中的解码器版本。

以下是通用的**单行 SSH 命令**。先将 `HOST` 设为 SSH 目标地址，在宿主机仓库外准备私有配置文件 `~/musicdedup.env`，定义 `LIBRARY`、`LIVE`、`QUARANTINE`、`DATA` 及 `RUN_AS`（数字 UID:GID）。按实际需要授予写权限。示例从宿主机的源码检出构建，端口仅绑定回环地址：

```sh
ssh "$HOST" 'cd "$HOME/MusicDeduplicator" && docker build --platform linux/arm64 -t musicdedup:tracks .'
ssh "$HOST" 'docker run --rm --read-only --entrypoint fpcalc musicdedup:tracks -version'
ssh "$HOST" '. "$HOME/musicdedup.env" && docker run -d --name musicdedup --user "$RUN_AS" --read-only --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp:rw,nosuid,nodev --cpus 1 --memory 512m --pids-limit 96 -e OPENBLAS_NUM_THREADS=1 -p 127.0.0.1:8650:8650 -v "$LIBRARY:/library:ro" -v "$LIVE:/live/library:rw" -v "$QUARANTINE:/quarantine:rw" -v "$DATA:/data:rw" musicdedup:tracks serve /data/plan.json --host 0.0.0.0 --library /library --act-on /library=/live/library --move-to /quarantine --cache /data/fingerprints.db --workers 2'
ssh -L 8650:127.0.0.1:8650 "$HOST" -N
```

打开本机 8650 端口访问转发后的页面。迁移已有服务时，应在原部署定义中替换镜像，并继续使用**原状态目录**；`XDG_STATE_HOME` 指向 `musicdedup` 状态目录的父目录。扫描和 A/B 试听期间应在目标设备观察资源占用，不能将此示例的限制视为已通过实测。

**回滚：** 先停止服务，完成或撤销已记录的移动，再切回旧镜像和部署参数。仅回滚服务不会把歌曲移回原位。只有音乐库状态与备份时一致，才可恢复旧计划和审核快照；应保留升级后的操作记录与历史，以便恢复。文件状态不确定时重新扫描。

## 测试与试听说明

开发环境运行 `pytest -q` 和 `ruff check .`。真实音频测试需要 `ffmpeg` 与 `fpcalc`。浏览器测试需安装可选的 Playwright Python 测试工具，设置 `MUSICDEDUP_BROWSER` 为本地 Chromium 路径，再运行 `pytest -q tests/test_global_browser.py`。测试音乐库均在临时目录中生成。

DSF、DFF 试听由服务端 FFmpeg 临时转码为双声道、16-bit、44.1 kHz PCM WAV，仅用于比较演出版本；原文件和指纹不会被改写。状态目录需有单份试听文件所需的可写空间（最多 400 MiB）。转码请求串行执行，超时为两分钟。DSD 与 PCM 混合的无损分组需要逐组审核。界面语言选择保存在当前浏览器中；文件路径、音乐标签按原样显示，系统或解码器诊断仍可能显示原始语言。
