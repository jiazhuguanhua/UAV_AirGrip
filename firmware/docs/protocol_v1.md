# 真空泵控制模块通信协议说明（V1）

本文档定义 RP2040 真空泵控制外设与上位机之间的 USB CDC 串口通信协议。

## 1. 物理与链路层

- 物理链路：USB CDC（Virtual COM Port）
- 建议串口参数（主机侧工具配置）：
  - 波特率：任意（CDC 虚拟串口常被忽略）
  - 数据位：8
  - 停止位：1
  - 校验位：None
- 文本编码：UTF-8（ASCII 子集）
- 帧结束符：`\n`

## 2. 帧格式

每条消息为一行，格式如下：

@<SEQ>|<CMD>|<PAYLOAD>|<CRC16>\n
- `@`：帧起始标志
- `SEQ`：序号（字符串）。请求由上位机给出，响应原样回显
- `CMD`：命令字（大写）
- `PAYLOAD`：负载，键值对列表（`k=v;k2=v2`）或空字符串
- `CRC16`：对 `"<SEQ>|<CMD>|<PAYLOAD>"` 做 CRC16/MODBUS
  - 多项式：0xA001
  - 初值：0xFFFF
  - 输出：4 位大写十六进制

## 3. 应答与事件

- 同步应答：`CMD=RSP`
  - `payload` 必含 `code=OK` 或 `code=ERR`
- 异步事件：`CMD=EVT`
  - `SEQ` 固定为 `0`
  - `payload` 中 `name=<EVENT_NAME>` 标识事件类型

## 4. 命令定义

1. `PING`
- 请求：`@1|PING||CRC\n`
- 响应：`code=OK;pong=1;...状态字段...`

2. `GET_STATUS`
- 请求：`@2|GET_STATUS||CRC\n`
- 响应：`code=OK;fw=...;cfg=...;boot_mode=...;pump=...;attach=...;v=...;raw=...;uptime_ms=...`

3. `GET_CONFIG`
- 请求：`@3|GET_CONFIG||CRC\n`
- 响应：`code=OK;cfg=0xX;hw_boot_mode=...;sw_boot_mode=...`

4. `PUMP_ON`
- 请求：`@4|PUMP_ON||CRC\n`
- 响应：`code=OK;pump=1`
- 事件：`name=PUMP;state=ON`

5. `PUMP_OFF`
- 请求：`@5|PUMP_OFF||CRC\n`
- 响应：`code=OK;pump=0`
- 事件：`name=PUMP;state=OFF`

6. `SET_BOOT_MODE`
- 请求：`@6|SET_BOOT_MODE|mode=OFF|CRC\n`
- `mode` 取值：`OFF` / `ON` / `RESTORE`
- 响应：`code=OK;boot_mode=...;saved=1`

7. `SAVE_STATE`
- 请求：`@7|SAVE_STATE||CRC\n`
- 响应：`code=OK;saved=1` 或 `code=ERR;saved=0`

8. `HELP`
- 请求：`@8|HELP||CRC\n`
- 响应：返回支持的命令列表

## 5. 事件定义

1. `BOOT`
- 上电后发送一次
- 字段：`fw,cfg,boot_mode`

2. `PUMP`
- 泵状态变化时发送
- 字段：`state=ON/OFF`

3. `ATTACH`
- 吸附状态变化时发送
- 字段：`state=ATTACHED/DETACHED;v=<voltage>`

4. `KEY`
- 按键触发时发送
- 字段：`key=START/STOP`

5. `HEARTBEAT`
- 周期发送（默认 1s）
- 字段：完整状态字段

## 6. 错误码

- `ERR` 响应中的 `reason` 可能为：
  - `EMPTY`
  - `BAD_PREFIX`
  - `BAD_FIELDS`
  - `BAD_CRC`
  - `BAD_MODE`
  - `UNKNOWN_CMD`

## 7. 硬件配置编码（GPIO0-3）

- GPIO0~3 作为输入，软件启用内部上拉
- 若对应位焊接电阻（到地）则读取低电平，逻辑位记为 1
- 组合为 4 位编码：`bit0=GPIO0 ... bit3=GPIO3`
- 低两位映射上电行为：
  - `00` -> `RESTORE`（V1.2T 默认恢复断电前状态）
  - `01` -> `ON`
  - `10` -> `RESTORE`
  - `11` -> `RESTORE`（保留映射）

## 8. 状态字段语义

- `fw`：固件版本
- `cfg`：硬件编码（如 `0x5`）
- `boot_mode`：当前软件生效的上电模式
- `pump`：`1` 开启，`0` 关闭
- `attach`：`1` 已吸附，`0` 未吸附
- `v`：ADC 推算电压（V）
- `raw`：ADC 原始值（0~65535）
- `uptime_ms`：上电运行毫秒数

## 9. 示例

说明：以下示例中的 CRC 为格式示意，联调时请以上位机实时计算结果为准。

请求（主机）：

@10|PUMP_ON||9D1F

响应（设备）：

@10|RSP|code=OK;pump=1|A23C

事件（设备）：

@0|EVT|name=PUMP;state=ON|F011

## 10. 兼容性建议

- 主机应实现：
  - 行缓冲接收（按 `\n` 切帧）
  - CRC 校验
  - 超时重发（建议 100~300ms）
- 设备发送异步事件时，主机应允许与同步响应交错到达

## 11. V1.2T 扩展

帧格式、CRC、旧命令及原状态字段保持兼容。`PUMP_ON/OFF` 同时控制泵和阀：
吸取时 GP14=1、GP4=0；释放时 GP14=0、GP4=1。

新增命令 `SET_LINK`，负载 `connected=1` 通知连接/续期，`connected=0` 通知断开。
应答 `code=OK;serial_link=0/1`；其他值返回 `code=ERR;reason=BAD_LINK`。
上位机每 250 ms 续期；自最后一次续期满 1000 ms 时 GP25 熄灭。
该扩展只控制连接指示灯，不改变泵、阀或上电模式。

完整状态增加：

- `valve`：GP4 电平，1 为线圈通电，0 为断电。
- `system_state`：`SUCTION_FREE` / `SUCTION_ATTACHED` / `RELEASE`。
- `serial_link`：GP25 指示状态。
- `attach_on_v` / `attach_off_v`：吸附成立/释放的电压门限。V1.2T.1 起，`v <= attach_on_v`（默认 1.8V）判定吸到物品，`v >= attach_off_v`（默认 2.0V）判定未吸到物品，两者之间保持之前状态。

`PUMP`、`KEY`、`ATTACH` 事件和泵控制应答附带完整状态，原有事件字段保留。
LED3 与 `attach` 只取决于传感器，不受 `pump` 状态限制。
输入按字符缓存，每次循环读取量有上限；超过 512 字符的帧丢弃至换行，避免阻塞按键扫描。
