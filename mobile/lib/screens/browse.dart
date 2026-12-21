import 'dart:async';

import 'package:flutter/material.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';
import 'schedule.dart';

const _cats = {'trending': 'Trending', 'popular': 'Popular', 'top': 'Top rated', 'airing': 'Airing now', 'upcoming': 'Upcoming'};

/// Search + browse. Works as a bottom-nav tab, or as a pushed screen (standalone) from genre chips and "See all".
class BrowseScreen extends StatefulWidget {
  final String? genre, category;
  final bool autofocus, standalone, moviesOnly;
  const BrowseScreen({super.key, this.genre, this.category, this.autofocus = false, this.standalone = false, this.moviesOnly = false});
  @override
  State<BrowseScreen> createState() => _BrowseScreenState();
}

class _BrowseScreenState extends State<BrowseScreen> {
  final _q = TextEditingController();
  final _sc = ScrollController();
  final _items = <Map<String, dynamic>>[];
  Timer? _debounce;
  String _cat = 'trending';
  late final bool _movies = widget.moviesOnly;
  String? _genre;
  int _page = 1;
  int _req = 0; // newest request wins, so a slow old answer can never replace a newer search
  bool _more = true, _loading = false;
  String? _error;
  List<String> _genres = const [];
  String? _format, _status, _sort;
  int? _score;
  List<Map<String, dynamic>> _formats = const [], _statuses = const [], _sorts = const [];
  int get _activeFilters => [_format, _status, _sort, _score].where((e) => e != null).length;

  @override
  void initState() {
    super.initState();
    _cat = widget.category ?? 'trending';
    _genre = widget.genre;
    _sc.addListener(() {
      if (_sc.position.pixels > _sc.position.maxScrollExtent - 600) _load();
    });
    _loadGenres();
    _load(reset: true);
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _q.dispose();
    _sc.dispose();
    super.dispose();
  }

  Future<void> _loadGenres() async {
    try {
      final d = await Api.get('/api/v1/genres', cache: true, ttlSec: 600);
      List<Map<String, dynamic>> l(String k) => ((d[k] ?? []) as List).cast<Map<String, dynamic>>();
      if (mounted) {
        setState(() {
          _genres = (d['genres'] as List).cast<String>();
          _formats = l('formats');
          _statuses = l('statuses');
          _sorts = l('sorts');
        });
      }
    } catch (_) {}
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
      if (reset) _items.clear();
    });
    final qs = StringBuffer('/api/v1/browse?page=$_page&category=$_cat');
    if (_q.text.trim().isNotEmpty) qs.write('&q=${Uri.encodeQueryComponent(_q.text.trim())}');
    if (_movies) qs.write('&format=MOVIE');
    if (_genre != null) qs.write('&genre=${Uri.encodeQueryComponent(_genre!)}');
    if (_format != null && !_movies) qs.write('&format=$_format');
    if (_status != null) qs.write('&status=$_status');
    if (_sort != null) qs.write('&sort=$_sort');
    if (_score != null) qs.write('&score=$_score');
    try {
      final d = await Api.get(qs.toString(), cache: true, ttlSec: 300);
      if (!mounted || id != _req) return;
      if ((d['items'] as List).isEmpty) {
        await Api.prefs.remove('c:${qs.toString()}'); // never keep an empty answer cached
      }
      setState(() {
        _items.addAll((d['items'] as List).cast<Map<String, dynamic>>());
        _more = d['hasNext'] == true;
        _page++;
        _loading = false;
      });
    } catch (e) {
      if (mounted && id == _req) {
        setState(() {
          _loading = false;
          _error = e.toString();
        });
      }
    }
  }

  void _onSearch(String _) {
    _debounce?.cancel();
    setState(() {}); // refresh the clear (x) button and the chip rows
    _debounce = Timer(const Duration(milliseconds: 400), () => _load(reset: true));
  }

  Future<void> _openFilters() async {
    var format = _format, status = _status, sort = _sort, score = _score;
    final applied = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (ctx) => StatefulBuilder(builder: (ctx, setM) {
        final p = Pal.of(ctx);
        Widget group(String title, List<Widget> chips) => Padding(
              padding: const EdgeInsets.only(bottom: 14),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(title, style: TextStyle(color: p.ink, fontWeight: FontWeight.w700, fontSize: 15)),
                const SizedBox(height: 8),
                Wrap(spacing: 8, runSpacing: 8, children: chips),
              ]),
            );
        Widget chip(String label, bool on, VoidCallback tap) => ChoiceChip(
            label: Text(label), selected: on, showCheckmark: false, labelStyle: TextStyle(color: on ? p.btnInk : p.ink, fontWeight: FontWeight.w600), onSelected: (_) => setM(tap));
        return SafeArea(
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(20, 0, 20, 16),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('Filters', style: serif.copyWith(fontSize: 24, color: p.ink)),
              const SizedBox(height: 14),
              if (!_movies && _formats.isNotEmpty)
                group('Format', [
                  chip('Any', format == null, () => format = null),
                  for (final f in _formats) chip(f['label'] as String, format == f['id'], () => format = f['id'] as String),
                ]),
              if (_statuses.isNotEmpty)
                group('Status', [
                  chip('Any', status == null, () => status = null),
                  for (final f in _statuses) chip(f['label'] as String, status == f['id'], () => status = f['id'] as String),
                ]),
              if (_sorts.isNotEmpty)
                group('Sort by', [
                  chip('Default', sort == null, () => sort = null),
                  for (final f in _sorts) chip(f['label'] as String, sort == f['id'], () => sort = f['id'] as String),
                ]),
              group('Minimum score', [
                chip('Any', score == null, () => score = null),
                for (final v in const [60, 70, 80]) chip('${v ~/ 10}+', score == v, () => score = v),
              ]),
              Row(children: [
                Expanded(child: OutlinedButton(onPressed: () => setM(() => format = status = sort = score = null), child: const Text('Reset'))),
                const SizedBox(width: 12),
                Expanded(child: FilledButton(onPressed: () => Navigator.of(ctx).pop(true), child: const Text('Apply'))),
              ]),
            ]),
          ),
        );
      }),
    );
    if (applied == true && mounted) {
      _format = format;
      _status = status;
      _sort = sort;
      _score = score;
      _load(reset: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final body = Column(children: [
      Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 8, 8),
        child: Row(children: [
          if (widget.standalone) IconButton(icon: const Icon(Icons.arrow_back_rounded), onPressed: () => Navigator.of(context).pop()),
          Expanded(
            child: TextField(
              controller: _q,
              autofocus: widget.autofocus,
              textInputAction: TextInputAction.search,
              onChanged: _onSearch,
              onSubmitted: (_) => _load(reset: true),
              decoration: InputDecoration(
                hintText: _movies ? 'Search movies…' : 'Search anime, studios…',
                prefixIcon: const Icon(Icons.search_rounded),
                suffixIcon: _q.text.isEmpty
                    ? null
                    : IconButton(
                        icon: const Icon(Icons.close_rounded),
                        onPressed: () {
                          _q.clear();
                          _load(reset: true);
                        }),
              ),
            ),
          ),
          IconButton(
              tooltip: 'Filters',
              icon: Badge(isLabelVisible: _activeFilters > 0, label: Text('$_activeFilters'), child: const Icon(Icons.tune_rounded)),
              onPressed: _openFilters),
          IconButton(tooltip: _genre == null ? 'Random anime' : 'Random $_genre anime', icon: const Icon(Icons.casino_outlined), onPressed: () => pickRandom(context, genre: _genre)),
          IconButton(tooltip: 'Schedule', icon: const Icon(Icons.calendar_month_rounded), onPressed: () => Navigator.of(context).push(slideRoute(const ScheduleScreen()))),
        ]),
      ),
      if (_q.text.trim().isEmpty)
      SizedBox(
        height: 46,
        child: ListView(scrollDirection: Axis.horizontal, padding: const EdgeInsets.symmetric(horizontal: 16), children: [
          for (final e in _cats.entries)
            Padding(
              padding: const EdgeInsets.only(right: 8),
              child: ChoiceChip(
                label: Text(e.value),
                selected: _cat == e.key,
                showCheckmark: false,
                labelStyle: TextStyle(color: _cat == e.key ? p.btnInk : p.ink, fontWeight: FontWeight.w600),
                onSelected: (_) {
                  _cat = e.key;
                  _load(reset: true);
                },
              ),
            ),
        ]),
      ),
      SizedBox(
        height: 46,
        child: ListView(scrollDirection: Axis.horizontal, padding: const EdgeInsets.symmetric(horizontal: 16), children: [
          Padding(
            padding: const EdgeInsets.only(right: 8),
            child: ChoiceChip(
              label: const Text('All genres'),
              selected: _genre == null,
              showCheckmark: false,
              labelStyle: TextStyle(color: _genre == null ? p.btnInk : p.ink, fontWeight: FontWeight.w600),
              onSelected: (_) {
                _genre = null;
                _load(reset: true);
              },
            ),
          ),
          for (final g in _genres)
            Padding(
              padding: const EdgeInsets.only(right: 8),
              child: ChoiceChip(
                label: Text(g),
                selected: _genre == g,
                showCheckmark: false,
                labelStyle: TextStyle(color: _genre == g ? p.btnInk : p.ink, fontWeight: FontWeight.w600),
                onSelected: (_) {
                  _genre = g;
                  _load(reset: true);
                },
              ),
            ),
        ]),
      ),
      Expanded(
        child: _items.isEmpty && _loading
            ? GridView.builder(
                padding: const EdgeInsets.all(16),
                gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(maxCrossAxisExtent: 180, childAspectRatio: 0.6, crossAxisSpacing: 12, mainAxisSpacing: 12),
                itemCount: 12,
                itemBuilder: (_, __) => const Skeleton())
            : _items.isEmpty && _error != null
                ? ErrorView(_error!, () => _load(reset: true))
                : _items.isEmpty
                    ? Center(
                        child: Padding(
                          padding: const EdgeInsets.all(32),
                          child: Column(mainAxisSize: MainAxisSize.min, children: [
                            Icon(Icons.search_off_rounded, size: 48, color: p.muted),
                            const SizedBox(height: 12),
                            Text(_q.text.trim().isEmpty ? 'Nothing here yet.' : '${_movies ? 'No movie' : 'No anime'} found for "${_q.text.trim()}".', textAlign: TextAlign.center, style: TextStyle(color: p.ink2, fontSize: 16)),
                            const SizedBox(height: 6),
                            Text(_genre != null ? 'Try "All genres", or check the spelling.' : 'Check the spelling or try another name.', textAlign: TextAlign.center, style: TextStyle(color: p.muted)),
                            if (_genre != null) TextButton(onPressed: () { _genre = null; _load(reset: true); }, child: const Text('Show all genres')),
                          ]),
                        ),
                      )
                    : RefreshIndicator(
                        onRefresh: () async {
                          await _load(reset: true);
                        },
                        child: GridView.builder(
                          controller: _sc,
                          physics: const AlwaysScrollableScrollPhysics(),
                          padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
                          gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(maxCrossAxisExtent: 190, childAspectRatio: 0.5, crossAxisSpacing: 12, mainAxisSpacing: 12),
                          itemCount: _items.length + (_more ? 1 : 0),
                          itemBuilder: (_, i) => i >= _items.length ? const Center(child: CircularProgressIndicator()) : LayoutBuilder(builder: (c, box) => PosterCard(_items[i], width: box.maxWidth)),
                        ),
                      ),
      ),
    ]);
    return widget.standalone ? Scaffold(body: SafeArea(child: MaxWidth(width: 1300, child: body))) : MaxWidth(width: 1300, child: body);
  }
}
