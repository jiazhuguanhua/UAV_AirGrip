# Flutter 上位机（重构版）

该目录是对原 Python Tkinter 上位机的 Flutter 桌面重构版本，功能保持一致：

- CRC16/MODBUS 组帧发送
- 上行帧校验与解析
- 常用命令按钮（PING / GET_STATUS / GET_CONFIG / HELP / PUMP_ON / PUMP_OFF）
- 上电模式设置与保存状态
- 自定义命令与负载发送
- 设备状态灯（LED1 吸取 / LED2 释放 / LED3 吸附 / Link 连接）
- 显示吸取未吸附、吸取已吸附、释放三种状态，以及 GP4 和 GP25 状态
- 实时电压曲线（阈值来自固件，默认 2.0V 与 1.8V）
- 连接后自动查询状态并每 250 ms 续期连接灯，异常退出后约 1 秒灭
- 彩色通信日志
- Cupertino 风格界面
- 中英文界面切换（中文 / EN）
- 丰富波特率选项（1200 ~ 2000000）
- 自动识别按钮：15 秒内检测新串口并自动连接，超时自动恢复正常模式

## 1. 准备 Flutter 环境

安装 Flutter 3.22+（建议稳定版），并确认：

flutter --version
flutter doctor

## 2. 生成平台壳（首次）

本仓库只维护核心业务代码（lib/main.dart 与 pubspec）。
首次使用时在本目录执行：

flutter create . --platforms=windows

> 如果你还需要 Linux/macOS，可追加平台。

## 3. 拉取依赖并运行

flutter pub get
flutter run -d windows

## 4. 打包可执行文件

flutter build windows

产物目录：

build/windows/x64/runner/Release/

## 5. 使用说明

1. 连接 RP2040 设备，确保系统已识别到串口。
2. 打开应用，选择端口与波特率（默认 115200）。
3. 点击“连接”。
4. 点击 GET_STATUS 或 PING 验证通信。
5. 通过“吸取/释放”执行控制（同时控制泵与阀）。
6. 观察状态灯、状态文本、实时曲线与日志。

## 6. 协议一致性

- 帧格式：@SEQ|CMD|PAYLOAD|CRC\n
- CRC：对 "SEQ|CMD|PAYLOAD" 按 CRC16/MODBUS 计算
- 上行支持：RSP / EVT
- KV 解析：k=v;k2=v2

协议来源：firmware/docs/protocol_v1.md

## 7. 验证

```powershell
flutter analyze --no-pub
# Windows 测试需先构建原生串口库，再指定 DLL 路径：
$env:LIBSERIALPORT_PATH = (Resolve-Path 'build/windows/x64/runner/Release/serialport.dll').Path
flutter test --no-pub
```

UI 测试覆盖桌面/紧凑布局和三状态显示，不连接真实设备。
若 Windows release 构建遇到中文路径读取 `app.dill` 失败，可将本目录源码复制至纯英文路径，
重新执行 `flutter create . --platforms=windows`、`flutter pub get` 后构建。
