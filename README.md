# TCC-G15 Custom — Thermal Control Center for Dell G15

基于开源项目 [AlexIII/tcc-g15](https://github.com/AlexIII/tcc-g15) 的定制版，专为 **Dell G15 5510（Intel Core i7-10870H + NVIDIA RTX 3060 Laptop）** 调校。

在原版基础上加入了**温度曲线风扇控制**、**Daily / Game 双档位**，并修复了原版的几处问题。目标只有一个：让这颗 10870H 在游戏里不再因为温度墙导致频率抖动和掉帧。

> 原版只有"固定风扇百分比"一种方式，手动调到一个值后不会随温度变化。要么低温时太吵，要么高温时压不住。曲线控制是本项目的核心改动。

## 与原版的差异

| 功能 | 原版 tcc-g15 | 本定制版 |
|---|---|---|
| 风扇控制 | 固定百分比，手动拖滑块 | **按温度自动调速的曲线** |
| 档位 | Balanced / G Mode / Custom 三选一 | **只有 Daily / Game 两个档位** |
| 模式持久化 | 重启后 Custom 丢失（启动时硬编码回 Balanced） | 已修复，重启保持上次档位 |
| 退出行为 | 退出时强制切回 Balanced | 保持当前状态 |
| GPU 温度 | 读 AWCC sensor 6（本机为 21°C 假值） | 改用 `nvidia-smi` 读真实核心温度 |
| Fail-safe 阈值 | CPU 95 / GPU 85（对 10870H 太晚） | **CPU 92 / GPU 85** |
| Fail-safe 行为 | 切到 G Mode | 双风扇直接 100%，不离开 Custom 模式 |
| 手动滑块 | 有 | 已移除（曲线接管后无意义） |
| 风扇 ID | 硬编码 | 启动时扫描 fan→sensor 映射 |

## 两条曲线

针对 10870H 的特性调校：这颗 CPU 在 G15 的散热下约 75°C 就开始降频，所以曲线在 60–70°C 就提前介入。

**Daily**（日常、办公）

| CPU 温度 | ≤50 | 58 | 65 | 72 | 80 | ≥90 |
|---|---|---|---|---|---|---|
| CPU 风扇 | 0% | 15% | 25% | 40% | 60% | 100% |

**Game**（游戏）

| CPU 温度 | ≤50 | 60 | 70 | 80 | ≥88 |
|---|---|---|---|---|---|
| CPU 风扇 | 30% | 45% | 55% | 75% | 100% |

Game 档低温即预转 30%，避免开局几秒钟 CPU 在冷态下直接撞温度墙。GPU 风扇按 GPU 核心温度独立调速。

## 安装

### 方式一：安装包（推荐）

前往 [Releases](https://github.com/s1oopX/tcc-g15-custom/releases/latest) 下载 `tcc-g15-custom-setup-2.0.1.exe`，双击运行。

直链：<https://github.com/s1oopX/tcc-g15-custom/releases/download/v2.0.1/tcc-g15-custom-setup-2.0.1.exe>

- 安装向导支持简体中文
- 可选创建桌面快捷方式
- 可选"开机自动启动"（注册登录时以最高权限最小化启动的计划任务）
- 安装程序自动为 exe 设置"以管理员身份运行"标志
- 卸载时会同时移除自启任务

### 方式二：从源码运行

### 依赖

- Windows 10/11
- Dell G15 5510（其他 G15 / Alienware 机型理论上可用，需自行确认 AWCC WMI 接口存在）
- Python 3.10+，以下包：
  ```
  PySide6
  wmi
  pywin32
  windows-toasts
  ```
  ```
  pip install PySide6 wmi pywin32 windows-toasts
  ```
- NVIDIA 驱动（提供 `nvidia-smi`，用于读 GPU 真实温度）

### 运行

**必须以管理员身份运行**，否则 AWCC WMI 接口拒绝访问。

```
pythonw.exe tcc-g15.py
```

`--minimized` 参数启动后直接最小化到托盘。

### 开机自启

以管理员身份执行一次：

```
schtasks /Create /TN TCC_Custom /SC ONLOGON /RL HIGHEST /F /TR "\"C:\Path\To\pythonw.exe\" \"D:\Path\To\tcc-g15.py\" --minimized"
```

### 卸载原版

如果之前装过原版 Thermal Control Center，请先卸载，两个程序会同时写风扇互相覆盖。

## 使用

| 操作 | 方式 |
|---|---|
| 切换 Daily / Game | 托盘右键 → Profile；或窗口点单选；或按 **G 键** |
| 查看状态 | 双击托盘图标；鼠标悬停托盘图标显示温度、转速、档位 |
| 退出 | 托盘右键 → Exit（关闭窗口 = 最小化到托盘） |

### Fail-safe

默认开启。CPU 或 GPU 任一温度持续 8 秒超过阈值（默认 CPU 92°C / GPU 85°C），双风扇强制 100%；温度回落 60 秒后自动恢复曲线。托盘指示灯红色表示正在介入。

## 技术说明

AWCC 的 WMI 接口（`root\WMI` → `AWCCWmiMethodFunction`）协议：

```
Thermal_Information(arg2)  -> argr
    温度:  (sensorId << 8) | 4
    转速:  (fanId << 8) | 5
Thermal_Control(arg2)      -> argr
    模式:  (mode << 8) | 1          Custom=0, Balanced=151, G_Mode=171
    风扇:  (percent << 16) | (fanId << 8) | 2
```

本机扫描结果：CPU 风扇 ID 50 / 传感器 1，GPU 风扇 ID 51 / 传感器 6。

风扇控制器对温度做了非对称平滑（升温快、降温慢）并带 7% 回差，避免 EC 温度读数抖动导致风扇忽快忽慢。

## 实测数据

英雄联盟，Game 档，13 分钟（539 个样本）：

- CPU 频率稳定 **3800 MHz**（限频后），全程无降频波动
- CPU 温度 86–93°C，风扇 4758–5029 RPM（散热已到上限）
- GPU 64–80°C，28–30W

配合 Windows 电源策略将 CPU 封顶 3600–3800 MHz 使用效果更佳。

## 已知限制

- 需要管理员权限
- 本机 AWCC 不暴露 dGPU 核心温度，GPU 温度依赖 `nvidia-smi`
- 温度曲线针对 10870H 调校，其他 CPU 可能需要调整 `CURVES`

## 从源码构建安装包

```
make-release.bat
```

需要 [PyInstaller](https://pyinstaller.org/) 和 [Inno Setup 6](https://jrsoftware.org/isinfo.php)（含 `ChineseSimplified.isl` 语言包）。产物在 `dist-installer\`。

## 目录结构

```
tcc-g15.py                 入口
tcc_g15_task.xml           自启任务模板
installer-inno-config.iss  Inno Setup 脚本
make-release.bat           一键构建
register-autostart.ps1     安装时注册开机自启任务（计划任务）
Backend/                   AWCC WMI 封装、风扇曲线控制器
GUI/                       PySide6 界面
icons/                     图标
logs/                      本机游戏采样数据与采样脚本
dist/                      PyInstaller 输出
dist-installer/            安装包输出（发布时上传到 GitHub Releases）
```

## 致谢与许可

- 原项目：[AlexIII/tcc-g15](https://github.com/AlexIII/tcc-g15) — GPLv3
- 本项目同样采用 **GPL-3.0** 许可证，见 [LICENSE](LICENSE)
