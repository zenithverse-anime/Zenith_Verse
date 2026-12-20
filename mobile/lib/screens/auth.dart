import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api.dart';
import '../theme.dart';
import '../widgets.dart';

/// Opens the login / sign-up screen. Completes with true when the person is signed in.
Future<bool?> openAuth(BuildContext context) => Navigator.of(context).push<bool>(slideRoute(const AuthScreen()));

final _emailRe = RegExp(r"^[^@\s]+@[^@\s]+\.[^@\s]+$");

/// Four-colour Google "G" mark drawn in code (no image file needed).
class GoogleG extends StatelessWidget {
  final double size;
  const GoogleG({super.key, this.size = 22});
  @override
  Widget build(BuildContext context) => CustomPaint(size: Size(size, size), painter: _GPainter());
}

class _GPainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size s) {
    final w = s.width * 0.2;
    final r = (s.width - w) / 2;
    final c = Offset(s.width / 2, s.height / 2);
    final rect = Rect.fromCircle(center: c, radius: r);
    double rad(double deg) => deg * math.pi / 180;
    void arc(Color col, double from, double to) {
      final p = Paint()
        ..color = col
        ..style = PaintingStyle.stroke
        ..strokeWidth = w
        ..isAntiAlias = true;
      canvas.drawArc(rect, rad(from), rad(to - from), false, p);
    }

    arc(const Color(0xFFEA4335), 215, 318);
    arc(const Color(0xFFFBBC05), 135, 215);
    arc(const Color(0xFF34A853), 45, 135);
    arc(const Color(0xFF4285F4), -2, 45);
    final bar = Paint()..color = const Color(0xFF4285F4);
    canvas.drawRect(Rect.fromLTRB(c.dx - 0.5, c.dy - w / 2, c.dx + r + w / 2, c.dy + w / 2), bar);
  }

  @override
  bool shouldRepaint(covariant CustomPainter old) => false;
}

class GoogleButton extends StatelessWidget {
  final VoidCallback? onPressed;
  final bool busy;
  const GoogleButton({super.key, required this.onPressed, this.busy = false});
  @override
  Widget build(BuildContext context) {
    final dark = Theme.of(context).brightness == Brightness.dark;
    final bg = dark ? const Color(0xFF131314) : Colors.white;
    final fg = dark ? const Color(0xFFE3E3E3) : const Color(0xFF1F1F1F);
    return SizedBox(
      height: 52,
      child: OutlinedButton(
        onPressed: onPressed,
        style: OutlinedButton.styleFrom(
          backgroundColor: bg,
          foregroundColor: fg,
          side: BorderSide(color: dark ? const Color(0xFF8E918F) : const Color(0xFF747775)),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(26)),
        ),
        child: busy
            ? SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.4, color: fg))
            : Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                const GoogleG(size: 22),
                const SizedBox(width: 12),
                Text('Continue with Google', style: TextStyle(color: fg, fontWeight: FontWeight.w600, fontSize: 16)),
              ]),
      ),
    );
  }
}

class _Busy extends StatelessWidget {
  final bool busy;
  final String label;
  const _Busy(this.busy, this.label);
  @override
  Widget build(BuildContext context) => busy
      ? const SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.4, color: Colors.white))
      : Text(label);
}

class _ErrorText extends StatelessWidget {
  final String? text;
  const _ErrorText(this.text);
  @override
  Widget build(BuildContext context) => text == null
      ? const SizedBox.shrink()
      : Padding(
          padding: const EdgeInsets.only(top: 14),
          child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Icon(Icons.error_outline_rounded, size: 18, color: Color(0xFFD93025)),
            const SizedBox(width: 8),
            Expanded(child: Text(text!, style: const TextStyle(color: Color(0xFFD93025), fontWeight: FontWeight.w600))),
          ]),
        );
}

class AuthScreen extends StatefulWidget {
  const AuthScreen({super.key});
  @override
  State<AuthScreen> createState() => _AuthScreenState();
}

class _AuthScreenState extends State<AuthScreen> {
  final _id = TextEditingController(), _user = TextEditingController(), _email = TextEditingController();
  final _pass = TextEditingController(), _cap = TextEditingController();
  bool _signup = false, _busy = false, _gBusy = false, _needCaptcha = false, _show = false;
  String? _capToken, _capImage, _capQuestion, _error;

  @override
  void initState() {
    super.initState();
    _newCaptcha();
  }

  @override
  void dispose() {
    for (final c in [_id, _user, _email, _pass, _cap]) {
      c.dispose();
    }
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

  String? _validate() {
    if (_signup) {
      final u = _user.text.trim();
      if (!RegExp(r'^[A-Za-z0-9_.-]{3,30}$').hasMatch(u)) return 'Username must be 3–30 characters: letters, numbers, dot, dash or underscore.';
      if (!_emailRe.hasMatch(_email.text.trim())) return 'Enter a valid email address, like name@example.com.';
      if (_pass.text.length < 8) return 'Password must be at least 8 characters.';
      if (_cap.text.trim().isEmpty) return 'Type the characters from the human check image.';
    } else {
      if (_id.text.trim().isEmpty) return 'Enter your username or email.';
      if (_pass.text.isEmpty) return 'Enter your password.';
    }
    return null;
  }

  Future<void> _submit() async {
    final bad = _validate();
    if (bad != null) {
      setState(() => _error = bad);
      return;
    }
    FocusScope.of(context).unfocus();
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      if (_signup) {
        final email = _email.text.trim().toLowerCase();
        await Api.emailRegister(_user.text.trim(), email, _pass.text, _capToken ?? '', _cap.text.trim());
        if (!mounted) return;
        setState(() => _busy = false);
        await _goVerify(email);
        return;
      }
      await Api.login(_id.text.trim(), _pass.text,
          captchaToken: _needCaptcha ? _capToken : null, captchaAnswer: _needCaptcha ? _cap.text.trim() : null);
      if (mounted) Navigator.of(context).pop(true);
    } on ApiError catch (e) {
      if (!mounted) return;
      if (e.body?['needVerify'] == true) {
        setState(() => _busy = false);
        await _goVerify((e.body?['email'] ?? _id.text.trim()).toString());
        return;
      }
      setState(() {
        _error = e.message;
        _busy = false;
        if (e.body?['needCaptcha'] == true) _needCaptcha = true;
      });
      _newCaptcha();
    }
  }

  Future<void> _goVerify(String email) async {
    final ok = await Navigator.of(context).push<bool>(slideRoute(VerifyEmailScreen(email: email)));
    if (ok == true && mounted) Navigator.of(context).pop(true);
  }

  Future<void> _google() async {
    setState(() {
      _gBusy = true;
      _error = null;
    });
    try {
      await Api.loginWithGoogle();
      if (mounted) Navigator.of(context).pop(true);
    } on ApiError catch (e) {
      if (mounted) {
        setState(() {
          _gBusy = false;
          if (e.message != 'Sign-in cancelled.') _error = e.message;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final showCaptcha = _signup || _needCaptcha;
    return Scaffold(
      appBar: AppBar(leading: IconButton(tooltip: 'Close', icon: const Icon(Icons.close_rounded), onPressed: () => Navigator.of(context).pop(false))),
      body: SafeArea(
        child: MaxWidth(
          width: 460,
          child: AutofillGroup(
            child: ListView(keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag, padding: const EdgeInsets.fromLTRB(20, 0, 20, 28), children: [
              Row(children: [const CatMark(size: 44), const SizedBox(width: 12), Text('Zenith Verse', style: serif.copyWith(fontSize: 26, color: p.ink))]),
              const SizedBox(height: 18),
              Text(_signup ? 'Create your account' : 'Welcome back', style: serif.copyWith(fontSize: 30, color: p.ink)),
              const SizedBox(height: 4),
              Text('Save your list, write reviews and get alerts.', style: TextStyle(color: p.muted)),
              const SizedBox(height: 20),
              GoogleButton(onPressed: (_busy || _gBusy) ? null : _google, busy: _gBusy),
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 18),
                child: Row(children: [
                  Expanded(child: Divider(color: p.line)),
                  Padding(padding: const EdgeInsets.symmetric(horizontal: 12), child: Text('or use email', style: TextStyle(color: p.muted, fontSize: 13))),
                  Expanded(child: Divider(color: p.line)),
                ]),
              ),
              SegmentedButton<bool>(
                showSelectedIcon: false,
                segments: const [ButtonSegment(value: false, label: Text('Log in')), ButtonSegment(value: true, label: Text('Sign up'))],
                selected: {_signup},
                onSelectionChanged: (s) => setState(() {
                  _signup = s.first;
                  _error = null;
                  _newCaptcha();
                }),
              ),
              const SizedBox(height: 16),
              if (_signup) ...[
                TextField(controller: _user, autocorrect: false, enableSuggestions: false, textInputAction: TextInputAction.next, autofillHints: const [AutofillHints.newUsername], decoration: const InputDecoration(labelText: 'Username', prefixIcon: Icon(Icons.person_outline_rounded))),
                const SizedBox(height: 12),
                TextField(controller: _email, autocorrect: false, keyboardType: TextInputType.emailAddress, textInputAction: TextInputAction.next, autofillHints: const [AutofillHints.email], decoration: const InputDecoration(labelText: 'Email (any provider)', prefixIcon: Icon(Icons.mail_outline_rounded))),
              ] else
                TextField(controller: _id, autocorrect: false, enableSuggestions: false, keyboardType: TextInputType.emailAddress, textInputAction: TextInputAction.next, autofillHints: const [AutofillHints.username, AutofillHints.email], decoration: const InputDecoration(labelText: 'Email or username', prefixIcon: Icon(Icons.mail_outline_rounded))),
              const SizedBox(height: 12),
              TextField(
                controller: _pass,
                obscureText: !_show,
                textInputAction: showCaptcha ? TextInputAction.next : TextInputAction.done,
                onSubmitted: (_) {
                  if (!showCaptcha) _submit();
                },
                autofillHints: [_signup ? AutofillHints.newPassword : AutofillHints.password],
                decoration: InputDecoration(
                  labelText: _signup ? 'Password (8+ characters)' : 'Password',
                  prefixIcon: const Icon(Icons.lock_outline_rounded),
                  suffixIcon: IconButton(tooltip: _show ? 'Hide password' : 'Show password', icon: Icon(_show ? Icons.visibility_off_outlined : Icons.visibility_outlined), onPressed: () => setState(() => _show = !_show)),
                ),
              ),
              if (!_signup)
                Align(
                  alignment: Alignment.centerRight,
                  child: TextButton(onPressed: () => Navigator.of(context).push(slideRoute(ForgotPasswordScreen(email: _id.text.contains('@') ? _id.text.trim() : ''))), child: Text('Forgot password?', style: TextStyle(color: p.ink, fontWeight: FontWeight.w700))),
                ),
              if (showCaptcha) ...[
                const SizedBox(height: 10),
                Text('Human check', style: TextStyle(fontWeight: FontWeight.w700, color: p.ink)),
                const SizedBox(height: 8),
                Row(children: [
                  if (_capImage != null)
                    Flexible(child: ClipRRect(borderRadius: BorderRadius.circular(10), child: Image.memory(base64Decode(_capImage!.split(',').last), height: 64, gaplessPlayback: true)))
                  else
                    Text(_capQuestion ?? '', style: serif.copyWith(fontSize: 22, color: p.ink)),
                  const SizedBox(width: 8),
                  IconButton(tooltip: 'New image', onPressed: _newCaptcha, icon: const Icon(Icons.refresh_rounded)),
                ]),
                const SizedBox(height: 8),
                TextField(controller: _cap, autocorrect: false, textCapitalization: TextCapitalization.characters, textInputAction: TextInputAction.done, onSubmitted: (_) => _submit(), decoration: const InputDecoration(hintText: 'Type the characters you see')),
              ],
              _ErrorText(_error),
              const SizedBox(height: 18),
              SizedBox(height: 52, child: FilledButton(onPressed: (_busy || _gBusy) ? null : _submit, child: _Busy(_busy, _signup ? 'Create account' : 'Log in'))),
              const SizedBox(height: 8),
              Center(
                child: TextButton(
                  onPressed: () => setState(() {
                    _signup = !_signup;
                    _error = null;
                    _newCaptcha();
                  }),
                  child: Text(_signup ? 'Already a member? Log in' : 'New here? Create an account', style: TextStyle(color: p.ink, fontWeight: FontWeight.w700)),
                ),
              ),
            ]),
          ),
        ),
      ),
    );
  }
}

/// Enter the 6-digit code that was e-mailed. Pops true when the account is verified and signed in.
class VerifyEmailScreen extends StatefulWidget {
  final String email;
  const VerifyEmailScreen({super.key, required this.email});
  @override
  State<VerifyEmailScreen> createState() => _VerifyEmailScreenState();
}

class _VerifyEmailScreenState extends State<VerifyEmailScreen> {
  final _code = TextEditingController();
  bool _busy = false;
  String? _error, _info;
  int _wait = 30;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _tick();
  }

  void _tick() {
    _timer?.cancel();
    _timer = Timer.periodic(const Duration(seconds: 1), (t) {
      if (!mounted) return t.cancel();
      if (_wait <= 0) return t.cancel();
      setState(() => _wait--);
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    _code.dispose();
    super.dispose();
  }

  Future<void> _verify() async {
    if (_code.text.trim().length != 6) {
      setState(() => _error = 'Enter the 6-digit code from the email.');
      return;
    }
    FocusScope.of(context).unfocus();
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await Api.verifyEmail(widget.email, _code.text.trim());
      if (mounted) Navigator.of(context).pop(true);
    } on ApiError catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = e.message;
        });
      }
    }
  }

  Future<void> _resend() async {
    setState(() {
      _error = null;
      _info = null;
    });
    try {
      await Api.resendCode(widget.email);
      if (!mounted) return;
      setState(() {
        _info = 'A new code is on its way.';
        _wait = 30;
      });
      _tick();
    } on ApiError catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Scaffold(
      appBar: AppBar(),
      body: SafeArea(
        child: MaxWidth(
          width: 460,
          child: ListView(keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag, padding: const EdgeInsets.all(20), children: [
            Icon(Icons.mark_email_unread_outlined, size: 44, color: p.ink),
            const SizedBox(height: 14),
            Text('Check your email', style: serif.copyWith(fontSize: 30, color: p.ink)),
            const SizedBox(height: 8),
            Text('We sent a 6-digit code to ${widget.email}. It works for 15 minutes. Look in Spam if you do not see it.', style: TextStyle(color: p.ink2, height: 1.4)),
            const SizedBox(height: 22),
            TextField(
              controller: _code,
              autofocus: true,
              keyboardType: TextInputType.number,
              textAlign: TextAlign.center,
              maxLength: 6,
              inputFormatters: [FilteringTextInputFormatter.digitsOnly],
              autofillHints: const [AutofillHints.oneTimeCode],
              onChanged: (v) {
                if (v.length == 6) _verify();
              },
              style: const TextStyle(fontSize: 28, letterSpacing: 8, fontWeight: FontWeight.w700),
              decoration: const InputDecoration(counterText: '', hintText: '000000'),
            ),
            _ErrorText(_error),
            if (_info != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_info!, style: TextStyle(color: p.ink2, fontWeight: FontWeight.w600))),
            const SizedBox(height: 18),
            SizedBox(height: 52, child: FilledButton(onPressed: _busy ? null : _verify, child: _Busy(_busy, 'Verify and continue'))),
            const SizedBox(height: 8),
            Center(child: TextButton(onPressed: _wait > 0 ? null : _resend, child: Text(_wait > 0 ? 'Send a new code in ${_wait}s' : 'Send a new code', style: TextStyle(color: _wait > 0 ? p.muted : p.ink, fontWeight: FontWeight.w700)))),
          ]),
        ),
      ),
    );
  }
}

/// Forgot password: 1) email  2) code + new password.
class ForgotPasswordScreen extends StatefulWidget {
  final String email;
  const ForgotPasswordScreen({super.key, this.email = ''});
  @override
  State<ForgotPasswordScreen> createState() => _ForgotPasswordScreenState();
}

class _ForgotPasswordScreenState extends State<ForgotPasswordScreen> {
  late final TextEditingController _email = TextEditingController(text: widget.email);
  final _code = TextEditingController(), _pass = TextEditingController();
  bool _sent = false, _busy = false, _show = false;
  String? _error;

  @override
  void dispose() {
    _email.dispose();
    _code.dispose();
    _pass.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final e = _email.text.trim().toLowerCase();
    if (!_emailRe.hasMatch(e)) {
      setState(() => _error = 'Enter the email address of your account.');
      return;
    }
    FocusScope.of(context).unfocus();
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await Api.forgotPassword(e);
      if (mounted) {
        setState(() {
          _busy = false;
          _sent = true;
        });
      }
    } on ApiError catch (x) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = x.message;
        });
      }
    }
  }

  Future<void> _reset() async {
    if (_code.text.trim().length != 6) {
      setState(() => _error = 'Enter the 6-digit code from the email.');
      return;
    }
    if (_pass.text.length < 8) {
      setState(() => _error = 'Password must be at least 8 characters.');
      return;
    }
    FocusScope.of(context).unfocus();
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await Api.resetPassword(_email.text.trim().toLowerCase(), _code.text.trim(), _pass.text);
      if (!mounted) return;
      toast(context, 'Password changed. Log in with your new password.');
      Navigator.of(context).pop();
    } on ApiError catch (x) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = x.message;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Scaffold(
      appBar: AppBar(),
      body: SafeArea(
        child: MaxWidth(
          width: 460,
          child: ListView(keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag, padding: const EdgeInsets.all(20), children: [
            Icon(Icons.lock_reset_rounded, size: 44, color: p.ink),
            const SizedBox(height: 14),
            Text(_sent ? 'Set a new password' : 'Forgot password?', style: serif.copyWith(fontSize: 30, color: p.ink)),
            const SizedBox(height: 8),
            Text(_sent ? 'If that email has an account we sent a 6-digit code. Enter it with your new password.' : 'Enter your account email and we will send you a code.', style: TextStyle(color: p.ink2, height: 1.4)),
            const SizedBox(height: 20),
            TextField(controller: _email, enabled: !_sent, autocorrect: false, keyboardType: TextInputType.emailAddress, decoration: const InputDecoration(labelText: 'Email', prefixIcon: Icon(Icons.mail_outline_rounded))),
            if (_sent) ...[
              const SizedBox(height: 12),
              TextField(controller: _code, keyboardType: TextInputType.number, maxLength: 6, inputFormatters: [FilteringTextInputFormatter.digitsOnly], decoration: const InputDecoration(labelText: '6-digit code', counterText: '', prefixIcon: Icon(Icons.pin_outlined))),
              const SizedBox(height: 12),
              TextField(
                controller: _pass,
                obscureText: !_show,
                autofillHints: const [AutofillHints.newPassword],
                decoration: InputDecoration(
                  labelText: 'New password (8+ characters)',
                  prefixIcon: const Icon(Icons.lock_outline_rounded),
                  suffixIcon: IconButton(tooltip: _show ? 'Hide password' : 'Show password', icon: Icon(_show ? Icons.visibility_off_outlined : Icons.visibility_outlined), onPressed: () => setState(() => _show = !_show)),
                ),
              ),
            ],
            _ErrorText(_error),
            const SizedBox(height: 18),
            SizedBox(height: 52, child: FilledButton(onPressed: _busy ? null : (_sent ? _reset : _send), child: _Busy(_busy, _sent ? 'Change password' : 'Send code'))),
            if (_sent) Center(child: TextButton(onPressed: _busy ? null : () => setState(() { _sent = false; _error = null; }), child: Text('Use a different email', style: TextStyle(color: p.ink, fontWeight: FontWeight.w700)))),
          ]),
        ),
      ),
    );
  }
}

/// Change the registered email: password check, then a code sent to the NEW address.
Future<void> changeEmailFlow(BuildContext context) async {
  final email = TextEditingController(), pass = TextEditingController(), code = TextEditingController();
  var stage = 0, busy = false;
  String? error;
  await showDialog<void>(
    context: context,
    barrierDismissible: false,
    builder: (ctx) => StatefulBuilder(
      builder: (ctx, set) {
        Future<void> go() async {
          set(() {
            busy = true;
            error = null;
          });
          try {
            if (stage == 0) {
              final e = email.text.trim().toLowerCase();
              if (!_emailRe.hasMatch(e)) throw ApiError('Enter a valid email address, like name@example.com.');
              await Api.requestEmailChange(e, pass.text);
              set(() {
                stage = 1;
                busy = false;
              });
            } else {
              await Api.confirmEmailChange(code.text.trim());
              if (ctx.mounted) Navigator.pop(ctx);
              if (context.mounted) toast(context, 'Email updated');
            }
          } on ApiError catch (e) {
            set(() {
              error = e.message;
              busy = false;
            });
          }
        }

        return AlertDialog(
          title: Text(stage == 0 ? 'Change email' : 'Enter the code'),
          content: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (stage == 0) ...[
                TextField(controller: email, keyboardType: TextInputType.emailAddress, autocorrect: false, decoration: const InputDecoration(labelText: 'New email')),
                const SizedBox(height: 10),
                TextField(controller: pass, obscureText: true, decoration: const InputDecoration(labelText: 'Your password')),
              ] else ...[
                Text('We sent a code to ${email.text.trim()}.'),
                const SizedBox(height: 10),
                TextField(controller: code, keyboardType: TextInputType.number, maxLength: 6, inputFormatters: [FilteringTextInputFormatter.digitsOnly], decoration: const InputDecoration(labelText: '6-digit code', counterText: '')),
              ],
              if (error != null) Padding(padding: const EdgeInsets.only(top: 10), child: Text(error!, style: const TextStyle(color: Color(0xFFD93025), fontWeight: FontWeight.w600))),
            ]),
          ),
          actions: [
            TextButton(onPressed: busy ? null : () => Navigator.pop(ctx), child: const Text('Cancel')),
            FilledButton(onPressed: busy ? null : go, child: Text(busy ? 'Please wait…' : (stage == 0 ? 'Send code' : 'Confirm'))),
          ],
        );
      },
    ),
  );
}
