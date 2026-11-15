import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/cupertino.dart';
import 'package:flutter_libserialport/flutter_libserialport.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const AirGripHostApp());
}

enum AppLang { zh, en }

class AirGripHostApp extends StatelessWidget {
  const AirGripHostApp({super.key});

  @override
  Widget build(BuildContext context) {
    return const CupertinoApp(
      debugShowCheckedModeBanner: false,
      title: 'RP2040 Host Console',
      theme: CupertinoThemeData(
        brightness: Brightness.light,
        scaffoldBackgroundColor: Color(0xFFF2F7FB),
        primaryColor: Color(0xFF0B5A7A),
      ),
      home: HostConsolePage(),
    );
  }
}

class HostConsolePage extends StatefulWidget {
  const HostConsolePage({super.key});

  @override
  State<HostConsolePage> createState() => _HostConsolePageState();
}

class _HostConsolePageState extends State<HostConsolePage> {
  final List<String> _baudOptions = <String>[
    '1200',
    '2400',
    '4800',
    '9600',
    '14400',
    '19200',
    '38400',
    '57600',
    '74880',
    '115200',
    '128000',
    '153600',
    '230400',
    '256000',
    '460800',
    '500000',
    '576000',
    '921600',
    '1000000',
    '1500000',
    '2000000',
  ];
  final List<String> _bootOptions = <String>['OFF', 'ON', 'RESTORE'];

  final TextEditingController _customCmdController =
      TextEditingController(text: 'GET_STATUS');
  final TextEditingController _customPayloadController =
      TextEditingController();
  final ScrollController _logScrollController = ScrollController();

  final List<LogEntry> _logs = <LogEntry>[];
  final List<HistoryPoint> _history = <HistoryPoint>[];

  final Map<String, String> _status = <String, String>{
    'pump': '0',
    'attach': '0',
    'boot_mode': 'N/A',
    'cfg': 'N/A',
    'v': '0.000',
    'raw': '0',
    'uptime_ms': '0',
    'fw': 'N/A',
    'valve': 'N/A',
    'system_state': 'UNKNOWN',
    'serial_link': '0',
    'attach_on_v': '2.000',
    'attach_off_v': '1.800',
  };

  SerialPort? _port;
  SerialPortReader? _reader;
  StreamSubscription<Uint8List>? _readerSub;

  Timer? _portRefreshTimer;
  Timer? _linkTimer;
  Timer? _autoDetectTimer;

  String _rxBuffer = '';
  int _seq = 1;

  List<String> _ports = <String>[];
  String? _selectedPort;
  String _selectedBaud = '115200';
  String _selectedBootMode = 'RESTORE';
  String? _lastConnectedPort;

  AppLang _lang = AppLang.zh;

  bool _isAutoDetecting = false;
  DateTime? _autoDetectDeadline;
  Set<String> _autoDetectBaseline = <String>{};

  @override
  void initState() {
    super.initState();
    _refreshPorts();
    _portRefreshTimer = Timer.periodic(const Duration(seconds: 2), (_) {
      if (_port == null && !_isAutoDetecting) {
        _refreshPorts();
      }
    });
  }

  @override
  void dispose() {
    _linkTimer?.cancel();
    if (_isConnected) {
      _sendCmd('SET_LINK', payload: 'connected=0');
    }
    _portRefreshTimer?.cancel();
    _stopAutoDetect();
    _readerSub?.cancel();
    _closePort();
    _customCmdController.dispose();
    _customPayloadController.dispose();
    _logScrollController.dispose();
    super.dispose();
  }

  bool get _isConnected => _port != null && _port!.isOpen;

  String _t(String zh, String en) => _lang == AppLang.zh ? zh : en;

  void _refreshPorts() {
    final ports = SerialPort.availablePorts;
    setState(() {
      _ports = ports;
      if (_selectedPort == null || !_ports.contains(_selectedPort)) {
        _selectedPort = _ports.isEmpty ? null : _ports.first;
      }
    });
  }

  Future<void> _connectSerial({bool fromAutoDetect = false}) async {
    if (_isConnected) {
      return;
    }
    if (_selectedPort == null || _selectedPort!.isEmpty) {
      await _showError(_t('请先选择串口', 'Please select a serial port first'));
      return;
    }

    SerialPort? candidate;
    try {
      final serial = candidate = SerialPort(_selectedPort!);
      final config = SerialPortConfig()
        ..baudRate = int.tryParse(_selectedBaud) ?? 115200
        ..bits = 8
        ..stopBits = 1
        ..parity = SerialPortParity.none;

      try {
        if (!serial.openReadWrite()) {
          throw Exception(SerialPort.lastError);
        }
        config.dtr = SerialPortDtr.on;
        serial.config = config;
      } finally {
        config.dispose();
      }
      _rxBuffer = '';
      _status.updateAll((key, value) => key == 'attach_on_v'
          ? '2.000'
          : key == 'attach_off_v'
              ? '1.800'
              : 'N/A');
      _history.clear();
      final reader = SerialPortReader(serial);
      _reader = reader;
      _readerSub = reader.stream.listen(
        _onSerialData,
        onError: (Object err) {
          _appendLog(LogKind.err, '${_t('串口读取异常', 'Serial read error')}: $err');
          _disconnectSerial();
        },
      );

      setState(() {
        _port = serial;
        _lastConnectedPort = _selectedPort;
      });
      _sendCmd('SET_LINK', payload: 'connected=1');
      _sendCmd('GET_STATUS');
      _linkTimer?.cancel();
      _linkTimer = Timer.periodic(const Duration(milliseconds: 250), (_) {
        if (_isConnected) _sendCmd('SET_LINK', payload: 'connected=1');
      });

      _appendLog(LogKind.sys, '${_t('串口已连接', 'Connected')}: ${_selectedPort!}');

      if (_isAutoDetecting) {
        _stopAutoDetect(
          message: _t(
              '自动识别成功，已连接新设备', 'Auto-detect success, connected to new device'),
        );
      }
    } catch (err) {
      _readerSub?.cancel();
      _readerSub = null;
      _reader?.close();
      _reader = null;
      candidate?.close();
      candidate?.dispose();
      _port = null;
      if (fromAutoDetect) {
        _appendLog(LogKind.err, '${_t('自动连接失败', 'Auto-connect failed')}: $err');
      } else {
        await _showError('${_t('连接失败', 'Connect failed')}: $err');
      }
    }
  }

  void _disconnectSerial({bool notify = true}) {
    _linkTimer?.cancel();
    if (notify && _isConnected) _sendCmd('SET_LINK', payload: 'connected=0');
    _readerSub?.cancel();
    _readerSub = null;
    _closePort();
    setState(() {});
    _appendLog(LogKind.sys, _t('串口已断开', 'Serial disconnected'));
  }

  void _closePort() {
    _reader?.close();
    _reader = null;
    try {
      _port?.close();
      _port?.dispose();
    } catch (_) {
      // Keep close operation safe and repeatable.
    }
    _port = null;
  }

  void _startAutoDetect() {
    if (_isConnected) {
      _showError(_t(
          '请先断开当前连接，再进行自动识别', 'Disconnect current device before auto detect'));
      return;
    }
    _refreshPorts();

    _autoDetectDeadline = DateTime.now().add(const Duration(seconds: 15));
    _autoDetectBaseline = _ports.toSet();

    setState(() {
      _isAutoDetecting = true;
    });

    _appendLog(
        LogKind.sys,
        _t('自动识别已启动，15 秒内插入新设备',
            'Auto detect started, plug a new device within 15s'));

    _autoDetectTimer?.cancel();
    _autoDetectTimer =
        Timer.periodic(const Duration(milliseconds: 400), (_) async {
      if (!_isAutoDetecting) {
        return;
      }

      final now = DateTime.now();
      final deadline = _autoDetectDeadline;
      if (deadline == null || now.isAfter(deadline)) {
        _stopAutoDetect(
          message: _t('15 秒内未检测到新设备，已恢复正常模式',
              'No new device in 15s, back to normal mode'),
        );
        return;
      }

      final currentPorts = SerialPort.availablePorts;
      setState(() {
        _ports = currentPorts;
        if (_selectedPort == null || !_ports.contains(_selectedPort)) {
          _selectedPort = _ports.isEmpty ? null : _ports.first;
        }
      });

      final newPorts = currentPorts
          .where((p) => !_autoDetectBaseline.contains(p))
          .toList(growable: false);
      if (newPorts.isEmpty) {
        return;
      }

      String target = newPorts.last;
      if (_lastConnectedPort != null && newPorts.contains(_lastConnectedPort)) {
        target = _lastConnectedPort!;
      }

      setState(() {
        _selectedPort = target;
      });

      _appendLog(LogKind.sys,
          '${_t('检测到新设备，准备自动连接', 'New device detected, trying auto-connect')}: $target');
      await _connectSerial(fromAutoDetect: true);
    });
  }

  void _stopAutoDetect({String? message}) {
    _autoDetectTimer?.cancel();
    _autoDetectTimer = null;

    if (_isAutoDetecting) {
      setState(() {
        _isAutoDetecting = false;
        _autoDetectDeadline = null;
        _autoDetectBaseline = <String>{};
      });
    }

    if (message != null && message.isNotEmpty) {
      _appendLog(LogKind.sys, message);
    }
  }

  String _autoDetectHint() {
    if (!_isAutoDetecting || _autoDetectDeadline == null) {
      return _t('正常模式', 'Normal mode');
    }
    final leftMs =
        _autoDetectDeadline!.difference(DateTime.now()).inMilliseconds;
    final left = leftMs <= 0 ? 0.0 : leftMs / 1000.0;
    return _t('自动识别中: ${left.toStringAsFixed(1)}s',
        'Auto detect: ${left.toStringAsFixed(1)}s');
  }

  void _onSerialData(Uint8List bytes) {
    final text = utf8.decode(bytes, allowMalformed: true);
    _rxBuffer += text;
    final lines = _rxBuffer.split('\n');
    _rxBuffer = lines.removeLast();

    for (final rawLine in lines) {
      final line = rawLine.trim();
      if (line.isEmpty) {
        continue;
      }
      _handleLine(line);
    }
  }

  void _handleLine(String line) {
    _appendLog(LogKind.rx, line);

    final parsed = ProtocolCodec.parseFrame(line);
    if (!parsed.ok || parsed.frame == null) {
      _appendLog(LogKind.err,
          '${_t('帧校验失败', 'Frame verify failed')}: ${parsed.error}');
      return;
    }

    final frame = parsed.frame!;
    final kv = ProtocolCodec.parseKv(frame.payload);

    if (frame.cmd == 'RSP') {
      _appendLog(LogKind.rsp, frame.payload);
      _applyPayloadToStatus(kv);
      return;
    }

    if (frame.cmd == 'EVT') {
      _appendLog(LogKind.evt, frame.payload);
      _applyPayloadToStatus(kv);
      return;
    }

    _appendLog(
        LogKind.sys, '${_t('未知上行 CMD', 'Unknown uplink CMD')}: ${frame.cmd}');
  }

  void _applyPayloadToStatus(Map<String, String> kv) {
    const keys = <String>[
      'pump',
      'attach',
      'boot_mode',
      'cfg',
      'v',
      'raw',
      'uptime_ms',
      'fw',
      'valve',
      'system_state',
      'serial_link',
      'attach_on_v',
      'attach_off_v'
    ];
    for (final key in keys) {
      if (kv.containsKey(key)) {
        _status[key] = kv[key]!;
      }
    }

    final voltage = double.tryParse(_status['v'] ?? '0') ?? 0.0;
    final nowSec = DateTime.now().millisecondsSinceEpoch / 1000.0;

    setState(() {
      if (kv.containsKey('v')) _history.add(HistoryPoint(nowSec, voltage));
      if (_history.length > 300) {
        _history.removeRange(0, _history.length - 300);
      }
    });
  }

  void _sendCmd(String cmd, {String payload = ''}) {
    if (!_isConnected) {
      _appendLog(LogKind.err, _t('未连接串口', 'Serial not connected'));
      return;
    }

    final seq = (_seq++).toString();
    final frame = ProtocolCodec.encodeFrame(
        seq: seq, cmd: cmd.toUpperCase(), payload: payload);
    try {
      final written = _port!.write(Uint8List.fromList(utf8.encode(frame)));
      if (written != utf8.encode(frame).length) {
        throw Exception('${_t('写入失败，字节数', 'Write failed, bytes')}: $written');
      }
      _appendLog(LogKind.tx, frame.trim());
    } catch (err) {
      _appendLog(LogKind.err, '${_t('发送失败', 'Send failed')}: $err');
      _disconnectSerial(notify: false);
    }
  }

  void _sendBootMode() {
    final mode = _selectedBootMode.trim().toUpperCase();
    _sendCmd('SET_BOOT_MODE', payload: 'mode=$mode');
  }

  void _sendCustom() {
    final cmd = _customCmdController.text.trim().toUpperCase();
    final payload = _customPayloadController.text.trim();

    if (cmd.isEmpty) {
      _appendLog(LogKind.err, _t('自定义命令为空', 'Custom command is empty'));
      return;
    }
    _sendCmd(cmd, payload: payload);
  }

  void _appendLog(LogKind kind, String text) {
    final entry = LogEntry(DateTime.now(), kind, text);
    setState(() {
      _logs.add(entry);
      if (_logs.length > 1000) {
        _logs.removeRange(0, _logs.length - 1000);
      }
    });

    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_logScrollController.hasClients) {
        return;
      }
      _logScrollController.animateTo(
        _logScrollController.position.maxScrollExtent,
        duration: const Duration(milliseconds: 180),
        curve: Curves.easeOut,
      );
    });
  }

  Future<void> _showError(String text) async {
    if (!mounted) {
      return;
    }
    await showCupertinoDialog<void>(
      context: context,
      builder: (_) => CupertinoAlertDialog(
        title: Text(_t('提示', 'Notice')),
        content: Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Text(text),
        ),
        actions: <Widget>[
          CupertinoDialogAction(
            isDefaultAction: true,
            onPressed: () => Navigator.of(context).pop(),
            child: Text(_t('确定', 'OK')),
          ),
        ],
      ),
    );
  }

  Future<void> _showOptionPicker({
    required String title,
    required List<String> options,
    required String? selected,
    required ValueChanged<String> onSelected,
  }) async {
    await showCupertinoModalPopup<void>(
      context: context,
      builder: (_) {
        return CupertinoActionSheet(
          title: Text(title),
          actions: options
              .map(
                (opt) => CupertinoActionSheetAction(
                  isDefaultAction: selected == opt,
                  onPressed: () {
                    Navigator.of(context).pop();
                    onSelected(opt);
                  },
                  child: Text(opt),
                ),
              )
              .toList(growable: false),
          cancelButton: CupertinoActionSheetAction(
            onPressed: () => Navigator.of(context).pop(),
            child: Text(_t('取消', 'Cancel')),
          ),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final screenWidth = MediaQuery.of(context).size.width;
    final compact = screenWidth < 1120;

    return CupertinoPageScaffold(
      navigationBar: CupertinoNavigationBar(
        middle: Text(_t('RP2040 真空泵科学联调台', 'RP2040 Vacuum Pump Console')),
        trailing: CupertinoSlidingSegmentedControl<AppLang>(
          groupValue: _lang,
          children: const <AppLang, Widget>{
            AppLang.zh: Padding(
                padding: EdgeInsets.symmetric(horizontal: 8),
                child: Text('中文')),
            AppLang.en: Padding(
                padding: EdgeInsets.symmetric(horizontal: 8),
                child: Text('EN')),
          },
          onValueChanged: (value) {
            if (value == null) {
              return;
            }
            setState(() {
              _lang = value;
            });
          },
        ),
      ),
      child: DecoratedBox(
        decoration: const BoxDecoration(
          gradient: LinearGradient(
            colors: <Color>[Color(0xFFEAF4FA), Color(0xFFF9FCFF)],
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
          ),
        ),
        child: SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              children: <Widget>[
                _buildHeaderInfo(),
                const SizedBox(height: 10),
                Expanded(
                  child: compact
                      ? ListView(
                          children: <Widget>[
                            _buildLeftPanel(),
                            const SizedBox(height: 10),
                            SizedBox(height: 660, child: _buildRightPanel()),
                          ],
                        )
                      : Row(
                          children: <Widget>[
                            SizedBox(width: 430, child: _buildLeftPanel()),
                            const SizedBox(width: 12),
                            Expanded(child: _buildRightPanel()),
                          ],
                        ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildHeaderInfo() {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: const Color(0xFFFFFFFF),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: const Color(0xFFD4E3ED)),
      ),
      child: Row(
        children: <Widget>[
          Container(
            width: 38,
            height: 38,
            decoration: BoxDecoration(
              color: const Color(0xFF0B5A7A),
              borderRadius: BorderRadius.circular(10),
            ),
            child: const Icon(CupertinoIcons.waveform_path_ecg,
                color: Color(0xFFFFFFFF), size: 22),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(
                  _t('USB CDC + CRC16 + 实时可视化',
                      'USB CDC + CRC16 + Real-time Visualization'),
                  style: const TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.w600,
                      color: Color(0xFF123047)),
                ),
                const SizedBox(height: 2),
                Text(
                  '${_t('状态', 'State')}: ${_autoDetectHint()}',
                  style:
                      const TextStyle(fontSize: 13, color: Color(0xFF3E6279)),
                ),
              ],
            ),
          ),
          _StatusLamp(
              label: 'Link',
              on: _isConnected,
              onColor: const Color(0xFF2A9D8F)),
        ],
      ),
    );
  }

  Widget _buildLeftPanel() {
    return ListView(
      shrinkWrap: true,
      primary: false,
      children: <Widget>[
        _PanelCard(
            title: _t('串口连接', 'Serial Connection'), child: _buildSerialPanel()),
        const SizedBox(height: 10),
        _PanelCard(
            title: _t('命令控制', 'Command Control'), child: _buildCommandPanel()),
        const SizedBox(height: 10),
        SizedBox(
          height: 360,
          child: _PanelCard(
            title: _t('压力电压实时曲线', 'Realtime Pressure Voltage'),
            expandChild: true,
            child: _buildChart(),
          ),
        ),
      ],
    );
  }

  Widget _buildRightPanel() {
    return Column(
      children: <Widget>[
        Expanded(
          flex: 2,
          child: _PanelCard(
            title: _t('设备状态', 'Device Status'),
            expandChild: true,
            child: _buildStatusPanel(),
          ),
        ),
        const SizedBox(height: 10),
        Expanded(
          flex: 3,
          child: _PanelCard(
            title: _t('通信日志', 'Communication Log'),
            expandChild: true,
            child: _buildLogs(),
          ),
        ),
      ],
    );
  }

  Widget _buildSerialPanel() {
    return Column(
      children: <Widget>[
        _PickerTile(
          label: _t('端口', 'Port'),
          value: _selectedPort ?? _t('未检测到', 'None'),
          onTap: _ports.isEmpty
              ? null
              : () => _showOptionPicker(
                    title: _t('选择端口', 'Select Port'),
                    options: _ports,
                    selected: _selectedPort,
                    onSelected: (v) => setState(() => _selectedPort = v),
                  ),
        ),
        const SizedBox(height: 8),
        _PickerTile(
          label: _t('波特率', 'Baud Rate'),
          value: _selectedBaud,
          onTap: () => _showOptionPicker(
            title: _t('选择波特率', 'Select Baud Rate'),
            options: _baudOptions,
            selected: _selectedBaud,
            onSelected: (v) => setState(() => _selectedBaud = v),
          ),
        ),
        const SizedBox(height: 10),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: <Widget>[
            CupertinoButton.filled(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
              onPressed: _refreshPorts,
              child: Text(_t('刷新端口', 'Refresh Ports')),
            ),
            CupertinoButton.filled(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
              onPressed: _isConnected ? null : () => _connectSerial(),
              child: Text(_t('连接', 'Connect')),
            ),
            CupertinoButton(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
              onPressed: _isConnected ? _disconnectSerial : null,
              child: Text(_t('断开', 'Disconnect')),
            ),
            CupertinoButton(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
              onPressed: _isAutoDetecting
                  ? () => _stopAutoDetect(
                      message: _t('自动识别已停止', 'Auto detect stopped'))
                  : _startAutoDetect,
              child: Text(_isAutoDetecting
                  ? _t('停止识别', 'Stop Detect')
                  : _t('自动识别 15s', 'Auto Detect 15s')),
            ),
          ],
        ),
        const SizedBox(height: 8),
        Align(
          alignment: Alignment.centerLeft,
          child: Text(
            _isConnected
                ? '${_t('已连接', 'Connected')}: ${_selectedPort ?? ''}'
                : (_isAutoDetecting
                    ? _autoDetectHint()
                    : _t('未连接', 'Disconnected')),
            style: const TextStyle(
                fontWeight: FontWeight.w600, color: Color(0xFF355A70)),
          ),
        ),
      ],
    );
  }

  Widget _buildCommandPanel() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: <Widget>[
            _cmdBtn('PING'),
            _cmdBtn('GET_STATUS'),
            _cmdBtn('GET_CONFIG'),
            _cmdBtn('HELP'),
            _cmdBtn('PUMP_ON', text: _t('吸取', 'Suction')),
            _cmdBtn('PUMP_OFF', text: _t('释放', 'Release')),
          ],
        ),
        const SizedBox(height: 10),
        _PickerTile(
          label: _t('上电模式', 'Boot Mode'),
          value: _selectedBootMode,
          onTap: () => _showOptionPicker(
            title: _t('选择上电模式', 'Select Boot Mode'),
            options: _bootOptions,
            selected: _selectedBootMode,
            onSelected: (v) => setState(() => _selectedBootMode = v),
          ),
        ),
        const SizedBox(height: 8),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: <Widget>[
            CupertinoButton.filled(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
              onPressed: _sendBootMode,
              child: Text(_t('写入模式', 'Write Mode')),
            ),
            CupertinoButton(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
              onPressed: () => _sendCmd('SAVE_STATE'),
              child: Text(_t('保存状态', 'Save State')),
            ),
          ],
        ),
        const SizedBox(height: 10),
        CupertinoTextField(
          controller: _customCmdController,
          placeholder: _t('自定义命令', 'Custom CMD'),
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 9),
        ),
        const SizedBox(height: 8),
        CupertinoTextField(
          controller: _customPayloadController,
          placeholder: _t('自定义负载，例如 mode=ON', 'Custom payload, e.g. mode=ON'),
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 9),
        ),
        const SizedBox(height: 8),
        CupertinoButton.filled(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
          onPressed: _sendCustom,
          child: Text(_t('发送', 'Send')),
        ),
      ],
    );
  }

  Widget _cmdBtn(String cmd, {String? text}) {
    return CupertinoButton.filled(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
      onPressed: () => _sendCmd(cmd),
      child: Text(text ?? cmd),
    );
  }

  Widget _buildStatusPanel() => AirGripStatusPanel(
        status: _status,
        connected: _isConnected,
        english: _lang == AppLang.en,
      );

  Widget _buildChart() {
    if (_history.isEmpty) {
      return Center(
        child: Text(_t('等待设备上行数据...', 'Waiting for uplink data...')),
      );
    }

    final t0 = _history.first.seconds;
    final xValues = _history.map((e) => e.seconds - t0).toList(growable: false);
    final yValues = _history.map((e) => e.voltage).toList(growable: false);

    final spots = <FlSpot>[];
    for (var i = 0; i < _history.length; i++) {
      spots.add(FlSpot(xValues[i], yValues[i]));
    }

    final lastX = xValues.last;
    final minX = math.max(0.0, lastX - 30).toDouble();
    final maxX = math.max(30.0, lastX + 1).toDouble();

    final minY = math.min(yValues.reduce(math.min), 1.6) - 0.1;
    var maxY = math.max(yValues.reduce(math.max), 2.2) + 0.1;
    if (maxY - minY < 0.5) {
      maxY = minY + 0.5;
    }

    return ClipRRect(
      borderRadius: BorderRadius.circular(8),
      child: LineChart(
        LineChartData(
          clipData: const FlClipData.all(),
          minX: minX,
          maxX: maxX,
          minY: minY,
          maxY: maxY,
          gridData: const FlGridData(show: true),
          borderData: FlBorderData(
            show: true,
            border: const Border(
              left: BorderSide(color: Color(0xFF9DB7C9)),
              bottom: BorderSide(color: Color(0xFF9DB7C9)),
              top: BorderSide.none,
              right: BorderSide.none,
            ),
          ),
          titlesData: FlTitlesData(
            leftTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 46,
                interval: 0.5,
                getTitlesWidget: (value, _) {
                  return Text(
                    value.toStringAsFixed(1),
                    style:
                        const TextStyle(fontSize: 11, color: Color(0xFF4B5B6A)),
                  );
                },
              ),
            ),
            bottomTitles: AxisTitles(
              sideTitles: SideTitles(
                showTitles: true,
                reservedSize: 26,
                interval: 2,
                getTitlesWidget: (value, _) {
                  if (value > maxX - 0.6) {
                    return const SizedBox.shrink();
                  }
                  return Text(
                    value.toStringAsFixed(0),
                    style:
                        const TextStyle(fontSize: 11, color: Color(0xFF4B5B6A)),
                  );
                },
              ),
            ),
            topTitles:
                const AxisTitles(sideTitles: SideTitles(showTitles: false)),
            rightTitles:
                const AxisTitles(sideTitles: SideTitles(showTitles: false)),
          ),
          extraLinesData: ExtraLinesData(
            horizontalLines: <HorizontalLine>[
              HorizontalLine(
                  y: double.tryParse(_status['attach_on_v'] ?? '') ?? 2.0,
                  color: const Color(0xFF1F9D55),
                  dashArray: <int>[5, 4],
                  strokeWidth: 1.5),
              HorizontalLine(
                  y: double.tryParse(_status['attach_off_v'] ?? '') ?? 1.8,
                  color: const Color(0xFFD94841),
                  dashArray: <int>[5, 4],
                  strokeWidth: 1.5),
            ],
          ),
          lineBarsData: <LineChartBarData>[
            LineChartBarData(
              spots: spots,
              isCurved: false,
              barWidth: 2.3,
              color: const Color(0xFF0B84F3),
              dotData: const FlDotData(show: false),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildLogs() {
    if (_logs.isEmpty) {
      return Center(child: Text(_t('暂无日志', 'No logs yet')));
    }

    return Container(
      decoration: BoxDecoration(
        color: const Color(0xFF0D1B2A),
        borderRadius: BorderRadius.circular(10),
      ),
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
      child: ListView.builder(
        controller: _logScrollController,
        itemCount: _logs.length,
        itemBuilder: (_, index) {
          final log = _logs[index];
          return Text(
            log.format(),
            style: TextStyle(
              color: log.kind.color,
              fontFamily: 'Consolas',
              fontSize: 12,
              height: 1.35,
            ),
          );
        },
      ),
    );
  }
}

class _PanelCard extends StatelessWidget {
  const _PanelCard(
      {required this.title, required this.child, this.expandChild = false});

  final String title;
  final Widget child;
  final bool expandChild;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: const Color(0xFFFFFFFF),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: const Color(0xFFD1E0EA)),
        boxShadow: const <BoxShadow>[
          BoxShadow(
            color: Color(0x150F3D5E),
            offset: Offset(0, 3),
            blurRadius: 8,
          )
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text(title,
              style: const TextStyle(
                  fontSize: 18,
                  fontWeight: FontWeight.w700,
                  color: Color(0xFF123047))),
          const SizedBox(height: 10),
          if (expandChild) Expanded(child: child) else child,
        ],
      ),
    );
  }
}

class _PickerTile extends StatelessWidget {
  const _PickerTile(
      {required this.label, required this.value, required this.onTap});

  final String label;
  final String value;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 10),
        decoration: BoxDecoration(
          color: const Color(0xFFF8FCFF),
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: const Color(0xFFD2E2ED)),
        ),
        child: Row(
          children: <Widget>[
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(label,
                      style: const TextStyle(
                          fontSize: 12, color: Color(0xFF547086))),
                  const SizedBox(height: 2),
                  Text(value,
                      style: const TextStyle(
                          fontSize: 15, fontWeight: FontWeight.w600)),
                ],
              ),
            ),
            const Icon(CupertinoIcons.chevron_down,
                size: 16, color: Color(0xFF547086)),
          ],
        ),
      ),
    );
  }
}

class _StatusLamp extends StatelessWidget {
  const _StatusLamp(
      {required this.label, required this.on, required this.onColor});

  final String label;
  final bool on;
  final Color onColor;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: <Widget>[
        AnimatedContainer(
          duration: const Duration(milliseconds: 180),
          width: 22,
          height: 22,
          decoration: BoxDecoration(
            color: on ? onColor : const Color(0xFFB4BCC6),
            shape: BoxShape.circle,
            boxShadow: on
                ? <BoxShadow>[
                    BoxShadow(
                        color: onColor.withValues(alpha: 0.45),
                        blurRadius: 10,
                        spreadRadius: 2),
                  ]
                : null,
          ),
        ),
        const SizedBox(height: 4),
        Text(label,
            style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
      ],
    );
  }
}

class HistoryPoint {
  const HistoryPoint(this.seconds, this.voltage);

  final double seconds;
  final double voltage;
}

class LogEntry {
  const LogEntry(this.time, this.kind, this.text);

  final DateTime time;
  final LogKind kind;
  final String text;

  String format() {
    final hh = time.hour.toString().padLeft(2, '0');
    final mm = time.minute.toString().padLeft(2, '0');
    final ss = time.second.toString().padLeft(2, '0');
    final mmm = time.millisecond.toString().padLeft(3, '0');
    return '[$hh:$mm:$ss.$mmm] [${kind.label}] $text';
  }
}

enum LogKind {
  tx('TX', Color(0xFFFFD166)),
  rx('RX', Color(0xFF7BDFF2)),
  evt('EVT', Color(0xFF8ECAE6)),
  rsp('RSP', Color(0xFFA8DADC)),
  err('ERR', Color(0xFFFF6B6B)),
  sys('SYS', Color(0xFFCDB4DB));

  const LogKind(this.label, this.color);
  final String label;
  final Color color;
}

class ProtocolCodec {
  static String encodeFrame(
      {required String seq, required String cmd, String payload = ''}) {
    final body = '$seq|$cmd|$payload';
    final crc = crcText(body);
    return '@$body|$crc\n';
  }

  static ParseResult parseFrame(String line) {
    final text = line.trim();
    if (text.isEmpty || !text.startsWith('@')) {
      return ParseResult.error('BAD_PREFIX');
    }

    final parts = text.substring(1).split('|');
    if (parts.length != 4) {
      return ParseResult.error('BAD_FIELDS');
    }

    final seq = parts[0];
    final cmd = parts[1].toUpperCase();
    final payload = parts[2];
    final crc = parts[3].toUpperCase();

    final body = '$seq|$cmd|$payload';
    if (crc != crcText(body)) {
      return ParseResult.error('BAD_CRC');
    }

    return ParseResult.ok(Frame(seq: seq, cmd: cmd, payload: payload));
  }

  static Map<String, String> parseKv(String payload) {
    final result = <String, String>{};
    if (payload.isEmpty) {
      return result;
    }

    final items = payload.split(';');
    for (final raw in items) {
      final item = raw.trim();
      if (item.isEmpty) {
        continue;
      }
      final idx = item.indexOf('=');
      if (idx < 0) {
        result[item.toLowerCase()] = '';
        continue;
      }

      final key = item.substring(0, idx).trim().toLowerCase();
      final value = item.substring(idx + 1).trim();
      result[key] = value;
    }

    return result;
  }

  static int crc16Modbus(List<int> bytes) {
    var crc = 0xFFFF;
    for (final b in bytes) {
      crc ^= b;
      for (var i = 0; i < 8; i++) {
        if ((crc & 0x0001) != 0) {
          crc = (crc >> 1) ^ 0xA001;
        } else {
          crc >>= 1;
        }
      }
    }
    return crc & 0xFFFF;
  }

  static String crcText(String body) {
    final value = crc16Modbus(utf8.encode(body));
    return value.toRadixString(16).toUpperCase().padLeft(4, '0');
  }
}

class Frame {
  const Frame({required this.seq, required this.cmd, required this.payload});

  final String seq;
  final String cmd;
  final String payload;
}

class ParseResult {
  const ParseResult._({required this.ok, this.frame, this.error});

  final bool ok;
  final Frame? frame;
  final String? error;

  factory ParseResult.ok(Frame frame) => ParseResult._(ok: true, frame: frame);

  factory ParseResult.error(String error) =>
      ParseResult._(ok: false, error: error);
}

class AirGripStatusPanel extends StatelessWidget {
  const AirGripStatusPanel(
      {super.key,
      required this.status,
      required this.connected,
      this.english = false});

  final Map<String, String> status;
  final bool connected;
  final bool english;

  String t(String zh, String en) => english ? en : zh;

  @override
  Widget build(BuildContext context) {
    final pumpOn = status['pump'] == '1';
    final attachOn = status['attach'] == '1';
    final stateText = !connected
        ? t('未连接', 'Disconnected')
        : status['pump'] != '0' && status['pump'] != '1'
            ? t('等待状态', 'Waiting for status')
            : pumpOn
                ? (attachOn
                    ? t('吸取-吸到物品', 'Suction - attached')
                    : t('吸取-未吸到物品', 'Suction - free'))
                : t('释放', 'Release');

    final lines = <String>[
      'STATE     : $stateText',
      'GP4       : ${status['valve']} (1=energized)',
      'GP25      : ${status['serial_link']}',
      'FW        : ${status['fw']}',
      'CFG       : ${status['cfg']}',
      'BOOT_MODE : ${status['boot_mode']}',
      'PUMP      : ${pumpOn ? 'ON' : 'OFF'}',
      'ATTACH    : ${attachOn ? 'YES' : 'NO'}',
      'Voltage   : ${status['v']} V',
      'ADC Raw   : ${status['raw']}',
      'Attach >= : ${status['attach_on_v']} V',
      'Detach <= : ${status['attach_off_v']} V',
      'Uptime    : ${status['uptime_ms']} ms',
    ];

    return SingleChildScrollView(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: <Widget>[
              _StatusLamp(
                  label: 'LED1',
                  on: connected && pumpOn,
                  onColor: const Color(0xFFF4A261)),
              const SizedBox(width: 12),
              _StatusLamp(
                  label: 'LED2',
                  on: connected && status['pump'] == '0',
                  onColor: const Color(0xFF0B84F3)),
              const SizedBox(width: 12),
              _StatusLamp(
                  label: 'LED3',
                  on: connected && attachOn,
                  onColor: const Color(0xFF2A9D8F)),
              const SizedBox(width: 12),
              _StatusLamp(
                  label: 'Link',
                  on: connected,
                  onColor: const Color(0xFF0B84F3)),
            ],
          ),
          const SizedBox(height: 10),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(
              color: const Color(0xFFEDF4FA),
              borderRadius: BorderRadius.circular(10),
              border: Border.all(color: const Color(0xFFD1E0EA)),
            ),
            child: Text(
              lines.join('\n'),
              style: const TextStyle(
                fontFamily: 'Consolas',
                fontSize: 13,
                height: 1.5,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
