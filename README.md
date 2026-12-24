# agent-tmux

## 项目信息

基于 **tmux 3.8a** 的原生源码补丁（[`patches/tmux-3.8a-overview.patch`](patches/tmux-3.8a-overview.patch)），面向"在 tmux 里同时跑多个 AI 编程助手"的场景：人用 `overview` 大屏看全局，脚本和 AI 用 `wait-pane` 精确等待终端事件。

- 其余全部是原生 tmux：构建产物就是 `tmux`，命令、默认 Socket、`~/.tmux.conf` 与原版完全兼容；
- 不安装任何默认快捷键，不改变原生行为；
- `tmux -V` 显示 `tmux 3.8a-overview`，用于区分自构建版本；
- 以 [MIT](LICENSE) 许可发布；补丁基于上游 [tmux 3.8a](https://github.com/tmux/tmux)（BSD-2-Clause / BSD-3-Clause / ISC），上游代码版权归其作者所有。

## 新增特性

### `overview`：全屏监控大屏

只读采样所有终端输出，以卡片墙实时展示每个 pane 的最新内容，不改 PTY 尺寸、不触发 `SIGWINCH`，关闭后不残留进程或 Server 状态。

```bash
tmux overview            # 任意裸终端直接进入大屏（无需已有会话）
```

```tmux
# ~/.tmux.conf：在 tmux 内用快捷键打开
bind-key   g   overview    # Prefix + g
bind-key -n M-g overview   # Alt + g
```

- 方向键 / `hjkl` 移动焦点，`Space` 无损窥视，`Enter` 跳转到该终端（冷启动时直接 attach），`n` 新建会话，`q` 退出；
- 活跃终端绿点高亮并带余晖衰减，刚结束输出的终端有琥珀色提醒；
- 自动分页、跨会话跳转与焦点记忆、多客户端互不干扰，终端销毁后自动重排。

完整按键、`@overview-*` 配置项与界面设计见 [`docs/overview-design.md`](docs/overview-design.md)。

### `wait-pane`：给脚本和 AI 用的阻塞等待

通过 tmux 驱动交互程序（shell、REPL、TUI、其他 CLI agent）时，`send-keys` 发完就返回，原本只能猜一个 `sleep` 时长再 `capture-pane`。`wait-pane` 会一直阻塞，直到下面任一条件满足：出现匹配的行（`-m`，包括刚滚出屏幕的行）、匹配的行消失（`-M`）、文字在指定时间内不再变化（`-s`）、进程退出（`-x`）或超时（`-T`）。返回时可以附带最后几行输出（`-l`，可深入滚动历史）。

```bash
# 发送和等待写在同一条命令序列里，在 server 内连续执行，不会漏掉发送后立刻出现的输出
tmux send-keys -t job 'make test' Enter \; \
    wait-pane -t job -c -s 2000 -l 40 -T 600000

# 程序的"忙碌"和"提问"标记只需记在 pane 上一次，之后每次等待自动生效
tmux set -p -t job @wait-busy   'regex for the busy line'
tmux set -p -t job @wait-prompt 'regex for questions'

# 同时等待多个 pane，谁先需要处理就返回谁
tmux wait-pane -t job-a,job-b -s 3000 -l 30 -T 900000   # 输出如 "stable %12"
```

- `@wait-busy`（或 `-b`）匹配的行还在屏幕上时，不判定为稳定；`-i` 忽略时钟这类一直在跳的行；
- `@wait-prompt`（或 `-p`）匹配的行出现时，任何等待都会立即以 `prompt` 结束，确认对话框不会被当成"已完成"而漏掉；
- `-c` 只在屏幕首次变化后才开始判断，避免已经显示在屏幕上的内容被立刻匹配；只应紧跟在同一次调用的 `send-keys` 之后使用，在已经空闲的 pane 上加 `-c` 会一直等到下次重绘或超时；
- 退出码：`0` 条件满足，`1` 参数错误或找不到 pane，`2` 超时，`3` 未指定 `-x` 时进程退出或 pane 被关闭，`4` 程序在提问；
- `-x` 能拿到进程的真实退出码（`#{wait_exit_status}`），即使 pane 在进程退出后自动关闭也一样。

完整说明、格式变量和示例：`tmux wait-pane -h`（不需要启动 tmux server）。

## 安装方法

### Arch Linux：AUR 包（推荐）

[`packaging/aur/`](packaging/aur) 提供 PKGBUILD，包名 `tmux-overview`，安装到 `/usr/bin/tmux`，并声明 `provides`/`conflicts=tmux`。需要 `base-devel` 和 `git`：

```bash
git clone https://github.com/xw-27/agent-tmux.git
cd agent-tmux
paru -Bi packaging/aur
# 或
(cd packaging/aur && makepkg -si)
```

- 已安装官方 `tmux` 时，pacman 会提示冲突并询问是否替换，确认即可；
- 升级：`git pull` 后重新执行上面的命令；
- 装好后，正在运行的 tmux Server 仍是旧二进制。执行 `tmux kill-server`（会关闭所有会话）后重新启动，才会用上新版本。

### 其他系统：源码构建

依赖 tmux 3.8a 的常规构建环境：`gcc`、`make`、`autoconf`、`automake`、`pkg-config`、`bison`、`libevent`、`ncurses`。

```bash
git clone https://github.com/xw-27/agent-tmux.git
cd agent-tmux
./scripts/build-tmux.sh
sudo install -Dm755 .build/tmux-3.8a/tmux /usr/local/bin/tmux
```

`/usr/local/bin` 在 PATH 中优先于 `/usr/bin`；不想装到系统，也可以直接用 `.build/tmux-3.8a/tmux`。运行集成测试：`pip install pyte && tests/run_integration.sh`。

### Agent Skill（可选）

[`skills/agent-tmux/`](skills/agent-tmux/SKILL.md) 是标准格式的 Agent Skill，教 AI 如何在 tmux 里驱动 CLI 程序并用 `wait-pane` 等待。需要先装好上面的 tmux。安装方式自选：

```bash
npx skills add xw-27/agent-tmux               # 用 skills CLI 安装，之后 npx skills update 更新
cp -r skills/agent-tmux <你的 skills 目录>/    # 或直接复制
```
