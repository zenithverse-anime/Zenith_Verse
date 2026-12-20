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
  bool _miniHidden = false;
  int? _miniShownFor;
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
        extendBody: true,
        bottomNavigationBar: SafeArea(
          top: false,
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            ValueListenableBuilder<List<Map<String, dynamic>>>(
              valueListenable: Api.recent,
              builder: (c, list, _) {
                if (list.isEmpty) return const SizedBox.shrink();
                final e = list.first;
                if (_miniShownFor != e['id']) {
                  _miniShownFor = e['id'] as int; // a newly viewed anime brings the bar back
                  _miniHidden = false;
                }
                if (_miniHidden) return const SizedBox.shrink();
                final pal = Pal.of(c);
                return Padding(
                  padding: const EdgeInsets.fromLTRB(12, 0, 12, 8),
                  child: Glass(
                    radius: 32,
                    blur: 26,
                    tint: 0.55,
                    padding: const EdgeInsets.fromLTRB(8, 8, 4, 8),
                    child: InkWell(
                      onTap: () => openAnime(c, e['id'] as int, title: e['title'] as String?),
                      child: Row(children: [
                        NetImage((e['image'] ?? '') as String, width: 44, height: 44, radius: 22),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
                            Text((e['title'] ?? '') as String, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: pal.ink, fontWeight: FontWeight.w700, fontSize: 15)),
                            Text('Continue where you left off', maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: pal.muted, fontSize: 12.5)),
                          ]),
                        ),
                        IconButton(tooltip: 'Open', icon: Icon(Icons.play_arrow_rounded, color: pal.ink, size: 30), onPressed: () => openAnime(c, e['id'] as int, title: e['title'] as String?)),
                        IconButton(tooltip: 'Hide', icon: Icon(Icons.close_rounded, color: pal.muted), onPressed: () => setState(() => _miniHidden = true)),
                      ]),
                    ),
                  ),
                );
              },
            ),
            Padding(
            padding: const EdgeInsets.fromLTRB(12, 0, 12, 8),
            child: Glass(
              radius: 36,
              blur: 26,
              tint: 0.55,
              child: NavigationBar(
          selectedIndex: _i,
          onDestinationSelected: (v) => setState(() => _i = v),
          destinations: const [
            NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home_rounded), label: 'Home'),
            NavigationDestination(icon: Icon(Icons.movie_outlined), selectedIcon: Icon(Icons.movie_rounded), label: 'Anime'),
            NavigationDestination(icon: Icon(Icons.newspaper_outlined), selectedIcon: Icon(Icons.newspaper_rounded), label: 'News'),
            NavigationDestination(icon: Icon(Icons.bookmark_border_rounded), selectedIcon: Icon(Icons.bookmark_rounded), label: 'My List'),
            NavigationDestination(icon: Icon(Icons.person_outline_rounded), selectedIcon: Icon(Icons.person_rounded), label: 'Me'),
          ],
        ))),
          ]),
        ),
      ),
    );
  }
}
