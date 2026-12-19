import 'dart:convert';

import 'package:flutter/material.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';
import 'notifications.dart';

/// Opens the login / sign-up screen. Completes with true when the person is signed in.
Future<bool?> openAuth(BuildContext context) => Navigator.of(context).push<bool>(slideRoute(const AuthScreen()));

class AuthScreen extends StatefulWidget {
  const AuthScreen({super.key});
  @override
  State<AuthScreen> createState() => _AuthScreenState();
}

class _AuthScreenState extends State<AuthScreen> {
  final _user = TextEditingController(), _pass = TextEditingController(), _cap = TextEditingController();
  bool _signup = false, _busy = false, _needCaptcha = false, _show = false;
  String? _capToken, _capImage, _capQuestion, _error;

  @override
  void initState() {
    super.initState();
    _newCaptcha(); // sign-up always needs the human check; log-in only after failed attempts
  }

  @override
  void dispose() {
    _user.dispose();
    _pass.dispose();
    _cap.dispose();
    super.dispose();
  }

  Future<void> _newCaptcha() async {
    try {
      final d = await Api.get('/api/v1/captcha');
      if (!mounted) return;
      setState(() {
        _capToken = d['token'] as String;
        final img = (d['image'] ?? '') as String;
        _capImage = img.isEmpty ? null : img;
        _capQuestion = (d['question'] ?? '') as String;
        _cap.clear();
      });
    } catch (_) {}
  }

  Future<void> _submit() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final needs = _signup || _needCaptcha;
      if (_signup) {
        await Api.register(_user.text.trim(), _pass.text, _capToken ?? '', _cap.text.trim());
      } else {
        await Api.login(_user.text.trim(), _pass.text, captchaToken: needs ? _capToken : null, captchaAnswer: needs ? _cap.text.trim() : null);
      }
      if (mounted) Navigator.of(context).pop(true);
    } on ApiError catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.message;
        _busy = false;
        if (e.body?['needCaptcha'] == true) _needCaptcha = true;
      });
      _newCaptcha();
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final showCaptcha = _signup || _needCaptcha;
    return Scaffold(
      appBar: AppBar(leading: IconButton(icon: const Icon(Icons.close_rounded), onPressed: () => Navigator.of(context).pop(false))),
      body: MaxWidth(
        width: 460,
        child: ListView(padding: const EdgeInsets.all(20), children: [
          Text(_signup ? 'Join Zenith Verse' : 'Welcome back', style: serif.copyWith(fontSize: 32, color: p.ink)),
          const SizedBox(height: 6),
          Text(_signup ? 'Pick a username and password. No email needed.' : 'Log in to sync your list and reviews.', style: TextStyle(color: p.muted)),
          const SizedBox(height: 22),
          TextField(controller: _user, autocorrect: false, textInputAction: TextInputAction.next, autofillHints: const [AutofillHints.username], decoration: const InputDecoration(labelText: 'Username')),
          const SizedBox(height: 12),
          TextField(
            controller: _pass,
            obscureText: !_show,
            autofillHints: [_signup ? AutofillHints.newPassword : AutofillHints.password],
            decoration: InputDecoration(
              labelText: _signup ? 'Password (8+ characters)' : 'Password',
              suffixIcon: IconButton(icon: Icon(_show ? Icons.visibility_off_outlined : Icons.visibility_outlined), onPressed: () => setState(() => _show = !_show)),
            ),
          ),
          if (showCaptcha) ...[
            const SizedBox(height: 16),
            Text('Human check', style: TextStyle(fontWeight: FontWeight.w700, color: p.ink)),
            const SizedBox(height: 8),
            Row(children: [
              if (_capImage != null)
                ClipRRect(borderRadius: BorderRadius.circular(10), child: Image.memory(base64Decode(_capImage!.split(',').last), height: 64, gaplessPlayback: true))
              else
                Text(_capQuestion ?? '', style: serif.copyWith(fontSize: 22, color: p.ink)),
              const SizedBox(width: 8),
              IconButton(tooltip: 'New image', onPressed: _newCaptcha, icon: const Icon(Icons.refresh_rounded)),
            ]),
            const SizedBox(height: 8),
            TextField(controller: _cap, autocorrect: false, textCapitalization: TextCapitalization.characters, decoration: const InputDecoration(hintText: 'Type the characters you see')),
          ],
          if (_error != null) Padding(padding: const EdgeInsets.only(top: 14), child: Text(_error!, style: const TextStyle(color: Color(0xFFD93025), fontWeight: FontWeight.w600))),
          const SizedBox(height: 20),
          FilledButton(onPressed: _busy ? null : _submit, child: Text(_busy ? 'Please wait…' : (_signup ? 'Create account' : 'Log in'))),
          const SizedBox(height: 10),
          TextButton(
            onPressed: () => setState(() {
              _signup = !_signup;
              _error = null;
              _newCaptcha();
            }),
            child: Text(_signup ? 'Already a member? Log in' : 'New here? Create an account', style: TextStyle(color: p.ink, fontWeight: FontWeight.w700)),
          ),
        ]),
      ),
    );
  }
}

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
            ],
            const SizedBox(height: 22),
            Center(child: Text('Zenith Verse app 1.0 · data from AniList', style: TextStyle(color: p.muted, fontSize: 12))),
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
    final name = u['username'] as String;
    return Container(
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(color: p.panel, borderRadius: BorderRadius.circular(22), border: Border.all(color: p.line)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          CircleAvatar(radius: 32, backgroundColor: p.btn, child: Text(name.substring(0, 1).toUpperCase(), style: TextStyle(color: p.btnInk, fontSize: 26, fontWeight: FontWeight.w800))),
          const SizedBox(width: 14),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(name, style: serif.copyWith(fontSize: 24, color: p.ink)),
              Text('Joined ${u['joined'] ?? ''}', style: TextStyle(color: p.muted)),
            ]),
          ),
          IconButton(tooltip: 'Edit bio', onPressed: _editBio, icon: const Icon(Icons.edit_outlined)),
        ]),
        if (((u['bio'] ?? '') as String).isNotEmpty) Padding(padding: const EdgeInsets.only(top: 12), child: Text(u['bio'] as String, style: TextStyle(color: p.ink2, height: 1.4))),
        const SizedBox(height: 14),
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
          leading: Icon(Icons.notifications_none_rounded, color: p.ink),
          title: const Text('Notifications', style: TextStyle(fontWeight: FontWeight.w700)),
          trailing: const Icon(Icons.chevron_right_rounded),
          onTap: () => Navigator.of(context).push(slideRoute(const NotificationsScreen())),
        ),
      ]),
    );
  }
}
