import 'dart:convert';

import 'package:flutter/material.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';
import 'about.dart';
import 'auth.dart';
import 'edit_profile.dart';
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
          child: ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 32), children: [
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
            Center(child: Text('Zenith Verse app 1.3', style: TextStyle(color: p.muted, fontSize: 12))),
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
          IconButton(tooltip: 'Edit profile', onPressed: () async { await Navigator.of(context).push(slideRoute(const EditProfileScreen())); if (mounted) setState(() {}); }, icon: const Icon(Icons.edit_outlined)),
        ]),
        if (((u['bio'] ?? '') as String).isNotEmpty) Padding(padding: const EdgeInsets.only(top: 12), child: Text(u['bio'] as String, style: TextStyle(color: p.ink2, height: 1.4))),
        if (((u['location'] ?? '') as String).isNotEmpty) Padding(padding: const EdgeInsets.only(top: 8), child: Row(children: [Icon(Icons.place_outlined, size: 16, color: p.muted), const SizedBox(width: 4), Text(u['location'] as String, style: TextStyle(color: p.muted))])),
        if (((u['instagram'] ?? '') as String).isNotEmpty || ((u['youtube'] ?? '') as String).isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 10),
            child: Row(children: [
              if (((u['instagram'] ?? '') as String).isNotEmpty) IconButton(tooltip: 'Instagram', onPressed: () => openLink(u['instagram'] as String), icon: const SocialIcon('instagram', size: 26)),
              if (((u['youtube'] ?? '') as String).isNotEmpty) IconButton(tooltip: 'YouTube', onPressed: () => openLink(u['youtube'] as String), icon: const SocialIcon('youtube', size: 28)),
            ]),
          ),
        const SizedBox(height: 4),
        Wrap(spacing: 8, children: [
          if (email.isNotEmpty) TextButton.icon(onPressed: () => Navigator.of(context).push(slideRoute(ForgotPasswordScreen(email: email))), icon: const Icon(Icons.lock_reset_rounded, size: 18), label: const Text('Change password')),
          TextButton.icon(onPressed: () async { await changeEmailFlow(context); if (mounted) setState(() {}); }, icon: const Icon(Icons.alternate_email_rounded, size: 18), label: Text(email.isEmpty ? 'Add email' : 'Change email')),
          TextButton.icon(onPressed: () => _deleteAccount(context), icon: const Icon(Icons.delete_outline_rounded, size: 18), label: const Text('Delete account')),
          TextButton.icon(onPressed: () => openLink('${Api.base}/terms'), icon: const Icon(Icons.description_outlined, size: 18), label: const Text('Terms')),
          TextButton.icon(onPressed: () => openLink('${Api.base}/privacy'), icon: const Icon(Icons.privacy_tip_outlined, size: 18), label: const Text('Privacy')),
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
        if (Api.user?['owner'] == true) ...[
          Divider(height: 1, color: p.line),
          ListTile(
            leading: Icon(Icons.shield_outlined, color: p.ink),
            title: const Text('Owner dashboard', style: TextStyle(fontWeight: FontWeight.w700)),
            subtitle: const Text('Opens the secure owner sign-in in your browser'),
            trailing: const Icon(Icons.open_in_new_rounded, size: 18),
            onTap: () => openLink('${Api.base}/owner'),
          ),
        ],
        Divider(height: 1, color: p.line),
        ListTile(
          leading: SocialIcon('instagram', size: 24, color: p.ink),
          title: const Text('Instagram', style: TextStyle(fontWeight: FontWeight.w700)),
          subtitle: const Text('@jiaxunquotes'),
          trailing: const Icon(Icons.open_in_new_rounded, size: 18),
          onTap: () => openLink('https://www.instagram.com/jiaxunquotes'),
        ),
        Divider(height: 1, color: p.line),
        ListTile(
          leading: SocialIcon('youtube', size: 26, color: p.ink),
          title: const Text('YouTube', style: TextStyle(fontWeight: FontWeight.w700)),
          subtitle: const Text('@JiaxunQuotes7'),
          trailing: const Icon(Icons.open_in_new_rounded, size: 18),
          onTap: () => openLink('https://www.youtube.com/@JiaxunQuotes7'),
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

Future<void> _deleteAccount(BuildContext context) async {
  final pass = TextEditingController();
  var busy = false;
  String? error;
  await showDialog<void>(
    context: context,
    barrierDismissible: false,
    builder: (ctx) => StatefulBuilder(
      builder: (ctx, set) => AlertDialog(
        title: const Text('Delete account?'),
        content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('This permanently removes your account, list, reviews and comments. It cannot be undone.'),
          const SizedBox(height: 12),
          TextField(controller: pass, obscureText: true, decoration: const InputDecoration(labelText: 'Your password')),
          if (error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(error!, style: const TextStyle(color: Colors.red))),
        ]),
        actions: [
          TextButton(onPressed: busy ? null : () => Navigator.pop(ctx), child: const Text('Cancel')),
          TextButton(
            onPressed: busy
                ? null
                : () async {
                    set(() {
                      busy = true;
                      error = null;
                    });
                    try {
                      await Api.deleteAccount(pass.text);
                      await Api.logout();
                      if (ctx.mounted) Navigator.pop(ctx);
                      if (context.mounted) toast(context, 'Account deleted');
                    } on ApiError catch (e) {
                      set(() {
                        error = e.message;
                        busy = false;
                      });
                    } catch (_) {
                      set(() {
                        error = 'Could not delete right now. Please try again.';
                        busy = false;
                      });
                    }
                  },
            child: const Text('Delete', style: TextStyle(color: Colors.red)),
          ),
        ],
      ),
    ),
  );
}
