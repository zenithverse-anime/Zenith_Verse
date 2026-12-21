import 'package:flutter/material.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';
import 'account.dart';
import 'browse.dart';
import 'home.dart';
import 'library.dart';
import 'news.dart';

/// Bottom navigation. Each tab keeps its own scroll position and loaded data while you move around.
class Shell extends StatefulWidget {
  const Shell({super.key});
  @override
  State<Shell> createState() => _ShellState();
}

class _ShellState extends State<Shell> {
  int _i = 0;
  final _pages = const [HomeScreen(), BrowseScreen(), BrowseScreen(moviesOnly: true), NewsScreen(), LibraryScreen(), AccountScreen()];

  @override
  void initState() {
    super.initState();
    Api.authChanged.addListener(_refreshBadge);
    _refreshBadge();
  }

  @override
  void dispose() {
    Api.authChanged.removeListener(_refreshBadge);
    super.dispose();
  }

  Future<void> _refreshBadge() async {
    if (!Api.loggedIn || !Api.alertsOn) {
      Api.unread.value = 0;
      return;
    }
    try {
      await Api.notifications();
    } catch (_) {}
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: _i == 0,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) setState(() => _i = 0);
      },
      child: Scaffold(
        body: SafeArea(bottom: false, child: IndexedStack(index: _i, children: _pages)),
        bottomNavigationBar: FloatingNav(
          index: _i,
          onChanged: (v) => setState(() => _i = v),
          items: const [
            NavItem(Icons.home_outlined, Icons.home_rounded, 'Home'),
            NavItem(Icons.tv_outlined, Icons.tv_rounded, 'Anime'),
            NavItem(Icons.local_movies_outlined, Icons.local_movies_rounded, 'Movies'),
            NavItem(Icons.newspaper_outlined, Icons.newspaper_rounded, 'News'),
            NavItem(Icons.bookmark_border_rounded, Icons.bookmark_rounded, 'My list'),
            NavItem(Icons.person_outline_rounded, Icons.person_rounded, 'Profile'),
          ],
        ),
      ),
    );
  }
}

class NavItem {
  final IconData icon, selected;
  final String label; // read aloud by screen readers and shown as a tooltip; never drawn as text
  const NavItem(this.icon, this.selected, this.label);
}

/// Icon-only bar that floats above the bottom edge: rounded, inset from the sides, with an animated round highlight on the active tab.
class FloatingNav extends StatelessWidget {
  final int index;
  final ValueChanged<int> onChanged;
  final List<NavItem> items;
  const FloatingNav({super.key, required this.index, required this.onChanged, required this.items});

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return SafeArea(
      top: false,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(14, 6, 14, 10),
        child: Center(
          heightFactor: 1,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 520),
            child: Container(
              height: 66,
              decoration: BoxDecoration(
                color: p.panel,
                borderRadius: BorderRadius.circular(33),
                border: Border.all(color: p.line),
                boxShadow: [BoxShadow(color: Colors.black.withValues(alpha: Theme.of(context).brightness == Brightness.dark ? 0.45 : 0.12), blurRadius: 18, offset: const Offset(0, 6))],
              ),
              child: Row(children: [
                for (var i = 0; i < items.length; i++)
                  Expanded(
                    child: Semantics(
                      button: true,
                      selected: i == index,
                      label: items[i].label,
                      child: Tooltip(
                        message: items[i].label,
                        child: InkResponse(
                          onTap: () => onChanged(i),
                          radius: 30,
                          child: Center(
                            child: AnimatedContainer(
                              duration: const Duration(milliseconds: 220),
                              curve: Curves.easeOutCubic,
                              width: i == index ? 52 : 44,
                              height: i == index ? 46 : 44,
                              decoration: BoxDecoration(color: i == index ? p.btn : Colors.transparent, borderRadius: BorderRadius.circular(23)),
                              child: AnimatedSwitcher(
                                duration: const Duration(milliseconds: 180),
                                child: Icon(i == index ? items[i].selected : items[i].icon, key: ValueKey(i == index), size: 25, color: i == index ? p.btnInk : p.muted),
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
              ]),
            ),
          ),
        ),
      ),
    );
  }
}
