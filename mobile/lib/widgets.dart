import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import 'api.dart';
import 'screens/detail.dart';
import 'screens/news.dart';
import 'theme.dart';

Route<T> slideRoute<T>(Widget page) => PageRouteBuilder<T>(
      transitionDuration: const Duration(milliseconds: 220),
      reverseTransitionDuration: const Duration(milliseconds: 180),
      pageBuilder: (_, __, ___) => page,
      transitionsBuilder: (_, anim, __, child) => FadeTransition(
        opacity: CurvedAnimation(parent: anim, curve: Curves.easeOut),
        child: SlideTransition(
          position: Tween<Offset>(begin: const Offset(0.04, 0), end: Offset.zero).animate(CurvedAnimation(parent: anim, curve: Curves.easeOut)),
          child: child,
        ),
      ),
    );

bool _randomBusy = false;

/// Picks a random anime (optionally inside one genre) and opens it. The server keeps a ready pool, so this answers almost at once.
Future<void> pickRandom(BuildContext c, {String? genre}) async {
  if (_randomBusy) return;
  _randomBusy = true;
  try {
    final d = await Api.get('/api/v1/random${genre != null ? '?genre=${Uri.encodeQueryComponent(genre)}' : ''}');
    final a = (d['anime'] as Map).cast<String, dynamic>();
    if (c.mounted) openAnime(c, a['id'] as int, title: a['title'] as String?);
  } on ApiError catch (e) {
    if (c.mounted) toast(c, e.message);
  } catch (_) {
    if (c.mounted) toast(c, 'Could not pick one. Please try again.');
  } finally {
    _randomBusy = false;
  }
}

void openAnime(BuildContext c, int id, {String? title}) => Navigator.of(c).push(slideRoute(DetailScreen(id: id, title: title)));
void openNews(BuildContext c, String key) => Navigator.of(c).push(slideRoute(ArticleScreen(newsKey: key)));

Future<void> openLink(String url) async {
  final u = Uri.tryParse(url);
  if (u != null && u.scheme == 'https') await launchUrl(u, mode: LaunchMode.externalApplication);
}

void toast(BuildContext c, String msg) {
  ScaffoldMessenger.of(c)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(msg), behavior: SnackBarBehavior.floating));
}

String ago(num ts) {
  final d = DateTime.now().millisecondsSinceEpoch ~/ 1000 - ts.toInt();
  if (ts == 0 || d < 0) return '';
  if (d >= 86400) return '${d ~/ 86400}d ago';
  if (d >= 3600) return '${d ~/ 3600}h ago';
  if (d >= 60) return '${d ~/ 60}m ago';
  return 'just now';
}

String dateOf(num ts) {
  if (ts == 0) return '';
  const m = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  final d = DateTime.fromMillisecondsSinceEpoch(ts.toInt() * 1000);
  return '${m[d.month - 1]} ${d.day}, ${d.year}';
}

/// Keeps content readable on tablets and TVs instead of stretching edge to edge.
class MaxWidth extends StatelessWidget {
  final Widget child;
  final double width;
  const MaxWidth({super.key, required this.child, this.width = 1100});
  @override
  Widget build(BuildContext context) => Align(alignment: Alignment.topCenter, child: ConstrainedBox(constraints: BoxConstraints(maxWidth: width), child: child));
}

class NetImage extends StatelessWidget {
  final String url;
  final double? width, height;
  final BoxFit fit;
  final double radius;
  const NetImage(this.url, {super.key, this.width, this.height, this.fit = BoxFit.cover, this.radius = 0});

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final box = Container(width: width, height: height, color: p.soft, child: const Center(child: Opacity(opacity: 0.35, child: CatMark(size: 28))));
    if (url.isEmpty) return ClipRRect(borderRadius: BorderRadius.circular(radius), child: box);
    return ClipRRect(
      borderRadius: BorderRadius.circular(radius),
      child: CachedNetworkImage(
        imageUrl: url,
        width: width,
        height: height,
        fit: fit,
        fadeInDuration: const Duration(milliseconds: 150),
        memCacheWidth: width != null && width!.isFinite ? (width! * 2).round() : 900,
        placeholder: (_, __) => Container(width: width, height: height, color: p.soft),
        errorWidget: (_, __, ___) => box,
      ),
    );
  }
}

class SectionTitle extends StatelessWidget {
  final String text;
  final VoidCallback? onMore;
  const SectionTitle(this.text, {super.key, this.onMore});
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 22, 16, 10),
      child: Row(children: [
        Expanded(child: Text(text, style: serif.copyWith(fontSize: 22, color: p.ink))),
        if (onMore != null) TextButton(onPressed: onMore, child: Text('See all', style: TextStyle(color: p.ink, fontWeight: FontWeight.w700))),
      ]),
    );
  }
}

/// A poster with score badge and title, used in rows and grids.
class PosterCard extends StatelessWidget {
  final Map<String, dynamic> a;
  final double width;
  const PosterCard(this.a, {super.key, this.width = 130});
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final score = a['score'];
    return GestureDetector(
      onTap: () => openAnime(context, a['id'] as int, title: a['title'] as String?),
      child: SizedBox(
        width: width,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Stack(children: [
            NetImage((a['image'] ?? '') as String, width: width, height: width * 1.45, radius: 14),
            if (score != null)
              Positioned(
                left: 8,
                top: 8,
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                  decoration: BoxDecoration(color: const Color(0xCC000000), borderRadius: BorderRadius.circular(20)),
                  child: Text('★ $score', style: const TextStyle(color: Color(0xFFE9B457), fontWeight: FontWeight.w800, fontSize: 12)),
                ),
              ),
          ]),
          const SizedBox(height: 8),
          Text((a['title'] ?? '') as String, maxLines: 2, overflow: TextOverflow.ellipsis, style: serif.copyWith(fontSize: 14, height: 1.2, color: p.ink)),
          const SizedBox(height: 2),
          Text('${a['year'] ?? ''} ${a['format'] ?? ''}'.trim(), style: TextStyle(fontSize: 12, color: p.muted)),
        ]),
      ),
    );
  }
}

class PosterRow extends StatelessWidget {
  final List items;
  const PosterRow(this.items, {super.key});
  @override
  Widget build(BuildContext context) => SizedBox(
        height: 260,
        child: ListView.separated(
          scrollDirection: Axis.horizontal,
          padding: const EdgeInsets.symmetric(horizontal: 16),
          itemCount: items.length,
          separatorBuilder: (_, __) => const SizedBox(width: 12),
          itemBuilder: (_, i) => PosterCard((items[i] as Map).cast<String, dynamic>()),
        ),
      );
}

class NewsCard extends StatelessWidget {
  final Map<String, dynamic> n;
  final double? width;
  final bool compact;
  const NewsCard(this.n, {super.key, this.width, this.compact = false});
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return GestureDetector(
      onTap: () => openNews(context, n['key'] as String),
      child: Container(
        width: width,
        decoration: BoxDecoration(color: p.panel, borderRadius: BorderRadius.circular(18), border: Border.all(color: p.line)),
        clipBehavior: Clip.antiAlias,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
          AspectRatio(aspectRatio: 16 / 9, child: NetImage((n['image'] ?? '') as String, width: double.infinity)),
          Padding(
            padding: const EdgeInsets.all(14),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (n['rumor'] == true || ((n['tag'] ?? '') as String).isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(bottom: 4),
                  child: Wrap(spacing: 6, children: [
                    if (((n['tag'] ?? '') as String).isNotEmpty) _Label(n['tag'] as String, const Color(0xFFB8860B)),
                    if (n['rumor'] == true) const _Label('RUMOR / UNCONFIRMED', Color(0xFFD93025)),
                  ]),
                ),
              Text('${n['source'] ?? ''}${(n['ts'] ?? 0) != 0 && n['source'] != 'Airing schedule' ? ' · ${ago(n['ts'] as num)}' : ''}',
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: p.muted)),
              const SizedBox(height: 6),
              Text((n['title'] ?? '') as String, maxLines: 3, overflow: TextOverflow.ellipsis, style: serif.copyWith(fontSize: 17, height: 1.2, color: p.ink)),
              if (!compact && ((n['summary'] ?? '') as String).isNotEmpty) ...[
                const SizedBox(height: 6),
                Text(n['summary'] as String, maxLines: 2, overflow: TextOverflow.ellipsis, style: TextStyle(color: p.ink2, height: 1.35)),
              ],
            ]),
          ),
        ]),
      ),
    );
  }
}

class ErrorView extends StatelessWidget {
  final String message;
  final VoidCallback onRetry;
  const ErrorView(this.message, this.onRetry, {super.key});
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(28),
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Icon(Icons.cloud_off_rounded, size: 52, color: p.muted),
          const SizedBox(height: 14),
          Text(message, textAlign: TextAlign.center, style: TextStyle(color: p.ink2, fontSize: 15)),
          const SizedBox(height: 18),
          FilledButton.icon(onPressed: onRetry, icon: const Icon(Icons.refresh), label: const Text('Try again')),
        ]),
      ),
    );
  }
}

/// Grey placeholder that gently pulses while content loads.
class Skeleton extends StatefulWidget {
  final double? width, height;
  final double radius;
  const Skeleton({super.key, this.width, this.height, this.radius = 14});
  @override
  State<Skeleton> createState() => _SkeletonState();
}

class _SkeletonState extends State<Skeleton> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(vsync: this, duration: const Duration(milliseconds: 1100))..repeat(reverse: true);
  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return AnimatedBuilder(
      animation: _c,
      builder: (_, __) => Container(
        width: widget.width,
        height: widget.height,
        decoration: BoxDecoration(color: Color.lerp(p.soft, p.line, Curves.easeInOut.transform(_c.value)), borderRadius: BorderRadius.circular(widget.radius)),
      ),
    );
  }
}

class ListSkeleton extends StatelessWidget {
  const ListSkeleton({super.key});
  @override
  Widget build(BuildContext context) => ListView(physics: const NeverScrollableScrollPhysics(), padding: const EdgeInsets.all(16), children: [
        const Skeleton(height: 190, radius: 22),
        const SizedBox(height: 22),
        const Skeleton(width: 160, height: 22),
        const SizedBox(height: 12),
        SizedBox(
            height: 200,
            child: ListView(scrollDirection: Axis.horizontal, physics: const NeverScrollableScrollPhysics(), children: [
              for (var i = 0; i < 5; i++) const Padding(padding: EdgeInsets.only(right: 12), child: Skeleton(width: 130, height: 200)),
            ])),
        const SizedBox(height: 22),
        const Skeleton(height: 120),
      ]);
}

/// Loads data, shows a skeleton while waiting, an error with retry on failure, and pull-to-refresh on success.
class AsyncView extends StatefulWidget {
  final Future<Map<String, dynamic>> Function(bool force) load;
  final Widget Function(BuildContext, Map<String, dynamic>) builder;
  final Widget skeleton;
  const AsyncView({super.key, required this.load, required this.builder, this.skeleton = const ListSkeleton()});
  @override
  State<AsyncView> createState() => _AsyncViewState();
}

class _AsyncViewState extends State<AsyncView> {
  late Future<Map<String, dynamic>> _f;
  @override
  void initState() {
    super.initState();
    _f = widget.load(false);
  }

  Future<void> _refresh() async {
    final f = widget.load(true);
    setState(() => _f = f);
    try {
      await f;
    } catch (_) {}
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<Map<String, dynamic>>(
        future: _f,
        builder: (c, snap) {
          if (snap.connectionState != ConnectionState.done) return widget.skeleton;
          if (snap.hasError) return ErrorView(snap.error.toString(), _refresh);
          return TweenAnimationBuilder<double>(
            tween: Tween(begin: 0, end: 1),
            duration: const Duration(milliseconds: 350),
            curve: Curves.easeOut,
            builder: (_, v, child) => Opacity(opacity: v, child: Transform.translate(offset: Offset(0, 12 * (1 - v)), child: child)),
            child: RefreshIndicator(onRefresh: _refresh, child: widget.builder(c, snap.data!)),
          );
        },
      );
}

class LoginPrompt extends StatelessWidget {
  final String text;
  final VoidCallback onLogin;
  const LoginPrompt(this.text, this.onLogin, {super.key});
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(28),
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Icon(Icons.lock_outline_rounded, size: 52, color: p.muted),
          const SizedBox(height: 14),
          Text(text, textAlign: TextAlign.center, style: serif.copyWith(fontSize: 20, color: p.ink)),
          const SizedBox(height: 18),
          FilledButton(onPressed: onLogin, child: const Text('Log in or sign up')),
        ]),
      ),
    );
  }
}

class _Label extends StatelessWidget {
  final String t;
  final Color c;
  const _Label(this.t, this.c);
  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
        decoration: BoxDecoration(borderRadius: BorderRadius.circular(6), border: Border.all(color: c)),
        child: Text(t, style: TextStyle(color: c, fontSize: 10.5, fontWeight: FontWeight.w800, letterSpacing: .4)),
      );
}


/// Simple Instagram / YouTube glyphs drawn in code. kind: 'instagram' or 'youtube'.
class SocialIcon extends StatelessWidget {
  final String kind;
  final double size;
  final Color? color;
  const SocialIcon(this.kind, {super.key, this.size = 22, this.color});
  @override
  Widget build(BuildContext context) =>
      CustomPaint(size: Size(size, size), painter: _SocialPainter(kind, color ?? Pal.of(context).ink));
}

class _SocialPainter extends CustomPainter {
  final String kind;
  final Color c;
  _SocialPainter(this.kind, this.c);
  @override
  void paint(Canvas canvas, Size s) {
    final w = s.width;
    final line = Paint()
      ..color = c
      ..style = PaintingStyle.stroke
      ..strokeWidth = w * 0.09
      ..strokeCap = StrokeCap.round
      ..isAntiAlias = true;
    final fill = Paint()
      ..color = c
      ..isAntiAlias = true;
    if (kind == 'instagram') {
      canvas.drawRRect(RRect.fromRectAndRadius(Rect.fromLTWH(w * .08, w * .08, w * .84, w * .84), Radius.circular(w * .25)), line);
      canvas.drawCircle(Offset(w / 2, w / 2), w * .2, line);
      canvas.drawCircle(Offset(w * .74, w * .26), w * .055, fill);
    } else {
      canvas.drawRRect(RRect.fromRectAndRadius(Rect.fromLTWH(w * .04, w * .2, w * .92, w * .6), Radius.circular(w * .18)), line);
      final tri = Path()
        ..moveTo(w * .42, w * .36)
        ..lineTo(w * .42, w * .64)
        ..lineTo(w * .66, w * .5)
        ..close();
      canvas.drawPath(tri, fill);
    }
  }

  @override
  bool shouldRepaint(covariant _SocialPainter old) => old.kind != kind || old.c != c;
}
