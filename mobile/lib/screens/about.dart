import 'package:flutter/material.dart';

import '../theme.dart';

/// Short, evergreen guide to anime (static reading, not live data).
class AboutAnimeScreen extends StatelessWidget {
  const AboutAnimeScreen({super.key});

  static const _sections = [
    ['What is anime?', 'Anime is animation made in Japan. It covers every audience and style, from children\'s adventures to dark thrillers, sports, romance and science fiction. Many series adapt manga (Japanese comics) or light novels.'],
    ['A short history', 'Japanese animation dates back to the 1910s. Osamu Tezuka\'s Astro Boy (1963) set the television style. The 1980s brought feature films and home video, the 1990s and 2000s took anime worldwide, and the 2010s onward grew with streaming and simulcasts.'],
    ['Genres and demographics', 'Shonen targets young boys (action, friendship), shojo targets young girls (romance, drama), seinen and josei target adults. Isekai, mecha, slice of life, sports and horror are popular themes.'],
    ['How anime is made', 'A committee of publishers, studios and sponsors funds a season. A studio such as MAPPA, Science SARU or Kyoto Animation handles storyboards, key animation, backgrounds, colour, sound and editing. TV seasons usually run 12 or 24 episodes.'],
    ['Seasons and release', 'Anime airs in four seasons a year: Winter, Spring, Summer and Fall. Movies are released in theatres first and reach streaming later.'],
    ['Manga and culture', 'Manga is usually published weekly or monthly in magazines like Weekly Shonen Jump. Events such as Jump Festa, Anime Japan and Comiket are where big announcements happen.'],
    ['Watching legally', 'Zenith Verse does not host episodes. Each anime page lists official streaming services when they are known. Using licensed services supports the creators.'],
  ];

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Scaffold(
      appBar: AppBar(title: Text('About anime', style: serif.copyWith(fontSize: 24, color: p.ink))),
      body: ListView(padding: const EdgeInsets.all(20), children: [
        for (final s in _sections) ...[
          Text(s[0], style: serif.copyWith(fontSize: 21, color: p.ink)),
          const SizedBox(height: 6),
          Text(s[1], style: TextStyle(height: 1.55, color: p.ink2, fontSize: 15.5)),
          const SizedBox(height: 22),
        ],
      ]),
    );
  }
}
