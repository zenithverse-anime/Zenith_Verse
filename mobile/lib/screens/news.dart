import 'package:flutter/material.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';

class NewsScreen extends StatefulWidget {
  final bool standalone;
  const NewsScreen({super.key, this.standalone = false});
  @override
  State<NewsScreen> createState() => _NewsScreenState();
}

class _NewsScreenState extends State<NewsScreen> {
  final _items = <Map<String, dynamic>>[];
  final _sc = ScrollController();
  int _page = 1;
  bool _more = true, _loading = false;
  String? _error;
  String _topic = '';
  int _req = 0;
  List<String> _topics = const ['Trailers', 'Movies', 'New seasons', 'Airing', 'Upcoming', 'Trending', 'Jump Festa', 'Manga', 'Studios', 'Industry', 'Rumors'];

  @override
  void initState() {
    super.initState();
    _sc.addListener(() {
      if (_sc.position.pixels > _sc.position.maxScrollExtent - 500) _load();
    });
    _load(reset: true);
    _loadCats();
  }

  /// Only show categories that really have stories right now.
  Future<void> _loadCats() async {
    try {
      final d = await Api.get('/api/v1/news/categories', cache: true, ttlSec: 600);
      final names = ((d['categories'] ?? []) as List).map((e) => (e as Map)['name'] as String).toList();
      if (mounted && names.isNotEmpty) setState(() => _topics = names);
    } catch (_) {}
  }

  @override
  void dispose() {
    _sc.dispose();
    super.dispose();
  }

  Future<void> _load({bool reset = false}) async {
    if (!reset && (_loading || !_more)) return;
    final id = ++_req;
    if (reset) {
      _page = 1;
      _more = true;
    }
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final d = await Api.get('/api/v1/news?page=$_page${_topic.isEmpty ? '' : '&cat=${Uri.encodeQueryComponent(_topic)}'}', cache: true, force: reset && _items.isNotEmpty, ttlSec: 180);
      if (!mounted || id != _req) return;
      setState(() {
        if (reset) _items.clear();
        _items.addAll((d['items'] as List).cast<Map<String, dynamic>>());
        _more = d['hasNext'] == true;
        _page++;
        _loading = false;
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _loading = false;
          _error = e.toString();
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    Widget body;
    if (_items.isEmpty && _loading) {
      body = ListView(padding: const EdgeInsets.all(16), children: [for (var i = 0; i < 3; i++) const Padding(padding: EdgeInsets.only(bottom: 16), child: Skeleton(height: 260, radius: 18))]);
    } else if (_items.isEmpty && _error != null) {
      body = ErrorView(_error!, () => _load(reset: true));
    } else {
      body = RefreshIndicator(
        onRefresh: () => _load(reset: true),
        child: LayoutBuilder(builder: (c, box) {
          final cols = box.maxWidth >= 1000 ? 3 : (box.maxWidth >= 640 ? 2 : 1);
          if (cols == 1) {
            return ListView.separated(
              controller: _sc,
              physics: const AlwaysScrollableScrollPhysics(),
              padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
              itemCount: _items.length + (_more ? 1 : 0),
              separatorBuilder: (_, __) => const SizedBox(height: 16),
              itemBuilder: (_, i) => i >= _items.length ? const Center(child: CircularProgressIndicator()) : NewsCard(_items[i]),
            );
          }
          return GridView.builder(
            controller: _sc,
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
            gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(crossAxisCount: cols, crossAxisSpacing: 16, mainAxisSpacing: 16, mainAxisExtent: 400),
            itemCount: _items.length,
            itemBuilder: (_, i) => NewsCard(_items[i]),
          );
        }),
      );
    }
    final chips = SizedBox(
      height: 50,
      child: ListView(scrollDirection: Axis.horizontal, padding: const EdgeInsets.fromLTRB(16, 4, 16, 6), children: [
        for (final e in <String>['', ..._topics])
          Padding(
            padding: const EdgeInsets.only(right: 8),
            child: ChoiceChip(
              label: Text(e.isEmpty ? 'All' : e),
              selected: _topic == e,
              showCheckmark: false,
              labelStyle: TextStyle(color: _topic == e ? p.btnInk : p.ink, fontWeight: FontWeight.w600),
              onSelected: (_) {
                _topic = e;
                _load(reset: true);
              },
            ),
          ),
      ]),
    );
    if (_items.isEmpty && !_loading && _error == null) {
      body = Center(child: Padding(padding: const EdgeInsets.all(32), child: Text(_topic.isEmpty ? 'No stories yet. Pull down to refresh.' : 'No "${_topics[_topic]}" stories right now. Check back soon.', textAlign: TextAlign.center, style: TextStyle(color: p.muted))));
    }
    final content = MaxWidth(width: 1300, child: Column(children: [chips, Expanded(child: body)]));
    return Scaffold(
      appBar: AppBar(
        automaticallyImplyLeading: widget.standalone,
        title: Text('Anime news', style: serif.copyWith(fontSize: 24, color: p.ink)),
      ),
      body: content,
    );
  }
}

class ArticleScreen extends StatelessWidget {
  final String newsKey;
  const ArticleScreen({super.key, required this.newsKey});

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Scaffold(
      appBar: AppBar(
        leading: IconButton(icon: const Icon(Icons.arrow_back_rounded), tooltip: 'Back to news', onPressed: () => Navigator.of(context).pop()),
        title: Text('News', style: serif.copyWith(fontSize: 20, color: p.ink)),
      ),
      body: AsyncView(
        load: (force) => Api.get('/api/v1/news/$newsKey', cache: true, force: force, ttlSec: 600),
        builder: (c, d) {
          final a = (d['article'] as Map).cast<String, dynamic>();
          final related = (d['related'] as List).cast<Map<String, dynamic>>();
          final body = ((a['body'] ?? []) as List).cast<String>().where((t) => t != a['summary']).toList();
          return MaxWidth(
            width: 860,
            child: ListView(physics: const AlwaysScrollableScrollPhysics(), padding: const EdgeInsets.only(bottom: 32), children: [
              if (((a['image'] ?? '') as String).isNotEmpty)
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 4, 16, 0),
                  child: AspectRatio(aspectRatio: 16 / 9, child: NetImage(a['image'] as String, width: double.infinity, radius: 20)),
                ),
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 18, 16, 0),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(((a['source'] ?? '') as String).toUpperCase(), style: TextStyle(letterSpacing: 1.4, fontSize: 12, fontWeight: FontWeight.w800, color: p.muted)),
                  const SizedBox(height: 8),
                  Text(a['title'] as String, style: serif.copyWith(fontSize: 28, height: 1.15, color: p.ink)),
                  const SizedBox(height: 10),
                  Wrap(spacing: 14, children: [
                    if ((a['ts'] as num) != 0) Text(dateOf(a['ts'] as num), style: TextStyle(color: p.muted)),
                    if (((a['author'] ?? '') as String).isNotEmpty) Text('By ${a['author']}', style: TextStyle(color: p.muted)),
                  ]),
                  if (((a['summary'] ?? '') as String).isNotEmpty) ...[
                    const SizedBox(height: 16),
                    Text(a['summary'] as String, style: TextStyle(fontSize: 18, height: 1.55, fontWeight: FontWeight.w600, color: p.ink)),
                  ],
                  for (final t in body) Padding(padding: const EdgeInsets.only(top: 14), child: Text(t, style: TextStyle(fontSize: 16.5, height: 1.7, color: p.ink2))),
                  const SizedBox(height: 22),
                  Wrap(spacing: 10, runSpacing: 10, children: [
                    if (a['animeId'] != null) FilledButton(onPressed: () => openAnime(context, a['animeId'] as int), child: const Text('Open this anime')),
                    if (((a['link'] ?? '') as String).isNotEmpty)
                      OutlinedButton.icon(onPressed: () => openLink(a['link'] as String), icon: const Icon(Icons.open_in_new_rounded, size: 18), label: Text('Full story on ${a['source']}')),
                    OutlinedButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Back to news')),
                  ]),
                ]),
              ),
              if (related.isNotEmpty) ...[
                const SectionTitle('More news'),
                for (final r in related) Padding(padding: const EdgeInsets.fromLTRB(16, 0, 16, 14), child: NewsCard(r)),
              ],
            ]),
          );
        },
      ),
    );
  }
}
