# 上位机联调工具

本目录已升级为 Flutter 桌面版上位机，面向 RP2040 真空泵控制模块联调。

**ROS 用户请看：[ROS1 Noetic 快速使用指南](./ROS1.md)**，包含 GitHub 首次下载、后续 pull 更新、启动与控制示例。

## 功能

- 自动计算 CRC16/MODBUS 并组帧发送
- 接收并校验设备上行帧（RSP / EVT）
- 一键发送常用命令：PING / GET_STATUS / GET_CONFIG / HELP / PUMP_ON / PUMP_OFF
- 支持设置上电模式与自定义命令
- 实时显示三种系统状态、LED1/2/3、泵、阀电平、连接状态、电压和 ADC
- 实时绘制压力传感器电压曲线
- 科学风格界面与彩色日志

## 目录说明

- flutter_host/: Flutter 重构版（推荐）
- python/host_gui.py: Python Tk 版本（兼容保留）
- python/host_ros.py: ROS1 Noetic 接口，安装与接口说明见 [ROS1.md](./ROS1.md)

## Flutter 版运行

进入 flutter_host 目录后执行：

1. flutter create . --platforms=windows
2. flutter pub get
3. flutter run -d windows

详细说明见 flutter_host/README.md

## 使用步骤

1. 插入 RP2040 板卡，确认其 USB CDC 串口已出现。
2. 打开工具，选择端口与波特率（默认 115200）。
3. 点击连接。
4. 点击 GET_STATUS 或 PING 验证通信。
5. 通过“吸取/释放”按钮测试泵和阀的联动控制。
6. 观察实时曲线、状态灯与日志变化。

## 备注

- 若设备端协议版本升级，请同步更新 flutter_host/lib/main.dart 中命令集合与解析逻辑。
- 协议参考：firmware/docs/protocol_v1.md
- 上位机连接后自动查询状态、每 250 ms 续期 GP25 连接灯，异常退出后约 1 秒灭。
- 上电模式选择默认 RESTORE，点击写入才改变设备配置。
- LED3 以固件传感器判定为准，与吸取/释放模式独立。
- 同一串口同时只由一个上位机占用；运行 ROS 前先断开 UI。
- Python UI：在仓库根目录执行 `python -m pip install -r host/requirements.txt`，然后 `python host/python/host_gui.py`。
