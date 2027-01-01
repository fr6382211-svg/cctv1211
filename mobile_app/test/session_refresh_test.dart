import 'dart:convert';
import 'package:cctv_satpam_mobile/data/repositories/cctv_repository.dart';
import 'package:cctv_satpam_mobile/data/services/cctv_api_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('sesi habis diperpanjang sekali lalu permintaan diulang', () async {
    SharedPreferences.setMockInitialValues({});
    var refreshes = 0;
    final client = MockClient((req) async {
      switch (req.url.path) {
        case '/api/auth/state':
          return http.Response('{"needs_admin":false}', 200);
        case '/api/auth/login':
          return http.Response('{"access_token":"lama","refresh_token":"r1"}', 200);
        case '/api/auth/refresh':
          refreshes++;
          return http.Response('{"access_token":"baru","refresh_token":"r2"}', 200);
      }
      if (req.headers['authorization'] != 'Bearer baru') return http.Response('{}', 401);
      return http.Response(
        jsonEncode({'items': [], 'total': 0, 'has_more': false, 'stream': true, 'web_port': 8000}),
        200,
      );
    });
    final repo = CctvRepository(api: CctvApiService(client: client));
    await repo.signIn(rawServerUrl: '192.168.1.11:8000', email: 'a@b.c', password: 'x');
    final results = await Future.wait([repo.getStatus(), repo.getStatus()]);
    expect(results.first.streamOk, isTrue);
    expect(refreshes, 1);
    expect(repo.token, 'baru');
  });
}
