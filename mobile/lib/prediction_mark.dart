import 'package:flutter/material.dart';

import 'app_theme.dart';

/// The expected direction of a rate: a green triangle when it rises, a red one
/// upside down when it falls, and a yellow dash when it stays.
class PredictionMark extends StatelessWidget {
  const PredictionMark(this.direction, {super.key});

  final String direction; // up, down, stable

  @override
  Widget build(BuildContext context) {
    final (label, color) = switch (direction) {
      'up' => ('ارتفاع', context.colors.success),
      'down' => ('انخفاض', context.colors.danger),
      _ => ('استقرار', AppColors.gold),
    };
    return Semantics(
      label: label,
      child: Center(
        child: CustomPaint(
          size: const Size(18, 15),
          painter: _MarkPainter(direction, color),
        ),
      ),
    );
  }
}

class _MarkPainter extends CustomPainter {
  const _MarkPainter(this.direction, this.color);

  final String direction;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()..color = color;
    if (direction != 'up' && direction != 'down') {
      canvas.drawRRect(
        RRect.fromRectAndRadius(
          Rect.fromCenter(
            center: size.center(Offset.zero),
            width: size.width,
            height: 4,
          ),
          const Radius.circular(2),
        ),
        paint,
      );
      return;
    }
    final (tip, base) = direction == 'up' ? (0.0, size.height) : (size.height, 0.0);
    canvas.drawPath(
      Path()
        ..moveTo(size.width / 2, tip)
        ..lineTo(size.width, base)
        ..lineTo(0, base)
        ..close(),
      paint,
    );
  }

  @override
  bool shouldRepaint(_MarkPainter old) =>
      old.direction != direction || old.color != color;
}
