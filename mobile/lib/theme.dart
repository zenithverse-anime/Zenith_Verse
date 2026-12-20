import 'package:flutter/material.dart';

/// Same palette as the website: warm paper in light mode, near-black in dark mode.
class Pal {
  final Color bg, panel, ink, ink2, muted, line, soft, btn, btnInk, gold;
  const Pal(this.bg, this.panel, this.ink, this.ink2, this.muted, this.line, this.soft, this.btn, this.btnInk, this.gold);

  // Colour values follow the BitChord reference: true black / white, iOS-style greys, one red accent (#FA2D48).
  static const light = Pal(Color(0xFFFFFFFF), Color(0xFFF2F2F7), Color(0xFF000000), Color(0xFF3A3A3C), Color(0xFF6E6E73),
      Color(0xFFE5E5EA), Color(0xFFF7F7F9), Color(0xFF000000), Color(0xFFFFFFFF), Color(0xFFA15C07));
  static const dark = Pal(Color(0xFF000000), Color(0xFF1C1C1E), Color(0xFFFFFFFF), Color(0xFFD1D1D6), Color(0xFF8E8E93),
      Color(0xFF2C2C2E), Color(0xFF0D0D0F), Color(0xFFFFFFFF), Color(0xFF000000), Color(0xFFE9B457));
  static const accent = Color(0xFFFA2D48);

  static Pal of(BuildContext c) => Theme.of(c).brightness == Brightness.dark ? dark : light;
}

/// Headline style (kept under the old name): bold clean sans-serif.
const serif = TextStyle(fontWeight: FontWeight.w700, letterSpacing: -0.4);

ThemeData buildTheme(Brightness b) {
  final p = b == Brightness.dark ? Pal.dark : Pal.light;
  final scheme = ColorScheme.fromSeed(seedColor: p.btn, brightness: b).copyWith(
    primary: p.btn,
    onPrimary: p.btnInk,
    surface: p.bg,
    onSurface: p.ink,
  );
  return ThemeData(
    useMaterial3: true,
    brightness: b,
    colorScheme: scheme,
    scaffoldBackgroundColor: p.bg,
    canvasColor: p.bg,
    dividerColor: p.line,
    appBarTheme: AppBarTheme(
      backgroundColor: p.bg,
      foregroundColor: p.ink,
      elevation: 0,
      scrolledUnderElevation: 0,
      centerTitle: false,
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: Colors.transparent,
      elevation: 0,
      indicatorColor: b == Brightness.dark ? const Color(0xFF3A3A3A) : const Color(0xFFDADADA),
      height: 72,
      labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
      iconTheme: WidgetStateProperty.resolveWith((s) => IconThemeData(color: s.contains(WidgetState.selected) ? p.ink : p.muted)),
      labelTextStyle: WidgetStateProperty.resolveWith((s) =>
          TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: s.contains(WidgetState.selected) ? p.ink : p.muted)),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
          backgroundColor: p.btn, foregroundColor: p.btnInk, minimumSize: const Size(48, 48), shape: const StadiumBorder()),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
          foregroundColor: p.ink, side: BorderSide(color: p.line), minimumSize: const Size(48, 48), shape: const StadiumBorder()),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: p.panel,
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: BorderSide(color: p.line)),
      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: BorderSide(color: p.line)),
      focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: BorderSide(color: p.ink, width: 1.6)),
    ),
    chipTheme: ChipThemeData(
      backgroundColor: p.panel,
      selectedColor: p.btn,
      side: BorderSide.none,
      shape: const StadiumBorder(),
      labelStyle: TextStyle(color: p.ink, fontWeight: FontWeight.w600),
      secondaryLabelStyle: TextStyle(color: p.btnInk, fontWeight: FontWeight.w600),
      checkmarkColor: p.btnInk,
    ),
    pageTransitionsTheme: const PageTransitionsTheme(builders: {TargetPlatform.android: ZoomPageTransitionsBuilder()}),
  );
}

/// The Zenith Verse black cat. Black in light mode, cream with a thin outline in dark mode; gold eyes.
class CatMark extends StatelessWidget {
  final double size;
  const CatMark({super.key, this.size = 36});

  @override
  Widget build(BuildContext context) =>
      CustomPaint(size: Size.square(size), painter: _CatPainter(Theme.of(context).brightness == Brightness.dark));
}

class _CatPainter extends CustomPainter {
  final bool dark;
  _CatPainter(this.dark);

  static const _pts = [
    [3.6, 2.8], [8.8, 6.2], [10.5, 6.6], [13.5, 6.6], [15.2, 6.2], [20.4, 2.8], [20.8, 6.0], [20.1, 9.9], [21.7, 14.6],
    [19.5, 18.5], [15.8, 20.6], [12.0, 21.2], [8.2, 20.6], [4.5, 18.5], [2.3, 14.6], [3.9, 9.9], [3.2, 6.0],
  ];

  @override
  void paint(Canvas canvas, Size size) {
    final k = size.width / 24.0;
    final path = Path()..moveTo(_pts[0][0] * k, _pts[0][1] * k);
    for (final q in _pts.skip(1)) {
      path.lineTo(q[0] * k, q[1] * k);
    }
    path.close();
    canvas.drawPath(path, Paint()..color = dark ? const Color(0xFF1B1B19) : const Color(0xFF111111));
    canvas.drawPath(
        path,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeJoin = StrokeJoin.round
          ..strokeWidth = 1.4 * k
          ..color = dark ? const Color(0xFFF1EFE8) : const Color(0xFF111111));
    final eye = Paint()..color = const Color(0xFFE9B457);
    final slit = Paint()..color = const Color(0xFF111111);
    for (final cx in [8.7, 15.3]) {
      canvas.drawOval(Rect.fromCenter(center: Offset(cx * k, 13 * k), width: 3.0 * k, height: 3.6 * k), eye);
      canvas.drawRRect(RRect.fromRectAndRadius(Rect.fromCenter(center: Offset(cx * k, 13 * k), width: 0.8 * k, height: 2.4 * k), Radius.circular(0.4 * k)), slit);
    }
    final nose = Path()
      ..moveTo(11 * k, 16.2 * k)
      ..lineTo(13 * k, 16.2 * k)
      ..lineTo(12 * k, 17.3 * k)
      ..close();
    canvas.drawPath(nose, Paint()..color = const Color(0xFFD68C96));
  }

  @override
  bool shouldRepaint(covariant _CatPainter old) => old.dark != dark;
}
