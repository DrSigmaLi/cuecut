# CueCut（协作剪辑台）

**在视频或音频成片上按时间点做标注。审片人在浏览器里标出具体时刻，agent（或人）在命令行里回复，页面实时更新。**

[English](README.md)

![CueCut：视频、波形、按语速着色的台词条、标注标记，以及右侧已回复的标注](docs/screenshot.jpg)

CueCut 来自一个小型科普视频频道：每一版剪辑由 AI coding agent 完成，由人来审。在聊天里写"大概 1:20 那里音乐太响"会丢掉准确的时刻，CueCut 把它留下来。审片人在准确的那一帧按 **N**，写下要改什么，标注就写进一个普通的 JSON 文件和一份只追加的事件日志。agent 读日志、改片、回复、把标注标为已处理；页面自己载入新的成片、回复和状态，不用刷新。

- **任何媒体文件**：指向一个放着 mp4、webm、mov、wav、mp3 等文件的文件夹，可选一个 `.srt` / `.vtt` / JSON 字幕文件。不渲染、不上传，一切留在本机。
- **或直接播放 Remotion composition**：给出 Remotion 组件和 props，页面用 `@remotion/player` 实时播放真正的模板，代码或 props 改了会自动重建或重载。
- **精确到时刻的标注**：可以是一个点，也可以是一段区间（在时间轴上按住 Shift 拖动），还可以附上当前字幕句的替换文字。状态：`open → doing → done → checked`（待处理 → 处理中 → 已处理 → 已确认）。
- **为 agent 设计**：`notes.json` 是状态，`events.log` 可以 tail，`cuecut notes` 命令可以列出、开始、回复、关闭标注，带文件锁，页面和 agent 可以同时写。
- **按"轮"交接，不用去对话里喊**：审片人标完按 **交回**，没有要改的了按 **通过这一版**；agent 一侧的 `cuecut notes <folder> wait` 在那一刻返回。页面和 hub 始终显示现在轮到谁。agent 交还之后，时间轴的**时间刻度行**上用粉色条标出它改过的地方：每条它已答复、还没被确认的标注（`done`，按「看过了」或「重新打开」后消失），以及这一轮它把所选素材放进片子的每个候选位置。
- **波形图带削波标记**；字幕句按语速着色（每秒词数或字数，与本片自己的中位数比较）；搜索台词和标注；循环一句或一段；0.5–2 倍速。
- **Hub**：一个常开的页面列出所有提交过的文件夹及其待处理、已处理数量，按需启动每个页面的服务。
- **手机和局域网**：`--lan` 通过一次性 token 链接给其他设备访问。窗口失去焦点时自动暂停。
- **零依赖**：Python 3.10+ 标准库加一个静态页面。ffmpeg（可选）用来画非 WAV 文件的波形；只有 Remotion 模式需要 Node 和 esbuild。

界面默认英文，右上角按钮可切换中文，选择会被记住。

## 快速开始

```bash
git clone https://github.com/DrSigmaLi/cuecut
cd cuecut
python examples/make_demo.py demo          # 生成测试视频、旁白和字幕
python -m cuecut serve demo --open    # http://127.0.0.1:8791/
```

按 **N**，输入，**Enter** 保存。然后像 agent 一样回复它：

```bash
python -m cuecut notes demo list
python -m cuecut notes demo start n0001
python -m cuecut notes demo reply n0001 "v02 里音乐降了 4 dB" --done
```

两秒内页面上就会出现回复。

## 审阅文件夹

任何文件夹都可以。没有配置时，播放最新的视频（没有视频就播放音频），同名字幕文件（`cut.srt`、`cut.vtt`、`cut.cues.json`）提供台词。用 `review.json` 可以写明：

```json
{
  "title": "第 12 期 粗剪",
  "media": "renders/cut_v03.mp4",
  "audio": "audio/narration.wav",
  "cues": "renders/cut_v03.srt",
  "cue_offset": 0.0,
  "lang": "zh",
  "state_dir": ".review"
}
```

`lang` 为 `zh` 时语速按每秒字数计，为 `en` 时按每秒词数计；不写则按文本猜测。所有路径必须在文件夹内。服务只写 `state_dir`，并且不对外提供 `state_dir` 和 `review.json`。审片文件夹放在一个更大的项目里时，在 `review.json` 里写 `"root": "../.."`（必须是本文件夹或它的上级）：路径改为相对 `root`，页面播放和提供的是项目里的文件，标注、轮次和配置仍留在审片文件夹里，所以一个项目可以同时有几个审片文件夹（每个语言版本一个）。磁盘上的文件改变（新成片、重新对齐的字幕、新旁白）时，打开的页面会重新载入并保持播放位置。

## 文字模式：还没有录音的稿子

`review.json` 里只写 `cues`、不写 `media`，审的就是一份还没有录音的稿子，例如 `{"title": "第 13 期 文稿 v02", "cues": "script_v02.md"}`。页面显示全文，每行一句并编号，Markdown 标题作为小节标题；一个无声的时钟按说话的速度往下走，所以空格可以跟读，点击某一行跳到那里，N 在当前行留下标注（需要改词时可以附上替换文字），轮次、hub 和 `cuecut notes` 与审片时一样。`cues` 可以是 `.txt` 或 `.md`（每行一句），也可以是不带 `start`、`end` 的 JSON；时间按每行长度估算（约每秒 4.5 字或 2.6 词），不参与语速着色。

## 画面板模式：还没有成片时审图

`review.json` 里写 `items`、不写 `media`，审的就是一组图，例如分镜的各帧：每项有 `id`、可选的 `label` 和 `sub`，以及一张或多张 `images`。页面把每项大图从上往下排，下面是它的标注和添加标注的输入框。标注写在某一项上（`cue` 是该项的 id，`cuecut notes ... list` 显示 `item f02`）。**没有未关闭标注的项即为通过**，「通过整板」通过全部，有未关闭的标注时不能通过。交回、`wait`、`reply`、`ready` 和 hub 与审片时一样，通过时记录每张图的 sha256。`python examples/make_board_demo.py board_demo` 可以生成一个试用。

**快捷标签。** 每项的「+ 备注」旁边有一排一点即用的标签：重做、不好、太简单、太乱、有错。点一个标签就在该项上写一条标注，`category` 是标签的 key，文字是标签名（备注框里已有文字时为「标签名：文字」），一下就把这张图标为重做并写明原因；标注还未被处理时再点一次亮着的标签即撤回。`cuecut notes ... list` 把标签显示为 `#simple`。在 `review.json` 里写 `"tags": [{"key": "redo", "label": "重做"}, ...]` 可替换这一组，写 `"tags": []` 则不显示。挑选模式不显示标签。

画面板再加上 `"pick": {"count": 3, "ranked": true}` 就是**挑选模式**：按名次选出三项（标题、封面、镜头）。这时一项可以没有图，带 `fields`（说明行）和 `group`（分组标题）；`"sizes": [240, 120]` 会把每项的第一张图再按这些宽度显示，检查缩小后是否还看得清。每项有「选」按钮，选中的进入页头下方的名次栏，可以用 ↑ ↓ 调顺序、✕ 撤掉。「确认这 3 个」需要正好选够三项，不受标注阻挡，并记录名次和每项上的标注；「按备注修改」把标注交回，至少要有一条。确认之后不能再改选择，先撤回确认。`python examples/make_board_demo.py pick_demo --pick` 可以生成一个试用。

## Remotion 模式

```json
{
  "remotion": {"entry": "src/Review.tsx", "props": "props.json"},
  "audio": "narration.wav",
  "cues": "narration.srt"
}
```

entry 模块导出组件和尺寸：

```tsx
export const component = MyVideo;
export const fps = 30, width = 1920, height = 1080;
export const durationInFrames = (props: Props) => 30 * props.seconds;   // 或一个数字
```

`react`、`react-dom`、`remotion`、`@remotion/player`、`esbuild` 需要装在 entry 能解析到的位置（在别处时设置 `remotion.node_modules`）。完整示例见 [`examples/remotion`](examples/remotion)。

## 标注与 agent 循环

| 命令 | 作用 |
|---|---|
| `cuecut notes <folder> list [--status open,doing] [--json]` | 按时间顺序列出标注 |
| `cuecut notes <folder> show <id>` | 以 JSON 显示一条 |
| `cuecut notes <folder> start <id>` | 状态改为 `doing` |
| `cuecut notes <folder> reply <id> "<text>" [--done]` | 写回复，可同时关闭 |
| `cuecut notes <folder> status <id> <status>` | 设置任意状态 |
| `cuecut notes <folder> add <seconds> "<text>"` | 从 agent 一侧添加标注 |
| `cuecut notes <folder> tail [-f]` | 打印事件日志，`-f` 持续跟随 |
| `cuecut notes <folder> wait [--timeout S]` | 一直等到审片人交回本轮或通过这一版，然后打印未关闭的标注 |
| `cuecut notes <folder> hold ["<message>"]` | 把这一版标为制作中，附一句还缺什么：审片人可以看、可以写标注，但交回和通过要等 `ready` |
| `cuecut notes <folder> ready ["<message>"]` | 把这一轮交还给审片人，附一句改了什么 |
| `cuecut notes <folder> round [--json]` | 现在轮到谁，这一版是否已通过 |

## 轮次：现在轮到谁

标注说的是要改什么，轮次说的是下一步该谁动。标注栏底部显示当前轮次和两个按钮。

1. 审片人标完，按 **交回**。`events.log` 多一行 `HANDBACK r1 open=3`。
2. agent 一直在 `cuecut notes <folder> wait` 里等着：命令返回并打印未关闭的标注，页面显示 agent 已接手。同一次交回只会交给 `wait` 一次；之后又加了标注，可以再次交回。
3. agent 改片、回复标注，然后运行 `cuecut notes <folder> ready "v04 已渲染"`。页面进入第 2 轮，轮到审片人，并显示这句话；hub 把这个文件夹列在 **待你处理** 下。
4. 没有未关闭的标注时，审片人按 **通过这一版**。通过时会记录页面所播放的每个文件的 sha256，所以它指的是确定的某一版：之后文件一变，这次通过就不再算数，重新轮到审片人。`wait` 返回 `APPROVED`，agent 到此为止。

给 coding agent 的典型指令：*"运行 `cuecut notes ./ep12 wait`。返回 HANDBACK 时，处理它列出的标注：逐条标为 doing，改片，重新渲染到同一个文件，回复改了什么并标为 done。然后运行 `cuecut notes ./ep12 ready "<改了什么>"`，再继续 wait。返回 APPROVED 就停。不要标 checked，也不要通过，那是审片人的。"*

交回和通过只在页面和 HTTP API 里有，命令行里没有。页面发这两个请求时带 `X-CueCut-Reviewer` 这个 header，没有它服务器会拒绝：这是防 agent 误发请求的绊线，不是锁。

## 候选：预览并挑选素材

有些决定不是标注：1:12 这里用四段素材里的哪一段。agent 提供候选，审片人挑。

agent 写一个候选文件（offer），在 review.json 里用 `"choices": "choices.json"` 指向它；每个位置（slot）有时间、说明和若干候选，每个候选有缩略图、预览、简短信息和来源链接，格式见英文 README 的 "Choices"。

页面在 **候选** 标签页和时间轴标注下方的一条轨道上显示这些位置，按状态着色：**待选**、**已选·待套用**（轮到 agent）、**已用上**（`settled` 写的是片子现在用的候选）、无候选。**预览** 在播放器上方从 `start` 播放候选；**选这个** 把选择记进 `.review/picks.json` 和事件流（`choice.picked`）。还没放进片子的选择和未关闭的标注一样计入 **交回**，`cuecut notes <folder> wait` 会列出 `PICK B03 -> <候选>`；agent 把文件放进片子后，在这个位置写上 `"settled"`。还有待选或待套用的位置时不能 **通过**。

在标签页或时间轴轨道上点一个位置，时间轴下方会打开 **挑选栏**：这个位置的候选大图并排显示，旁边是需要什么、片子现在用的是什么。鼠标悬停在视频卡片上会在卡片里静音播放；点图片在播放器里、从这个位置预览。**选这个** 或数字键 `1`-`9` 记下选择，挑选栏停在这个位置；`↑` `↓` 切换位置，`Esc` 关闭。标签页里的 **逐个挑选** 从第一个待选位置开始。

挑选栏跟着播放位置走：播放位置（拖动、点击或方向键，播放中除外）进入一个还没选、且候选不止一个的位置时，挑选栏自动打开；选过之后只在点击时打开。不管怎么打开的，播放位置离开这个位置时自动收起；在位置内按 `Esc` 关掉后，离开这个位置之前不会再自动打开。

`thumb` 和 `preview` 可以是 http(s) 链接、文件夹（或其 root）里的路径，或 **候选文件夹**（`choice_dirs`）里的绝对路径。候选文件夹写在 `~/.cuecut/config.json`，或写在 review.json 并运行 `cuecut trust <folder>`。CueCut 不下载、也不套用任何候选：选了之后怎么做是 agent 的事。

## 接入你自己的 agent

CueCut 只定义审片轮次，不内置任何 agent 客户端；接入点见 [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md)（英文，integration API 第 1 版）：

- **事件流**：每次改动是 `.review/events.jsonl` 里的一行 JSON，带每个文件夹递增的 `seq`；用 `cuecut notes <folder> tail --json --since <seq>` 从游标处读。
- **hooks**：事件发生时运行你的命令，事件从 stdin 传入。它只负责叫醒，记录以事件流为准。
- **gates**：`ready` 或通过之前运行的命令，不以 0 退出就拒绝这一步。
- **放在哪里**：`~/.cuecut/config.json` 对所有文件夹生效；文件夹自己的 `review.json` 也可以写，但要先运行 `cuecut trust <folder>` 才会执行。
- **Python**：`from cuecut import api`。
- **Hub**：`--meta` 和已安装包提供的列（`cuecut.hub_columns`）。

## Hub

```bash
cuecut hub                                  # http://127.0.0.1:8700/
cuecut submit ./ep12 --title "EP12 粗剪 v03" --ready
```

hub 列出每个提交的文件夹：可审或制作中、类型（视频、音频、文稿、Remotion）、标注数和现在轮到谁。**任务**页分成 **待办**（轮到审片人，且有东西可看）、**进行中**（已交回，在 agent 手里）和 **已完成**（磁盘上的这一版就是通过的那一版；之后文件一变就退出已完成）。**全部**页列出所有文件夹，可按类型筛选；搜索框对两页都有效。**打开**在 `--pool` 里找空闲端口启动 `cuecut serve` 并跳转过去；**停止**立即结束这个页面服务器，下次打开再启动。

## 快捷键

空格 播放/暂停 · N 标注 · ← → 1 秒（Shift 5 秒）· [ ] 上一句/下一句 · L 循环 · / 搜索 · Esc 关闭/清除选区 · 时间轴上拖动移动播放位置，Shift+拖动选区，滚轮缩放，Shift+滚轮平移，双击复位。

**标注栏**常驻在时间轴下方；没在写标注时它变暗，显示播放头的时间，点进输入框就在这个时间开始写标注（同按 N）。在时间轴上点击或拖动后，播放暂停，标注栏在这个时间打开，光标已在输入框里；直接打字就是写标注；标注栏还空着时，空格和 ← → 仍然控制播放和快进快退（标注时间跟着走），输入文字之后它们才用于编辑文字。输入后按 Enter（或点"确认标注"）就记成这个时间的标注，Shift+Enter 换行，Esc 取消。按回车之前再拖动，标注时间跟着移动，已输入的文字保留；直接继续播放会放弃空着的标注。Shift+拖动选出区间后，标注栏标注这个区间。不想拖动后自动弹出，点播放条上的"拖动后标注"关掉（会记住）。

## 许可

MIT
