import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Every colour of the app by its role, for the light and the dark theme.
///
/// Screens read them with `context.colors`, so that they change with the theme.
/// Codes that are scanned stay black on white, and printed receipts do not use
/// the theme at all.
@immutable
class AppColors extends ThemeExtension<AppColors> {
  const AppColors({
    required this.background,
    required this.surface,
    required this.field,
    required this.readOnlyField,
    required this.border,
    required this.bar,
    required this.brand,
    required this.brandOutline,
    required this.goldInk,
    required this.ink,
    required this.muted,
    required this.faint,
    required this.neutral,
    required this.success,
    required this.warning,
    required this.danger,
    required this.info,
    required this.accent,
    required this.brandGreen,
    required this.notice,
    required this.onNotice,
    required this.selected,
    required this.infoSurface,
    required this.successSurface,
    required this.dangerSurface,
    required this.dangerFill,
    required this.greenFill,
    required this.blueFill,
  });

  /// The brand's gold and what is written on it, in both themes.
  static const gold = Color(0xFFFFB900);
  static const onGold = Color(0xFF001329);

  /// Errors on the sign-in screens, which are dark in both themes.
  static const onBrandDanger = Color(0xFFFF9490);

  static const light = AppColors(
    background: Color(0xFFF8F9FB),
    surface: Colors.white,
    field: Colors.white,
    readOnlyField: Color(0xFFEAEFF5),
    border: Color(0xFFDCE2EB),
    bar: Color(0xFF001329),
    brand: Color(0xFF001226),
    brandOutline: Color(0xFF405065),
    goldInk: Color(0xFF9A6A00),
    ink: Color(0xFF001329),
    muted: Color(0xFF5F6670),
    faint: Color(0xFF8A9099),
    neutral: Color(0xFF546E7A),
    success: Color(0xFF2E7D32),
    warning: Color(0xFFA84300),
    danger: Color(0xFFC62828),
    info: Color(0xFF1565C0),
    accent: Color(0xFF673AB7),
    brandGreen: Color(0xFF00643D),
    notice: Color(0xFFFFF3D6),
    onNotice: Color(0xFF785000),
    selected: Color(0xFFFFE7A0),
    infoSurface: Color(0xFFEAF2FF),
    successSurface: Color(0xFFE3F5EA),
    dangerSurface: Color(0xFFFDECEA),
    dangerFill: Color(0xFFC62828),
    greenFill: Color(0xFF00643D),
    blueFill: Color(0xFF1955B5),
  );

  static const dark = AppColors(
    background: Color(0xFF0B1420),
    surface: Color(0xFF152235),
    field: Color(0xFF1B2A40),
    readOnlyField: Color(0xFF111C2C),
    border: Color(0xFF3A4B63),
    bar: Color(0xFF1E3048),
    brand: Color(0xFF070D16),
    brandOutline: Color(0xFF4A5C75),
    goldInk: gold,
    ink: Color(0xFFE3EAF4),
    muted: Color(0xFFAAB5C4),
    faint: Color(0xFF7F8B9C),
    neutral: Color(0xFF9FB3C2),
    success: Color(0xFF7BD389),
    warning: Color(0xFFFFB267),
    danger: Color(0xFFFF9490),
    info: Color(0xFF8DBBFF),
    accent: Color(0xFFC3A6FF),
    brandGreen: Color(0xFF63D3A0),
    notice: Color(0xFF3A2F14),
    onNotice: Color(0xFFFFD98A),
    selected: Color(0xFF5C4712),
    infoSurface: Color(0xFF172C4A),
    successSurface: Color(0xFF143524),
    dangerSurface: Color(0xFF45201F),
    dangerFill: Color(0xFFB3302E),
    greenFill: Color(0xFF0B5C3C),
    blueFill: Color(0xFF1F4F9C),
  );

  /// Behind cards, and cards themselves.
  final Color background, surface;

  /// Text fields: editable, and only shown.
  final Color field, readOnlyField;
  final Color border;

  /// Title bars and filled buttons, with white or [gold] on them.
  final Color bar;

  /// The sign-in screens, which carry the brand in both themes.
  final Color brand, brandOutline;

  /// Gold icons on the background or on a card.
  final Color goldInk;

  /// Titles and icons, explanations, and what is disabled.
  final Color ink, muted, faint;

  /// Text and icons that say how something stands.
  final Color neutral, success, warning, danger, info, accent, brandGreen;

  /// Tinted cards. Text on them is the usual one or [onNotice].
  final Color notice, onNotice, selected;
  final Color infoSurface, successSurface, dangerSurface;

  /// Strong areas with white text on them.
  final Color dangerFill, greenFill, blueFill;

  /// The screens never change single colours.
  @override
  AppColors copyWith() => this;

  @override
  AppColors lerp(AppColors? other, double t) {
    if (other == null || identical(this, other)) return this;
    Color mix(Color a, Color b) => Color.lerp(a, b, t)!;
    return AppColors(
      background: mix(background, other.background),
      surface: mix(surface, other.surface),
      field: mix(field, other.field),
      readOnlyField: mix(readOnlyField, other.readOnlyField),
      border: mix(border, other.border),
      bar: mix(bar, other.bar),
      brand: mix(brand, other.brand),
      brandOutline: mix(brandOutline, other.brandOutline),
      goldInk: mix(goldInk, other.goldInk),
      ink: mix(ink, other.ink),
      muted: mix(muted, other.muted),
      faint: mix(faint, other.faint),
      neutral: mix(neutral, other.neutral),
      success: mix(success, other.success),
      warning: mix(warning, other.warning),
      danger: mix(danger, other.danger),
      info: mix(info, other.info),
      accent: mix(accent, other.accent),
      brandGreen: mix(brandGreen, other.brandGreen),
      notice: mix(notice, other.notice),
      onNotice: mix(onNotice, other.onNotice),
      selected: mix(selected, other.selected),
      infoSurface: mix(infoSurface, other.infoSurface),
      successSurface: mix(successSurface, other.successSurface),
      dangerSurface: mix(dangerSurface, other.dangerSurface),
      dangerFill: mix(dangerFill, other.dangerFill),
      greenFill: mix(greenFill, other.greenFill),
      blueFill: mix(blueFill, other.blueFill),
    );
  }
}

extension AppColorsOfContext on BuildContext {
  AppColors get colors =>
      Theme.of(this).extension<AppColors>() ?? AppColors.light;
}

abstract final class AppTheme {
  static final light = ThemeData(
    useMaterial3: true,
    fontFamily: 'Roboto',
    extensions: const [AppColors.light],
  );

  /// Dialogs, menus, date pickers and whatever names no colour of its own.
  static final dark = ThemeData(
    useMaterial3: true,
    fontFamily: 'Roboto',
    colorScheme:
        ColorScheme.fromSeed(
          seedColor: const Color(0xFF3D6DB5),
          brightness: Brightness.dark,
        ).copyWith(
          surface: AppColors.dark.background,
          onSurface: AppColors.dark.ink,
          onSurfaceVariant: AppColors.dark.muted,
          surfaceContainerLowest: AppColors.dark.background,
          surfaceContainerLow: AppColors.dark.surface,
          surfaceContainer: AppColors.dark.surface,
          surfaceContainerHigh: AppColors.dark.field,
          surfaceContainerHighest: AppColors.dark.bar,
          inverseSurface: const Color(0xFF2A3D58),
          onInverseSurface: AppColors.dark.ink,
          error: AppColors.dark.danger,
        ),
    extensions: const [AppColors.dark],
  );
}

/// The theme that the user chose, kept on this device.
abstract final class ThemeChoice {
  static const _key = 'app_theme';

  static final mode = ValueNotifier(ThemeMode.light);

  /// Before the first frame, so that the app never flashes in the other theme.
  static Future<void> load() async {
    try {
      final saved = (await SharedPreferences.getInstance()).getString(_key);
      mode.value = saved == 'dark' ? ThemeMode.dark : ThemeMode.light;
    } catch (_) {
      // The app must start all the same.
      mode.value = ThemeMode.light;
    }
  }

  /// Applies at once. False if this device could not keep the choice.
  static Future<bool> choose(ThemeMode chosen) async {
    mode.value = chosen;
    try {
      return await (await SharedPreferences.getInstance()).setString(
        _key,
        chosen == ThemeMode.dark ? 'dark' : 'light',
      );
    } catch (_) {
      return false;
    }
  }
}
