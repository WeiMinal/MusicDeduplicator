# MusicDeduplicator

[简体中文](README.md) · [English](README.en.md)

通过**比较实际音频内容**，而非依赖文件名或标签，找出音乐库中的重复专辑和歌曲，并安全清理。

- **比较音频本身。** 每个文件都用 Chromaprint 生成指纹，并在本地比较。即使同一专辑分别保存为 FLAC 和 MP3，或副本的标签不同、缺失，也能匹配。无需账号、API 密钥或联网。
- **推荐保留更好的副本。** 专辑模式按无损、有损、编码规格和码率排序；只有保留了同等或更高规格的副本，才会建议移走另一份。编码参数不能证明原始音源质量，仍应由你审核。
- **保持专辑完整。** 默认的专辑模式不会从保留的专辑中抽走单曲。标准版不会仅因豪华版包含相同曲目就被移除；有意重复的曲目，以及内容不同的 Explicit / Clean 版本，都会受到保护。
- **先生成可审核的计划。** `scan` 不修改文件，只生成待清理文件、保留副本和原因。执行时会重新检查文件，默认移动而非删除，并记录操作以便撤销。
- **处理复杂的音乐库。** 程序会处理损坏文件、软链接、硬链接、macOS 的 `._` 文件和 NAS 元数据目录。必要时通过 FFmpeg 解码并匹配损坏文件；含无法读取文件的目录不会被清理。
- **可在电脑或手机浏览器审核。** `musicdedup serve` 展示封面、音质信息和重复分组，支持即时 A/B 试听、逐组或批量审核，以及从页面重新扫描。
- **可选的全局单曲去重。** 在整个音乐库中查找跨专辑、跨目录或同目录的重复录音，单独审核并移入隔离目录。详见[全局单曲去重指南](docs/global-tracks.md)。

> 以下原有专辑扫描与清理说明适用于默认的专辑模式。全局单曲去重是独立的可选流程，可能影响专辑完整性。

## 界面截图

以下截图使用虚构乐队和合成音频制作的演示音乐库，可通过 [`tools/make_demo_library.py`](tools/make_demo_library.py) 生成（见「开发」）。

**概览：** 显示音乐库规模、预计可清理容量、上次扫描后的新增内容，以及扫描结果。

![概览：曲目数量、容量、可清理空间、音质分布、新增音乐、保留的专辑版本、相似版本及无法读取的文件](docs/screenshots/overview.png)

**审核重复分组：** 并排展示保留副本（24-bit/96 kHz）和建议移走的副本。匹配连线显示曲目对应关系；点击 ▶ 可试听一对文件。

![审核页面：标记保留与移走的专辑卡片，以及连接匹配曲目的面板](docs/screenshots/review.png)

**比较剪辑版本：** Clean 版本（A）有一段被静音。两条波形共用时间轴，红色区域标出差异；切换 A/B 不会丢失播放位置。

![比较 Explicit 和 Clean 版本：对齐的波形与红色差异区域](docs/screenshots/compare-edit.png)

**比较不同格式的相同音频：** 高规格 FLAC 与 320 kbps MP3 的波形逐段对齐。

![比较同一首歌的 FLAC 和 MP3：两条相同的波形](docs/screenshots/compare-same.png)

**批量决定：** 在列表中查看各组保留和移走版本的规格，再一起确认。

![批量列表：复选框、保留与移走版本的音质以及各组容量](docs/screenshots/bulk.png)

**音乐库：** 展示全库统计信息及上次扫描后新增的专辑。

![音乐库页面：总量、新增音乐、格式、位深、采样率及主要艺人](docs/screenshots/library.png)

**从页面扫描：** 实时显示速度、预计剩余时间及停止按钮；停止不会丢失已写入缓存的指纹。

![扫描进度：指纹计算速度、剩余时间和停止按钮](docs/screenshots/scanning.png)

**手机界面：** 同一套页面会把副本纵向排列，并让审核按钮保持易于触及。

<p>
  <img src="docs/screenshots/mobile-overview.png" width="260" alt="手机上的概览页面">
  <img src="docs/screenshots/mobile-review.png" width="260" alt="手机上的重复分组审核页面">
</p>

**浅色主题：**

![浅色主题下的审核页面](docs/screenshots/review-light.png)

## 安装

需要 Python 3.10 或更新版本，以及 Chromaprint 的 `fpcalc`。

```bash
# 1. 安装 fpcalc
sudo apt install libchromaprint-tools     # Debian/Ubuntu
sudo dnf install chromaprint-tools        # Fedora
sudo pacman -S chromaprint                # Arch
brew install chromaprint                  # macOS
# Windows：从 https://acoustid.org/chromaprint 下载 fpcalc，并加入 PATH

# 2. 安装 musicdedup（pipx 会使用独立环境）
pipx install git+https://github.com/JameZUK/MusicDeduplicator.git
```

没有 `pipx` 时，可使用虚拟环境。近期 Debian 和 Ubuntu 版本会拒绝直接执行 `pip install`，并提示 `externally-managed-environment`。

```bash
git clone https://github.com/JameZUK/MusicDeduplicator.git
cd MusicDeduplicator
python3 -m venv .venv
source .venv/bin/activate        # Windows：.venv\Scripts\activate
pip install .
```

以上命令安装原作者版本。若要安装此 Fork 中的全局单曲去重功能，请将两个 GitHub 地址中的 `JameZUK` 改为 `WeiMinal`。已有安装的迁移与 Docker 使用方法见[全局单曲去重指南](docs/global-tracks.md)。

## 三步使用

**1. 扫描。** 这一步只读取音乐文件。

```bash
musicdedup scan ~/Music
```

首次扫描会为每个文件计算指纹，通常让所有 CPU 核心参与；具体速度取决于设备和文件。结果会缓存，后续扫描可以复用。程序打印报告，并写入 `musicdedup-plan.json`：

```text
Duplicate folders: 3 folder(s) duplicate or are contained in another.
  [1] keep    Artist/Album [24-bit]  (11 tracks)
      remove  Artist/Album (CD rip)  (same album, 336.8 MB)
      remove  Downloads/Album  (same album, 298.1 MB)
  ...
Kept intact: smaller editions whose tracks are all in a bigger edition ...
Similar versions (same recording, different somewhere: edits, remasters, alternate mixes): 2 ...
Audio files that could not be read (possibly corrupt): 4 ...

Plan: remove 25 files (22 audio), freeing 635.0 MB.
```

上方是程序原样输出的示例；其中的数量均为虚构数据。

**2. 检查计划。** 查看报告或打开 `musicdedup-plan.json`。每个待移走文件都会列出保留的副本及原因。

**3. 执行计划。** 建议把重复文件移出音乐库；也支持明确指定永久删除。

```bash
musicdedup apply musicdedup-plan.json --move-to ~/Duplicates --dry-run   # 模拟执行
musicdedup apply musicdedup-plan.json --move-to ~/Duplicates             # 实际移动
musicdedup undo ~/Duplicates/musicdedup-journal-20261024-084704.jsonl    # 撤销移动
```

`--delete` 会永久删除文件，并要求输入 `delete` 确认。

若扫描使用了同一批文件的另一挂载路径（例如只读路径），可用 `--act-on SCANNED=LIVE` 将计划应用于实际可写路径，例如 `--act-on /mnt/music-ro=/srv/music`。执行前会在实际路径重新检查大小与修改时间。隔离目录可以放在音乐库中的隐藏目录，如 `/srv/music/.musicdedup-quarantine`；扫描不会进入隐藏目录。每次操作前都会确认待移走文件和保留副本仍存在且未变化，检查失败的项目会跳过并列出。

## 在浏览器中审核

`musicdedup serve` 会为计划启动 Dashboard，让你在页面中审核：

```bash
musicdedup serve musicdedup-plan.json --move-to ~/Duplicates
# 然后打开 http://127.0.0.1:8650/
```

- **概览：** 显示音乐库规模、预计可清理容量、音质分布、新增音乐、保留的专辑版本、相似版本及无法读取或损坏的文件。
- **逐组审核：** 每组以专辑卡片展示封面和规格。匹配连线指向保留目录中的对应歌曲。可按 <kbd>A</kbd> 确认、<kbd>S</kbd> 全部保留，或手动选择保留副本；<kbd>J</kbd>/<kbd>K</kbd> 切换分组。
- **列表审核：** 在表格中批量勾选、确认或跳过。筛选条件包括「仅相同专辑」及「仅移走有损版本」。
- **波形与试听：** 同一时间轴上展示两个副本及差异，剪辑处以红色标出。A/B 同步播放，按 <kbd>A</kbd>/<kbd>B</kbd> 可即时切换；还支持自动切换和循环试听差异区域。
- **音乐库：** 展示曲目、容量、时长、艺人、格式、位深、采样率及主要专辑，并列出上次扫描后的新增内容与扫描历史。
- **重新扫描：** 以 `--library FOLDER` 启动 `serve` 后，可在页面查看进度并停止。扫描在独立进程中运行，结束后会释放其内存；已生成的指纹会立即缓存。未变化分组的审核决定可延续到新计划。加 `--scan-on-start` 可在服务启动时扫描。
- **执行与撤销：** 先预览和模拟执行，再移动文件；只有显式使用 `--allow-delete` 才能从页面删除。操作历史展示 Dashboard 和 CLI 的执行记录，并可撤销移动。
- **手机和平板：** 布局适配小屏幕，副本纵向排列，审核按钮保持可见，并可通过 ‹ › 切换分组。

审核决定会保存在运行 Dashboard 的设备上，可稍后或换一台设备继续。按下执行按钮前不会改变音乐文件；正式执行仍使用与 CLI 相同的校验。

`--act-on` 同样适用于 Dashboard，让只读扫描路径和实际操作路径分开。波形需要服务端安装 `ffmpeg`。比较时浏览器会先载入两个副本；高规格文件可能需要等待数秒，这样切换时才能即时播放。

### 访问范围

Dashboard 默认只监听 `127.0.0.1`。如需从其他设备访问，可选择：

| 场景 | 参数 | 允许访问的对象 |
|---|---|---|
| 局域网，无登录 | `--host 0.0.0.0` | 仅私有地址；可用 `--allow 192.168.0.0/24` 缩小范围 |
| 放在登录代理之后 | `--host 0.0.0.0 --auth authelia --trusted-proxy 10.0.0.5` | 仅接受代理携带 `Remote-User` 标头的请求，并在历史中记录用户名 |

两种方式都会阻止来自其他网站的操作请求；音频、封面和比较内容只对计划中的文件开放。若通过域名访问，需要用 `--hostname dedup.example.lan` 加入该域名，以阻止 DNS 重绑定；代理还应透传原始 `Host` 标头。nginx 配合 Authelia 时，可在 `auth_request` 配置旁添加 `proxy_set_header Host $host;`。

### 作为服务运行

如需保持 Dashboard 运行并随时重新扫描，可通过 systemd 启动带 `--library` 的 `serve`。示例：

```ini
# /etc/systemd/system/musicdedup-web.service
[Unit]
Description=musicdedup dashboard
After=network-online.target
Wants=network-online.target

[Service]
User=listener
WorkingDirectory=/home/listener/musicdedup
ExecStart=/home/listener/musicdedup/.venv/bin/musicdedup serve plan.json \
    --host 0.0.0.0 --library /srv/music --move-to /srv/music/.musicdedup-quarantine \
    --log-file dashboard.log
Nice=10
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

首次启动会显示扫描页面，可点击「扫描」或加 `--scan-on-start`。若音乐保存在网络或自动挂载的共享目录，应让该服务在挂载完成后启动。对自动挂载目录，可依赖其 `.automount` 单元的 `Wants=` 与 `After=`，避免空闲卸载时停止服务。

## 哪些情况算重复

下表描述**默认专辑模式**；全局单曲模式的规则见[单曲指南](docs/global-tracks.md)。

| 情况 | 处理方式 |
|---|---|
| 两个目录的音频相同，格式或标签不同 | 保留质量更好的目录，移走其余副本 |
| 一个目录中的曲目全部包含在同一版本的更大目录中 | 视为不完整副本，建议移走 |
| 标准版的曲目也都出现在豪华版中 | **保留**并报告；仅加 `--remove-smaller-editions` 才考虑移走 |
| 较小目录的副本音质更好，如 FLAC 标准版与 MP3 豪华版 | 两者都保留，不移走更好版本 |
| Explicit / Clean、Radio Edit 等有剪辑差异的版本 | 不视为重复，报告差异位置 |
| 时间结构不同的混音或重制版 | 不视为重复 |
| 只共享部分曲目的专辑、精选辑 | 两者都保留，并报告共享曲目 |
| 同一目录中意外出现两份相同曲目 | 先报告；加 `--within-folders` 才考虑移走额外副本 |
| 多碟发行中的单张碟同时出现在其他发行中 | **保留**，以维持整套完整；仅整套发行都被处理，或同套中有副本时才考虑移走 |
| 专辑有意重复某首歌且曲目序号不同 | 保留原状 |
| 目录中有无法读取或损坏的音频 | 不移走该目录，并列出损坏文件 |
| 文件损坏但仍可播放 | 尝试经 FFmpeg 跳过坏帧后匹配；有干净副本时优先保留干净副本，但编码规格仍影响排序 |
| 静音或很短的曲目 | 不单独作为重复证据 |
| 软链接、硬链接 | 忽略，不视为额外副本 |

同等规格的多个副本会依次比较目录曲目数、质量、`--prefer` 指定的目录、路径深度和字母顺序，因此相同音乐库会得到一致的计划。

仅处理被移走目录**直接包含**的文件：音频、封面、`.nfo`、`.cue` 等。子目录独立判断。只有该目录所有音频都已移走，才会移走封面。全局单曲模式只移动音频，保留共用资源。

## 命令参数

```text
musicdedup scan LIBRARY [LIBRARY ...]
  -o, --plan FILE              计划文件位置（默认：musicdedup-plan.json）
  --prefer FOLDER              同等质量时优先保留此目录，可重复指定
  --remove-smaller-editions    也考虑移走完整包含于更大目录的版本
  --within-folders             也处理同目录中意外重复的副本
  --exclude PATTERN            跳过名称或相对路径匹配的目录，可重复指定
  --workers N                  并行计算指纹的任务数（默认：CPU 数）
  --cache FILE / --no-cache    指纹缓存（默认：~/.cache/musicdedup/fingerprints.db）
  --full-report                打印所有条目，而非前 25 项

musicdedup apply PLAN (--move-to DIR | --delete) [--dry-run] [--yes] [--journal FILE]
                 [--act-on SCANNED=LIVE]
musicdedup undo JOURNAL [--dry-run]
musicdedup serve PLAN [--host ADDR] [--port 8650] [--move-to DIR] [--allow-delete]
                 [--auth none|authelia] [--allow CIDR] [--trusted-proxy CIDR] [--hostname NAME]
                 [--library FOLDER] [--scan-on-start] [--act-on SCANNED=LIVE] [--cache FILE]
                 [扫描参数：--exclude、--prefer、--within-folders、--workers 等]
musicdedup cache info|clear

所有命令均支持：-v/--verbose、-q/--quiet、--log-file FILE
```

一次扫描多个目录，例如 `musicdedup scan ~/Music ~/Downloads --prefer ~/Music`，可以查找它们之间的重复内容。隔离目录会为每个扫描目录建立独立子目录。

可用于定时或无人值守运行：`scan` 不会交互询问；非终端环境执行 `apply` 时必须显式加 `--yes`。

## 工作原理

1. **扫描。** 遍历目录但不跟随软链接，用 `fpcalc` 并行计算每首歌的完整指纹。如果 `fpcalc` 无法读取文件，就用 `ffmpeg` 解码并跳过坏帧；发现跳过的内容会标记为损坏。指纹、格式和标签按路径、大小及纳秒级修改时间缓存。
2. **比较。** 对时长接近的曲目对齐指纹，计算整体及每个 2.5 秒窗口的不同位比例。
   - 相同录音的重新编码通常整体差异低于 10%，且没有窗口超过 13%。
   - 剪辑版本可能整体差异较小，但某个窗口差异很大，因而可以定位剪辑点。
   - 不同混音和不同歌曲的差异通常达到 25% 或更高。

   这些阈值来自实际音乐库的测量。
3. **规划。** 对目录排序；只有排名更高且会保留的目录，为当前目录的每首曲目都提供同等或更好的副本时，才会建议移走当前目录。计划为 JSON 文件，结构见 `src/musicdedup/planner.py`。
4. **执行。** 操作前重新校验每个文件；移动不覆盖现有文件，每步立即写入操作日志。

## 从 1.x（`musicorganise.py`）升级

2.x 是重写版本，不再使用 AcoustID。1.x 依赖 AcoustID 的录音 ID，可能把 Explicit / Clean 视为同一录音，也可能给相同文件不同 ID。2.x 直接比较音频，不需要 API 密钥。旧的 `config.json` 和 `file_cache.db` 不再使用；确认不需要回滚后可自行清理。

`python3 musicorganise.py -p PATH -a list|move|delete [-m DIR] [--dry-run] [-y]` 仍可作为新命令的兼容入口，但建议使用 `musicdedup`。

## 开发

```bash
pip install -e '.[dev]'
ruff check .
pytest                 # 安装 ffmpeg 和 fpcalc 后运行集成测试
```

Dashboard 源码在 `web/`（Svelte + Vite），构建产物已提交至 `src/musicdedup/web/static/`，安装软件不需要 Node。修改界面后执行：

```bash
cd web && npm install && npm run build      # npm run dev 可代理到运行中的 musicdedup serve
```

如想在不碰私人音乐库的情况下试用，可生成约 750 MB 的演示音乐库（虚构乐队、合成音频，需要 FFmpeg）：

```bash
python tools/make_demo_library.py ~/demo
musicdedup serve ~/demo/plan.json --library ~/demo/Music --within-folders --move-to ~/demo/Quarantine
python tools/make_demo_library.py ~/demo --later   # 增加一张专辑，供重新扫描时查看“新增音乐”
```

## 全局单曲去重

打开「全局单曲去重」可选页面，在整个音乐库中审核单曲副本。页面可比较版本、推荐保留文件，并将已确认的音频文件移入隔离目录。规则、审核步骤、迁移和 Docker 部署方法见[中文指南](docs/global-tracks.md)；也可阅读 [English guide](docs/global-tracks.en.md)。

## 许可证

采用 MIT 许可证，见 [LICENSE](LICENSE)。
