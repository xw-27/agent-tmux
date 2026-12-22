# agent-tmux

基于 **tmux 3.8a** 的原生源码补丁（[`patches/tmux-3.8a-overview.patch`](patches/tmux-3.8a-overview.patch)）：新增一个 `overview` 命令和全屏监控大屏覆盖层，其余全部是原生 tmux，构建产物就是 `tmux`，与原版完全兼容（同样的命令、默认 Socket、`~/.tmux.conf`）。

- 只读采样各终端输出，不改 PTY 尺寸、不触发 `SIGWINCH`、不占用默认快捷键；
- 大屏是客户端视图栈上的临时覆盖层，关闭后不残留进程或 Server 状态；
- `tmux -V` 显示 `tmux 3.8a-overview`，用于区分自构建版本。

当前大屏的界面设计、配色与交互说明见 [`docs/overview-design.md`](docs/overview-design.md)。

## 安装

### 本地 pacman / AUR 包（Arch Linux）

`packaging/aur/` 提供本地 PKGBUILD（包名 `tmux-overview`，安装 `/usr/bin/tmux`，`provides`/`conflicts` 为 `tmux`）。需要 `base-devel` 和 `git`：

```bash
git clone https://github.com/xw-27/agent-tmux.git
cd agent-tmux
paru -Bi packaging/aur
# 或
(cd packaging/aur && makepkg -si)
```

若系统已安装官方 `tmux`，请先 `sudo pacman -Rns tmux`（包会声明与 `tmux` 冲突）。

### 源码构建

依赖 tmux 3.8a 的常规构建环境：`gcc`、`make`、`autoconf`、`automake`、`pkg-config`、`bison`、`libevent`、`ncurses`。

```bash
git clone https://github.com/xw-27/agent-tmux.git
cd agent-tmux
./scripts/build-tmux.sh
sudo install -Dm755 .build/tmux-3.8a/tmux /usr/local/bin/tmux
```

`/usr/local/bin` 在 PATH 中优先于 `/usr/bin`，因此 `tmux` 会使用自构建版本。如果之前已有 tmux Server 在运行，先执行 `tmux kill-server`，再重新启动才会使用新二进制。

不装到系统也可以直接用 `.build/tmux-3.8a/tmux`。

手工应用补丁：

```bash
git clone --branch 3.8a --depth 1 https://github.com/tmux/tmux.git
cd tmux && git apply /path/to/agent-tmux/patches/tmux-3.8a-overview.patch
sh autogen.sh && ./configure && make -j4
```

## 使用

**冷启动（推荐）**：任意裸终端直接执行，无需已有会话或客户端——

```bash
tmux overview
```

无会话时大屏显示空态并持续轮询，新会话出现后自动上墙；按 `n` 新建会话，按 `Enter` 退出大屏并 attach 到选中终端。

也可以在 tmux 内打开覆盖层，写入 `~/.tmux.conf`：

```tmux
bind-key   g   overview    # Prefix + g
bind-key -n M-g overview   # Alt + g
```

启动并进入 tmux 会话后，按 `Ctrl-b g` / `Alt+g` 打开大屏。也可以在已连接客户端的 tmux 会话里直接执行：

```bash
tmux overview -c client-name
tmux overview -t %3
```

### 操作

| 按键 | 作用 |
| --- | --- |
| 方向键 / `h j k l` / `Home` `End` / `Tab` / 鼠标 | 移动焦点 |
| `PgUp` `PgDn` / `[` `]` | 翻页 |
| `n` | 独立模式（冷启动）下新建会话 `ov-N` |
| `1`–`9` | 跳到当前页第 N 个终端 |
| `Space` | 无损窥视选中终端；再按缩回网格 |
| `Enter` | 跳到选中终端（覆盖层：`Session → Window → Pane`；独立模式：attach 过去） |
| 窥视中 `←` `→` / `h` `l` | 横向滚动 |
| 窥视中 `[` `]` | 切换上 / 下一个终端 |
| `q` / `Esc` / `Prefix` + `@overview-key` / `M-g` | 关闭大屏 |

重新打开大屏时，选中框仍停在已跳转的终端上；目标终端已销毁时自动顺移到相邻终端。

### 配置项

```tmux
set -g @overview-key             g      # 大屏内同键退出（配合 prefix）
set -g @overview-alt-key         M-g    # Alt 组合退出键；off / none / disabled 关闭
set -g @overview-refresh-ms      200    # 采样间隔（毫秒，下限 50）
set -g @overview-active-ms       1500   # 输出变化后活跃高亮保持时间
set -g @overview-min-card-width  26     # 卡片最小宽度
set -g @overview-min-card-height 7      # 卡片最小高度
set -g @overview-show-clock      on     # 顶栏时钟
```

### 功能

- 冷启动：裸终端 `tmux overview` 直接进大屏，无会话空态轮询、`n` 新建会话、`Enter` attach；
- Zero-Box 无边框卡片墙：表面分层 + 左脊柱（选中 `▌` / 活跃 `▏`），活跃绿点带 1.5s 余晖衰减与"刚完成"琥珀提醒；
- 顶栏精简统计（`N 终端 · ● N 活跃`）与时钟，多页时显示页码；
- 卡片实时显示终端底部最新行，保留原始 ANSI 颜色；
- `Space` 无损窥视：满宽原尺寸显示、视口滑槽、边缘渐隐、`[ ]` 快速切卡；
- 异常提示用底栏右侧局部胶囊 Toast，不整行刷屏；
- 跨会话 `Enter` 瞬移与焦点记忆；
- 支持 `resize-pane -Z` 缩放窗口，仍枚举所有隐藏后台 Pane；
- 多客户端各自独立开关，互不干扰；
- 终端被销毁后网格自动重排，窥视中的终端销毁时退回网格并提示。

## 实现

| 文件 | 职责 |
| --- | --- |
| `cmd-overview.c` | 注册 `overview` 命令，经原生 `popup_display()` 拉起覆盖层 |
| `overview-tui.c` | 采样、布局、分页、状态机、键鼠处理与绘制 |
| `overview-ansi.c` | `capture-pane -e` 输出解析、宽字符画布、差分终端渲染 |
| `overview-keys.c` | UTF-8 / CSI / SGR 鼠标 / Alt 按键解码 |
| `overview.h` | 内部接口 |

覆盖层以 `tmux --overview-tui` 隐藏模式运行，通过自身只读子命令（`list-panes`、`capture-pane`、`list-clients`）采样，不改写 Server 状态，退出即销毁全部状态。

## 测试

```bash
pip install pyte
scripts/build-tmux.sh
tests/run_integration.sh
# 或指定二进制
TMUX_BIN=/usr/local/bin/tmux tests/run_integration.sh
```

集成测试用真实 PTY 端到端覆盖 9 个场景：开关零侵入、CLI 非阻塞拉起、活跃检测与无损窥视、跨会话跳转 / 焦点记忆 / Zoom 穿透、终端销毁重排与提示、分页与数字键、鼠标、多客户端隔离、`@overview-*` 配置。缺少 `/dev/ptmx` 的容器会自动在私有 devpts 命名空间中运行。

## 许可证

本项目以 [MIT](LICENSE) 许可发布。补丁基于上游 [tmux 3.8a](https://github.com/tmux/tmux)（BSD-2-Clause / BSD-3-Clause / ISC），上游代码版权归其作者所有。
