import 'package:flutter/material.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';

/// Airing anime grouped by day with the time of the next episode.
class ScheduleScreen extends StatelessWidget {
  const ScheduleScreen({super.key});

  static const _days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Scaffold(
      appBar: AppBar(title: Text('Airing schedule', style: serif.copyWith(fontSize: 22, color: p.ink))),
      body: AsyncView(
        load: (force) => Api.get('/api/v1/schedule', cache: true, force: force, ttlSec: 600),
        builder: (c, d) {
          final items = (d['items'] as List).cast<Map<String, dynamic>>();
          final groups = <String, List<Map<String, dynamic>>>{};
          for (final a in items) {
            final at = DateTime.fromMillisecondsSinceEpoch((a['nextEpisode']['at'] as num).toInt() * 1000);
            final label = '${_days[at.weekday - 1]}, ${at.day}/${at.month}';
            groups.putIfAbsent(label, () => []).add(a);
          }
          return MaxWidth(
            width: 900,
            child: ListView(physics: const AlwaysScrollableScrollPhysics(), padding: const EdgeInsets.only(bottom: 24), children: [
              for (final g in groups.entries) ...[
                Padding(padding: const EdgeInsets.fromLTRB(16, 18, 16, 8), child: Text(g.key, style: serif.copyWith(fontSize: 20, color: p.ink))),
                for (final a in g.value) _Row(a),
              ],
              if (groups.isEmpty) Padding(padding: const EdgeInsets.all(40), child: Center(child: Text('Nothing scheduled right now.', style: TextStyle(color: p.muted)))),
            ]),
          );
        },
      ),
    );
  }
}

class _Row extends StatelessWidget {
  final Map<String, dynamic> a;
  const _Row(this.a);
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final n = a['nextEpisode'] as Map;
    final at = DateTime.fromMillisecondsSinceEpoch((n['at'] as num).toInt() * 1000);
    final hh = at.hour.toString().padLeft(2, '0'), mm = at.minute.toString().padLeft(2, '0');
    return InkWell(
      onTap: () => openAnime(context, a['id'] as int, title: a['title'] as String?),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
        child: Container(
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(color: p.panel, borderRadius: BorderRadius.circular(16), border: Border.all(color: p.line)),
          child: Row(children: [
            NetImage((a['image'] ?? '') as String, width: 56, height: 80, radius: 10),
            const SizedBox(width: 12),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text((a['title'] ?? '') as String, maxLines: 2, overflow: TextOverflow.ellipsis, style: serif.copyWith(fontSize: 16, color: p.ink)),
                const SizedBox(height: 4),
                Text('Episode ${n['episode']} · $hh:$mm your time', style: TextStyle(color: p.ink2)),
              ]),
            ),
            if (a['score'] != null) Text('★ ${a['score']}', style: TextStyle(color: p.gold, fontWeight: FontWeight.w800)),
          ]),
        ),
      ),
    );
  }
}
