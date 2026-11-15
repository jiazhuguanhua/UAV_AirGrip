# ROS1 Noetic 快速使用指南

> 当前版本所在分支：**`feature/V1.2T`**。首次下载和后续更新都使用此分支，请勿下载 `main` 代替。

通过 USB 串口控制 AirGrip 吸取/释放，并读取吸附状态。适用于**已安装 ROS Noetic 的 Ubuntu 20.04**，开发板需已烧录 V1.2T 固件。

**只运行 ROS 接口，拿到完整的 `host` 文件夹就够了，不需要安装 Flutter 或下载硬件模型。**
下面按“首次下载 → 编译 → 启动 → 控制 → 后续更新”的顺序操作。

## 1. 首次从 GitHub 下载

Git 的 `pull` 用于更新已有仓库，第一次下载用 `clone`。
这里使用“稀疏检出”，只在本机展开 `host` 文件夹和仓库根目录文件；`--filter=blob:none` 配合它减少其他文件内容的下载。
原理可参考 [Git 官方说明](https://git-scm.com/docs/git-sparse-checkout)。

在终端逐行执行：

```bash
sudo apt update
sudo apt install git python3-serial
mkdir -p ~/airgrip
cd ~/airgrip
git clone --filter=blob:none --sparse --single-branch --branch feature/V1.2T https://github.com/jiazhuguanhua/UAV_AirGrip.git
cd UAV_AirGrip
git sparse-checkout set host
```

本教程使用 `feature/V1.2T` 分支。维护者需先将该分支及 ROS 接口代码提交并推送到 GitHub；若提示找不到远程分支，请联系维护者确认。
如果已经有这个目录，直接按第 5 节更新，不要重复 clone。

## 2. 编译 ROS 包（首次使用）

将下载的 `host` 文件夹链接到 catkin 工作区：

```bash
source /opt/ros/noetic/setup.bash
mkdir -p ~/catkin_ws/src
ln -s ~/airgrip/UAV_AirGrip/host ~/catkin_ws/src/uav_airgrip_host
cd ~/catkin_ws
catkin_make -DPYTHON_EXECUTABLE=/usr/bin/python3
source ~/catkin_ws/devel/setup.bash
```

这个链接让工作区直接使用下载的代码，以后 `git pull` 更新后无需再次复制。
如果已经创建过链接，跳过 `ln -s`；不要覆盖工作区里已有的同名包。

## 3. 插入设备并启动

先断开桌面 UI 对串口的占用，再把开发板接入 Ubuntu 电脑。查看串口名：

```bash
ls /dev/ttyACM*
```

假设显示 `/dev/ttyACM0`，执行：

```bash
source /opt/ros/noetic/setup.bash
source ~/catkin_ws/devel/setup.bash
roslaunch uav_airgrip_host airgrip.launch port:=/dev/ttyACM0
```

串口名不同时替换最后的 `/dev/ttyACM0`。Windows 的 COM32 不是 Ubuntu 下的端口名。
保持这个终端运行，后面的控制命令放在另一个终端执行。

如果报 `Permission denied`，执行下面的命令，**注销并重新登录 Ubuntu**后再启动：

```bash
sudo usermod -aG dialout "$USER"
```

## 4. 控制吸取、释放和查看状态

新开一个终端，先加载 ROS 环境：

```bash
source /opt/ros/noetic/setup.bash
source ~/catkin_ws/devel/setup.bash
```

**吸取**（会启动真空泵）：

```bash
rosservice call /airgrip_host/set_pump "data: true"
```

**释放**：

```bash
rosservice call /airgrip_host/set_pump "data: false"
```

看到 `success: True` 表示设备已确认执行命令，**不代表已经吸住物品**。
查看是否吸住物品：

```bash
rostopic echo /airgrip_host/system_state
```

| 输出 | 含义 |
|---|---|
| `SUCTION_FREE` | 正在吸取，未吸到物品 |
| `SUCTION_ATTACHED` | 正在吸取，传感器判定已吸到物品 |
| `RELEASE` | 释放状态 |
| `UNKNOWN` | 尚未收到设备状态 |

查看完整状态（JSON）：

```bash
rostopic echo /airgrip_host/status
```

`Ctrl+C` 可停止查看。停止 ROS 节点或串口通信中断**不会让固件主动切换到释放状态**，需要释放时先发送释放命令。

## 5. 后续从 GitHub 更新（pull）

先用 `Ctrl+C` 停止运行中的 AirGrip 节点，再执行：

```bash
cd ~/airgrip/UAV_AirGrip
git switch feature/V1.2T
git pull --ff-only origin feature/V1.2T
source /opt/ros/noetic/setup.bash
cd ~/catkin_ws
catkin_make -DPYTHON_EXECUTABLE=/usr/bin/python3
source ~/catkin_ws/devel/setup.bash
roslaunch uav_airgrip_host airgrip.launch port:=/dev/ttyACM0
```

不需要再次 clone 或创建链接。Git 会保留先前的稀疏检出设置；上面的命令明确切换并更新 `feature/V1.2T` 分支。
如更新失败，先执行 `git status` 查看是否有本地修改，再把报错发给维护者处理，不要直接覆盖自己的改动。
`--ff-only` 的含义见 [Git 官方说明](https://git-scm.com/docs/git-pull)。

## 给开发同事的接口速查

包名 `uav_airgrip_host`，默认节点名 `/airgrip_host`。

| 接口 | 类型 | 说明 |
|---|---|---|
| `/airgrip_host/set_pump` 服务 | `std_srvs/SetBool` | 推荐控制方式；true 吸取，false 释放，等待设备应答 |
| `/airgrip_host/pump_cmd` 订阅 | `std_msgs/Bool` | true 吸取，false 释放，不等待设备应答 |
| `/airgrip_host/system_state` 发布 | `std_msgs/String` | 上面的三种系统状态，初始为 UNKNOWN |
| `/airgrip_host/attach` 发布 | `std_msgs/Bool` | 传感器是否判定吸附，与泵是否运行独立 |
| `/airgrip_host/link` 发布 | `std_msgs/Bool` | 主机串口是否打开 |
| `/airgrip_host/voltage` 发布 | `std_msgs/Float32` | 传感器电压，单位 V |
| `/airgrip_host/pump` / `/airgrip_host/valve` 发布 | `std_msgs/Bool` | 泵运行 / GP4 高电平（阀线圈通电），不是气路开关状态 |
| `/airgrip_host/status` 发布 | `std_msgs/String` | JSON 综合状态，含 pump、attach、valve、link、system_state、voltage 等字段 |

注意：

- 断线后状态保留最后读数，使用时先检查 `link`；`link=true` 仅表示主机串口已打开。
- 节点自动重连；GP25 连接灯由节点每 250 ms 续期，异常退出后约 1 秒灭。
- `attach` 与 LED3 只看传感器，释放状态下也可能因残余负压而为真。
- 上位机更新不等于更新板端固件；当前固件吸取时 GP4 低，释放时 GP4 高。

需要自定义时，可在 [launch 文件](./launch/airgrip.launch) 中调整串口和参数。
默认波特率 115200，查询周期 0.5 s，重连间隔 1 s，服务应答超时 0.8 s。
