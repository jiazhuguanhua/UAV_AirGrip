# 上位机联调工具

本目录已升级为 Flutter 桌面版上位机，面向 RP2040 真空泵控制模块联调。

## 功能

- 自动计算 CRC16/MODBUS 并组帧发送
- 接收并校验设备上行帧（RSP / EVT）
- 一键发送常用命令：PING / GET_STATUS / GET_CONFIG / HELP / PUMP_ON / PUMP_OFF
- 支持设置上电模式与自定义命令
- 实时显示关键状态（泵、吸附、配置、电压、ADC）
- 实时绘制压力传感器电压曲线
- 科学风格界面与彩色日志

## 目录说明

- flutter_host/: Flutter 重构版（推荐）
- host_gui.py: 历史 Python 版本（兼容保留）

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
5. 通过启动真空泵/停止真空泵按钮测试控制。
6. 观察实时曲线、状态灯与日志变化。

## 备注

- 若设备端协议版本升级，请同步更新 flutter_host/lib/main.dart 中命令集合与解析逻辑。
- 协议参考：firmware/docs/protocol_v1.md
