# TMPlayer

一个 **网易云 + QQ 音乐** 双平台的终端 / 桌面音乐播放器。支持搜索、混源本地歌单、每日推荐、推荐歌单、逐字歌词、封面毛玻璃、真实频谱，播放内核使用 mpv。

> 个人学习/自用项目。音乐接口为非官方接口，版权归各平台所有，请遵守平台条款，不要用于分发受版权保护的内容。

---

## 功能

- **双平台**：网易云 + QQ 音乐搜索、取流、歌单读取
- **两种界面**
  - TUI（终端，curses）
  - GUI（PyQt6，原生桌面，不加载浏览器内核）
- **本地混合歌单**：同一个歌单可以混入网易 + QQ 的歌曲
- **每日推荐**：中国时间每天 12:00 自动覆盖；网易个性化每日 + QQ 推荐歌单抽歌混合
- **推荐歌单**：同时拉取网易 + QQ 推荐歌单，选择后导入本地
- **登录**：网易短信 / 扫码 / 密码 / 浏览器 Cookie；QQ 浏览器 Cookie
- **浏览器导入**：自动扫描 Chrome / Chromium / Edge / Firefox（含多配置），优先导入网易 VIP；QQ 导入登录，会员状态以取流权限为准
- **播放**：mpv IPC（Unix socket / Windows 命名管道），支持暂停、seek、音量、上一首/下一首、自动下一首
- **随机播放**：固定洗牌队列，上一首回到序列里的前一格
- **歌词**：LRC / 网易逐字 yrc；逐字高亮、翻译、封面主题色
- **全屏歌词**：Folia 风格的全屏沉浸式歌词（流光渐变、平滑滚动、主题光晕）
- **封面 / 毛玻璃**：封面模糊背景 + 圆角缩略图 + 主题色
- **频谱**：Linux 下通过 cava 抓系统输出，渲染真实频谱
- **歌单管理**：筛选、右键菜单、喜欢/取消喜欢、删除、新建/重命名/删除歌单
- **打包**：Linux PyInstaller、Docker、Windows exe（build-windows.bat）

---

## 快速开始（Linux）

### 依赖

Debian / Kali / Ubuntu：

```bash
sudo apt install -y \
  python3 python3-pyqt6 python3-requests python3-cryptography \
  mpv cava ffmpeg qrencode fonts-wqy-microhei
```

说明：

- `mpv`：播放内核（必需）
- `cava`：频谱（可选，没有则歌词面板不显示频谱）
- `ffmpeg`：提供 ffplay 兜底（mpv 缺失时用）
- `qrencode`：TUI 扫码登录
- `browser-cookie3`：浏览器登录态自动导入（可选；`pip install browser-cookie3`）
- 其他发行版安装对应包；也可以 `pip install PyQt6 requests cryptography browser-cookie3`（但不建议混用系统 PyQt6）

GUI 需要 X11/Wayland 和 PulseAudio/PipeWire。

### 运行

```bash
git clone https://github.com/Jiangoduck/term-music.git
cd term-music

python3 tmplayer.py      # TUI
python3 gui.py           # GUI

./tmplayer               # 项目里的 TUI 启动器
./tmplayer-gui           # 项目里的 GUI 启动器
```

如果想把命令装到全局（类似 `~/.local/bin`），把 `tmplayer` / `tmplayer-gui` 链接进去即可。

---

## 登录

### GUI

右上角 **「浏览器导入」** 会自动读取本机浏览器里已登录的网易/QQ 账号，优先选 VIP；启动时也会自动扫描一次。也可以手动 **「登录」** 粘贴 Cookie：

- **网易云**：登录 `https://music.163.com` → F12 → Application/存储 → Cookies → `https://music.163.com` → 复制 **`MUSIC_U`**
- **QQ 音乐**：登录 `https://y.qq.com` → F12 → Network → 任意请求 → Request Headers → 复制整行 `Cookie`，需要含 `uin`、`qqmusic_key` 或 `qm_keyst`

QQ 的 `qqmusic_key` 通常只有 1–3 天有效期；应用启动时和每 6 小时会尝试续期。部分浏览器 Cookie 不支持 `QQLogin` 续期，只要 key 仍然有效就保持 `QQ✓`；只有校验失败才显示 `QQ!`，需要重新粘 Cookie。网易 `MUSIC_U` 有效期较长，应用启动时和每 24 小时会调用 `login/token/refresh` 刷新；刷新/校验失败显示 `网易!`，用短信/扫码/Cookie 重登即可。

浏览器导入会读取 Chrome/Chromium/Edge/Firefox 的多个配置目录，只取 `music.163.com` / `qq.com` 域下的登录 cookie，不上传、不打印；网易用 `vipType` 判断 VIP，同一个平台有多个账号时优先导入 VIP。QQ 的 `lvinfo` 只是“我的会员”入口，不能用来判断会员是否有效；QQ 会员状态以实际取流权限为准。

VIP 歌曲还受账号会员、数字专辑和版权限制。登录正常但原版 VIP 歌无法播放（QQ vkey 返回 `104003`）时，先确认该账号有对应会员或已购买；海外网络也可能被 QQ 音乐地区限制，这不是 key 过期。

### TUI

```bash
./tmplayer login netease          # 手机号 + 短信验证码
./tmplayer login netease --qr     # 扫码（可能被网易风控）
./tmplayer login netease --password
./tmplayer login netease --no-send   # 用已有验证码登录

./tmplayer cookie netease         # 粘贴 MUSIC_U
./tmplayer cookie netease --firefox  # 从 Firefox 读取
./tmplayer cookie qq              # 粘贴 QQ Cookie
./tmplayer browser                # 自动导入 Chrome/Edge/Firefox 已登录 VIP
```

Cookie 保存在：

```
~/.config/tmplayer/cookies.json   # 权限 600
```

---

## 每日推荐 / 推荐歌单

- **每日推荐**：中国时间每天 **12:00** 自动覆盖；应用没开时，在 12 点后首次启动补刷。手动点顶部「每日推荐」可随时刷新。
  - 内容：网易个性化每日推荐 + QQ 推荐歌单抽歌，交叉混合
  - 日期标记：`~/.config/tmplayer/daily.txt`
- **推荐歌单**：顶部「推荐歌单」→ 网易 + QQ 推荐列表 → 选择后导入本地
  - QQ 歌单的曲目数会在弹窗前并发获取（总时限 7 秒）

---

## 快捷键

### GUI

| 按键 | 功能 |
|---|---|
| `/` | 聚焦平台搜索框；回车搜索网易 + QQ |
| 双击搜索结果 | 加入当前歌单（右键可「播放」试听） |
| 双击歌单歌曲 / 回车 | 播放 |
| `Space` | 播放 / 暂停 |
| `←` / `→` | 后退 / 前进 5 秒 |
| `,` / `.` | 上一首 / 下一首 |
| `↑` / `↓` | 音量 ±5 |
| `Ctrl + ↑ / ↓` | 移动选歌光标 |
| `M` | 静音 / 取消 |
| `F` 或底栏「喜欢」 | 喜欢并存入「我的歌单」；再按一次取消 |
| `Delete` | 删除当前歌单里的选中歌曲（带确认） |
| `Y` | 全屏歌词；`Esc` / `Y` 退出 |
| `?` | 使用说明 |
| 右键歌曲 / 左侧歌单 | 播放、喜欢、加入其他歌单、删除、复制 / 新建、重命名、删除歌单 |
| 进度条 | 点击 / 拖动定位 |

### TUI

| 按键 | 功能 |
|---|---|
| `↑` / `↓` / `j` / `k` | 选择 |
| `Enter` | 播放 |
| `Space` | 暂停 / 继续 |
| `s` | 停止 |
| `←` / `→` / `h` / `l` | 后退 / 前进 5 秒 |
| `,` / `.` | 上一首 / 下一首 |
| `y` | 歌词视图 |
| `/` | 搜索双平台；`Enter` 把结果加入当前歌单 |
| `n` / `p` | 下一个 / 上一个歌单 |
| `d` | 从当前歌单删除 |
| `g` / `G` | 跳到顶 / 底 |
| `L` | 重新加载登录态 |
| `?` | 键位帮助 |
| `q` | 退出（搜索/结果模式下 `Esc` 返回） |

---

## 数据文件

```
~/.config/tmplayer/
├── cookies.json     # 登录 Cookie（600）
├── playlists.json   # 本地歌单（混合平台）
├── daily.txt        # 每日推荐日期标记（中国日期）
└── volume.txt       # 上次音量
```

---

## Docker

项目提供 Docker 方案（镜像内置 Python / PyQt6 / mpv / cava / 字体）：

```bash
docker/run-gui.sh      # GUI（挂载宿主机 X11 + Pulse）
docker/run-tui.sh      # 终端版
docker/run-login.sh login netease   # 容器内登录
docker/run-login.sh cookie netease
docker/run-login.sh cookie qq
```

- 首次运行会自动构建镜像；需要 Docker 守护进程
- 不在 `docker` 组时可以用 `DOCKER="sudo docker" ./docker/run-gui.sh`
- GUI 需要宿主机 X11 + PulseAudio；纯终端环境用 `run-tui.sh`
- Docker **包含** mpv/cava/PyQt6，宿主机只需要 Docker
- Windows 上 Docker Desktop 的 GUI 需要 WSL2/WSLg 或额外 X server + Pulse，默认脚本按 Linux 主机编写；Windows 建议直接用下面的 exe

导出/导入镜像：

```bash
sudo docker save tmplayer:latest | gzip > tmplayer-image.tar.gz
# 另一台机器
gunzip -c tmplayer-image.tar.gz | docker load
```

---

## Windows

PyInstaller 不支持从 Linux 交叉编译，需在 Windows 上构建：

1. 安装 **Python 3.11 / 3.12，64 位**（勾选 Add to PATH）
2. 下载 Windows 版 **mpv**（64 位，`mpv.exe` + DLL）
3. 在项目目录运行：

```bat
build-windows.bat
```

或手动：

```powershell
py -3 -m pip install -r requirements-windows.txt
py -3 -m PyInstaller --noconfirm --clean --windowed --name TMPlayer --onedir gui.py --collect-data tzdata
```

4. 把 mpv 的文件放进 `dist\TMPlayer\`（与 `TMPlayer.exe` 同级）
5. 运行 `dist\TMPlayer\TMPlayer.exe`

Windows 说明：

- 支持 mpv 命名管道、隐藏控制台、`mpv.exe` 同目录查找
- **没有 cava，所以没有频谱**
- 登录用 GUI「登录」粘 Cookie
- 配置目录：`C:\Users\<用户>\.config\tmplayer`
- 每日推荐仍按中国时间 12:00

---

## 项目结构

```
.
├── gui.py               # PyQt6 桌面界面
├── tmplayer.py          # curses 终端界面 + login/cookie 子命令
├── player.py            # mpv / ffplay 播放内核（Unix socket / Windows 命名管道）
├── spectrum.py          # cava 频谱
├── sources.py           # 网易 / QQ 接口
├── auth.py              # 网易登录（eapi / 扫码 / Cookie）
├── store.py             # 本地歌单存储
├── lrc.py               # LRC / yrc 解析
├── config.py            # 配置路径与读写
├── tmplayer             # TUI 启动器
├── tmplayer-gui         # GUI 启动器
├── build-windows.bat    # Windows 构建脚本
├── requirements-windows.txt
└── docker/              # Dockerfile 与运行脚本
```

---

## 技术说明

- **网易云**：明文 `/api/...`（搜索、取流、歌单）+ eapi（登录）；每日推荐使用 `/api/v1/discovery/recommend/songs`
- **QQ 音乐**：`search_for_qq_cp` 搜索、`vkey` 取流、`musicu` 歌单详情、`fcg_get_diss_by_tag` 推荐歌单
- **播放**：mpv `--input-ipc-server`；Windows 使用命名管道，Unix 使用 Unix socket
- **歌词**：网易提供逐字 yrc；QQ 的 LRC 按行内插值做逐字效果
- **频谱**：cava `raw` ASCII 输出，后台线程读帧，绘制进 TUI/GUI
- **每日推荐**：按 `Asia/Shanghai` 时区计算，电脑系统时区不影响

### 歌词效果说明

全屏歌词参考了 [Folia](https://github.com/chthollyphile/folia-major) 的沉浸式/流光思路（逐字、主题色、平滑滚动），但为 PyQt 原创实现，未复制 Folia 代码。Folia 使用 AGPL-3.0；如果你要在本项目里复用它的代码或素材，请遵循其许可证。

参考/灵感：

- [Folia](https://github.com/chthollyphile/folia-major)（AGPL-3.0，歌词效果灵感）
- [applemusic-like-lyrics](https://github.com/Steve-xmh/applemusic-like-lyrics)（歌词动效灵感）
- [NeteaseCloudMusicApi](https://github.com/Binaryify/NeteaseCloudMusicApi)、QQMusicApi（接口参考）
- [mpv](https://mpv.io/)、[cava](https://github.com/karlstav/cava)、PyQt6

---

## 已知限制

- 非官方接口，可能随时失效；账号/版权/风控由平台决定
- 网易扫码登录可能被风控（8821）；短信/Cookie 更稳
- VIP 歌曲需要有效 Cookie
- Windows 没有 cava 频谱；macOS 未做专门适配
- 歌词效果为接近 Folia 的风格，不是逐像素完全相同
- 本仓库暂未选择开源许可证；如需分发请先补充 LICENSE

---

## 免责声明

本项目仅用于个人学习与自用，不提供、不托管任何音乐内容。所有音乐版权归各平台与版权方所有。请遵守网易云音乐、QQ 音乐的服务条款，不要将本项目用于商业分发或侵犯版权的用途。使用非官方接口可能存在账号风险，请自行评估。

## 推送

```bash
./push.sh                    # 自动提交并推送当前分支
./push.sh "feat: 变更说明"    # 指定提交信息
```

不传消息时，脚本会按改动自动生成类似 `update: GUI + login/API + docs` 的提交信息，并附文件统计；也可以手动指定。脚本会 `git add -A`、拒绝疑似 cookie/密钥内容和 `cookies.json`，然后提交/推送。
