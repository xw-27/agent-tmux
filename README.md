# agent-tmux · 带实时监控大屏的终端复用器

`agent-tmux` 是基于 **tmux 3.8a** 的原生源码补丁（`patches/tmux-3.8a-overview.patch`）：只新增一个 `overview` 视图命令及它自带的全屏覆盖层界面，其余全部是原生 tmux。

- 不新建 Session、不接管窗口结构、不修改任何原生子命令的参数与返回值；
- 不占默认快捷键，由用户自行绑定；
- 只读采样终端屏幕内容，**不改动后台 PTY 行列尺寸、不触发 `SIGWINCH`**；
- 覆盖层关闭后不残留任何进程、定时器或 Server 状态。

大屏被设计为**客户端视图栈上的临时覆盖层（Overlay Mode）**：任意位置一键唤起，`Enter` 直接瞬移到目标终端，处理完再按同一快捷键回到大屏，高亮选框仍停在刚离开的终端并自动翻到所在分页。

## 功能

- **自适应分页电视墙**：顶栏显示会话 / 窗口 / 终端 / 活跃统计与页码、时钟；中部是带最小可读尺寸保护的彩色实时缩略宫格，输出聚焦每个终端底部最新行，有输出的终端边框自动高亮。
- **无损窥视（Peek）**：`Space` 放大查看单个终端，不触发真实 `resize`；再按 `Space` 或 `Esc` 缩回网格。窥视中可横向滚动查看长行。
- **跨会话瞬移与记忆返回**：`Enter` / 数字键 `1-9` / 鼠标双击跳到目标 `Session → Window → Pane`（多窗格分屏直接激活该 Pane）；再次打开大屏时自动定位回该终端。
- **Zoom 穿透**：对执行过 `resize-pane -Z` 的窗口，大屏仍枚举所有真实存活的后台 Pane；`Enter` 遵循原生行为自动解开 Zoom 再切入。
- **多客户端并发**：多个客户端各自独立开关，互不干扰；一个客户端常驻大屏时另一个客户端照常输入。
- **动态容错**：终端被销毁后网格自动收缩重排；选中终端消失时焦点顺移到相邻存活终端；窥视中的终端关闭则自动退回网格并给出底栏提示。
- **完整键鼠支持**：方向键 / `Home` `End` / `Tab` / 翻页 / 数字键直达 / 鼠标单击、双击、滚轮。

## 与 tmux 共存

AUR 包 **`agent-tmux`** 与官方 `tmux` 包完全独立，可以同时安装，不声明 `provides`/`conflicts`，也不会安装 `/usr/bin/tmux`：

| 项目 | 官方 `tmux` | `agent-tmux` |
| --- | --- | --- |
| 可执行文件 | `/usr/bin/tmux` | `/usr/bin/agent-tmux` |
| 默认 Socket | `/tmp/tmux-$UID/default` | `/tmp/tmux-$UID/agent-tmux` |
| 额外配置文件 | — | `~/.agent-tmux.conf`、`$XDG_CONFIG_HOME/agent-tmux/agent-tmux.conf` |

补丁通过可执行文件名识别 `agent-tmux`：

- 以 `agent-tmux` 为名运行时，默认使用独立 Socket，不会误连到官方 tmux 的默认 Server（即使 `$TMUX` 指向官方 tmux 的 `default` socket 也会忽略，确保 `overview` 命令可用）；同时额外加载 `~/.agent-tmux.conf` 与 `$XDG_CONFIG_HOME/agent-tmux/agent-tmux.conf`，方便把 `bind-key g overview` 等配置与官方 tmux 的 `~/.tmux.conf` 分开。
- 以 `tmux` 为名运行（例如直接把补丁合入 fork 替换系统 tmux）时，行为与原生 tmux 完全一致：默认 Socket 仍是 `default`，只读标准配置文件。

## 安装

### AUR（Arch Linux，推荐）

```bash
paru -S agent-tmux
# 或
yay -S agent-tmux
```

AUR 包文件位于 [`packaging/aur/`](packaging/aur/)（`PKGBUILD`、`.SRCINFO`、补丁文件）。本地构建安装：

```bash
cd packaging/aur
makepkg -si
```

AUR 包会从上游 tmux 3.8a 源码打补丁构建，启用 `sixel`、`systemd`、`utempter` 支持；安装后命令为 `agent-tmux`。需要自行提交到 AUR 时，将 `packaging/aur/` 下三个文件推送到 AUR 的 `agent-tmux` 仓库即可。

### 源码构建（任意 Linux）

依赖 tmux 3.8a 的常规构建环境（`autoconf` / `automake` / `pkg-config` / `bison` / `libevent` / `ncurses` / `gcc` 等）。

```bash
scripts/build-tmux.sh              # 克隆 tmux 3.8a → 打补丁 → 编译到 .build/tmux-3.8a/tmux
scripts/build-tmux.sh /path/src 4  # 指定源码目录与并行度
```

手工应用补丁：

```bash
git clone --branch 3.8a --depth 1 https://github.com/tmux/tmux.git
cd tmux && git apply /path/to/agent-tmux/patches/tmux-3.8a-overview.patch
sh autogen.sh && ./configure && make -j4
```

产出的二进制默认名为 `tmux`（行为同原生 tmux）。如果希望以 `agent-tmux` 名称安装并启用独立 Socket / 配置文件，执行：

```bash
make DESTDIR=/tmp/stage install
mv /tmp/stage/usr/local/bin/tmux /tmp/stage/usr/local/bin/agent-tmux
```

## 使用

### 绑定快捷键

补丁不占用任何默认快捷键，请在你的 `agent-tmux` 配置中绑定：

```tmux
# 使用 AUR 包时写入 ~/.agent-tmux.conf（或 $XDG_CONFIG_HOME/agent-tmux/agent-tmux.conf）
# 直接替换 tmux 时写入 ~/.tmux.conf
bind-key   g   overview    # Prefix + g
bind-key -n M-g overview   # Alt + g
```

也可以在命令行直接拉起（立即返回，不阻塞调用方）：

```bash
agent-tmux overview                  # 打开当前客户端的大屏
agent-tmux overview -c client-name   # 指定客户端
agent-tmux overview -t %3            # 指定来源 pane 锚点
```

> 如果你以 `tmux` 名称安装，请把上面的 `agent-tmux` 换成 `tmux`。

### 配置项（全局用户选项）

| 选项 | 默认值 | 说明 |
| --- | --- | --- |
| `@overview-key` | `g` | 大屏内“再按同一快捷键退出”的按键（配合会话 `prefix`） |
| `@overview-alt-key` | `M-g` | 大屏内 Alt 组合退出键；`off` / `none` / `disabled` 关闭 |
| `@overview-refresh-ms` | `200` | 采样刷新间隔（毫秒，下限 50） |
| `@overview-active-ms` | `1500` | 输出变化后活跃高亮保持时间（毫秒） |
| `@overview-min-card-width` | `26` | 卡片最小宽度，放不下时自动分页 |
| `@overview-min-card-height` | `7` | 卡片最小高度 |
| `@overview-show-clock` | `on` | 顶栏时钟（窄终端自动隐藏），`off` 关闭 |

```tmux
set -g @overview-key x
set -g @overview-alt-key off
set -g @overview-refresh-ms 250
```

### 大屏操作

| 按键 | 网格模式 | 窥视（Peek）模式 |
| --- | --- | --- |
| `↑ ↓ ← →` / `Home` `End` / `Tab` `Shift-Tab` | 移动选中框 | — |
| `PgUp` / `PgDn` / `[` `]` | 翻页 | `[` `]` / `h` `l` / `p` `n` / `← →` 横向滚动 8 列 |
| `1`–`9` | 直接跳入当前页第 N 个终端 | — |
| `Space` | 无损窥视选中终端 | 缩回网格 |
| `Enter` | 跳入选中终端 | 跳入被窥视终端 |
| 鼠标左键 / 双击 / 滚轮 | 选中 / 跳入 / 移动选框 | — |
| `q` / `Esc` / `Prefix + @overview-key` / `M-g` / `Ctrl-C` | 关闭覆盖层 | `Esc` / `Space` 返回网格，`q` 关闭 |
| `Prefix` 后 1.5s 内再按 `@overview-key` | 关闭覆盖层 | 关闭覆盖层 |

## 实现概览

| 文件 | 职责 |
| --- | --- |
| `cmd-overview.c` | 注册 `overview` 命令，读取 `@overview-*` 选项并调用 `popup_display()` 启动覆盖层 |
| `overview-tui.c` | 覆盖层主程序：只读采样、布局与分页、状态机、键鼠处理、绘制、跳转 |
| `overview-ansi.c` | `capture-pane -e` 的 ANSI/SGR 解析、宽字符与画布、差分终端渲染器 |
| `overview-keys.c` | 增量键序列解码（UTF-8、CSI/SS3、SGR 鼠标、Alt、ESC 超时） |
| `overview.h` | 上述模块的内部接口 |
| `cmd.c` / `tmux.c` / `tmux.h` / `Makefile.am` | 命令表注册、`--overview-tui` 内部分派、`agent-tmux` 名称识别、构建接入 |

覆盖层通过执行**自身的只读 tmux 子命令**（`capture-pane`、`list-panes`、`list-clients` 等）采样，完全复用原生语义（Zoom 隐藏 Pane、多客户端隔离等），不直接改写 Server 内部状态。所有界面状态仅存在于覆盖层进程内存中，退出即销毁。

## 测试

端到端集成测试用真实 PTY 驱动打过补丁的二进制，并用 [`pyte`](https://pypi.org/project/pyte/) 模拟终端输出：

```bash
pip install pyte
scripts/build-tmux.sh
tests/run_integration.sh
# 或指定已有构建 / 已安装的 agent-tmux：
TMUX_BIN=/path/to/tmux tests/run_integration.sh
TMUX_BIN=/usr/bin/agent-tmux tests/run_integration.sh
```

覆盖 9 个场景：开关与零侵入（不改变 pane 尺寸、无 `SIGWINCH`）、`overview` CLI 非阻塞拉起、实时活跃检测与 `Space` 无损窥视、`Enter` 跨会话跳转/焦点记忆/Zoom 隐藏 Pane、终端销毁后的重排与提示、分页与数字键直达、鼠标单击/双击、双客户端并发隔离、`@overview-*` 自定义配置。

在缺少 `/dev/ptmx` 的容器环境中，`tests/run_integration.sh` 会自动在私有 devpts 命名空间中运行。

## 许可证

本项目自身代码以 [MIT](LICENSE) 许可发布。补丁基于上游 [tmux 3.8a](https://github.com/tmux/tmux)（BSD-2-Clause / BSD-3-Clause / ISC），上游代码版权归其作者所有。
