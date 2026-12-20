import 'package:flutter/material.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';
import 'account.dart';

const _tabs = ['All', 'Watching', 'Plan to Watch', 'Completed', 'Dropped'];

/// Favorites / watch list, kept on the server so it follows you between phone and website.
class LibraryScreen extends StatefulWidget {
  const LibraryScreen({super.key});
  @override
  State<LibraryScreen> createState() => _LibraryScreenState();
}

class _LibraryScreenState extends State<LibraryScreen> {
  List<Map<String, dynamic>>? _items;
  String? _error;
  bool _loading = false;
  String _tab = 'All';

  @override
  void initState() {
    super.initState();
    Api.listChanged.addListener(_load);
    _load();
  }

  @override
  void dispose() {
    Api.listChanged.removeListener(_load);
    super.dispose();
  }

  Future<void> _load() async {
    if (!Api.loggedIn) {
      if (mounted) setState(() => _items = null);
      return;
    }
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final d = await Api.get('/api/v1/list');
      if (mounted) setState(() => _items = (d['items'] as List).cast<Map<String, dynamic>>());
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
    if (mounted) setState(() => _loading = false);
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return ValueListenableBuilder<int>(
      valueListenable: Api.authChanged,
      builder: (context, _, __) {
        Widget body;
        if (!Api.loggedIn) {
          body = LoginPrompt('Log in to save anime and keep your list on every device.', () async {
            if (await openAuth(context) == true) _load();
          });
        } else if (_items == null && _loading) {
          body = const Center(child: CircularProgressIndicator());
        } else if (_items == null) {
          body = ErrorView(_error ?? 'Could not load your list.', _load);
        } else {
          final shown = _items!.where((e) => _tab == 'All' || e['status'] == _tab).toList();
          body = Column(children: [
            SizedBox(
              height: 52,
              child: ListView(scrollDirection: Axis.horizontal, padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6), children: [
                for (final t in _tabs)
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: ChoiceChip(
                      label: Text('$t ${t == 'All' ? _items!.length : _items!.where((e) => e['status'] == t).length}'),
                      selected: _tab == t,
                      showCheckmark: false,
                      labelStyle: TextStyle(color: _tab == t ? p.btnInk : p.ink, fontWeight: FontWeight.w600),
                      onSelected: (_) => setState(() => _tab = t),
                    ),
                  ),
              ]),
            ),
            Expanded(
              child: RefreshIndicator(
                onRefresh: _load,
                child: shown.isEmpty
                    ? ListView(children: [
                        const SizedBox(height: 90),
                        Icon(Icons.bookmark_border_rounded, size: 56, color: p.muted),
                        const SizedBox(height: 12),
                        Center(child: Text(_items!.isEmpty ? 'Your list is empty' : 'Nothing here yet', style: serif.copyWith(fontSize: 20, color: p.ink))),
                        const SizedBox(height: 6),
                        Center(child: Text('Open any anime and tap a status to save it.', style: TextStyle(color: p.muted))),
                      ])
                    : ListView.builder(
                        physics: const AlwaysScrollableScrollPhysics(),
                        padding: const EdgeInsets.fromLTRB(16, 4, 16, 120),
                        itemCount: shown.length,
                        itemBuilder: (_, i) => _Item(shown[i]),
                      ),
              ),
            ),
          ]);
        }
        return Scaffold(
          appBar: AppBar(title: Text('My List', style: serif.copyWith(fontSize: 24, color: p.ink))),
          body: MaxWidth(width: 900, child: body),
        );
      },
    );
  }
}

class _Item extends StatelessWidget {
  final Map<String, dynamic> a;
  const _Item(this.a);
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Dismissible(
      key: ValueKey('wl${a['id']}'),
      direction: DismissDirection.endToStart,
      background: Container(
        margin: const EdgeInsets.only(bottom: 10),
        alignment: Alignment.centerRight,
        padding: const EdgeInsets.only(right: 20),
        decoration: BoxDecoration(color: const Color(0xFFB3261E), borderRadius: BorderRadius.circular(16)),
        child: const Icon(Icons.delete_outline_rounded, color: Colors.white),
      ),
      onDismissed: (_) async {
        try {
          await Api.removeFromList(a['id'] as int);
          if (context.mounted) toast(context, 'Removed from your list');
        } catch (e) {
          if (context.mounted) toast(context, e.toString());
        }
      },
      child: GestureDetector(
        onTap: () => openAnime(context, a['id'] as int, title: a['title'] as String?),
        child: Container(
          margin: const EdgeInsets.only(bottom: 10),
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(color: p.panel, borderRadius: BorderRadius.circular(16), border: Border.all(color: p.line)),
          child: Row(children: [
            NetImage((a['image'] ?? '') as String, width: 60, height: 88, radius: 10),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text((a['title'] ?? '') as String, maxLines: 2, overflow: TextOverflow.ellipsis, style: serif.copyWith(fontSize: 16, color: p.ink)),
                const SizedBox(height: 4),
                Text('${a['episodes'] ?? '?'} eps · ${a['format'] ?? ''}', style: TextStyle(color: p.muted, fontSize: 13)),
              ]),
            ),
            PopupMenuButton<String>(
              tooltip: 'Change status',
              onSelected: (s) async {
                try {
                  await Api.setStatus(a['id'] as int, a['title'] as String, s);
                } catch (e) {
                  if (context.mounted) toast(context, e.toString());
                }
              },
              itemBuilder: (_) => [for (final s in _tabs.skip(1)) PopupMenuItem(value: s, child: Text(s))],
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                decoration: BoxDecoration(color: p.soft, borderRadius: BorderRadius.circular(20)),
                child: Text('${a['status']}', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: p.ink)),
              ),
            ),
          ]),
        ),
      ),
    );
  }
}
