import 'package:flutter/material.dart';
import 'package:youtube_player_iframe/youtube_player_iframe.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';
import 'account.dart';

const _statuses = [
  ['Watching', Icons.play_arrow_rounded],
  ['Plan to Watch', Icons.schedule_rounded],
  ['Completed', Icons.check_circle_outline_rounded],
  ['Dropped', Icons.cancel_outlined],
];

class DetailScreen extends StatefulWidget {
  final int id;
  final String? title;
  const DetailScreen({super.key, required this.id, this.title});
  @override
  State<DetailScreen> createState() => _DetailScreenState();
}

class _DetailScreenState extends State<DetailScreen> {
  late Future<Map<String, dynamic>> _f;
  String? _status;
  bool _statusInit = false;
  bool _more = false;

  @override
  void initState() {
    super.initState();
    _f = Api.get('/api/v1/anime/${widget.id}');
  }

  void _reload() => setState(() {
        _statusInit = false;
        _f = Api.get('/api/v1/anime/${widget.id}');
      });

  Future<void> _setStatus(Map<String, dynamic> a, String status) async {
    if (!Api.loggedIn) {
      final ok = await openAuth(context);
      if (ok != true) return;
      _reload();
      return;
    }
    try {
      if (_status == status) {
        await Api.removeFromList(widget.id);
        setState(() => _status = null);
        if (mounted) toast(context, 'Removed from your list');
      } else {
        final s = await Api.setStatus(widget.id, a['title'] as String, status);
        setState(() => _status = s);
        if (mounted) toast(context, 'Saved as $status');
      }
    } catch (e) {
      if (mounted) toast(context, e.toString());
    }
  }

  Future<void> _review(Map<String, dynamic> a) async {
    if (!Api.loggedIn) {
      final ok = await openAuth(context);
      if (ok == true) _reload();
      return;
    }
    final done = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (_) => _ReviewSheet(id: widget.id, title: a['title'] as String),
    );
    if (done == true) _reload();
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Scaffold(
      body: FutureBuilder<Map<String, dynamic>>(
        future: _f,
        builder: (c, snap) {
          if (snap.connectionState != ConnectionState.done) {
            return Scaffold(appBar: AppBar(title: Text(widget.title ?? '')), body: const Center(child: CircularProgressIndicator()));
          }
          if (snap.hasError) {
            return Scaffold(appBar: AppBar(), body: ErrorView(snap.error.toString(), _reload));
          }
          final a = (snap.data!['anime'] as Map).cast<String, dynamic>();
          if (!_statusInit) {
            _status = a['inList'] as String?;
            _statusInit = true;
          }
          final reviews = ((a['reviews'] ?? []) as List).cast<Map<String, dynamic>>();
          final desc = (a['description'] ?? '') as String;
          WidgetsBinding.instance.addPostFrameCallback((_) => Api.addRecent(a['id'] as int, (a['title'] ?? '') as String, (a['image'] ?? '') as String));
          final facts = <List<String>>[
            ['Format', '${a['format'] ?? ''}'],
            ['Episodes', '${a['episodes'] ?? '?'}'],
            if (a['duration'] != null) ['Duration', '${a['duration']} min'],
            ['Status', '${a['status'] ?? ''}'.replaceAll('_', ' ').toLowerCase()],
            ['Season', '${a['seasonLabel'] ?? ''}'],
            if (((a['start'] ?? '') as String).isNotEmpty) ['Aired', '${a['start']}'],
            if (((a['studios'] ?? []) as List).isNotEmpty) ['Studio', (a['studios'] as List).join(', ')],
            if (a['source'] != null) ['Source', '${a['source']}'.replaceAll('_', ' ').toLowerCase()],
          ];
          return MaxWidth(
            width: 1000,
            child: CustomScrollView(slivers: [
              SliverAppBar(
                pinned: true,
                expandedHeight: 200,
                backgroundColor: p.bg,
                flexibleSpace: FlexibleSpaceBar(
                  background: Stack(fit: StackFit.expand, children: [
                    NetImage(((a['banner'] ?? '') as String).isNotEmpty ? a['banner'] as String : (a['imageXl'] ?? '') as String),
                    DecoratedBox(decoration: BoxDecoration(gradient: LinearGradient(begin: Alignment.topCenter, end: Alignment.bottomCenter, colors: [const Color(0x00000000), p.bg], stops: const [0.4, 1]))),
                  ]),
                ),
              ),
              SliverToBoxAdapter(
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 16),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                      NetImage((a['imageXl'] ?? '') as String, width: 112, height: 168, radius: 14),
                      const SizedBox(width: 14),
                      Expanded(
                        child: Padding(
                          padding: const EdgeInsets.only(bottom: 4),
                          child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
                            Text(a['title'] as String, maxLines: 4, overflow: TextOverflow.ellipsis, style: serif.copyWith(fontSize: 24, height: 1.15, color: p.ink)),
                            if (((a['native'] ?? '') as String).isNotEmpty) Padding(padding: const EdgeInsets.only(top: 4), child: Text(a['native'] as String, maxLines: 2, overflow: TextOverflow.ellipsis, style: TextStyle(color: p.muted, height: 1.3))),
                          ]),
                        ),
                      ),
                    ]),
                    const SizedBox(height: 14),
                    Padding(
                      padding: const EdgeInsets.only(bottom: 18),
                      child: Wrap(spacing: 8, runSpacing: 8, children: [
                        if (a['score'] != null) Chip(label: Text('★ ${a['score']}', style: TextStyle(color: p.gold, fontWeight: FontWeight.w800))),
                        if (a['year'] != null) Chip(label: Text('${a['year']}')),
                        if (a['hindi'] == true) const Chip(label: Text('Hindi dub')),
                        for (final g in ((a['genres'] ?? []) as List)) Chip(label: Text('$g')),
                      ]),
                    ),
                    Text('My list', style: serif.copyWith(fontSize: 18, color: p.ink)),
                    const SizedBox(height: 10),
                    Row(children: [
                      for (final s in _statuses)
                        Expanded(
                          child: Padding(
                            padding: const EdgeInsets.only(right: 8),
                            child: Semantics(
                              label: s[0] as String,
                              button: true,
                              child: GestureDetector(
                                onTap: () => _setStatus(a, s[0] as String),
                                child: AnimatedContainer(
                                  duration: const Duration(milliseconds: 160),
                                  height: 56,
                                  decoration: BoxDecoration(
                                    color: _status == s[0] ? p.btn : p.panel,
                                    borderRadius: BorderRadius.circular(16),
                                    border: Border.all(color: _status == s[0] ? p.btn : p.line),
                                  ),
                                  child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                                    Icon(s[1] as IconData, color: _status == s[0] ? p.btnInk : p.ink),
                                    Text((s[0] as String).split(' ').first, style: TextStyle(fontSize: 10.5, fontWeight: FontWeight.w700, color: _status == s[0] ? p.btnInk : p.muted)),
                                  ]),
                                ),
                              ),
                            ),
                          ),
                        ),
                    ]),
                    if (a['trailer'] != null) ...[
                      const SizedBox(height: 18),
                      Text('Trailer', style: serif.copyWith(fontSize: 18, color: p.ink)),
                      const SizedBox(height: 8),
                      ClipRRect(borderRadius: BorderRadius.circular(18), child: TrailerPlayer(videoId: (a['trailer'] as Map)['id'] as String)),
                    ],
                    const SizedBox(height: 18),
                    Text('Where to watch (official)', style: serif.copyWith(fontSize: 18, color: p.ink)),
                    const SizedBox(height: 8),
                    if (((a['watch'] ?? []) as List).isEmpty)
                      Text('No official streaming link is listed for this title yet. It may be unreleased or not licensed in your region. Check your local services.', style: TextStyle(color: p.muted, height: 1.4))
                    else
                      Wrap(spacing: 8, runSpacing: 8, children: [
                        for (final w in ((a['watch'] as List).cast<Map>()))
                          ActionChip(
                            avatar: const Icon(Icons.play_circle_outline_rounded, size: 18),
                            label: Text('${w['site']}'),
                            onPressed: () => openLink('${w['url']}'),
                          ),
                      ]),
                    if (((a['watch'] ?? []) as List).isNotEmpty)
                      Padding(padding: const EdgeInsets.only(top: 6), child: Text('Opens the service\'s own site or app. Availability depends on your country.', style: TextStyle(color: p.muted, fontSize: 12))),
                    if (desc.isNotEmpty) ...[
                      const SizedBox(height: 22),
                      Text('Story', style: serif.copyWith(fontSize: 18, color: p.ink)),
                      const SizedBox(height: 8),
                      Text(desc, maxLines: _more ? null : 6, overflow: _more ? TextOverflow.visible : TextOverflow.ellipsis, style: TextStyle(height: 1.6, fontSize: 15.5, color: p.ink2)),
                      if (desc.length > 300) TextButton(onPressed: () => setState(() => _more = !_more), child: Text(_more ? 'Show less' : 'Read more', style: TextStyle(color: p.ink, fontWeight: FontWeight.w700))),
                    ],
                    const SizedBox(height: 18),
                    Text('Details', style: serif.copyWith(fontSize: 18, color: p.ink)),
                    const SizedBox(height: 8),
                    Container(
                      decoration: BoxDecoration(color: p.panel, borderRadius: BorderRadius.circular(16), border: Border.all(color: p.line)),
                      child: Column(children: [
                        for (var i = 0; i < facts.length; i++)
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                            decoration: BoxDecoration(border: i == 0 ? null : Border(top: BorderSide(color: p.line))),
                            child: Row(children: [
                              SizedBox(width: 100, child: Text(facts[i][0], style: TextStyle(color: p.muted))),
                              Expanded(child: Text(facts[i][1], style: TextStyle(color: p.ink, fontWeight: FontWeight.w600))),
                            ]),
                          ),
                      ]),
                    ),
                    _RelatedSections(id: widget.id),
                    const SizedBox(height: 24),
                    Row(children: [
                      Expanded(child: Text('Reviews', style: serif.copyWith(fontSize: 18, color: p.ink))),
                      OutlinedButton(onPressed: () => _review(a), child: const Text('Write a review')),
                    ]),
                    const SizedBox(height: 10),
                    if (reviews.isEmpty) Text('No reviews yet. Be the first.', style: TextStyle(color: p.muted)),
                    for (final r in reviews)
                      Container(
                        margin: const EdgeInsets.only(bottom: 10),
                        padding: const EdgeInsets.all(14),
                        decoration: BoxDecoration(color: p.panel, borderRadius: BorderRadius.circular(16), border: Border.all(color: p.line)),
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Row(children: [
                            Expanded(child: Text('${r['user']}', style: TextStyle(fontWeight: FontWeight.w800, color: p.ink))),
                            Text('★ ${r['rating']}/10', style: TextStyle(color: p.gold, fontWeight: FontWeight.w800)),
                          ]),
                          const SizedBox(height: 6),
                          Text('${r['body']}', style: TextStyle(height: 1.5, color: p.ink2)),
                        ]),
                      ),
                    const SizedBox(height: 40),
                  ]),
                ),
              ),
            ]),
          );
        },
      ),
    );
  }
}

class _ReviewSheet extends StatefulWidget {
  final int id;
  final String title;
  const _ReviewSheet({required this.id, required this.title});
  @override
  State<_ReviewSheet> createState() => _ReviewSheetState();
}

class _ReviewSheetState extends State<_ReviewSheet> {
  final _body = TextEditingController();
  double _rating = 8;
  bool _busy = false;

  @override
  void dispose() {
    _body.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    setState(() => _busy = true);
    try {
      await Api.send('POST', '/api/v1/anime/${widget.id}/review', {'rating': _rating.round(), 'body': _body.text, 'title': widget.title});
      if (mounted) Navigator.of(context).pop(true);
    } catch (e) {
      if (mounted) {
        setState(() => _busy = false);
        toast(context, e.toString());
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.fromLTRB(20, 0, 20, MediaQuery.of(context).viewInsets.bottom + 20),
      child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('Review ${widget.title}', style: serif.copyWith(fontSize: 20)),
        const SizedBox(height: 12),
        Text('Rating: ${_rating.round()}/10', style: const TextStyle(fontWeight: FontWeight.w700)),
        Slider(value: _rating, min: 1, max: 10, divisions: 9, label: '${_rating.round()}', onChanged: (v) => setState(() => _rating = v)),
        TextField(controller: _body, minLines: 3, maxLines: 6, maxLength: 2000, decoration: const InputDecoration(hintText: 'What did you think?')),
        const SizedBox(height: 10),
        SizedBox(width: double.infinity, child: FilledButton(onPressed: _busy ? null : _send, child: Text(_busy ? 'Posting…' : 'Post review'))),
      ]),
    );
  }
}

/// Official trailer / PV from the publisher's YouTube channel, played inside the app (subtitles, quality and
/// fullscreen are the player's own controls). Created only when the person taps play, to save memory.
class TrailerPlayer extends StatefulWidget {
  final String videoId;
  const TrailerPlayer({super.key, required this.videoId});
  @override
  State<TrailerPlayer> createState() => _TrailerPlayerState();
}

class _TrailerPlayerState extends State<TrailerPlayer> {
  YoutubePlayerController? _c;

  @override
  void dispose() {
    _c?.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_c == null) {
      return GestureDetector(
        onTap: () => setState(() => _c = YoutubePlayerController.fromVideoId(videoId: widget.videoId, autoPlay: true, params: const YoutubePlayerParams(showFullscreenButton: true, strictRelatedVideos: true))),
        child: AspectRatio(
          aspectRatio: 16 / 9,
          child: Stack(fit: StackFit.expand, children: [
            NetImage('https://img.youtube.com/vi/${widget.videoId}/hqdefault.jpg'),
            const ColoredBox(color: Color(0x55000000)),
            const Center(child: Icon(Icons.play_circle_fill_rounded, size: 64, color: Colors.white)),
          ]),
        ),
      );
    }
    return YoutubePlayer(controller: _c!, aspectRatio: 16 / 9);
  }
}

/// Upcoming seasons, OVAs and movies, similar anime and more from the same genres. Loads after the page, so the page opens fast.
class _RelatedSections extends StatefulWidget {
  final int id;
  const _RelatedSections({required this.id});
  @override
  State<_RelatedSections> createState() => _RelatedSectionsState();
}

class _RelatedSectionsState extends State<_RelatedSections> {
  Map<String, dynamic>? _d;
  bool _failed = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await Api.get('/api/v1/anime/${widget.id}/related', cache: true, ttlSec: 900);
      if (mounted) setState(() => _d = d);
    } catch (_) {
      if (mounted) setState(() => _failed = true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    if (_failed) {
      return Padding(
        padding: const EdgeInsets.only(top: 18),
        child: Row(children: [
          Expanded(child: Text('Related anime could not load.', style: TextStyle(color: p.muted))),
          TextButton(
              onPressed: () {
                setState(() => _failed = false);
                _load();
              },
              child: const Text('Retry')),
        ]),
      );
    }
    if (_d == null) {
      return const Padding(padding: EdgeInsets.only(top: 22), child: Skeleton(height: 190, radius: 18));
    }
    final genres = ((_d!['genres'] ?? []) as List).cast<String>();
    final groups = <List<dynamic>>[
      ['Seasons in this series', _d!['seasons']],
      ['Upcoming and next seasons', _d!['upcoming']],
      ['OVAs, movies and specials', _d!['extras']],
      ['Similar anime', _d!['similar']],
      ['More ${genres.isNotEmpty ? genres.first : 'anime'}', _d!['sameGenre']],
    ];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      for (final g in groups)
        if (((g[1] ?? []) as List).isNotEmpty) ...[
          const SizedBox(height: 22),
          Text(g[0] as String, style: serif.copyWith(fontSize: 18, color: p.ink)),
          const SizedBox(height: 10),
          SizedBox(
            height: 232,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              itemCount: (g[1] as List).length,
              separatorBuilder: (_, __) => const SizedBox(width: 12),
              itemBuilder: (_, i) {
                final m = ((g[1] as List)[i] as Map).cast<String, dynamic>();
                final rel = (m['relation'] ?? '') as String;
                return PosterCard({...m, 'format': rel.isNotEmpty ? rel : m['format']}, width: 112);
              },
            ),
          ),
        ],
    ]);
  }
}
