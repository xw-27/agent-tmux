# agent-tmux

基于 **tmux 3.8a** 的原生源码补丁（[`patches/tmux-3.8a-overview.patch`](patches/tmux-3.8a-overview.patch)）：只新增一个 `overview` 命令和全屏监控大屏覆盖层，其余全部是原生 tmux。

- 只读采样各终端输出，不改 PTY 尺寸、不触发 `SIGWINCH`、不占用默认快捷键；
- 大屏是客户端视图栈上的临时覆盖层，关闭后不残留进程或 Server 状态；
- 以 `agent-tmux` 为名安装时使用独立 Socket（`/tmp/tmux-$UID/agent-tmux`）和独立配置（`~/.agent-tmux.conf`），可与系统 `tmux` 共存。

## 安装

### 本地 AUR 包构建（Arch Linux）

无需 AUR 账号或在线仓库，直接使用仓库里的 [`packaging/aur/PKGBUILD`](packaging/aur/PKGBUILD) 本地安装：

```bash
git clone https://github.com/xw-27/agent-tmux.git
cd agent-tmux

paru -Bi packaging/aur              # 用 paru 本地构建并安装（-i 表示安装）
# 或
(cd packaging/aur && makepkg -si)  # 用 makepkg + pacman 本地构建安装
```

需要 `base-devel`、`git`。安装后命令为 `/usr/bin/agent-tmux`，附 man 页和 license，不会覆盖 `/usr/bin/tmux`。

### 源码编译安装（任意 Linux）

依赖 tmux 3.8a 的常规构建环境：`gcc`、`make`、`autoconf`、`automake`、`pkg-config`、`bison`、`libevent`、`ncurses`。

```bash
git clone https://github.com/xw-27/agent-tmux.git
cd agent-tmux
./scripts/build-tmux.sh
sudo install -Dm755 .build/tmux-3.8a/tmux /usr/local/bin/agent-tmux
```

不装到系统也可以直接用 `.build/tmux-3.8a/tmux`，此时它仍叫 `tmux`、使用默认配置。

手工应用补丁：

```bash
git clone --branch 3.8a --depth 1 https://github.com/tmux/tmux.git
cd tmux && git apply /path/to/agent-tmux/patches/tmux-3.8a-overview.patch
sh autogen.sh && ./configure && make -j4
```

## 使用

先启动并进入一个 `agent-tmux` 会话（它使用独立 Socket，不会连到系统 `tmux` 的 Server）：

```bash
agent-tmux        # 新建或恢复 agent-tmux 会话
```

`overview` 是给**已连接的客户端**开覆盖层，必须在有客户端 attach 的前提下执行；没有 Server 时会报 `error connecting to /tmp/tmux-1000/agent-tmux`，没有客户端时也会报找不到客户端，属于正常提示。

安装为 `agent-tmux` 后，写入 `~/.agent-tmux.conf`：

```tmux
bind-key   g   overview    # Prefix + g
bind-key -n M-g overview   # Alt + g
```

命令行直接打开（立即返回，不阻塞）：

```bash
agent-tmux overview
agent-tmux overview -c client-name
agent-tmux overview -t %3
```

如果二进制的名字是 `tmux`，配置文件为 `~/.tmux.conf`，命令也相应换成 `tmux`。

### 操作

| 按键 | 作用 |
| --- | --- |
| 方向键 / `Home` `End` / `Tab` `Shift-Tab` / 鼠标 | 移动选中框 |
| `PgUp` `PgDn` / `[` `]` | 翻页 |
| `1`–`9` | 跳到当前页第 N 个终端 |
| `Space` | 无损窥视选中终端；再按缩回网格 |
| `Enter` | 跳到选中终端（`Session → Window → Pane`） |
| 窥视中 `←` `→` / `h` `l` | 横向滚动 |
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

- 自适应分页电视墙，顶栏显示会话 / 窗口 / 终端 / 活跃统计与时钟；
- 卡片实时显示终端底部最新行，有输出的终端边框自动高亮；
- `Space` 无损窥视，不触发真实 `resize`；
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
TMUX_BIN=/usr/local/bin/agent-tmux tests/run_integration.sh
```

集成测试用真实 PTY 端到端覆盖 9 个场景：开关零侵入、CLI 非阻塞拉起、活跃检测与无损窥视、跨会话跳转 / 焦点记忆 / Zoom 穿透、终端销毁重排与提示、分页与数字键、鼠标、多客户端隔离、`@overview-*` 配置。缺少 `/dev/ptmx` 的容器会自动在私有 devpts 命名空间中运行。

## 许可证

本项目以 [MIT](LICENSE) 许可发布。补丁基于上游 [tmux 3.8a](https://github.com/tmux/tmux)（BSD-2-Clause / BSD-3-Clause / ISC），上游代码版权归其作者所有。
