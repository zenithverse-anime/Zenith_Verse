import 'package:flutter/material.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';
import 'account.dart';
import 'browse.dart';
import 'news.dart';
import 'notifications.dart';
import 'schedule.dart';

class HomeScreen extends StatelessWidget {
  const HomeScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Column(children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 8, 0),
        child: Row(children: [
          const CatMark(size: 38),
          const SizedBox(width: 10),
          Expanded(child: Text('Zenith Verse', style: serif.copyWith(fontSize: 22, color: p.ink))),
          IconButton(
              tooltip: 'Search',
              icon: const Icon(Icons.search_rounded),
              onPressed: () => Navigator.of(context).push(slideRoute(const BrowseScreen(autofocus: true, standalone: true)))),
          IconButton(tooltip: 'Random anime', icon: const Icon(Icons.casino_outlined), onPressed: () => pickRandom(context)),
          const _Bell(),
        ]),
      ),
      Expanded(
        child: AsyncView(
          load: (force) => Api.get('/api/v1/home', cache: true, force: force),
          builder: (c, d) => _HomeBody(d),
        ),
      ),
    ]);
  }
}

class _Recents extends StatelessWidget {
  const _Recents();
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return ValueListenableBuilder<List<Map<String, dynamic>>>(
      valueListenable: Api.recent,
      builder: (c, list, _) {
        if (list.isEmpty) return const SizedBox.shrink();
        return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 22, 8, 6),
            child: Row(children: [
              Expanded(child: Text('Recents', style: serif.copyWith(fontSize: 22, color: p.ink))),
              TextButton(onPressed: Api.clearRecent, child: Text('Clear', style: TextStyle(color: p.muted, fontWeight: FontWeight.w700))),
            ]),
          ),
          for (final e in list.take(4))
            InkWell(
              onTap: () => openAnime(c, e['id'] as int, title: e['title'] as String?),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 7),
                child: Row(children: [
                  NetImage((e['image'] ?? '') as String, width: 56, height: 78, radius: 10),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text((e['title'] ?? '') as String, maxLines: 2, overflow: TextOverflow.ellipsis, style: TextStyle(color: p.ink, fontSize: 16, fontWeight: FontWeight.w600)),
                      const SizedBox(height: 2),
                      Text('Viewed recently', style: TextStyle(color: p.muted, fontSize: 13)),
                    ]),
                  ),
                  Icon(Icons.chevron_right_rounded, color: p.muted),
                ]),
              ),
            ),
        ]);
      },
    );
  }
}

class _Bell extends StatelessWidget {
  const _Bell();
  @override
  Widget build(BuildContext context) => ValueListenableBuilder<int>(
        valueListenable: Api.unread,
        builder: (c, n, _) => IconButton(
          tooltip: 'Notifications',
          onPressed: () => Navigator.of(c).push(slideRoute(const NotificationsScreen())),
          icon: Badge(isLabelVisible: n > 0, label: Text('$n'), child: const Icon(Icons.notifications_none_rounded)),
        ),
      );
}

class _HomeBody extends StatefulWidget {
  final Map<String, dynamic> d;
  const _HomeBody(this.d);
  @override
  State<_HomeBody> createState() => _HomeBodyState();
}

class _HomeBodyState extends State<_HomeBody> {
  final _pc = PageController(viewportFraction: 0.92);
  int _page = 0;

  @override
  void dispose() {
    _pc.dispose();
    super.dispose();
  }

  List _l(String k) => (widget.d[k] as List?) ?? const [];

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final hero = _l('hero');
    final genres = _l('genres').cast<String>();
    return MaxWidth(
      width: 1200,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.only(bottom: 24),
        children: [
          if (widget.d['announcement'] is Map) _Announcement((widget.d['announcement'] as Map).cast<String, dynamic>()),
          if (hero.isNotEmpty) ...[
            const SizedBox(height: 8),
            SizedBox(
              height: 300,
              child: PageView.builder(
                controller: _pc,
                itemCount: hero.length,
                onPageChanged: (i) => setState(() => _page = i),
                itemBuilder: (_, i) => _Hero((hero[i] as Map).cast<String, dynamic>()),
              ),
            ),
            const SizedBox(height: 10),
            Row(mainAxisAlignment: MainAxisAlignment.center, children: [
              for (var i = 0; i < hero.length; i++)
                AnimatedContainer(
                  duration: const Duration(milliseconds: 180),
                  margin: const EdgeInsets.symmetric(horizontal: 3),
                  width: i == _page ? 22 : 7,
                  height: 7,
                  decoration: BoxDecoration(color: i == _page ? p.ink : p.line, borderRadius: BorderRadius.circular(8)),
                ),
            ]),
          ],
          SizedBox(
            height: 52,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
              itemCount: genres.length + 1,
              separatorBuilder: (_, __) => const SizedBox(width: 8),
              itemBuilder: (_, i) => i == 0
                  ? ActionChip(
                      avatar: const Icon(Icons.calendar_month_rounded, size: 18),
                      label: const Text('Schedule'),
                      onPressed: () => Navigator.of(context).push(slideRoute(const ScheduleScreen())))
                  : ActionChip(
                      label: Text(genres[i - 1]),
                      onPressed: () => Navigator.of(context).push(slideRoute(BrowseScreen(genre: genres[i - 1], standalone: true)))),
            ),
          ),
          SectionTitle('What the universe is watching', onMore: () => Navigator.of(context).push(slideRoute(const BrowseScreen(category: 'trending', standalone: true)))),
          PosterRow(_l('trending')),
          const _Recents(),
          if (_l('airing').isNotEmpty) ...[
            SectionTitle('Airing now', onMore: () => Navigator.of(context).push(slideRoute(const ScheduleScreen()))),
            PosterRow(_l('airing')),
          ],
          if (_l('news').isNotEmpty) ...[
            SectionTitle('Anime news', onMore: () => Navigator.of(context).push(slideRoute(const NewsScreen(standalone: true)))),
            SizedBox(
              height: 300,
              child: ListView.separated(
                scrollDirection: Axis.horizontal,
                padding: const EdgeInsets.symmetric(horizontal: 16),
                itemCount: _l('news').length,
                separatorBuilder: (_, __) => const SizedBox(width: 12),
                itemBuilder: (_, i) => SizedBox(width: 280, child: NewsCard((_l('news')[i] as Map).cast<String, dynamic>(), compact: true)),
              ),
            ),
          ],
          SectionTitle('Top rated', onMore: () => Navigator.of(context).push(slideRoute(const BrowseScreen(category: 'top', standalone: true)))),
          PosterRow(_l('top')),
          if (_l('hindi').isNotEmpty) ...[
            const SectionTitle('Hindi dub'),
            PosterRow(_l('hindi')),
          ],
          if (_l('upcoming').isNotEmpty) ...[
            SectionTitle('Coming soon', onMore: () => Navigator.of(context).push(slideRoute(const BrowseScreen(category: 'upcoming', standalone: true)))),
            PosterRow(_l('upcoming')),
          ],
        ],
      ),
    );
  }
}

class _Hero extends StatelessWidget {
  final Map<String, dynamic> a;
  const _Hero(this.a);
  @override
  Widget build(BuildContext context) {
    final poster = ((a['imageXl'] ?? a['image'] ?? '') as String);
    final back = poster.isNotEmpty ? poster : ((a['banner'] ?? '') as String);
    final desc = ((a['description'] ?? '') as String);
    final pw = (MediaQuery.of(context).size.width * 0.3).clamp(92.0, 150.0).toDouble();
    return GestureDetector(
      onTap: () => openAnime(context, a['id'] as int, title: a['title'] as String?),
      child: Container(
        margin: const EdgeInsets.symmetric(horizontal: 6),
        clipBehavior: Clip.antiAlias,
        decoration: BoxDecoration(borderRadius: BorderRadius.circular(24), color: const Color(0xFF15130F)),
        child: Stack(fit: StackFit.expand, children: [
          Opacity(opacity: 0.55, child: NetImage(back, width: double.infinity, height: 300)),
          const DecoratedBox(
            decoration: BoxDecoration(gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [Color(0x66000000), Color(0xF0000000)])),
          ),
          Padding(
            padding: const EdgeInsets.all(16),
            child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
              Container(
                decoration: BoxDecoration(borderRadius: BorderRadius.circular(14), boxShadow: const [BoxShadow(color: Color(0x88000000), blurRadius: 14, offset: Offset(0, 6))]),
                child: NetImage(poster, width: pw, height: pw * 1.5, radius: 14),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
                  Wrap(spacing: 6, runSpacing: 6, children: [
                    if (a['score'] != null) _Pill('\u2605 ${a['score']}', gold: true),
                    if (a['year'] != null) _Pill('${a['year']}'),
                    if (((a['format'] ?? '') as String).isNotEmpty) _Pill(a['format'] as String),
                  ]),
                  const SizedBox(height: 8),
                  Text((a['title'] ?? '') as String, maxLines: 3, overflow: TextOverflow.ellipsis, style: serif.copyWith(fontSize: 22, height: 1.12, color: Colors.white)),
                  if (desc.isNotEmpty) ...[
                    const SizedBox(height: 6),
                    Text(desc, maxLines: 3, overflow: TextOverflow.ellipsis, style: const TextStyle(color: Color(0xCCFFFFFF), fontSize: 12.5, height: 1.35)),
                  ],
                ]),
              ),
            ]),
          ),
        ]),
      ),
    );
  }
}

class _Pill extends StatelessWidget {
  final String t;
  final bool gold;
  const _Pill(this.t, {this.gold = false});
  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
        decoration: BoxDecoration(color: const Color(0x55000000), borderRadius: BorderRadius.circular(20), border: Border.all(color: const Color(0x44FFFFFF))),
        child: Text(t, style: TextStyle(color: gold ? const Color(0xFFE9B457) : Colors.white, fontWeight: FontWeight.w700, fontSize: 12)),
      );
}

/// A short notice the owner can post from the dashboard.
class _Announcement extends StatelessWidget {
  final Map<String, dynamic> a;
  const _Announcement(this.a);
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final link = (a['link'] ?? '') as String;
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 6, 16, 4),
      child: Material(
        color: p.panel,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16), side: BorderSide(color: p.line)),
        child: InkWell(
          borderRadius: BorderRadius.circular(16),
          onTap: link.isEmpty ? null : () => openLink(link),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
            child: Row(children: [
              Icon(Icons.campaign_outlined, color: p.gold),
              const SizedBox(width: 10),
              Expanded(child: Text('${a['text'] ?? ''}', style: TextStyle(color: p.ink, fontWeight: FontWeight.w600))),
              if (link.isNotEmpty) Icon(Icons.open_in_new_rounded, size: 18, color: p.muted),
            ]),
          ),
        ),
      ),
    );
  }
}
