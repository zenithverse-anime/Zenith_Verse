import 'package:flutter/material.dart';

import '../api.dart';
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
  final _pages = const [HomeScreen(), BrowseScreen(), NewsScreen(), LibraryScreen(), AccountScreen()];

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
        extendBody: false,
        bottomNavigationBar: SafeArea(
          top: false,
          child: Container(
            margin: const EdgeInsets.fromLTRB(12, 0, 12, 8),
            decoration: BoxDecoration(color: Theme.of(context).brightness == Brightness.dark ? const Color(0xFF181818) : const Color(0xFFF2F2F2), borderRadius: BorderRadius.circular(36), border: Border.all(color: Theme.of(context).dividerColor)),
            child: ClipRRect(borderRadius: BorderRadius.circular(36), child: NavigationBar(
          selectedIndex: _i,
          onDestinationSelected: (v) => setState(() => _i = v),
          destinations: const [
            NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home_rounded), label: 'Home'),
            NavigationDestination(icon: Icon(Icons.movie_outlined), selectedIcon: Icon(Icons.movie_rounded), label: 'Anime'),
            NavigationDestination(icon: Icon(Icons.newspaper_outlined), selectedIcon: Icon(Icons.newspaper_rounded), label: 'News'),
            NavigationDestination(icon: Icon(Icons.bookmark_border_rounded), selectedIcon: Icon(Icons.bookmark_rounded), label: 'My List'),
            NavigationDestination(icon: Icon(Icons.person_outline_rounded), selectedIcon: Icon(Icons.person_rounded), label: 'Me'),
          ],
        )))),
      ),
    );
  }
}
