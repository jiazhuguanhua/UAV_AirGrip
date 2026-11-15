# RP2040 真空泵控制模块（MicroPython）

本项目实现一个基于 RP2040 的真空泵控制外设模块，具备以下能力：

- USB CDC（虚拟串口）指令控制与状态上报
- GPIO0~3 硬件电阻编码读取
- 吸取/释放/吸附状态 LED 指示
- ADC 压力采样与滞回吸附判定
- 本地按键启停（软件防抖）
- 上电行为支持：默认关 / 默认开 / 断电前状态恢复

## 文件结构

- `main.py`：主程序
- `config.py`：引脚与阈值配置
- `lib/protocol.py`：通信协议编码/解码与 CRC
- `docs/protocol_v1.md`：协议详细说明

## 引脚分配

- GPIO0~3：硬件编码输入（软件开启内部上拉；低电平表示逻辑 1）
- GPIO10：LED1，吸取状态亮
- GPIO11：LED2，释放状态亮
- GPIO12：吸附状态 LED
- GPIO13：启动按键（低有效）
- GPIO15：停止按键（低有效）
- GPIO14：真空泵 MOSFET 控制，吸取时高，释放时低
- GPIO4：电磁阀 MOSFET 控制，吸取时低，释放时高
- GPIO26：压力传感器 ADC0 输入
- GPIO25：板载串口状态 LED（上位机通知连接并续期，超时 1 秒灭）
- 不使用调试 UART 或 WS2812；USB CDC 不占用 UART 引脚

## 压力判定阈值

- 吸附成立：`V >= 2.0V`
- 吸附释放：`V <= 1.8V`
- 通过滞回避免阈值抖动
- 阈值在 `config.py` 中修改；LED3 只跟随传感器，即使在释放状态也可能亮。

## 三种系统状态

| 状态字段 `system_state` | 含义 | GP14 泵 | GP4 阀 | LED1 | LED2 |
|---|---|---|---|---|---|
| `SUCTION_FREE` | 吸取，未吸到物品 | 1 | 0 | 亮 | 灭 |
| `SUCTION_ATTACHED` | 吸取，吸到物品 | 1 | 0 | 亮 | 灭 |
| `RELEASE` | 释放 | 0 | 1 | 灭 | 亮 |

`valve=1` 表示 GP4 高、线圈通电，不表示气路打开。按用户确认的电平控制。
按键低有效，稳定 35 ms 后触发一次；同时按下时释放优先。
`PUMP_ON` 控制完整吸取动作，`PUMP_OFF` 控制完整释放动作，帧格式与 CRC 保持兼容。

## 串口连接灯

随附上位机打开串口后发送 `SET_LINK connected=1`，每 250 ms 续期。
正常关闭前发送 `SET_LINK connected=0`，GP25 立即灭；异常退出后约 1 秒灭。
该灯表示随附上位机的连接会话，不直接读取 USB DTR。
其他串口工具如需点亮连接灯，也需按相同协议通知并续期。
连接中断只影响 GP25，不自动改变吸取/释放状态。

## 上电行为来源

- 读取 GPIO0~3 组合编码
- 低两位映射：
  - `00` -> RESTORE（默认恢复断电前状态）
  - `01` -> ON
  - `10` -> RESTORE
  - `11` -> RESTORE（保留）
- 可通过协议命令 `SET_BOOT_MODE` 覆盖并保存
- 无状态文件且硬件编码为 `00` 时默认释放；首次启动创建状态文件，之后随模式/状态改变保存。
- 重复设置相同状态不重复写入 Flash；上传固件时保留设备已有 `nv_state.json`。

## 烧录与运行

1. 将 `main.py`、`config.py`、`lib/protocol.py`、`docs/protocol_v1.md` 拷贝到开发目录。
2. 使用 Thonny / mpremote 将 `main.py`、`config.py` 与 `lib` 目录上传到板载文件系统。
3. 复位开发板，观察：
   - 吸取时 GPIO10 亮，释放时 GPIO11 亮
   - USB CDC 可收到 BOOT 事件
   - 无 UART 调试输出

## 主机联调建议

- 按 `\n` 发送一帧命令
- 对每帧做 CRC16/MODBUS 校验
- 可先使用 `PING`、`GET_STATUS`、`PUMP_ON`、`PUMP_OFF` 验证链路

协议细节见：`docs/protocol_v1.md`

## 本地回归测试

在仓库根目录执行 `python -m unittest discover -s tests -v`。
测试使用模拟 GPIO 和独立临时状态文件，不连接开发板或驱动负载。
