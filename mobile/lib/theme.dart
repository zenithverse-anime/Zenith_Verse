import 'package:flutter/material.dart';

/// Same palette as the website: warm paper in light mode, near-black in dark mode.
class Pal {
  final Color bg, panel, ink, ink2, muted, line, soft, btn, btnInk, gold;
  const Pal(this.bg, this.panel, this.ink, this.ink2, this.muted, this.line, this.soft, this.btn, this.btnInk, this.gold);

  static const light = Pal(Color(0xFFF3F2EE), Color(0xFFFFFFFF), Color(0xFF16150F), Color(0xFF5B5952), Color(0xFF6C6A62),
      Color(0xFFE2DFD6), Color(0xFFEBE9E2), Color(0xFF111111), Color(0xFFFFFFFF), Color(0xFFA15C07));
  static const dark = Pal(Color(0xFF0F0F0E), Color(0xFF1B1B19), Color(0xFFF1EFE8), Color(0xFFB9B6AB), Color(0xFF9A978C),
      Color(0xFF2B2B28), Color(0xFF242422), Color(0xFFF1EFE8), Color(0xFF111111), Color(0xFFE9B457));

  static Pal of(BuildContext c) => Theme.of(c).brightness == Brightness.dark ? dark : light;
}

const serif = TextStyle(fontFamily: 'serif', fontFamilyFallback: ['Georgia', 'Times New Roman'], fontWeight: FontWeight.w700);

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
      backgroundColor: p.panel,
      indicatorColor: p.btn,
      height: 68,
      labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
      iconTheme: WidgetStateProperty.resolveWith((s) => IconThemeData(color: s.contains(WidgetState.selected) ? p.btnInk : p.muted)),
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
      side: BorderSide(color: p.line),
      shape: const StadiumBorder(),
      labelStyle: TextStyle(color: p.ink, fontWeight: FontWeight.w600),
      secondaryLabelStyle: TextStyle(color: p.btnInk, fontWeight: FontWeight.w600),
      checkmarkColor: p.btnInk,
    ),
    pageTransitionsTheme: const PageTransitionsTheme(builders: {
      TargetPlatform.android: ZoomPageTransitionsBuilder(),
      TargetPlatform.iOS: CupertinoPageTransitionsBuilder(),
    }),
  );
}
