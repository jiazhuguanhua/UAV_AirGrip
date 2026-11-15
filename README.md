# UAV AirGrip

基于 RP2040 的真空吸取控制器，支持本地按键、USB 串口、桌面 UI 和 ROS1 Noetic。
提供吸取/释放控制与传感器吸附状态反馈。

## 快速开始

**使用 ROS 的同事请先看：[ROS1 Noetic 快速使用指南](./host/ROS1.md)。**
包含只下载 `host` 文件夹、编译启动、吸取/释放命令、状态读取及后续 `git pull` 更新教程。
本指南对应 `feature/V1.2T` 分支。

| 你要做什么 | 查看文档 |
|---|---|
| 接入 ROS1 Noetic | [ROS1 快速使用指南](./host/ROS1.md) |
| 使用桌面上位机 | [上位机说明](./host/README.md) / [Flutter UI](./host/flutter_host/README.md) |
| 配置或烧录开发板 | [固件与引脚说明](./firmware/README.md) |
| 自行对接 USB 串口 | [通信协议](./firmware/docs/protocol_v1.md) |

## 目录

- [firmware/](./firmware/)：MicroPython 固件、引脚配置和串口协议。
- [host/](./host/)：ROS1 catkin 包、Python 与 Flutter 上位机；只运行 ROS 时下载这个文件夹即可。
- [hardware/](./hardware/)：硬件结构模型。
- [tests/](./tests/)：固件回归、UI 和 ROS 伪串口联调测试。
