import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/cupertino.dart';

import 'package:uav_airgrip_host/main.dart';

void main() {
  for (final size in [const Size(1440, 1000), const Size(800, 600)]) {
    testWidgets('App layout $size', (WidgetTester tester) async {
      await tester.binding.setSurfaceSize(size);
      addTearDown(() => tester.binding.setSurfaceSize(null));
      await tester.pumpWidget(const AirGripHostApp());
      expect(find.textContaining('RP2040'), findsWidgets);
      expect(find.text('吸取'), findsOneWidget);
      expect(find.text('释放'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('All three states and independent attach indicator',
      (tester) async {
    for (final sample in [
      ['1', '0', '0', '吸取-未吸到物品'],
      ['1', '1', '0', '吸取-吸到物品'],
      ['0', '1', '1', '释放'],
    ]) {
      await tester.pumpWidget(CupertinoApp(
          home: AirGripStatusPanel(
        connected: true,
        status: {'pump': sample[0], 'attach': sample[1], 'valve': sample[2]},
      )));
      expect(find.textContaining('STATE     : ${sample[3]}'), findsOneWidget);
      expect(find.textContaining('GP4       : ${sample[2]}'), findsOneWidget);
      expect(
          find.textContaining('ATTACH    : ${sample[1] == '1' ? 'YES' : 'NO'}'),
          findsOneWidget);
      expect(tester.takeException(), isNull);
    }
    await tester.pumpWidget(const CupertinoApp(
        home: AirGripStatusPanel(
      connected: false,
      status: {'pump': '1', 'attach': '1'},
    )));
    expect(find.textContaining('STATE     : 未连接'), findsOneWidget);
  });
}
