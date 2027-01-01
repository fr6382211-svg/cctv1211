import 'dart:typed_data';
import 'package:shared_preferences/shared_preferences.dart';
import '../../domain/models/analytics_summary.dart';
import '../../domain/models/camera_status.dart';
import '../../domain/models/cctv_event.dart';
import '../services/cctv_api_service.dart';

class CctvRepository {
  static const _kServerUrl = 'cctv_server_url';
  static const _kAccessToken = 'cctv_access_token';
  static const _kRefreshToken = 'cctv_refresh_token';

  final CctvApiService _api;
  String _serverUrl = '';
  String _token = '';
  String _refreshToken = '';
  Future<bool>? _refreshing;

  CctvRepository({required CctvApiService api}) : _api = api;

  String get serverUrl => _serverUrl;
  String get token => _token;
  bool get isAuthenticated => _serverUrl.isNotEmpty && _token.isNotEmpty;

  Map<String, String> get mediaHeaders =>
      _token.isNotEmpty ? {'Authorization': 'Bearer $_token'} : const {};

  String resolveMediaUrl(String urlOrPath) {
    if (urlOrPath.isEmpty) return '';
    if (urlOrPath.startsWith('http://') || urlOrPath.startsWith('https://')) {
      return urlOrPath;
    }
    return '$_serverUrl${urlOrPath.startsWith('/') ? '' : '/'}$urlOrPath';
  }

  static String normalizeUrl(String raw) {
    var clean = raw.trim();
    if (clean.isEmpty) return '';
    if (!clean.startsWith('http://') && !clean.startsWith('https://')) {
      final isLocalIp = clean.startsWith('192.168.') ||
          clean.startsWith('10.') ||
          clean.startsWith('100.') ||
          clean.startsWith('127.');
      clean = '${isLocalIp ? 'http' : 'https'}://$clean';
    }
    while (clean.endsWith('/')) {
      clean = clean.substring(0, clean.length - 1);
    }
    return clean;
  }

  Future<void> loadSavedSession() async {
    final prefs = await SharedPreferences.getInstance();
    _serverUrl = prefs.getString(_kServerUrl) ?? '';
    _token = prefs.getString(_kAccessToken) ?? '';
    _refreshToken = prefs.getString(_kRefreshToken) ?? '';
  }

  Future<void> _storeTokens(LoginTokens tokens) async {
    _token = tokens.accessToken;
    _refreshToken = tokens.refreshToken;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_kAccessToken, _token);
    await prefs.setString(_kRefreshToken, _refreshToken);
  }

  Future<bool> _refresh() async {
    try {
      final tokens = await _api.refreshSession(_serverUrl, _refreshToken);
      if (tokens == null) return false;
      await _storeTokens(tokens);
      return true;
    } catch (_) {
      return false;
    } finally {
      _refreshing = null;
    }
  }

  /// Jalankan permintaan; bila sesi habis, perpanjang sekali (satu kali untuk semua permintaan paralel) lalu ulangi.
  Future<T> _authed<T>(Future<T> Function() call) async {
    try {
      return await call();
    } on UnauthorizedException {
      if (_refreshToken.isEmpty || !await (_refreshing ??= _refresh())) rethrow;
      return call();
    }
  }

  Future<void> signIn({
    required String rawServerUrl,
    required String email,
    required String password,
  }) async {
    final base = normalizeUrl(rawServerUrl);
    if (base.isEmpty) {
      throw Exception('Masukkan URL server Vercel, Tailscale, atau IP Wi-Fi lokal.');
    }
    final state = await _api.fetchAuthState(base);
    final needsBootstrap = state['needs_admin'] == true;
    final tokens = await _api.login(
      baseUrl: base,
      email: email,
      password: password,
      bootstrap: needsBootstrap,
    );
    _serverUrl = base;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_kServerUrl, _serverUrl);
    await _storeTokens(tokens);
  }

  Future<void> signOut() async {
    _token = '';
    _refreshToken = '';
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_kAccessToken);
    await prefs.remove(_kRefreshToken);
  }

  Future<CameraStatus> getStatus() => _authed(() => _api.fetchStatus(_serverUrl, _token));

  Future<Uint8List> getLiveFrame() => _authed(() => _api.fetchLiveFrame(_serverUrl, _token));

  Future<PagedEvents> getEvents({
    String category = '',
    bool suspiciousOnly = false,
    String query = '',
    int offset = 0,
  }) {
    return _authed(() => _api.fetchEvents(
          baseUrl: _serverUrl,
          token: _token,
          category: category,
          suspiciousOnly: suspiciousOnly,
          query: query,
          offset: offset,
        ));
  }

  Future<void> removeEvent(String uid) => _authed(() => _api.deleteEvent(_serverUrl, _token, uid));

  Future<AnalyticsSummary> getAnalytics({int days = 7}) =>
      _authed(() => _api.fetchAnalytics(baseUrl: _serverUrl, token: _token, days: days));

  Future<void> setInstantAlarm(bool enabled) =>
      _authed(() => _api.toggleInstantAlarm(baseUrl: _serverUrl, token: _token, enabled: enabled));
}
