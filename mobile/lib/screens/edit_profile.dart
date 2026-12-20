import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';

/// Edit username, display name, bio, location, Instagram, YouTube and the profile picture.
class EditProfileScreen extends StatefulWidget {
  const EditProfileScreen({super.key});
  @override
  State<EditProfileScreen> createState() => _EditProfileScreenState();
}

class _EditProfileScreenState extends State<EditProfileScreen> {
  late final Map<String, dynamic> _u = Api.user ?? {};
  late final _username = TextEditingController(text: (_u['username'] ?? '') as String);
  late final _display = TextEditingController(text: (_u['displayName'] == _u['username'] ? '' : (_u['displayName'] ?? '')) as String);
  bool get _owner => _u['owner'] == true;
  late final _bio = TextEditingController(text: (_u['bio'] ?? '') as String);
  late final _loc = TextEditingController(text: (_u['location'] ?? '') as String);
  late final _ig = TextEditingController(text: (_u['instagram'] ?? '') as String);
  late final _yt = TextEditingController(text: (_u['youtube'] ?? '') as String);
  bool _busy = false, _pic = false;
  String? _error;

  @override
  void dispose() {
    for (final c in [_username, _display, _bio, _loc, _ig, _yt]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _pick() async {
    try {
      final f = await ImagePicker().pickImage(source: ImageSource.gallery, maxWidth: 1024, maxHeight: 1024, imageQuality: 88);
      if (f == null) return;
      setState(() {
        _pic = true;
        _error = null;
      });
      await Api.setAvatar(f.path);
      if (mounted) toast(context, 'Picture updated');
    } on ApiError catch (e) {
      if (mounted) setState(() => _error = e.message);
    } catch (_) {
      if (mounted) setState(() => _error = 'Could not open your photos.');
    } finally {
      if (mounted) setState(() => _pic = false);
    }
  }

  Future<void> _removePic() async {
    setState(() => _pic = true);
    try {
      await Api.setAvatar(null);
    } on ApiError catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _pic = false);
    }
  }

  Future<void> _save() async {
    final un = _username.text.trim();
    if (!RegExp(r'^[A-Za-z0-9_.-]{3,30}$').hasMatch(un)) {
      setState(() => _error = 'Username must be 3–30 characters: letters, numbers, dot, dash or underscore.');
      return;
    }
    FocusScope.of(context).unfocus();
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      // Display name, location and social links are owner-only; the server enforces this too.
      await Api.updateProfile({
        'username': un,
        'bio': _bio.text.trim(),
        if (_owner) ...{
          'displayName': _display.text.trim(),
          'location': _loc.text.trim(),
          'instagram': _ig.text.trim(),
          'youtube': _yt.text.trim(),
        },
      });
      if (!mounted) return;
      toast(context, 'Profile saved');
      Navigator.of(context).pop(true);
    } on ApiError catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = e.message;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final u = Api.user ?? {};
    final avatar = (u['avatar'] ?? '') as String;
    final name = ((u['displayName'] ?? u['username'] ?? '?') as String);
    return Scaffold(
      appBar: AppBar(title: Text('Edit profile', style: serif.copyWith(fontSize: 24, color: p.ink))),
      body: SafeArea(
        child: MaxWidth(
          width: 520,
          child: ListView(keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag, padding: const EdgeInsets.fromLTRB(20, 8, 20, 32), children: [
            Center(
              child: Stack(alignment: Alignment.center, children: [
                avatar.isNotEmpty
                    ? ClipOval(child: NetImage(avatar, width: 104, height: 104))
                    : CircleAvatar(radius: 52, backgroundColor: p.btn, child: Text(name.substring(0, 1).toUpperCase(), style: TextStyle(color: p.btnInk, fontSize: 40, fontWeight: FontWeight.w800))),
                if (_pic) const CircularProgressIndicator(),
              ]),
            ),
            const SizedBox(height: 10),
            Row(mainAxisAlignment: MainAxisAlignment.center, children: [
              TextButton.icon(onPressed: _pic ? null : _pick, icon: const Icon(Icons.photo_camera_outlined, size: 18), label: const Text('Change picture')),
              if (avatar.isNotEmpty && u['google'] != true) TextButton(onPressed: _pic ? null : _removePic, child: const Text('Remove')),
            ]),
            const SizedBox(height: 8),
            TextField(controller: _username, autocorrect: false, textInputAction: TextInputAction.next, decoration: const InputDecoration(labelText: 'Username', prefixIcon: Icon(Icons.alternate_email_rounded))),
            const SizedBox(height: 12),
            if (_owner) ...[
            TextField(controller: _display, maxLength: 40, textInputAction: TextInputAction.next, decoration: const InputDecoration(labelText: 'Display name', counterText: '', prefixIcon: Icon(Icons.badge_outlined))),
            const SizedBox(height: 12),
            ],
            TextField(controller: _bio, maxLength: 300, maxLines: 4, minLines: 3, decoration: const InputDecoration(labelText: 'About you', alignLabelWithHint: true, prefixIcon: Icon(Icons.notes_rounded))),
            const SizedBox(height: 12),
            if (_owner) ...[
            TextField(controller: _loc, maxLength: 60, textInputAction: TextInputAction.next, decoration: const InputDecoration(labelText: 'Location (optional)', counterText: '', prefixIcon: Icon(Icons.place_outlined))),
            const SizedBox(height: 12),
            TextField(controller: _ig, autocorrect: false, keyboardType: TextInputType.url, textInputAction: TextInputAction.next, decoration: InputDecoration(labelText: 'Instagram (@name or link)', prefixIcon: Padding(padding: const EdgeInsets.all(14), child: SocialIcon('instagram', size: 20, color: p.muted)))),
            const SizedBox(height: 12),
            TextField(controller: _yt, autocorrect: false, keyboardType: TextInputType.url, textInputAction: TextInputAction.done, decoration: InputDecoration(labelText: 'YouTube (@handle or link)', prefixIcon: Padding(padding: const EdgeInsets.all(14), child: SocialIcon('youtube', size: 20, color: p.muted)))),
            ],
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(top: 14),
                child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Icon(Icons.error_outline_rounded, size: 18, color: Color(0xFFD93025)),
                  const SizedBox(width: 8),
                  Expanded(child: Text(_error!, style: const TextStyle(color: Color(0xFFD93025), fontWeight: FontWeight.w600))),
                ]),
              ),
            const SizedBox(height: 20),
            SizedBox(
              height: 52,
              child: FilledButton(
                onPressed: _busy ? null : _save,
                child: _busy ? SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.4, color: p.btnInk)) : const Text('Save changes'),
              ),
            ),
          ]),
        ),
      ),
    );
  }
}
