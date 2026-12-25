import 'dart:math';

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/app_theme.dart';
import 'package:qr_flutter/qr_flutter.dart';

double contrast(Color a, Color b) {
  final x = a.computeLuminance(), y = b.computeLuminance();
  return (max(x, y) + 0.05) / (min(x, y) + 0.05);
}

String hex(Color color) =>
    color.toARGB32().toRadixString(16).padLeft(8, '0').toUpperCase();

/// What is painted behind [element], or null if nothing below the window is.
Color? backgroundOf(Element element) {
  final layers = <Color>[];
  // Nothing below an opaque colour shows.
  bool add(Color? color) {
    if (color == null || color.a == 0) return true;
    layers.add(color);
    return color.a < 1;
  }

  element.visitAncestorElements((ancestor) {
    final widget = ancestor.widget;
    var more = true;
    if (widget is DecoratedBox && widget.decoration is BoxDecoration) {
      more = add((widget.decoration as BoxDecoration).color);
    } else if (widget is DecoratedBox && widget.decoration is ShapeDecoration) {
      more = add((widget.decoration as ShapeDecoration).color);
    } else if (widget is ColoredBox) {
      more = add(widget.color);
    } else if (widget is PhysicalModel) {
      more = add(widget.color);
    } else if (widget is PhysicalShape) {
      more = add(widget.color);
    } else if (widget is Ink && widget.decoration is BoxDecoration) {
      more = add((widget.decoration as BoxDecoration).color);
    } else if (widget is InputDecorator && widget.decoration.filled == true) {
      more = add(
        widget.decoration.fillColor ??
            Theme.of(ancestor).colorScheme.surfaceContainerHighest,
      );
    }
    return more;
  });
  if (layers.isEmpty || layers.last.a < 1) return null;
  return layers.reversed.reduce((below, above) => Color.alphaBlend(above, below));
}

bool _isDisabled(Element element) {
  var disabled = false;
  element.visitAncestorElements((ancestor) {
    final widget = ancestor.widget;
    disabled =
        widget is ButtonStyleButton && !widget.enabled ||
        widget is IconButton && widget.onPressed == null ||
        widget is ListTile && !widget.enabled ||
        widget is InputDecorator && !widget.decoration.enabled ||
        widget is DropdownButton &&
            (widget.onChanged == null || (widget.items?.isEmpty ?? true)) ||
        widget is RawChip && !widget.isEnabled ||
        widget is Opacity && widget.opacity < 1;
    return !disabled;
  });
  return disabled;
}

bool _isInButton(Element element) {
  var found = false;
  element.visitAncestorElements((ancestor) {
    found = ancestor.widget is ButtonStyleButton;
    return !found;
  });
  return found;
}

class ThemeAudit {
  /// Texts and icons that cannot be read well, each with where it is.
  final List<String> unreadable = [];

  /// Large areas and cards that are light, but not buttons. There are none in the dark theme.
  final List<String> lightSurfaces = [];

  int texts = 0;

  /// Every colour in use, to compare one theme with the other.
  final Set<String> backgrounds = {}, foregrounds = {};
}

/// Looks at everything that is built now. Codes are left out: they are always
/// black on white.
ThemeAudit auditTheme() {
  final audit = ThemeAudit();
  void visit(Element element) {
    final widget = element.widget;
    if (widget is QrImageView) return;
    if (widget is Offstage && widget.offstage) return;
    final color = switch (widget) {
      PhysicalModel() => widget.color,
      PhysicalShape() => widget.color,
      ColoredBox() => widget.color,
      DecoratedBox(decoration: BoxDecoration(:final color?)) => color,
      InputDecorator(decoration: InputDecoration(filled: true, :final fillColor?)) =>
        fillColor,
      _ => null,
    };
    if (color != null && color.a == 1) {
      audit.backgrounds.add(hex(color));
      final box = element.renderObject;
      if (color.computeLuminance() > 0.4 &&
          color != AppColors.gold &&
          !_isInButton(element) &&
          box is RenderBox &&
          box.hasSize &&
          box.size.width > 60 &&
          box.size.height > 24) {
        audit.lightSurfaces.add('${widget.runtimeType} ${hex(color)} ${box.size}');
      }
    }
    if (widget is RichText) _auditText(element, widget, audit);
    element.visitChildren(visit);
  }

  WidgetsBinding.instance.rootElement?.visitChildren(visit);
  return audit;
}

void _auditText(Element element, RichText widget, ThemeAudit audit) {
  final box = element.renderObject;
  if (box is! RenderParagraph || !box.hasSize || _isDisabled(element)) return;
  final background = backgroundOf(element);
  if (background == null) return;
  void span(InlineSpan part, TextStyle? inherited) {
    if (part is! TextSpan) return;
    final style = inherited?.merge(part.style) ?? part.style;
    final text = part.text?.trim() ?? '';
    final color = style?.color;
    if (text.isNotEmpty && color != null && color.a > 0) {
      final icon = style!.fontFamily?.contains('MaterialIcons') ?? false;
      final size = style.fontSize ?? 14;
      final bold = (style.fontWeight ?? FontWeight.normal).value >= 700;
      final large = icon || size >= 24 || size >= 18.5 && bold;
      final ratio = contrast(Color.alphaBlend(color, background), background);
      audit.texts++;
      audit.foregrounds.add(hex(color));
      if (ratio < (large ? 3 : 4.5)) {
        final label = icon
            ? 'icon ${text.runes.first.toRadixString(16)}'
            : text.substring(0, min(40, text.length));
        audit.unreadable.add(
          '$label: ${hex(color)} on ${hex(background)} = '
          '${ratio.toStringAsFixed(2)}',
        );
      }
    }
    for (final child in part.children ?? const <InlineSpan>[]) {
      span(child, style);
    }
  }

  span(widget.text, null);
}

/// The app's two themes around [home], switched by the user's choice.
Widget themedApp(Widget home) => ValueListenableBuilder(
  valueListenable: ThemeChoice.mode,
  builder: (_, mode, _) => MaterialApp(
    theme: AppTheme.light,
    darkTheme: AppTheme.dark,
    themeMode: mode,
    home: home,
  ),
);

void expectReadable(ThemeAudit audit, String where) =>
    expect(audit.unreadable, isEmpty, reason: where);
