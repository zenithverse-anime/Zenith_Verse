import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:google_sign_in/google_sign_in.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import 'config.dart';

class ApiError implements Exception {
  final String message;
  final int status;
  final Map<String, dynamic>? body;
  ApiError(this.message, [this.status = 0, this.body]);
  @override
  String toString() => message;
}

/// Talks to the Zenith Verse server's JSON API. Responses are cached on the phone so screens open instantly
/// and still work (with the last saved data) when the connection is weak.
class Api {
  static const base = String.fromEnvironment('API_BASE', defaultValue: 'https://zenithverse.pythonanywhere.com');

  static late SharedPreferences prefs;
  // The login token lives in the Android Keystore (encrypted), never in plain preferences.
  static const _vault = FlutterSecureStorage(aOptions: AndroidOptions(encryptedSharedPreferences: true));
  static GoogleSignIn? _google;
  static GoogleSignIn get google => _google ??= GoogleSignIn(scopes: const ['email', 'profile'], serverClientId: googleWebClientId.isEmpty ? null : googleWebClientId);
  static String? token;
  static Map<String, dynamic>? user;

  static final themeMode = ValueNotifier<ThemeMode>(ThemeMode.system);
  static final authChanged = ValueNotifier<int>(0);
  static final listChanged = ValueNotifier<int>(0);
  static final unread = ValueNotifier<int>(0);
  static final recent = ValueNotifier<List<Map<String, dynamic>>>([]);

  static void addRecent(int id, String title, String image) {
    final l = recent.value.where((e) => e['id'] != id).toList();
    l.insert(0, {'id': id, 'title': title, 'image': image});
    recent.value = l.take(12).toList();
    prefs.setString('recent', jsonEncode(recent.value));
  }

  static void clearRecent() {
    recent.value = [];
    prefs.remove('recent');
  }

  static bool get loggedIn => token != null && user != null;

  static Future<void> init() async {
    prefs = await SharedPreferences.getInstance();
    try {
      token = await _vault.read(key: 'token');
      final old = prefs.getString('token'); // earlier builds kept it in plain preferences: move it
      if (token == null && old != null) {
        token = old;
        await _vault.write(key: 'token', value: old);
      }
      if (old != null) await prefs.remove('token');
    } catch (_) {
      token = null; // keystore unreadable on this phone: ask the person to log in again
    }
    final u = prefs.getString('user');
    if (u != null) {
      try {
        user = jsonDecode(u) as Map<String, dynamic>;
      } catch (_) {
        user = null;
      }
    }
    if (user == null) token = null;
    try {
      final r = prefs.getString('recent');
      if (r != null) recent.value = (jsonDecode(r) as List).cast<Map>().map((e) => e.cast<String, dynamic>()).toList();
    } catch (_) {}
    themeMode.value = const {
          'light': ThemeMode.light,
          'dark': ThemeMode.dark,
        }[prefs.getString('theme')] ??
        ThemeMode.system;
  }

  static Future<void> setTheme(ThemeMode m) async {
    themeMode.value = m;
    await prefs.setString('theme', m == ThemeMode.light ? 'light' : (m == ThemeMode.dark ? 'dark' : 'system'));
  }

  static bool get alertsOn => prefs.getBool('alerts') ?? true;
  static Future<void> setAlerts(bool v) async {
    await prefs.setBool('alerts', v);
    if (!v) unread.value = 0;
  }

  static Map<String, String> get _headers => {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'User-Agent': 'ZenithVerseApp/1.0 (Android)',
        if (token != null) 'Authorization': 'Bearer $token',
      };

  static Map<String, dynamic> _decode(http.Response r) {
    Map<String, dynamic> data;
    try {
      data = jsonDecode(utf8.decode(r.bodyBytes)) as Map<String, dynamic>;
    } catch (_) {
      throw ApiError(
          r.statusCode == 404
              ? 'The website has not been updated for the app yet (needs Build 21). Update the website, then tap Try again.'
              : 'The server sent an unexpected answer (code ${r.statusCode}). Please try again.',
          r.statusCode);
    }
    if (r.statusCode == 401 && token != null) {
      // token expired or revoked: sign out locally
      logout();
    }
    if (r.statusCode >= 400 || data['ok'] == false) {
      throw ApiError((data['error'] ?? 'Something went wrong.').toString(), r.statusCode, data);
    }
    return data;
  }

  static Future<Map<String, dynamic>> get(String path, {bool cache = false, bool force = false, int ttlSec = 120}) async {
    final key = 'c:$path';
    String? saved;
    if (cache) {
      saved = prefs.getString(key);
      final t = prefs.getInt('$key:t') ?? 0;
      if (!force && saved != null && DateTime.now().millisecondsSinceEpoch - t < ttlSec * 1000) {
        try {
          return jsonDecode(saved) as Map<String, dynamic>;
        } catch (_) {}
      }
    }
    try {
      final r = await http.get(Uri.parse('$base$path'), headers: _headers).timeout(const Duration(seconds: 20));
      final data = _decode(r);
      if (cache) {
        await prefs.setString(key, jsonEncode(data));
        await prefs.setInt('$key:t', DateTime.now().millisecondsSinceEpoch);
      }
      return data;
    } on ApiError {
      rethrow;
    } catch (e) {
      if (saved != null) {
        try {
          return jsonDecode(saved) as Map<String, dynamic>;
        } catch (_) {}
      }
      throw ApiError('No connection. Check your internet and try again.');
    }
  }

  static Future<Map<String, dynamic>> send(String method, String path, [Map<String, dynamic>? body]) async {
    try {
      final uri = Uri.parse('$base$path');
      final req = http.Request(method, uri)
        ..headers.addAll(_headers)
        ..body = jsonEncode(body ?? {});
      final r = await http.Response.fromStream(await req.send().timeout(const Duration(seconds: 20)));
      return _decode(r);
    } on ApiError {
      rethrow;
    } catch (e) {
      throw ApiError('No connection. Check your internet and try again.');
    }
  }

  // ---- account ----
  static Future<void> _startSession(Map<String, dynamic> d) async {
    token = d['token'] as String;
    user = (d['user'] as Map).cast<String, dynamic>();
    try {
      await _vault.write(key: 'token', value: token);
    } catch (_) {}
    await prefs.setString('user', jsonEncode(user));
    authChanged.value++;
    listChanged.value++;
  }

  static Future<void> login(String username, String password, {String? captchaToken, String? captchaAnswer}) async {
    final d = await send('POST', '/api/v1/login', {
      'username': username,
      'password': password,
      if (captchaToken != null) 'captchaToken': captchaToken,
      if (captchaAnswer != null) 'captchaAnswer': captchaAnswer,
    });
    await _startSession(d);
  }

  static Future<void> register(String username, String password, String captchaToken, String captchaAnswer) async {
    final d = await send('POST', '/api/v1/register',
        {'username': username, 'password': password, 'captchaToken': captchaToken, 'captchaAnswer': captchaAnswer});
    await _startSession(d);
  }

  static Future<void> loginWithGoogle() async {
    if (googleWebClientId.isEmpty) {
      throw ApiError('Google sign-in is not set up in this build yet. Use email or username to log in.');
    }
    GoogleSignInAccount? acc;
    try {
      await google.signOut(); // always show the account chooser (this is also how account switching works)
      acc = await google.signIn();
    } catch (e) {
      throw ApiError('Google sign-in could not start. Check your connection and that Google Play services are up to date.');
    }
    if (acc == null) throw ApiError('Sign-in cancelled.');
    final auth = await acc.authentication;
    final idToken = auth.idToken;
    if (idToken == null) throw ApiError('Google did not return a sign-in token. Please try again.');
    final d = await send('POST', '/api/v1/auth/google', {'idToken': idToken});
    await _startSession(d);
  }

  /// Creates an email account; the server then e-mails a 6-digit code.
  static Future<void> emailRegister(String username, String email, String password, String captchaToken, String captchaAnswer) async {
    await send('POST', '/api/v1/auth/email/register',
        {'username': username, 'email': email, 'password': password, 'captchaToken': captchaToken, 'captchaAnswer': captchaAnswer});
  }

  static Future<void> verifyEmail(String email, String code) async {
    final d = await send('POST', '/api/v1/auth/email/verify', {'email': email, 'code': code});
    await _startSession(d);
  }

  static Future<void> resendCode(String email) => send('POST', '/api/v1/auth/email/resend', {'email': email});
  static Future<void> forgotPassword(String email) => send('POST', '/api/v1/auth/password/forgot', {'email': email});
  static Future<void> resetPassword(String email, String code, String password) =>
      send('POST', '/api/v1/auth/password/reset', {'email': email, 'code': code, 'password': password});
  static Future<void> _saveUser(Map d) async {
    user = (d['user'] as Map).cast<String, dynamic>();
    await prefs.setString('user', jsonEncode(user));
    authChanged.value++;
  }

  /// Saves any of: username, displayName, bio, location, instagram, youtube.
  static Future<void> updateProfile(Map<String, dynamic> fields) async => _saveUser(await send('POST', '/api/v1/me/profile', fields));

  /// Uploads a new profile picture from [path], or removes the current one when [path] is null.
  static Future<void> setAvatar(String? path) async {
    try {
      final req = http.MultipartRequest('POST', Uri.parse('$base/api/v1/me/avatar'))
        ..headers.addAll({'Accept': 'application/json', 'User-Agent': 'ZenithVerseApp/1.0 (Android)', if (token != null) 'Authorization': 'Bearer $token'});
      if (path == null) {
        req.fields['remove'] = '1';
      } else {
        req.files.add(await http.MultipartFile.fromPath('avatar', path));
      }
      final r = await http.Response.fromStream(await req.send().timeout(const Duration(seconds: 60)));
      await _saveUser(_decode(r));
    } on ApiError {
      rethrow;
    } catch (e) {
      throw ApiError('Could not upload the picture. Check your connection and try again.');
    }
  }

  static Future<void> requestEmailChange(String email, String password) => send('POST', '/api/v1/me/email', {'email': email, 'password': password});

  static Future<void> confirmEmailChange(String code) async {
    final d = await send('POST', '/api/v1/me/email/confirm', {'code': code});
    user = (d['user'] as Map).cast<String, dynamic>();
    await prefs.setString('user', jsonEncode(user));
    authChanged.value++;
  }

  static Future<void> logout() async {
    token = null;
    user = null;
    try {
      await _vault.delete(key: 'token');
    } catch (_) {}
    await prefs.remove('user');
    try {
      if (_google != null) await _google!.signOut();
    } catch (_) {}
    unread.value = 0;
    authChanged.value++;
    listChanged.value++;
  }

  // ---- list ----
  static Future<String?> setStatus(int animeId, String title, String status) async {
    final d = await send('POST', '/api/v1/list/$animeId', {'status': status, 'title': title});
    listChanged.value++;
    return d['status'] as String?;
  }

  static Future<void> removeFromList(int animeId) async {
    await send('DELETE', '/api/v1/list/$animeId');
    listChanged.value++;
  }

  // ---- notifications badge ----
  static Future<List<Map<String, dynamic>>> notifications({bool markSeen = false}) async {
    final d = await get('/api/v1/notifications');
    final items = (d['items'] as List).cast<Map<String, dynamic>>();
    final lastSeen = prefs.getInt('notifSeen') ?? 0;
    if (markSeen) {
      final newest = items.isEmpty ? 0 : items.map((e) => (e['ts'] as num).toInt()).reduce((a, b) => a > b ? a : b);
      await prefs.setInt('notifSeen', newest);
      unread.value = 0;
    } else {
      unread.value = alertsOn ? items.where((e) => (e['ts'] as num).toInt() > lastSeen).length : 0;
    }
    return items;
  }
}
