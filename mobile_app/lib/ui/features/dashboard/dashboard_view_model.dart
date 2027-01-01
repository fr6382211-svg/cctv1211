import 'dart:async';
import 'package:flutter/foundation.dart';
import '../../../data/repositories/cctv_repository.dart';
import '../../../data/services/cctv_api_service.dart';
import '../../../domain/models/analytics_summary.dart';
import '../../../domain/models/camera_status.dart';
import '../../../domain/models/cctv_event.dart';

class DashboardViewModel extends ChangeNotifier {
  final CctvRepository _repository;
  final VoidCallback onUnauthorized;

  CameraStatus? _status;
  Uint8List? _liveFrame;
  bool _livePaused = false;
  String? _liveError;

  List<CctvEvent> _events = const [];
  int _totalEvents = 0;
  bool _hasMoreEvents = false;
  bool _loadingEvents = false;
  int _eventsRequest = 0;
  String _selectedCategory = '';
  bool _suspiciousOnly = false;
  String _searchQuery = '';

  AnalyticsSummary? _analytics;
  int _analyticsDays = 7;
  bool _loadingAnalytics = false;

  String? _actionMessage;
  Timer? _statusTimer;
  Timer? _liveTimer;
  bool _disposed = false;

  DashboardViewModel({
    required CctvRepository repository,
    required this.onUnauthorized,
  }) : _repository = repository;

  CameraStatus? get status => _status;
  Uint8List? get liveFrame => _liveFrame;
  bool get livePaused => _livePaused;
  String? get liveError => _liveError;

  List<CctvEvent> get events => _events;
  int get totalEvents => _totalEvents;
  bool get hasMoreEvents => _hasMoreEvents;
  bool get loadingEvents => _loadingEvents;
  String get selectedCategory => _selectedCategory;
  bool get suspiciousOnly => _suspiciousOnly;
  String get searchQuery => _searchQuery;

  AnalyticsSummary? get analytics => _analytics;
  int get analyticsDays => _analyticsDays;
  bool get loadingAnalytics => _loadingAnalytics;

  String? get actionMessage => _actionMessage;
  Map<String, String> get mediaHeaders => _repository.mediaHeaders;
  String resolveUrl(String path) => _repository.resolveMediaUrl(path);

  void start() {
    refreshStatus();
    refreshLiveFrame();
    loadEvents(reset: true);
    loadAnalytics();
    _statusTimer?.cancel();
    _statusTimer = Timer.periodic(const Duration(seconds: 10), (_) => refreshStatus());
    _scheduleNextLive(const Duration(milliseconds: 1500));
  }

  void _scheduleNextLive(Duration delay) {
    _liveTimer?.cancel();
    if (_disposed || _livePaused) return;
    _liveTimer = Timer(delay, refreshLiveFrame);
  }

  void toggleLivePause() {
    _livePaused = !_livePaused;
    notifyListeners();
    if (!_livePaused) {
      refreshLiveFrame();
    } else {
      _liveTimer?.cancel();
    }
  }

  Future<void> refreshStatus() async {
    try {
      _status = await _repository.getStatus();
      if (!_disposed) notifyListeners();
    } on UnauthorizedException {
      onUnauthorized();
    } catch (_) {}
  }

  Future<void> refreshLiveFrame() async {
    if (_livePaused || _disposed) return;
    try {
      _liveFrame = await _repository.getLiveFrame();
      _liveError = null;
      if (!_disposed) notifyListeners();
      final isCloudFallback = (_status?.isVercel == true) && (_status?.tunnelActive != true);
      _scheduleNextLive(Duration(milliseconds: isCloudFallback ? 4500 : 1400));
    } on UnauthorizedException {
      onUnauthorized();
    } catch (e) {
      _liveError = e.toString().replaceFirst('Exception: ', '');
      if (!_disposed) notifyListeners();
      _scheduleNextLive(const Duration(seconds: 3));
    }
  }

  Future<void> loadEvents({bool reset = false}) async {
    // Filter/pencarian baru selalu menang atas permintaan lama yang belum selesai
    if (_loadingEvents && !reset) return;
    final request = ++_eventsRequest;
    _loadingEvents = true;
    final nextOffset = reset ? 0 : _events.length;
    if (reset) notifyListeners();
    try {
      final page = await _repository.getEvents(
        category: _selectedCategory,
        suspiciousOnly: _suspiciousOnly,
        query: _searchQuery,
        offset: nextOffset,
      );
      if (request != _eventsRequest) return;
      _events = reset ? page.items : [..._events, ...page.items];
      _totalEvents = page.total;
      _hasMoreEvents = page.hasMore;
    } on UnauthorizedException {
      onUnauthorized();
    } catch (e) {
      _actionMessage = e.toString().replaceFirst('Exception: ', '');
    } finally {
      if (request == _eventsRequest) {
        _loadingEvents = false;
        if (!_disposed) notifyListeners();
      }
    }
  }

  void setCategoryFilter(String category) {
    _selectedCategory = _selectedCategory == category ? '' : category;
    loadEvents(reset: true);
  }

  void toggleSuspiciousFilter() {
    _suspiciousOnly = !_suspiciousOnly;
    loadEvents(reset: true);
  }

  void setSearchQuery(String query) {
    if (_searchQuery == query.trim()) return;
    _searchQuery = query.trim();
    loadEvents(reset: true);
  }

  Future<void> deleteEvent(String uid) async {
    try {
      await _repository.removeEvent(uid);
      _events = _events.where((e) => e.uid != uid).toList(growable: false);
      if (_totalEvents > 0) _totalEvents--;
      if (!_disposed) notifyListeners();
    } on UnauthorizedException {
      onUnauthorized();
    } catch (e) {
      _actionMessage = e.toString().replaceFirst('Exception: ', '');
      if (!_disposed) notifyListeners();
    }
  }

  Future<void> loadAnalytics({int? days}) async {
    if (days != null) _analyticsDays = days;
    _loadingAnalytics = true;
    notifyListeners();
    try {
      _analytics = await _repository.getAnalytics(days: _analyticsDays);
    } on UnauthorizedException {
      onUnauthorized();
    } catch (e) {
      _actionMessage = e.toString().replaceFirst('Exception: ', '');
    } finally {
      _loadingAnalytics = false;
      if (!_disposed) notifyListeners();
    }
  }

  Future<void> toggleInstantAlarm(bool enabled) async {
    try {
      await _repository.setInstantAlarm(enabled);
      await refreshStatus();
    } on UnauthorizedException {
      onUnauthorized();
    } catch (e) {
      _actionMessage = e.toString().replaceFirst('Exception: ', '');
      if (!_disposed) notifyListeners();
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _statusTimer?.cancel();
    _liveTimer?.cancel();
    super.dispose();
  }
}
