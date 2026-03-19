import 'package:flutter_test/flutter_test.dart';

import 'package:uav_airgrip_host/main.dart';

void main() {
  testWidgets('App smoke test', (WidgetTester tester) async {
    await tester.pumpWidget(const AirGripHostApp());
    expect(find.textContaining('RP2040'), findsWidgets);
  });
}
