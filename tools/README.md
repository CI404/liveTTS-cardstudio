# CardStudio EXE 打包维护说明

> **注意：onefile 只作为构建产物保留，不再对外分发。**
> 实测它在**中文路径**下会启动失败（无窗口、不写日志），而 onedir 正常；
> 且它是双进程、冷启动慢约 3 倍、易被杀软误报。
> 分发给用户时**只给 onedir**。详见 [`../DEVELOPING.md`](../DEVELOPING.md)。

> 面向维护者。用户怎么用不在这里（那是 T5 手册的活）。
> 所有文件都是 **UTF-8 无 BOM**；`.ps1` 例外，见文末「编码约定」。

## 一条命令构建

```powershell
.\tools\build_exe.ps1
```

或者（不受执行策略影响，推荐写进快捷方式/CI）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File E:\liveTTS\cardstudio\tools\build_exe.ps1
```

它按顺序做五件事，任何一步失败都会立刻以非 0 退出：

1. 环境检查（用 **全路径 venv python**，PATH 上的 `python` 是 Microsoft Store 存根，会失败）
2. 重新生成 `tools\CardStudio.ico`（`make_ico.py`，纯标准库，不用 PIL）
3. **回归测试** `python -m unittest discover -s tests`（当前 222 个用例，先确认引擎没坏再打包）
4. `PyInstaller --onefile` 与 `--onedir` 各打一次
5. 清理中间产物 + 写 `build\BUILD-INFO.txt` + 打印路径 / 大小 / sha256 前 16 位 / 耗时

常用开关：

| 开关 | 作用 |
| --- | --- |
| `-SkipTests` | 跳过回归测试。**只用于调试**，正式出包不要带 |
| `-Only onefile` / `-Only onedir` | 只打一种模式 |

### 产物

```
build\
├── onefile\CardStudio.exe              单文件版（11.20 MB）
├── onedir\CardStudio\CardStudio.exe    目录版（整个目录 26.70 MB）
└── BUILD-INFO.txt                      版本 / 构建时间 / sha256 / Python & PyInstaller 版本
```

`build\` 里**只留最终产物和 BUILD-INFO.txt**：PyInstaller 的中间产物统一放在 `build\_pyi\`，构建结束就删掉；`*.spec` 也不会留在项目根。

### 本机实测基线（2026-12-11，Win11 26300 / Python 3.12.10 / PyInstaller 6.22.3）

| 模式 | 体积 | 冷启动（启动→窗口出现，3 次中位数） | 全量构建耗时 |
| --- | --- | --- | --- |
| onefile | 11.20 MB | **1093 ms**（1139 / 1093 / 1093） | 约 5.8 s |
| onedir | 26.70 MB（含 tcl/tk 数据） | **436 ms**（440 / 436 / 407） | 约 4.8 s |

最近一次产物（`build\BUILD-INFO.txt` 里有完整 sha256）：

| 产物 | sha256 前 16 位 |
| --- | --- |
| `build\onefile\CardStudio.exe` | `0ede20aab8fd2d9a` |
| `build\onedir\CardStudio\CardStudio.exe` | `c3daacea6a7abd85` |

## onefile 和 onedir 的区别

| | onefile | onedir |
| --- | --- | --- |
| 分发形态 | 一个 `CardStudio.exe`，拷走就能跑 | 必须整个 `CardStudio\` 目录一起拷 |
| 体积 | 11.2 MB（内部 zlib 压缩） | 26.7 MB（未压缩，几千个文件） |
| **进程模型** | **双进程**：bootloader 父进程解包 + 真正的 app 子进程（窗口属于子进程） | **单进程** |
| 启动 | 每次启动先把 11 MB 解到 %TEMP%\_MEIxxxxxx，多约 0.66 s | 直接从磁盘映射，最快 |
| 运行痕迹 | 每次运行在 `%TEMP%` 建 `_MEIxxxx` 目录，正常退出会删；异常退出会残留 | 无 |
| 杀软 | 自解压行为更容易触发启发式误报 | 文件多但行为平淡，误报概率低 |
| 更新 | 换一个 exe | 覆盖整个目录 |

**给最终用户：推荐 onedir 作为首选交付，onefile 作为备选。** 这个结论是实测撑起来的，不是拍脑袋：

| 决策依据 | onefile | onedir | 谁赢 |
| --- | --- | --- | --- |
| 冷启动中位数（3 次，干净状态） | 1093 ms | **436 ms** | onedir，快 657 ms（2.5×） |
| 进程模型 | 双进程（父+子），杀进程必须树杀，否则留孤儿窗口 | 单进程，`CloseMainWindow` 就干净退出 | onedir |
| 体积 | **11.2 MB** | 26.7 MB | onefile |
| 分发形态 | **一个文件** | 一个目录（上千个文件） | onefile |
| 杀软 | 自解压 → 误报概率更高 | 低 | onedir |
| 更新 | **换一个 exe** | 覆盖目录 | onefile |

理由：用户感知最直接的是「双击到能用」这段时间，onedir 是它的 2.5 分之一；而且单进程意味着**不会因为结束方式不对而留下看不见的窗口**——这一点在实战里比省 15 MB 重要得多（见「坑 10」）。
**什么时候仍然发 onefile：** 只允许拷一个文件的场合（U 盘、聊天软件传文件、需要用户自己放到桌面）；此时务必确认对方的杀软不拦，并把 `BUILD-INFO.txt` 里的 sha256 一起给出。

## 改代码之后怎么重打

| 改了什么 | 要做什么 |
| --- | --- |
| `core/`、`gui/` 里的逻辑 | 直接重跑 `build_exe.ps1`（回归测试会先跑一遍） |
| 新增了 `core/xxx.py` 或 `gui/xxx.py` 模块 | 把 `core.xxx` / `gui.xxx` 加进 `build_exe.ps1` 的 `$Hidden` 列表（见「坑 5」） |
| 图标 | 直接替换 `tools\icon-src.png`（1024×1024 正方形 PNG），重跑即自动重建 ico |
| 版本号 | `tools\version_info.txt` 里 `filevers=`、`prodvers=`、`FileVersion`、`ProductVersion` **四处一起改** |
| Python 环境搬家 | 改 `tools\messages.txt` 里 `cfg.python=` 一行；项目根同理是 `cfg.root=` |
| 界面文案 | 那是 `gui/` 的活（本文件不改界面文案） |

## 冒烟怎么跑

```powershell
.\tools\smoke_exe.ps1
```

它做的是「**干净环境实测**」：把产物复制到临时目录（脱离源码树）→ 把 PATH 砍成
`C:\Windows\System32;C:\Windows` 并清掉 `PYTHON*`/`VIRTUAL_ENV` → 启动 → 断言退出码 0、
30 秒内退出、`_smoke` 目录有截图、日志里有 `SMOKE OK` 和预期后端。

每种模式跑 4 个场景（`--screenshot` 指到每个 run 自己的子目录，互不覆盖）：

| 场景 | 目的 |
| --- | --- |
| `--smoke --real` | 真 `core.api` 引擎，建真窗口 |
| `--smoke --real --smoke-pack` | 真引擎走完整打包 + 产物复校 |
| `--smoke --smoke-pack` | MOCK 后端，证明 `gui.mock_core` 也冻结进去了 |
| 脱离控制台启动（ShellExecute） | 等价双击：**不继承任何标准句柄**，`sys.stdout/stderr` 真的是 `None` |

额外开关：

```powershell
.\tools\smoke_exe.ps1 -Mode onefile -Timing -WindowShot -KeepTemp
```

- `-Timing`：冷启动对比，每个模式起 3 次取中位数。**每次采样前都会先树杀清场**，保证每次都从
  干净状态开始（否则残留的旧窗口/旧进程会污染磁盘和句柄竞争）
- `-WindowShot`：不带参数正常启动，等窗口出现后用 `PrintWindow` 截屏，并检查不是空白图
- `-KeepTemp`：保留临时目录（截图、日志都在里面）。**默认跑完就删**

### 进程与临时目录卫生（硬约束，不是尽力而为）

| 事项 | 做法 |
| --- | --- |
| 结束进程 | 全部走 `Stop-CardStudio`：`taskkill /PID <pid> /T /F` 树杀 + 按镜像名 `CardStudio` 兜底扫描。**禁止只 `Kill()`**，见「坑 10」 |
| 每次启动后 | 立刻树杀一次（正常退出的情况是空操作，异常/超时的才是真救火） |
| 临时目录 | 统一登记到 `$TempDirs`，在 **`finally`** 里删——成功、失败、异常都一样；另有前缀匹配兜底，清掉历史残留 |
| 零残留断言 | 脚本末尾**硬断言** `Get-Process -Name CardStudio` 为 0，非 0 就列 pid + 窗口标题并判 FAIL。通过时打印一行 `[零残留：没有遗留的 CardStudio 进程]` |
| 副作用提示 | 因为按镜像名扫描，跑这个脚本会**顺手关掉你自己开的 CardStudio**，这是预期行为 |

## 常见坑（都是本机实测踩过的）

1. **PyInstaller 缓存**：改了 `entry.py` 却打出旧行为？脚本已带 `--clean`，它每次会清掉
   `%LOCALAPPDATA%\pyinstaller` 缓存。手动跑时一定别省这个参数。
2. **杀软误报**：onefile 的「自解压 + 释放 exe/DLL 到临时目录」和某些启发式规则高度重合，
   可能被 Defender/360 拦。对策：优先发 onedir；必须 onefile 时给出文件哈希
   （`build\BUILD-INFO.txt` 里有完整 sha256）让用户加白；有条件就做代码签名。
3. **图标不生效**：① 资源管理器有图标缓存，改完图标先按 F5 或换目录看；
   ② `tools\CardStudio.ico` 必须是真 ICO（本仓库由 `make_ico.py` 生成，7 个尺寸内嵌 PNG），
   改 `icon-src.png` 后要重新跑构建，别手工改名；
   ③ 任务栏小图标取 16/24/32 那几个小尺寸，源图太细会糊。
4. **`--paths` 忘了 → `ModuleNotFoundError: core`**：入口 `tools\entry.py` 会把项目根塞进
   `sys.path`，但**打包时**仍必须 `--paths E:\liveTTS\cardstudio`，否则 PyInstaller 静态分析
   根本找不到 `core`/`gui`，冻结后一启动就崩。脚本里已经写了绝对路径。
5. **动态导入被漏掉**：`gui/app.py` 用 `try/except` 切后端（`core.api` ↔ `gui.mock_core`），
   这种导入静态分析可能漏。所以 `--hidden-import` 把 `core.*` / `gui.*` 全列了一遍。
   症状：界面起来但右下角显示 MOCK、或 `ImportError`。新增模块记得加进列表。
6. **`--specpath` + 相对路径（本机实测踩到）**：PyInstaller 6 会把 `--icon` / `--version-file`
   的**相对**路径按 spec 目录解析，`tools\version_info.txt` 变成
   `build\_pyi\<mode>\tools\version_info.txt` → `FileNotFoundError`。所以脚本里这两个参数
   用的是绝对路径。要么全用绝对路径，要么别用 `--specpath`。
7. **`--windowed` 没有控制台 → `sys.stdout is None`**：`gui/app.py` 里大量 `print()`，在
   冻结的 windowed 程序里直接 `AttributeError`，冒烟会卡住不退出。实测用 ShellExecute
   启动（等价双击）时 `stdout`、`stderr` **两个都是 None**。`tools\entry.py` 在这一层把
   输出旁路到 UTF-8 日志文件（`%LOCALAPPDATA%\CardStudio\CardStudio.log`，可用环境变量
   `CARDSTUDIO_LOG` 覆盖），`gui/` 一行没改。
8. **中文乱码**：windowed 程序从父进程继承来的句柄是按 ANSI(936) 编码的，`entry.py` 会先把
   流 `reconfigure` 成 UTF-8 再包 tee，否则日志和界面输出都是乱码；同理 logger 包装类要
   转发 `reconfigure`，不然 `gui/app.py` 里那句 `reconfigure(encoding="utf-8")` 会静默失效。
9. **`Start-Process -PassThru` 的 `ExitCode` 是 `$null`**：Windows PowerShell 5.1 里必须
   加 `-Wait` 才会填这个属性，但 `-Wait` **没有超时**，遇到挂死就永远等。两个脚本都改用
   `ProcessStartInfo` + `WaitForExit(毫秒)` + `ExitCode`，既有超时又有可信退出码。
10. **onefile 是双进程：`Process.Kill()` 会留下孤儿窗口（本机实际翻过车）**。
    PyInstaller `--onefile` 的 bootloader 父进程只负责解包，**真正的 app（含窗口）是它 spawn
    的子进程**。`.$proc.Kill()` 只杀父进程 → 子进程活着、窗口留在屏幕上、没有父进程收尸。
    本机实测三步（可直接复现）：

    | 步骤 | 操作 | 结果 |
    | --- | --- | --- |
    | 1 | 启动 onefile，等 3 s，`Get-Process -Name CardStudio` | **2 个**：pid A（无窗口）+ pid B（有窗口，`MainWindowTitle` = CardStudio — 角色卡打包工具） |
    | 2 | 只对父进程 A 调 `Kill()` | **1 个**：B 变成孤儿，窗口仍在 |
    | 3 | `taskkill /PID B /T /F` | **0 个** |

    所以：**任何一次启动之后都要树杀 + 按进程名兜底扫描**，而且脚本末尾要有
    「零残留」硬断言（`smoke_exe.ps1` 里 `Stop-CardStudio` + 文件末尾的断言就是干这个的）。
    顺带：这也是为什么「等窗口出现」必须按进程名找 `MainWindowHandle`，不能拿
    `Process.Start` 返回的那个对象去问——父进程等 30 s 也等不到窗口。
11. **`$PID` 是只读自动变量**：写 `function Stop-CardStudio([int]$Pid)` 会直接报错/拿不到值，
    参数名请用 `$ProcessId`（本项目第一次改成树杀时就撞上了）。
12. **日志文件读不出来**：程序运行中一直占着日志（追加写），`[IO.File]::ReadAllText` 会
    `sharing violation`。轮询时要用 `FileShare.ReadWrite`。
13. **PowerShell 5.1 写文件默认带 BOM**：`Out-File -Encoding utf8` 在 5.1 下会写 BOM，
    中文内容还会按 ANSI 转。脚本统一用
    `[IO.File]::WriteAllText(path, text, New-Object System.Text.UTF8Encoding($false))`。
14. **`$args` 是 PowerShell 自动变量**：`$args = @(...)` 这种赋值会踩坑（本机第一次就中招），
    参数数组请用 `$pyiArgs` 之类自己的名字。
15. **`samples\` 要一起打包**：`gui/app.py` 用 `_ROOT/samples` 找夹具（`minimal-src`、
    `minimal.lcard`、旧卡）。不 `--add-data samples;samples` 的话冻结后 `samples` 不存在，
    冒烟会退化到临时造的假素材，「旧卡体检」「素材清单」这些路径就没被覆盖。只有 40 KB，
    值得带上。

## 编码约定

- `.py` / `.md` / `.txt` / `.ico` 源与产物：**UTF-8 无 BOM**（`CardStudio.ico` 二进制除外）。
- **`.ps1` 必须纯 ASCII**。Windows PowerShell 5.1 解析「无 BOM 的 UTF-8 脚本」时按 ANSI
  代码页(936)解码，脚本里写中文会直接语法错误（已实测：整个字符串终止符被判错）；加 BOM
  又能跑，但违反本项目「UTF-8 无 BOM」的硬约束。所以中文全部放在 `tools\messages.txt`，
  脚本里用 `[IO.File]::ReadAllLines($path, [Text.Encoding]::UTF8)` 显式解码后按键取值。
  改文案只改 `messages.txt`，别往 `.ps1` 里加中文。
- 改完可以自查（两个都必须输出 0）：

```powershell
# 非 ASCII 字节数
$b=[IO.File]::ReadAllBytes('E:\liveTTS\cardstudio\tools\build_exe.ps1')
($b | Where-Object { $_ -gt 127 }).Count

# 语法解析错误数
$e=$null;$t=$null
[System.Management.Automation.Language.Parser]::ParseFile('E:\liveTTS\cardstudio\tools\build_exe.ps1',[ref]$t,[ref]$e)
$e.Count
```
