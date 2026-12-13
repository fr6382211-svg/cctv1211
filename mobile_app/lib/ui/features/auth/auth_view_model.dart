import 'package:flutter/foundation.dart';
import '../../../data/repositories/cctv_repository.dart';

class AuthViewModel extends ChangeNotifier {
  final CctvRepository _repository;

  bool _initializing = true;
  bool _loading = false;
  String? _errorMessage;

  AuthViewModel({required CctvRepository repository}) : _repository = repository;

  bool get initializing => _initializing;
  bool get loading => _loading;
  bool get isAuthenticated => _repository.isAuthenticated;
  String get savedServerUrl => _repository.serverUrl;
  String? get errorMessage => _errorMessage;

  Future<void> initialize() async {
    await _repository.loadSavedSession();
    _initializing = false;
    notifyListeners();
  }

  Future<bool> login({
    required String serverUrl,
    required String email,
    required String password,
  }) async {
    _loading = true;
    _errorMessage = null;
    notifyListeners();
    try {
      await _repository.signIn(
        rawServerUrl: serverUrl,
        email: email,
        password: password,
      );
      _loading = false;
      notifyListeners();
      return true;
    } catch (e) {
      _loading = false;
      _errorMessage = e.toString().replaceFirst('Exception: ', '');
      notifyListeners();
      return false;
    }
  }

  Future<void> logout() async {
    await _repository.signOut();
    notifyListeners();
  }
}
