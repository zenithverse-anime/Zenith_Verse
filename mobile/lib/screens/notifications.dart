import 'package:flutter/material.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';
import 'account.dart';

class NotificationsScreen extends StatefulWidget {
  const NotificationsScreen({super.key});
  @override
  State<NotificationsScreen> createState() => _NotificationsScreenState();
}

class _NotificationsScreenState extends State<NotificationsScreen> {
  late Future<List<Map<String, dynamic>>> _f;
  int _seenBefore = 0;

  @override
  void initState() {
    super.initState();
    _seenBefore = Api.prefs.getInt('notifSeen') ?? 0;
    _f = Api.loggedIn ? Api.notifications(markSeen: true) : Future.value(const []);
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Scaffold(
      appBar: AppBar(title: Text('Notifications', style: serif.copyWith(fontSize: 22, color: p.ink))),
      body: !Api.loggedIn
          ? LoginPrompt('Log in to see news and airing alerts for anime on your list.', () async {
              if (await openAuth(context) == true) {
                setState(() {
                  _seenBefore = Api.prefs.getInt('notifSeen') ?? 0;
                  _f = Api.notifications(markSeen: true);
                });
              }
            })
          : FutureBuilder<List<Map<String, dynamic>>>(
              future: _f,
              builder: (c, snap) {
                if (snap.connectionState != ConnectionState.done) return const Center(child: CircularProgressIndicator());
                if (snap.hasError) return ErrorView(snap.error.toString(), () => setState(() => _f = Api.notifications(markSeen: true)));
                final items = snap.data!;
                if (items.isEmpty) return Center(child: Text('You are all caught up.', style: TextStyle(color: p.muted)));
                return MaxWidth(
                  width: 700,
                  child: ListView.separated(
                    padding: const EdgeInsets.all(16),
                    itemCount: items.length,
                    separatorBuilder: (_, __) => const SizedBox(height: 10),
                    itemBuilder: (_, i) {
                      final n = items[i];
                      final fresh = (n['ts'] as num).toInt() > _seenBefore;
                      return InkWell(
                        borderRadius: BorderRadius.circular(16),
                        onTap: () {
                          if (n['newsKey'] != null) {
                            openNews(context, n['newsKey'] as String);
                          } else if (n['animeId'] != null) {
                            openAnime(context, n['animeId'] as int);
                          }
                        },
                        child: Container(
                          padding: const EdgeInsets.all(12),
                          decoration: BoxDecoration(color: p.panel, borderRadius: BorderRadius.circular(16), border: Border.all(color: fresh ? p.ink : p.line)),
                          child: Row(children: [
                            NetImage((n['image'] ?? '') as String, width: 64, height: 64, radius: 12),
                            const SizedBox(width: 12),
                            Expanded(
                              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                                Text('${n['type'] == 'airing' ? 'AIRING' : 'NEWS'} · ${ago(n['ts'] as num)}', style: TextStyle(fontSize: 11, fontWeight: FontWeight.w800, color: p.muted, letterSpacing: 1)),
                                const SizedBox(height: 3),
                                Text('${n['title']}', maxLines: 2, overflow: TextOverflow.ellipsis, style: serif.copyWith(fontSize: 15.5, color: p.ink)),
                                if (((n['body'] ?? '') as String).isNotEmpty) Text('${n['body']}', maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: p.ink2, fontSize: 13)),
                              ]),
                            ),
                          ]),
                        ),
                      );
                    },
                  ),
                );
              },
            ),
    );
  }
}
