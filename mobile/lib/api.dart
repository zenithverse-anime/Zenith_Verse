import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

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
  static String? token;
  static Map<String, dynamic>? user;

  static final themeMode = ValueNotifier<ThemeMode>(ThemeMode.system);
  static final authChanged = ValueNotifier<int>(0);
  static final listChanged = ValueNotifier<int>(0);
  static final unread = ValueNotifier<int>(0);

  static bool get loggedIn => token != null && user != null;

  static Future<void> init() async {
    prefs = await SharedPreferences.getInstance();
    token = prefs.getString('token');
    final u = prefs.getString('user');
    if (u != null) {
      try {
        user = jsonDecode(u) as Map<String, dynamic>;
      } catch (_) {
        user = null;
      }
    }
    if (user == null) token = null;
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
              ? 'The website has not been updated for the app yet (needs Build 19). Update the website, then tap Try again.'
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
    await prefs.setString('token', token!);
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

  static Future<void> logout() async {
    token = null;
    user = null;
    await prefs.remove('token');
    await prefs.remove('user');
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
