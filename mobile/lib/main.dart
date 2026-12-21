import 'package:flutter/material.dart';

import 'api.dart';
import 'screens/shell.dart';
import 'theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await Api.init();
  runApp(const ZenithApp());
}

class ZenithApp extends StatelessWidget {
  const ZenithApp({super.key});

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<ThemeMode>(
      valueListenable: Api.themeMode,
      builder: (context, mode, _) => MaterialApp(
        title: 'Zenith Verse',
        debugShowCheckedModeBanner: false,
        themeMode: mode,
        theme: buildTheme(Brightness.light),
        darkTheme: buildTheme(Brightness.dark),
        home: const LaunchGate(),
      ),
    );
  }
}

/// Opens with the cat logo and name fading in; the app loads underneath and is revealed as the splash fades away.
class LaunchGate extends StatefulWidget {
  const LaunchGate({super.key});
  @override
  State<LaunchGate> createState() => _LaunchGateState();
}

class _LaunchGateState extends State<LaunchGate> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 1500))..forward();
  bool _gone = false;

  @override
  void initState() {
    super.initState();
    Future.delayed(const Duration(milliseconds: 1600), () {
      if (mounted) setState(() => _gone = true);
    });
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Stack(children: [
      const Shell(),
      IgnorePointer(
        ignoring: _gone,
        child: AnimatedOpacity(
          opacity: _gone ? 0 : 1,
          duration: const Duration(milliseconds: 450),
          curve: Curves.easeInOut,
          child: Container(
            color: p.bg,
            alignment: Alignment.center,
            child: AnimatedBuilder(
              animation: _c,
              builder: (_, __) {
                final t = Curves.easeOutBack.transform((_c.value / 0.6).clamp(0.0, 1.0));
                final fade = Curves.easeOut.transform((_c.value / 0.5).clamp(0.0, 1.0));
                final title = Curves.easeOut.transform(((_c.value - 0.3) / 0.5).clamp(0.0, 1.0));
                return Column(mainAxisSize: MainAxisSize.min, children: [
                  Opacity(opacity: fade, child: Transform.scale(scale: 0.6 + 0.4 * t, child: const CatMark(size: 96))),
                  const SizedBox(height: 18),
                  Opacity(opacity: title, child: Transform.translate(offset: Offset(0, 10 * (1 - title)), child: Text('Zenith Verse', style: serif.copyWith(fontSize: 30, color: p.ink)))),
                  const SizedBox(height: 6),
                  Opacity(opacity: title, child: Text('Discover. Track. Review.', style: TextStyle(color: p.muted, letterSpacing: 1.2))),
                ]);
              },
            ),
          ),
        ),
      ),
    ]);
  }
}
