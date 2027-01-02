import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/app_theme.dart';
import 'package:mobile/prediction_mark.dart';

void main() {
  for (final (direction, color, points, empty) in [
    // Near the top corner only the upside-down triangle is filled.
    ('up', AppColors.light.success, const Offset(2, 14), const Offset(2, 1)),
    ('down', AppColors.light.danger, const Offset(2, 1), const Offset(2, 14)),
  ]) {
    testWidgets('$direction is a triangle', (tester) async {
      await tester.pumpWidget(MaterialApp(home: PredictionMark(direction)));
      expect(
        find.descendant(
          of: find.byType(PredictionMark),
          matching: find.byType(CustomPaint),
        ),
        paints..path(color: color, includes: [points], excludes: [empty]),
      );
    });
  }

  testWidgets('stable is a yellow dash', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: PredictionMark('stable')));
    expect(
      find.descendant(
        of: find.byType(PredictionMark),
        matching: find.byType(CustomPaint),
      ),
      paints..rrect(color: AppColors.gold),
    );
  });
}
