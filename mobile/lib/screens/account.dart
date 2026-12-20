import 'dart:convert';

import 'package:flutter/material.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';
import 'about.dart';
import 'auth.dart';
import 'notifications.dart';

export 'auth.dart' show openAuth;

class AccountScreen extends StatelessWidget {
  const AccountScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return ValueListenableBuilder<int>(
      valueListenable: Api.authChanged,
      builder: (context, _, __) => Scaffold(
        appBar: AppBar(title: Text('Me', style: serif.copyWith(fontSize: 24, color: p.ink))),
        body: MaxWidth(
          width: 700,
          child: ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 120), children: [
            if (Api.loggedIn) const _Profile() else _GuestCard(),
            const SizedBox(height: 22),
            Text('Settings', style: serif.copyWith(fontSize: 20, color: p.ink)),
            const SizedBox(height: 10),
            const _Settings(),
            if (Api.loggedIn) ...[
              const SizedBox(height: 16),
              OutlinedButton.icon(
                onPressed: () async {
                  await Api.logout();
                  if (context.mounted) toast(context, 'You are logged out');
                },
                icon: const Icon(Icons.logout_rounded),
                label: const Text('Log out'),
              ),
              const SizedBox(height: 8),
              TextButton.icon(
                onPressed: () async {
                  await Api.logout();
                  if (context.mounted) await openAuth(context);
                },
                icon: const Icon(Icons.switch_account_outlined),
                label: const Text('Switch account'),
              ),
            ],
            const SizedBox(height: 22),
            Center(child: Text('Zenith Verse app 1.1', style: TextStyle(color: p.muted, fontSize: 12))),
          ]),
        ),
      ),
    );
  }
}

class _GuestCard extends StatelessWidget {
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Container(
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(color: p.panel, borderRadius: BorderRadius.circular(22), border: Border.all(color: p.line)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('Make it yours', style: serif.copyWith(fontSize: 24, color: p.ink)),
        const SizedBox(height: 6),
        Text('Create a free account to save anime, write reviews and get airing alerts.', style: TextStyle(color: p.ink2, height: 1.4)),
        const SizedBox(height: 14),
        FilledButton(onPressed: () => openAuth(context), child: const Text('Log in or sign up')),
      ]),
    );
  }
}

class _Profile extends StatefulWidget {
  const _Profile();
  @override
  State<_Profile> createState() => _ProfileState();
}

class _ProfileState extends State<_Profile> {
  Map<String, dynamic>? _stats;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await Api.get('/api/v1/me');
      if (mounted) setState(() => _stats = (d['stats'] as Map).cast<String, dynamic>());
    } catch (_) {}
  }

  Future<void> _editBio() async {
    final c = TextEditingController(text: (Api.user?['bio'] ?? '') as String);
    final text = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('About you'),
        content: TextField(controller: c, maxLength: 300, maxLines: 4, decoration: const InputDecoration(hintText: 'A line about your anime taste')),
        actions: [TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')), FilledButton(onPressed: () => Navigator.pop(ctx, c.text), child: const Text('Save'))],
      ),
    );
    if (text == null) return;
    try {
      final d = await Api.send('POST', '/api/v1/me', {'bio': text});
      Api.user = (d['user'] as Map).cast<String, dynamic>();
      await Api.prefs.setString('user', jsonEncode(Api.user));
      if (mounted) setState(() {});
    } catch (e) {
      if (mounted) toast(context, e.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final u = Api.user!;
    final name = (u['displayName'] ?? u['username']) as String;
    final avatar = (u['avatar'] ?? '') as String;
    final email = (u['email'] ?? '') as String;
    return Container(
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(color: p.panel, borderRadius: BorderRadius.circular(22), border: Border.all(color: p.line)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          avatar.isNotEmpty
              ? ClipOval(child: NetImage(avatar, width: 64, height: 64))
              : CircleAvatar(radius: 32, backgroundColor: p.btn, child: Text(name.substring(0, 1).toUpperCase(), style: TextStyle(color: p.btnInk, fontSize: 26, fontWeight: FontWeight.w800))),
          const SizedBox(width: 14),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(name, style: serif.copyWith(fontSize: 24, color: p.ink)),
              Text('@${u['username']} · joined ${u['joined'] ?? ''}', style: TextStyle(color: p.muted), maxLines: 1, overflow: TextOverflow.ellipsis),
              if (email.isNotEmpty) Text(email, style: TextStyle(color: p.muted, fontSize: 12.5), maxLines: 1, overflow: TextOverflow.ellipsis),
            ]),
          ),
          IconButton(tooltip: 'Edit bio', onPressed: _editBio, icon: const Icon(Icons.edit_outlined)),
        ]),
        if (((u['bio'] ?? '') as String).isNotEmpty) Padding(padding: const EdgeInsets.only(top: 12), child: Text(u['bio'] as String, style: TextStyle(color: p.ink2, height: 1.4))),
        const SizedBox(height: 10),
        Wrap(spacing: 8, children: [
          TextButton.icon(onPressed: () async { await changeEmailFlow(context); if (mounted) setState(() {}); }, icon: const Icon(Icons.alternate_email_rounded, size: 18), label: Text(email.isEmpty ? 'Add email' : 'Change email')),
        ]),
        Row(children: [
          _Stat('${_stats?['list'] ?? '–'}', 'In my list'),
          _Stat('${_stats?['reviews'] ?? '–'}', 'Reviews'),
        ]),
      ]),
    );
  }
}

class _Stat extends StatelessWidget {
  final String n, label;
  const _Stat(this.n, this.label);
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Expanded(
      child: Column(children: [
        Text(n, style: serif.copyWith(fontSize: 26, color: p.ink)),
        Text(label, style: TextStyle(color: p.muted, fontSize: 12)),
      ]),
    );
  }
}

class _Settings extends StatefulWidget {
  const _Settings();
  @override
  State<_Settings> createState() => _SettingsState();
}

class _SettingsState extends State<_Settings> {
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Container(
      decoration: BoxDecoration(color: p.panel, borderRadius: BorderRadius.circular(18), border: Border.all(color: p.line)),
      child: Column(children: [
        Padding(
          padding: const EdgeInsets.all(14),
          child: Row(children: [
            Icon(Icons.brightness_6_outlined, color: p.ink),
            const SizedBox(width: 12),
            const Expanded(child: Text('Appearance', style: TextStyle(fontWeight: FontWeight.w700))),
            ValueListenableBuilder<ThemeMode>(
              valueListenable: Api.themeMode,
              builder: (_, mode, __) => SegmentedButton<ThemeMode>(
                showSelectedIcon: false,
                style: const ButtonStyle(visualDensity: VisualDensity.compact),
                segments: const [
                  ButtonSegment(value: ThemeMode.light, label: Text('Light')),
                  ButtonSegment(value: ThemeMode.dark, label: Text('Dark')),
                  ButtonSegment(value: ThemeMode.system, label: Text('Auto')),
                ],
                selected: {mode},
                onSelectionChanged: (s) => Api.setTheme(s.first),
              ),
            ),
          ]),
        ),
        Divider(height: 1, color: p.line),
        SwitchListTile(
          value: Api.alertsOn,
          onChanged: (v) async {
            await Api.setAlerts(v);
            setState(() {});
          },
          secondary: Icon(Icons.notifications_active_outlined, color: p.ink),
          title: const Text('Airing & news alerts', style: TextStyle(fontWeight: FontWeight.w700)),
          subtitle: const Text('Show the red dot for new stories and episodes'),
        ),
        Divider(height: 1, color: p.line),
        ListTile(
          leading: Icon(Icons.menu_book_outlined, color: p.ink),
          title: const Text('About anime', style: TextStyle(fontWeight: FontWeight.w700)),
          trailing: const Icon(Icons.chevron_right_rounded),
          onTap: () => Navigator.of(context).push(slideRoute(const AboutAnimeScreen())),
        ),
        Divider(height: 1, color: p.line),
        ListTile(
          leading: Icon(Icons.notifications_none_rounded, color: p.ink),
          title: const Text('Notifications', style: TextStyle(fontWeight: FontWeight.w700)),
          trailing: const Icon(Icons.chevron_right_rounded),
          onTap: () => Navigator.of(context).push(slideRoute(const NotificationsScreen())),
        ),
      ]),
    );
  }
}
