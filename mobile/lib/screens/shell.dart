import 'package:flutter/material.dart';

import '../api.dart';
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
        bottomNavigationBar: NavigationBar(
          selectedIndex: _i,
          onDestinationSelected: (v) => setState(() => _i = v),
          destinations: const [
            NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home_rounded), label: 'Home', tooltip: 'Home'),
            NavigationDestination(icon: Icon(Icons.tv_outlined), selectedIcon: Icon(Icons.tv_rounded), label: 'Anime', tooltip: 'Anime'),
            NavigationDestination(icon: Icon(Icons.local_movies_outlined), selectedIcon: Icon(Icons.local_movies_rounded), label: 'Movies', tooltip: 'Movies'),
            NavigationDestination(icon: Icon(Icons.newspaper_outlined), selectedIcon: Icon(Icons.newspaper_rounded), label: 'News', tooltip: 'News'),
            NavigationDestination(icon: Icon(Icons.bookmark_border_rounded), selectedIcon: Icon(Icons.bookmark_rounded), label: 'My list', tooltip: 'My list'),
            NavigationDestination(icon: Icon(Icons.person_outline_rounded), selectedIcon: Icon(Icons.person_rounded), label: 'Profile', tooltip: 'Profile'),
          ],
        ),
      ),
    );
  }
}
