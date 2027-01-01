import 'dart:convert';
import 'dart:io';
import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import '../../domain/models/analytics_summary.dart';
import '../../domain/models/camera_status.dart';
import '../../domain/models/cctv_event.dart';

class UnauthorizedException implements Exception {
  final String message;
  const UnauthorizedException([this.message = 'Sesi berakhir, silakan masuk kembali.']);

  @override
  String toString() => message;
}

class LoginTokens {
  final String accessToken;
  final String refreshToken;
  const LoginTokens(this.accessToken, this.refreshToken);
}

class CctvApiService {
  final http.Client _client;

  CctvApiService({http.Client? client}) : _client = client ?? http.Client();

  Map<String, String> _headers(String token, {bool json = false}) {
    return {
      if (token.isNotEmpty) HttpHeaders.authorizationHeader: 'Bearer $token',
      if (json) HttpHeaders.contentTypeHeader: 'application/json; charset=UTF-8',
    };
  }

  Future<Map<String, dynamic>> fetchAuthState(String baseUrl) async {
    final uri = Uri.parse('$baseUrl/api/auth/state');
    final response = await _client.get(uri).timeout(const Duration(seconds: 12));
    if (response.statusCode == 200) {
      return jsonDecode(response.body) as Map<String, dynamic>;
    }
    throw Exception('Server tidak merespons (${response.statusCode}). Periksa URL server.');
  }

  Future<LoginTokens> login({
    required String baseUrl,
    required String email,
    required String password,
    bool bootstrap = false,
  }) async {
    final endpoint = bootstrap ? '/api/auth/bootstrap' : '/api/auth/login';
    final uri = Uri.parse('$baseUrl$endpoint');
    final response = await _client
        .post(
          uri,
          headers: {HttpHeaders.contentTypeHeader: 'application/json; charset=UTF-8'},
          body: jsonEncode({'email': email.trim(), 'password': password}),
        )
        .timeout(const Duration(seconds: 15));

    final body = response.body.isNotEmpty
        ? jsonDecode(response.body) as Map<String, dynamic>
        : const <String, dynamic>{};

    if (response.statusCode == 200 && body['access_token'] is String) {
      return LoginTokens(body['access_token'] as String, body['refresh_token'] as String? ?? '');
    }
    throw Exception(body['detail']?.toString() ?? 'Gagal masuk (${response.statusCode}).');
  }

  /// Perpanjang sesi Supabase (berlaku ~1 jam). Mengembalikan null bila server menolak.
  Future<LoginTokens?> refreshSession(String baseUrl, String refreshToken) async {
    final response = await _client
        .post(
          Uri.parse('$baseUrl/api/auth/refresh'),
          headers: {HttpHeaders.contentTypeHeader: 'application/json; charset=UTF-8'},
          body: jsonEncode({'refresh_token': refreshToken}),
        )
        .timeout(const Duration(seconds: 15));
    if (response.statusCode != 200) return null;
    final body = jsonDecode(response.body) as Map<String, dynamic>;
    final access = body['access_token'] as String? ?? '';
    if (access.isEmpty) return null;
    return LoginTokens(access, body['refresh_token'] as String? ?? refreshToken);
  }

  Future<CameraStatus> fetchStatus(String baseUrl, String token) async {
    final uri = Uri.parse('$baseUrl/api/status');
    final response = await _client
        .get(uri, headers: _headers(token))
        .timeout(const Duration(seconds: 10));
    if (response.statusCode == 401) throw const UnauthorizedException();
    if (response.statusCode == 200) {
      return CameraStatus.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
    }
    throw Exception('Gagal memuat status (${response.statusCode}).');
  }

  Future<Uint8List> fetchLiveFrame(String baseUrl, String token) async {
    final ts = DateTime.now().millisecondsSinceEpoch;
    final uri = Uri.parse('$baseUrl/live.jpg?t=$ts');
    final response = await _client
        .get(uri, headers: _headers(token))
        .timeout(const Duration(seconds: 8));
    if (response.statusCode == 401) throw const UnauthorizedException();
    if (response.statusCode == 200 && response.bodyBytes.isNotEmpty) {
      return response.bodyBytes;
    }
    throw Exception('Kamera belum mengirim gambar (${response.statusCode}).');
  }

  Future<PagedEvents> fetchEvents({
    required String baseUrl,
    required String token,
    String category = '',
    bool suspiciousOnly = false,
    String query = '',
    int offset = 0,
    int limit = 50,
  }) async {
    final params = <String, String>{
      'offset': '$offset',
      'limit': '$limit',
      if (category.isNotEmpty) 'category': category,
      if (suspiciousOnly) 'suspicious': '1',
      if (query.trim().isNotEmpty) 'q': query.trim(),
    };
    final uri = Uri.parse('$baseUrl/api/events').replace(queryParameters: params);
    final response = await _client
        .get(uri, headers: _headers(token))
        .timeout(const Duration(seconds: 15));
    if (response.statusCode == 401) throw const UnauthorizedException();
    if (response.statusCode == 200) {
      return compute(parseCctvEvents, response.body);
    }
    throw Exception('Gagal memuat daftar kejadian (${response.statusCode}).');
  }

  Future<void> deleteEvent(String baseUrl, String token, String uid) async {
    final uri = Uri.parse('$baseUrl/api/events/${Uri.encodeComponent(uid)}');
    final response = await _client
        .delete(uri, headers: _headers(token))
        .timeout(const Duration(seconds: 12));
    if (response.statusCode == 401) throw const UnauthorizedException();
    if (response.statusCode != 200) {
      throw Exception('Gagal menghapus kejadian (${response.statusCode}).');
    }
  }

  Future<AnalyticsSummary> fetchAnalytics({
    required String baseUrl,
    required String token,
    int days = 7,
  }) async {
    final uri = Uri.parse('$baseUrl/api/analytics?days=$days');
    final response = await _client
        .get(uri, headers: _headers(token))
        .timeout(const Duration(seconds: 15));
    if (response.statusCode == 401) throw const UnauthorizedException();
    if (response.statusCode == 200) {
      return AnalyticsSummary.fromJson(jsonDecode(response.body) as Map<String, dynamic>);
    }
    throw Exception('Gagal memuat analitik (${response.statusCode}).');
  }

  Future<void> toggleInstantAlarm({
    required String baseUrl,
    required String token,
    required bool enabled,
  }) async {
    final uri = Uri.parse('$baseUrl/api/alarm');
    final saveRes = await _client
        .post(
          uri,
          headers: _headers(token, json: true),
          body: jsonEncode({'instant_alarm': enabled}),
        )
        .timeout(const Duration(seconds: 12));
    if (saveRes.statusCode == 401) throw const UnauthorizedException();
    if (saveRes.statusCode != 200) {
      throw Exception('Gagal mengubah mode siaga (${saveRes.statusCode}).');
    }
  }

  Future<Map<String, dynamic>> fetchPlates({
    required String baseUrl,
    required String token,
    String query = '',
    String sort = 'frequent',
  }) async {
    final params = <String, String>{
      'sort': sort,
      if (query.trim().isNotEmpty) 'q': query.trim(),
    };
    final uri = Uri.parse('$baseUrl/api/plates').replace(queryParameters: params);
    final response = await _client
        .get(uri, headers: _headers(token))
        .timeout(const Duration(seconds: 15));
    if (response.statusCode == 401) throw const UnauthorizedException();
    if (response.statusCode == 200) {
      return jsonDecode(response.body) as Map<String, dynamic>;
    }
    throw Exception('Gagal memuat database plat (${response.statusCode}).');
  }

  Future<Map<String, dynamic>> scanLivePlate({
    required String baseUrl,
    required String token,
  }) async {
    final uri = Uri.parse('$baseUrl/api/plates/scan-live');
    final response = await _client
        .post(uri, headers: _headers(token))
        .timeout(const Duration(seconds: 30));
    if (response.statusCode == 401) throw const UnauthorizedException();
    if (response.statusCode == 200) {
      return jsonDecode(response.body) as Map<String, dynamic>;
    }
    throw Exception('Gagal memindai plat live (${response.statusCode}).');
  }

  Future<Map<String, dynamic>> askAi({
    required String baseUrl,
    required String token,
    required String question,
    int days = 7,
  }) async {
    final uri = Uri.parse('$baseUrl/api/ai/ask');
    final response = await _client
        .post(
          uri,
          headers: _headers(token, json: true),
          body: jsonEncode({'question': question, 'days': days}),
        )
        .timeout(const Duration(seconds: 30));
    if (response.statusCode == 401) throw const UnauthorizedException();
    if (response.statusCode == 200) {
      return jsonDecode(response.body) as Map<String, dynamic>;
    }
    throw Exception('Gagal menghubungi Asisten AI (${response.statusCode}).');
  }

  Future<Map<String, dynamic>> analyzeLive({
    required String baseUrl,
    required String token,
  }) async {
    final uri = Uri.parse('$baseUrl/api/ai/analyze-live');
    final response = await _client
        .post(uri, headers: _headers(token))
        .timeout(const Duration(seconds: 30));
    if (response.statusCode == 401) throw const UnauthorizedException();
    if (response.statusCode == 200) {
      return jsonDecode(response.body) as Map<String, dynamic>;
    }
    throw Exception('Gagal menganalisis kamera live (${response.statusCode}).');
  }
}
