# RP2040 真空泵控制模块（MicroPython）

本项目实现一个基于 RP2040 的真空泵控制外设模块，具备以下能力：

- USB CDC（虚拟串口）指令控制与状态上报
- GPIO0~3 硬件电阻编码读取
- 电源/泵状态/吸附状态 LED 指示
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
- GPIO10：电源 LED（上电点亮）
- GPIO11：泵运行 LED
- GPIO12：吸附状态 LED
- GPIO13：启动按键（低有效）
- GPIO15：停止按键（低有效）
- GPIO14：真空泵 MOSFET 控制
- GPIO26：压力传感器 ADC0 输入
- GPIO4/5：调试 UART1 TX/RX（用于输出配置值）

## 压力判定阈值

- 吸附成立：`V >= 2.0V`
- 吸附释放：`V <= 1.8V`
- 通过滞回避免阈值抖动

## 上电行为来源

- 读取 GPIO0~3 组合编码
- 低两位映射：
  - `00` -> OFF
  - `01` -> ON
  - `10` -> RESTORE
  - `11` -> RESTORE（保留）
- 可通过协议命令 `SET_BOOT_MODE` 覆盖并保存

## 烧录与运行

1. 将 `main.py`、`config.py`、`lib/protocol.py`、`docs/protocol_v1.md` 拷贝到开发目录。
2. 使用 Thonny / mpremote 将 `main.py`、`config.py` 与 `lib` 目录上传到板载文件系统。
3. 复位开发板，观察：
   - GPIO10 常亮
   - USB CDC 可收到 BOOT 事件
   - UART1 输出配置码（若 UART1 已连接）

## 主机联调建议

- 按 `\n` 发送一帧命令
- 对每帧做 CRC16/MODBUS 校验
- 可先使用 `PING`、`GET_STATUS`、`PUMP_ON`、`PUMP_OFF` 验证链路

协议细节见：`docs/protocol_v1.md`
